"""Loopback-only control desk. Each launch requires a private, random browser capability."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import re
import secrets
import signal
import tempfile
import threading
import webbrowser

from .fleet import Fleet
from .wire import game_origin
from .menu import MAPS, parse
from .models import MODEL, CLOUD, LOCAL, Provider, prepare

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {"/": ("index.html", "text/html"), "/desk.js": ("desk.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


# Never persist a launch payload. Keep credentials, invitations, message history
# and both consent switches outside the saved form, even for direct API calls.
SETUP_FIELDS = ("origin", "partner", "players", "provider", "model", "port", "threads",
                "endpoint", "format", "profile", "persona", "robot", "chatter", "limit", "tokens", "output")


def setup_values(data):
    values = {k: data[k] for k in SETUP_FIELDS if isinstance(data.get(k), str)}
    if values.get("origin"):
        try:
            values["origin"] = game_origin(values["origin"])
        except ValueError:
            del values["origin"]
    if values.get("endpoint") and not re.fullmatch(
            r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_./-]+", values["endpoint"]):
        del values["endpoint"]
    return values


def read_setup(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return setup_values(data) if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_setup(path, data):
    """Publish one complete setup. A crash during writing leaves the previous one intact."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(setup_values(data), stream, ensure_ascii=False)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Desk:
    def __init__(self):
        self.lock = threading.Lock()
        self.setup = Path.home() / ".local/state/duatiu-doug/studio.json"
        self.fleet = None
        self.install = ""

    def close(self):
        with self.lock:
            if self.fleet:
                self.fleet.close()
                self.fleet = None

    def snapshot(self):
        fleet = self.fleet
        data = dict(seats=[], install=self.install, downloaded=MODEL.is_file(),
                    embedded=bool(importlib.util.find_spec("llama_cpp")))
        if fleet:
            api = fleet.api
            data.update(provider=api.kind, model=api.model, calls=api.calls, remaining=api.remaining,
                        seconds=api.seconds, problem=api.problem, partner=fleet.partner, origin=fleet.origin)
            for seat in fleet.seats:
                data["seats"].append(dict(**seat.view, style=seat.profile["style"], error=seat.error,
                                          thinking=getattr(seat, "busy", False)))
        return data

    def prepare(self):
        try:
            prepare()
            self.install = "Qwen is ready."
        except Exception:
            self.install = "Setup failed. Check pip, CPU wheel availability, connection and disk space."

    def request(self, action, data):
        if action == "autosave":
            with self.lock:
                write_setup(self.setup, data)
            return {}
        if action == "init":
            return dict(last=read_setup(self.setup), maps=MAPS, local=LOCAL, cloud=CLOUD, profiles={
                p.stem: json.loads(p.read_text()) for p in (ROOT / "profiles").glob("*.json")})
        if action in ("start", "models"):
            cfg = {k: v for k, v in data.items() if k in (
                "provider", "model", "port", "key", "endpoint", "format", "tokens", "limit", "output",
                "profiles", "invite", "partner", "origin", "players", "threads")}
            if cfg["provider"] in CLOUD and data.get("consent") is not True:
                raise ValueError("Confirm the selected cloud provider first")
            if cfg["provider"] == "remote" and not cfg.get("endpoint"):
                raise ValueError("A custom provider requires an endpoint")
            if action == "models":
                if cfg["provider"] not in (*LOCAL, *CLOUD):
                    raise ValueError("Choose an API provider")
                cfg["model"] = "catalog"
                try:
                    return dict(models=Provider(cfg).catalog())
                except Exception:
                    raise ValueError("Could not list models. Check service, port and key or enter a model ID.")
            if data.get("remember") is True:
                cfg["memory"] = str(Path.home() / ".local/state/duatiu-doug/history.json")
        with self.lock:
            if action == "download" and self.install != "Downloading":
                self.install = "Downloading"
                threading.Thread(target=self.prepare, daemon=True).start()
            elif action == "start":
                if self.fleet:
                    raise ValueError("Stop the current pilots before relaunching")
                fleet = Fleet(cfg)
                fleet.start()
                self.fleet = fleet
            elif action == "stop" and self.fleet:
                self.fleet.close()
                self.fleet = None
            elif action == "command":
                if not self.fleet:
                    raise ValueError("Start the pilots first")
                target = data["seat"]
                pilots = [p for p in self.fleet.seats if target == "*" or p.view["name"] == target]
                if not pilots:
                    raise ValueError("Pilot unavailable")
                for pilot in pilots:
                    cmd = parse(data["text"], pilot.view)
                    if not isinstance(cmd, dict) or not pilot.scope or pilot.commands.full():
                        raise ValueError("Choose an available action after pilots connect")
                for pilot in pilots:
                    pilot.commands.put_nowait((pilot.scope, data["text"]))
            return self.snapshot()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path not in ASSETS:
            return self.send(404, b"{}")
        name, mime = ASSETS[self.path]
        self.send(200, (ROOT / "studio" / name).read_bytes(), mime)

    def do_POST(self):
        if (self.headers.get("Host") != self.server.host or self.headers.get("Origin") != "http://" + self.server.host
                or not secrets.compare_digest(self.headers.get("X-Studio", "").encode(), self.server.token.encode())):
            return self.send(403, b'{"error":"Open the private link from the launcher."}')
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 65536:
                raise ValueError("Unexpected request size")
            payload = json.loads(self.rfile.read(size))
            result = self.server.desk.request(self.path.removeprefix("/"), payload)
        except ValueError as exc:
            return self.send(400, json.dumps(dict(error=str(exc))).encode())
        except Exception:
            return self.send(400, b'{"error":"Invalid settings or unavailable local resources."}')
        self.send(200, json.dumps(result).encode())


def serve(port, no_browser):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.desk = Desk()
        server.host = f"127.0.0.1:{server.server_port}"
        server.token = secrets.token_urlsafe(32)
        link = "http://" + server.host + "/#" + server.token
        print("Open this private Studio link on this computer", link, flush=True)
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        if not no_browser:
            threading.Thread(target=webbrowser.open, args=(link,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.desk.close()
