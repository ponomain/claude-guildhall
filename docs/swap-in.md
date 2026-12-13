# Swap-in: replacing live agents with the JVM-backend stack

Documentation only. Nothing here runs automatically. You run every command yourself, one at a time.

Placeholders (replace before running):

- `<CLAUDE_HOME>`: your user-level `.claude` folder, e.g. `%USERPROFILE%\.claude` (in PowerShell: `$env:USERPROFILE\.claude`).
- `<STACK_DIR>`: the downloaded repository folder.
- `<BACKUP_DIR>`: a new, empty folder outside `<CLAUDE_HOME>`.
- `<PY>`: full path to a Python 3.12 `python.exe`.
- `<YOUR_NOTES_DIR>`: optional, used only when retiring old agents: a folder of your own notes, briefs or work logs to search for old agent names. Without one, delete `,"<YOUR_NOTES_DIR>"` from that command.

## Prerequisites and warning

- This replaces **global (user-level) agents**. They apply to every Claude Code session on this machine.
- Read this whole file before running anything.
- Close running Claude Code sessions. Agent lists load at session start.
- Every command below is explained in one sentence: what it changes, what it does not touch, how to undo it.

## Step 0: back up

```powershell
Copy-Item -Recurse "<CLAUDE_HOME>\agents" "<BACKUP_DIR>\agents"
```

Copies your current agents into the backup; changes nothing in `<CLAUDE_HOME>`; undo by deleting `<BACKUP_DIR>\agents`.

```powershell
Copy-Item -Recurse "<CLAUDE_HOME>\skills" "<BACKUP_DIR>\skills"
```

Copies your current skills into the backup; changes nothing in `<CLAUDE_HOME>`; undo by deleting `<BACKUP_DIR>\skills`.

```powershell
(Get-ChildItem -Recurse -File "<CLAUDE_HOME>\agents").Count; (Get-ChildItem -Recurse -File "<BACKUP_DIR>\agents").Count
```

Read-only: prints the file count of the original and of the backup. The two numbers must match. Repeat with `skills` instead of `agents`. Do not continue if they differ.

## Step 1: install the shared rules file

```powershell
New-Item -ItemType Directory -Force "<CLAUDE_HOME>\jvm-backend"
```

Creates the folder `<CLAUDE_HOME>\jvm-backend`; touches nothing else; undo by deleting that folder.

```powershell
Copy-Item "<STACK_DIR>\jvm-backend\COMMERCIAL.md" "<CLAUDE_HOME>\jvm-backend\COMMERCIAL.md"
```

Installs the shared mode and commercial-scope rules; touches nothing else; undo by deleting that one file.

Why this path:

- Do **not** put `COMMERCIAL.md` into `<CLAUDE_HOME>\agents`. Claude Code loads every `.md` file in that folder as an agent definition, so the rules file would show up as a broken agent.
- The agents read this file **only** from the user-level path `~/.claude/jvm-backend/COMMERCIAL.md`. A copy inside a project is ignored on purpose, so a client repository cannot change or relax the rules.

## Step 2: install the agents

```powershell
Copy-Item "<STACK_DIR>\jvm-backend\agents\*.md" "<CLAUDE_HOME>\agents\"
```

Copies the 11 new agent files into your agents folder; does not delete any file; undo by deleting the files listed below (and, if you had one before, restoring `git-repo-maintainer.md` from `<BACKUP_DIR>\agents`).

The 11 files:

1. `jvm-engineer.md`
2. `spring-engineer.md`
3. `jvm-build-engineer.md`
4. `jvm-qa-engineer.md`
5. `jvm-code-reviewer.md`
6. `jvm-security-auditor.md`
7. `jvm-performance-engineer.md`
8. `jvm-codebase-auditor.md`
9. `jvm-migration-engineer.md`
10. `tutor.md`
11. `git-repo-maintainer.md`: if you already have a file of this name, it is **overwritten**; your old version is in `<BACKUP_DIR>\agents`.

The shared agent `prompt-engineer` writes and edits agent instruction files. Skip it if you already installed it with the local-AI pack. First check for a file of that name (read-only):

```powershell
Test-Path "<CLAUDE_HOME>\agents\prompt-engineer.md"
```

`True` means the copy below **overwrites** your file; your old version is in `<BACKUP_DIR>\agents`. The installer, by contrast, keeps your file unless you choose to replace it.

```powershell
Copy-Item "<STACK_DIR>\common\agents\prompt-engineer.md" "<CLAUDE_HOME>\agents\"
```

Adds the agent `prompt-engineer`; touches no other file; undo by deleting it, or by restoring your old copy from `<BACKUP_DIR>\agents`.

Start a new session and run `/agents`. Continue only if all 11 new agents are listed.

## Step 3: install the skills

The stack has 8 skills: `adr-hexagonal`, `codebase-onboarding`, `db-migrations`, `inherit-legacy-style`, `kafka-consumers`, `kotlin-backend`, `spring-ai-mcp`, `verification-loop`.

```powershell
Get-ChildItem "<STACK_DIR>\jvm-backend\skills" -Directory | ForEach-Object { "$($_.Name): exists=$(Test-Path "<CLAUDE_HOME>\skills\$($_.Name)")" }
```

Read-only: prints each skill name and whether a skill folder of that name already exists. For every `exists=True`, decide first: keep yours (skip that skill) or replace it (your copy is in `<BACKUP_DIR>\skills`).

```powershell
Copy-Item -Recurse "<STACK_DIR>\jvm-backend\skills\adr-hexagonal" "<CLAUDE_HOME>\skills\adr-hexagonal"
```

Installs one skill folder; touches no other skill; undo by deleting `<CLAUDE_HOME>\skills\adr-hexagonal`. Repeat for each of the 8 names. If the target folder already exists, delete it first, or `Copy-Item` nests the copy inside it.

## Step 4: verify

1. Start a new Claude Code session.
2. Run `/agents`. The 11 new agents are listed.
3. Make a throwaway project (an empty folder with one small `.java` file). Ask `jvm-codebase-auditor` for a read-only audit of it.
4. The first line of its report must be `Mode: commercial (...)`, e.g. `Mode: commercial (default)`. If not, check Step 1.
5. If Python is installed, run the repository checker:

```powershell
& '<PY>' -I "<STACK_DIR>\tools\check_agents.py" "<STACK_DIR>"
```

Read-only: checks the agent definitions in the repository against the stack's invariants; `-I` makes Python ignore environment variables and the current folder; writes nothing.

## Optional: retire old java-* agents

Only if you have the older `java-*` agents, and only after Step 4 passes. Old and new names:

| Old name | New name |
|---|---|
| java-engineer | jvm-engineer |
| spring-boot-engineer | spring-engineer |
| java-build-engineer | jvm-build-engineer |
| java-qa-engineer | jvm-qa-engineer |
| java-code-reviewer | jvm-code-reviewer |
| java-security-auditor | jvm-security-auditor |
| java-performance-engineer | jvm-performance-engineer |
| java-tutor | tutor |
| git-repo-maintainer | git-repo-maintainer (unchanged) |

`tutor` has a wider scope than `java-tutor`: it covers Java and Kotlin, and both learning and understanding a foreign codebase.

```powershell
New-Item -ItemType Directory -Force "<BACKUP_DIR>\retired-agents"
```

Creates a folder for the retired files; touches nothing in `<CLAUDE_HOME>`; undo by deleting it.

```powershell
Move-Item "<CLAUDE_HOME>\agents\java-engineer.md" "<BACKUP_DIR>\retired-agents\"
```

Moves one old agent out of the agents folder (no deletion); touches no other file; undo by moving it back. Repeat once per old name in the table except `git-repo-maintainer`.

Then update references to the old names. Look in your own `CLAUDE.md` files, work logs, notes and memory files, saved briefs, and any scripts that name agents.

```powershell
Get-ChildItem -Path "<CLAUDE_HOME>","<YOUR_NOTES_DIR>" -Recurse -File -Include *.md | Select-String -Pattern 'java-engineer|spring-boot-engineer|java-build-engineer|java-qa-engineer|java-code-reviewer|java-security-auditor|java-performance-engineer|java-tutor' -List
```

Read-only: searches every `.md` file in both folders and all their subfolders, and prints the first matching line of each file that mentions an old agent name; changes nothing. For scripts, extend the filter, e.g. `-Include *.md,*.ps1,*.py`. Edit the hits by hand. Old rows in a work log are history: leave them, or add a note.

Start a new session and run `/agents`: the 8 old names are no longer listed.

## Rollback

```powershell
Remove-Item "<CLAUDE_HOME>\agents\jvm-*.md","<CLAUDE_HOME>\agents\spring-engineer.md","<CLAUDE_HOME>\agents\tutor.md"
```

Deletes the new agent files; does not touch the other agents; undo by repeating Step 2. Check the matched list with `Get-ChildItem` first if you had your own `jvm-*` agents. If you had no `git-repo-maintainer.md` before Step 2, also delete that file; the same goes for `prompt-engineer.md`, unless the local-AI pack still uses it.

```powershell
Copy-Item "<BACKUP_DIR>\agents\*" "<CLAUDE_HOME>\agents\" -Recurse -Force
```

Restores every backed-up agent, including your old `git-repo-maintainer.md` and any retired `java-*` agents, if you had them; overwrites same-named files only.

Then delete each installed skill folder from Step 3, copy back any skills you replaced from `<BACKUP_DIR>\skills`, delete `<CLAUDE_HOME>\jvm-backend`, and revert any reference edits you made while retiring old agents. Start a new session.

## Known limitation: prompt-capture hooks

If you have a global hook that logs your prompts into any repository that contains a marker line, that hook can write your prompts into a **client** repository. The stack never creates such a marker in commercial mode, but it cannot disable your hooks. Review the `hooks` section of `<CLAUDE_HOME>\settings.json` before using the stack on client code.
