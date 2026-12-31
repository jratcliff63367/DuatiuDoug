# Verification

Use a clean shell with no Doug configuration variables. From the root run the following. The TLS fixture needs the OpenSSL CLI. Only the browser tests need Playwright.

```sh
python -m unittest discover tests -v
python tests/conversation.py doug.py
python tests/profiles.py doug.py
python tests/hosted.py doug.py
python -m pip install playwright
python -m playwright install chromium
python tests/studio.py
```

These cover menu and recall contracts, delayed chat, isolated memories, profile targeting, a shared inference slot, synthetic TLS credentials, failure accounting and browser launching. No paid keys are needed. Set CHROME to use an existing Chromium executable.

## Disposable local services

Run from Linux or WSL. Build the companion game with agent hosting enabled. Replace the runtime and checkout paths below as needed. No public server address is accepted. Keep ports 19400–19650 and 19800–20015 free. Only a disposable human fixture provisions an administrator and checks process counts.

```sh
runtime=../duatiu-web/out/local/bin
game=../duatiu-web
python tests/studio_live.py "$runtime" "$game"
SKIP_INFERENCE=1 TEST_PROVIDER=offline python tests/playtest.py "$runtime" "$game"
for size in 8 4 2; do python tests/fleet.py "$runtime" "$game" "$size" || break; done
```

Each fleet case launches 32 scripted guests, rejects a 33rd, fills a different number of rooms and checks all 32 match entries, spectator processes and cleanup. This exercises admission and sessions only. It does not measure sustained combat or simultaneous model generation.

## Actual model

```sh
python doug.py --download
TEST_PROVIDER=embedded python tests/playtest.py "$runtime" "$game"
```

Allow extra time for model loading on slower CPUs. To exercise an external OpenAI-compatible local CPU service, start llama-server on loopback port 18081 and run both checks below. The second routes a successful TLS fixture request to the local model and simulates provider failures. Neither calls a paid service.

```sh
python tests/playtest.py "$runtime" "$game"
python tests/hosted.py doug.py --cpu
```

Only run a real cloud comparison with a dedicated test key, consenting partner and provider-side spending controls. Verify model availability first. Compare addressed messages, idle calls, failed requests and remaining allowance. Confirm no inference from group commands or another person’s chat.
