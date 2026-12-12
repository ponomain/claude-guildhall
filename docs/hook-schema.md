# Hook and transcript schema notes (P2 hooks)

Facts the P2 hooks rely on. Marked CONFIRMED unless tagged [VERIFY].
Docs pages were partly read as summaries: re-check exact field names
against the full hooks page before relying on them.

## 1. Hook events (Claude Code 2.1.263; vX+ items may be newer)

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
| SessionEnd | Matcher values: clear, resume, logout, prompt_input_exit, other. Stdin field names [VERIFY]. Hooks share a ~1.5 s budget: session-end work must be tiny. |
| PreCompact | Trigger manual or auto. Other stdin fields [VERIFY]. |

- Whether session_id changes on /clear or /compact: [VERIFY].
- Observed in a hook log during development: SessionEnd with reason `other`
  and PreCompact with `auto` / `manual` are delivered.
- Exit codes: 0 success; 2 blocking error on events that allow blocking;
  any other code = non-blocking error (action proceeds).
  `onFailure: "block"` exists from v2.1.295+.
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
  transcript has a meta file (about 345 metas for 380 transcripts); old
  metas are smaller.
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

- Hooks print nothing and exit 0.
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
