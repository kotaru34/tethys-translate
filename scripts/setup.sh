#!/usr/bin/env bash
# Install in the checkout only; no system services or existing Python environment changes.
set -euo pipefail
cd "$(dirname "$0")/.."
backend=${1:-cpu}
[[ "$backend" == cpu || "$backend" == cuda ]] || { echo "Usage: bash scripts/setup.sh cpu|cuda" >&2; exit 2; }
version=v0.1.3
revision=356d5e133bf24fa831c792bbe7996dfb415f37af
model=VoxNexus-MT-0.6B-Q4_0.gguf
model_sha=8e5bb02399d158d5d4ddf0f9a705115b60d8c2af4f301de43d2bcea7e2b9cd97
mkdir -p runtime models
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt 'huggingface_hub>=0.30,<2'
if [[ ! -f "models/$model" ]]; then
    echo "Accept the model license at https://huggingface.co/voxnexusai/VoxNexus-MT-0.6B-GGUF before downloading."
    if ! .venv/bin/hf download voxnexusai/VoxNexus-MT-0.6B-GGUF "$model" --local-dir models; then
        echo "Model download failed. If access is gated, run .venv/bin/hf auth login, then retry." >&2
        exit 1
    fi
fi
printf '%s  %s\n' "$model_sha" "models/$model" | sha256sum -c -
if [[ "$backend" == cpu ]]; then
    archive="voxnexus-mt-$version-linux-x64.tar.gz"
    url="https://github.com/VoxNexusAI/voxnexus-mt.cpp/releases/download/$version"
    target="runtime/voxnexus-mt-$version-linux-x64"
    if [[ ! -f "$target/lib/libvoxnexus-mt.so" ]]; then
        tmp=$(mktemp -d runtime/cpu-download.XXXXXX)
        trap 'rm -rf "$tmp"' EXIT
        curl --fail --location --retry 2 "$url/SHA256SUMS" -o "$tmp/SHA256SUMS"
        curl --fail --location --retry 2 "$url/$archive" -o "$tmp/$archive"
        digest=$(awk -v file="$archive" '$2 == file || $2 == "*"file {print $1}' "$tmp/SHA256SUMS")
        [[ "$digest" =~ ^[0-9a-fA-F]{64}$ ]] || { echo "Missing release checksum" >&2; exit 1; }
        printf '%s  %s\n' "$digest" "$tmp/$archive" | sha256sum -c -
        tar -xzf "$tmp/$archive" -C "$tmp"
        test -f "$tmp/voxnexus-mt-$version-linux-x64/lib/libvoxnexus-mt.so"
        if [[ -e "$target" ]]; then
            echo "Incomplete runtime directory exists: $target; inspect it before replacing." >&2
            exit 1
        fi
        mv "$tmp/voxnexus-mt-$version-linux-x64" "$target"
    fi
    echo "CPU runtime ready: $target/lib/libvoxnexus-mt.so"
else
    command -v nvcc >/dev/null || { echo "CUDA build needs nvcc (driver availability alone is insufficient)." >&2; exit 1; }
    command -v cmake >/dev/null || { echo "Install CMake and a C++ toolchain first." >&2; exit 1; }
    target=runtime/voxnexus-src
    if [[ ! -d "$target/.git" ]]; then
        git clone --depth 1 --branch "$version" https://github.com/VoxNexusAI/voxnexus-mt.cpp.git "$target"
    fi
    [[ "$(git -C "$target" rev-parse HEAD)" == "$revision" ]] || { echo "Unexpected engine revision" >&2; exit 1; }
    cmake -S "$target" -B "$target/build-cuda" -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_SHARED_LIBS=ON -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES="${CUDA_ARCH:-75}" \
        -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=OFF
    cmake --build "$target/build-cuda" --target voxnexus-mt --parallel "${BUILD_JOBS:-2}"
    test -f "$target/build-cuda/bin/libvoxnexus-mt.so"
    echo "CUDA runtime ready: $target/build-cuda/bin/libvoxnexus-mt.so"
fi
