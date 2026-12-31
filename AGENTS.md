# DuatiuDoug engineering rules

Read README.md first. Branch from current main. Submit changes via a pull request with test evidence and pending checks. Leave merging to John.

- Keep the application in Python and browser assets in studio/. Use ordinary Python packages for optional native inference. Keep weights, package installs, credentials, histories and logs out of Git.
- The pilot uses agent.v1 only. Give it no administrator, spectator or developer access. Keep the human and operator paths confined to test fixtures.
- Only parse operator or authorized partner requests as menu actions. Treat generated content as chat data. Keep credentials and unrelated conversations out of prompts.
- Require explicit hosted inference selection. Maintain per-session budgets across all seats and reconnects. Keep network polling independent of model generation.
- Follow TESTING.md. Distinguish doubles, disposable services, actual model execution and paid-provider coverage.
