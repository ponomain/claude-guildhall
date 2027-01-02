<!-- Optional blocks: paste a block into your own global or project CLAUDE.md; you edit that file yourself. Each block runs from its "##" heading to the next, is independent and can be removed on its own. -->

## Explain every approval request (optional block)

Applies whenever you ask the user to approve or decide something, in chat or an approval dialog. It adds to other rules and replaces none.

- One decision per ask. Short, in the user's language, next to the question.
- Say what (exact files, targets, scope), why (the goal), and why this way: what happens if it is not done, and whether it can be undone.
- For each shell command: the exact command in a code block, then plain words on what it does, including non-obvious flags and pipes, what it changes on disk or a remote, and what it does not touch.
- Before a tool call that opens a permission dialog, put the explanation in the chat message just before it. One command per call, no `;` or `&&` chains.

## Documentation rules (optional block)

For documents people read; the last item also covers code comments, docstrings, Javadoc and KDoc. Not for CLAUDE.md, SKILL.md, HANDOFF.md, agent definitions, plans, specs or WORKLOG.md.

- Write for a reader with one task: what to do first, then explanations.
- State each fact once; elsewhere, link to it. Do not retell code or the obvious. Users do not read code, so user docs are still needed.
- Write only what the code confirms: no invented features, flags or plans. If unsure, check or leave it out.
- Do not create .md files unless asked, except to move a topic out of an overfull file (say so). Work reports go in chat, not the repository.
- No "Overview", "Introduction", "Conclusion", "Benefits" or "Roadmap" sections unless asked.
- Paragraphs of up to three sentences. Lists only for steps or 3+ items of one kind. No emoji, decorative headings or bold, or advertising tone.
- Describe the current state, not history. One term per concept.
- README of about 80 lines: what it is, install, run, where to look next. Details go in separate files, one topic each.
- Commands and examples run as written; explain any placeholder.
- Before handing over: cut what loses no information, but keep what gets written or deleted, what is irreversible and where protection fails (in a README, one line with a link). Check commands, paths and names against the code.
- A code change updates the docs in the same change: replace the old sentence, do not append a caveat.
- If the `humanize-writing` skill is available, apply it when writing or reviewing these documents; it governs wording, and these rules win on conflict. A subagent without the Skill tool reads its `SKILL.md` at the path given in its brief. If it is not available, say so. Also write code comments, docstrings, Javadoc and KDoc with it if it is installed: any comment rule you follow decides what stays, the skill governs wording; a subagent without the Skill tool finds its `SKILL.md` with Glob `**/humanize-writing/**/SKILL.md` under `~/.claude/plugins`. If it is not installed, write comments without it and do not mention it. It is an optional third-party Claude Code plugin: `humanize-writing@traction` from the marketplace `Traction-AI-Labs/skills`.

## Work with superpowers (optional block)

Applies only when `superpowers:` skills are listed in the session.

- Start substantial implementation work from `superpowers:using-superpowers`. The skills set the process; the agents still write and review the code.
- By default the matching agent executes a plan, with the plan as its brief. This needs no git.
- An agent without the Skill tool gets the process requirements in its brief.
- If you use the announce-before-launch rule, it also covers launches a skill asks for.
- Approval and GitHub-write rules still apply to commit, push, PR and merge steps a skill asks for; a skill never counts as the user's approval.

## Check UI changes with impeccable (optional block)

Applies after the session or an agent changes UI, when the `impeccable` skill is installed.

- Run its `audit` and `critique` on the changed screens before calling the task done.
- An agent without the Skill tool gets the path to its `SKILL.md` in its brief and reads it itself.

## Check Svelte files with svelte-autofixer (optional block)

Applies when an agent changes Svelte files and a pinned `@sveltejs/mcp` is installed.

- Put the absolute path to its `dist/index.mjs` in the agent's brief, and say whether the project is trusted.

## Check Rust changes against rust-skills (optional block)

Applies when an agent writes, changes or reviews `.rs` files or `Cargo.toml` and the `rust-skills` skill is installed.

- Read its `SKILL.md` and the rule files it names for that code. An agent without the Skill tool gets the path to its `SKILL.md` in its brief and reads it itself.
- Its examples are third-party and not verified: the project's own rules win, and `cargo clippy` and `cargo fmt` still run.
- Code with `unsafe` gets a separate review.
