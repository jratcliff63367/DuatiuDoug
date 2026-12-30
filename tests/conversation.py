"""Exercise slow inference, audience isolation, retry and DM persistence on loopback."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

events, replies, prompts, actions = [], [], [], []
ticket = "private-test-ticket"
polls = 0


class Endpoint(BaseHTTPRequestHandler):
    """Model and lobby doubles. No Internet credentials or external traffic."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        global polls
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        assert "Authorization" not in self.headers
        if self.path == "/api":
            f = parse_qs(body)
            action = f["action"][0]
            actions.append(action)
            if action == "connect":
                data = "agent\t" + ticket + "\tDoug\n"
            elif action == "disconnect":
                data = "bye\n"
            else:
                assert f["key"] == [ticket]
                if action == "poll":
                    polls += 1
                if action == "chat":
                    replies.append((f["channel"][0], f["text"][0], f["to"][0]))
                data = "self\tDoug\t0\t0\t3\t0\t0\tHorus\t0\n" + "".join(events)
        else:
            assert self.path == "/v1/chat/completions" and ticket not in body
            prompts.append(body)
            before = polls
            time.sleep(1.3)
            assert polls > before
            choice = "Ready for testing."
            if "invalid action" in body:
                choice = ""
            if "try different robot" in body:
                choice = "robot Anubis"
            data = json.dumps({"choices": [{"message": {"content": choice}}]})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data.encode())


def wait(condition):
    deadline = time.monotonic() + 8
    while not condition():
        assert time.monotonic() < deadline, actions
        time.sleep(.05)


with tempfile.TemporaryDirectory() as folder, ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    env = dict(os.environ, DOUG_MEMORY=str(Path(folder) / "test.json"), DOUG_PORT=str(port),
               DOUG_PROVIDER="local", DOUG_API_KEY="must-not-be-used")

    def run():
        return subprocess.Popen([sys.executable, sys.argv[1], f"http://127.0.0.1:{port}", "John"], env=env)

    client = run()
    try:
        events.extend(["chat\tall\tOther\t-\tenter\t1\n", "chat\tall\tJohn\t-\tready\tAI\t2\n",
                       "chat\tdm\tJohn\tDoug\tprivate test\t3\n"])
        wait(lambda: replies)
        assert replies == [("dm", "Ready for testing.", "john")]
        events.append("chat\tall\tJohn\t-\tinvalid action\t4\n")
        wait(lambda: len(replies) == 2)
        assert "private test" not in prompts[-1] and "ops" not in actions
        assert "couldn't process" in replies[-1][1]
        assert len(prompts) == 2
    finally:
        client.terminate()
        client.wait(5)
    events[:] = ["chat\tdm\tJohn\tDoug\ttry different robot\t1\n"]
    client = run()
    try:
        wait(lambda: len(replies) == 3)
        assert "robot" not in actions and replies[-1][1] == "robot Anubis"
        assert "private test" in prompts[-1] and "invalid action" not in prompts[-1]
    finally:
        client.terminate()
        client.wait(5)
        server.shutdown()
