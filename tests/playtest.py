"""Exercise real Duatiu binaries with a disposable browser-protocol partner and CPU model."""
import http.client
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode

runtime = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(Path(sys.argv[2]).resolve() / "scripts"))
from account import provision

doug = Path(__file__).resolve().parents[1] / "out/Doug"
port = 19400
password = secrets.token_hex(24)


def post(op, key="", dest=port, **args):
    """Send the same player form as the browser."""
    conn = http.client.HTTPConnection("127.0.0.1", int(dest), timeout=10)
    conn.request("POST", "/api", urlencode(dict(op=op, key=key, **args)))
    rows = [line.split("\t") for line in conn.getresponse().read().decode().splitlines()]
    conn.close()
    assert rows and rows[0][0] != "error", rows[0][:2]
    return rows


def wait_for(condition, limit=12):
    """Wait for an observed server transition with a monotonic deadline."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        for row in post("poll", key, dest):
            if condition(row):
                return row
        time.sleep(.2)
    raise AssertionError("No expected player-visible event")


def say(text, channel="all"):
    """Address Doug as the authenticated pilot."""
    post("chat", key, dest, channel=channel, text=text, to="Doug")


def start():
    """Run the real client without storing any login or API key in the repository."""
    launch = ["bash", doug.parents[1] / "start.sh"] if os.getenv("TEST_LAUNCHER") else [doug]
    return subprocess.Popen([*launch, f"http://127.0.0.1:{port}", "John"],
                            env=dict(os.environ, DOUG_MEMORY=str(Path(folder) / "history.json"),
                                     DOUG_PROVIDER="local"))


def stop(proc):
    proc.terminate()
    proc.wait(40)


with tempfile.TemporaryDirectory() as folder:
    server = subprocess.Popen([runtime / "DuatiuLobby", str(port)], cwd=folder,
                              env=dict(os.environ, GAME_PORT="19500", DUATIU_CHAT_MODE="dictionary"))
    client = None
    try:
        time.sleep(.6)
        with sqlite3.connect(Path(folder) / "duatiu.sqlite3") as db:
            provision(db, "John", password, True)
        dest = port
        key = post("login", name="John", password=password)[0][1]
        post("ops", key, action="limit", target="agents", detail=1)
        client = start()
        pilot = lambda r: r[:2] == ["pilot", "Doug"] and r[-1] == "AI"
        wait_for(pilot, 70)
        say("Doug, create Aswan 5 4 0")
        room = wait_for(lambda r: r[0] == "room" and r[7] == "Doug")
        assert room[3] == "Aswan" and room[5] == "4" and room[9] == "5"
        say("Doug, leave")
        wait_for(lambda r: pilot(r) and r[2] == "0")
        post("create", key, title="Practice", level=1, cap=4)
        say("Could you please join my game?", "dm")
        wait_for(lambda r: pilot(r) and r[2] != "0")
        say("Doug, robot Horus", "room")
        wait_for(lambda r: pilot(r) and "Horus" in r)
        say("switch teams", "room")
        wait_for(lambda r: pilot(r) and r[3] == "0")
        say("switch teams", "room")
        wait_for(lambda r: pilot(r) and r[3] == "1")
        say("ready", "room")
        wait_for(lambda r: r[:2] == ["confirmed", "Doug"])
        post("ready", key, ready=1)
        say("enter", "room")
        wait_for(lambda r: r[0] == "room" and r[6] == "1")
        post("start", key)
        launch = wait_for(lambda r: r[0] == "launch")
        lobby_key = key
        dest, key = launch[1:3]
        wait_for(pilot)
        say("you there?")
        wait_for(lambda r: r[:3] == ["chat", "all", "Doug"] and "I'm here" in r[4])
        if not os.getenv("SKIP_INFERENCE"):
            t = time.monotonic()
            say("Hey Doug, what should we test together today?", "dm")
            row = wait_for(lambda r: r[:3] == ["chat", "dm", "Doug"], 38)
            print("Model reply", round(time.monotonic()-t, 2), row[4], flush=True)
            assert "couldn't process" not in row[4]
            assert (Path(folder) / "history.json").exists()
        say("ready")
        wait_for(lambda r: r[:3] == ["chat", "all", "Doug"] and "ready." in r[4])
        say("return")
        wait_for(lambda r: r[:2] == ["pilot", "John"])
        time.sleep(1)
        post("return", lobby_key, ticket=key)
        dest, key = port, lobby_key
        wait_for(pilot)
        say("leave")
        wait_for(lambda r: pilot(r) and r[2] == "0")
        post("ops", key, action="limit", target="agents", detail=0)
        time.sleep(2)
        post("ops", key, action="limit", target="agents", detail=1)
        wait_for(pilot)
        print("Live lobby, room hosting, join, robot, teams, launch, chat, vote, return and reconnect passed.")
    finally:
        if client:
            stop(client)
        stop(server)
