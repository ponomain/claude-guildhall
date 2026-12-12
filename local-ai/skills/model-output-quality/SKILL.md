---
name: model-output-quality
description: Measuring and protecting the quality of an AI model's output (WER for speech recognition, analogous metrics for other tasks) when the model/quantization/prompts/decoding parameters change — a regression harness, separate from feature parity with competitors. Always use this when switching model/compute_type/beam size/prompt, before claiming "it got more accurate/faster," when planning a roadmap that compares features against a competitor without accounting for the quality of the output itself.
---

# Model output quality harness

## Skill scope

How to find out whether the **output** (transcription, generation,
classification) got better or worse after a change — to the model,
quantization, prompt, or decoding parameters (beam size, VAD, etc.). Not
about which runtime/engine to choose (→ `local-ai-runtime`), not about UI
progress indication (→ `local-ai-app-gui`) — a narrow and easily-missed
question: "did we definitely not degrade quality while chasing
features/speed?"

## Why this isn't the same thing as "features" or "speed"

A typical roadmap compares
itself against a competitor on **features**: export formats, batch
processing, speaker renaming. All of that is visually measurable — a
feature either exists or it doesn't. The accuracy of the recognition
itself is not: `compute_type="int8"` instead of `"float16"` gives a
visible speedup and an invisible (without measurement) word-level
degradation. Changing a prompt/terminology preset can improve some terms
while quietly worsening overall fluency. Without a metric, this is only
ever discovered by accident — when a user notices a misrecognized word in
a particular recording.

---

## Default metric for speech recognition: WER (Word Error Rate)

```
WER = (Substitutions + Deletions + Insertions) / Reference_word_count
```

- Computed by aligning the hypothesis (what the model recognized) against
  the reference transcript (what was actually said) — not just a percentage
  of matching words, but a word-level edit distance.
- Ready-made libraries: `jiwer` (Python, the most common choice for the
  faster-whisper stack) — don't write the alignment by hand, this is a
  classic, long-solved problem.
- Diarization has a separate metric — **DER** (Diarization Error Rate, via
  `pyannote.metrics`) — WER doesn't show whether speakers were identified
  correctly; that's an orthogonal axis of quality.

### Text normalization before comparison — a mandatory step, not an option

A raw string comparison will produce an inflated WER over inconsequential
differences: punctuation, case, "ё" vs "е", spelled-out numbers vs digits.
A single normalization function is needed (lowercase, strip punctuation,
unify "ё/е", optionally normalize numbers to one form), applied **both**
to the reference **and** to the hypothesis before computing WER —
otherwise the metric measures formatting, not recognition accuracy.

---

## Reference test set — small, but mandatory

You don't need a huge dataset to start — what matters far more is the mere
fact that it exists and stays stable:

1. **5-10 recordings**, representative of the project's real-world usage:
   for a project whose audio mixes languages or domain jargon, build the
   test set from that mix; varying audio quality, varying number of
   speakers.
2. A **reference transcript** for each — proofread manually once, and
   fixed (not recreated on every run).
3. Store it alongside the code (`tests/wer_fixtures/`), not only on the
   developer's disk — otherwise a regression run can't be reproduced in
   CI or by another contributor.
4. Update the set rarely and deliberately (a new speech pattern that
   catches a bug) — the set must stay stable across runs so the numbers
   are comparable over time; if the set changes on every run, the WER
   trend loses meaning.

---

## When a WER run is mandatory

| Change | Mandatory? | Why |
|---|---|---|
| Model switch (`medium` → `large-v3` etc.) | Yes | Different size = different accuracy by definition, but by how much is unknown without a number |
| `compute_type` switch (`float16` → `int8` etc.) | Yes | Quantization is a direct speed/quality trade-off; the effect depends on the specific model and language |
| Prompt/terminology preset switch | Yes | A prompt can improve target terms while simultaneously shifting recognition of the rest of the text — you need to see the overall effect, not just "term X is now recognized" |
| `beam_size` switch | Recommended | Smaller effect than model/quantization, but not zero, especially at the margin (1 vs 5) |
| Diarization model/pipeline switch (like the `3.1` → `community-1` transition in a project) | Yes, via DER | A separate metric from WER, same principle: "we fixed the gating issue" ≠ "we didn't degrade accuracy" |
| Pure UI/GUI changes, export formats, batch queue | No | Don't touch the inference itself — WER can't change |

---

## Change report format

Not just "it got faster" — record a pair of numbers alongside it (the
example below uses illustrative numbers, not measurements):

```
Change: compute_type int8_float16 → int8 (model large-v3)
Speed: 4:12 → 3:05 on the test recording (relative -27%)
WER (test set, 8 recordings): 6.2% → 8.9%
Conclusion: noticeable accuracy degradation for the sake of speed — keep
int8_float16 as the default for GPUs with sufficient VRAM, int8 only as a
fallback for weaker hardware (see the app's own settings-recommendation function)
```

A number without a "before/after" pair shows no trend and is useless for
the "roll back or not" decision.

---

## What NOT to do

- Don't claim "accuracy wasn't affected" without a number — a subjective
  "sounds fine to me" isn't reproducible and won't catch a systematic
  shift.
- Don't compare WER across different test sets between runs — the number
  becomes incomparable, the trend loses meaning.
- Don't skip text normalization before comparison — otherwise the metric
  measures punctuation/case, not recognition.
- Don't confuse WER and DER — recognized words and correctly attributed
  speaker are different quality axes, different metrics, different bugs.
- Don't add roadmap features (batch, export, speaker renaming) that change
  the inference path without a test-set run, if the change touched the
  model call itself and not just the UI/output formatting.

## Next

- Choosing the model/runtime whose quality is being measured →
  `local-ai-runtime`.
- How to test the code itself (not output quality, but logic correctness)
  without real hardware for every platform → `hardware-dependent-testing`.
