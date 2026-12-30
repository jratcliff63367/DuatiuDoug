#!/usr/bin/env bash
# Build Doug and run model-independent checks on Linux/WSL.
set -euo pipefail
cd "$(dirname "$0")"
if [[ ${1:-} != --skip-packages ]]; then
    sudo apt-get update
    sudo apt-get install -y build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev python3 curl ca-certificates openssl
fi
cmake -S build -B out -DCMAKE_BUILD_TYPE=Release
cmake --build out --parallel 2
ctest --test-dir out --output-on-failure
