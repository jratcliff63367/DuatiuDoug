"""Exercise 32 distinct AI guests in multiple real matches on disposable loopback services."""
from collections import Counter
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

root = Path(__file__).resolve().parents[1]
port = 19800
password = secrets.token_hex(24)
size = int(sys.argv[3]) if len(sys.argv) > 3 else 8
if size not in (2, 4, 8):
    raise SystemExit("Team-independent room size must be 2, 4 or 8.")
matches = 32 // size
commands = 0


def send(op, **values):
    """Exercise the human interface. Never give a guest the test administrator's credentials."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/api", urlencode(dict(op=op, **values)))
    result = [r.split("\t") for r in conn.getresponse().read().decode().splitlines()]
    conn.close()
    return result


def until(check, seconds=15):
    """Wait for evidence in a player snapshot within a bounded interval."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        rows = send("poll", key=key)
        if check(rows):
            return rows
        time.sleep(.25)
    raise AssertionError("Timed out awaiting player-visible fleet state")


def say(text, to=None):
    """Send a room control through regular, rate-limited human chat."""
    global commands
    if commands and commands % 9 == 0:
        time.sleep(10.5)
    commands += 1
    rows = send("chat", key=key, channel="dm" if to else "all", to=to or "-", text=text)
    assert rows[0][0] == "self", rows[0][0]


def roster(rows):
    return [r for r in rows if r[0] == "pilot" and r[-1] == "AI"]


with tempfile.TemporaryDirectory() as folder:
    server = subprocess.Popen([runtime / "DuatiuLobby", str(port)], cwd=folder,
                              env=dict(os.environ, GAME_PORT="19900", DUATIU_CHAT_MODE="dictionary"))
    fleet = None
    try:
        time.sleep(.6)
        with sqlite3.connect(Path(folder) / "duatiu.sqlite3") as db:
            provision(db, "John", password, True)
        key = send("login", name="John", password=password)[0][1]
        for setting, value in (("maxAgents", 32), ("matches", matches), ("agents", 1)):
            assert send("ops", key=key, action="limit", target=setting, detail=value)[0][0] == "saved"
        output = Path(folder) / "pilot.log"
        env = dict(os.environ, DOUG_PROVIDER="offline", DOUG_PROFILES="profiles/load.json", DUATIU_AGENT_INVITE="")
        with output.open("w") as stream:
            fleet = subprocess.Popen([sys.executable, "doug.py", f"http://127.0.0.1:{port}", "John",
                                      "--players", "32"], cwd=root, env=env, stdout=stream, stderr=stream)
        rows = until(lambda rs: len(roster(rs)) == 32 and
                     sorted(Counter(r[4] for r in roster(rs)).values()) == [10, 11, 11])
        names = sorted(r[1] for r in roster(rows))
        assert len(set(names)) == 32
        assert send("agent.v1", action="connect")[0][0] == "error"
        print("32 guests, three chassis and cap rejection passed", flush=True)
        for i in range(matches):
            arena = ("Aswan", "Luxor", "Karnak", "Alexandria")[i % 4]
            say(f"create {arena} {i%5+1} {size} 0", names[i*size])
        rows = until(lambda rs: len([r for r in rs if r[0] == "room"]) == matches)
        rooms = {r[7]: r[1] for r in rows if r[0] == "room"}
        # Stagger operator commands below ten per ten seconds. Use the server's actual room IDs.
        for i, name in enumerate(names):
            if i % size:
                say("join " + rooms[names[i//size*size]], name)
        rows = until(lambda rs: len([r for r in rs if r[0] == "room" and r[4] == str(size)]) == matches)
        assert all(r[2] == rooms[names[names.index(r[1])//size*size]] for r in roster(rows))
        assert send("join", key=key, id=rooms[names[0]])[0][0] == "error"
        print(f"{matches} isolated rooms at capacity, extra human rejected", flush=True)
        say("pilots, ready")
        time.sleep(2)
        say("pilots, enter")
        until(lambda rs: sum(r[0] == "room" and r[6] == "1" for r in rs) == matches)
        until(lambda rs: output.read_text().count("match room ") == 32)
        time.sleep(4)
        assert "Session interrupted" not in output.read_text()
        stats = send("ops", key=key, action="stats")
        assert len([r for r in stats if r[0] == "process" and int(r[5]) > 0]) == matches
        print(f"32 match entries, {matches} game processes and {matches} spectator relays passed")
        print([line for line in Path(f"/proc/{fleet.pid}/status").read_text().splitlines()
               if line.startswith(("VmRSS:", "Threads:"))])
        fleet.terminate()
        assert fleet.wait(20) == 0
        until(lambda rs: not roster(rs) and not any(r[0] == "room" for r in rs))
        print("All guest seats and rooms released")
    except Exception:
        if fleet:
            print(output.read_text()[-1800:])
        raise
    finally:
        if fleet and fleet.poll() is None:
            fleet.terminate()
            fleet.wait(20)
        server.terminate()
        server.wait(10)
