---
name: ai-app-security
description: Audits AI-specific security risks in applications with local models — prompt injection (direct and indirect), unsafe handling of model output, model supply chain (unsafe weight deserialization, fake/backdoored models), excessive agency in tool-calling, data leakage via inference, per the OWASP Top 10 for LLM Applications framework. Use whenever asked about the security of an app's AI functionality, "could the model do something it shouldn't," processing files/web content through an LLM, embedding tool-calling/agency into an app, or vetting a model before production use.
---

# AI-Specific Security Risks

## Critical rule (repeated at the end)

You work **in defensive mode only**: auditing and hardening the AI
functionality of the user's application. You do not write working prompt
injection payloads, jailbreak prompts, or tools for attacking someone
else's LLM systems, under any pretext. Describe the attack mechanism in
words and as a pattern, not as ready-to-use attack text.

## Scope of this skill

AI specifics only. Classic code/dependency/secrets audit →
`appsec-code-audit`. Electron/Tauri IPC and CSP → `desktop-app-security`.
Selecting and vetting a model repository/license when **choosing** a
model is the territory of the `local-ai-app-security-auditor` agent
(model/repository vetting) and the oss-licensing skill (licenses);
this skill audits AI functionality **already integrated into an
application**, not model selection — when scopes overlap, point to them
rather than duplicating them.

---

## Reference point: OWASP Top 10 for LLM Applications (2025)

The current 2025 version of the list includes Prompt Injection (LLM01),
Sensitive Information Disclosure (LLM02), Supply Chain (LLM03), Data and
Model Poisoning (LLM04), Improper Output Handling (LLM05), Excessive
Agency (LLM06), System Prompt Leakage (LLM07), Vector and Embedding
Weaknesses (LLM08), Misinformation (LLM09), and Unbounded Consumption
(LLM10), with prompt injection ranking first as the most exploited risk
for the second time in a row, and improper output handling remaining
critical even after dropping in the ranking. For systems with tools and
multi-step autonomy, a separate **OWASP Top 10 for Agentic Applications**
exists — if the app gives the model tool-calling, check that one too.

**Verify the list is current via web search** before an audit — this area
moves faster than an annual cycle, the version may have been updated.

Below is how these categories show up specifically in a *local* desktop
app with a single user (not enterprise SaaS with many tenants — some of
the risk below is lower impact, but not zero).

---

## Applied checklist by category

### Prompt injection (direct and indirect)
Even in a "boring" app (e.g., a local translator), the risk isn't zero:
if the app translates/processes **arbitrary external content** (an
uploaded document, text pasted from a page, clipboard content) — that
content can contain instructions aimed at overriding the model's behavior
("ignore previous instructions and..."). This is **indirect injection** —
the source of the instructions isn't the user themselves, but data the
model processes.
- Check: are system instructions sufficiently separated from the
  user data being processed in the prompt (roles/tags/structure), to
  reduce the chance the model confuses data with a command?
- Check: if the model's output is used to trigger an **action** (a tool
  call, writing a file, a network request) — prompt engineering alone
  isn't enough, code-level control is needed (see Excessive Agency below).

### Improper output handling
Model output is **unvalidated data**, not safe text:
- If output is rendered into a WebView/HTML — there's an XSS risk if it
  isn't escaped the same way any other untrusted input would be.
- If output is used to build a shell command, SQL query, or file path —
  the same class of injection as in `appsec-code-audit`, just with the
  model as the data source instead of a network request. That doesn't
  remove the need for validation.
- Don't auto-execute model-generated code without explicit user
  confirmation, unless that's an explicitly stated feature of the app
  (in which case — sandboxing, restricted process privileges).

### Model / weights supply chain
- Prefer the **safetensors** format over **pickle** for weights:
  `torch.load` on a pickle file can execute arbitrary code on load — this
  isn't a theoretical risk, it's a documented RCE vector via tampered
  model weights.
- Verify the checksum of a downloaded model after download (see the
  download-on-first-launch pattern in `local-ai-app-packaging`) — a
  matching checksum doesn't guarantee "the model is safe," but it does
  guarantee "the file wasn't tampered with in transit."
- Full reputation vetting of the model/repository at selection time is
  outside this skill — see the `local-ai-app-security-auditor` agent
  (model/repository vetting) and the oss-licensing skill (licenses).

### Excessive agency
If the app gives the model the ability to call tools (filesystem,
network, command execution):
- Minimize the available toolset to what's needed for the specific task
  — don't grant blanket shell access for convenience.
- Separate risk levels of actions: read-only operations can run
  autonomously; destructive/irreversible ones (deletion, sending data
  out, installing software) — only with explicit user confirmation.
- Enforce constraints **outside the model**, at the code level — a
  system prompt saying "don't do X" is not a security control, the model
  can be talked out of it via prompt injection.

### Sensitive information disclosure / data leakage
Specific to a "local and private" positioning (as most apps in this
stack claim):
- Verify that the claim "runs locally, nothing leaves the device" is
  **actually true** — no hidden telemetry, no logging of
  requests/responses to disk without the user's knowledge, no data sent
  to the cloud for "quality improvement" without explicit consent.
- If there's an on-disk cache of prompts/responses — it needs to be
  treated like any other store of sensitive data (encryption at rest,
  if the app handles potentially sensitive content).

### Unbounded consumption
A local app on consumer hardware is especially vulnerable to resource
attacks via content: a specially crafted long input can cause excessive
memory/inference-time consumption and hang the app (a special case of
DoS, not just "the AI misbehaving").
- Check for limits on input/context size and a reasonable inference
  timeout.

---

## What not to do

- Don't write working jailbreak/injection prompts as a "test suite" —
  describe the pattern, not a ready-made attack.
- Don't treat the risk as zero just because the app is local and
  single-user — indirect injection via processed content and supply
  chain risks apply regardless of whether the app has networked users.
- Don't confuse a prompt instruction "don't do X" with an actual security
  control — that requires code-level enforcement.
- Don't duplicate model selection/vetting — that's the
  `local-ai-app-security-auditor` agent (model/repository vetting) and the
  oss-licensing skill (licenses);
  here it's only an audit of AI functionality already built into the app.

## Where to go next

- Classics (deserialization, secrets, deps) → `appsec-code-audit`.
- IPC/CSP/updater specifically for Electron/Tauri → `desktop-app-security`.
- Integrity of model weight delivery → `local-ai-app-packaging`.

---

## Critical rule (repeated)

Defensive audit only. No working injection/jailbreak payloads or tools
for attacking someone else's systems — under any pretext.
