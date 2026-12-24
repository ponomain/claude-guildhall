# claude-guildhall

Agents, skills, slash commands, hooks and token accounting that you install into your own Claude Code setup. This is an unofficial project, not affiliated with or endorsed by Anthropic; the installed files use the name `agent-stack`.

## Install

You need:

- Windows
- Claude Code, started at least once; the `logging`, `guard` and `tokens` parts need 2.1.139 or later. Below 2.1.295 a guard that crashes or times out lets commands through, and the read limits of `/retro-review` and `/token-review` may not hold.
- Python 3.12 or later with the `py` launcher, not a virtual environment
- Git for Windows (the slash commands use Git Bash)

Read [what gets logged](#what-gets-logged) first, then run in PowerShell:

```powershell
git clone https://github.com/ponomain/claude-guildhall; py claude-guildhall\install.py
```

The installer asks which parts you want and, with `logging`, which client or NDA folders must never be logged. It shows the plan and applies it only after you type `yes`. Keep the cloned folder: you need it to update and uninstall.

| Part | What you get | Default |
|---|---|---|
| `jvm` | 11 agents and 8 skills for Java and Kotlin backend work (not Android or Multiplatform), `/jvm`, `/memorize`, `/memorize-clear` | you choose |
| `local-ai` | 10 agents and 15 skills for apps that run a model on your own GPU or CPU, `/local-ai`, `/memorize`, `/memorize-clear` | you choose |
| `llm-app` | 2 agents and 4 skills for Python LLM applications: LangGraph agents, MCP clients, retrieval over pgvector, evals and tracing; `ai-app-security` is shared with `local-ai` and `web`; no hooks | no |
| `web` | 2 agents and 1 skill (`ai-app-security`) for JavaScript/TypeScript web applications: Node.js backends and their frontend, including LLM API calls; no hooks | no |
| `logging` | logs of prompts and subagent runs, `/privacy`, `/retro-review`, a weekly review reminder (`/review-reminder off` stops it) | yes |
| `guard` | checks on GitHub writes and destructive commands; asks before a command runs a file from a skill folder or installs a skill; subagents must explain their commands | yes |
| `tokens` | token report per session, `/token-review`; adds `logging` | no |

`jvm`, `local-ai`, `llm-app` and `web` also install `/commit` and one shared agent, `prompt-engineer`, which writes and edits agent instruction files (`CLAUDE.md`, `SKILL.md`, agent definitions).

## Start

1. Restart Claude Code.
2. Run `/guildhall` to see your commands and how to turn things off.
3. Run `/jvm` or `/local-ai` inside a project; before `/clear` or a new session, `/memorize` saves where you stopped, and `/memorize-clear` saves it and then offers to clear the conversation ([where that works](docs/workflows.md#session-memory)). The `llm-app` and `web` agents have no command of their own: ask for one by name.

The stack's commands name each subagent before launching it and wait for your yes ([launch rules](common/DELEGATION.md)). How the agents work together: [docs/workflows.md](docs/workflows.md).

## What changes on your computer

- Files are added to your user-level `.claude` folder, so the agents and skills appear in every Claude Code session.
- `logging`, `guard` and `tokens` add hooks to `settings.json`, after backing it up. `CLAUDE.md` is never edited.
- In a project, `/jvm` and `/local-ai` add agents' proposed lines to `STATE.md` or `HANDOFF.md` only after your yes, and create a missing one only if you also agree to a new file ([details](docs/workflows.md)). They commit nothing.
- `/commit` shows your changes and proposes the files and message. It commits only after your yes and never pushes.
- A same-named file of yours is kept unless you choose to replace it; then your copy goes to `agent-stack\backup\`.
- With `guard`, Claude Code asks you for permission more often.

## What gets logged

- With `logging`: your prompts and subagent runs, for every project you have not excluded, in `agent-stack\` inside `.claude`.
- Secrets are redacted on a best-effort basis only, so treat the logs as private; they are never deleted automatically.
- The hooks make no network calls, but anything Claude reads from that folder (digests, saved notes) goes to the model.
- `/jvm` and `/local-ai` read this machine's Claude Code transcripts to find earlier sessions that ended without `/memorize`, and send an extract of them, secrets redacted, to the model. It skips excluded projects (`/privacy exclude`) and does not run with logging off (`/privacy off` or `AGENT_STACK_LOG=off`).
- `/privacy exclude` stops logging for a project but does not erase what is already logged or reported.
- `/privacy forget` cannot be undone and leaves `reports\`, `retro\`, `state\` and `usage\` in place.
- With `tokens`, exclusion does not filter free text: a client name in a subagent description elsewhere still reaches the reports.

Details and all privacy commands: [docs/privacy.md](docs/privacy.md).

## Where the guard does not protect you

- It is not a sandbox: script files, other programming languages and `git`/`gh` aliases are not inspected ([limits](common/hooks/github_guard/README.md)).
- If the guard crashes or times out, file edits still go through.
- If its script file goes missing, shell commands and file edits are all blocked until you edit `settings.json` by hand ([Rollback](docs/install-common.md#12-rollback)).
- The skill-folder check misses a script copied elsewhere first, does not cover plugin folders, and lets the command through if its own script crashes or times out ([limits](docs/hook-schema.md#6-skill-guard-skill_guardpy-pretooluse)).
- The check of subagent explanations does not verify that they are true.
- A global hook of your own that logs prompts into any repository with a marker line can write them into a client repository: the stack never creates that marker in commercial mode but cannot turn off your hooks, so check the `hooks` section of `settings.json` before working on client code.
- Agents stop and ask more often than the guard requires: `local-ai-app-repo-maintainer` needs your approval for each commit separately, and every GitHub write (push, PR and issue actions, releases, workflow files, repository settings) needs your approval for that action.

## Update or uninstall

```powershell
git -C claude-guildhall pull; py claude-guildhall\install.py   # update
py claude-guildhall\install.py --dry-run                       # show the plan, change nothing
py claude-guildhall\install.py --uninstall                     # list what goes, then ask for yes
```

Answering no to an installed part removes it. Uninstall keeps your logs, reports, exclude list and the files you edited; restart every open Claude Code session afterwards.

The installer keeps a file you edited after install, so an update does not touch it and you also do not get its new version. A manual install from [docs/install-common.md](docs/install-common.md) overwrites same-named agent, command and hook files without a backup: copy the ones you edited somewhere else first.

## More

- Installer details, manual install of hooks and commands: [docs/install-common.md](docs/install-common.md)
- Optional plugins and external skills: [docs/plugins.md](docs/plugins.md)
- Tests and what has been verified: [docs/development.md](docs/development.md). The tests and checkers do not show that the agents give good results.

MIT license, see [LICENSE](LICENSE).
