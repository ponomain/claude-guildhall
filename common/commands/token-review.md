---
description: Token-usage review - builds a safe digest of token spend across all projects, runs token-analyst behind its hook barrier, records decisions on its advice. Separate from /retro-review.
argument-hint: "[Nd | YYYY-MM-DD..YYYY-MM-DD | last | all]"
disable-model-invocation: true
---

Argument: `$ARGUMENTS`
Session id: `${CLAUDE_SESSION_ID}`

`TD` below means `'<PY>' -I '<HOOKS_DIR>/token_digest.py'`; `AG` means `'<PY>' -I '<HOOKS_DIR>/advice_guard.py'`. Run every command with the Bash tool, one command per call, exactly as written. Do not read the digest yourself. Match the quoted script output lines literally.

1. Let `P` = the argument with outer whitespace trimmed. If `P` does not fully match `^(|\d{1,4}d|\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2}|last|all)$`, run nothing; tell the user (in their language) the allowed forms: none (since the last mark, else 7 days), `Nd`, `YYYY-MM-DD..YYYY-MM-DD`, `last`, `all`; stop. Never put a non-matching value into a command.
2. Run `TD [P] [--current-session <id>]`: omit `P` if empty; add `--current-session <id>` only if the session id above matches `^[0-9A-Za-z-]{8,64}$`. Exit 3: say the period is empty, stop. Any other non-zero exit: show the output, stop. On exit 0 take the digest path from the printed line `Digest: <path>`. It must be an absolute drive-letter path (`X:\...`) ending in `\usage\advice\digest.md` with no `..`, `~`, `%` or `$`; otherwise stop and show the line. Advice folder = the digest's folder. Canary = `barrier-canary.txt` in the parent of the advice folder (the `usage` folder), written as a full absolute path, never with `..`.
3. Run `'<PY>' -I -c "import pathlib; print(pathlib.Path.home())"`. If the output is one absolute drive-letter path without `%` or `$`, Claude folder = `<that path>\.claude`; otherwise Claude folder = `none`.
4. Run `AG --ensure-canary`. Any non-zero exit: tell the user the barrier canary could not be created (quote the output), stop.
5. Announce the launch per `<DELEGATION>` (DELEGATION.md, rule announce-before-launch) and wait for the user's explicit yes; on no, stop. Agent: `subagent_type: token-analyst`, `model: opus`, description `[wl:token-review] advice for <P or mark>`, prompt:
   ```
   Digest: <digest path>
   Canary: <canary path>
   Advice folder: <advice folder>
   Claude folder: <Claude folder>
   Language: <the user's current language>
   Analyze the digest per your instructions.
   ```
6. Run `TD --check-run`. Unless the output is exactly `Barrier: ok`, tell the user the barrier was not confirmed (quote the line): the report is rejected; show no advice, skip steps 7-8. Same if the agent reported `barrier not working`.
7. Show the report path and the agent's `R…` lines (advice lines only, short). Ask which to accept. Append one row per advice to `<advice folder>\decisions.md` (if missing, create it with `| Date | Advice | Decision |` and `|---|---|---|`): `| <today YYYY-MM-DD> | <R-number>: <gist> | accepted / rejected / later |`; unanswered = `later`.
8. Only if `P` is empty: run `TD --commit` and show its output line.

Tell the user: accepted advice is applied separately by the user (instruction-file changes by whoever maintains those files); this command and its agent never edit agents, skills, commands or `CLAUDE.md`. The token data, digest and report are stored on this machine and the hooks and scripts make no network calls, but what the session and its subagent read, including the digest, goes to the model (Anthropic API) like other session content.
