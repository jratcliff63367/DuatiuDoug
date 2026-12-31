"""Exercise the browser and CLI launcher with a disposable local lobby and catalog."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.parse import parse_qs
from playwright.sync_api import sync_playwright, expect

sessions = set()


class Lobby(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        assert self.path == "/v1/models" and not self.headers.get("Authorization")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"tester"}]}')

    def do_POST(self):
        assert self.path == "/api"
        params = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        assert params["op"] == ["agent.v1"]
        what = params["action"][0]
        if what == "connect":
            name = "Doug-" + str(len(sessions)+1)
            sessions.add(name)
            body = f"agent\tk{name}\t{name}\n"
        else:
            name = params["key"][0][1:]
            if what == "disconnect":
                sessions.remove(name)
                body = "bye\n"
            else:
                if what == "robot":
                    robots[name] = params["robot"][0]
                body = f"self\t{name}\t0\t0\t3\t0\t0\t{robots.get(name,'Anubis')}\t0\n"
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())


robots = {}
root = Path(__file__).resolve().parents[1]


def launch(home):
    return subprocess.Popen([sys.executable, "doug.py", "--studio", "--no-browser", "--studio-port", "0"],
                            env=dict(os.environ, HOME=home, USERPROFILE=home),
                            cwd=root, stdout=subprocess.PIPE, text=True)


with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(("127.0.0.1", 0), Lobby) as srv, sync_playwright() as pw:
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    proc = launch(home)
    try:
        link = proc.stdout.readline().split()[-1]
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
        p = browser.new_page(viewport={"width": 1180, "height": 940})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(link)
        expect(p.locator("#state")).to_have_text("Standby")
        assert p.evaluate("async()=> (await fetch('/status',{method:'POST'})).status") == 403
        if os.getenv("CAPTURE"):
            p.screenshot(path="/tmp/doug-studio.png", full_page=True)
        p.fill("#partner", "John")
        p.fill("#origin", f"http://127.0.0.1:{srv.server_port}/play")
        p.locator("#origin").blur()
        expect(p.locator("#origin")).to_have_value(f"http://127.0.0.1:{srv.server_port}")
        p.select_option("#provider", "openai")
        p.fill("#key", "fake-secret")
        p.fill("#model", "test")
        p.click("#start")
        expect(p.locator("#error")).to_contain_text("Confirm")
        p.click("#save")
        p.fill("#title", "Test")
        p.click("#naming button.primary")
        assert "fake-secret" not in p.evaluate("JSON.stringify(localStorage)")
        p.select_option("#provider", "ollama")
        assert not p.input_value("#key")
        p.fill("#port", str(srv.server_port))
        p.click("#list")
        expect(p.locator("#model")).to_have_value("tester")
        p.fill("#players", "3")
        p.select_option("#profile", "load")
        p.click("#start")
        expect(p.locator("#state")).to_have_text("3 / 3 online", timeout=10000)
        p.select_option("#action", label="Robot Horus")
        p.click("#send")
        expect(p.locator("#roster article").filter(has_text="Horus")).to_have_count(3)
        p.reload()
        expect(p.locator("#state")).to_have_text("3 / 3 online")
        p.click("#stop")
        expect(p.locator("#state")).to_have_text("Standby")
        assert not sessions and not errors, errors
        p.set_viewport_size({"width":375,"height":812})
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # Preserve edits even without a launch or a named save. Use a fresh
        # browser context and a completely new Studio process and token.
        p.select_option("#profile", "custom")
        p.fill("#players", "1")
        p.select_option("#provider", "embedded")
        p.fill("#threads", "5")
        p.fill("#model", "/tmp/custom.gguf")
        p.fill("#persona", "Curious pilot")
        p.check("#remember")
        p.locator("details summary").click()
        p.fill("#invite", "private-invite")
        expect(p.locator("#autosave")).to_have_text("Settings saved on this computer.")
        p.close()
        proc.terminate()
        proc.wait(timeout=20)
        saved = json.loads((Path(home) / ".local/state/duatiu-doug/studio.json").read_text())
        assert not {"key", "invite", "consent", "remember", "history"} & saved.keys()
        proc = launch(home)
        p = browser.new_page()
        p.goto(proc.stdout.readline().split()[-1])
        expect(p.locator("#autosave")).to_contain_text("Last settings restored")
        for field, value in dict(origin=f"http://127.0.0.1:{srv.server_port}", partner="John",
                                 provider="embedded", threads="5", players="1", profile="custom",
                                 model="/tmp/custom.gguf", persona="Curious pilot").items():
            expect(p.locator("#" + field)).to_have_value(value)
        expect(p.locator("#threads")).to_be_visible()
        expect(p.locator("#state")).to_have_text("Standby")
        for field in ("key", "invite"):
            expect(p.locator("#" + field)).to_have_value("")
        for field in ("consent", "remember"):
            expect(p.locator("#" + field)).not_to_be_checked()
        print("Last setup restored across Studio restart and fresh browser OK")
        browser.close()
        print("Studio authorization, provider consent, profiles, catalog, launch, controls, reload and cleanup OK")
    finally:
        proc.terminate()
        proc.wait(timeout=20)
        srv.shutdown()
