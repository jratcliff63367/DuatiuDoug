"""DuatiuDoug command line and local Agent Studio."""
import argparse
import json
import os
from pathlib import Path
import signal

from pilot.fleet import Fleet
from pilot.models import prepare, PROVIDERS


def main():
    env = os.getenv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", nargs="?", help="Game server address or lobby URL ending in /play")
    parser.add_argument("partner", nargs="?", help="Human pilot")
    parser.add_argument("--studio", action="store_true", help="Open the local browser controls")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--studio-port", type=int, default=8500)
    parser.add_argument("--download", action="store_true", help="Install optional CPU wheels and fetch the recommended GGUF")
    parser.add_argument("--players", default=1, type=int)
    parser.add_argument("--profiles", default=env("DOUG_PROFILES"))
    parser.add_argument("--provider", choices=PROVIDERS, default=env("DOUG_PROVIDER", "offline"))
    parser.add_argument("--model", default=env("DOUG_MODEL", ""))
    parser.add_argument("--port", default=env("DOUG_PORT"))
    parser.add_argument("--endpoint", default=env("DOUG_ENDPOINT"))
    parser.add_argument("--format", choices=["modern", "legacy"], default=env("DOUG_FORMAT"))
    parser.add_argument("--limit", default=env("DOUG_REMOTE_LIMIT", 50))
    parser.add_argument("--tokens", default=env("DOUG_TOKEN_LIMIT", 10000))
    parser.add_argument("--output", default=env("DOUG_REPLY_TOKENS", 48))
    parser.add_argument("--threads", default=env("DOUG_THREADS", 2))
    parser.add_argument("--memory", default=env("DOUG_MEMORY", ""))
    args = parser.parse_args()
    if args.download:
        prepare()
        if not args.studio and not args.origin:
            return
    if args.studio:
        from pilot.studio import serve
        serve(args.studio_port, args.no_browser)
        return
    if not args.origin or not args.partner:
        parser.error("Supply GAME_ORIGIN PARTNER or --studio")
    cfg = vars(args)
    cfg.update(key=env("DOUG_API_KEY", ""), ca=env("DOUG_CA_FILE"), invite=env("DUATIU_AGENT_INVITE", ""))
    if args.profiles:
        cfg["profiles"] = json.loads(Path(args.profiles).read_text(encoding="utf8"))
    elif env("DOUG_PERSONA"):
        cfg["profiles"] = [{"persona": env("DOUG_PERSONA")}]
    fleet = Fleet(cfg)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: fleet.stop.set())
    fleet.start()
    try:
        while not fleet.stop.wait(.5):
            pass
    finally:
        fleet.close()


if __name__ == "__main__":
    main()
