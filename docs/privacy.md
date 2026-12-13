# Privacy: what agent-stack logs

## What is logged

Once the hooks are installed, every project is logged:

- Your prompts, one file per project and day. Keys, tokens, passwords and profile paths are redacted, best-effort only: treat the logs as private. Prompts starting with `/privacy` are never logged.
- One worklog row per finished subagent run, with the files it changed and the project slug (named after the project folder).
- `reports\`, `retro\` and `state\` also keep short prompt excerpts.
- Optional token accounting: numbers, model/tool names, times, `Read` file names, subagent descriptions and salted folder hashes in `usage\`, no message text (`install-common.md` 14.7, 14.8).

## Where

Only in `<CLAUDE_HOME>\agent-stack\` (`<CLAUDE_HOME>` = your user-level `.claude` folder), never in your projects ([except lines you approve](workflows.md)). Hooks and scripts make no network calls; the `/retro-review` and `/token-review` digests go to the model (Anthropic API) like any session content.

`/jvm` and `/local-ai` read Claude Code transcripts (`<CLAUDE_HOME>\projects\`) for sessions that ended without `/memorize` and send the model your messages, Claude's replies and edited paths, secrets redacted. Nothing is read after `/privacy off`; an excluded project's transcript may be opened to learn its folder, but nothing from it reaches the context.

## Excluding client and NDA projects

For each client or NDA root folder (Step 5 of `docs\install-common.md`), run:

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' exclude add 'D:/work/client-a'
```

Nothing under it is logged after that. Check with `exclude list`; undo with `exclude remove '<folder>'`. Then run `setup done`. Paths must be absolute with a drive letter (`D:/work/x`); Git Bash (`/d/work`), UNC, `\\?\`, 8.3, relative and drive-only forms are refused.

If you skip Step 5, `/jvm` and `/local-ai` ask on first use (while `setup status` prints `pending`): reply with one `/privacy exclude <folder>` per folder, or `/privacy none`. Prompts sent before you answer, the first included, may already be logged: answer during install, or `forget` afterwards.

## A new client project later

1. Inside that project, run `/privacy exclude` (root: nearest parent with `.git`, else current folder), or `/privacy exclude <absolute path>` from anywhere.
2. If it was already logged, run `/privacy forget`.

Other forms: `/privacy status`, `/privacy list`, `/privacy none`, `/privacy off`, `/privacy on`.

## Forgetting a project

`forget 'D:/work/client-a'` is a dry run printing counts and the slug (`project: client-a`). Confirm with that slug:

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' forget 'D:/work/client-a' --delete --expect-slug client-a
```

A wrong or missing `--expect-slug` deletes nothing. No path = current project. `/privacy forget` does both steps, deleting only after you confirm the slug in a later message. Irreversible; erases only that project's prompt log and worklog rows, never `reports\`, `retro\`, `state\` or `usage\`: delete those by hand.

## Kill switch

`off` (creates an `OFF` file) or `AGENT_STACK_LOG=off` stops all logging; `on` removes the file.

## Deleting data

- `purge --older-than-days N` deletes older files in `ai-log\`, `worklog\`, `reports\` (not `usage\`); `--dry-run` only counts them. Nothing is deleted automatically.
- To delete everything, remove `<CLAUDE_HOME>\agent-stack` (hooks included). Irreversible.

Subcommands run as `& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' <subcommand>`; placeholders: `docs\install-common.md`.
