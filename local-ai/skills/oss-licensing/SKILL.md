---
name: oss-licensing
description: Legal nuances of taking a project open source — choosing a code license, license compatibility of dependencies and AI model weights, CLA vs DCO, trademark, patent grant, EU AI Act requirements for open-source GPAI models. Always use this when asked "which license should I choose," "can I license a project with this model inside it this way," "do I need a CLA," before the first public release of any project.
---

# Legal Nuances of Open Source

## Critical rule (repeated at the end)

This skill provides **information, not legal advice**. For
high-cost-of-error decisions — relicensing an already-published project,
setting up a foundation, a trademark dispute, interpreting a specific
model's license in an ambiguous case — tell the user directly that the
final decision must be confirmed by a lawyer specializing in IP/open
source. Your job is to narrow the decision space and flag the pitfalls,
not to replace a consultation where the cost of a mistake is high.

## Scope of this skill

Legal matters only. Practical repository launch (files, CI, releases) →
`oss-repo-launch`. Community management after launch →
`oss-community-maintenance`. Security audit before publication →
`appsec-code-audit` / `ai-app-security` / `desktop-app-security`.

---

## Open code ≠ open model — a critical distinction for this stack

The term "open source" for AI models has diverged from the classical
definition as of 2026. OSI released the official Open Source AI
Definition (OSAID) v1.0 in October 2024, requiring access to information
about training data, model architecture, and training code — by this
definition, most "open" models, including Llama, Gemma, and Qwen, are not
open source, but are "open weight" models with an opaque training
process. This isn't semantics — it determines what's actually permitted
to do with the model inside your product.

**Before publishing an AI application with embedded weights, check the
license of the exact version of the model** you're using — it can differ
between sizes/variants within the same family:

| Model/family | License class | Key restriction |
|---|---|---|
| Apache 2.0 (Qwen, Gemma 4, Mistral Large 3, part of OLMo/Granite) | OSI open source | Practically unrestricted, including an explicit patent grant |
| MIT (DeepSeek, Phi-4, GLM-5) | OSI open source | Maximally permissive, no patent grant |
| Llama Community License | Open weight, not OSI | Allows commercial use, but with a threshold of ~700 million MAU above which a separate license from Meta is required; later versions of the license also restrict use by individuals in the EU |
| Tongyi Qianwen (part of the Qwen model) | Open weight, not OSI | Allows commercial use with restrictions on use in competing AI services and a threshold of ~100 million MAU |
| Gemma Terms of Use | Open weight, not OSI | Google's own terms of use, not equivalent to an OSI license — check the actual use restrictions |
| OpenRAIL-M | Open weight, use-restricted | Contains restrictions on specific use cases, not just on scale |
| CC-BY-NC | Research-only | Prohibits commercial use without a separate agreement — not applicable to a product intended to be sold/monetized |

**Check the current license of the specific model version via web
search before release** — the landscape and terms change faster than
your knowledge-update cycle, and the consequences of a mistake (breaching
Meta's/Google's/etc. terms) are real.

### The EU AI Act and open GPAI models

Article 52 requires all General Purpose AI models to maintain technical
documentation, provide information for downstream providers, establish an
EU copyright compliance policy, and publish a sufficiently detailed
summary of the training data. Models distributed under a free open-source
license with access to the architecture, weights, and
training-methodology information are exempted from part of these
requirements (Art. 53(1)(a),(b),(c)) — but this exemption only applies to
models that actually meet the open-source criterion, not to open-weight
models with a restrictive license. If you're in an EU jurisdiction and distributing an
application with an embedded model to users in the EU — this is directly
relevant, not abstract.

---

## Choosing a license for your own code

| License | When to choose it | Notable feature |
|---|---|---|
| MIT | Maximum simplicity, minimal friction for any use | No explicit patent grant |
| Apache 2.0 | Same permissive spirit, but the patent grant and protection from patent lawsuits matter | Explicit patent grant + automatic termination of rights for anyone who files a patent lawsuit against the project — stronger than MIT for a project with a real user base |
| GPL family (GPL/AGPL) | A deliberate copyleft choice — forcing forks to stay open | AGPL closes the GPL's SaaS loophole (using without modifying client-facing code); incompatible with many permissive-only corporate policies — less often suitable for a utility you want to see widely embedded |
| Dual licensing (e.g. Apache 2.0 + commercial) | Need monetization by selling licenses to businesses while community use stays free | Requires an explicit CLA/rights assignment from all contributors — without a CLA you can't relicense someone else's contribution under a commercial license |

**By default, for a new project with no special reason for copyleft**:
Apache 2.0 — because of the patent grant, unless another path is
deliberately chosen. Don't pick a license "on autopilot" without a short
conversation with the user about whether protection from patent lawsuits
matters to them and whether commercial exploitation without an obligation
to share changes is acceptable.

---

## License compatibility — code, dependencies, and model weights together

The final product is distributed under the terms of the **strictest**
license among those involved:
- Your code (Apache 2.0) + a dependency under GPL → the entire
  distribution is obligated to comply with GPL, even if you didn't choose
  that yourself — check the licenses of transitive dependencies, not just
  direct ones.
- Your code + a model under CC-BY-NC → you can't distribute the product
  commercially in that combination, even if the code is licensed
  permissively.
- Your code + a model under the Llama Community License with an MAU
  threshold → not a problem at launch, but plan monitoring of your scale
  as an operational task, in case the project genuinely grows to hundreds
  of thousands of popular users.

## CLA vs DCO

| | CLA (Contributor License Agreement) | DCO (Developer Certificate of Origin) |
|---|---|---|
| What it does | Explicit assignment/licensing of the contributor's rights to the maintainer | The contributor confirms the right to submit the code via `Signed-off-by` in the commit, with no separate document |
| Friction for the contributor | Higher — a separate signature/bot check before the first PR | Lower — one line in the commit |
| When it's needed | If you're planning dual licensing or a possible future license change | If provenance guarantees are enough without the right to relicense |

If you're not planning a commercial dual license — DCO is usually
sufficient and deters fewer contributors than a CLA.

## Trademark — separate from the code license

The code license (even a permissive one) **does not automatically grant
rights to the project's name and logo**. If you plan to build a brand
around the project — treat this separately from the license choice; for
a project you expect to reach hundreds of thousands of users, it's worth
thinking ahead about a consistent policy for third-party forks using the
name/logo, rather than after the fact.

---

## What not to do

- Don't claim a specific model is "open source" if it's actually
  open-weight with a restrictive license — use precise terminology, this
  isn't nitpicking, it's a legally significant distinction.
- Don't give a final answer on disputed/high-cost-of-error questions —
  explicitly direct the user to a lawyer.
- Don't ignore the licenses of transitive dependencies when checking
  compatibility.
- Don't confuse the absence of a license (a public repository with no
  LICENSE file) with a permissive license — by default, code with no
  explicit license grants no usage rights at all, which is worse, not
  safer.

## Next

- Practical setup (LICENSE file, README, CI) → `oss-repo-launch`.
- Governance and moderation of an already-published project →
  `oss-community-maintenance`.

---

## Critical rule (repeat)

Information, not advice. For decisions with a high cost of error —
explicitly direct the user to an IP/open source lawyer, don't give the
final answer yourself.
