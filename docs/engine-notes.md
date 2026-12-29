# Engine investigation and initial milestone

## Verified upstream sources

- Runtime: [voxnexus-mt.cpp v0.1.3](https://github.com/VoxNexusAI/voxnexus-mt.cpp/tree/356d5e133bf24fa831c792bbe7996dfb415f37af).
- [C API header](https://github.com/VoxNexusAI/voxnexus-mt.cpp/blob/356d5e133bf24fa831c792bbe7996dfb415f37af/tools/voxnexus-mt/voxnexus-mt.h).
- [Implementation](https://github.com/VoxNexusAI/voxnexus-mt.cpp/blob/356d5e133bf24fa831c792bbe7996dfb415f37af/tools/voxnexus-mt/voxnexus-mt.cpp).
- [Model card and published GGUF checksum](https://huggingface.co/voxnexusai/VoxNexus-MT-0.6B-GGUF).

Findings:

1. Each native context owns its own model and execution context. A mutex serializes translation within one context. Two independent contexts are necessary for the initial concurrency target. CPU mmap can share file-backed weights but private allocations can still duplicate; GPU offloaded weights are not assumed to be shared.
2. The C API accepts explicit source/target language tags and validates model-supported languages. The public model supports the five initial project languages. The adapter verifies the ABI version and loaded language list.
3. Default input and output limits are 512 tokens (input includes control tokens). Native inference flattens CR/LF and flags output truncation. The first HTTP API is deliberately a one-segment primitive and returns explicit errors for multiline/overlength/truncated input.
4. The stream callback receives cumulative valid UTF-8 output. Native cancel may be called from another thread; the start of a translation clears the cancel flag. The adapter combines a per-job event with repeated native cancellation while a cancelled call drains. Never hand off the same context while a native call remains active.
5. The prebuilt Linux release is CPU-only. CUDA requires a CUDA-enabled build. The model file is gated and licensed separately from the MIT runtime; no model weights are distributed here.

## Hardware evaluation

Start with CPU, one context and two threads, then two contexts if memory permits. The target host has limited RAM and shares a GPU with an existing embedding service. Measure actual memory, queue delay, wall time, token throughput, and concurrent operation; evaluate embedding latency before and during tests. Compare GPU with CPU only after checking toolchain availability and GPU memory headroom. The real model and target host have not been accessed from the development environment.

## Next development milestones

- Run the CPU and CUDA probes on the target VM and review actual translations. Add a representative embedding latency baseline and controlled coexistence test before selecting a backend.
- Build the incremental assistant-output protocol parser, protection and ordering layer, with fragmented stream, malformed marker, multilingual, and code/JSON cases. The native engine does not promise placeholder preservation; validate candidates on actual translations before enabling them.
- Implement the explicit translation tool for language-dependent reasoning and the experimental Yuki translation work profile with per-chat mode control. Do not patch production OWUI or change normal profiles without testing.
- Verify canonical history and cache behavior, streaming latency, and quality. Review final production integration separately.

The service milestone is infrastructure only; no claim is made that the complete translator integration or real-model quality has been validated.
