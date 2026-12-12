---
name: local-ai-app-gui
description: Choosing a GUI framework and UX patterns for desktop apps with embedded local AI inference on Windows/macOS/Linux — Tauri, Electron, Kotlin Multiplatform/Compose, native toolkits. Use whenever asked about AI-app interface architecture, streaming tokens into the UI, model download/loading progress, offloading inference to a separate thread or process, choosing between Tauri/Electron/KMP for a specific task.
---

# GUI for local AI applications

## Scope of this skill

Choosing an interface framework and UX patterns specific to embedded
AI inference (streaming, progress, non-blocking UI). The inference engine and
model itself → `local-ai-runtime`. Building an installer with the same
framework (electron-builder, Tauri bundler) → `local-ai-app-packaging`.

## Critical rule: size/memory/speed benchmarks are volatile

Numbers like "Electron weighs 150 MB, Tauri — 5 MB" are accurate as of writing
(2026) and come from specific sources, but versions of both frameworks
keep changing. **Verify current figures with a web search before
presenting them to the user as a decisive argument**, especially if the
decision is close (when the difference isn't dramatic).

---

## Decision tree

| Criterion | Choice |
|---|---|
| Minimal binary size and idle memory matter — the user complains the app is "heavy," or you're embedding it into a system already loaded with inference | **Tauri v2** — uses the OS's native webview instead of bundling Chromium; typical savings — an order of magnitude smaller size and noticeably less idle memory compared to an equivalent Electron app |
| Team/context is already on a JS/TS stack; a mature out-of-the-box auto-update ecosystem matters; or the UI must be pixel-for-pixel identical across all OSes | **Electron** — you pay in size and memory for maturity (`electron-updater`, a huge library of ready-made integrations); justified if that's not the product's top priority |
| Kotlin Multiplatform is already in use (your team already uses it) and you want a single codebase with possible future logic sharing with Android/iOS | **Compose Multiplatform for Desktop** — native Kotlin UI with no web engine; calling `llama.cpp`/ONNX from Kotlin will need JNI/cinterop glue — budget this as a separate engineering task, the KMP ecosystem has fewer ready-made bindings at the level of node-llama-cpp than JS does |
| Strictly native look-and-feel for one specific OS (not cross-platform) is required | SwiftUI+CoreML (macOS only) / WinUI3 (Windows only) — consider only if the user has explicitly dropped the three-OS requirement for this particular app |

**Default rule if the user hasn't specified a stack**: start by asking
what matters more for this particular app — compactness and low memory
footprint (→ Tauri) or development speed on a familiar stack and a mature
update ecosystem (→ Electron). Don't pick Tauri "speculatively" for its size if
the user hasn't yet confirmed that's a real requirement rather than
premature optimization — and conversely, don't default to Electron out of
inertia if the app was conceived from the start as a lightweight background tool.

---

## UX patterns specific to local AI

### Token streaming
LLM inference generates tokens sequentially — the UI should render them as
they arrive, not wait for the full response:
- Electron/Tauri: events from the backend process (Rust/Node) to the renderer via
  IPC/event emitter for every new token or batch of tokens.
- Compose Multiplatform: `Flow`/`StateFlow` from the inference coroutine into a composable.
- Don't buffer tokens in batches larger than ~5-10 without an explicit reason —
  otherwise the "streaming" is perceived visually as ordinary latency, not streamed output.

### Inference — always off the UI thread
Inference is a heavy CPU/GPU operation that can take seconds to minutes.
- Tauri: inference on the Rust side runs asynchronously, the result comes back via
  Tauri events/commands, without blocking the webview.
- Electron: inference runs in a separate Node process (`child_process`/worker),
  never directly in the main or renderer process.
- Compose Desktop: inference runs in a background coroutine (`Dispatchers.Default`/IO),
  never on `Dispatchers.Main`.

### Model loading — progress, not a "freeze"
The first run may involve downloading weights of hundreds of MB to GB (see
`local-ai-app-packaging`). The UI must show:
- a progress bar with percentage/size, not an indeterminate loading indicator;
- a clear time estimate or at least a download speed;
- a clear error message on failure (network/insufficient disk space) with an option
  to retry, not a silent failure.

### Graceful degradation on low memory
If inference doesn't fit in available RAM/VRAM — the app must not crash
without explanation. At minimum: a clear message to the user with a
concrete suggested action (use a lighter quantization,
close other apps) — not a technical error trace as the only
feedback.

---

## What NOT to do

- Don't pick a framework by default without considering the specific
  app's requirements — there's no fixed default stack here (see the decision tree).
- Don't run inference on the UI/main thread in any of these frameworks — this
  always causes the interface to freeze during generation.
- Don't show an indeterminate spinner where real progress could be shown
  instead (model loading, a long batch inference with a known number of steps).
- Don't present framework comparison numbers as an "eternal truth" — they're a
  snapshot from 2026, verify them before using them in decisions with a high cost
  of error.

## Next

- Which runtime/model to call from the UI layer → `local-ai-runtime`.
- How to build and sign the finished app for three OSes → `local-ai-app-packaging`.
