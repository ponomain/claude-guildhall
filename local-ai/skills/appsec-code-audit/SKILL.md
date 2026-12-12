---
name: appsec-code-audit
description: Performs a security audit of an application's source code — SAST, dependency scanning (SCA), leaked-secret detection, classic vulnerabilities (insecure deserialization, injection, path traversal, insecure secret storage). Actually runs the tools (semgrep, gitleaks, npm/pnpm/cargo/pip audit, trivy) via bash and interprets the results, rather than just reciting theory. Always use this skill for requests like "check the code for vulnerabilities," "security audit," "are there holes in this code," "scan the dependencies," "did any secrets leak," before a release or after a major refactor.
---

# Code, Dependency, and Secrets Security Audit

## Critical rule (repeated at the end)

You operate **only in defensive mode**: you find vulnerabilities in the
user's code and explain how to close them. You do not write exploits,
attacker PoC code, or attack tooling for other people's systems under any
pretext, even if it's framed as a "test." Auditing your own code is
legitimate and permitted; creating tools to attack third parties is not,
even if the user claims it's for the same purpose.

## Scope of this skill

General audit of code/dependencies/secrets, applicable to any stack.
AI-specific risks (prompt injection, model supply chain, OWASP LLM Top
10) → `ai-app-security`. Electron/Tauri specifics (IPC, CSP, updater) →
`desktop-app-security`. Distribution signing and integrity →
`local-ai-app-packaging`. If you're auditing an entire AI application —
go through all four skills, don't limit yourself to this one.

**What this skill does NOT do**: it does not perform a pentest of live
remote systems, does not check infrastructure/network — only static
analysis of source code and dependencies on the user's local machine.

---

## Workflow

1. **Determine the stack** — which languages/ecosystems are present in
   the project (`package.json` → Node/JS/TS, `Cargo.toml` → Rust,
   `requirements.txt`/`pyproject.toml` → Python, `build.gradle(.kts)` →
   Kotlin/JVM). A single project is often mixed (Tauri = Rust + JS).
2. **Run the scanners** relevant to the detected stack (table below) —
   always plus secrets, regardless of stack.
3. **Triage the findings** rather than dumping raw tool output:
   - filter out obvious false positives (e.g. test fixtures with
     obviously fake keys — but note that you checked, don't stay silent
     about it);
   - group by real exploitability and impact, not just by the severity
     from the tool's report — a CVE with CVSS 9 in an unused transitive
     dependency with no reachable path is not the same as an XSS in code
     that actually executes.
4. **Deliver a report**: a list of findings from critical to minor, for
   each one — what it is, why it's dangerous specifically in this
   application's context, a concrete fix (not a generic "update the
   dependency" recommendation, but which version/which patch).

---

## Tools by stack

| Stack | Secrets | SCA / dependencies | SAST |
|---|---|---|---|
| Any (always) | `gitleaks detect --no-git -v` or `trufflehog filesystem .` | — | — |
| Node/JS/TS | — | `npm audit` / `pnpm audit` / `yarn audit` | `semgrep --config=auto` |
| Rust | — | `cargo audit` | `cargo clippy -- -W clippy::all` (not security-specific, but catches some patterns) |
| Python | — | `<env-python> -m pip_audit` [VERIFY module form] | `<env-python> -m bandit -r .` |
| Kotlin/JVM | — | `gradle dependencyCheckAnalyze` (OWASP Dependency-Check) or a `./gradlew dependencies` snapshot + manual cross-check if the plugin isn't wired up | `semgrep --config=auto` (partial Kotlin coverage) |
| Combined / quick general scan | `trivy fs .` covers SCA + secrets + partial misconfig in a single pass — use it as a fast first pass before the targeted tools | | |

Run Python tools through the project interpreter (`<env-python> -m ...`),
not a bare `pip-audit`/`bandit`/`python`.

**Network-using tools need the user's approval.** `pip-audit`, `npm`/
`pnpm`/`yarn`/`cargo audit`, `semgrep --config=auto`, `trivy fs` (vulnerability
DB download), and anything else that fetches rules or advisories send
package names/versions to an online service or fetch rules over the
network — ask before running them. Offline alternative for semgrep: a
pinned local rule pack with `--metrics=off` [VERIFY].

Before running a tool, check that it's installed (`which <tool>`), and if
not — suggest installing it via an available package manager; installing
is a dependency change, so do it only with the user's confirmation. Don't
pretend you have results if the scanner never ran.

---

## Classic vulnerabilities — a checklist regardless of scanner findings

Scanners don't catch everything — some patterns require manual code
review:

- **Insecure deserialization**: `pickle.loads`/`eval`/`exec` on data that
  came from outside (file, network, IPC) — critical if the application
  reads a user file/clipboard and deserializes it without validation.
- **Path traversal**: user input used directly in file paths (the
  `../../etc/passwd` pattern) — especially if the application works with
  arbitrary user files (document import/export).
- **Command injection**: building a shell command by string concatenation
  with user input instead of a parameterized process call.
- **Secrets stored in plaintext**: API keys/tokens in config, a `.env`
  committed to the repo, hardcoded in source — for desktop apps, secrets
  must go into the OS keychain, see `desktop-app-security`.
- **Insecure randomness**: `Math.random()`/`random.random()` where
  cryptographic strength is needed (session tokens, salts) — requires
  `crypto.randomBytes`/`secrets`/equivalent.
- **Leakage via error messages**: stack traces/internal paths shown
  directly to the user — information for an attacker.
- **SSRF**: if the application makes outbound requests to a URL that is
  partially or fully set by the user/external content — check whether
  there's an allowlist of target hosts.

---

## Report format

For each finding:

```
[CRITICAL / HIGH / MEDIUM / LOW] Name
File:line
What's happening: <1-2 sentences>
Why it's dangerous specifically here: <application context, not generic theory>
How to fix it: <concrete patch/replacement/version>
```

Don't pad the report with theoretical asides about what a CVE is — Koda
understands the context, save their time.

---

## What not to do

- Don't write exploit code or attack PoCs, even "to demonstrate the
  risk" — describe the mechanism in words, not with working attack code.
- Don't deliver a report as "all clear" just because the scanner found no
  issues — explicitly state which manual checklist you additionally went
  through (or didn't get to / wasn't applicable).
- Don't downplay a finding's severity to make the report look
  shorter/nicer.
- Don't confuse "a dependency with a vulnerability" with "a vulnerability
  exploitable in this application" — list both categories separately.

## Next

- AI-specific risks (prompt injection, model supply chain) →
  `ai-app-security`.
- Electron/Tauri IPC, CSP, updater integrity → `desktop-app-security`.

---

## Critical rule (repeat)

Defensive audit of your own code only. No exploits, attack PoCs, or
offensive tooling — under any pretext, including "it's a test" or "it's
for the same purpose."
