"""One generation worker shared by the fleet. Only this module speaks to inference providers."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import ssl
import subprocess
import platform
import importlib.util
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

BRIEFING = Path(__file__).with_name("briefing.txt").read_text(encoding="utf8").strip()
MODEL = Path.home() / ".cache/duatiu/chat-v1/qwen.gguf"
URL = ("https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF/resolve/"
       "afe8ad3577aa22500b3cd1c880f153b3b0e1cae8/Qwen3-0.6B-Q4_0.gguf")
DIGEST = "da2572f16c06133561ce56accaa822216f2391ef4d37fba427801cd6736417d4"
LOCAL = {"local": 18081, "ollama": 11434, "lmstudio": 1234, "llama": 8080}
CLOUD = {"openai": "https://api.openai.com/v1/chat/completions",
         "anthropic": "https://api.anthropic.com/v1/chat/completions",
         "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
         "remote": ""}
PROVIDERS = ["offline", "embedded", *LOCAL, *CLOUD]


PACKAGES = Path(__file__).resolve().parents[1] / "out" / (sys.implementation.cache_tag + "-" + platform.system() + "-" + platform.machine())
if PACKAGES.is_dir():
    sys.path.insert(0, str(PACKAGES))


def prepare():
    """Optional one-click CPU install. Never build native code or alter system packages."""
    if not importlib.util.find_spec("llama_cpp"):
        PACKAGES.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=PACKAGES.parent) as temp:
            target = Path(temp) / "packages"
            subprocess.run([sys.executable, "-m", "pip", "install", "--only-binary=:all:",
                            "--target", str(target), "--extra-index-url",
                            "https://abetlen.github.io/llama-cpp-python/whl/cpu",
                            "llama-cpp-python==0.3.29"], check=True, timeout=600)
            target.rename(PACKAGES)
            sys.path.insert(0, str(PACKAGES))
            importlib.invalidate_caches()
    if not MODEL.exists():
        download()


def download():
    """Install the pinned model atomically, outside the repository."""
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=MODEL.parent) as directory:
        path = Path(directory) / "model"
        with urlopen(URL, timeout=60) as source, path.open("wb") as out:
            while block := source.read(1024 * 1024):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != DIGEST:
            raise ValueError("Unexpected Qwen download checksum")
        path.replace(MODEL)


def bounded(value, low, high):
    if not str(value).isdigit() or not low <= int(value) <= high:
        raise ValueError(f"Enter a number from {low} to {high}")
    return int(value)


class Provider:
    def __init__(self, cfg):
        self.kind = cfg["provider"]
        self.remote = self.kind in CLOUD
        self.model = cfg.get("model", "").strip()
        self.key = ""
        self.endpoint = self.kind
        self.threads = bounded(cfg.get("threads", 2), 1, 128)
        if self.kind == "embedded":
            self.model = str(Path(self.model or MODEL).expanduser())
            if not self.model.endswith(".gguf") or not Path(self.model).is_file():
                raise ValueError("Download Qwen or select a local GGUF file")
            from importlib.util import find_spec
            if not find_spec("llama_cpp"):
                raise ValueError("Install the optional CPU package first. See the local setup guide.")
        elif self.kind in LOCAL:
            port = bounded(cfg.get("port") or LOCAL[self.kind], 1, 65535)
            self.endpoint = f"http://127.0.0.1:{port}/v1/chat/completions"
            self.model = self.model or "local"
        elif self.remote:
            self.endpoint = CLOUD[self.kind] or cfg.get("endpoint") or CLOUD["openai"]
            if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_./-]+", self.endpoint):
                raise ValueError("Enter a complete HTTPS chat completions endpoint")
            self.key = cfg.get("key", "").strip()
            if not self.model or not self.key or not self.key.isascii() or not self.key.isprintable():
                raise ValueError("Provide a model ID and API key")
            self.ca = cfg.get("ca") or None
        elif self.kind != "offline":
            raise ValueError("Invalid provider")
        self.modern = (cfg.get("format") or ("modern" if self.endpoint == CLOUD["openai"] else "legacy")) == "modern"
        self.limit = bounded(cfg.get("limit", 50), 0, 99999)
        self.remaining = bounded(cfg.get("tokens", 10000), 0, 999999999)
        self.output = bounded(cfg.get("output", 48), 1, 256)
        self.calls = self.seconds = 0
        self.engine = None
        self.problem = ""

    def request(self, path=None, body=None):
        """No redirects, proxy inheritance, credential logging or game tickets."""
        url = urlsplit(self.endpoint)
        if self.remote:
            conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=30,
                                               context=ssl.create_default_context(cafile=self.ca))
        else:
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=30)
        headers = {"Content-Type": "application/json"}
        if self.remote:
            if self.kind == "anthropic" and path:
                headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
            else:
                headers["Authorization"] = "Bearer " + self.key
        try:
            conn.request("GET" if path else "POST", path or url.path, body, headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"Provider returned HTTP {response.status}")
            return json.loads(response.read(2_000_000))
        finally:
            conn.close()

    def catalog(self):
        path = urlsplit(self.endpoint).path
        if not path.endswith("/chat/completions"):
            raise ValueError("Enter the model ID manually")
        return sorted(r["id"] for r in self.request(path[:-len("chat/completions")] + "models")["data"])

    def generate(self, persona, view, text, history):
        prompt = (f"You are {view['name']}, Duatiu playtester. {persona} "
                  f"{view['scene']}, {view['team']}, {view['robot']}. Reply briefly. Only menus and chat work.")
        if not self.remote:
            prompt += " " + BRIEFING + " /no_think"
        messages = [{"role": "system", "content": prompt}]
        room = (800 if self.remote else 1500) - len((prompt + text).encode())
        if room < 0:
            return "Message exceeds the context limit.", False
        for question, answer in reversed(history[-2:] if self.remote else history):
            room -= len((question + answer).encode())
            if room < 0:
                break
            messages[1:1] = [dict(role="user", content=question), dict(role="assistant", content=answer)]
        messages.append(dict(role="user", content=text))
        cap = self.output if self.remote else 96
        if self.remote:
            reserve = len(json.dumps(messages, ensure_ascii=False).encode()) + 64 + cap
            if self.calls >= self.limit or reserve > self.remaining:
                return "Cloud request or token limit reached.", False
            self.remaining -= reserve
        self.calls += 1
        if self.kind == "embedded":
            if not self.engine:
                from llama_cpp import Llama
                self.engine = Llama(model_path=self.model, n_ctx=2048, n_threads=self.threads,
                                    n_threads_batch=self.threads, verbose=False)
            data = self.engine.create_chat_completion(messages=messages, max_tokens=cap, temperature=.25)
        else:
            field = "max_completion_tokens" if self.modern else "max_tokens"
            data = self.request(body=json.dumps({"model": self.model, "messages": messages, field: cap}))
        total = (data.get("usage") or {}).get("total_tokens")
        if self.remote and type(total) is int and total > 0:
            self.remaining += reserve - total
            print(f"Cloud usage {total} remaining {self.remaining}", file=sys.stderr, flush=True)
        content = data["choices"][0]["message"]["content"]
        answer = " ".join(content.split("</think>")[-1].split())
        if not answer or "<think>" in answer:
            raise ValueError("No visible model reply")
        return answer, True


class Worker:
    def __init__(self, api, stop):
        self.api = api
        self.stop = stop
        self.jobs = queue.Queue(maxsize=32)
        if api.kind != "offline":
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

    def run(self):
        while not self.stop.is_set():
            try:
                pilot, scope, args, destination = self.jobs.get(timeout=.25)
            except queue.Empty:
                continue
            if pilot.scope != scope or self.stop.is_set():
                continue
            start = time.monotonic()
            try:
                result = self.api.generate(*args)
                self.api.problem = ""
            except Exception as error:
                self.api.problem = "Inference failed. Check endpoint, key, model and context. " + type(error).__name__
                result = ("I couldn't process that message.", False)
            self.api.seconds = round(time.monotonic() - start, 2)
            pilot.results.put((scope, destination, result))
