---
description: Save "Where we stopped" notes like /memorize, then ask before clearing this conversation.
argument-hint: "[jvm | local-ai]"
disable-model-invocation: true
---

Argument: `$ARGUMENTS`

Do this yourself: launch no agents, run no git commands, edit no settings.

1. `Read` `<COMMANDS_DIR>/memorize.md` and carry out its steps exactly, with `$ARGUMENTS` there meaning the argument above, unchanged. (`/memorize` cannot be called through the Skill tool: it sets `disable-model-invocation`.) If the file cannot be read, say that nothing was saved or cleared; stop. Do not retell its steps here or to the user.
2. Go on only if all five sections were saved. If memorize's step 7 names any unsaved section, or it stopped early (slug not determined, `ST get` failed, stack unclear and unanswered), do not clear: say in one or two lines which part failed and that the session was left as it is. Stop.
3. Check that this session can be cleared by a tool. `mcp__ccd_session_mgmt__clear_session` exists only in the Claude desktop app. If its schema is not loaded, load it with ToolSearch `select:mcp__ccd_session_mgmt__clear_session`. If it cannot be loaded (CLI, IDE, no ToolSearch), ask nothing and clear nothing: say the notes are saved and the user can type `/clear` themselves. Stop.
4. Ask one question with AskUserQuestion, in the user's language, with the explanation in the question text itself: the notes are saved; clearing empties this conversation and also stops this session's background commands, subagents and loops (a hand-typed `/clear` does not stop them); "Undo clear" brings the conversation back. Options, in this order: "Yes, clear" and "No, keep the session", both in the user's language. Ask even if the user seems sure: the command may have been typed instead of `/memorize`.
5. Only on "Yes, clear": write everything you still need to say first, then call `mcp__ccd_session_mgmt__clear_session` with `session_id` `"self"` as the last action; the clear happens when the turn ends and nothing carries over. If the app asks the user to approve the call, that is expected. If the call is denied or fails, say the session was kept; do not retry.
6. On "No", any other answer, or no answer: do not call it; say the session was kept. Never clear in any other case.
