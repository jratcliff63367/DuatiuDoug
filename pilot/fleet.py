"""Each pilot owns its wire session and chat history. All seats share one bounded model worker."""
from collections import deque
import json
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from urllib.parse import urlsplit

from .menu import parse, recall, status, ROBOTS
from .models import Provider, Worker, bounded
from .wire import Agent, AgentError


def profiles(cfg, count):
    items = cfg.get("profiles") or [{}]
    if not isinstance(items, list) or not all(isinstance(p, dict) for p in items):
        raise ValueError("Expected a lineup of pilot profiles")
    lineup = []
    for i in range(count):
        p = dict(robot="", style="Playtester", chatter="social" if count == 1 else "directed",
                 persona="Friendly, curious, with dry humor.")
        p.update(items[i % len(items)])
        if (p["robot"] not in ["", *ROBOTS] or p["chatter"] not in ("social", "directed", "quiet")
                or len(p["persona"].encode()) > 320 or len(p["style"].encode()) > 48):
            raise ValueError("Invalid robot, chatter or profile text")
        lineup.append(p)
    return lineup


class Pilot:
    def __init__(self, fleet, profile, index):
        self.fleet, self.profile, self.index = fleet, profile, index
        self.commands = queue.Queue(maxsize=16)
        self.results = queue.Queue()
        self.view = {"scene": "connecting", "name": f"Seat {index+1}", "rooms": []}
        self.scope = None
        self.error = ""
        self.memory = fleet.memory
        self.namespace = json.dumps([fleet.origin, fleet.partner, fleet.api.endpoint, fleet.api.model])
        self.disk = {}
        if self.memory and self.memory.exists():
            self.disk = json.loads(self.memory.read_text(encoding="utf8"))

    def save(self):
        if not self.memory:
            return
        self.disk[self.namespace] = self.history["dm"]
        self.memory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.memory.parent) as temp:
            path = Path(temp) / "history"
            path.write_text(json.dumps(self.disk), encoding="utf8")
            path.replace(self.memory)

    def observe(self, state):
        scene = state["state"]
        me = state.get("self", [[self.agent.name, "0", "0", "0", "0", "0", ""]])[0]
        place = (scene, me[1], me[2])
        if self.scope is None or self.place != place:
            self.scope, self.place = object(), place
            self.inbox = deque()
            self.busy = False
            self.history = {k: [] for k in ("all", "team", "room", "dm")}
            self.history["dm"] = list(self.disk.get(self.namespace, []))[-6:]
            print(self.agent.name, scene, "room", me[1], "team", me[2], flush=True)
        ready = [me[0]] in state.get("confirmed", []) or state.get("vote", [["0"]])[0][0] == "1"
        view = dict(name=me[0], scene=scene, room=me[1], team=("Blue", "Gold")[int(me[2])],
                    robot=me[6], ready=ready, rooms=state.get("room", []))
        for row in state.get("pilot", []):
            if row[0].lower() == self.fleet.partner:
                view.update(partnerRoom=row[1], partnerRobot=row[3])
        self.view = view
        for event in state["chat"]:
            self.accept(event)

    def accept(self, event):
        channel, text = event["channel"], event["text"].strip()
        if event["ai"] or event["sender"].lower() != self.fleet.partner or channel not in self.history:
            return
        group = channel != "dm" and len(self.fleet.seats) > 1 and text.lower().startswith("pilots, ")
        prefix = re.match(r"(?:hey )?" + re.escape(self.agent.name) + r"[ ,:]+", text, re.I)
        if group:
            text = text[8:]
        elif prefix:
            text = text[prefix.end():]
        elif channel != "dm" and (self.fleet.api.remote or self.profile["chatter"] != "social"
                                  or re.match(r"(?:hey )?doug(?:-\d+)?[ ,:]", text, re.I)):
            return
        if text and len(self.inbox) < 8:
            self.inbox.append((channel, text, group))

    def act(self, **command):
        self.observe(self.agent.command(**command))
        if command and command.get("action") != "chat":
            self.error = ""

    def reply(self, channel, question, answer, remember=False):
        scope = self.scope
        try:
            self.act(action="chat", channel=channel, to=self.fleet.partner if channel == "dm" else "-",
                     text=answer.encode()[:500].decode(errors="ignore"))
        except AgentError:
            self.error = "Chat rejected"
            return
        if remember and self.scope == scope:
            self.history[channel] = (self.history[channel] + [(question, answer[:500])])[-6:]
            if channel == "dm":
                self.save()

    def step(self):
        self.act()
        if self.view["scene"] in ("joining", "returning"):
            return
        if not self.commands.empty():
            scope, text = self.commands.get_nowait()
            if self.scope == scope:
                self.inbox.appendleft(("operator", text, False))
        if not self.results.empty():
            scope, destination, result = self.results.get_nowait()
            if self.scope == scope:
                self.busy = False
                self.reply(*destination, *result)
                return
        for item in self.inbox:
            channel, text, group = item
            command = parse(text, self.view)
            silent = group or channel == "operator"
            if not command and self.busy and not silent:
                continue
            self.inbox.remove(item)
            if isinstance(command, dict):
                action = command["action"]
                if group and action == "create":
                    return
                scope = self.scope
                legal = {"create": ["lobby"], "join": ["lobby"], "robot": ["lobby", "staging"],
                         "vote": ["match"], "return": ["match"]}.get(action, ["staging"])
                try:
                    if self.view["scene"] not in legal:
                        raise AgentError("Unavailable in this scene")
                    self.act(**command)
                    answer = "Done. " + status(self.view)
                except AgentError as exc:
                    self.error = answer = str(exc)[:120]
                if not silent and scope == self.scope:
                    self.reply(channel, text, answer)
            elif not silent:
                answer = command or recall(text, self.history[channel])
                if answer:
                    self.reply(channel, text, answer)
                elif self.profile["chatter"] != "quiet" and self.fleet.api.kind != "offline":
                    args = (self.profile["persona"], self.view, text, self.history[channel])
                    self.fleet.worker.jobs.put_nowait((self, self.scope, args, (channel, text)))
                    self.busy = True
            return

    def run(self):
        stop = self.fleet.stop
        delay = 1
        if stop.wait(self.index * .5 / len(self.fleet.seats)):
            return
        while not stop.is_set():
            self.agent = None
            try:
                self.agent = Agent(self.fleet.origin, self.fleet.invite)
                self.fleet.invite = ""
                self.error = ""
                self.act()
                if self.profile["robot"]:
                    self.act(action="robot", robot=self.profile["robot"])
                while not stop.is_set():
                    started = time.monotonic()
                    self.step()
                    delay = 1
                    stop.wait(max(.001, .5 - (time.monotonic() - started)))
            except Exception as exc:
                self.error = str(exc)[:120] if isinstance(exc, AgentError) else type(exc).__name__
                print("Session interrupted", self.index + 1, self.error, flush=True)
            finally:
                self.scope = None
                self.view = dict(self.view, scene="reconnecting", rooms=[], ready=False)
                if self.agent:
                    try:
                        self.agent.close()
                    except Exception:
                        pass
            stop.wait(delay)
            delay = min(30, delay * 2)


class Fleet:
    def __init__(self, cfg):
        self.origin = cfg["origin"].strip().rstrip("/")
        url = urlsplit(self.origin)
        if not re.fullmatch(r"(?:https://[\w.-]+|http://(?:localhost|127\.0\.0\.1))(?::\d{1,5})?", self.origin) or url.port == 0:
            raise ValueError("Enter an HTTPS game origin or local HTTP origin without /play")
        self.partner = cfg["partner"].strip().lower()
        if not self.partner:
            raise ValueError("Enter your human pilot name")
        count = bounded(cfg.get("players", 1), 1, 32)
        self.invite = cfg.get("invite", "")
        if count > 1 and self.invite:
            raise ValueError("An invitation admits only one guest")
        self.memory = Path(cfg["memory"]) if count == 1 and cfg.get("memory") else None
        self.api = Provider(cfg)
        self.stop = threading.Event()
        self.seats = [Pilot(self, p, i) for i, p in enumerate(profiles(cfg, count))]
        self.threads = [threading.Thread(target=p.run, daemon=True) for p in self.seats]

    def start(self):
        self.worker = Worker(self.api, self.stop)
        for thread in self.threads:
            thread.start()

    def close(self):
        self.stop.set()
        deadline = time.monotonic() + 12
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        if self.api.kind != "offline":
            self.worker.thread.join(timeout=1)
