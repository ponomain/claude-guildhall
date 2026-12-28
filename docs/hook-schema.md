# Hook and transcript schema notes

Facts the stack's hooks rely on. Confirmed unless tagged [VERIFY].
Docs pages were partly read as summaries: re-check exact field names
against the full hooks page before relying on them.

## 1. Hook events (Claude Code 2.1.263; an item tagged vX+ needs Claude Code X or later)

Common stdin fields (all events): session_id, transcript_path (written
asynchronously, may lag the current turn), cwd, hook_event_name, prompt_id,
permission_mode, agent_id and agent_type (only inside a subagent or with
--agent).

| Event | Facts |
|---|---|
| UserPromptSubmit | Fires on prompt submit (also turns Claude starts itself). Extra field `prompt`. Exit 2 blocks the prompt. Plain stdout on exit 0 is ADDED TO THE MODEL CONTEXT, so our hook must print nothing. Default timeout 30 s; a timed-out hook is cancelled and the prompt proceeds. |
| Stop | Fires when Claude finishes responding. Extra `last_assistant_message`. Exit 2 keeps Claude working. |
| SubagentStop | Fires when a subagent finishes. Extra `agent_id`, `agent_type`. A field with the subagent transcript path: [VERIFY] (not confirmed). |
| SessionStart | `source` = startup / resume / clear / compact / fork. |
| SessionEnd | Matcher values: clear, resume, logout, prompt_input_exit, other. Stdin field names [VERIFY]. Hooks share a budget of about 1.5 s [VERIFY]: session-end work must be tiny. |
| PreCompact | Trigger manual or auto. Other stdin fields [VERIFY]. |

- Whether session_id changes on /clear or /compact: [VERIFY].
- Observed in a hook log during development: SessionEnd with reason `other`
  and PreCompact with `auto` / `manual` are delivered.
- Exit codes: 0 success; 2 blocking error on events that allow blocking;
  any other code = non-blocking error (action proceeds).
  `onFailure: "block"` exists from v2.1.295+ (documented to cover spawn
  failure, an exit code other than 0/2, timeout and invalid output).
  Whether an older version rejects the unknown key in `settings.json` (and
  so drops every hook) is [VERIFY]. Where the installer writes it:
  [install-common.md](install-common.md#the-installer-installpy).
- Project `env` blocks: a project's `.claude/settings.json` `env` reaches the
  hooks' environment, so the hooks honour `AGENT_STACK_DATA` only when the
  user's `~/.claude/agent-stack/data-dir.txt` lists it. Not defended: a
  project `env` that sets `USERPROFILE` or `HOME` would move `~` itself,
  including that allow file. Whether Claude Code ignores those two variables
  in a project `env` block is [VERIFY].
- Command forms. Shell form: `command` is one string run through a shell
  (Git Bash if present, else PowerShell on Windows; PowerShell rejects
  `"<python>" -I "<script>"`, so such a hook fails there). Exec form: used
  when `args` is present; `command` is resolved as an executable and spawned
  directly, no shell, each `args` element is one argument as written; on
  Windows `command` must be a real `.exe`. `args` exists from v2.1.139+;
  older versions ignore it and run `command` alone.
- Every hook of this stack is exec form: `"command": "<PY>"`, `"args":
  ["-I", "<HOOKS_DIR>/<script>.py", ...]` in `settings.json`, and the same
  shape in the analysts' frontmatter. Tokens are replaced as plain text, no
  quotes inside elements.
- Agent frontmatter hooks (`hooks:` in .claude/agents/*.md): supported events
  PreToolUse, PostToolUse, Stop (converted to SubagentStop). Project-agent
  hooks are skipped until the folder is trusted. Plugin subagents ignore
  `hooks`.
- Scopes: user `~/.claude/settings.json` (runs in every project), project
  `.claude/settings.json`, project-local `.claude/settings.local.json`,
  managed policy, plugin hooks.json. Entries merge across levels.

## 2. Transcript layout (verified by schema inspection, key names only)

- Main transcript: `<CLAUDE_HOME>\projects\<project-folder>\<sessionId>.jsonl`.
- Subagents: `<sessionId>\subagents\agent-<agentId>.jsonl`, sibling
  `agent-<agentId>.meta.json` (often also `.prefix.json`). Not every
  transcript has a meta file; old metas are smaller.
- meta.json keys: agentType, description (the only reliable source of the
  `[wl:...]` tag), toolUseId (equals the `id` of the Agent tool_use in the
  main transcript), spawnDepth, model, finished (bool, absent in old metas),
  others.
- Rows: line 0 is `type:"user"` with `message.content` a plain string = the
  brief. Every row has `timestamp` (ISO UTC with Z), except some row types
  (api-request-blob, data-flow-records): use the first/last row that has
  one. Also `agentId`; `isSidechain` true on message rows; `uuid` /
  `parentUuid`.
- Assistant rows: `message.content[]` with ONE block per line: `text`,
  `thinking`, `tool_use` {id, name, input}. Write/Edit file path is
  `tool_use.input.file_path` (no `path` / `notebook_path` seen). The last row
  is an assistant `text` with stop_reason end_turn = the final report.
  Bash-made file writes are invisible to a file list.
- Ignore row types: attachment, api-request, api-request-blob,
  api-request-shape, data-flow-records.
- The `Mode: <mode> (<source>)` line of the stack's agents is the FIRST LINE
  of the final report text (not a transcript field; subagent transcripts
  carry no permission-mode row).

## 3. Design consequences

- Hooks print nothing and exit 0 (exceptions: the decisions of `github_guard.py` and of section 6, the decision or notice of section 5, and the `systemMessage` of `review_reminder.py`, [install-common.md](install-common.md#4-copy-the-hooks)).
- If the stop event gives no transcript path, derive the subagent path as
  `<dir of transcript_path>\<session_id>\subagents\agent-<agent_id>.jsonl`
  (+ `.meta.json`) [VERIFY].
- A missing or unreadable field means skip the row, never fail.
- Idempotency key = session + agent id + last timestamp.
- Bash-only changes are not in `files`.

## 4. Fields the usage hooks read (`usage_report.py --hook`, PreCompact and SessionEnd)

Stdin (JSON, at most 1 MB):

| Field | Use |
|---|---|
| `hook_event_name` | Logged in `hook-events.log`; `PreCompact` also adds a compaction mark. |
| `trigger` (PreCompact) / `reason` (SessionEnd) | Logged as a short token; `trigger` wins when both exist. |
| `session_id` | Logged only if it matches `^[0-9A-Za-z-]{8,64}$`, else `-`. |
| `transcript_path` | Must be absolute, without `..`, resolve (links followed) into a direct child folder of `<CLAUDE_HOME>\projects`, and be `<session id>.jsonl`; else rejected (`errors.log`). The folder name becomes the index column `project`. |
| `cwd` | Only checked against the exclude list; never stored. |

Transcript keys read (main and `<session>\subagents\agent-*.jsonl`): `type`, `timestamp`, `cwd` (exclude check only), `message.model`, `message.id` / `requestId` / `uuid` (de-duplication), `message.usage` (`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`, `cache_creation.ephemeral_5m_input_tokens` / `ephemeral_1h_input_tokens`), `tool_use` `id` and `name` (plus `input.file_path` for `Read`, reduced to parent folder + base name), `tool_result` `tool_use_id` and content length, `system`/`compact_boundary` `compactMetadata.trigger` / `preTokens`, `cost-state` (`sessionId`, `startTime`, `modelUsage`), `derived-from` (`sessions[].id`, `via`). Subagent `.meta.json`: `agentType`, `description` (source of `[wl:...]` tags), `model`.

## 5. Command-explanation hook (`explain_guard.py`, PermissionRequest)

Registered with matcher `Bash|PowerShell|Monitor`, timeout 10 s; meant to run only when a permission prompt is about to be shown. It covers no other tools, and it checks that an explanation is present, not that it is true.

Checked in the desktop app (Claude Code 2.1.358), main session: the hook refuses an unexplained Bash call, also when the prompt comes from `github_guard`'s `ask`, and Claude retries with an explanation. Not checked live:

- [VERIFY] `PermissionRequest` fires for background subagents in the desktop app, and the denial reaches them.
- [VERIFY] The `agent_id` format. The script accepts `^[A-Za-z0-9_-]{1,64}$`; with any other value it does nothing.
- [VERIFY] Monitor input carries a `description`. If it does not, a Monitor prompt counts as unexplained and cannot be fixed by a retry: it appears after 2 refusals.
- [VERIFY] Whether a main session started with `--agent` sends `agent_id` (section 1). If it does, the script treats it as a subagent.
- [VERIFY] In a `claude -p` run where nobody can answer prompts, the hook still runs, so Claude may retry a call up to twice before Claude Code denies it.

Stdin (UTF-8 JSON, a byte-order mark is accepted, at most 1,000,000 bytes). Only these fields are read; the command text is not:

| Field | Use |
|---|---|
| `hook_event_name` | Must be `PermissionRequest`. |
| `agent_id` | Absent means the main session. |
| `session_id` | Counts the main session's refusals. If it does not match `^[0-9A-Za-z-]{8,64}$`, there is no output. |
| `tool_name` | `Bash`, `PowerShell` or `Monitor`. |
| `tool_input.description` | Explained if it is a string with a `\|` that has at least 10 characters on each side, not counting leading and trailing spaces. |
| `agent_type` | Only named in the notice; `unknown` if it does not match `^[A-Za-z0-9_.:-]{1,64}$`. |

The mode decides who has to explain:

| Mode | Checked |
|---|---|
| `on` (default) | main session and subagents |
| `subagents` | subagents only |
| `off` | nobody |

`/explain on`, `/explain subagents` and `/explain off` set it, and `/explain status` shows it. They run this script with that word as its only argument; without an argument it is the hook. `status` prints one line, and a wrong argument or a failed write gives a message on stderr and exit code 2.

The mode is stored in `<CLAUDE_HOME>\agent-stack\explain-mode.txt`, also when `<DATA_DIR>` is another folder. A missing, unreadable or unknown value counts as `on`. The environment variable `AGENT_STACK_EXPLAIN` (`subagents` or `off`; other values are ignored) overrides it, and the script says so. `github_guard` asks before recognized changes to the file and before a recognized command that sets `subagents` or `off` ([limits](../common/hooks/github_guard/README.md#known-limitations)).

Output. An unexplained call is denied up to 2 times, with one count over all commands of the same subagent or main session. In the main session an explained call that reaches the hook resets the count; a subagent's count is never reset:

```json
{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "deny", "message": "<asks for the format, with an example>"}}}
```

After that there is no decision, only a notice, so the prompt is shown (for the main session the notice says `the main session` instead of `subagent '<agent_type>'`):

```json
{"systemMessage": "explain_guard: subagent '<agent_type>' did not explain this command after 2 requests; check the command before approving it."}
```

- It never answers `allow`, and as a hook the script always exits 0. If the file is missing, Python itself exits 2, so remove the settings entry before deleting the file.
- No output: explained call, a caller the mode leaves out, bad or oversized input, and any error (state unreadable or unwritable, a link in the state path). The count is written before a denial is printed; if it cannot be written, nothing is denied.
- Stored: `<DATA_DIR>\state\explain\<hash>.count` (hash = first 32 hex characters of the SHA-256 of `agent_id`, or of `session:` and `session_id`), holding only the number of denials. No command, description or agent type. Counter files older than 7 days are deleted when the hook next writes one. `<DATA_DIR>` follows the same rule as for the other hooks. `/privacy off` and the exclude list do not affect this hook.

## 6. Skill guard (`skill_guard.py`, PreToolUse)

Registered with matcher `Bash|PowerShell|Monitor`, timeout 10 s. It asks you before a command that:

- runs a file under a `skills` folder of `.claude`, `.agents`, `.cursor`, `.codex` or `.opencode`: through an interpreter, a shell or a runner such as `npx tsx`, directly, dot-sourced, preloaded (`node --import`, `bash --init-file`), with `Start-Job` or `Invoke-Command -FilePath`, piped into a shell, or by a relative path after `cd` into such a folder;
- installs skills with the `skills` CLI (`add`, `install`, their short forms `a` and `i`, and the older package name `add-skill`), directly or through `npx`, `npm exec`, `pnpm`, `yarn` or `bunx`.

Reading, listing and editing those files is silent here, and so is everything under `.claude/plugins`. Changes under `.claude/skills` are asked about by `github_guard` ([protected paths](../common/hooks/github_guard/README.md#protected-paths)).

Stdin fields read: `hook_event_name`, `tool_name`, `cwd`, `tool_input.command`. Output is nothing, or:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "\ud83d\udd34 DANGER: Skill guard: <what was matched>"}}
```

- Every question of this hook starts with `🔴 DANGER:`. Both guards print JSON with non-ASCII characters escaped, as above, so the mark does not depend on the console encoding. Which questions of `github_guard` carry it, and all its rules: [its README](../common/hooks/github_guard/README.md#decisions).
- It never answers `allow` or `deny`, writes no files and always exits 0. Bad input, an internal error or a missing parser asks. A command that cannot be parsed asks only if it mentions skills or the current folder is a skill folder.
- It loads the command parser from `github_guard/github_guard.py` next to it, so both files must be installed. Without the parser every command asks.
- Its settings entry has no `onFailure`: the `github_guard` entry with the same matcher already blocks the call when Python cannot start. If only this script crashes on loading or times out, the call goes through. If the file is missing, Python exits 2 and every shell command is blocked, so remove the settings entry before deleting the file.

Where it does not protect. It is not a sandbox: it reads the command text, not the files.

- A script copied out of the skill folder first, or started by another program: a script elsewhere, `npm run` or `npm install` in the skill folder, `find -exec`, `xargs`.
- A file preloaded with `bun --preload=<file>`.
- A path held in a variable set earlier (`S=.claude/skills/x; python $S/run.py`). An unknown variable before a visible `.claude/skills/` is recognised.
- File content that is read and then evaluated, such as `iex (Get-Content ...)` or `eval "$(cat ...)"`, and inline code (`python -c`) that opens the file.
- Plugin folders, and skill folders in other places.
- `skills update`, `sync`, `migrate` and `use`, and skills installed by `git clone` or by copying files (`github_guard` asks when the target is `.claude/skills`).
- `!` shell lines, which Claude Code runs while a skill or custom command loads: no `PreToolUse` hook fires for them. The setting `disableSkillShellExecution` (Claude Code 2.1.91 or later) stops them: [skill settings](install-common.md#skill-settings).

It can also ask when nothing runs: a quoted path to a script inside a PowerShell array or assignment looks like a call.
