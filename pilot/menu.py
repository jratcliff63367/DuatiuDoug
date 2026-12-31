"""Translate complete human requests into whitelisted actions. Never parse model output."""
import re

MAPS = "Aswan Luxor Karnak Heliopolis Memphis Helwan Giza Cairo Alexandria Saqqara".split()
ROBOTS = ["Anubis", "Horus", "Sekhmet"]
HELP = ("Try join me, list rooms, join 3, create Aswan 5 8 0, robot Horus, go blue, "
        "switch teams, ready, unready, enter, return, leave or status.")


def status(view):
    team = "" if view["scene"] == "lobby" else ", " + view["team"]
    return view["scene"] + ", " + view["robot"] + team + (", ready." if view["ready"] else ".")


def parse(text, v):
    s = text.lower().strip().rstrip(".!? ")
    s = re.sub(r"^(?:hey |ok |okay )?(?:can you |could you |would you mind |would you |will you |think you could )?(?:please )?", "", s)
    s = re.sub(r",? please$", "", s)
    if s in ("who are you", "what's your name", "what is your name"):
        return "I'm " + v["name"] + ", your AI playtester."
    if s in ("what robot am i using", "which robot am i using", "what's my robot"):
        return "You're using " + v.get("partnerRobot", "an unknown robot") + "."
    if s in ("status", "where are you", "what robot are you using", "which robot are you using", "are you ready"):
        return status(v)
    if s in ("you there", "are you there", "ping"):
        return "I'm here. " + status(v)
    if s == "help":
        return HELP
    if s in ("list rooms", "what rooms are available"):
        return ", ".join(f"{r[0]} {r[1]} ({r[2]})" for r in v["rooms"][:12]) or "No rooms visible."
    if s in ("join", "join me", "join my game", "join my room", "join my match", "joining my game"):
        if v.get("partnerRoom", "0") == "0":
            return "I can't see you in a room yet."
        return dict(action="join", id=v["partnerRoom"])
    if m := re.fullmatch(r"join (?:room )?([1-9][0-9]{0,8})", s):
        return dict(action="join", id=m[1])
    if s in ("ready", "ready up", "unready", "withdraw vote", "vote to start"):
        if v["scene"] != "match":
            return "Say enter to explore. Voting happens in the arena."
        return dict(action="vote", ready=int(s not in ("unready", "withdraw vote")))
    if s in ("enter", "enter the arena", "start", "come on in", "join the arena"):
        return dict(action="start")
    if s in ("leave", "leave room", "leave the room"):
        return dict(action="leave")
    if s in ("return", "return to staging", "return to lobby", "return to the lobby"):
        return dict(action="return")
    if s in ("switch teams", "switch team", "change teams", "swap teams"):
        return dict(action="team")
    if m := re.fullmatch(r"(?:go |switch to |join the )(blue|gold)(?: team)?", s):
        return "I'm already on that team." if m[1] == v["team"].lower() else dict(action="team")
    if m := re.fullmatch(r"(?:(?:robot|select|choose|switch to|play as|pick|use) )?(horus|anubis|sekhmet)", s):
        return dict(action="robot", robot=m[1].title())
    host = re.fullmatch(r"(?:create|host|open|creating) (?:a |an )?(?:level ([1-5]) )?([a-z]+) "
                        r"(?:game|room|match)(?: (?:with|for) ([2-8]) players)?(?: at level ([1-5]))?"
                        r"(?: (?:and|with) ([0-9]{1,2}) spectators)?", s)
    if host and not (host[1] and host[4]):
        s = f"create {host[2]} {host[1] or host[4] or 1} {host[3] or 8}" + (" " + host[5] if host[5] else "")
    m = re.fullmatch(r"create ([a-z]+)(?: ([1-5])(?: ([2-8])(?: ([0-9]{1,2}))?)?)?", s)
    if m and m[1].title() in MAPS:
        result = dict(action="create", title="Doug Practice", level=MAPS.index(m[1].title()) + 1,
                      gameLevel=int(m[2] or 1), cap=int(m[3] or 8))
        if m[4]:
            result["spectatorCap"] = int(m[4])
        return result


def recall(question, history):
    m = re.fullmatch(r"what did (i|you) (?:just )?say(?: (?:about )?(.+?))?[?.! ]*", question.lower())
    if not m:
        return
    human = m[1] == "i"
    terms = set(re.findall("[a-z0-9]+", m[2] or "")) - set("my your was the is a about".split())
    for pair in reversed(history):
        text = pair[0 if human else 1]
        if not terms or terms.intersection(re.findall("[a-z0-9]+", text.lower())):
            return ("You said: " if human else "I said: ") + text
    return "I can't find that in our recent conversation."
