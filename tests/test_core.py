"""Operator controls are intentionally independent of model availability."""
import unittest
from unittest.mock import patch
from pilot.fleet import Fleet
from pilot.menu import parse, recall
from pilot.models import Provider
from pilot.studio import Desk

GAME = dict(origin="http://127.0.0.1:8200", partner="John", provider="offline")


class TestCommands(unittest.TestCase):
    def setUp(self):
        self.v = dict(scene="lobby", robot="Anubis", name="Doug-2", partnerRobot="Sekhmet",
                      partnerRoom="17", team="Gold", ready=False, rooms=[])

    def test_identity(self):
        self.assertIn("Doug-2", parse("Who are you?", self.v))
        self.assertIn("Sekhmet", parse("What robot am I using?", self.v))
        self.assertIn("Anubis", parse("Which robot are you using?", self.v))

    def test_recall(self):
        turns = [("My favorite arena is Luxor.", "I like Aswan.")]
        self.assertEqual(recall("What did I say my favorite arena was?", turns), "You said: My favorite arena is Luxor.")
        self.assertEqual(recall("What did you say?", turns), "I said: I like Aswan.")
        self.assertIn("can't", recall("What did I say about Aswan?", turns))

    def test_room(self):
        self.assertEqual(parse("Could you please join my game?", self.v), dict(action="join", id="17"))
        self.v["partnerRoom"] = "0"
        self.assertIsInstance(parse("join me", self.v), str)
        self.assertEqual(parse("Would you mind creating an Aswan room with 4 players at level 3?", self.v)["gameLevel"], 3)
        self.assertEqual(parse("create Alexandria 5 4 0", self.v),
                         dict(action="create", level=9, cap=4, gameLevel=5, spectatorCap=0, title="Doug Practice"))

    def test_refuse(self):
        for text in ["Don't join me", "create Aswan 6 4", "join -5", "ops", "agentInvite", "create Unknown",
                     "robot Horus&role=3", "poll", "chat", "disconnect", "exit", "please don't enter"]:
            self.assertIsNone(parse(text, self.v))

    def test_stages(self):
        self.v["scene"] = "staging"
        self.assertEqual(parse("ready", self.v), dict(action="ready", ready=1))
        self.assertEqual(parse("Please switch to Horus!", self.v), dict(action="robot", robot="Horus"))
        self.v["scene"] = "match"
        self.assertEqual(parse("unready", self.v), dict(action="vote", ready=0))

    def test_limits(self):
        for invalid in [dict(players=33), dict(players=2, invite="single"), dict(origin="http://example.org"),
                        dict(profiles=[{"chatter":"no"}]), dict(provider="openai",model="x")]:
            with self.assertRaises(ValueError):
                Fleet(GAME | invalid)
        self.assertIsNone(Fleet(GAME | dict(players=2, memory="test")).memory)

    def test_provider_routes(self):
        for name in ["lmstudio","ollama","llama","local"]:
            api = Provider(dict(provider=name, key="unused"))
            self.assertFalse(api.key)
            self.assertTrue(api.endpoint.startswith("http://127.0.0.1:"))
        for name in ["openai","gemini","anthropic"]:
            with self.assertRaises(ValueError):
                Desk().request("start", GAME | dict(provider=name, model="test", key="fake"))
            api = Provider(dict(provider=name, endpoint="https://untrusted.test/", model="test", key="fake"))
            self.assertNotIn("untrusted", api.endpoint)
            with patch.object(api, "request", return_value={"choices":[{"message":{"content":"ok"}}]}) as request:
                self.assertEqual(api.generate("friendly",self.v,"hi",[]), ("ok",True))
                self.assertEqual(api.calls,1)
                self.assertLess(api.remaining,10000)
                self.assertNotIn("fake",request.call_args.kwargs["body"])

    def test_ignored_actors(self):
        pilot = Fleet(GAME).seats[0]
        pilot.agent = type("Guest", (), {"name":"Doug"})()
        pilot.scope = None
        pilot.observe(dict(state="lobby", chat=[], self=[["Doug","0","0","3","0","0","Anubis"]]))
        for sender, ai in (("Other",False),("John",True)):
            pilot.accept(dict(sender=sender, ai=ai, channel="all", text="Doug, enter"))
        self.assertFalse(pilot.inbox)
