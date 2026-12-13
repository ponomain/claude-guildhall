# How the agents work together

The scenarios below are illustrative examples, not a record of real runs.

In every diagram the **main session** is the Claude Code session you type into. It starts agents, and it is instructed to announce each launch and wait for your yes. Agents do not launch other agents: an arrow between two agents means "hands the work on to", usually as a recommendation in the report that the main session then announces as a new launch. Where an agent definition does not fix an order, the order shown is one reasonable order.

Contents: [jvm](#jvm) | [local-ai](#local-ai) | [common](#common) | [Control gates](#control-gates)

## jvm

Java and Kotlin backend work. Models are the defaults in each agent's frontmatter. The agents default to `commercial` mode: only your words or the brief select `homework` or `take-home`.

### Agents

| Agent | Model | Responsibility | May not |
|---|---|---|---|
| `jvm-engineer` | opus | Features, bug fixes and refactoring, with tests for its own changes | Do framework-level Spring work; commit; write the README or `.gitignore` |
| `spring-engineer` | opus | Framework-level Spring Boot: startup, wiring, security configuration, JPA and transactions | Commit; change build files (those go to `jvm-build-engineer`); push without your approval |
| `jvm-build-engineer` | sonnet | Maven and Gradle builds, dependencies, JDK setup | Change a build file or the environment without your approval; edit production or test code (except `module-info.java`, with approval); commit |
| `jvm-qa-engineer` | opus | Tests and edge cases, coverage and mutation checks | Edit production code; add a test dependency without your approval; commit |
| `jvm-code-reviewer` | opus | Independent review of finished changes, findings with `file:line` | Edit or create project files; commit or post review comments |
| `jvm-security-auditor` | opus | Defensive security audit; contained fixes when the brief allows edits | Write working exploits; edit without that permission; commit |
| `jvm-performance-engineer` | opus | Measures first, then diagnoses speed and memory problems | Trade correctness for speed; change code unless the brief says so; commit |
| `jvm-migration-engineer` | opus | JDK, framework, build-tool, language and schema migrations in approved steps | Run a step you have not approved; change build files itself; commit |
| `jvm-codebase-auditor` | opus | Read-only audit and onboarding report on a codebase | Change the audited project or fix anything (it may write only its report file, outside the project) |
| `tutor` | opus | Explains code and concepts, gives hints, mock interviews | Edit files or write the solution |
| `git-repo-maintainer` | sonnet | Repository hygiene, commits, README and other repository docs | Commit without your approval of that commit; write to GitHub without your approval; write production code, tests or build files |

### Routing

The diagram shows the main handoffs, not every "defer to" line in the definitions.

```mermaid
flowchart LR
  U(["You"]) -->|"/jvm"| M["Main session"]
  subgraph AG["jvm agents"]
    E["jvm-engineer"]
    SP["spring-engineer"]
    B["jvm-build-engineer"]
    QA["jvm-qa-engineer"]
    RV["jvm-code-reviewer"]
    SEC["jvm-security-auditor"]
    PERF["jvm-performance-engineer"]
    MIG["jvm-migration-engineer"]
    AUD["jvm-codebase-auditor"]
    TUT["tutor"]
    GIT["git-repo-maintainer"]
  end
  M -->|"launches one agent after your yes"| AG
  E -->|"framework work"| SP
  SP -->|"domain code"| E
  E -->|"build problems"| B
  SP -->|"version changes"| B
  E -->|"test hardening"| QA
  QA -->|"production bugs"| E
  RV -->|"findings to fix"| E
  SEC -->|"larger fixes"| E
  SEC -->|"pin the fix with a test"| QA
  PERF -->|"apply the fix"| E
  PERF -->|"pin the threshold"| QA
  MIG -->|"build-file steps"| B
  MIG -->|"Spring steps"| SP
  MIG -->|"review each step"| RV
  AUD -->|"migration next steps"| MIG
  AUD -->|"security next steps"| SEC
  TUT -->|"code to be written"| E
  E -->|"checkpoints to commit"| GIT
  SP -->|"checkpoints to commit"| GIT
  QA -->|"checkpoints to commit"| GIT
```

### Use case: add an endpoint to a Spring Boot service

An endpoint that follows patterns already in the project belongs to `jvm-engineer`. `spring-engineer` joins only if the change needs framework-level work, such as a new security rule.

```mermaid
flowchart TD
  U(["You"]) -->|"/jvm add an endpoint that returns one order"| M["Main session: shows saved notes, confirms the task"]
  M -->|"you approve the launch"| E["jvm-engineer: reads conventions, writes the endpoint and its tests"]
  E --> F{"Framework-level change needed?"}
  F -->|"yes, you approve the launch"| SP["spring-engineer: for example a new security rule"]
  F -->|"no"| D{"Build file or dependency change needed?"}
  SP --> D
  D -->|"yes, you approve the change and the launch"| B["jvm-build-engineer"]
  D -->|"no, you approve the next launch"| Q["jvm-qa-engineer: edge cases and failure paths"]
  B -->|"you approve the next launch"| Q
  Q -->|"you approve the next launch"| R["jvm-code-reviewer: read-only review"]
  R -->|"findings, you approve a new launch"| FX["jvm-engineer: fixes"]
  FX -->|"you approve a new review"| R
  R -->|"nothing left to fix, you approve the next launch"| G["git-repo-maintainer: proposes the commit"]
  G --> C{"You approve this commit"}
  C -->|"yes"| CM["Commit"]
  CM --> P{"You approve the push"}
  P -->|"yes"| PU["Push"]
```

1. You type `/jvm add an endpoint that returns one order`. On first run the session first asks which client or NDA folders must not be logged. It then shows any saved notes and asks you to confirm the task.
2. It announces `jvm-engineer` (model, task, files it may touch). You answer `yes`. Every later launch, including a second run of the same agent, is announced and approved the same way.
3. In `commercial` mode, on a foreign or legacy codebase, the agent asks you before the first build or test run.
4. A build-file or dependency change is explained first and needs your approval. A new dependency is proposed together with its license.
5. The reports flag any breaking change to the REST contract, and state the feature flag and rollback path for the behavior change.
6. If you want the access rules checked, ask for `jvm-security-auditor` ("is this endpoint protected?") before the commit.
7. You approve each commit separately (its files and message). A push needs its own approval, and so does a pull request, which is opened only as a draft.

The names and ideas of the JVM skills were inspired by the Everything Claude Code (ECC) project; their text was written anew.

## local-ai

Applications that run model inference on your own GPU or CPU. All agents follow `local-ai/LOCAL-AI-COMMON.md`: ask before changing dependencies or pinned versions, use only the project's interpreter, make no commit nobody asked for, and send nothing off the machine without approval.

### Agents

| Agent | Model | Responsibility | May not |
|---|---|---|---|
| `local-ai-app-tech-lead` | opus | Architecture, implementation and code review of the inference app | Run a full security audit or profiling session inline; assemble releases; maintain repository docs |
| `local-ai-app-qa-engineer` | sonnet | Test suite, hostile inputs, resilience and leak checks | Redesign the pipeline; hunt exploits; commit real user recordings as fixtures |
| `local-ai-app-security-auditor` | opus | Runs security audits and applies contained fixes | Write exploits or help bypass a model license; redesign architecture; upload code or samples without approval |
| `local-ai-app-performance-engineer` | sonnet | Hangs, speed, size and footprint, measured | Claim a result without a measurement; redesign threading or architecture |
| `local-ai-app-i18n-engineer` | sonnet | Extends the project's localization mechanism | Redesign layout; build a second translation pipeline; localize machine-readable output |
| `local-ai-app-ux-designer` | sonnet | Layout, interaction and usability of the interface | Implement threading, cancel or out-of-memory handling; write the regression tests |
| `local-ai-app-systems-engineer` | sonnet | What the app writes to the OS and what privileges it needs | Redesign the app or installer; write the regression suite inline |
| `local-ai-app-release-engineer` | sonnet | Assembles a release and gates it on other agents' sign-offs | Cut a release without sign-offs (only you can ask for a labelled internal test build); silently bundle gated weights, or bake a developer token into a build |
| `local-ai-app-repo-maintainer` | sonnet | Repository docs, publication preparation, issue and PR drafts | Write to GitHub, run `git init` or commit without your approval; fix code bugs |

### Routing

`/local-ai` names the first five areas for routing: tech lead, QA, performance, security and localization. You reach the others by asking for them or through another agent's recommendation. The diagram shows the main handoffs.

```mermaid
flowchart LR
  U(["You"]) -->|"/local-ai"| M["Main session"]
  subgraph AG["local-ai agents"]
    TL["local-ai-app-tech-lead"]
    QA["local-ai-app-qa-engineer"]
    SEC["local-ai-app-security-auditor"]
    PERF["local-ai-app-performance-engineer"]
    I18N["local-ai-app-i18n-engineer"]
    UX["local-ai-app-ux-designer"]
    SYS["local-ai-app-systems-engineer"]
    REL["local-ai-app-release-engineer"]
    REPO["local-ai-app-repo-maintainer"]
  end
  M -->|"launches one agent after your yes"| AG
  TL -->|"tests"| QA
  TL -->|"security smells"| SEC
  TL -->|"profiling"| PERF
  QA -->|"structural bugs"| TL
  QA -->|"is it exploitable?"| SEC
  SEC -->|"structural fixes"| TL
  SEC -->|"pin the fix with a test"| QA
  PERF -->|"structural fixes"| TL
  PERF -->|"pin the threshold"| QA
  I18N -->|"layout of translated text"| UX
  I18N -->|"pin catalog checks"| QA
  UX -->|"new state or behavior"| TL
  SYS -->|"structural fixes"| TL
  SYS -->|"pin the fix with a test"| QA
  REL -->|"code blockers"| TL
  REL -->|"publish the release"| REPO
  REPO -->|"suspected code bug"| TL
  REPO -->|"pre-publication audit"| SEC
```

Before a release, `local-ai-app-release-engineer` also collects sign-offs from the systems, performance, security, QA, UX and tech-lead agents.

### Use case: add a new input file format

For example, `.m4a` audio in a transcription app. A new format means a new decoder reading files you did not create, so the example includes tests, a security check and a VRAM and speed check.

```mermaid
flowchart TD
  U(["You"]) -->|"/local-ai add .m4a as an input format"| M["Main session: shows saved notes, confirms the task"]
  M -->|"you approve the launch"| TL["local-ai-app-tech-lead: implements the format, basic test"]
  TL -.->|"new dependency: you approve it first"| DEP["Dependency change"]
  TL -->|"you approve the next launch"| QA["local-ai-app-qa-engineer: broken and hostile files"]
  QA -->|"you approve the next launch"| SEC["local-ai-app-security-auditor: untrusted files, decoder dependencies"]
  SEC -->|"you approve the next launch"| PERF["local-ai-app-performance-engineer: speed and VRAM, measured"]
  PERF --> S{"Structural findings from any of the three?"}
  S -->|"yes, you approve a new launch"| FX["local-ai-app-tech-lead: fixes"]
  S -->|"no"| T{"Fixes or thresholds to pin with tests?"}
  FX --> T
  T -->|"yes, you approve a new launch"| PIN["local-ai-app-qa-engineer: regression tests"]
  T -->|"no"| K{"You ask for a commit and approve it"}
  PIN --> K
  K -->|"yes"| CM["Commit"]
  CM --> P{"You approve the push"}
  P -->|"yes"| PU["Push"]
```

1. You type `/local-ai add .m4a as an input format`, then confirm the task.
2. You answer `yes` to the announced launch of the tech lead. If the format needs a new package or a version change, you are told what changes and why, and approve it before anything is installed.
3. You approve the QA launch. It tries inputs such as an empty file, a wrong extension, a truncated header and a non-ASCII file name, and writes tests for them.
4. You approve the security launch. It applies contained fixes itself and hands structural ones to the tech lead.
5. You approve the performance launch. It measures speed and VRAM use with the new format against the project's limits.
6. Depending on what changed, you may be offered further launches: `local-ai-app-i18n-engineer` for new user-facing strings, `local-ai-app-ux-designer` for a new error message or file dialog, `local-ai-app-systems-engineer` if the code now starts an external program, and `local-ai-app-repo-maintainer` if the README's list of supported formats is now wrong.
7. A commit happens only if you ask for it. A commit and a push each need your approval.

## common

Two analyst agents work with both stacks. Each runs on `opus`, can use only `Read`, `Grep`, `Write` and the report hand-back, and gives advice only.

### Use case: `/retro-review`

It asks: how could the instructions and your prompting habits be better? It needs the logging part installed: its hooks record redacted prompts and subagent runs, except for projects you excluded with `/privacy`.

```mermaid
flowchart TD
  L["Logging hooks: redacted prompt log and worklog"] --> S["retro_digest.py: builds a redacted digest"]
  U(["You"]) -->|"/retro-review"| S
  S --> N{"Anything new to review?"}
  N -->|"no"| STOP["Stop"]
  N -->|"yes"| A{"You approve the launch"}
  A -->|"yes"| R["retro-analyst: a canary read must be denied, then reads only the digest"]
  R --> W["Writes one advice report"]
  W --> C{"retro_digest.py --check-run prints Barrier: ok?"}
  C -->|"no"| X["Report rejected, no advice shown"]
  C -->|"yes"| Q["Main session shows the advice lines"]
  Q --> DEC{"You accept, reject or defer each one"}
  DEC --> F["decisions.md"]
  F --> MK["Review mark moves, only if you gave no period"]
```

1. You type `/retro-review`, or give a period such as `/retro-review 7d`.
2. The session runs the digest script and does not read the digest itself.
3. You approve the launch of `retro-analyst`.
4. The session checks that the read barrier worked, then shows the report path and the advice.
5. You decide on each item. Nothing is applied: the command never edits agents, skills, commands or `CLAUDE.md`.

The digest and report are stored on your machine, but what the session and the analyst read goes to the model like other session content.

`/token-review` follows the same pattern for token spend: `token_digest.py`, then `token-analyst` behind the `advice_guard` barrier, then your decisions. It needs the token accounting part.

## Control gates

A hook is code that Claude Code runs around a tool call. An instruction is text the model is told to follow, and a model can fail to follow it. Hook gates apply only if the hook is installed and connected.

| Gate | Enforced by | Scope and limits |
|---|---|---|
| Approval for GitHub writes | **Hook** (`github_guard`), plus instructions | The hook forces a permission prompt for recognized writes and blocks force pushes and similar. It is not a sandbox: it does not inspect script files, `git` or `gh` aliases, or writes made from other languages. See [its limits](../common/hooks/github_guard/README.md). |
| Announce every agent launch and wait for yes | **Instruction only** | Written in `DELEGATION.md`, the stack commands and an optional `CLAUDE.md` block. No hook checks agent launches. |
| Approval of each commit | **Instruction only** | `github_guard` does not gate a local `git commit`. |
| Approval of build-file and dependency changes | **Instruction only** | Part of the agent definitions and common rules. |
| Subagents explain their commands | **Hook** (`explain_guard`), partial | Only for subagents, and only when a permission prompt is about to appear. It checks the shape of the description, not whether it is true. It refuses up to two times, then shows you the prompt with a notice. It never approves anything and can be switched off. Parts of its behavior are [not yet checked live](hook-schema.md). |
| Analysts read only their own data | **Hook** (`retro_guard`, `advice_guard`) | Declared in each analyst's frontmatter, with `onFailure: "block"` (needs Claude Code 2.1.295 or later). `retro_guard` allows only the digest and one new report; `advice_guard` also allows the advice folder and a few user-level instruction files. Running the `--check-run` step and rejecting the report on failure is an instruction. |
| Read-only agents do not change the project | **Tool list and instruction** | `jvm-code-reviewer` and `tutor` have no `Write` or `Edit` tool. All three read-only agents, including `jvm-codebase-auditor`, have a shell that could write, so not doing so is an instruction. |
| Agents do not launch agents | **Tool list** | No agent in these stacks lists a tool for launching subagents. |
