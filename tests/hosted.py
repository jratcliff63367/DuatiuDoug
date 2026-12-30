"""Test paid-provider boundaries over real loopback TLS without external requests or credentials."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs

calls, replies, events = [], [], []
credential = secrets.token_hex(24)
ticket = secrets.token_hex(24)
use_cpu = "--cpu" in sys.argv


class Transport(BaseHTTPRequestHandler):
    """Keep the public lobby and private completion listener on different sockets."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.server is lobby:
            assert self.path == "/api" and not self.headers.get("Authorization")
            assert credential.encode() not in data
            form = parse_qs(data.decode())
            verb = form["action"][0]
            if verb == "connect":
                reply = f"agent\t{ticket}\tDoug\n"
            elif verb == "disconnect":
                reply = "bye\n"
            else:
                assert form["key"] == [ticket]
                if verb == "chat":
                    replies.append(form["text"][0])
                reply = "self\tDoug\t0\t0\t3\t0\t0\tHorus\t0\n" + "".join(events)
            payload = reply.encode()
        else:
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer " + credential
            assert ticket.encode() not in data and credential.encode() not in data
            assert b"unrelated" not in data
            request = json.loads(data)
            assert request["model"] == "test-model"
            assert request.get("max_tokens", request.get("max_completion_tokens")) == 48
            assert len(request["messages"]) <= 6
            calls.append(request)
            if len(calls) == 2:
                self.send_error(429)
                return
            if use_cpu:
                conn = http.client.HTTPConnection("127.0.0.1", 18081, timeout=25)
                conn.request("POST", self.path, data, {"Content-Type": "application/json"})
                response = conn.getresponse()
                assert response.status == 200
                payload = response.read()
                conn.close()
            else:
                result = {"choices": [{"message": {"content": "Testing chat."}}]}
                if "max_completion_tokens" in request:
                    result["usage"] = {"total_tokens": 127}
                payload = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def wait(count):
    """Wait for the client rather than guessing a model latency."""
    deadline = time.monotonic() + (38 if use_cpu else 7)
    while len(replies) < count:
        assert time.monotonic() < deadline
        time.sleep(.05)


with tempfile.TemporaryDirectory() as folder, \
        ThreadingHTTPServer(("127.0.0.1", 0), Transport) as lobby, \
        ThreadingHTTPServer(("127.0.0.1", 0), Transport) as provider:
    cert = str(Path(folder) / "server.pem")
    key = str(Path(folder) / "key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-keyout", key, "-out", cert, "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=IP:127.0.0.1"], check=True, stderr=subprocess.DEVNULL)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    provider.socket = context.wrap_socket(provider.socket, server_side=True)
    for srv in (lobby, provider):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"https://127.0.0.1:{provider.server_port}/v1/chat/completions"
    env = dict(os.environ, DOUG_MEMORY="", DOUG_PROVIDER="remote", DOUG_ENDPOINT=url,
               DOUG_API_KEY=credential, DOUG_MODEL="test-model", DOUG_REMOTE_LIMIT="2", DOUG_TOKEN_LIMIT="10000", DOUG_REPLY_TOKENS="48", DOUG_FORMAT="legacy")
    args = [sys.executable, sys.argv[1], f"http://127.0.0.1:{lobby.server_port}", "John"]
    events.append("chat\tdm\tJohn\tDoug\tHello from the test lobby!\t1\n")
    # An untrusted certificate must not receive a request.
    env.pop("DOUG_CA_FILE", None)
    client = subprocess.Popen(args, env=env)
    try:
        wait(1)
        assert not calls and "couldn't process" in replies[0]
    finally:
        client.terminate()
        client.wait(5)
    env["DOUG_CA_FILE"] = cert
    replies.clear()
    events[:] = ["chat\tall\tJohn\t-\tunrelated group message\t1\n",
                 "chat\tall\tJohn\t-\tDoug, what should we test together?\t2\n"]
    client = subprocess.Popen(args, env=env)
    try:
        wait(1)
        assert len(calls) == 1 and "couldn't process" not in replies[0]
        print("TLS reply", replies[0])
        events.append("chat\tdm\tJohn\tDoug\tSecond question\t3\n")
        wait(2)
        assert len(calls) == 2 and "couldn't process" in replies[1]
        assert "test together" not in str(calls[-1])
        events.append("chat\tdm\tJohn\tDoug\tThird question\t4\n")
        wait(3)
        assert "limit" in replies[2] and len(calls) == 2
        events.append("chat\tdm\tJohn\tDoug\tstatus\t5\n")
        wait(4)
        assert "Horus" in replies[3] and len(calls) == 2
    finally:
        client.terminate()
        client.wait(6)
    if not use_cpu:
        assert calls[0]["max_tokens"] == 48
        calls.clear()
        replies.clear()
        events[:] = ["chat\tall\tJohn\t-\tunrelated\t1\n",
                     "chat\tdm\tJohn\tDoug\tstatus\t2\n"]
        env.update(DOUG_FORMAT="modern", DOUG_TOKEN_LIMIT="750", DOUG_REMOTE_LIMIT="20")
        client = subprocess.Popen(args, env=env, stderr=subprocess.PIPE, text=True)
        try:
            wait(1)
            time.sleep(1.1)
            assert "Horus" in replies[0] and not calls
            events.append("chat\tdm\tJohn\tDoug\tHello!\t3\n")
            wait(2)
            assert len(calls) == 1 and calls[0]["max_completion_tokens"] == 48
            assert "max_tokens" not in calls[0]
            events.append("chat\tdm\tJohn\tDoug\t" + "x" * 350 + "\t4\n")
            wait(3)
            assert len(calls) == 1 and "limit" in replies[2]
        finally:
            client.terminate()
            _, log = client.communicate(timeout=6)
            assert "Cloud usage 127 remaining 623" in log
    provider.shutdown()
    lobby.shutdown()
