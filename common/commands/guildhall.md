---
description: Overview of claude-guildhall - its slash commands and agents, what it records, how to turn it off, update and uninstall it, and where the docs are.
disable-model-invocation: true
---

Reply in the user's language with the overview below. Run no tools and launch no agents. Add no praise, claims, commands or options that are not in it. Keep command names, options, paths and code as they are.

**claude-guildhall**: unofficial, not affiliated with or endorsed by Anthropic. Installed files use the name `agent-stack`. This overview covers the parts chosen at install.

`/guildhall`: this overview.

<!-- part:jvm -->
## JVM
- `/jvm [status | <new task>]`: resume Java/Kotlin backend work; shows saved notes and asks what to continue. It also reads this machine's Claude Code transcripts and adds work from earlier sessions that ended without `/memorize jvm` to the notes (not when logging is off).
- `/memorize jvm`: save the `/jvm` notes before `/clear` or a new session.
- `/memorize-clear jvm`: save the same notes, then clear the conversation after your yes (Claude desktop app only; elsewhere it saves and you type `/clear`).
- Agents: 11 (`jvm-*`, `tutor`, `git-repo-maintainer`) and 8 skills; Android and Kotlin Multiplatform are out of scope.
- Records: `/jvm` saved notes per project. Agents propose lines for the project's `STATE.md`/`HANDOFF.md`; `/jvm` adds them only after your yes and creates either file only if you agree.

<!-- /part -->
<!-- part:local-ai -->
## Local AI
- `/local-ai [status | <new task>]`: resume work on a local-model app; shows saved notes and asks what to continue. It also reads this machine's Claude Code transcripts and adds work from earlier sessions that ended without `/memorize local-ai` to the notes (not when logging is off).
- `/memorize local-ai`: save the `/local-ai` notes before `/clear` or a new session.
- `/memorize-clear local-ai`: save the same notes, then clear the conversation after your yes (Claude desktop app only; elsewhere it saves and you type `/clear`).
- Agents: 10 (`local-ai-app-*`) and 15 skills for apps that run a model on your own GPU or CPU.
- Records: `/local-ai` saved notes per project. Agents propose lines for the project's `STATE.md`/`HANDOFF.md`; `/local-ai` adds them only after your yes and creates either file only if you agree.

<!-- /part -->
<!-- part:llm-app -->
## LLM apps
- Agents: 2 (`llm-app-engineer`, `llm-app-reviewer`) and 4 skills (`rag-pgvector`, `langgraph-agent`, `llm-evals-tracing`, `ai-app-security`) for Python LLM applications: LangGraph agents, MCP clients, retrieval, evals and tracing.
- No command of its own: ask for the work in any session. To keep notes across sessions, use `/jvm` and `/memorize jvm` if that part is installed.
- Records: none of its own.

<!-- /part -->
<!-- part:web -->
## Web
- Agents: 2 (`web-engineer`, `web-code-reviewer`) and 1 skill (`ai-app-security`) for JavaScript/TypeScript web applications: Node.js backends and their frontend, including LLM API calls from Node. Explanations and defense prep come from `tutor`, which only the JVM part installs.
- No command of its own: ask for the work in any session. To keep notes across sessions, use `/jvm` and `/memorize jvm` if that part is installed.
- Records: none of its own.

<!-- /part -->
<!-- part:logging -->
## Logging
- `/privacy [status | list | exclude [<path>] | forget [<path>] | none | off | on]`: logging controls.
- `/retro-review [Nd | YYYY-MM-DD..YYYY-MM-DD | last | all]`: the `retro-analyst` agent advises on agent instructions and your prompting habits, from the worklog and redacted prompt log.
- `/review-reminder [on | off | status]`: switches the weekly reminder to run `/retro-review` and `/token-review` on or off, or shows its state.
- Records, on for every project: your prompts, and a worklog row per finished subagent run (changed files, project name). `reports\`, `retro\` and `state\` keep short prompt excerpts. Secret redaction is best-effort: treat the logs as private.
- One project off (do this before first use in client or NDA projects): `/privacy exclude` inside it, or `/privacy exclude <absolute path>`. All logging off: `/privacy off`, or the environment variable `AGENT_STACK_LOG=off`.
- Already logged: `/privacy forget` erases that project's prompt log and worklog rows after you confirm; delete `reports\`, `retro\`, `state\` and `usage\` by hand.

<!-- /part -->
<!-- part:guard -->
## Guard
- GitHub guard: asks before GitHub writes and some other actions (such as edits of `settings.json` or workflow files); blocks force pushes and recursive deletes of a drive root, your home folder, `.claude` or `.git`. It also asks before risky shell commands outside GitHub: sending local data out, reading secret files, adding things Windows starts, weakening protection, deleting data or infrastructure, losing local git work, and installing named packages or plugins (list: "Risky commands" in `common\hooks\github_guard\README.md`). Its questions about actions that cannot be undone, weaken protection, expose data or could not be inspected start with `🔴 DANGER:`; a question without the mark does not mean the command is safe. It also asks before file edits and common shell commands that change instruction files (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude\rules`), `.git\hooks`, agents, skills, commands, `.mcp.json`, `.claude.json` or the stack's own hooks and control files; a script or another program can still change them. It is not a sandbox and does not inspect script files. If it cannot start, crashes or times out, Claude Code 2.1.295 or later blocks shell commands and GitHub MCP calls but not file edits; older versions let the call through (the installer warns about this). Exception: if its script file is missing, every version blocks shell commands, GitHub MCP calls and file edits (Python exits with code 2); edit `settings.json` by hand outside Claude Code (Rollback in `docs\install-common.md`). Limits: `common\hooks\github_guard\README.md`.
- Skill guard: asks before a shell command runs a file from a `skills` folder under `.claude`, `.agents`, `.cursor`, `.codex` or `.opencode`, or installs a skill with the `skills` CLI (`skills add` and its aliases). Every question it asks starts with `🔴 DANGER:`. Plugin folders (`.claude\plugins`) are not covered, and it is not a sandbox: it reads the command text, not the files (limits: `docs\hook-schema.md`, section 6).
- Skill settings, if you agreed at install: `disableSkillShellExecution` stops `!` shell lines in your skills and commands (not in skills bundled with Claude Code), and Claude Code asks before `npx skills`. Off: `py install.py`, keep `guard`, answer no to that question.
- Danger card, if you agreed at install: a red card above the prompt while a `DANGER` question waits (Claude desktop app only). `/danger-band off` hides it, `/danger-band on` brings it back; the guard asks either way.
- `/explain [status | on | subagents | off]`: who must explain a command before its permission prompt: `on` (default) the main session and subagents, `subagents` only subagents, `off` nobody.
- Command explanation: when a Bash, PowerShell or Monitor call covered by the `/explain` mode is about to ask your permission without `what it does | why the task needs it` in its description, the call is refused so the agent can add it. After 2 refusals of the same agent you get the prompt with a notice. It never approves anything and does not check that the explanation is true. It stores a refusal count and the mode, not command text. If it fails, the prompt appears as usual. The environment variable `AGENT_STACK_EXPLAIN` (`subagents` or `off`) overrides the mode.

<!-- /part -->
<!-- part:tokens -->
## Token accounting
- `/token-review [Nd | YYYY-MM-DD..YYYY-MM-DD | last | all]`: the `token-analyst` agent advises on cutting token spend.
- Records a report per session in `usage\`: token numbers, model and tool names, times, `Read` file names, subagent descriptions, project folder names and salted folder hashes; not message text.

<!-- /part -->
## All parts
- Shared agent, installed once with the JVM, Local AI, LLM apps or Web part: `prompt-engineer` writes and edits agent instruction files (`CLAUDE.md`, `SKILL.md`, `HANDOFF.md`, agent definitions).
- Shared command, installed with the same parts: `/commit [what to commit or a message hint]` shows the changes, proposes the files and message, commits only after your yes, and never pushes.
- Launch rule: the stack's commands have Claude announce each subagent launch and wait for your yes. To apply this everywhere, paste `common\CLAUDE.snippet.md` from the cloned folder into your `CLAUDE.md` yourself; the installer never edits it.
- Data stays in `agent-stack\` inside your user-level `.claude` folder; the hooks and scripts make no network calls and write nothing into your projects. What a session or subagent reads from there goes to the model (Anthropic API). Nothing is deleted automatically. The `AGENT_STACK_DATA` variable can move the data folder, but counts only when the same path is listed in `~\.claude\agent-stack\data-dir.txt`.
- Turn a part off: run `py install.py` again in the cloned folder and answer no for it.
- Update: in the cloned folder, `git fetch --tags`, then `git checkout <tag>` with the tag of the wanted release, then `py install.py` (`py install.py --dry-run` only shows the plan). Restart Claude Code.
- Uninstall: `py install.py --uninstall`, then restart every open Claude Code session. If every command is blocked, section "Rollback" of `docs\install-common.md` in the cloned folder shows how to edit `settings.json` by hand. Logs, reports and the exclude list are kept; delete the `agent-stack` folder yourself if you no longer want them (cannot be undone). A block you pasted into `CLAUDE.md` is removed by hand.
- Docs, in the cloned folder: `README.md`, `docs\install-common.md`, `docs\privacy.md`.
