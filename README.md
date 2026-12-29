# Tethys Translate

Local neural machine translation service and streaming integration for AI assistants, designed for low latency, multilingual responses, and preservation of structured content.

**Status:** initial service and benchmark harness. The VoxNexus ABI, queue, HTTP API, and cancellation behavior are tested with a compiled C test double. Real model quality, CPU/CUDA performance, memory coexistence, and OWUI integration remain unverified.

- [Approved core specification and experimental integration scope](docs/specification.md)
- [Engine integration findings and next milestones](docs/engine-notes.md)

## Local evaluation on Ubuntu 24.04

Python 3.12, a working CA trust store, `curl`, Git, and the OpenMP runtime (`libgomp1`) are required. The CPU release is prebuilt; no CUDA toolkit is needed for it. If necessary:

```bash
sudo apt install python3-venv curl git libgomp1
```

Accept the model access terms at [Hugging Face](https://huggingface.co/voxnexusai/VoxNexus-MT-0.6B-GGUF). Never put access tokens in the repository or paste them in chat.

```bash
git clone -b main https://github.com/kotaru34/tethys-translate.git
cd tethys-translate
bash scripts/setup.sh cpu
```

If the gated download fails, authenticate privately with `.venv/bin/hf auth login`, then repeat setup. Setup uses a dedicated virtual environment and verifies the published model hash and CPU package checksum. No running service is modified.

```bash
# One context (baseline), then two real native contexts after inspecting memory.
bash scripts/probe.sh cpu 1 2
bash scripts/probe.sh cpu 2 2
```

Each probe starts a temporary loopback-only process, exercises one and two simultaneous HTTP clients, captures latency, translation samples, process memory, and GPU resource samples, and stops its own process. It never stops the embedding service. The second probe is the minimum concurrency target; one-context testing is for comparison only. Compare the JSON reports and resource logs, including available memory on the host. A successful synthetic test is not a real-model benchmark.

For CUDA, verify `nvcc --version` and available VRAM before proceeding. The NVIDIA driver alone does not provide a CUDA compiler. Install a compatible toolkit separately if necessary; no automatic driver or toolkit installation is performed. The source-build path is:

```bash
# Default CUDA architecture 75 is for Turing; override CUDA_ARCH for other GPUs.
CUDA_ARCH=75 BUILD_JOBS=2 bash scripts/setup.sh cuda
bash scripts/probe.sh cuda 1 2
# Only after checking actual peak GPU usage and embedding service health:
bash scripts/probe.sh cuda 2 2
```

Two GPU contexts may duplicate device weights. Verify actual offload from GPU process usage; a requested GPU layer count alone does not prove execution on CUDA.

## Service API

Start a private persistent development process (not a production unit):

```bash
.venv/bin/python -m tethys_translate.server \
  --library runtime/voxnexus-mt-v0.1.3-linux-x64/lib/libvoxnexus-mt.so \
  --model models/VoxNexus-MT-0.6B-Q4_0.gguf --workers 2 --threads 2 --batch-threads 2
```

```bash
curl -sS http://127.0.0.1:8788/v1/translate \
  -H 'Content-Type: application/json' \
  -d '{"source":"en","target":"de","text":"Thank you very much for your help."}'
```

- `GET /health`: HTTP liveness.
- `GET /ready`: initialized model contexts and supported language codes.
- `GET /metrics`: bounded admission, active/queued requests, and aggregate counters.
- `POST /v1/translate`: accepts exactly `source`, `target`, and `text`; returns translated text, language codes, token counts, queue and native inference timings. Initially supports en, uk, de, ja, ru. This is a **single-segment translation primitive**, not a Markdown or chat parser. It rejects multiline input instead of silently flattening it, and refuses truncated results. Clients must split structured/long text before calling it.
- Errors are structured; overload is HTTP 429, timeout 504, unsupported language/engine token limit 422, and inference failure 503. Requests are cancelled on disconnect where the HTTP server observes it. Native contexts remain reserved until cancelled calls actually drain.

The listener defaults to loopback. A non-loopback listener requires `TETHYS_TRANSLATE_TOKEN`; use a trusted private network or encrypted tunnel, not public HTTP. No access logs or request contents are emitted by default. Persistent installation and service supervision are deferred until hardware testing.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

Tests compile a tiny fake library with `cc` to validate actual ctypes calls and concurrent native execution without downloading model weights. Development takes place on `dev`; tested feature milestones are merged into `main`. GitHub communication and documentation are in English.
