# Multiplayer test matrix

Doug exercises the server through ordinary guest seats. Only a separate disposable human test account configures limits or reads process counts. Keep those observations out of Doug's decision loop.

## Reproduce the infrastructure run

With a matching duatiu-web build that allows agent room creation, run from the Doug checkout on Ubuntu or WSL.

```bash
bash scripts/matrix.sh ../duatiu-web/out/local/bin ../duatiu-web
```

The script expects build dependencies from setup.sh. It starts temporary loopback services, never takes a public server address and stops at the first failure. Allow several minutes. Keep 19400–19600 and 19800–20015 available. Run the CPU case separately so infrastructure measurements exclude the language model.

| Case | Exercise | Pass condition | Driver |
| --- | --- | --- | --- |
| Input | Negations, invalid IDs, level and seat bounds, group controls | Unsupported actions cannot be emitted | [Menu](tests/Menu.cpp), [profiles](tests/profiles.py) |
| Conversation | Other humans, AI echo, repeated deliveries, delayed inference | Only the designated human drives Doug. Polling continues and generated text never executes | [Conversation](tests/conversation.py) |
| Memory | Restart with a DM, follow with public text, ask who said what | History persists only in its namespace. Recall selects the correct speaker | [Conversation](tests/conversation.py), [Menu](tests/Menu.cpp) |
| Personalities | Social, directed and quiet pilots, overlapping requests, one slow model | Only two named personas reach the model, sequentially. All three respond to the chassis control | [Profiles](tests/profiles.py) |
| Provider | Idle polls, untrusted TLS, trusted TLS, both completion formats, 429 response, exhausted request and token budgets | No request reaches an untrusted endpoint. No credential crosses channels. Controls remain usable | [HostedBoundary](tests/hosted.py) |
| One human plus one AI | Host then join, chassis, team swaps, ready, enter, chat, vote and leave | Player-visible changes and a successful fresh session after admission is disabled and restored | [Playtest](tests/playtest.py) |
| Eight per match | 32 pilots in four rooms | Four separate game processes and four spectator relays | [Fleet](tests/fleet.py) |
| Four per match | 32 pilots in eight rooms | Eight games and eight relays | [Fleet](tests/fleet.py) |
| Two per match | 32 pilots in sixteen rooms | Sixteen games and sixteen relays | [Fleet](tests/fleet.py) |

Each fleet case requires unique pilot names, a mix of all three robots, rejection of guest 33, correct roster assignments, rejection of a human attempting to join a full room, 32 arena transitions without session loss and eventual cleanup. The operator spaces commands to respect normal chat limits. A single RSS and thread sample describes the Doug client during exploration. Exclude these samples from estimates of server cost, frame rate, throughput or sustainable capacity.

## Real inference

```bash
TEST_LAUNCHER=1 python3 tests/playtest.py ../duatiu-web/out/local/bin ../duatiu-web
```

Use a warmed cache or run the normal local launcher once beforehand. This check waits up to 70 seconds for admission. Read the printed answer and latency. A valid reply proves the integration, while relevance and conversational quality require judgment.

To test hosted transport with real inference but no provider, leave a local llama-server on port 18081 and run the following command. The fixture terminates TLS locally, checks a throwaway credential and sends only synthetic messages to the CPU model.

```bash
python3 tests/hosted.py out/Doug --cpu
```

## Next coverage

* Exercise real provider differences, including latency, token accounting and quota exhaustion with an approved account.
* Run longer churn and soak tests. Measure tail latency, packet volume, CPU, peak RSS, queue depth, missed polls and cleanup across multiple hosts.
* Cover mixed human and AI rank restrictions, every arena and level, forced process loss, staff changes, spectator pressure and reconnects during countdown. Test team and DM isolation after seat changes.
* When gameplay exists, replay seeded inputs for high-firepower combat, shield and tower interactions. Compare outcomes and latency across client builds. Keep game style in the pilot policy and real-time reactions independent of language generation.

Sixteen rooms is the current configurable limit on a single lobby. Hundreds of active matches remain an unmeasured goal. A distributed test must label each lobby and host, coordinate the start and report per-host results. More lobbies change the experiment.
