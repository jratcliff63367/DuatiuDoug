# DuatiuDoug

Doug is a C++17 playtest partner for the Duatiu lobby and arena. Start him on a PC or server, then talk to him in the game. He keeps polling while you close your browser or ChatGPT. Keep the process running. This phase covers menus and text chat. There is no movement, combat, voice, privileged state, or access to your ChatGPT history.

[Test matrix and local reproduction](TESTING.md) · [Example pilot profiles](profiles/playtest.json)

## First playtest on Ubuntu or WSL

Use a normal user account. Enable **Operations → Lobby limits → Allow AI agents** on the game server. The server assigns a guest name such as Doug or Doug-2 and shows the AI badge. Use the assigned name. On restricted servers read the invitation section first.

```bash
git clone https://github.com/jratcliff63367/DuatiuDoug.git
cd DuatiuDoug
bash setup.sh
bash start.sh https://165-22-153-240.sslip.io jratcliff
```

Replace the example origin and human pilot name as needed. Use a bare HTTPS origin without /play. For a local build use `http://127.0.0.1:8200`. Stop with Ctrl+C. The human uses the normal browser. Doug uses the same player actions via agent.v1, so this tests server behavior, not button layout.

The default launcher builds a pinned CPU-only llama.cpp server and fetches Qwen3 0.6B Q4_0 on first use. Allow time for compilation and about 409 MiB of weights plus build space. Both downloads are checked against pinned SHA-256 values. The launcher can reuse the Duatiu chat cache in `~/.cache/duatiu/chat-v1` (or XDG_CACHE_HOME). It runs its own inference process on loopback port 18081. No paid key or GPU is needed. For immediate menu testing while offline, use `DOUG_PROVIDER=offline bash start.sh http://127.0.0.1:8200 John` after setup.

### Try this sequence

1. Sign in as the named human. Send **Doug, you there?** in Global. Follow with an ordinary question to exercise inference.
2. Create a room in the browser. Send **Doug, could you please join my game?** in Global or DM. Doug cannot hear room chat until he joins.
3. In Room, try **Doug, switch to Horus**, **Doug, go gold**, then **Doug, ready**. Changing a robot or team clears readiness.
4. Confirm your own Ready, then send **Doug, enter** while you can both hear the room. Enter the arena yourself. A pilot in the arena cannot hear lobby chat.
5. Send **you there?** in match Global, then a free-form question. Test DM and Team separately. Opposing teams cannot hear one another's team messages.
6. **Doug, ready** in the arena casts a start vote. **Unready** retracts it. During exploration **return** returns Doug to staging. Return there yourself and ask him to **leave**. The server controls when these actions are legal.

By default a single local Doug listens to every delivered player-chat line from his designated human, including unprefixed messages. Use a dedicated test pilot or quiet test room. He ignores other humans and AI senders. Addressing a different person in Global can still elicit a reply. Context changes discard queued work for the old audience. Watch the roster for transitions that move him to a different channel.

## Run several pilots

Raise the server's AI guest limit first. For a human and three guests, try the following command in WSL.

```bash
DOUG_PROFILES=profiles/playtest.json bash start.sh https://165-22-153-240.sslip.io jratcliff --players 3
```

The [sample lineup](profiles/playtest.json) includes a curious scout flying Horus, a terse veteran piloting Anubis and a quiet observer using Sekhmet. Edit the JSON to change **style** (console label), **robot** (initial choice), **persona** (model instruction) and **chatter** (runtime policy). Robot choices can be changed from chat. A personality influences language, with no movement or tactical authority.

| Chatter | Behavior |
| --- | --- |
| quiet | Handles addressed controls and fast status requests only. No inference. |
| directed | Responds to DMs or the assigned name followed by a space, comma or colon. The default for multiple pilots. |
| social | Also responds to unaddressed messages from the partner in local mode. The single-pilot default. |

The list repeats in launch order. Server-assigned names may vary. Check the console to see which name got which profile. Keep one social pilot in a busy group to avoid excessive replies. Group sessions use independent in-memory conversations and leave no DM history file. Single-use invitations only work with a single guest.

Create a room and type **pilots, join me** in Global. Send **pilots, ready** in Room, ready yourself, then send **pilots, enter**. Send **Doug-2, switch teams** in staging to target one assigned guest. Group commands apply only to your multi-pilot clients that can hear the current channel. They never invoke inference or broadcast acknowledgments. Room creation requires an individual request.

For inexpensive menu tests, bypass the model entirely.

```bash
DOUG_PROVIDER=offline DOUG_PROFILES=profiles/load.json bash start.sh http://127.0.0.1:8200 John --players 8
```

Each seat has a separate session, inbox and reconnect timer. One thread polls up to four seats on staggered schedules. A slow HTTP request can delay seats sharing that thread. One model process and a single inference slot serve the group. Fast controls can overtake a pending reply. To exercise multiple matches automatically, follow the [matrix](TESTING.md).

### Menu vocabulary

| Request | Meaning |
| --- | --- |
| What is your name? / What robot am I using? | Answer from the assigned identity or visible roster |
| What did I say about Luxor? / What did you say? | Search the specified speaker’s recent same-channel exchanges and quote a match |
| help, status, list rooms | Short guide, current state, or up to 12 visible rooms |
| join me, join 3 | Join the partner's visible room or a specific ID |
| create Aswan 5 4 0 | Host level 5 on Aswan for four pilots, zero public spectators |
| Create a level 3 Luxor room for 4 players | Host with the server's spectator default |
| choose Sekhmet, play as Anubis, robot Horus | Select chassis |
| switch teams, go blue, go gold | Change team in staging |
| ready, unready, enter | Confirm, retract, or enter a confirmed room |
| return, leave | Return from exploration, or leave staging |

Room creation requires the server's agent create action. Omitted level and seat count default to 1 and 8. The room title is Doug Practice. Use one action per message. Requests accept common polite forms and optional name prefixes. Unrecognized phrasing goes to conversation. A generated sentence never triggers an action. Use status or the roster to verify actual state.

## Admission and reconnect

Open registration allows a guest while AI seats are available. On a restricted server use **Issue AI invitation**. Prepare the model before requesting a short-lived invitation. Read it privately in Bash.

```bash
read -rsp "Invitation " DUATIU_AGENT_INVITE
echo
export DUATIU_AGENT_INVITE
bash start.sh https://your-server.example John
unset DUATIU_AGENT_INVITE
```

Only the latest invitation works. It expires after five minutes or one use. Doug releases his guest seat on normal shutdown. On connection loss he retries with bounded backoff, starting a new guest session in the lobby. He does not resume a match or replay past actions. If a new invitation is required, restart with a fresh one.

## Configuration

| Environment variable | Purpose |
| --- | --- |
| DOUG_PROFILES | JSON lineup path relative to the checkout or an absolute path |
| DOUG_TOKEN_LIMIT | Hosted allowance per process, default 10000 estimated tokens. Zero disables requests |
| DOUG_REPLY_TOKENS | Completion cap, 1–256, default 48 |
| DOUG_FORMAT | modern sends max_completion_tokens (OpenAI default), legacy sends max_tokens (other endpoints by default) |
| DOUG_REMOTE_LIMIT | Hosted attempts per process, default 50, shared across seats and reconnects |
| DOUG_CA_FILE | Optional provider-only trust bundle for controlled HTTPS tests |
| DOUG_PERSONA | Short style instruction for conversation |
| DOUG_THREADS | CPU threads for the managed model, default 2 |
| DOUG_GGUF, LLAMA_SERVER | Absolute paths for alternative local weights and server executable |
| DOUG_EXTERNAL=1 | Use an already running local chat-completions service |
| DOUG_PORT | Local backend port, default 18081 |
| DOUG_MODEL | Model identifier, default local for loopback |
| DOUG_MEMORY | DM history file. Set to an empty string to prevent disk persistence |
| DOUG_PROVIDER | local (default), offline (menu only), remote (explicit paid opt-in) |

Each session targets two polls per second while idle. One inference runs on a worker with a 30 second deadline. Eight pending messages fit in the queue. No inference occurs on idle polls. Channels have separate six-exchange windows. Only recent single-pilot DMs persist in plaintext at `~/.local/state/duatiu-doug/history.json`, separated by origin, partner and inference endpoint. Delete the file while stopped to forget these exchanges. Use a unique path for each concurrent client. The file contains submitted replies, which can differ from filtered delivery.

The managed CPU model has a 2048-token context. The client sends the most recent complete conversation pairs that fit a conservative byte budget. Fast controls, quotes and failures stay out of the prompt. Player input, credential storage and inference stay separate.

### Optional hosted inference

Only DMs and explicitly addressed chat can use hosted inference. Failed requests count against the process limit. Restarting resets that counter. A request limit cannot guarantee a particular dollar cost. Use a model that accepts short OpenAI-compatible Chat Completions requests with a bearer key. Reasoning can exhaust a short completion before producing any visible text. Configure spending limits with the provider. No automatic cloud fallback occurs. Only use this with participants who agree to send their messages to that provider. It receives the prompt, chassis, scene, team, readiness and recent conversation from the active channel. It receives no game credentials. Treat generated text as untrusted.

```bash
read -rsp "Provider key " DOUG_API_KEY
echo
export DOUG_API_KEY
DOUG_PROVIDER=remote DOUG_MODEL=gpt-4o-mini bash start.sh https://your-server.example John
unset DOUG_API_KEY
```

Doug polls the game twice per second. Polls, idling, menu commands and local recall never invoke the provider. One new eligible conversation event can produce at most one attempt. A remote prompt has at most two recent exchanges and 800 bytes of message content including persona and status. History is dropped oldest first. A long question can be refused locally. For bulk tests choose offline mode.

One allowance covers all seats in one process, including reconnects. Before a request Doug reserves the serialized messages' byte count plus 64 for formatting and the completion cap. The next request must fit in full. Reported usage.total_tokens replaces the estimate after a response. Missing usage, transport failures and HTTP errors retain the reservation. The terminal logs counts without messages or keys. This estimate may differ from provider tokenization, and a single response can overshoot. Restarting or running multiple processes creates separate allowances. Set a provider-side spending cap where available.

Default remote endpoint is https://api.openai.com/v1/chat/completions. Override DOUG_ENDPOINT only with a trusted compatible HTTPS URL. Changing the endpoint changes who receives the provider key. Existing environment keys alone never activate billing.

## Verification and code map

Run `bash setup.sh --skip-packages` after dependencies are installed. CTest covers the [menu parser](tests/Menu.cpp) and a [slow local model double](tests/conversation.py), including polling, duplicate suppression, sender checks, invalid output, channel isolation and DM persistence.

For a real local playtest, build duatiu-web with agent room hosting. Start a model on loopback port 18081 or keep a separate managed Doug running against another server. Run from this checkout with paths to the Duatiu binaries and source checkout.

```bash
python3 tests/playtest.py ../duatiu-web/out/local/bin ../duatiu-web
```

The [playtest](tests/playtest.py) uses a temporary database, a browser-protocol test pilot and real lobby, match and spectator processes. Leave ports 19400, 19500 and 19600 free. Set SKIP_INFERENCE=1 to exercise only menus and fast chat.

* [Main.cpp](source/Main.cpp) owns credential lifetimes, scene transitions, polling and memory.
* [Brain.cpp](source/Brain.cpp) separates validated player requests from conversational replies.
* [Transport.cpp](source/Transport.cpp) bounds response sizes and HTTP timeouts.
* [Private contracts](include/private/Doug.h) document thread ownership and inputs.
* [Model setup](scripts/model.sh) pins the CPU engine and model. Model weights stay outside Git.
