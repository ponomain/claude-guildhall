# Install: the common layer (logging, guard, commands)

Documentation only. Nothing here runs automatically. You run every command yourself, one at a time. No step asks an agent to edit your live settings: you make or approve every change.

This is the manual path. `install.py` in the repository root automates most of it (see the README); use one of the two. `py install.py --uninstall` removes only what the installer installed; for a manual install use Step 12.

Placeholders: `<CLAUDE_HOME>` = your user-level `.claude` folder (`$env:USERPROFILE\.claude`); `<STACK_DIR>` = the downloaded repository folder; `<PY>` = full path to a Python 3.12 `python.exe`; `<HOOKS_DIR>` = `<CLAUDE_HOME>/agent-stack/hooks`; `<DELEGATION>` = `<CLAUDE_HOME>/agent-stack/DELEGATION.md` (the launch rules, copied into the data folder `<DATA_DIR>` in Step 6).

**Forward slashes everywhere you substitute `<PY>`, `<HOOKS_DIR>` or `<DELEGATION>`** (installed commands, agent, `settings.json`), e.g. `C:/Users/you/AppData/Local/Programs/Python/Python312/python.exe` and `C:/Users/you/.claude/agent-stack/hooks`. No quotes inside the values and no `'` in the paths. Backslashes break in Git Bash and in YAML double-quoted strings. Spaces are fine: the commands and the agent wrap the tokens in single quotes, and the `settings.json` hooks pass each path as its own `args` element (exec form, Step 8). When you run a tool by hand:

- Git Bash: `'C:/path/to/python.exe' -I 'C:/Users/you/.claude/agent-stack/hooks/agent_stack_cli.py' status`
- PowerShell: `& 'C:/path/to/python.exe' -I 'C:/Users/you/.claude/agent-stack/hooks/agent_stack_cli.py' status`

## 1. Overview and what is stored where

The common layer adds hooks that log your prompts and subagent runs, a guard that asks before GitHub writes, a hook that makes subagents explain commands (Step 8), the commands `/guildhall` (help), `/jvm`, `/local-ai`, `/retro-review`, `/privacy` (privacy controls, Step 11), and the agent `retro-analyst`.

- `<CLAUDE_HOME>\agent-stack\` holds the hooks (`hooks\`) and all data (`<DATA_DIR>`):
  - `ai-log\`: your prompts, one JSONL file per project and day. `worklog\`: one row per finished subagent run. `state\`: per-project stack state. `state\inbox\`: short-lived text files the `/jvm` and `/local-ai` commands write notes into; each is deleted when read. `state\explain\`: one refusal counter per subagent for the command-explanation hook (a number, no command text).
  - `reports\`, `retro\`: retro reports and digests (like `state\`, they keep short prompt excerpts). `reviewed.json`: what was already reviewed.
  - `errors.log`: hook errors (class and place only). `OFF`: kill-switch file. `ai-log-exclude.txt`: excluded project roots. `setup-done`: marks the first-run question answered (Step 5).
  - `usage\`: only with the optional token accounting (Step 14): per-session token numbers, the `/token-review` digest, advice reports and decisions.
- The data is stored on this machine, and the hooks and scripts make no network calls. `/retro-review` and `/token-review` dispatch subagents that read a digest built from the logs, so that digest goes to the model (Anthropic API) like other session content. Nothing is written into any project.
- **Logging is ON for every project by default.** Project slugs and worklog file lists keep project and file names, even though prompt text is redacted. Exclude client and NDA projects in Step 5 before first use.
- Prompts are redacted (keys, tokens, passwords, profile paths) before saving, but this is best-effort: treat the folder as private.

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
Copy-Item "<STACK_DIR>\common\hooks\agent_stack_common.py","<STACK_DIR>\common\hooks\agent_log.py","<STACK_DIR>\common\hooks\agent_stack_cli.py","<STACK_DIR>\common\hooks\state_tool.py","<STACK_DIR>\common\hooks\retro_digest.py","<STACK_DIR>\common\hooks\retro_guard.py" "<HOOKS_DIR>/"
```

Copies exactly these 6 files (no tests); touches no other file; undo by deleting them.

```powershell
Copy-Item -Recurse "<STACK_DIR>\common\hooks\github_guard" "<HOOKS_DIR>/github_guard"
```

Copies the guard folder (`github_guard.py`, `README.md`, `tests\`); undo by deleting it. If it already exists, delete it first, or the copy nests inside it.

```powershell
Copy-Item "<STACK_DIR>\common\hooks\explain_guard.py" "<HOOKS_DIR>/"
```

Copies the command-explanation hook (one standalone file) into `<CLAUDE_HOME>\agent-stack\hooks`; overwrites a same-named file; touches nothing else; undo by deleting it.

## 5. Exclude client and NDA projects (required, before first use)

Logging starts once Step 8 is merged. First decide: **do you have client or NDA projects?** Run one `exclude add` per root folder (drive-letter path); if none, skip to the last command below. Details: `docs\privacy.md`.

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

Creates `setup-done`, so `/jvm` and `/local-ai` do not ask again. Undo with `setup reset`. If you skip this, the first `/jvm` or `/local-ai` run sees `setup status` = `pending` and asks you to reply with `/privacy exclude <folder>` (one per folder) or `/privacy none`. `/privacy` prompts are never logged, but prompts sent before that answer may already be.

Kill switch: `& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' off` creates the `OFF` file and stops all logging; `AGENT_STACK_LOG=off` in the environment does the same. Use it whenever you are unsure.

## 6. Copy the commands and the agent

```powershell
Copy-Item "<STACK_DIR>\common\commands\jvm.md","<STACK_DIR>\common\commands\local-ai.md","<STACK_DIR>\common\commands\retro-review.md","<STACK_DIR>\common\commands\privacy.md" "<CLAUDE_HOME>\commands\"
```

Adds four slash commands (`privacy.md` is `/privacy`); overwrites same-named files, so check for them first. Undo by deleting the four files.

```powershell
Copy-Item "<STACK_DIR>\common\commands\guildhall.md" "<CLAUDE_HOME>\commands\"
```

Adds `/guildhall`, the help command; overwrites a same-named file; undo by deleting it. The file has per-part blocks between `<!-- part:X -->` and `<!-- /part -->` lines, which the installer filters. By hand, open the installed copy in an editor:

- For a part you installed, delete only its two marker lines and keep the text.
- For a part you did not install, delete the whole block, marker lines included.

Parts: `logging` and `guard` are this guide (Steps 4 to 8), `tokens` is Step 14, `jvm` is `swap-in.md`, `local-ai` is `swap-in-local-ai.md`. The overview's lines about running `install.py` to turn off, update or uninstall apply to installer installs; after a manual install use this guide.

```powershell
Copy-Item "<STACK_DIR>\common\agents\retro-analyst.md" "<CLAUDE_HOME>\agents\"
```

Adds the agent `retro-analyst`; overwrites a same-named file; undo by deleting it.

```powershell
Copy-Item "<STACK_DIR>\common\DELEGATION.md" "<CLAUDE_HOME>\agent-stack\"
```

Copies the launch rules (rule `announce-before-launch`) that `/jvm`, `/local-ai` and `/retro-review` cite as `<DELEGATION>`. Plain text: read by Claude, never executed. Overwrites a same-named file; undo by deleting it. If this copy is missing, the commands still require Claude to announce every subagent launch and wait for your yes.

## 7. Replace the tokens

The installed `jvm.md`, `local-ai.md`, `retro-review.md`, `privacy.md` and `retro-analyst.md` contain the tokens `<PY>` and `<HOOKS_DIR>`; `jvm.md`, `local-ai.md` and `retro-review.md` also contain `<DELEGATION>`. The hook `.py` files need no changes.

```powershell
$PY = 'C:/path/to/python.exe'; $HD = 'C:/Users/you/.claude/agent-stack/hooks'; $DL = 'C:/Users/you/.claude/agent-stack/DELEGATION.md'; "<CLAUDE_HOME>\commands\jvm.md","<CLAUDE_HOME>\commands\local-ai.md","<CLAUDE_HOME>\commands\retro-review.md","<CLAUDE_HOME>\commands\privacy.md","<CLAUDE_HOME>\agents\retro-analyst.md" | ForEach-Object { $t = (Get-Content -Raw -Encoding utf8 $_) -replace '<PY>',$PY -replace '<HOOKS_DIR>',$HD -replace '<DELEGATION>',$DL; [IO.File]::WriteAllText($_, $t, (New-Object Text.UTF8Encoding $false)) }
```

First put your real forward-slash paths, without inner quotes, into `$PY`, `$HD` and `$DL` (the files already wrap each token in single quotes, also in the agent's YAML). It rewrites only these 5 installed copies, as UTF-8 **without** a byte-order mark (PowerShell 5.1 `Set-Content -Encoding utf8` adds one, which can stop a command or agent from loading). Undo by copying them again from Step 6.

[VERIFY] The hook syntax in the agent frontmatter (`hooks: PreToolUse` with `command`, `args`, `onFailure`) may change in new Claude Code versions. Canary check: after the first `/retro-review` run, and after every Claude Code update, the command's step `retro_digest.py --check-run` must print exactly `Barrier: ok`. Anything else means the barrier is not applied: do not use the report until fixed.

## 8. Merge the hooks into `settings.json`

Needs Claude Code 2.1.139 or later (`claude --version`): the entries are in exec form, with `command` = the path to `python.exe` and `args` = a list with one argument per element. Claude Code starts them directly, without a shell, so they work whether or not Git Bash is installed. Older versions ignore `args` and would start Python without the script, so none of these hooks would run.

Open `<STACK_DIR>\common\settings.example.json` and your `<CLAUDE_HOME>\settings.json` in an editor. Do **not** replace your file. Add the example entries to the existing array of each event (`UserPromptSubmit`, `SubagentStop`, `PreToolUse`, `PermissionRequest`; create an array that is missing), keeping every hook you already have. Leave out the `PreCompact` and `SessionEnd` entries unless you install token accounting (Step 14): without `usage_report.py` in `<HOOKS_DIR>` they fail on every compaction and session end. Skip the `_comment` key. Replace `<PY>` and `<HOOKS_DIR>` with real forward-slash paths as plain text (no doubling needed): add no quotes inside the strings, spaces need none. Check the result is valid JSON. Start a new session afterwards.

If your `settings.json` already has entries for these scripts in the older one-string form (`"command": "\"<PY>\" -I \"<HOOKS_DIR>/agent_log.py\" prompt"`, without `args`), replace each one with its exec-form entry from the example instead of adding a second one: the older form runs through a shell and fails where Claude Code uses PowerShell. `install.py` makes this replacement itself.

Effects of the guard (`github_guard`):

- **ask**: Claude Code shows a permission prompt even if the tool was allowed: `git push`, GitHub write commands (`gh pr create`, `gh api` with a write method, ...), GitHub MCP tools (matched case-insensitively), and edits of `settings.json`, the global `CLAUDE.md`, any hooks folder (including `<HOOKS_DIR>`) or `.github\workflows\`. Expect more prompts.
- **deny**: a hard block: force-push and similar destructive pushes, and recursive deletes of a drive root, your home folder, `.claude` or a `.git` folder. Run those yourself if you mean them.

The `PermissionRequest` entry of the command-explanation hook, inside `hooks`:

```json
"PermissionRequest": [{"matcher": "Bash|PowerShell|Monitor", "hooks": [{"type": "command", "command": "<PY>", "args": ["-I", "<HOOKS_DIR>/explain_guard.py"], "timeout": 10}]}]
```

Effect: when a subagent's call is about to show you a permission prompt and its `description` is not `what it does | why the task needs it` (at least 10 characters on each side), the call is refused so the agent can add it. After 2 refusals of the same subagent you get the prompt with a notice. It never approves anything and ignores the main session. Turn it off with the environment variable `AGENT_STACK_EXPLAIN=off`. Details and [VERIFY] items: `docs\hook-schema.md`, section 5.

## 9. Optional: add the launch rule to your `CLAUDE.md`

`<STACK_DIR>\common\CLAUDE.snippet.md` holds the rule announce-before-launch (full text: `<STACK_DIR>\common\DELEGATION.md`): before every subagent launch Claude names the agent, model, task, allowed and forbidden files, and what it will report, then waits for your yes. To apply it everywhere, open your own `<CLAUDE_HOME>\CLAUDE.md` (or a project's `CLAUDE.md`) in an editor and paste the block yourself. No installer or agent edits this file for you.

Rollback: delete the pasted block from that `CLAUDE.md`.

## 10. Verify

```powershell
& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' status
```

Read-only: prints the data folder, whether logging is on, and file counts and sizes (never content).

Synthetic hook call. **`AGENT_STACK_DATA` is ignored when it is relative or lies inside the current directory**; the row then lands in the real `ai-log`. PowerShell starts in your home folder, which contains `%TEMP%`, so leave it first (this window only):

```powershell
$T = "$env:TEMP\agent-stack-test"; $R = "<CLAUDE_HOME>\agent-stack\ai-log"; Set-Location $env:SystemRoot
```

Moves to `C:\Windows`, not a parent of `$T`; nothing is written there. Snapshot the real log (read-only):

```powershell
$B = Get-ChildItem -Recurse -File $R -ErrorAction SilentlyContinue | ForEach-Object { "$($_.FullName) $($_.Length)" }
```

```powershell
$env:AGENT_STACK_DATA = $T
```

```powershell
'{"session_id":"00000000-0000-4000-8000-000000000001","cwd":"C:\\demo\\project","hook_event_name":"UserPromptSubmit","prompt":"hello synthetic prompt"}' | & '<PY>' -I '<HOOKS_DIR>/agent_log.py' prompt
```

Pipes a fake prompt into the hook; prints nothing (by design); writes one row under `$T`. Check (read-only):

```powershell
Get-ChildItem -Recurse -File $T | Select-Object -ExpandProperty FullName; ((Get-ChildItem -Recurse -File $R -ErrorAction SilentlyContinue | ForEach-Object { "$($_.FullName) $($_.Length)" }) -join ';') -ceq ($B -join ';')
```

Must print one `.jsonl` path under `$T`, then `True` (real log unchanged). No file or `False` means the row went to the real log: check `Get-Location` is not a parent of `$T`. Clean up: first run `$T`; it must print the `agent-stack-test` folder under `%TEMP%`. Then:

```powershell
if ($T -eq "$env:TEMP\agent-stack-test") { Remove-Item -Recurse -Force -LiteralPath $T }; Remove-Item Env:AGENT_STACK_DATA; Set-Location $HOME
```

Deletes `$T` only if it still equals the scratch path, clears the variable, returns home.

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

Run with `& '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py' <subcommand>`:

- `off` creates the `OFF` file: all logging stops (prompts and worklog). `on` removes it. `AGENT_STACK_LOG=off` in the environment does the same.
- Folder paths must be absolute with a drive letter (`D:/work/x`); Git Bash, UNC, `\\?\`, 8.3 and relative forms are refused.
- `exclude add '<project folder>'` stops logging for that project and everything under it; `exclude list` / `exclude remove '<project folder>'` manage the list. **Exclude every project under NDA or with client code** before working on it (Step 5).
- `forget ['<project folder>']` (folder omitted = current project) is a dry run: first line `project: <slug>`, then counts (`ai-log` files/rows, worklog rows). `forget ['<project folder>'] --delete --expect-slug <slug>` erases them only if the slug matches (never `state`, `reports`, `retro`); irreversible.
- `/privacy` (`privacy.md`, never logged) wraps these: `/privacy status|list|none|off|on`, `/privacy exclude [<path>]`, `/privacy forget [<path>]` (dry run first; deletes only after you confirm the slug in a later message). See `docs\privacy.md`.
- `purge --older-than-days N --dry-run` only prints what would be deleted. Without `--dry-run` it deletes files older than N days under `ai-log`, `worklog` and `reports` (never `state`, `OFF`, the exclude list or `errors.log`). Nothing is deleted automatically.
- `state\inbox\` files are deleted when the commands use them; any leftover (e.g. after an interrupted session) is safe to delete by hand.
- To remove everything, delete the data items from Step 1 (keep `hooks\`) or the whole `<CLAUDE_HOME>\agent-stack` folder (this removes the hooks too). It cannot be undone.

## 12. Rollback

1. Remove the merged entries from `<CLAUDE_HOME>\settings.json` (every entry whose `command` or `args` names a script in `<HOOKS_DIR>`, in either the exec form or the older one-string form), or restore the backup: `Copy-Item "<CLAUDE_HOME>\settings.json.bak" "<CLAUDE_HOME>\settings.json" -Force` (this also drops any other change made since Step 2, including Step 3; if you did Step 3 and restore the backup, redo it).
2. Delete the copied files: `guildhall.md`, `jvm.md`, `local-ai.md`, `retro-review.md`, `privacy.md` in `<CLAUDE_HOME>\commands\`, `retro-analyst.md` in `<CLAUDE_HOME>\agents\`, `DELEGATION.md` in `<CLAUDE_HOME>\agent-stack\`, and the 6 hook files, `explain_guard.py` and `github_guard\` in `<HOOKS_DIR>`. Do this after item 1: Python exits with code 2 when a script is missing, and Claude Code treats exit code 2 from a hook as a block on events that allow blocking.
3. If you did Step 9, delete the pasted block from your `CLAUDE.md`. If you did Step 14, also follow its "Remove" part.
4. Optionally delete the data or the whole `<CLAUDE_HOME>\agent-stack` folder (not recoverable).
5. Start a new session.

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
- Data goes to `<DATA_DIR>\usage\`. `<DATA_DIR>` = `<CLAUDE_HOME>\agent-stack`, or `AGENT_STACK_DATA` when that is absolute and outside the current folder.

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

Manual runs: `usage_report.py <session-id>` (one session), `--all` (recomputes every session of every project and rewrites their rows and reports: copy `<DATA_DIR>\usage\index.csv` first), `--summary`; options `--root DIR` (one project's transcript folder) and `--out DIR` (output folder). They ignore `--root`/`--out` in `--hook` mode.

### 14.7 Remove

1. Delete the two `usage_report.py` entries (`PreCompact`, `SessionEnd`) from `<CLAUDE_HOME>\settings.json`; start a new session.
2. Delete `usage_report.py`, `token_digest.py`, `advice_guard.py` from `<HOOKS_DIR>`, `token-review.md` from `<CLAUDE_HOME>\commands\` and `token-analyst.md` from `<CLAUDE_HOME>\agents\`.
3. Optional, irreversible: delete `<DATA_DIR>\usage\`. `purge` and `forget` (Step 11) never touch this folder.

### 14.8 Privacy of token accounting

- **Read from transcripts** (all projects under `<CLAUDE_HOME>\projects`): token counts, model names, timestamps, tool names, sizes of tool results (length only), the `Read` tool's file name (parent folder + base name; a path under an excluded root is shown as `[excluded]` and a user-profile folder name as `[user]`), subagent type, description and model (from `.meta.json`), `[wl:<tag>]` task tags in those descriptions, compaction and `cost-state` records, and the working folders of the main session and of every subagent (only to check the exclude list; stored only as salted SHA-256 hashes of each folder and its parents in `state\<session>.json`). The hashes are pseudonymous, not anonymous: anyone with the state file can test guessed folder names against them. Lines are parsed whole and everything else is dropped: message text, thinking, commands and tool results are never written anywhere.
- **The digest** (`/token-review`) also holds command skeletons (whitelisted command and option names, every value replaced by a placeholder), `Grep` file labels, `offset`/`limit` numbers and error categories. The digest and the session reports are masked before they are written, including file names and subagent descriptions. Work-log rows only when `token_digest.py` is run by hand with `--worklog FILE`.
- **Stored** in `<DATA_DIR>\usage\`: `index.csv` (one row per session; column `project` = the transcript folder name under `<CLAUDE_HOME>\projects`, which Claude Code builds from the project's full path, so it shows the folder names on that path), `reports\`, `state\`, `summary.md`, `hook-events.log`, `errors.log`, and `advice\` (digest, `state.json`, analyst reports, `decisions.md`, `guard.log`).
- **`/privacy off`** (the `OFF` file or `AGENT_STACK_LOG=off`): the hooks write nothing, not even `hook-events.log`. Manual runs (`usage_report.py <id>`/`--all`, `token_digest.py`, so also `/token-review`) still run.
- **`/privacy exclude`**: a session whose hook `cwd` or any working folder of the main session or of any subagent lies under an excluded root gets no row, report or log line, and is left out of manual runs and of every new digest. An unreadable list or a session without a known working folder counts as excluded. `--summary` re-checks each row against the list on every run (its transcript, or, once that is deleted, the stored folder hashes): rows of a project excluded later, and rows with neither (counted in a `Hidden:` line), are neither shown nor counted, but stay in `index.csv`.
- **The digest merges all projects that are not excluded.** File names, subagent descriptions, `[wl:]` tags, agent types and work-log rows in it can reveal a client project; exclude client and NDA projects (Step 5) before the first run.
- Known limit: folder exclusion does not filter free text. A client or project name written in a subagent description or a `[wl:]` tag in a session that is not excluded still reaches reports, `index.csv` (tags) and the digest.
- Known limit, **excluding later does not erase**: reports and digests written before a folder was excluded stay on disk unchanged (`advice\digest.md` until the next `/token-review` overwrites it). Index rows, `state\`, `summary.md`, the totals kept in `advice\state.json` and earlier analyst reports keep that data too. Delete them by hand (14.7).
- [VERIFY] `SessionEnd` hooks share a budget of about 1.5 s (see `docs\hook-schema.md`); a long transcript may not finish. Writes are atomic, so the old row stays; `usage_report.py <session-id>` or the next `PreCompact` of that session restores it.
- Known limit: if the computer sleeps for more than 60 s while a report is being written, two writers can overlap and one `index.csv` row or a compaction mark can be lost. The next hook or `usage_report.py --all` restores the row, not the mark (marks are counted only when the transcript has no compaction record).
- The `token-analyst` and `retro-analyst` barriers need Claude Code 2.1.295 or later for the hook option `onFailure: block`. On older versions the hooks still run, but if one fails to start, the call goes through. Their exec-form `args`, like every `settings.json` hook of this stack, needs 2.1.139 or later.
