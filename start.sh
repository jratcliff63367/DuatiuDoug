#!/usr/bin/env bash
# Start one private CPU backend only for managed local mode.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $# != 2 && $# != 4 ]]; then echo "Usage: bash start.sh GAME_ORIGIN PARTNER [--players N]" >&2; exit 2; fi
[[ -x out/Doug ]] || bash setup.sh
if [[ ${DOUG_PROVIDER:-local} != local || ${DOUG_EXTERNAL:-0} == 1 ]]; then
    exec out/Doug "$@"
fi
unset DOUG_API_KEY
source scripts/model.sh
cache="${XDG_CACHE_HOME:-$HOME/.cache}/duatiu/chat-v1"
port=${DOUG_PORT:-18081}
[[ $port =~ ^[0-9]{1,5}$ ]] || exit 2
prepare_model "$cache"
backend=
pilot=
cleanup(){
    if [[ -n $pilot ]]; then kill "$pilot" 2>/dev/null || true; fi
    if [[ -n $backend ]]; then kill "$backend" 2>/dev/null || true; fi
    wait || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
env -u DUATIU_AGENT_INVITE "${LLAMA_SERVER:-$cache/llama-server}" -m "${DOUG_GGUF:-$cache/qwen.gguf}" \
    --host 127.0.0.1 --port "$port" -t "${DOUG_THREADS:-2}" -ngl 0 -c 2048 -np 1 \
    --no-webui --log-disable --jinja --reasoning-budget 0 &
backend=$!
for i in {1..120}; do
    sleep 0.5
    kill -0 "$backend" 2>/dev/null || { echo "CPU backend exited. Check model and port." >&2; exit 1; }
    if curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:$port/health" >/dev/null; then
        out/Doug "$@" &
        pilot=$!
        wait -n "$backend" "$pilot"
        exit $?
    fi
done
echo "CPU model did not start" >&2
exit 1
