# Swap-in: replacing your existing local-ai agents with the generic local-ai pack

Nothing here runs automatically. You run every command yourself, one at a time.

This pack has 9 agents, 15 skills and one shared rules file, all in `<STACK_DIR>\local-ai`. The common layer (logging, guard, commands such as `/local-ai`) is a separate install: [install-common.md](install-common.md).

Placeholders (replace before running):

- `<CLAUDE_HOME>`: your user-level `.claude` folder, e.g. `%USERPROFILE%\.claude` (in PowerShell: `$env:USERPROFILE\.claude`).
- `<STACK_DIR>`: the downloaded repository folder.
- `<BACKUP_DIR>`: a new, empty folder outside `<CLAUDE_HOME>` and outside your project.
- `<PY>`: full path to a Python 3.12 `python.exe`.
- `<AGENTS_DIR>` and `<SKILLS_DIR>`: where your **existing** local-ai agents and skills live. Choose one scope and use it for every step:
  - **User-level:** `<AGENTS_DIR>` = `<CLAUDE_HOME>\agents`, `<SKILLS_DIR>` = `<CLAUDE_HOME>\skills`. Applies to every Claude Code session on this machine.
  - **Project-level:** `<AGENTS_DIR>` = `<PROJECT>\.claude\agents`, `<SKILLS_DIR>` = `<PROJECT>\.claude\skills`, where `<PROJECT>` is the project folder. Applies only to that project.

## 1. Prerequisites and warning

- **The 9 agents have the same names as the agents of an existing local-ai stack. Installing them overwrites any file of the same name in `<AGENTS_DIR>`, with no prompt.** Do the backup in Step 0 first, and do not skip the check at the end of it.
- Read this whole file before running anything.
- Close running Claude Code sessions. Agent lists load at session start.

## 2. Step 0: back up

```powershell
New-Item -ItemType Directory -Force "<BACKUP_DIR>"
```

Creates the backup folder if it does not exist; touches nothing else; undo by deleting `<BACKUP_DIR>`.

```powershell
Copy-Item -Recurse "<AGENTS_DIR>" "<BACKUP_DIR>\agents"
```

Copies your current agents into the backup; changes nothing in `<AGENTS_DIR>`; undo by deleting `<BACKUP_DIR>\agents`. If it reports that `<AGENTS_DIR>` does not exist, you have no agents in that scope: skip this and the matching count check.

```powershell
Copy-Item -Recurse "<SKILLS_DIR>" "<BACKUP_DIR>\skills"
```

Copies your current skills into the backup; changes nothing in `<SKILLS_DIR>`; undo by deleting `<BACKUP_DIR>\skills`. If it reports that `<SKILLS_DIR>` does not exist, skip this and the matching count check.

```powershell
(Get-ChildItem -Recurse -File "<AGENTS_DIR>").Count; (Get-ChildItem -Recurse -File "<BACKUP_DIR>\agents").Count
```

Read-only: prints the file count of the original and of the backup. The two numbers must match. Repeat with `<SKILLS_DIR>` and `<BACKUP_DIR>\skills` instead. Do not continue if they differ.

```powershell
Get-ChildItem "<STACK_DIR>\local-ai\agents" -Filter *.md | ForEach-Object { "$($_.Name): will overwrite=$(Test-Path "<AGENTS_DIR>\$($_.Name)")" }
```

Read-only: prints each of the 9 new agent file names and whether a file of that name already exists in `<AGENTS_DIR>`. Every `will overwrite=True` is a file Step 2 will replace; each of those is already in your backup.

## 3. Step 1: install the shared rules file

```powershell
New-Item -ItemType Directory -Force "<CLAUDE_HOME>\local-ai"
```

Creates the folder `<CLAUDE_HOME>\local-ai`; touches nothing else; undo by deleting that folder.

```powershell
Copy-Item "<STACK_DIR>\local-ai\LOCAL-AI-COMMON.md" "<CLAUDE_HOME>\local-ai\LOCAL-AI-COMMON.md"
```

Installs the shared rules (read path, dependency changes, GitHub read-only, no unasked commits, untrusted content, approval source); touches nothing else; undo by deleting that one file.

Why this path, even if you chose project-level for the agents:

- Install this file **only** at the user-level path `<CLAUDE_HOME>\local-ai\LOCAL-AI-COMMON.md`. The agents read it from `~/.claude/local-ai/LOCAL-AI-COMMON.md` and nowhere else. A copy inside a project is ignored on purpose, so a project repository cannot change or relax the rules.
- Do **not** put `LOCAL-AI-COMMON.md` into `<AGENTS_DIR>`. Claude Code loads every `.md` file in an agents folder as an agent definition, so the rules file would show up as a broken agent.
- If the file is missing or unreadable, each agent stops at the start of its task and reports that; it does not continue on its own definition alone.

## 4. Step 2: install the agents

```powershell
New-Item -ItemType Directory -Force "<AGENTS_DIR>"
```

Creates the agents folder if it does not exist yet (for example a new project); changes nothing if it exists; undo by deleting the folder only if it was empty before.

```powershell
Copy-Item "<STACK_DIR>\local-ai\agents\*.md" "<AGENTS_DIR>\"
```

Copies the 9 new agent files into your agents folder and **overwrites** any file of the same name; does not delete any other file; undo by restoring from `<BACKUP_DIR>\agents` (see Rollback) and deleting any of the files below that did not exist before.

The 9 files:

1. `local-ai-app-tech-lead.md`
2. `local-ai-app-qa-engineer.md`
3. `local-ai-app-performance-engineer.md`
4. `local-ai-app-security-auditor.md`
5. `local-ai-app-systems-engineer.md`
6. `local-ai-app-release-engineer.md`
7. `local-ai-app-ux-designer.md`
8. `local-ai-app-i18n-engineer.md`
9. `local-ai-app-repo-maintainer.md`

The names are unchanged, so references to these agents in your notes and scripts keep working. If you keep customisations in an old agent file, port them from `<BACKUP_DIR>\agents` by hand now: the backup is the only copy of your old text.

The shared agent `prompt-engineer` writes and edits agent instruction files. Skip it if you already installed it with the JVM pack. First check for a file of that name (read-only):

```powershell
Test-Path "<AGENTS_DIR>\prompt-engineer.md"
```

`True` means the copy below **overwrites** your file; your old version is in `<BACKUP_DIR>\agents`. The installer, by contrast, keeps your file unless you choose to replace it.

```powershell
Copy-Item "<STACK_DIR>\common\agents\prompt-engineer.md" "<AGENTS_DIR>\"
```

Adds the agent `prompt-engineer`; touches no other file; undo by deleting it, or by restoring your old copy from `<BACKUP_DIR>\agents`.

Start a new session and run `/agents`. Continue only if all 9 agents and `prompt-engineer` are listed.

## 5. Step 3: install the skills

Each of the 15 skills is a folder with one `SKILL.md`.

```powershell
Get-ChildItem "<STACK_DIR>\local-ai\skills" -Directory | ForEach-Object { "$($_.Name): exists=$(Test-Path "<SKILLS_DIR>\$($_.Name)")" }
```

Read-only: prints each skill name and whether a skill folder of that name already exists in `<SKILLS_DIR>`. For every `exists=True`, decide first: keep yours (skip that skill) or replace it (your copy is in `<BACKUP_DIR>\skills`). Skills with `exists=False` can simply be installed.

```powershell
New-Item -ItemType Directory -Force "<SKILLS_DIR>"
```

Creates the skills folder if it does not exist yet; changes nothing if it exists; undo by deleting the folder only if it was empty before.

```powershell
Copy-Item -Recurse "<STACK_DIR>\local-ai\skills\ai-app-security" "<SKILLS_DIR>\ai-app-security"
```

Installs one skill folder; touches no other skill; undo by deleting `<SKILLS_DIR>\ai-app-security`. Repeat for each skill you decided to install. If the target folder already exists, delete it first (your copy is in the backup), or `Copy-Item` nests the copy inside it.

Two optional external skills that shipped files mention are not shipped here: see [plugins.md](plugins.md). The pack works without them.

### The `llm-app` part

The `llm-app` part is 2 agents (`llm-app-engineer`, `llm-app-reviewer`) in `<STACK_DIR>\llm-app\agents`, 3 skills in `<STACK_DIR>\llm-app\skills`, and `ai-app-security` from this pack. It needs no shared rules file, command or hook. To add it by hand:

1. Run the overwrite check from Step 0 with `<STACK_DIR>\llm-app\agents` in place of `<STACK_DIR>\local-ai\agents`.
2. Copy the two agents as in Step 2, with `<STACK_DIR>\llm-app\agents\*.md` as the source, and `prompt-engineer` if you do not have it yet.
3. Run the first two commands of this step with `<STACK_DIR>\llm-app\skills`, then copy each skill folder from there and `ai-app-security` the same way.

The agents read their skills from `<CLAUDE_HOME>\skills` only, so install the skills at user level even if the agents are project-level.

## 6. Step 4: verify

1. Start a new Claude Code session in the scope you chose (any session for user-level, or a session in `<PROJECT>` for project-level).
2. Run `/agents`. The 9 agents are listed.
3. Make a throwaway project (an empty folder with one small source file). Ask `local-ai-app-tech-lead` for a read-only review of it.
4. Check that the agent's **first action** is reading `~/.claude/local-ai/LOCAL-AI-COMMON.md`. If it instead reports that the file is missing, check Step 1.
5. If Python is installed, run the repository checker:

```powershell
& '<PY>' -I "<STACK_DIR>\tools\check_agents.py" "<STACK_DIR>"
```

Read-only: checks the agent definitions in the repository against the stack's invariants; `-I` makes Python ignore environment variables and the current folder; writes nothing.

## 7. Rollback

```powershell
Copy-Item "<BACKUP_DIR>\agents\*" "<AGENTS_DIR>\" -Recurse -Force
```

Restores every backed-up agent, overwriting the same-named files the pack replaced; does not delete any file. Then delete by hand any of the 9 files listed in Step 2, and `prompt-engineer.md`, that you did not have before (compare with `<BACKUP_DIR>\agents`).

```powershell
Remove-Item -Recurse "<SKILLS_DIR>\ai-app-security"
```

Deletes one installed skill folder; touches no other skill; undo by repeating Step 3. Repeat once per skill you installed in Step 3, then copy back from `<BACKUP_DIR>\skills` any skill you chose to replace.

```powershell
Remove-Item -Recurse "<CLAUDE_HOME>\local-ai"
```

Deletes the shared rules folder and the file inside it; touches nothing else; undo by repeating Step 1. Do this only if you no longer use any pack agent. Start a new session afterwards.

## 8. Known limitation: stricter commit and GitHub rules

The shared rules say no `git commit` and no `git init` unless you or the brief asks. `local-ai-app-repo-maintainer` is stricter still: it needs your approval for every single commit, and approval of one commit does not cover the next. GitHub writes (push, PR and issue actions, releases, workflow files, repository settings) always need your explicit approval for that specific action. Agents stop and ask at each of these points; this is intended.
