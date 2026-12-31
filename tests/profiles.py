"""Verify personal targeting, a quiet pilot and shared inference under concurrent requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs

pilots = {}
prompts = []
active = threading.Lock()
overlap = threading.Event()
release = threading.Event()


class Handler(BaseHTTPRequestHandler):
    """A loopback lobby that assigns a unique name to each connection."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if self.path == "/api":
            fields = parse_qs(body)
            action = fields["action"][0]
            if action == "connect":
                name = f"Doug-{len(pilots)+1}"
                pilots[name] = dict(robot="", events=[], replies=[])
                data = f"agent\t{name}\t{name}\n"
            else:
                name = fields["key"][0]
                seat = pilots[name]
                if action == "robot":
                    seat["robot"] = fields["robot"][0]
                if action == "chat":
                    seat["replies"].append(fields["text"][0])
                data = f"self\t{name}\t0\t0\t3\t0\t0\t{seat['robot']}\t0\n"
                data += "".join(seat["events"])
        else:
            if not active.acquire(blocking=False):
                overlap.set()
                active.acquire()
            try:
                prompts.append(json.loads(body)["messages"])
                release.wait(6)
                data = json.dumps({"choices": [{"message": {"content": "Understood."}}]})
            finally:
                active.release()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data.encode())


def wait(check):
    end = time.monotonic() + 10
    while not check():
        assert time.monotonic() < end
        time.sleep(.05)


def broadcast(text):
    for seat in pilots.values():
        seat["events"].append(f"chat\tall\tJohn\t-\t{text}\t{len(seat['events'])+1}\n")


with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = dict(os.environ, DOUG_PROVIDER="local", DOUG_PORT=str(server.server_port),
               DOUG_PROFILES=str(Path(__file__).resolve().parents[1] / "profiles/playtest.json"),
               DUATIU_AGENT_INVITE="", DOUG_MEMORY="")
    proc = subprocess.Popen([sys.executable, sys.argv[1], f"http://127.0.0.1:{server.server_port}", "John",
                             "--players", "3"], env=env)
    try:
        wait(lambda: {p["robot"] for p in pilots.values()} == {"Horus", "Anubis", "Sekhmet"})
        scout, veteran, observer = pilots.values()
        broadcast("Where do we begin?")
        wait(lambda: len(prompts) == 1)
        broadcast("Doug-2, what should we do next?")
        broadcast("Doug-3, chat with me")
        broadcast("pilots, robot Sekhmet")
        wait(lambda: all(p["robot"] == "Sekhmet" for p in pilots.values()))
        assert len(prompts) == 1 and not overlap.is_set()
        release.set()
        wait(lambda: veteran["replies"])
        time.sleep(1)
        assert not overlap.is_set() and len(prompts) == 2
        assert "Curious scout" in prompts[0][0]["content"]
        assert "tournament regular" in prompts[1][0]["content"]
        assert "Where do we begin?" not in str(prompts[1])
        assert not observer["replies"]
        assert len(scout["replies"]) == len(veteran["replies"]) == 1
    finally:
        release.set()
        proc.terminate()
        proc.wait(10)
        server.shutdown()
