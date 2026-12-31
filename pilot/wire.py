"""Duatiu agent.v1 wire adapter, derived from duatiu-web/scripts/agent.py."""
import http.client
import re
from urllib.parse import urlencode, urlsplit


class AgentError(RuntimeError):
    """A rejected command or unavailable service. Never include a credential."""


def game_origin(address):
    """Accept a server origin or the lobby URL copied from a browser."""
    address = address.strip()
    if not re.fullmatch(r"(?:https://[\w.-]+|http://(?:localhost|127\.0\.0\.1))(?::[0-9]{1,5})?(?:/play)?/?",
                        address, re.ASCII | re.IGNORECASE):
        raise ValueError("Enter an HTTPS or local HTTP game address, optionally ending in /play")
    url = urlsplit(address)
    port = url.port
    if port == 0:
        raise ValueError("Enter a valid game server port")
    default = 443 if url.scheme == "https" else 80
    suffix = f":{port}" if port and port != default else ""
    return f"{url.scheme}://{url.hostname}{suffix}"


def post(origin, **fields):
    """Send one form without redirects, browser cookies or environment proxies."""
    url = urlsplit(origin)
    local = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")
    if not local and url.scheme != "https":
        raise AgentError("Use HTTPS or a loopback practice server")
    connection = (http.client.HTTPConnection if local else http.client.HTTPSConnection)(
        url.hostname, url.port, timeout=5)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if not local:
        # The public proxy requires the site's origin on both /api and /match/PORT/api.
        headers["Origin"] = f"https://{url.netloc}"
    try:
        connection.request("POST", url.path.rstrip("/") + "/api", urlencode(fields), headers)
        response = connection.getresponse()
        if response.status != 200:
            raise AgentError(f"HTTP {response.status}")
        rows = [line.split("\t") for line in response.read(2_000_000).decode().split("\n") if line]
    finally:
        connection.close()
    if not rows:
        raise AgentError("Empty response")
    if rows[0][0] == "error":
        raise AgentError(rows[0][1])
    return rows


class Agent:
    """Single-owner guest session. Poll while idle. Only expose observations to the driver."""

    def __init__(self, origin, invite=""):
        try:
            self.origin = game_origin(origin)
        except ValueError as exc:
            raise AgentError(str(exc)) from exc
        self._game = self._ticket = ""
        self._seen = [0, 0]
        reply = post(self.origin, op="agent.v1", action="connect", invite=invite)[0]
        if reply[0] != "agent":
            raise AgentError("Agent API unavailable")
        _, self._key, self.name = reply

    def close(self):
        if self._key:
            post(self.origin, op="agent.v1", action="disconnect", key=self._key)
            self._key = self._game = self._ticket = ""

    def _lobby(self, action, **fields):
        return post(self.origin, op="agent.v1", action=action, key=self._key, **fields)

    def command(self, action="poll", **fields):
        """Return structured protocol rows and only newly delivered chat. No secret-bearing rows."""
        if action not in ("poll", "create", "join", "robot", "team", "ready", "start", "chat",
                          "vote", "return", "leave", "die", "exit"):
            raise AgentError("Unsupported command")
        if not fields.keys() <= {"id", "title", "level", "gameLevel", "cap", "spectatorCap", "robot", "ready", "channel", "text", "to", "serial"}:
            raise AgentError("Unknown field")
        if self._game:
            if action not in ("poll", "chat", "die", "exit", "vote", "return"):
                raise AgentError("Return to staging first")
            control = action in ("vote", "return")
            status = self._lobby(action if control else "assembly", ticket=self._ticket,
                                 **(fields if control else {}))
            if status[0][0] != "assembly":
                self._ticket = self._game = ""
                return self.command()
            rows = post(self._game, op="agent.v1", action="poll" if control else action,
                        key=self._ticket, **({} if control else fields))
            if rows[0][0] in ("bye", "finished"):
                self._ticket = self._game = ""
                return {"state": "returning", "chat": []}
            rows.extend(r for r in status if r[0] in ("assembly", "vote"))
        else:
            rows = self._lobby(action, **fields)
            if rows[0][0] == "joining":
                return {"state": "joining", "chat": []}
            if rows[0][0] == "launch":
                _, port, self._ticket, self.room_id = rows[0]
                if not port.isdecimal() or not 1024 <= int(port) <= 65535:
                    raise AgentError("Invalid match port")
                url = urlsplit(self.origin)
                self._game = (self.origin + "/match/" + port if url.scheme == "https"
                              else f"http://{url.hostname}:{port}")
                self._seen[1] = 0
                return self.command()
        if rows[0][0] != "self":
            raise AgentError("Unexpected snapshot")
        if self._game:
            # Match processes can number their only room 1. Keep the original lobby ID.
            rows[0][2] = self.room_id
        stage = "match" if self._game else ("staging" if rows[0][2] != "0" else "lobby")
        state = {"state": stage, "chat": []}
        scope = int(bool(self._game))
        for tag, *values in rows:
            if tag != "chat":
                state.setdefault(tag, []).append(values)
                continue
            seq = int(values[-1])
            if seq <= self._seen[scope]:
                continue
            if seq > self._seen[scope] + 1:
                state["missed"] = seq - self._seen[scope] - 1
            self._seen[scope] = seq
            event = dict(id=seq, scene=stage, channel=values[0], sender=values[1],
                         to=values[2], text=values[3], ai=values[4:-1] == ["AI"])
            state["chat"].append(event)
        return state
