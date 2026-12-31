"""Launch and control real agent.v1 pilots from Chromium against a disposable Duatiu kit."""
from pathlib import Path
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from playwright.sync_api import expect, sync_playwright

runtime = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(Path(sys.argv[2]).resolve() / "scripts"))
from account import provision

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from pilot.wire import post

origin = "http://127.0.0.1:19404"
password = secrets.token_hex(18)
with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
    server = subprocess.Popen([runtime / "DuatiuLobby", "19404"], cwd=folder,
                              env=dict(os.environ, GAME_PORT="19520", DUATIU_CHAT_MODE="dictionary"))
    proc = subprocess.Popen([sys.executable, "doug.py", "--studio", "--no-browser", "--studio-port", "0"],
                            cwd=root, env=dict(os.environ, HOME=folder, USERPROFILE=folder), stdout=subprocess.PIPE, text=True)
    try:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
        page = browser.new_page()
        page.goto(proc.stdout.readline().split()[-1])
        with sqlite3.connect(Path(folder) / "duatiu.sqlite3") as db:
            provision(db, "John", password, True)
        key = post(origin, op="login", name="John", password=password)[0][1]
        post(origin, op="ops", key=key, action="limit", target="agents", detail="1")
        post(origin, op="create", key=key, title="Practice", level=1, cap=4)
        post(origin, op="ready", key=key, ready=1)
        page.fill("#origin", origin + "/play")
        page.fill("#partner", "John")
        page.fill("#players", "2")
        page.select_option("#profile", "playtest")
        page.click("#start")
        expect(page.locator("#state")).to_have_text("2 / 2 online", timeout=12000)
        for command, result in [("Join me","staging"), ("Ready","Ready"), ("Enter","match")]:
            page.select_option("#action", label=command)
            page.click("#send")
            expect(page.locator("#roster article").filter(has_text=result)).to_have_count(2, timeout=10000)
        page.click("#stop")
        expect(page.locator("#state")).to_have_text("Standby", timeout=16000)
        assert not any(row[0]=="pilot" and row[-1]=="AI" for row in post(origin, op="poll", key=key))
        print("Browser Studio to two live pilots, join, ready, enter and cleanup passed")
        browser.close()
    finally:
        proc.terminate()
        proc.wait(16)
        server.terminate()
        server.wait(10)
