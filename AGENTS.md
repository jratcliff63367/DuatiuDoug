# DuatiuDoug engineering rules

Read README.md first. Branch from current main. Submit every change via a pull request with test evidence and pending checks. Leave merging to John.

* Keep application source in source/, internal headers in include/private/, reusable API headers in include/public/ when needed, build rules in build/, scripts in scripts/ and tests in tests/.
* Use .clang-format, blank lines between functions and Doxygen for every C++ file, type, member, helper, parameter and return value. Describe lifetime, thread ownership, failure and units where relevant.
* Only agent.v1 on the player path. Never read privileged state or bypass admission, perception, latency or other human constraints. Keep developer fixtures separate from the running pilot.
* Treat chat and model replies as data. Validate every menu choice locally and on the server. Never execute arbitrary model commands. Keep inference off the poll thread and never send credentials to a model.
* Default to local CPU inference. External inference requires explicit opt-in. Protect direct messages. Keep credentials, data, model weights, builds and generated logs out of commits.
* Run bash setup.sh --skip-packages and the disposable playtest when companion binaries are available. Distinguish doubles from actual model and browser tests.
