#!/usr/bin/env bash
# Start a temporary loopback-only process, benchmark it, then shut it down.
set -euo pipefail
cd "$(dirname "$0")/.."
backend=${1:-cpu}
workers=${2:-2}
threads=${3:-2}
port=${PORT:-8788}
case "$backend" in
    cpu) lib=runtime/voxnexus-mt-v0.1.3-linux-x64/lib/libvoxnexus-mt.so; layers=0 ;;
    cuda) lib=runtime/voxnexus-src/build-cuda/bin/libvoxnexus-mt.so; layers=-1 ;;
    *) echo "Usage: bash scripts/probe.sh cpu|cuda [workers] [threads]" >&2; exit 2 ;;
esac
test -f "$lib"
test -f models/VoxNexus-MT-0.6B-Q4_0.gguf
# Do not probe an unrelated listener or stop any existing service.
.venv/bin/python - "$port" <<'PY'
import socket, sys
with socket.socket() as sock:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
PY
unset TETHYS_TRANSLATE_TOKEN
stamp=$(date -u +%Y%m%dT%H%M%SZ)
base="benchmark-$backend-$workers-$threads-$stamp"
.venv/bin/python -m tethys_translate.server --library "$lib" \
    --model models/VoxNexus-MT-0.6B-Q4_0.gguf --port "$port" \
    --workers "$workers" --threads "$threads" --batch-threads "$threads" \
    --gpu-layers "$layers" >"$base.log" 2>&1 &
pid=$!
sampler=
cleanup() {
    if [[ -n "$sampler" ]]; then kill "$sampler" 2>/dev/null || true; wait "$sampler" 2>/dev/null || true; fi
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
}
trap cleanup EXIT
ready=false
for _ in $(seq 1 120); do
    kill -0 "$pid" 2>/dev/null || { cat "$base.log"; exit 1; }
    if curl --silent --fail --max-time 1 "http://127.0.0.1:$port/ready" >/dev/null; then ready=true; break; fi
    sleep 1
done
[[ "$ready" == true ]] || { echo "Startup timeout"; cat "$base.log"; exit 1; }
(
    while kill -0 "$pid" 2>/dev/null; do
        date -u +%FT%TZ
        ps -p "$pid" -o pid=,rss=,%cpu=
        if [[ -r "/proc/$pid/smaps_rollup" ]]; then grep -E '^(Pss|Private_Dirty):' "/proc/$pid/smaps_rollup" || true; fi
        if command -v nvidia-smi >/dev/null; then
            nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader,nounits || true
            nvidia-smi --query-compute-apps=pid,used_gpu_memory --format=csv,noheader,nounits || true
        fi
        sleep 1
    done
) >"$base.resources.log" 2>&1 &
sampler=$!
.venv/bin/python -m tethys_translate.benchmark --url "http://127.0.0.1:$port" \
    --backend "$backend" --rounds "${ROUNDS:-3}" --output "$base.json"
echo "Resource samples: $base.resources.log"
echo "Service log: $base.log"
