#!/usr/bin/env bash
# Run the infrastructure matrix. Each integration case owns a fresh database.
set -euo pipefail
if [[ $# != 2 ]]; then echo "Usage: bash scripts/matrix.sh RUNTIME DUATIU_CHECKOUT" >&2; exit 2; fi
runtime=$(realpath "$1")
checkout=$(realpath "$2")
cd "$(dirname "$0")/.."
[[ -x $runtime/DuatiuGame && -x $runtime/DuatiuLobby && -f $checkout/scripts/account.py ]] || {
    echo "Expected a built Duatiu runtime and source checkout" >&2
    exit 2
}
unset DUATIU_AGENT_INVITE DOUG_API_KEY DOUG_PROFILES DOUG_PERSONA DOUG_EXTERNAL DUATIU_PUBLIC_ORIGIN
bash setup.sh --skip-packages
export SKIP_INFERENCE=1
unset TEST_LAUNCHER
python3 tests/playtest.py "$runtime" "$checkout"
for size in 8 4 2; do
    echo "Testing $((32/size)) simultaneous rooms of $size"
    python3 tests/fleet.py "$runtime" "$checkout" "$size"
done
