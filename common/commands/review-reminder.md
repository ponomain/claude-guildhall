---
description: Review reminder - switches on or off, or shows, the weekly reminder to run /retro-review and /token-review.
argument-hint: "[on | off | status]"
disable-model-invocation: true
---

Argument: `$ARGUMENTS`

Run the command with the Bash tool, exactly as written. This command never edits `settings.json`, agents, skills or other commands, and never launches an agent.

1. Let `P` = the argument with outer whitespace trimmed. If `P` does not fully match `^(|on|off|status)$`, run nothing; tell the user (in their language) the allowed forms: none (same as `status`), `on`, `off`, `status`; stop. Never put a non-matching value into a command. Empty `P` means `status`.
2. Run `'<PY>' -I '<HOOKS_DIR>/review_reminder.py' <P>`. Show its output line. Any non-zero exit: show the output, stop.

Tell the user (in their language, one or two sentences): the reminder appears at the start of a new session when /retro-review or /token-review has not been run for 7 days or more, at most once a week; `/review-reminder on` or `/review-reminder off` switches it.
