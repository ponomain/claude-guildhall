---
name: hardware-dependent-testing
description: Testing strategy for code that detects/uses specific hardware (GPU detection, CUDA probes, "engine × device"-level probe architectures) when only one machine is available for real-world verification. Always use this when adding tests for hardware-detection logic, when designing a probe/signature architecture (a caniuse-style analog for hardware), for questions like "how do I verify code for a platform I don't have," before accepting a community contribution with a new compatibility signature.
---

# Testing hardware-dependent code

## Skill scope

How to test code whose behavior depends on physical hardware/drivers/the
CUDA stack, when CI and the developer's machine both have exactly one
specific configuration (e.g., Windows + an NVIDIA GPU + CUDA 12). Not about
which runtime/engine to choose (→ `local-ai-runtime`), not about the
security of the fix mechanism itself (→ `community-config-trust`) — only
about how to get a "the code works correctly" signal without physical
access to every target configuration.

## Critical rule: separate "verified" from "written per the docs"

A signature/probe that has never once been executed on real hardware of that
type is a **hypothesis**, not a fact. Make this distinction explicit in the
code and in the output shown to the user (see the `verified_on`/`confidence`
pattern below) — don't present an unverified signature as verified. This is
the same "don't fabricate" rule from the root `CLAUDE.md`, applied
specifically to hardware facts.

---

## Three layers of testability

Before writing a test, determine which layer the code belongs to. Each
layer has its own way to get a signal without real hardware.

| Layer | Example | How to test without hardware |
|---|---|---|
| **Parsing/decision logic** | "vram >= 10 → model=large-v3"; comparing driver version against a minimum requirement | Plain unit tests against a function with parameters as input — hardware isn't involved at all, it's an ordinary `(system_facts) -> decision` function |
| **Detection (detect)** | Parsing `nvidia-smi` output, reading `torch.cuda.get_device_properties()`, parsing the CUDA version from `nvcc --version` | Test against **recorded output** of the real command (a fixture file), not a live call — feed the fixture into the parser, check the result |
| **On-device execution (run)** | An actual matmul on the GPU, loading the cuBLAS DLL, running inference | Cannot be tested without physical hardware of that type — honestly mark it as "integration test, requires real hardware X," don't try to mock away the fact of the computation itself |

Mixing layers is a common mistake: a test that mocks
`torch.cuda.is_available()` and treats that as confirmation that "the GPU
works" has actually only checked the logic layer, not the execution layer.
A probe that runs an actual matmul on the GPU rather than trusting a flag,
reports what it found, and never infers from the platform name follows the
right principle — the same principle needs to be built into the tests, not
just into production code.

---

## Fixture-based testing of the detect layer

For every supported platform/vendor, keep the recorded raw output of
diagnostic commands as a fixture; don't rely on a live call in unit tests:

```
tests/fixtures/nvidia_smi/
  gpu_driver_<version>.txt       # actually recorded on your own machine
  gpu_driver_<version>.txt       # recorded by a user, attached to the PR
  amd_gpu_rocm.txt               # obtained from documentation — MARK as unverified
tests/fixtures/torch_cuda/
  sm_<arch>.json                 # get_device_properties() dump
```

- A fixture obtained from documentation/someone else's issue, rather than
  recorded on real hardware, must be marked in the filename or in a
  neighboring `.meta.json` (`"verified": false, "source": "vendor docs
  <month of check>"`).
- A test against an unverified fixture should check that the parser
  **doesn't crash** and produces a reasonable result — that is not the same
  as "the result is correct," and the test description should say so
  honestly.
- When accepting a PR with a new signature (see `community-config-trust`),
  require an attached fixture (raw command output), not just a textual
  description of "it was like this for me" — this sharply reduces the
  chance of a typo/hallucination in the PR.

## Confidence marking for signatures in a probe/signature architecture

For caniuse-style knowledge bases ("package × version range × platform →
issue"), build the confidence field in as a permanent part of the schema,
not a one-off decision:

```yaml
- signature: cublas64_12-missing
  platform: windows
  verified_on: ["GPU-A / driver 560 / CUDA 12.x"]         # actually verified
  reported_on: ["GPU-B / driver 550"]                     # community PR, not re-verified by the maintainer
  confidence: verified | community-reported | documented-only
  checked_date: <date of check>
```

The output shown to the user must distinguish these levels (e.g.,
`verified` findings shown in the normal color, `community-reported`/
`documented-only` shown with an explicit note such as "not verified on this
configuration, please report whether it worked/didn't work"). Without this
the knowledge base degrades the same way stale Stack Overflow answers do —
a signature written for one driver version gets silently applied to the
next one with no warning.

---

## CI without a real-hardware matrix

GPU/hardware-specific machinery is almost never available on GitHub Actions
runners (a handful of paid runner exceptions exist, don't treat them as the
default). A workable strategy:

1. **Decision logic and detect-layer parsing** — plain `pytest` on
   GitHub-hosted Linux/Windows/macOS runners, with no GPU at all. This
   covers most of the probe architecture's code (see the layer table
   above).
2. **The actual run layer** — a self-hosted runner on your own machine (the
   only way to actually execute CUDA code in CI) **or** an explicitly
   separated `<env-python> -m pytest -m hardware` suite (run through the
   project interpreter) that CI skips and the developer runs manually
   before a release on their own machine. Don't pretend a GitHub-hosted
   runner verified the GPU path when it physically can't.
   **Warning:** on a public repository a self-hosted runner can run code
   from fork pull requests on your machine, with its GPU, tokens and data.
   Use one only for private repositories, or require manual approval of
   fork workflows; otherwise run `<env-python> -m pytest -m hardware` by
   hand [VERIFY current GitHub guidance].
3. For platforms you don't have at all (AMD/Apple Silicon for a
   hardware-diagnostic tool) — CI on those OSes can still be run for layer 1
   (parsing/logic); this catches syntax and type errors even without real
   hardware from that vendor.

---

## What NOT to do

- Don't present a unit test on a mocked `torch.cuda.is_available()` as
  confirmation that the GPU path works — that's a check of logic, not of
  the device.
- Don't accept a community signature without an attached raw command output
  (fixture) — a verbal description alone is too easy to distort or
  hallucinate.
- Don't remove or downgrade an existing signature's `confidence` without
  cause — if you personally can't re-verify it (you don't have that
  hardware), leave it as `community-reported`, don't silently upgrade it to
  `verified`.
- Don't assume that a green CI means the whole probe works on every
  platform: check which layer is actually covered and which one merely
  compiled.

## Next

- Trust in the community-signature source itself (can someone else's PR
  execute an arbitrary command on the user's machine) → `community-config-trust`.
- Choosing the runtime/engine a probe is being written for → `local-ai-runtime`.
