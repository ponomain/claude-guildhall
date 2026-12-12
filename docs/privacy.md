# Privacy: what agent-stack logs

## What is logged

- Your prompts, one file per project and day. Keys, tokens, passwords and profile paths are redacted before saving, best-effort only: treat the logs as private. Prompts starting with `/privacy` are never logged.
- One worklog row per finished subagent run, with the files it changed and the project slug (a name derived from the project folder).
- `reports\`, `retro\` and `state\` also keep short prompt excerpts.

## Where

Only in `<CLAUDE_HOME>\agent-stack\` on your machine (`<CLAUDE_HOME>` = your user-level `.claude` folder). Nothing is written into your projects. Hooks and scripts make no network calls; `/retro-review` and `/token-review` subagents read a log digest, so it goes to the model (Anthropic API) like other session content.

## Default

Logging is ON for every project once the hooks are installed.

## Excluding client and NDA projects

For each client or NDA root folder (Step 5 of `docs\install-common.md`), run:

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' exclude add 'D:/work/client-a'
```

Nothing under it is logged afterwards. Check with `exclude list`; undo with `exclude remove '<folder>'`. Then run `setup done`.

Paths must be absolute with a drive letter (`D:/work/x`); Git Bash (`/d/work`), UNC, `\\?\`, 8.3, relative and drive-only forms are refused.

If you skip Step 5, `/jvm` and `/local-ai` ask on first use (while `setup status` prints `pending`): reply with one `/privacy exclude <folder>` per folder, or `/privacy none`.

**Limit:** prompts sent before you answer, including the first, can already be logged: answer during install, or `forget` afterwards.

## A new client project later

1. Inside that project, run `/privacy exclude` (root: nearest parent with `.git`, else current folder), or `/privacy exclude <absolute path>` from anywhere.
2. If it was already logged, run `/privacy forget` (next section).

Other forms: `/privacy status`, `/privacy list`, `/privacy none`, `/privacy off`, `/privacy on`.

## Forgetting a project

`forget 'D:/work/client-a'` is a dry run showing project and counts, e.g.:

```text
project: client-a
ai-log: 3 files, 41 rows
worklog: 5 rows in 1 files
use --delete to remove
```

Check the `project:` line, then confirm with that slug:

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' forget 'D:/work/client-a' --delete --expect-slug client-a
```

A wrong or missing `--expect-slug` deletes nothing. No path = current project. `/privacy forget` does both steps, deleting only after you confirm the slug in a later message. Irreversible; erases only that project's prompt log and worklog rows, never `reports\`, `retro\`, `state\` or `usage\`: delete those by hand.

## Kill switch

`off` (creates an `OFF` file) or environment variable `AGENT_STACK_LOG=off` stops all logging; `on` removes the file.

## Token accounting (optional)

Stores token numbers, model/tool names, times, `Read` file names, subagent descriptions and salted folder hashes in `usage\`; never message text. See `docs\install-common.md` 14.8. `index.csv` covers all projects, so delete report files or all of `usage\` (resets accounting).

## Deleting data

- `purge --older-than-days N` deletes older files in `ai-log\`, `worklog\`, `reports\` (not `usage\`); `--dry-run` only counts them. Nothing is deleted automatically.
- To delete everything, remove `<CLAUDE_HOME>\agent-stack` (hooks included). Irreversible.

Subcommands run as `& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' <subcommand>`; `<PY>`, `<HOOKS_DIR>`: see `docs\install-common.md`.
