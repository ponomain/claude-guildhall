# Install: the common layer (logging, guard, commands)

Nothing here runs automatically. You run every command yourself, one at a time, and make or approve every change to your settings.

This is the manual path. `install.py` in the repository root automates most of it (see [The installer](#the-installer-installpy)); use one of the two. `py install.py --uninstall` removes only what the installer installed; for a manual install use Step 12.

Placeholders: `<CLAUDE_HOME>` = your user-level `.claude` folder (`$env:USERPROFILE\.claude`); `<STACK_DIR>` = the repository folder, cloned from a release tag ([README, Install](../README.md#install)); `<PY>` = full path to a Python 3.12 `python.exe`; `<HOOKS_DIR>` = `<CLAUDE_HOME>/agent-stack/hooks`; `<DELEGATION>` = `<CLAUDE_HOME>/agent-stack/DELEGATION.md` (the launch rules, copied into the data folder `<DATA_DIR>` in Step 6); `<COMMANDS_DIR>` = `<CLAUDE_HOME>/commands`, without a trailing slash.

**Forward slashes everywhere you substitute `<PY>`, `<HOOKS_DIR>`, `<DELEGATION>` or `<COMMANDS_DIR>`** (installed commands, agent, `settings.json`), e.g. `C:/Users/you/AppData/Local/Programs/Python/Python312/python.exe` and `C:/Users/you/.claude/agent-stack/hooks`. No quotes inside the values and no `'` in the paths. Backslashes break in Git Bash and in YAML double-quoted strings. Spaces are fine: the commands and the agent wrap the tokens in single quotes, and the `settings.json` hooks pass each path as its own `args` element (exec form, Step 8). When you run a tool by hand:

- Git Bash: `'C:/path/to/python.exe' -I 'C:/Users/you/.claude/agent-stack/hooks/agent_stack_cli.py' status`
- PowerShell: `& 'C:/path/to/python.exe' -I 'C:/Users/you/.claude/agent-stack/hooks/agent_stack_cli.py' status`

## The installer (`install.py`)

`install.py` needs Windows and Python 3.12 or later. It refuses a virtual environment, connects the hooks to the interpreter that runs it, and does not support a `CLAUDE_CONFIG_DIR` other than your user-level `.claude` folder.

What it does with your choice and your files:

- `/guildhall` is installed with every selection. `jvm`, `local-ai`, `llm-app` and `web` add no hooks, and `tokens` adds `logging`.
- On a later run your previous choice is the default. Answering no to an installed part removes its hooks and files, except files you edited.
- A same-named file that the installer did not write, or that you edited after install, is kept unless you choose to replace it. A replaced file is first copied to `agent-stack\backup\`.
- `--dry-run` asks the same questions about parts, skill settings and the danger card (with `--parts` it asks nothing), shows the plan and changes nothing.
- `--uninstall` lists what it will remove and asks for `yes`. It removes the hook entries first (including the older one-string form) and the skill settings and danger card entry it added, then the installed files you have not edited, and puts back copies it replaced.
- Folders left empty by a removal are deleted, except `agents`, `skills`, `commands` and `agent-stack` themselves. Logs, reports and other data under `agent-stack\` are never removed, and nothing is written through a link or junction below `.claude`.
- In `settings.json` it adds its own hook entries and, with `guard` and your yes, the [skill settings](#skill-settings) and the [danger card](#danger-card) entry, nothing else. An older one-string entry of this stack is converted in place to the exec form, keeping its matcher, timeout and other keys, and any further copy of it is dropped. A `settings.json` of unexpected shape, or one that is a link, is refused before any change.

To install without questions, run this in the repository folder. `--no-exclude` states that you have no client or NDA folders.

```powershell
py install.py --yes --parts logging,guard --no-exclude
```

With `logging`, `--yes` needs `--no-exclude` or `--exclude PATH` (repeatable). On a first run without `--parts` it installs `logging` and `guard`, and `--on-conflict replace` replaces the files it would otherwise keep. `--skill-limits yes|no` answers the question about the skill settings; without it `--yes` uses your last answer, or yes the first time. `--danger-band yes|no` does the same for the danger card.

### Skill settings

With `guard` the installer asks whether to add these to `settings.json`, default yes:

- `"disableSkillShellExecution": true`. A skill or custom command can hold `!` lines, shell commands that run while it loads, with no permission prompt and no `PreToolUse` hook. With the setting Claude Code (2.1.91 or later) puts a placeholder in their place. This covers all your skills and commands, plugins included, so those that need the output of such lines stop working as intended. The stack's own files use none.
- `permissions.ask` rules `Bash(npx skills*)`, `Bash(npx -y skills*)`, `PowerShell(npx skills*)` and `PowerShell(npx -y skills*)`: a prompt before the `skills` installer runs, even if the skill guard fails. Other runners (`pnpm dlx`, `bunx`) and other spellings are left to the skill guard.

Values you already have stay as they are: your own `disableSkillShellExecution: false` is reported and kept, and your `permissions` rules are not changed or repeated. Answering no later, dropping `guard` or uninstalling removes only what the installer added.

The setting does not cover skills bundled with Claude Code. A project's `.claude\settings.local.json` can set it back to `false`, and before Claude Code 2.1.353 so can its `.claude\settings.json`.

### Danger card

With `guard` the installer also asks, default yes, whether to install the danger card: a red card above the prompt that shows the command and its explanation while a question marked `DANGER` waits for your answer. Only the Claude desktop app shows it, and the guard asks the same questions without it. `/danger-band off` hides the card, `/danger-band on` brings it back.

Yes copies the card to `agent-stack\hooks\mods\danger-band` and adds that folder to `CLAUDE_CODE_PLUGIN_DIRS` under `env` in `settings.json`, after any folders already there. Claude Code then loads the card's code in every session. Answering no later, dropping `guard` or uninstalling removes the files and the entry. An entry that was there before the installer ran stays, and the installer tells you that it points to a removed folder.

The installer finds its entry by folder. If you rewrite the entry (for example with `~`) or repeat it, every entry for that folder is removed. An empty `CLAUDE_CODE_PLUGIN_DIRS` or an empty `env` that you had before the install is not put back.

The installer does not add the entry, and says why, in three cases:

- The card's folder holds a same-named file that the installer did not write, and you keep it. Claude Code would run that file's code in every session. Move the file away or choose to replace it, then run `install.py` again.
- `CLAUDE_CODE_PLUGIN_DIRS` lists other folders in your environment but is not set in `settings.json`, where a value could replace yours. Add the folder to your own variable.
- The path of the folder contains `;`, which separates the folders in the variable.

When Claude Code loads the card, it writes a `.claude-plugin\types` folder into the card's folder. The installer does not remove it; after an uninstall you can delete `agent-stack\hooks\mods` yourself.

Before you go back to v0.3.0, uninstall with the newer version, or remove only the card with it:

```powershell
py install.py --danger-band no
```

While the card is installed, the v0.3.0 installer stops with "not an installable destination", also with `--dry-run` and `--uninstall`. Its advice to fix or restore the manifest does not help here. v0.3.0 also drops your answer about the card when it changes the installation, so with a newer version later, answer the question again or pass `--danger-band no`; `--yes` alone installs the card.

### Exit codes and checks

Exit codes: 0 done, 1 a check failed or an error, 2 bad arguments, 3 cancelled.

Checks before and during an install:

- It warns about older prompt-capture hooks and does not remove them (Step 3). With `--yes` they stop the install (exit 1).
- With `logging`, `guard` or `tokens` and Claude Code below 2.1.139 it stops (exit 1), also without `--yes`.
- With `logging` or `tokens` it warns about a Claude Code version below 2.1.295 or one it cannot determine. With `--yes` an older version stops the install (exit 1); an undetermined one does not.
- With `guard` on Claude Code below 2.1.295, or of unknown version, the guard is installed failing open, with a warning; update Claude Code and run `install.py` again. On 2.1.295 or later its entries get `onFailure: block` as in Step 8, and a different value you set is reported and kept.
- With `guard`, it runs the installed guard once with a harmless input before connecting any hook. If that does not exit with code 0 and no output, nothing is connected.
- If a step fails after files were written, the files and `settings.json` are put back. Exclusions added in that run are kept.
- With an `AGENT_STACK_DATA` that the hooks honour (Step 11), it refuses to set up logging or add exclusions, because it writes the exclude list to `agent-stack\` in `.claude` and the hooks would read another folder. Remove the variable or its `data-dir.txt` line, or install logging by hand.

## 1. What is stored where

The common layer adds hooks that log your prompts and subagent runs, a guard that asks before GitHub writes, a guard that asks before skill scripts run or skills are installed, a hook that makes Claude explain a command before you are asked to approve it (Step 8), the commands `/guildhall` (help), `/jvm`, `/local-ai`, `/memorize` (saves their notes before `/clear`), `/memorize-clear` (saves them, then offers to clear: [session memory](workflows.md#session-memory)), `/retro-review`, `/review-reminder` (switches the weekly review reminder, Step 4), `/explain` (who must explain commands, Step 8), `/privacy` (privacy controls, Step 11), and the agent `retro-analyst`.

- `<CLAUDE_HOME>\agent-stack\` holds the hooks (`hooks\`) and all data (`<DATA_DIR>`):
  - `ai-log\`: your prompts, one JSONL file per project and day. `worklog\`: one row per finished subagent run. `state\`: per-project stack state. `state\inbox\`: short-lived text files the `/jvm`, `/local-ai`, `/memorize` and `/memorize-clear` commands write notes into; each is deleted when read. `state\explain\`: one refusal counter per subagent or main session for the command-explanation hook (a number, no command text).
  - `reports\`, `retro\`: retro reports and digests (like `state\`, they keep short prompt excerpts). `reviewed.json`: what was already reviewed.
  - `errors.log`: hook errors (class and place only). `OFF`: kill-switch file. `ai-log-exclude.txt`: excluded project roots. `setup-done`: marks the first-run question answered (Step 5). `review-reminder.json` and `review-reminder.off`: time of the last review reminder and its off switch (Step 4). `explain-mode.txt`: the `/explain` mode (Step 8).
  - `usage\`: only with the optional token accounting (Step 14): per-session token numbers, the `/token-review` digest, advice reports and decisions.
- Logging is on for every project once the hooks are merged: exclude client and NDA projects in Step 5 first. Redaction, network calls and what reaches the model: [privacy.md](privacy.md).

## 2. Back up `settings.json`

```powershell
Copy-Item "<CLAUDE_HOME>\settings.json" "<CLAUDE_HOME>\settings.json.bak"
```

Copies your settings to a backup next to it; changes nothing else; undo by deleting `settings.json.bak`. An existing `.bak` is overwritten: rename it first.

## 3. Disable the legacy prompt-capture hooks (only if you have them)

Most users do not have these hooks; the check in item 1 tells you. **If you have them, this step is required.** The maintainer's older global hooks `ai-log-prompt.ps1` (event `UserPromptSubmit`) and `ai-log-response.ps1` (event `Stop`) write your prompts and replies into `docs\ai-log.md` of **any** repository that contains the line `<!-- ai-log: capture-prompts -->`. A client repository with that file would receive your prompts and could commit or publish them; the new hooks do not close this leak.

1. Check whether they are present (read-only):
   ```powershell
   Select-String -Path "<CLAUDE_HOME>\settings.json" -Pattern 'ai-log-prompt|ai-log-response'
   ```
   No output: skip to Step 4.
2. In an editor, remove from `<CLAUDE_HOME>\settings.json` the whole hook entry whose command mentions `ai-log-prompt.ps1` (under `UserPromptSubmit`) and the one mentioning `ai-log-response.ps1` (under `Stop`). Keep every other hook. If an event array becomes empty, remove that event key. Check the file is valid JSON.
3. Run the check from item 1 again: it must print nothing. Start a new session.

The `.ps1` files themselves can stay; without the settings entries nothing runs them.

Rollback: copy the two entries back from `settings.json.bak` (Step 2), or restore the whole backup (this also drops every later change).

## 4. Copy the hooks

```powershell
New-Item -ItemType Directory -Force "<HOOKS_DIR>"
```

Creates `<CLAUDE_HOME>/agent-stack/hooks`; touches nothing else; undo by deleting `<CLAUDE_HOME>\agent-stack`.

```powershell
Copy-Item "<STACK_DIR>\common\hooks\agent_stack_common.py","<STACK_DIR>\common\hooks\agent_log.py","<STACK_DIR>\common\hooks\agent_stack_cli.py","<STACK_DIR>\common\hooks\state_tool.py","<STACK_DIR>\common\hooks\session_recover.py","<STACK_DIR>\common\hooks\retro_digest.py","<STACK_DIR>\common\hooks\retro_guard.py","<STACK_DIR>\common\hooks\review_reminder.py" "<HOOKS_DIR>/"
```

Copies exactly these 8 files (no tests); touches no other file; undo by deleting them. `session_recover.py` is what `/jvm` and `/local-ai` use to find sessions that ended without `/memorize` ([privacy.md](privacy.md#where)). It cannot recover everything: if two sessions of one project run at the same time and the later one saves the notes, the work the other session did before that save is not recovered.

`review_reminder.py` runs when a new session starts. If `/retro-review` or `/token-review` has not been run for 7 days or more, it shows one message naming those commands, at most once in 7 days. `/token-review` is checked only when `<DATA_DIR>\usage\` exists (Step 14). It reads `reviewed.json` and `usage\advice\state.json` and writes only `review-reminder.json`. In Claude Code, `/review-reminder off` turns the reminder off, `/review-reminder on` turns it on again, and `/review-reminder` alone shows its status. The same from PowerShell:

```powershell
& '<PY>' -I '<HOOKS_DIR>/review_reminder.py' off
& '<PY>' -I '<HOOKS_DIR>/review_reminder.py' on
```

`off` creates `<DATA_DIR>\review-reminder.off`, `on` deletes it; `status` prints whether the reminder is on and when it last showed.

```powershell
Copy-Item -Recurse "<STACK_DIR>\common\hooks\github_guard" "<HOOKS_DIR>/github_guard"
```

Copies the guard folder (`github_guard.py`, `README.md`, `tests\`); undo by deleting it. If it already exists, delete it first, or the copy nests inside it.

```powershell
Copy-Item "<STACK_DIR>\common\hooks\explain_guard.py" "<HOOKS_DIR>/"
```

Copies the command-explanation hook (one standalone file) into `<CLAUDE_HOME>\agent-stack\hooks`; overwrites a same-named file; touches nothing else; undo by deleting it.

```powershell
Copy-Item "<STACK_DIR>\common\hooks\skill_guard.py" "<HOOKS_DIR>/"
```

Copies the skill guard into `<CLAUDE_HOME>\agent-stack\hooks`; overwrites a same-named file; touches nothing else; undo by deleting it. It uses the parser of `github_guard\github_guard.py`, so copy that folder too.

Optional, the [danger card](#danger-card):

```powershell
New-Item -ItemType Directory -Force "<HOOKS_DIR>/mods"
Copy-Item -Recurse "<STACK_DIR>\common\hooks\mods\danger-band" "<HOOKS_DIR>/mods/danger-band"
```

Creates the `mods` folder and copies the card into it, with its test; Step 8 connects it. Undo by deleting `mods\danger-band`. If that folder already exists, delete it first, or the copy nests inside it.

## 5. Exclude client and NDA projects (required, before first use)

Logging starts once Step 8 is merged. First decide: **do you have client or NDA projects?** Run one `exclude add` per root folder (drive-letter path); if none, skip to the last command below. Details: [privacy.md](privacy.md).

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' exclude add 'D:/work/client-a'
```

Adds that folder and everything under it to `ai-log-exclude.txt`; nothing is logged for it afterwards. Undo with `exclude remove '<folder>'`. Then check the list (read-only):

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' exclude list
```

Finally record that you answered:

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' setup done
```

Creates `setup-done`, so `/jvm` and `/local-ai` do not ask again. Undo with `setup reset`. If you skip this, they ask on first use, and prompts sent before your answer may already be logged ([privacy.md](privacy.md)). To stop all logging at any time, use the kill switch in Step 11.

## 6. Copy the commands and the agent

```powershell
Copy-Item "<STACK_DIR>\common\commands\jvm.md","<STACK_DIR>\common\commands\local-ai.md","<STACK_DIR>\common\commands\memorize.md","<STACK_DIR>\common\commands\memorize-clear.md","<STACK_DIR>\common\commands\retro-review.md","<STACK_DIR>\common\commands\review-reminder.md","<STACK_DIR>\common\commands\explain.md","<STACK_DIR>\common\commands\privacy.md" "<CLAUDE_HOME>\commands\"
```

Adds eight slash commands (`privacy.md` is `/privacy`); overwrites same-named files, so check for them first. Undo by deleting the eight files.

```powershell
Copy-Item "<STACK_DIR>\common\commands\guildhall.md" "<CLAUDE_HOME>\commands\"
```

Adds `/guildhall`, the help command; overwrites a same-named file; undo by deleting it. The file has per-part blocks between `<!-- part:X -->` and `<!-- /part -->` lines, which the installer filters. By hand, open the installed copy in an editor:

- For a part you installed, delete only its two marker lines and keep the text.
- For a part you did not install, delete the whole block, marker lines included.

Parts: `logging` and `guard` are this guide (Steps 4 to 8), `tokens` is Step 14. The agents and skills of `jvm`, `local-ai`, `llm-app` and `web`, and the `/commit` command they share, are installed only by `install.py`. The overview's lines about running `install.py` to turn off, update or uninstall apply to installer installs; after a manual install use this guide.

```powershell
Copy-Item "<STACK_DIR>\common\agents\retro-analyst.md" "<CLAUDE_HOME>\agents\"
```

Adds the agent `retro-analyst`; overwrites a same-named file; undo by deleting it.

```powershell
Copy-Item "<STACK_DIR>\common\DELEGATION.md" "<CLAUDE_HOME>\agent-stack\"
```

Copies the launch rules (rule `announce-before-launch`) that `/jvm`, `/local-ai` and `/retro-review` cite as `<DELEGATION>`. Plain text: read by Claude, never executed. Overwrites a same-named file; undo by deleting it. If this copy is missing, the commands still require Claude to announce every subagent launch and wait for your yes.

## 7. Replace the tokens

The installed `jvm.md`, `local-ai.md`, `memorize.md`, `retro-review.md`, `review-reminder.md`, `explain.md`, `privacy.md` and `retro-analyst.md` contain the tokens `<PY>` and `<HOOKS_DIR>`; `jvm.md`, `local-ai.md` and `retro-review.md` also contain `<DELEGATION>`. `memorize-clear.md` contains only `<COMMANDS_DIR>`. The hook `.py` files need no changes.

```powershell
$PY = 'C:/path/to/python.exe'; $HD = 'C:/Users/you/.claude/agent-stack/hooks'; $DL = 'C:/Users/you/.claude/agent-stack/DELEGATION.md'; $CD = 'C:/Users/you/.claude/commands'; "<CLAUDE_HOME>\commands\jvm.md","<CLAUDE_HOME>\commands\local-ai.md","<CLAUDE_HOME>\commands\memorize.md","<CLAUDE_HOME>\commands\memorize-clear.md","<CLAUDE_HOME>\commands\retro-review.md","<CLAUDE_HOME>\commands\review-reminder.md","<CLAUDE_HOME>\commands\explain.md","<CLAUDE_HOME>\commands\privacy.md","<CLAUDE_HOME>\agents\retro-analyst.md" | ForEach-Object { $t = (Get-Content -Raw -Encoding utf8 $_) -replace '<PY>',$PY -replace '<HOOKS_DIR>',$HD -replace '<DELEGATION>',$DL -replace '<COMMANDS_DIR>',$CD; [IO.File]::WriteAllText($_, $t, (New-Object Text.UTF8Encoding $false)) }
```

First put your real forward-slash paths, without inner quotes, into `$PY`, `$HD`, `$DL` and `$CD` (the files already quote each token where it needs it, also in the agent's YAML). It rewrites only these 9 installed copies, as UTF-8 **without** a byte-order mark (PowerShell 5.1 `Set-Content -Encoding utf8` adds one, which can stop a command or agent from loading). Undo by copying them again from Step 6.

[VERIFY] The hook syntax in the agent frontmatter (`hooks: PreToolUse` with `command`, `args`, `onFailure`) may change in new Claude Code versions. Canary check: after the first `/retro-review` run, and after every Claude Code update, the command's step `retro_digest.py --check-run` must print exactly `Barrier: ok`. Anything else means the barrier is not applied: do not use the report until fixed.

## 8. Merge the hooks into `settings.json`

Needs Claude Code 2.1.139 or later (`claude --version`): the entries are in exec form, with `command` = the path to `python.exe` and `args` = a list with one argument per element. Claude Code starts them directly, without a shell, so they work whether or not Git Bash is installed. Older versions ignore `args` and would start Python without the script, so none of these hooks would run.

Open `<STACK_DIR>\common\settings.example.json` and your `<CLAUDE_HOME>\settings.json` in an editor. Do **not** replace your file. Add the example entries to the existing array of each event (`UserPromptSubmit`, `SubagentStop`, `SessionStart`, `PreToolUse`, `PermissionRequest`; create an array that is missing), keeping every hook you already have. Leave out the `PreCompact` and `SessionEnd` entries unless you install token accounting (Step 14): without `usage_report.py` in `<HOOKS_DIR>` they fail on every compaction and session end. Skip the `_comment` key. Replace `<PY>` and `<HOOKS_DIR>` with real forward-slash paths as plain text (no doubling needed): add no quotes inside the strings, spaces need none. Check the result is valid JSON. Start a new session afterwards.

If your `settings.json` already has entries for these scripts in the older one-string form (`"command": "\"<PY>\" -I \"<HOOKS_DIR>/agent_log.py\" prompt"`, without `args`), replace each one with its exec-form entry from the example instead of adding a second one: the older form runs through a shell and fails where Claude Code uses PowerShell. `install.py` makes this replacement itself.

The guard (`github_guard`) forces a permission prompt for GitHub writes, for changes to settings, hooks (also `.git/hooks`), workflow files, instruction files (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude/rules`), agents, skills, commands and MCP server lists, and for risky commands such as sending local files out, and blocks force pushes and recursive deletes of protected folders, so expect more prompts. Its questions start with `🔴 DANGER:` unless they are only about ordinary GitHub writes or package installs. What it asks about, blocks and misses: [its README](../common/hooks/github_guard/README.md).

When the guard cannot run: the example's `Bash|PowerShell|Monitor` and GitHub MCP entries carry `"onFailure": "block"`, so a guard that cannot start, crashes, times out or prints invalid output blocks the call. The key needs Claude Code 2.1.295 or later: **on an older version delete both `"onFailure": "block"` lines** (the guard then fails open). Never add it to the `Edit|Write|NotebookEdit` entry: that one stays fail-open so you can still repair files when the guard is broken. Exception: if the script file is missing (deleted, or a wrong path in `args`), Python exits with code 2, which blocks shell commands, GitHub MCP calls and file edits on every version, with or without `onFailure`; you must then edit `settings.json` by hand outside Claude Code (Step 12).

Before you start a new session, run the guard once by hand, exactly as the entry runs it (read-only; prints nothing and exits 0 when it works):

```powershell
'{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"echo check"}}' | & '<PY>' -I '<HOOKS_DIR>/github_guard/github_guard.py'; $LASTEXITCODE
```

It must print only `0`. Anything else: fix the path in the entry first, or every Bash, PowerShell and Monitor call will be blocked. Recovery if that happens anyway: see Step 12.

The `PermissionRequest` entry of the command-explanation hook, inside `hooks`:

```json
"PermissionRequest": [{"matcher": "Bash|PowerShell|Monitor", "hooks": [{"type": "command", "command": "<PY>", "args": ["-I", "<HOOKS_DIR>/explain_guard.py"], "timeout": 10}]}]
```

When a Bash, PowerShell or Monitor call of the main session or a subagent is about to show you a permission prompt and its `description` is not `what it does | why the task needs it`, the call is refused so that Claude can add it; after 2 refusals you get the prompt with a notice. The hook checks that an explanation is present, not that it is true.

In Claude Code, `/explain subagents` limits the check to subagents, `/explain off` turns it off, `/explain on` turns it on again, and `/explain` alone shows the mode. The environment variable `AGENT_STACK_EXPLAIN` (`subagents` or `off`) overrides the stored mode. The same from PowerShell:

```powershell
& '<PY>' -I '<HOOKS_DIR>/explain_guard.py' off
& '<PY>' -I '<HOOKS_DIR>/explain_guard.py' on
```

Each writes only `explain-mode.txt`. Details and [VERIFY] items: [hook-schema.md, section 5](hook-schema.md#5-command-explanation-hook-explain_guardpy-permissionrequest).

The second `Bash|PowerShell|Monitor` entry under `PreToolUse` is the skill guard (`skill_guard.py`). It asks before a command runs a file from a skill folder or installs a skill. It has no `onFailure` key; the reason, and what the guard misses: [hook-schema.md, section 6](hook-schema.md#6-skill-guard-skill_guardpy-pretooluse).

Optional: to add the [skill settings](#skill-settings) by hand, copy `disableSkillShellExecution` and the `permissions.ask` rules from the example, adding the rules to your own `ask` list if you have one. Undo by deleting them.

Optional: to connect the [danger card](#danger-card) copied in Step 4, add its folder to `env` at the top level of `settings.json`:

```json
"env": {"CLAUDE_CODE_PLUGIN_DIRS": "<HOOKS_DIR>/mods/danger-band"}
```

If you already have an `env` object, put the key inside it. If the variable already has a value, there or in your Windows environment, add the folder to that value after a `;`. Undo by deleting the folder from the value, or the key if nothing else is in it.

### Secret file rules

Optional, and only by hand: `install.py` does not add these rules, and leaves them alone if you do. Copy the `permissions.deny` rules you want from the example into your own `deny` list. They need no hook and apply in every project.

| Files | Where |
|---|---|
| `.env`, `.env.local`, `.env.*.local`, `.env.production`, `.env.staging`, `.env.development`, `.env.test` | any folder |
| private SSH keys `id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`, and PuTTY keys `*.ppk` | any folder |
| `.aws\credentials`, `.npmrc`, `.pypirc`, `.git-credentials` | your home folder only, so a project's own `.npmrc` stays open |
| login files of Claude Code (`.claude\.credentials.json`), Hugging Face (`.cache\huggingface\token`) and the GitHub CLI (`AppData\Roaming\GitHub CLI\hosts.yml` on Windows, `.config/gh/hosts.yml` on macOS and Linux) | your home folder only |

Claude can then neither read these files nor create or change them with the Edit and Write tools: it cannot fill in a `.env` for you, or a `.env.test` that holds only harmless test values. It gets a refusal, not a question you could approve. `.env.example`, public keys (`.pub`) and certificates stay readable. What the rules miss: [limits.md, Credentials](limits.md#credentials).

To let Claude work with one of these files, delete its rule from `permissions.deny`. To keep `.env` closed only in the folder Claude Code runs in and below it, replace `Read(//**/.env)` with `Read(.env)`.

## 9. Optional: add the launch rule to your `CLAUDE.md`

`<STACK_DIR>\common\CLAUDE.snippet.md` holds the rule announce-before-launch (full text: `<STACK_DIR>\common\DELEGATION.md`): before every subagent launch Claude names the agent, model, task, allowed and forbidden files, and what it will report, then waits for your yes. To apply it everywhere, open your own `<CLAUDE_HOME>\CLAUDE.md` (or a project's `CLAUDE.md`) in an editor and paste the block yourself. No installer or agent edits this file for you.

Rollback: delete the pasted block from that `CLAUDE.md`.

`<STACK_DIR>\common\CLAUDE.optional.md` has six more blocks you can paste the same way: how Claude explains approval requests, rules for documentation people read, how the stack's agents work alongside the superpowers plugin, an `audit` and `critique` of UI changes with `impeccable`, a check of Svelte files with `svelte-autofixer` from `@sveltejs/mcp`, and a check of Rust changes against `rust-skills`. The last three rely on third-party tools that the stack does not install.

## 10. Verify

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' status
```

Read-only: prints the data folder, whether logging is on, and file counts and sizes (never content).

Synthetic hook call. It runs the hook with a throwaway home folder, so the row lands under `$T` and never in your real data folder. (Setting `AGENT_STACK_DATA` alone does not do that: the hooks ignore it unless your `data-dir.txt` lists it, Step 11, and the row would land in the real `ai-log`.) In this window only, remember the real values first:

```powershell
$T = "$env:TEMP\agent-stack-test"; $R = "<CLAUDE_HOME>\agent-stack\ai-log"; $U = $env:USERPROFILE; $H = $env:HOME
```

Sets four variables of this window; changes nothing on disk. Snapshot the real log (read-only):

```powershell
$B = Get-ChildItem -Recurse -File $R -ErrorAction SilentlyContinue | ForEach-Object { "$($_.FullName) $($_.Length)" }
```

```powershell
$env:USERPROFILE = $T; $env:HOME = $T
```

Points the home folder of programs started from this window at `$T` (Python takes `~` from `USERPROFILE`); the hook's default data folder becomes `$T\.claude\agent-stack`.

```powershell
'{"session_id":"00000000-0000-4000-8000-000000000001","cwd":"C:\\demo\\project","hook_event_name":"UserPromptSubmit","prompt":"hello synthetic prompt"}' | & '<PY>' -I '<HOOKS_DIR>/agent_log.py' prompt
```

Pipes a fake prompt into the hook; prints nothing (by design); writes one row under `$T`. Check (read-only):

```powershell
Get-ChildItem -Recurse -File $T | Select-Object -ExpandProperty FullName; ((Get-ChildItem -Recurse -File $R -ErrorAction SilentlyContinue | ForEach-Object { "$($_.FullName) $($_.Length)" }) -join ';') -ceq ($B -join ';')
```

Must print one `.jsonl` path under `$T\.claude\agent-stack\ai-log`, then `True` (real log unchanged). No file or `False` means the row went to the real log: check that `$env:USERPROFILE` prints `$T`. Clean up: first run `$T`; it must print the `agent-stack-test` folder under `%TEMP%`. Then:

```powershell
$env:USERPROFILE = $U; $env:HOME = $H; if ($T -eq "$env:TEMP\agent-stack-test") { Remove-Item -Recurse -Force -LiteralPath $T }
```

Puts the real home folder back (an empty `$H` removes `HOME` again) and deletes `$T` only if it still equals the scratch path.

Then start a new session, run `/jvm status`, send one prompt, and run `status` again: `ai-log` should show 1 file.

**Legacy-hook dry run (only if you had those hooks; after Step 3).** Use a scratch folder only, never a client repository.

```powershell
New-Item -ItemType Directory -Force "$env:TEMP\ai-log-scratch\docs"
```

```powershell
git init "$env:TEMP\ai-log-scratch"
```

```powershell
Set-Content -Encoding utf8 "$env:TEMP\ai-log-scratch\docs\ai-log.md" '<!-- ai-log: capture-prompts -->'
```

Creates a throwaway repository with the marker file; touches nothing else. Start a Claude Code session in `$env:TEMP\ai-log-scratch`, send the prompt `scratch canary 4711`, end the session. Then (read-only):

```powershell
Select-String -Path "$env:TEMP\ai-log-scratch\docs\ai-log.md" -Pattern 'scratch canary'
```

It must print nothing. Any match means a legacy hook is still active: repeat Step 3. Clean up with `Remove-Item -Recurse -Force "$env:TEMP\ai-log-scratch"` (deletes only the scratch folder).

## 11. Privacy controls

Run with `& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' <subcommand>`. The kill switch (`off`, `on`, `AGENT_STACK_LOG=off`), `exclude`, `forget`, `purge` and the `/privacy` command that wraps them are described in [privacy.md](privacy.md), including what each one deletes and what is irreversible. The subcommands exit with 0, or 2 when they refuse or the arguments are wrong, and never write or delete through a link or junction. `status` prints only names, sizes and counts, never file contents.

- Redaction covers private keys, tokens with a known prefix (`hf_`, GitHub, GitLab, Slack, AWS, Google, `sk-`), JWTs, `Authorization` and `Cookie` header values, credentials in URLs, `key=value` and `key: value` secrets, and user-profile paths. It misses keys typed with lookalike letters (for example Cyrillic), URL- or base64-encoded secrets, a value on the line after its key, and forms such as `--token abc`; a value with spaces is masked only up to the first space.
- The project slug is the project folder's name plus 6 hex characters of a hash of its path; the path itself is not stored.
- `purge` deletes nothing if a file or folder in its scope leads outside the data folder through a link or `..`, or if the data folder is outside `<CLAUDE_HOME>` without being listed in `data-dir.txt`. Links that stay inside are skipped.
- Run `forget --delete` while no agent is running. A worklog row appended while it rewrites a month file can be lost, and its summary does not show that.
- The extract that `/jvm` and `/local-ai` build from earlier transcripts never includes tool results. An excluded project's transcript is opened only to learn its folder, and transcripts reached through a link or junction are skipped.
- `state\inbox\` files are deleted when the commands use them; any leftover (e.g. after an interrupted session) is safe to delete by hand.
- Another data folder: the hooks use `AGENT_STACK_DATA` only if it is an absolute path, not inside the session's current folder, **and** listed (one path per line; `#` comments allowed; case and slashes do not matter) in `<CLAUDE_HOME>\agent-stack\data-dir.txt`. Otherwise they use `<CLAUDE_HOME>\agent-stack`. Reason: a project's `.claude\settings.json` can set environment variables for the hooks through its `env` block, and without this file it could move your logs away from your exclude list and `OFF` switch. To use another folder, set the variable and add its path to `data-dir.txt` yourself; the exclude list and `OFF` file then live in that folder. `status` prints a `note:` line when the variable is set but ignored.
- The hooks write nothing into a log file when the file, its folder or any folder up to the data folder is a symbolic link or junction; only the error class goes to `errors.log`.
- To remove everything, delete the data items from Step 1 (keep `hooks\`) or the whole `<CLAUDE_HOME>\agent-stack` folder (this removes the hooks too). It cannot be undone.

## 12. Rollback

1. Remove the merged entries from `<CLAUDE_HOME>\settings.json` (every entry whose `command` or `args` names a script in `<HOOKS_DIR>`, in either the exec form or the older one-string form, and the skill settings, the danger card's folder in `CLAUDE_CODE_PLUGIN_DIRS` and the secret file rules if you added them), or restore the backup: `Copy-Item "<CLAUDE_HOME>\settings.json.bak" "<CLAUDE_HOME>\settings.json" -Force` (this also drops any other change made since Step 2, including Step 3; if you did Step 3 and restore the backup, redo it).
2. Delete the copied files: `guildhall.md`, `jvm.md`, `local-ai.md`, `memorize.md`, `memorize-clear.md`, `retro-review.md`, `review-reminder.md`, `explain.md`, `privacy.md` in `<CLAUDE_HOME>\commands\`, `retro-analyst.md` in `<CLAUDE_HOME>\agents\`, `DELEGATION.md` in `<CLAUDE_HOME>\agent-stack\`, and the 8 hook files, `explain_guard.py`, `skill_guard.py`, `github_guard\` and `mods\` in `<HOOKS_DIR>`. Do this after item 1: Python exits with code 2 when a script is missing, and Claude Code treats exit code 2 from a hook as a block on events that allow blocking.
3. If you did Step 9, delete the pasted block from your `CLAUDE.md`. If you did Step 14, also follow its "Remove" part.
4. Optionally delete the data or the whole `<CLAUDE_HOME>\agent-stack` folder (not recoverable).
5. Close and restart **every** open Claude Code session (this applies after `install.py --uninstall` too). [VERIFY] whether a running session reloads changed hooks: if it does not, it may still run the removed guard, and with the script gone Python exits with code 2, which blocks every command, GitHub MCP call and file edit there.

**If every Bash/PowerShell command is blocked** (the guard is broken while its `onFailure: block` entries remain, or its script file is gone while any of its entries remain, which also blocks file edits; a missing `skill_guard.py` blocks commands only): Claude cannot fix this for you, because the guard blocks its commands. Close the session, open `<CLAUDE_HOME>\settings.json` in a text editor (Notepad works) and either delete the line `"onFailure": "block",` from the two `github_guard` entries (the guard then fails open again) or delete the whole `github_guard` entries under `PreToolUse`. If the script file is missing, removing `onFailure` does not help: delete all three entries (or the `skill_guard` entry, if that is the missing file). Remove the comma before a closing `}` if one is left, save, check the file is valid JSON, and start a new session. A backup made by `install.py` lies next to it as `settings.json.<time>.bak`. Then reinstall or repair the guard and run `install.py` again.

## 13. Known limits

- Field names of the `SubagentStop` and `SessionEnd` input are partly [VERIFY] (see `docs\hook-schema.md`). If a field is missing, the hook skips the row.
- The `SessionEnd` time budget is about 1.5 s.
- Files changed only through Bash or PowerShell are not in the worklog `files` list.
- The command-explanation hook checks only that an explanation is present. [VERIFY] Not checked live: see `docs\hook-schema.md`, section 5.
- If you have the legacy prompt-capture hooks, this install does not remove them; Step 3 is the only protection against them.

## 14. Optional: token accounting (`/token-review`)

Adds `usage_report.py` (hooks `PreCompact` and `SessionEnd`: a token report and an index row per session, for every project), `token_digest.py` (builds the `/token-review` digest), `advice_guard.py` (the hook barrier of the agent `token-analyst`), the command `/token-review` and the agent `token-analyst`. It is separate from `/retro-review`. Read 14.8 before installing.

Where things go:

- The three scripts go into `<HOOKS_DIR>`, next to `agent_stack_common.py`. Each looks for that module in the sibling folder `..\hooks` or in its own folder, and `token_digest.py` imports `usage_report.py` from its own folder, so keep all three together. Without the module the hook writes nothing and the tools print `no_common` and refuse.
- Data goes to `<DATA_DIR>\usage\`. `<DATA_DIR>` = `<CLAUDE_HOME>\agent-stack`, or `AGENT_STACK_DATA` when that is absolute, outside the current folder and listed in `<CLAUDE_HOME>\agent-stack\data-dir.txt` (Step 11).

### 14.1 Copy the files

```powershell
Copy-Item "<STACK_DIR>\common\usage\usage_report.py","<STACK_DIR>\common\usage\token_digest.py","<STACK_DIR>\common\usage\advice_guard.py" "<HOOKS_DIR>/"
```

Copies exactly these 3 files (no tests) into the hooks folder; overwrites same-named files there; touches nothing else; undo by deleting them.

```powershell
Copy-Item "<STACK_DIR>\common\commands\token-review.md" "<CLAUDE_HOME>\commands\"
```

```powershell
Copy-Item "<STACK_DIR>\common\agents\token-analyst.md" "<CLAUDE_HOME>\agents\"
```

Each adds one file (command `/token-review`, agent `token-analyst`); overwrites a same-named file, so check first; undo by deleting it.

### 14.2 Replace the tokens

`token-review.md` contains `<PY>`, `<HOOKS_DIR>` and `<DELEGATION>`; `token-analyst.md` contains `<PY>` and `<HOOKS_DIR>` (also in its YAML hook).

```powershell
$PY = 'C:/path/to/python.exe'; $HD = 'C:/Users/you/.claude/agent-stack/hooks'; $DL = 'C:/Users/you/.claude/agent-stack/DELEGATION.md'; "<CLAUDE_HOME>\commands\token-review.md","<CLAUDE_HOME>\agents\token-analyst.md" | ForEach-Object { $t = (Get-Content -Raw -Encoding utf8 $_) -replace '<PY>',$PY -replace '<HOOKS_DIR>',$HD -replace '<DELEGATION>',$DL; [IO.File]::WriteAllText($_, $t, (New-Object Text.UTF8Encoding $false)) }
```

Same rules as Step 7 (forward slashes, no inner quotes, UTF-8 without byte-order mark). Rewrites only these 2 installed copies; undo by copying them again from 14.1.

### 14.3 Create the barrier canary

```powershell
& '<PY>' -I '<HOOKS_DIR>/advice_guard.py' --ensure-canary
```

Creates `<DATA_DIR>\usage\barrier-canary.txt` (and the `usage` folder) if missing; never overwrites it; touches nothing else. Prints nothing on success; `denied: canary_setup` or `denied: no_common` means it failed. Undo by deleting the file; `/token-review` recreates it before every run. The canary proves the barrier works: `token-analyst` must be denied when it reads it.

### 14.4 Remove project-level copies of the usage hook (required)

The hook from 14.5 runs at user level in every project. A project `.claude\settings.json` or `.claude\settings.local.json` that also runs `usage_report.py` can make it run twice per event: double work, duplicate compaction marks, and a busy index lock (the run that loses writes `index_locked` to `errors.log` and skips the row until the next run). [VERIFY] Claude Code documents de-duplicating identical hook commands, but a copy with another path or interpreter is not identical: remove it either way.

```powershell
Select-String -Path "<CLAUDE_HOME>\settings.json" -Pattern 'usage_report'
```

Read-only. Must print nothing before you merge 14.5; a match is an older entry: delete it in an editor (Step 2 backup).

```powershell
Select-String -Path "<PROJECT>\.claude\settings.json","<PROJECT>\.claude\settings.local.json" -Pattern 'usage_report' -ErrorAction SilentlyContinue
```

Read-only; run it for each project folder `<PROJECT>` that may have its own hooks; missing files are skipped. On a match, delete that hook entry from the project file in an editor, keep every other hook and check the JSON is valid. A project's `settings.json` may be tracked by its repository: that edit is a change in that repository. Undo by putting the entry back (it then runs twice again).

### 14.5 Merge the hooks

After the Step 2 backup, add the `PreCompact` and `SessionEnd` entries of `<STACK_DIR>\common\settings.example.json` to the arrays of those events in `<CLAUDE_HOME>\settings.json`, as in Step 8 (same `<PY>`/`<HOOKS_DIR>` replacement, keep every other hook, valid JSON). Start a new session. Undo by deleting the two entries.

### 14.6 Verify

1. In a project that is not excluded, start a session, send one prompt, then end it (`/exit`). Then (read-only):
   ```powershell
   Get-Content "<DATA_DIR>\usage\hook-events.log" -Tail 3
   ```
   Expect a line `<time> SessionEnd <reason> <session id> yes` (tab-separated). No line: the hook is not merged, logging is off, or the project is excluded (all three write nothing by design). Problems are in `<DATA_DIR>\usage\errors.log` (error codes, line numbers and session ids only).
2. ```powershell
   & '<PY>' -I '<HOOKS_DIR>/usage_report.py' --summary
   ```
   Prints the summary grouped by project; writes or overwrites only `<DATA_DIR>\usage\summary.md`; undo by deleting that file.
3. Run `/token-review`. Its step `token_digest.py --check-run` must print exactly `Barrier: ok`. Repeat after every Claude Code update. Anything else means the barrier is not applied: do not use the report.

Manual runs: `usage_report.py <session-id>` (one session), `--all` (recomputes every session of every project and rewrites their rows and reports: copy `<DATA_DIR>\usage\index.csv` first), `--summary`, `--skills` (prints Skill tool calls and `SKILL.md` reads per skill from `index.csv`, writes nothing; sessions recorded before the `skills` column are counted as without data until `--all` recomputes them, which works only while their transcripts exist); options `--root DIR` (one project's transcript folder) and `--out DIR` (output folder). They ignore `--root`/`--out` in `--hook` mode.

### 14.7 Remove

1. Delete the two `usage_report.py` entries (`PreCompact`, `SessionEnd`) from `<CLAUDE_HOME>\settings.json`; start a new session.
2. Delete `usage_report.py`, `token_digest.py`, `advice_guard.py` from `<HOOKS_DIR>`, `token-review.md` from `<CLAUDE_HOME>\commands\` and `token-analyst.md` from `<CLAUDE_HOME>\agents\`.
3. Optional, irreversible: delete `<DATA_DIR>\usage\`. `purge` and `forget` (Step 11) never touch this folder.

### 14.8 Privacy of token accounting

- **Read from transcripts** (all projects under `<CLAUDE_HOME>\projects`): token counts, model names, timestamps, tool names, sizes of tool results (length only), the `Read` tool's file name (parent folder + base name; a path under an excluded root is shown as `[excluded]` and a user-profile folder name as `[user]`), the skill name of a `Skill` tool call, subagent type, description and model (from `.meta.json`), `[wl:<tag>]` task tags in those descriptions, compaction and `cost-state` records, and the working folders of the main session and of every subagent (only to check the exclude list; stored only as salted SHA-256 hashes of each folder and its parents in `state\<session>.json`). The hashes are pseudonymous, not anonymous: anyone with the state file can test guessed folder names against them. Lines are parsed whole and everything else is dropped: message text, thinking, commands and tool results are never written anywhere.
- **The digest** (`/token-review`) also holds command skeletons (whitelisted command and option names, every value replaced by a placeholder), `Grep` file labels, `offset`/`limit` numbers and error categories. The digest and the session reports are masked before they are written, including file names and subagent descriptions. Work-log rows only when `token_digest.py` is run by hand with `--worklog FILE`.
- **Stored** in `<DATA_DIR>\usage\`: `index.csv` (one row per session; column `project` = the transcript folder name under `<CLAUDE_HOME>\projects`, which Claude Code builds from the project's full path, so it shows the folder names on that path; column `skills` = `name=<Skill calls>/<SKILL.md reads>` per skill, where a read's skill name is the folder that holds `SKILL.md`), `reports\`, `state\`, `summary.md`, `hook-events.log`, `errors.log`, and `advice\` (digest, `state.json`, analyst reports, `decisions.md`, `guard.log`).
- **`/privacy off`** (the `OFF` file or `AGENT_STACK_LOG=off`): the hooks write nothing, not even `hook-events.log`. Manual runs (`usage_report.py <id>`/`--all`, `token_digest.py`, so also `/token-review`) still run.
- **`/privacy exclude`**: a session whose hook `cwd` or any working folder of the main session or of any subagent lies under an excluded root gets no row, report or log line, and is left out of manual runs and of every new digest. An unreadable list, a session without a known working folder or with more than 64 of them, and an unreadable subagent transcript count as excluded. If `agent_stack_common.py` is missing from `<HOOKS_DIR>`, the hook writes nothing and the manual runs refuse to start. `--summary` and `--skills` re-check each row against the list on every run (its transcript, or, once that is deleted, the stored folder hashes): rows of a project excluded later, and rows with neither (counted in a `Hidden:` line of `--summary`), are neither shown nor counted, but stay in `index.csv`.
- **The digest merges all projects that are not excluded.** File names, subagent descriptions, `[wl:]` tags, agent types and work-log rows in it can reveal a client project; exclude client and NDA projects (Step 5) before the first run.
- Known limit: folder exclusion does not filter free text. A client or project name written in a subagent description or a `[wl:]` tag in a session that is not excluded still reaches reports, `index.csv` (tags) and the digest.
- Known limit, **excluding later does not erase**: reports and digests written before a folder was excluded stay on disk unchanged (`advice\digest.md` until the next `/token-review` overwrites it). Index rows, `state\`, `summary.md`, the totals kept in `advice\state.json` and earlier analyst reports keep that data too. Delete them by hand (14.7).
- [VERIFY] `SessionEnd` hooks share a budget of about 1.5 s (see `docs\hook-schema.md`); a long transcript may not finish. Writes are atomic, so the old row stays; `usage_report.py <session-id>` or the next `PreCompact` of that session restores it.
- Known limit: if the computer sleeps for more than 60 s while a report is being written, two writers can overlap and one `index.csv` row or a compaction mark can be lost. The next hook or `usage_report.py --all` restores the row, not the mark (marks are counted only when the transcript has no compaction record).
- The `token-analyst` and `retro-analyst` barriers need Claude Code 2.1.295 or later for the hook option `onFailure: block`. On older versions the hooks still run, but if one fails to start, the call goes through. Their exec-form `args`, like every `settings.json` hook of this stack, needs 2.1.139 or later.
