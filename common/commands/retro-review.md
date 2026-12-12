---
description: Retro review - builds a redacted digest of worklog and prompt-log rows, runs retro-analyst behind its hook barrier, records decisions on its advice about instructions and prompting habits.
argument-hint: "[Nd | YYYY-MM-DD..YYYY-MM-DD | last | all]"
disable-model-invocation: true
---

Argument: `$ARGUMENTS`

`RD` below means `'<PY>' -I '<HOOKS_DIR>/retro_digest.py'`. Run every command with the Bash tool, one command per call, exactly as written. Do not read the digest yourself.

1. Let `P` = the argument with outer whitespace trimmed. If `P` does not fully match `^(|\d{1,4}d|\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2}|last|all)$`, run nothing; tell the user (in their language) the allowed forms: none (everything not yet reviewed), `Nd`, `YYYY-MM-DD..YYYY-MM-DD`, `last`, `all`; stop. Never put a non-matching value into a command.
2. Run `RD [P]` (`P` is a positional argument; omit it if empty). Exit 3: say there is nothing new to review, stop. Any other non-zero exit: show the output, stop. On exit 0 take the path from the printed line `digest: <path> rows: ...`. The digest sits in the `retro` folder; data folder = parent of that `retro` folder. Report path = `<data folder>\reports\retro-<today YYYY-MM-DD>.md`.
3. Announce the launch per `<DELEGATION>` (DELEGATION.md, rule announce-before-launch) and wait for the user's explicit yes; on no, stop. Agent: `subagent_type: retro-analyst`, `model: opus`, description `[wl:retro-review] advice for <P or marks>`, prompt:
   ```
   Digest: <digest path>
   Report: <report path>
   Language: <the user's current language>
   Analyze the digest per your instructions.
   ```
4. Run `RD --check-run`. Unless the output is exactly `Barrier: ok`, tell the user the barrier was not confirmed (quote the line): the report is rejected; show no advice, skip steps 5-6. Same if the agent reported `barrier not working`.
5. Show the report path and the agent's `R…` lines (advice lines only, short). Ask which to accept. Append one row per advice to `<data folder>\retro\decisions.md` (if missing, create it with `| Date | Advice | Decision |` and `|---|---|---|`): `| <today YYYY-MM-DD> | <R-number>: <gist> | accepted / rejected / later |`; unanswered = `later`.
6. Only if `P` is empty: run `RD --commit` and show its output line.

Tell the user: accepted advice is applied separately by whoever maintains the instruction files; this command never edits agents, skills, commands or `CLAUDE.md` itself. The logs, digest and report are stored on this machine and the hooks and scripts make no network calls, but what the session and its subagent read, including the digest, goes to the model (Anthropic API) like other session content.
