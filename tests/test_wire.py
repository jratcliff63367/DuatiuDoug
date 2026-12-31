"""Exercise game origin handling against a loopback HTTPS proxy fixture."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from pilot.wire import Agent, game_origin


class GameAddressTest(unittest.TestCase):
    def test_lobby_links(self):
        for ending in ("", "/", "/play", "/play/"):
            self.assertEqual(game_origin(" https://GAME.example:443" + ending + " "), "https://game.example")
            self.assertEqual(game_origin("http://localhost:8200" + ending), "http://localhost:8200")
        for bad in ("http://game.example/play", "https://user@game.example/play", "https://game.example/api",
                    "https://game.example/play?key=secret", "https://game.example/play#x",
                    "https://game.example:65536/play", "https://game.example:0", "https://game.example/play/extra"):
            with self.subTest(address=bad), self.assertRaises(ValueError):
                game_origin(bad)

    def test_https_lobby_and_match(self):
        calls = []
        replies = {
            ("/api", "connect"): "agent\tguest-key\tDoug",
            ("/api", "start"): "launch\t8300\tmatch-key\t7",
            ("/api", "assembly"): "assembly",
            ("/match/8300/api", "poll"): "self\tDoug\t1\t0\t3",
            ("/api", "disconnect"): "bye",
        }

        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                action = form["action"][0]
                calls.append((self.path, action))
                if self.headers.get_all("Origin") != [origin] or calls[-1] not in replies:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(replies[calls[-1]].encode())

        with tempfile.TemporaryDirectory() as folder, HTTPServer(("127.0.0.1", 0), Proxy) as server:
            origin = f"https://127.0.0.1:{server.server_port}"
            cert, key = Path(folder) / "cert.pem", Path(folder) / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-keyout", key, "-out", cert, "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=IP:127.0.0.1"], check=True, stderr=subprocess.DEVNULL)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with patch.dict(os.environ, SSL_CERT_FILE=str(cert)):
                    agent = Agent(origin + "/play/")
                    self.assertEqual(agent.origin, origin)
                    self.assertEqual(agent.command("start")["state"], "match")
                    agent.close()
                self.assertEqual(calls, list(replies))
            finally:
                server.shutdown()
                worker.join()
