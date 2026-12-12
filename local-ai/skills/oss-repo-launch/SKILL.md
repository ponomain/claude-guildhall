---
name: oss-repo-launch
description: Practical checklist for launching a public repository — LICENSE, README, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY.md, issue/PR templates, branch protection, CI/CD, semantic versioning and releases, organization-level community health files. Use this whenever preparing a project for its first public release, questions like "what does a repository need before going open source," setting up a GitHub repository, organizing the release process.
---

# Practical open source repository launch

## Scope of this skill

Only GitHub repository files/settings/processes. License choice and
legal compatibility → `oss-licensing` — the LICENSE file here is drafted
based on a decision already made there. What to do after launch (triage,
community) → `oss-community-maintenance`. Security audit of the code
**before** publication is a mandatory step before "make the repository
public" — see `appsec-code-audit` / `ai-app-security` / `desktop-app-security`
— don't release private code to the public without going through these skills.

---

## Files required by the time of publication

| File | Purpose |
|---|---|
| `LICENSE` | The legal status of the code — without it the repository technically grants no rights to use it, see `oss-licensing` |
| `README.md` | The first thing any visitor sees — see structure below |
| `CONTRIBUTING.md` | How to contribute changes: process, commit requirements (DCO sign-off, if chosen), local setup, how to run tests |
| `CODE_OF_CONDUCT.md` | The community behavior standard — Contributor Covenant as a starting point, adapt it to the project's scale |
| `SECURITY.md` | How to privately report a vulnerability — critical for an AI application that processes user files, never ask people to report security bugs via public issues |
| `.github/ISSUE_TEMPLATE/` | Separate templates at minimum for bug report and feature request — structure the incoming flow ahead of time |
| `.github/PULL_REQUEST_TEMPLATE.md` | A checklist for PRs; if DCO is chosen — the template must explicitly remind about `Signed-off-by` |

If you're planning several public repositories under one account/organization
(relevant when "hundreds of popular projects" is on the horizon) — move
CONTRIBUTING/CODE_OF_CONDUCT/SECURITY into a separate public `.github`
repository under the same account: GitHub automatically applies them as
the default for any repository without its own copy of the file, and
edits only need to be made once in one place instead of being
synchronized across all projects manually.

---

## README structure for a local AI application

Besides the standard content (what it is, why, quickstart) — specific to
local AI applications, the following are required:
- **Supported OSes and minimum hardware requirements** (RAM/VRAM,
  whether a GPU is optional/required) — a user of a local AI tool
  needs to understand fitness for use before installation, not after.
- **The bundled model's license on a separate line from the project code's
  license** — given the spread of weight licenses (see `oss-licensing`),
  explicitly state which license the model itself is distributed under,
  and link to its model card.
- **Build instructions for each of the three OSes**, if this isn't
  covered by a single universal install script.

---

## Branch protection and CI/CD

- Protection of the main branch: mandatory reviews before merge,
  mandatory status checks (tests + linter), no direct pushes to the main
  branch — even for a solo maintainer this creates an audit trail and
  protects against an accidental force-push. These are GitHub writes:
  only with the user's explicit approval for that specific action.
- CI must include not just tests but also the security scanners from
  `appsec-code-audit` (secrets/dependency scan on every PR, not only
  manually before release) — catching a leaked secret in a PR before
  merge is an order of magnitude cheaper than after the commit history
  is published.
- For a project with a model — consider a separate CI job to verify the
  checksum/provenance of any binary assets added to the repository, if
  weights or fragments of them end up in git at all (they usually
  shouldn't — see the download-on-first-launch pattern in
  `local-ai-app-packaging`).

---

## Versioning and releases

- Semantic versioning (`MAJOR.MINOR.PATCH`) — breaking API/CLI changes
  bump MAJOR, new backward-compatible functionality bumps MINOR, fixes
  bump PATCH. Document this explicitly in CONTRIBUTING so contributors
  understand how their change will affect the version number.
- `CHANGELOG.md`, updated with every release — don't rely solely on the
  list of commits, a human-readable summary saves users time when
  upgrading.
- Git tags on every release, signed (`git tag -s`) where it makes sense
  — release integrity for a desktop application is provided by signing
  the binary/installer itself (see `local-ai-app-packaging`), tag
  signing is an additional layer for those who build from source.
- Draft release notes via GitHub Releases tied to the tag — lets you
  assemble builds for all three OSes and attach them to a single release.
- Pushing tags and publishing a release are GitHub writes: only with the
  user's explicit approval for that specific action.

---

## Repository settings for discoverability

- **Topics** (tags in the repo settings) — affect discoverability via
  search and GitHub Explore, fill them with relevant terms (`local-ai`,
  `llm`, `desktop-app`, the specific OS/framework).
- **Discussions** — enable separately from Issues if you expect usage
  questions mixed in with bugs; keeping questions in Issues clutters the
  task tracker with things that aren't a task for the maintainer.
- **Sponsor/funding file** (`.github/FUNDING.yml`) — if you plan to
  accept sponsorship, set it up in advance, not retroactively after
  popularity grows.

---

## What NOT to do

- Don't publish the repository without a completed security audit —
  README and license don't substitute for checking for leaked secrets
  and vulnerabilities.
- Don't leave SECURITY.md with a generic "file an issue" wording — this
  directly contradicts the purpose of the file (a private channel for
  vulnerabilities).
- Don't copy CODE_OF_CONDUCT/CONTRIBUTING "just for show" without
  adapting them — the Contributor Covenant template still requires a
  real contact for escalation, an empty placeholder is worse than an
  honest "it's just me for now."
- Don't consider the list of commits a sufficient substitute for a
  CHANGELOG.

## Next

- License choice and its compatibility with the model/dependencies → `oss-licensing`.
- How to run the project after publication (triage, PR review, governance) → `oss-community-maintenance`.
