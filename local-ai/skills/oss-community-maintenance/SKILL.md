---
name: oss-community-maintenance
description: Governance, issue/PR triage, contributor onboarding, dealing with difficult community behavior, maintainer burnout prevention, deprecation policy — everything related to the project's life after publication. Use this whenever asked "how do I run a project after release," "how do I respond to issues," "a contributor is behaving toxically," "the project has outgrown me alone," "I want to archive/hand off the project."
---

# Running an open source project after publication

## Scope of this skill

Everything that happens **after** the first release. The files and repo
structure that operationalize this (templates, CODE_OF_CONDUCT) → `oss-repo-launch`.
Legal questions (license change, trademark conflict) →
`oss-licensing`.

---

## Issue triage

Default rule: **every new issue gets a first response** (even if it isn't
a solution) within a reasonable timeframe that you define yourself and
state explicitly in the README/CONTRIBUTING — "I respond within a week" is
better than silence, and it removes the psychological pressure to respond
instantly.

- Labeling via labels: at minimum `bug` / `enhancement` / `question` /
  `good first issue` / `needs-repro` / `wontfix` — don't invent dozens
  of categories you won't keep up to date yourself.
- `good first issue` — label deliberately, only on genuinely small,
  self-contained tasks; a mislabeled "simple" task that actually requires
  understanding the whole project's context alienates newcomers
  more than the absence of a label would.
- A bug without a reproduction → `needs-repro` + a specific question about
  what's needed to reproduce it, not a generic "can't reproduce" with no
  follow-up in the conversation.
- Duplicates — close with a link to the original, don't leave them hanging.

## PR review

- CI (tests + security scanners from `appsec-code-audit`) must pass
  **before** you spend time on manual code review — don't review
  against red CI.
- Feedback — specific and substantive, but by default kind toward
  first-time contributions: the difference between "this won't pass" and
  "here's specifically what to fix and why" determines whether the
  contributor comes back again.
- Large PRs without prior discussion — politely ask to split them
  into smaller parts or discuss the approach in an issue first, before
  the person has invested hours into code that will need to be reworked
  entirely.
- Require DCO/CLA sign-off (if chosen, see `oss-licensing`) as
  an automated CI check, not manual verification on every PR.

## Governance model — pick one that fits your actual scale, not "for future growth"

| Model | When it's appropriate |
|---|---|
| BDFL (you are the sole final decision-maker) | The starting point for almost any new project, including solo development — no need to invent a process before a second pair of hands shows up |
| Core team with explicitly defined merge rights | Once regular contributors emerge who can be delegated review — formalize an explicit list, don't rely on an implicit "they can probably merge too" |
| Foundation / multi-party governance | Only at real scale (many companies depend on the project, legal independence from one person is needed) — premature for most projects, don't build structure for hypothetical popularity |

Change the model as you grow, rather than designing for maximum complexity
upfront — excess process at the start repels contributors just as much as
its absence does at scale.

## Dealing with difficult behavior

- Code of Conduct violation — escalate **privately** (direct message/email),
  not a public back-and-forth in the issue — a public dispute over whether
  a violation occurred is itself toxic for the rest of the community
  watching from the sidelines.
- Decide for yourself in advance (not necessarily published verbatim) at
  least two levels of response: a warning and a ban — having a decision
  made before the incident removes the need to improvise a proportional
  response in the moment, under emotional pressure.
- Toxicity in technical disagreements (not to be confused with a CoC
  violation) — moderate the tone, not the fact of disagreement itself:
  disagreeing with a maintainer's decision is not a violation, expressing
  it aggressively is.

## Burnout prevention

- "One person is responsible for everything" is not a badge of honor, it's
  a bus-factor risk both for you and for the project. Actively look for
  and delegate at least triage rights (not necessarily merge rights) to
  interested active contributors before it becomes critical.
- You don't have to respond on the day you're contacted — the response
  cadence set in the README (see triage above) protects both users (clear
  expectations) and you.
- Periodically explicitly acknowledge out loud (to yourself, not
  necessarily publicly) that you "didn't get to it" — this is a normal
  state for an open source maintainer, not a signal that you chose the
  wrong project.

## Deprecation and project handoff

If you can no longer maintain the project:
- Explicitly announce the status in the README **before** it becomes
  obvious from inactivity — "in security-fixes-only mode" or "looking for
  a co-maintainer" is better than silent fade-out, which disorients users
  who are planning to rely on the project.
- Handoff to another maintainer — formalize via an explicit note in the
  README and admin rights on the repository, not just a verbal agreement.
- Archiving the repository (GitHub `Archive`) is an honest final step if
  there's no one to hand it off to; an explicit archive is better than
  a project left open to issues that nobody answers for years.

---

## What NOT to do

- Don't promise a response cadence you're not prepared to keep — a
  realistic "every 2 weeks" is better than a broken "within a day."
- Don't allow public CoC disputes in issue/PR comments — escalation
  only happens privately.
- Don't build governance "for a future scale of hundreds of contributors"
  at the start of a single project — it complicates the process without
  real benefit at the current stage.
- Don't leave the project in a state of quiet fade-out without an explicit
  status — users have the right to know that they can no longer rely on
  active support.

## Next

- Files/templates that operationalize these processes → `oss-repo-launch`.
- The legal side of a license/governance change (e.g. when handing the
  project off to a foundation) → `oss-licensing`.
