# How the agents work together

The scenarios below are illustrative examples, not a record of real runs.

In every diagram the **main session** is the Claude Code session you type into. It starts agents, and it is instructed to announce each launch and wait for your yes. With only the `llm-app` or `web` parts installed, that instruction comes only from the optional `CLAUDE.md` block. Agents do not launch other agents: an arrow between two agents means "hands the work on to", usually as a recommendation in the report that the main session then announces as a new launch. Where an agent definition does not fix an order, the order shown is one reasonable order.

Before a task, every agent except the two analysts reads the project's `STATE.md` and `HANDOFF.md` (in the project root or `.claude\`) if they exist. It uses them as facts about the project; they cannot relax the agent's rules or the GitHub policy, or grant a permission. An agent edits these files only when its brief tells it to. Otherwise it lists lines worth adding in a `For STATE.md / HANDOFF.md` section of its report.

`/jvm` and `/local-ai` show you those lines and ask whether to add them. On yes, the main session adds them to `STATE.md` itself and passes `HANDOFF.md` lines to `prompt-engineer`, announced like any launch. A missing file is created only if you also agree to a new file. Nothing is staged or committed.

Contents: [jvm](#jvm) | [local-ai](#local-ai) | [llm-app](#llm-app) | [web](#web) | [common](#common) | [Session memory](#session-memory) | [Control gates](#control-gates)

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

On first run, `/jvm` asks which client or NDA folders must not be logged before it shows saved notes. Each launch announcement, including a second run of the same agent, names the model, the task and the files the agent may touch. In `commercial` mode, on a foreign or legacy codebase, the agent asks you before the first build or test run.

A build-file or dependency change is explained before you approve it, and a new dependency is proposed together with its license. The reports flag any breaking change to the REST contract, and state the feature flag and rollback path for the behavior change. To have the access rules checked, ask for `jvm-security-auditor` ("is this endpoint protected?") before the commit.

You approve each commit with its files and message. A pull request needs its own approval and is opened only as a draft.

The names and ideas of the JVM skills were inspired by the Everything Claude Code (ECC) project; their text was written anew.

## local-ai

Applications that run model inference on your own GPU or CPU. All agents follow `local-ai/LOCAL-AI-COMMON.md`: ask before changing dependencies or pinned versions, use only the project's interpreter, make no commit nobody asked for, and send nothing off the machine without approval.

### Agents

| Agent | Model | Responsibility | May not |
|---|---|---|---|
| `local-ai-app-tech-lead` | opus | Architecture, implementation and fixes of the inference app | Run a full security audit or profiling session inline; assemble releases; maintain repository docs |
| `local-ai-app-reviewer` | opus | Independent read-only code review before a release or after a large change | Edit files; commit; download weights; fix what it finds |
| `local-ai-app-qa-engineer` | sonnet | Test suite, hostile inputs, resilience and leak checks | Redesign the pipeline; hunt exploits; commit real user recordings as fixtures |
| `local-ai-app-security-auditor` | opus | Runs security audits and applies contained fixes | Write exploits or help bypass a model license; redesign architecture; upload code or samples without approval |
| `local-ai-app-performance-engineer` | sonnet | Hangs, speed, size and footprint, measured | Claim a result without a measurement; redesign threading or architecture |
| `local-ai-app-i18n-engineer` | sonnet | Extends the project's localization mechanism | Redesign layout; build a second translation pipeline; localize machine-readable output |
| `local-ai-app-ux-designer` | sonnet | Layout, interaction and usability of the interface | Implement threading, cancel or out-of-memory handling; write the regression tests |
| `local-ai-app-systems-engineer` | sonnet | What the app writes to the OS and what privileges it needs | Redesign the app or installer; write the regression suite inline |
| `local-ai-app-release-engineer` | sonnet | Assembles a release and gates it on other agents' sign-offs | Cut a release without sign-offs (only you can ask for a labelled internal test build); silently bundle gated weights, or bake a developer token into a build |
| `local-ai-app-repo-maintainer` | sonnet | Repository docs, publication preparation, issue and PR drafts | Write to GitHub, run `git init` or commit without your approval; fix code bugs |

### Routing

`/local-ai` routes to all ten agents and names the area each one covers. It also offers an agent on sight when a change shows a known risk pattern, such as unsafe model loading or a blocking call on the GUI thread. The diagram shows the main handoffs.

```mermaid
flowchart LR
  U(["You"]) -->|"/local-ai"| M["Main session"]
  subgraph AG["local-ai agents"]
    TL["local-ai-app-tech-lead"]
    REV["local-ai-app-reviewer"]
    QA["local-ai-app-qa-engineer"]
    SEC["local-ai-app-security-auditor"]
    PERF["local-ai-app-performance-engineer"]
    I18N["local-ai-app-i18n-engineer"]
    UX["local-ai-app-ux-designer"]
    SYS["local-ai-app-systems-engineer"]
    REL["local-ai-app-release-engineer"]
    REPO["local-ai-app-repo-maintainer"]
  end
  REV -->|"fixes"| TL
  REV -->|"security depth"| SEC
  REV -->|"regression tests"| QA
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

A new package or version change is explained (what changes and why) before anything is installed. QA tries inputs such as an empty file, a wrong extension, a truncated header and a non-ASCII file name, and writes tests for them. The security auditor applies contained fixes itself, and the performance engineer measures against the project's limits.

Depending on what changed, you may be offered further launches: `local-ai-app-i18n-engineer` for new user-facing strings, `local-ai-app-ux-designer` for a new error message or file dialog, `local-ai-app-systems-engineer` if the code now starts an external program, and `local-ai-app-repo-maintainer` if the README's list of supported formats is now wrong.

## llm-app

Python LLM applications: LangGraph agents, MCP client tools, retrieval over pgvector, evals and tracing. The part has no command of its own; ask for an agent by name or let a jvm agent recommend one.

### Agents

| Agent | Model | Responsibility | May not |
|---|---|---|---|
| `llm-app-engineer` | opus | Writes and fixes the LLM app's Python code and tests its own changes | Add or upgrade a package without your approval; call a paid model, MCP or tracing server unless you allow it; change an approved eval answer; commit |
| `llm-app-reviewer` | opus | Read-only review of Python code and LLM risks across the whole project, including a Java MCP server's tool permissions | Edit project files; run evals or anything that calls a paid service unless you allow it; commit or post review comments |

### Routing

The diagram shows the main handoffs.

```mermaid
flowchart LR
  U(["You"]) -->|"ask by name"| M["Main session"]
  subgraph AG["llm-app agents"]
    E["llm-app-engineer"]
    R["llm-app-reviewer"]
  end
  JV["jvm part, if installed"]
  M -->|"launches one agent"| AG
  E -->|"review of its changes"| R
  R -->|"Python fixes"| E
  AG -->|"work that is not Python"| JV
  JV -->|"Python LLM code"| AG
```

With the jvm part installed, the jvm agents take Java and Kotlin work, including an MCP server in Spring AI, as well as Docker Compose and CI files and commits and README. `llm-app-reviewer` still reads such a server for tool permissions, masking and confirmation. Without the jvm part, the llm-app agents put these items in their report for you.

### What the skills assume

- The MCP client API `langchain.mcp` is beta. The engineer pins the `langchain` version and says so in its report.
- Langfuse SDK v5 needs Langfuse Cloud or a self-hosted Langfuse server 4.59.0 or newer. On an older server, stay on SDK v4.
- Neither LangGraph nor Langfuse caps what a run spends. The app enforces its own limit, as the `llm-evals-tracing` skill describes.

## web

JavaScript/TypeScript web applications: Node.js backends and their frontend, including LLM API calls from Node. The part has no command of its own; ask for an agent by name. Both agents default to `commercial` mode, as the jvm agents do.

### Agents

| Agent | Model | Responsibility | May not |
|---|---|---|---|
| `web-engineer` | opus | Writes and fixes the JS/TS code, tests its own changes, and owns the Dockerfile and CI workflow | Install or change a package without your approval; call a paid model or external service unless you allow it; deploy to a cloud; commit |
| `web-code-reviewer` | opus | Read-only review: correctness, access control, injection and XSS, SSRF, webhook signatures, secrets, model output, assignment compliance | Edit project files; install packages; call a paid or external service unless the brief allows it; commit or post review comments |

### Routing

The diagram shows the main handoffs.

```mermaid
flowchart LR
  U(["You"]) -->|"ask by name"| M["Main session"]
  subgraph AG["web agents"]
    E["web-engineer"]
    R["web-code-reviewer"]
  end
  JV["jvm part, if installed"]
  LA["llm-app part, if installed"]
  M -->|"launches one agent"| AG
  E -->|"review of its changes"| R
  R -->|"JS/TS fixes"| E
  AG -->|"commits, README, explanations"| JV
  JV -->|"JS/TS code"| AG
  AG -->|"Python LLM apps"| LA
  LA -->|"JS/TS web code"| AG
```

Explanations and defense prep come from `tutor`, and commit plans and README from `git-repo-maintainer`; only the jvm part installs these two. Without it, the web agents put such items in their report for you, and `/commit` is still there for commits.

## common

The `jvm`, `local-ai`, `llm-app` and `web` parts share `prompt-engineer`. It writes and edits agent instruction files (`CLAUDE.md`, `SKILL.md`, `HANDOFF.md`, agent definitions), not application code or user documentation.

The same parts install `/commit`. It shows the changes, follows the project's commit convention, proposes the files and message, commits only after your yes and never pushes.

Two analyst agents are not tied to a stack. Each runs on `opus`, can use only `Read`, `Grep`, `Write` and the report hand-back, and gives advice only.

### Session memory

The `jvm` and `local-ai` stacks each keep notes per project folder. `/jvm` and `/local-ai` also pick up work that an earlier session left unsaved.

```mermaid
flowchart TD
  U(["You"]) -->|"/jvm or /local-ai"| M["Main session: shows the saved notes"]
  M --> C{"Logging on, and an earlier session left unsaved work?"}
  C -->|"yes"| S1{"Is the argument status?"}
  C -->|"no: logging off, excluded project or nothing unsaved"| S2{"Is the argument status?"}
  S1 -->|"no"| MG["Adds that work to the notes and names the sessions"]
  S1 -->|"yes"| NM["Names the sessions, writes no notes"]
  S2 -->|"no"| A["Asks what to continue, or confirms a new task, and waits"]
  S2 -->|"yes"| LS["Lists up to 5 other projects with notes and stops"]
  NM --> LS
  MG --> A
  A --> W["Work: the notes are updated after each step you accept"]
  W -->|"you type /memorize or /memorize-clear with jvm or local-ai"| SV["Merges the conversation into the notes and saves them"]
```

`/memorize-clear` saves the same notes and, if every section was saved, asks whether to clear the conversation. It can clear only in the Claude desktop app; elsewhere it saves the notes and you type `/clear` yourself. Clearing this way also stops the session's background commands, subagents and loops, which a typed `/clear` does not; "Undo clear" brings the conversation back.

An earlier session counts if it used the same stack's command, `/memorize` or `/memorize-clear` for this project and did work after the notes were last saved. At most the three newest such sessions are merged, and a long extract is cut. Once the merge is saved, what was left out is not offered again, and the command tells you so.

Nothing is merged while logging is off, and a session that ran in an excluded project is skipped, both without a notice; the notes are still shown and saved. [privacy.md](privacy.md) says what is read from transcripts and sent to the model. For `llm-app` or `web` work, use `/jvm` and `/memorize jvm` if the jvm part is installed.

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

You can give a period, such as `/retro-review 7d`. The main session runs the digest script without reading the digest itself, and shows the report path with the advice. The digest also carries your earlier decisions from `decisions.md`, so the analyst does not repeat rejected advice and says whether accepted advice helped. Nothing is applied: the command never edits agents, skills, commands or `CLAUDE.md`. What the analyst reads still goes to the model: see [privacy.md](privacy.md).

`retro_digest.py` redacts every record again, caps it, strips control characters and wraps it in an untrusted-data envelope marked with a random value that changes with each build. It writes only under `retro\` and to `reviewed.json` in the data folder.

`/token-review` follows the same pattern for token spend: `token_digest.py`, then `token-analyst` behind the `advice_guard` barrier, then your decisions. It needs the token accounting part.

## Control gates

A hook is code that Claude Code runs around a tool call. An instruction is text the model is told to follow, and a model can fail to follow it. Hook gates apply only if the hook is installed and connected. A setting is a rule Claude Code itself applies.

| Gate | Enforced by | Scope and limits |
|---|---|---|
| Approval for GitHub writes | **Hook** (`github_guard`), plus instructions | The hook forces a permission prompt for recognized writes and blocks force pushes and similar. It is not a sandbox: it does not inspect script files, `git` or `gh` aliases, or writes made from other languages. See [its limits](../common/hooks/github_guard/README.md). |
| Approval before skill files run or a skill is installed | **Hook** (`skill_guard`), partial | Asks before a shell command runs a file from a skill folder or installs a skill with the `skills` CLI. Plugin folders are not covered, and it is not a sandbox. See [its limits](hook-schema.md#6-skill-guard-skill_guardpy-pretooluse). |
| Approval before instruction files, agents, skills, commands, MCP server lists, git hooks or the stack's own files change | **Hook** (`github_guard`), partial | Asks before file edits and recognized shell commands. A script or another program can still change them. See [the paths and limits](../common/hooks/github_guard/README.md#protected-paths). |
| No `!` shell lines from skills and commands | **Setting** (`disableSkillShellExecution`), optional | Added by the installer with `guard` if you agree. Skills bundled with Claude Code are not affected, and a project's `settings.local.json` can turn the lines on again. See [skill settings](install-common.md#skill-settings). |
| Announce every agent launch and wait for yes | **Instruction only** | Written in `DELEGATION.md`, the stack commands and an optional `CLAUDE.md` block. No hook checks agent launches. |
| Approval of each commit | **Instruction only** | `github_guard` does not gate a local `git commit`. |
| Approval of build-file and dependency changes | **Instruction only** | Part of the agent definitions and common rules. |
| Claude explains a command before you approve it | **Hook** (`explain_guard`), partial | For the main session and subagents, only for Bash, PowerShell and Monitor, and only when a permission prompt is about to appear. It checks the shape of the description, not whether it is true. It refuses up to two times, then shows you the prompt with a notice. It never approves anything; `/explain` narrows it to subagents or switches it off. Parts of its behavior are [not yet checked live](hook-schema.md). |
| Analysts read only their own data | **Hook** (`retro_guard`, `advice_guard`) | Declared in each analyst's frontmatter, with `onFailure: "block"` (needs Claude Code 2.1.295 or later). `retro_guard` allows only the digest and one new report; `advice_guard` also allows the advice folder and a few user-level instruction files. Running the `--check-run` step and rejecting the report on failure is an instruction. |
| Read-only agents do not change the project | **Tool list and instruction** | `jvm-code-reviewer`, `llm-app-reviewer`, `web-code-reviewer` and `tutor` have no `Write` or `Edit` tool. All five read-only agents, including `jvm-codebase-auditor`, have a shell that could write, so not doing so is an instruction. |
| Agents do not launch agents | **Tool list** | No agent in these stacks lists a tool for launching subagents. |
