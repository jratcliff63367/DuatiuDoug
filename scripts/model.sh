#!/usr/bin/env bash
# Pinned CPU inference setup shared with the Duatiu chat model cache.
set -euo pipefail

fetch_verified() {
    local url=$1 destination=$2 digest=$3
    curl -fLsS --retry 2 --connect-timeout 10 "$url" -o "$destination" || return 1
    echo "$digest  $destination" | sha256sum -c - || return 1
}

prepare_model() (
    set -euo pipefail
    local cache=$1 tmp
    mkdir -p "$cache"
    tmp=$(mktemp -d "$cache/setup.XXXXXXXX")
    trap 'rm -rf "$tmp"' EXIT
    if [[ ! -x "$cache/llama-server" && -z "${LLAMA_SERVER:-}" ]]; then
        echo "Building the local chat engine once. This may take several minutes."
        fetch_verified https://files.pythonhosted.org/packages/e4/b4/c8cd17629ced0b9644a71d399a91145aedef109c0333443bef015e45b704/llama_cpp_python-0.3.16.tar.gz \
            "$tmp/src.tar.gz" 34ed0f9bd9431af045bb63d9324ae620ad0536653740e9bb163a2e1fcb973be6
        tar xzf "$tmp/src.tar.gz" -C "$tmp"
        cmake -S "$tmp/llama_cpp_python-0.3.16/vendor/llama.cpp" -B "$tmp/build" \
            -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_TOOLS=ON \
            -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF
        cmake --build "$tmp/build" --target llama-server --parallel 2
        mv "$tmp/build/bin/llama-server" "$cache/"
    fi
    if [[ ! -f "$cache/qwen.gguf" && -z "${DOUG_GGUF:-}" ]]; then
        echo "Downloading Qwen3 0.6B Q4_0 for local chat (~409 MiB)."
        fetch_verified https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF/resolve/afe8ad3577aa22500b3cd1c880f153b3b0e1cae8/Qwen3-0.6B-Q4_0.gguf \
            "$tmp/model" da2572f16c06133561ce56accaa822216f2391ef4d37fba427801cd6736417d4
        mv "$tmp/model" "$cache/qwen.gguf"
    fi
)
