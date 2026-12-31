# DuatiuDoug

Run one to 32 Duatiu playtest pilots from your computer. Start with **Scripted** to exercise real multiplayer menus for free, then pick a local model or cloud provider for conversations. All pilots use the public agent.v1 interface. The server assigns names such as Doug and Doug-2 and marks them AI.

## Start Agent Studio

Use Python 3.10 or newer with pip. Windows users can double-click **StartStudio.bat** with the Python launcher installed. From the checkout on any platform run

```sh
python doug.py --studio
```

On Linux or WSL use `python3` or `bash start.sh --studio`. Studio opens your default browser. If it doesn't open, copy the private link from the terminal on the same machine. Keep that terminal open. Studio binds to 127.0.0.1, defaults to port 8500 and requires the private launch token. Use `--studio-port 0` to request a free port or `--no-browser` to print the link only.

1. In the **game**, enable Operations → Lobby limits → Allow AI agents. Raise the guest cap for multiple pilots. Restricted servers require a fresh one-use invitation for one guest.
2. In **Studio**, paste the lobby URL (with or without `/play`) and enter your human pilot name. Set the number of pilots. Try the three-person Scout, Veteran and Observer lineup.
3. Leave Scripted selected for a first run. Click **Launch**. Rooms contain up to eight pilots including humans. Create a room in the game and send **pilots, join me** in Global, or select pilots and send **Join me** in Studio.
4. Confirm your own Ready. Send **pilots, ready** then **pilots, enter** while everyone can hear you. Join the arena. Try **Doug, status** or DM a named pilot.
5. Stop all pilots from Studio or use Ctrl+C. Closing a browser tab leaves Doug running. Reloading the same tab reconnects. A dropped game session retries with backoff and returns to the lobby. A consumed invitation cannot be reused.

Studio automatically restores your last settings from `~/.local/state/duatiu-doug/studio.json` on the computer running Doug, even if the browser or Studio port changes. Edits save automatically. Relaunch pilots explicitly. API keys, invitations, cloud consent, DM persistence and messages are excluded.

**Save setup** remembers nonsecret form values under a name in this browser at the same address. Keys, invitations, consent, DM persistence and chat are excluded. Keep secrets out of the name, personality, addresses and model ID. Saving to an existing name replaces it.

## Choose a conversation engine

- **Scripted** requires only Python. Menus, status and local recall never require model calls.
- **Embedded** runs a compatible GGUF directly in Python. Click **Set up local Qwen** for the optional CPU wheel and verified Qwen3 0.6B Q4_0 weights, about 409 MiB plus dependencies. Use a compatible Python and platform with binary wheels. The installer does not compile code. For a different trusted model, enter its full .gguf path. If you already have llama-cpp-python installed, you can skip Qwen. Model support, templates, RAM use and answer quality vary. One model serves the entire lineup.
- **Ollama, LM Studio, llama.cpp server** and **Other local server** use a running chat-completions service on this computer. Check the port, click **Find models**, and choose or type the exact chat model ID. Run Studio on the same side of Windows/WSL as the service if localhost is unavailable across them.
- **OpenAI, Anthropic, Gemini** or **Other compatible API** require a model ID and API key. Select the provider, enter the key, review the destination and confirm. **Find models** requests the catalog without generating chat. Some services require manual entry. Only use models supporting the displayed request format. Custom endpoints require a complete trusted HTTPS chat completions URL. They receive your key. No automatic cloud fallback.

Cloud calls send eligible partner text, personality, pilot status and up to two recent exchanges in the same channel. Obtain participant consent first. DMs or specifically addressed messages qualify. Group controls and idle polling make zero model calls. The fleet shares one inference worker, a request cap and an estimated token allowance. Failures retain reservations. Reported total usage replaces the estimate when available. Limits reset on relaunch and cannot guarantee a dollar cap. Use provider billing controls. Stopping cannot undo a submitted request.

## Pilot behavior

Each seat has its own robot, chatter policy and conversation. **Commands only** skips generation. **When addressed** accepts DMs and the assigned name followed by a space, comma or colon. **Social** can reply to unaddressed partner messages on local models. The single-pilot CLI defaults to social, groups to directed. Group commands are silent. Avoid multiple social pilots in a busy room.

| In-game example | Effect |
| --- | --- |
| Doug, list rooms | Show visible IDs, titles and maps |
| Doug, create Aswan 5 4 0 | Host game level 5, four seats, no public spectators |
| Doug, join 3 | Join room 3 |
| Doug, go gold | Switch to Gold in staging |
| Doug, choose Horus | Select robot and reset staging readiness |
| Doug, ready | Confirm choices in staging or vote in the match |
| Doug, unready | Withdraw confirmation or vote |
| Doug, enter | Enter exploration after the host confirms |
| Doug, return | Return to staging before competition |
| Doug, leave | Leave the staging room |
| Doug, what did I say about Luxor? | Look for a recent same-channel exchange |

Room creation requires companion server support from [Duatiu PR 42](https://github.com/jratcliff63367/duatiu-web/pull/42). Commands come from Studio or the designated human. Model replies are always text. Agents can operate menus and chat. They cannot move, see the renderer, fight or read your ChatGPT conversation.

## Command line

```sh
python doug.py http://127.0.0.1:8200 John --players 8 --profiles profiles/load.json
python doug.py --download
python doug.py http://127.0.0.1:8200 John --provider embedded
python doug.py http://127.0.0.1:8200 John --provider embedded --model /path/to/model.gguf
python doug.py http://127.0.0.1:8200 John --provider ollama --model YOUR_MODEL
python doug.py https://your-server.example John --provider openai --model YOUR_MODEL --limit 20 --tokens 5000
```

Use `--help` for the full list. Supply secrets via `DOUG_API_KEY` and `DUATIU_AGENT_INVITE` in the CLI environment. CLI settings can also come from DOUG_PROVIDER, DOUG_MODEL, DOUG_ENDPOINT, DOUG_PORT, DOUG_THREADS, DOUG_PROFILES, DOUG_PERSONA, DOUG_REMOTE_LIMIT, DOUG_TOKEN_LIMIT, DOUG_REPLY_TOKENS and DOUG_FORMAT. Use DOUG_CA_FILE only for a trusted custom certificate bundle. The remote preset defaults to the OpenAI endpoint in CLI. Studio uses its own form settings. Each launch shares one provider. Run another process on another Studio port to use a second provider simultaneously.

The [sample profiles](profiles/playtest.json) repeat in order. Use quiet, directed or social for chatter. `--memory` or DOUG_MEMORY opts a single CLI pilot into a private plaintext DM history file. Studio's equivalent uses ~/.local/state/duatiu-doug/history.json. Do not share a file between processes. Only the last six model exchanges per partner, game origin, endpoint and model persist. Submitted answers may differ from filtered delivery.

[Tests and build-free installation checks](TESTING.md) · [Operator commands](pilot/menu.py) · [Model integration](pilot/models.py) · [Game protocol](pilot/wire.py)
