---
name: local-ai-runtime
description: Choosing an AI runtime, model format, and inference strategy (CPU/GPU/NPU, quantization) for local desktop applications on Windows/macOS/Linux — LLM, translation, speech recognition and synthesis, computer vision. Use this skill whenever embedding a local AI model into an application: choosing between llama.cpp, ONNX Runtime, MLX, whisper.cpp, ExecuTorch, etc., picking a quantization, estimating RAM/VRAM requirements, cross-platform inference strategy. Also triggers on general phrasings like "which engine should I use for local AI" or "how do I embed a model into an app," even without an explicit mention of a specific runtime.
---

# Choosing an AI runtime for local applications

## Scope of this skill

This skill covers only the AI part: choosing a runtime/model format,
inference, quantization, hardware estimation. Application
packaging/distribution is covered by the `local-ai-app-packaging` skill,
GUI and inference UX by `local-ai-app-gui`. Auditing model/repository
security and licensing as a separate area of expertise is handled by the
`local-ai-app-security-auditor` agent (model/repository vetting) and the
oss-licensing skill (licenses); don't duplicate their logic here — refer
the user to them when needed.

## Critical rule: versions, benchmarks, licenses are volatile

The local AI runtime landscape changes faster than your knowledge of it.
**Before naming a specific version, performance numbers, project status
(maintained/archived), or license terms — verify via web search.** If you
haven't verified, mark it as `[VERIFY]` and explicitly tell the user it
may be outdated. Don't make up benchmarks or version numbers.

---

## Decision tree by task type

| Task | Recommended path | Why |
|---|---|---|
| LLM / chat assistant, cross-platform | **llama.cpp** (GGUF format) directly, or via **Ollama** as a wrapper | GGUF is the de facto standard for distributing quantized weights; `llama.cpp` compiles and runs on any OS and architecture without a GPU |
| LLM on Apple Silicon, speed matters | **MLX** (or Ollama/LM Studio with an MLX backend on M-series) | MLX uses unified memory natively and outperforms `llama.cpp`'s Metal path on M-chips; since version 0.19 Ollama itself routes to MLX on M-series — don't reinvent the wheel unless you need full control |
| LLM, many concurrent requests / server scenario on your own hardware | **vLLM** (NVIDIA/AMD, Linux-first, Windows via WSL2) | An order of magnitude higher throughput under concurrent load thanks to batching; overkill for a single user |
| Speech recognition (STT) | **whisper.cpp** | Same principle as llama.cpp — CPU-first, GGUF-like format, cross-platform |
| Speech synthesis (TTS) | Check the current ONNX/CPU options (Piper and similar) — verify project activity via web search, this niche changes quickly | — |
| Cross-platform inference of arbitrary models (not just LLMs), flexibility across hardware needed | **ONNX Runtime** with Execution Providers for the specific OS/GPU | One model graph, different backends (CPU, CUDA, DirectML, CoreML) via config, not by switching runtimes |
| Embedding into mobile apps, extremely small binaries, or microcontrollers | **ExecuTorch** | AOT compilation for edge, not for mid-sized desktop applications — rarely needed here |

If the task isn't LLM/STT/TTS (e.g. object detection, OCR) — by default
consider ONNX Runtime as the most portable option across the three OSes,
and check with the user whether a trained model already exists and in
what format.

---

## Hardware and OS matrix

| Platform | GPU acceleration | Practice |
|---|---|---|
| Windows + NVIDIA | CUDA | `llama.cpp` built with the CUDA backend, or ONNX Runtime + CUDA EP |
| Windows + AMD/Intel iGPU | Vulkan / DirectML | `llama.cpp` with the Vulkan backend, or LM Studio as a ready-made wrapper — the least painful path for non-NVIDIA GPUs on Windows |
| macOS (Apple Silicon) | Metal / MLX | See the decision tree above — MLX or Ollama/LM Studio with MLX |
| macOS (Intel, legacy) | CPU only, essentially no GPU acceleration | Explicitly account for the performance degradation, don't promise the user GPU speed |
| Linux + NVIDIA | CUDA | The most predictable path, `vLLM` for server scenarios |
| Linux + AMD | ROCm | Support is less mature than CUDA — warn about this, verify the current ROCm status for the target GPU via search |
| Linux + Intel Arc | SYCL (partial) | As of 2026 — limited maturity, don't promise parity with CUDA/ROCm without checking |
| No discrete GPU / embedded hardware | CPU | `llama.cpp` — the baseline "works everywhere" option, also the slowest |

**Rule**: don't assume a GPU is present by default. If the hardware
parameters of the user/target audience are unknown — ask before
recommending a specific backend, or explicitly build in a CPU fallback as
a mandatory path (a local application should at least somehow work
without a GPU).

---

## Quantization — the size/quality/speed trade-off

- GGUF quantizations (`Q4_K_M`, `Q5_K_M`, `Q8_0`, etc.) are the standard
  for `llama.cpp`. The lower the bit count, the smaller the weight and
  faster the inference, but the more noticeable the quality degradation,
  especially on small models (models <7B suffer the most).
- Practical default rule for a desktop application on consumer hardware:
  start with `Q4_K_M` as a reasonable compromise, offer `Q5`/`Q6` if the
  user has enough RAM/VRAM and quality matters.
- Don't state specific quality degradation percentages without proof —
  this depends on the model and task; mark as `[VERIFY]` if the user asks
  for exact figures.

## Memory estimation (rough approximation)

Formula for a quick estimate of RAM/VRAM for a quantized model:

```
required_memory_GB ≈ (parameter_count_billions × bits_per_parameter / 8) × 1.15
```

The ~1.15 multiplier is headroom for the KV cache and auxiliary buffers
at a moderate context length; at long context (tens of thousands of
tokens) the KV cache grows separately and can be a substantial addition —
warn about this separately, don't silently fold it into the general
formula.

---

## What NOT to do

- Don't pick a "default" runtime without accounting for the target OS and
  hardware — Koda has no fixed stack; the decision is made per specific
  task.
- Don't confuse the inference engine (llama.cpp, MLX, ONNX Runtime) with a
  ready-made wrapper (Ollama, LM Studio) — wrappers are convenient for a
  prototype, but add overhead and an external dependency; for a
  production application, explicitly check whether the user needs
  engine-level control.
- Don't recommend TGI (Text Generation Inference) for new projects — the
  Hugging Face project has moved into maintenance mode; for new builds
  use vLLM/SGLang/llama.cpp/MLX.
- Don't give licensing guarantees for a specific model without checking —
  model licenses on Hugging Face vary widely (some prohibit commercial
  use or redistribution of weights inside an application).

## Further reading

- How to package and ship the finished runtime together with the
  application → `local-ai-app-packaging`.
- How to avoid blocking the UI during inference, token streaming →
  `local-ai-app-gui`.
