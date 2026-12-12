# Swap-in: replacing live agents with the JVM-backend stack

Documentation only. Nothing here runs automatically. You run every command yourself, one at a time.

Placeholders (replace before running):

- `<CLAUDE_HOME>`: your user-level `.claude` folder, e.g. `%USERPROFILE%\.claude` (in PowerShell: `$env:USERPROFILE\.claude`).
- `<STACK_DIR>`: the downloaded repository folder.
- `<BACKUP_DIR>`: a new, empty folder outside `<CLAUDE_HOME>`.
- `<PY>`: full path to a Python 3.12 `python.exe`.

## 1. Prerequisites and warning

- This replaces **global (user-level) agents**. They apply to every Claude Code session on this machine.
- Read this whole file before running anything.
- Close running Claude Code sessions. Agent lists load at session start.
- Every command below is explained in one sentence: what it changes, what it does not touch, how to undo it.

## 2. Step 0: back up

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

## 3. Step 1: install the shared rules file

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

## 4. Step 2: install the agents

```powershell
Copy-Item "<STACK_DIR>\jvm-backend\agents\*.md" "<CLAUDE_HOME>\agents\"
```

Copies the 11 new agent files into your agents folder; does not delete any file; undo by deleting the files listed below (and restoring `git-repo-maintainer.md` from `<BACKUP_DIR>\agents`).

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
11. `git-repo-maintainer.md`: **overwrites** your existing file of the same name. Your old version is in `<BACKUP_DIR>\agents`.

Start a new session and run `/agents`. Continue to Step 3 only if all 11 new agents are listed.

## 5. Step 3: retire the old agents (only after Step 2 works)

Old names: `java-engineer`, `spring-boot-engineer`, `java-build-engineer`, `java-qa-engineer`, `java-code-reviewer`, `java-security-auditor`, `java-performance-engineer`, `java-tutor`.

```powershell
New-Item -ItemType Directory -Force "<BACKUP_DIR>\retired-agents"
```

Creates a folder for the retired files; touches nothing in `<CLAUDE_HOME>`; undo by deleting it.

```powershell
Move-Item "<CLAUDE_HOME>\agents\java-engineer.md" "<BACKUP_DIR>\retired-agents\"
```

Moves one old agent out of the agents folder (no deletion); touches no other file; undo by moving it back. Repeat once per old name above.

## 6. Step 4: install the skills

The stack has 6 skills: `adr-hexagonal`, `codebase-onboarding`, `db-migrations`, `inherit-legacy-style`, `kotlin-backend`, `verification-loop`.

```powershell
Get-ChildItem "<STACK_DIR>\jvm-backend\skills" -Directory | ForEach-Object { "$($_.Name): exists=$(Test-Path "<CLAUDE_HOME>\skills\$($_.Name)")" }
```

Read-only: prints each skill name and whether a skill folder of that name already exists. For every `exists=True`, decide first: keep yours (skip that skill) or replace it (your copy is in `<BACKUP_DIR>\skills`).

```powershell
Copy-Item -Recurse "<STACK_DIR>\jvm-backend\skills\adr-hexagonal" "<CLAUDE_HOME>\skills\adr-hexagonal"
```

Installs one skill folder; touches no other skill; undo by deleting `<CLAUDE_HOME>\skills\adr-hexagonal`. Repeat for each of the 6 names. If the target folder already exists, delete it first, or `Copy-Item` nests the copy inside it.

## 7. Step 5: update references to old names

Use `docs\rename-map.md` for the old-to-new mapping. Look in: your own `CLAUDE.md` files, work logs, notes and memory files, saved briefs, and any scripts that name agents.

```powershell
Select-String -Path "<CLAUDE_HOME>\**\*.md","<YOUR_NOTES_DIR>\**\*.md" -Pattern 'java-engineer|spring-boot-engineer|java-build-engineer|java-qa-engineer|java-code-reviewer|java-security-auditor|java-performance-engineer|java-tutor' -List
```

Read-only: lists each file that mentions an old agent name; changes nothing. Add more paths (e.g. `*.ps1`, `*.py`) as needed. Edit the hits by hand. `java-tutor` becomes `tutor`, which also covers Kotlin and understanding a foreign codebase. Old rows in a work log are history: leave them, or add a note.

## 8. Step 6: verify

1. Start a new Claude Code session.
2. Run `/agents`. The 11 new agents are listed; the 8 old names are not.
3. Make a throwaway project (an empty folder with one small `.java` file). Ask `jvm-codebase-auditor` for a read-only audit of it.
4. The first line of its report must be `Mode: commercial (...)`, e.g. `Mode: commercial (default)`. If not, check Step 1.
5. If Python is installed, run the repository checker:

```powershell
& '<PY>' -I "<STACK_DIR>\tools\check_agents.py" "<STACK_DIR>"
```

Read-only: checks the agent definitions in the repository against the stack's invariants; `-I` makes Python ignore environment variables and the current folder; writes nothing.

## 9. Rollback

```powershell
Remove-Item "<CLAUDE_HOME>\agents\jvm-*.md","<CLAUDE_HOME>\agents\spring-engineer.md","<CLAUDE_HOME>\agents\tutor.md"
```

Deletes the new agent files; does not touch the other agents; undo by repeating Step 2. Check the matched list with `Get-ChildItem` first if you had your own `jvm-*` agents.

```powershell
Copy-Item "<BACKUP_DIR>\agents\*" "<CLAUDE_HOME>\agents\" -Recurse -Force
```

Restores every backed-up agent, including your old `git-repo-maintainer.md` and the 8 retired agents; overwrites same-named files only.

Then delete each installed skill folder from Step 4, copy back any skills you replaced from `<BACKUP_DIR>\skills`, delete `<CLAUDE_HOME>\jvm-backend`, and revert the Step 5 edits. Start a new session.

## 10. Known limitation: prompt-capture hooks

If you have a global hook that logs your prompts into any repository that contains a marker line, that hook can write your prompts into a **client** repository. The stack never creates such a marker in commercial mode, but it cannot disable your hooks. Review the `hooks` section of `<CLAUDE_HOME>\settings.json` before using the stack on client code.
