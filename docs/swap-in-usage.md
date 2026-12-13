# Swap-in: replacing a project-level token-accounting setup with the packaged one

Documentation only. Nothing here runs automatically. You run every command yourself, one at a time, in your own PowerShell window.

This guide is for you if one project already has its own token accounting: scripts and data in `<PROJECT>\usage\`, `PreCompact` and `SessionEnd` hooks in `<PROJECT>\.claude\settings.json`, and a project-level `/token-review` command and `token-analyst` agent. The packaged version runs at user level, covers **every** project and keeps its data in `<DATA_DIR>\usage\`. The install steps themselves are in `docs\install-common.md` (step 14); this file adds the order, the backup, the old data and the rollback. If your layout differs, adapt the old paths.

Placeholders (replace before running):

- `<PROJECT>`: the project folder that has the old setup.
- `<CLAUDE_HOME>`: your user-level `.claude` folder (`$env:USERPROFILE\.claude`).
- `<STACK_DIR>`: the downloaded repository folder.
- `<DATA_DIR>`: `<CLAUDE_HOME>\agent-stack`, or `AGENT_STACK_DATA` when that is absolute, outside the current folder and listed in `<CLAUDE_HOME>\agent-stack\data-dir.txt` (see `docs\install-common.md`, Step 11).
- `<HOOKS_DIR>`: `<CLAUDE_HOME>/agent-stack/hooks`.
- `<PY>`: full path to a Python 3.12 `python.exe`.
- `<BACKUP_DIR>`: a new, empty folder outside `<CLAUDE_HOME>` and `<PROJECT>`.
- `<PROJECT_FOLDER>`: the folder name under `<CLAUDE_HOME>\projects` that holds the transcripts of `<PROJECT>` (Step 6).

Close all Claude Code sessions before Step 2 and keep them closed until Step 7.

## What behaves differently afterwards

- Accounting covers all projects, not one. The digest merges every project that is not excluded.
- `/token-review` passes no work-log file to the digest. Work-log rows appear only when `token_digest.py` is run by hand with `--worklog FILE`.
- `token-analyst` can read only its advice folder, `<CLAUDE_HOME>\CLAUDE.md` and `<CLAUDE_HOME>\commands\`. It no longer reads project files. If your old agent did, that source of advice is gone.
- The command announces the agent launch and waits for your yes.
- If you edited your old scripts, command or agent, those edits are not carried over.

## 1. Preconditions

1. The common layer is installed (`docs\install-common.md`, steps 1 to 8), including the client and NDA exclusions of step 5. Do that before this guide: the new accounting reads the transcripts of all projects.
2. Claude Code **2.1.295 or later**, for the hook option `onFailure: block` of `token-analyst` (`retro-analyst` in the common layer uses it too). On older versions the barrier call goes through if the hook fails to start.

   ```powershell
   claude --version
   ```

   Read-only. [VERIFY] A desktop app or IDE extension may bundle a different version than the `claude` command; check the one you actually use.
3. Python 3.12 at `<PY>`.

## 2. Back up everything that will change

```powershell
New-Item -ItemType Directory -Force "<BACKUP_DIR>\project","<BACKUP_DIR>\user"
```

Creates the two backup folders; touches nothing else; undo by deleting `<BACKUP_DIR>`.

```powershell
Copy-Item -Recurse "<PROJECT>\usage" "<BACKUP_DIR>\project\usage"
```

Copies the old scripts and all old usage data; changes nothing in `<PROJECT>`.

```powershell
"settings.json","settings.local.json","commands\token-review.md","agents\token-analyst.md" | ForEach-Object { $s = "<PROJECT>\.claude\$_"; if (Test-Path $s) { Copy-Item $s "<BACKUP_DIR>\project\$(Split-Path $_ -Leaf)"; "saved $_" } else { "absent $_" } }
```

Copies the old project settings, command and agent; only reads the originals.

```powershell
Copy-Item "<CLAUDE_HOME>\settings.json" "<BACKUP_DIR>\user\settings.json"
```

Copies your user-level settings; only reads the original.

```powershell
Copy-Item -Recurse "<HOOKS_DIR>" "<BACKUP_DIR>\user\hooks"
```

Copies the installed hooks folder; only reads the original.

```powershell
"<CLAUDE_HOME>\commands\privacy.md","<CLAUDE_HOME>\commands\token-review.md","<CLAUDE_HOME>\agents\token-analyst.md","<CLAUDE_HOME>\agent-stack\DELEGATION.md" | ForEach-Object { if (Test-Path $_) { Copy-Item $_ "<BACKUP_DIR>\user\"; "saved $_" } else { "absent $_" } }
```

Copies the installed files that may be overwritten; only reads the originals.

```powershell
if (Test-Path "<DATA_DIR>\usage") { Copy-Item -Recurse "<DATA_DIR>\usage" "<BACKUP_DIR>\user\usage"; "saved" } else { "no new-layout usage data yet" }
```

Copies usage data that already exists in the new location, if any.

```powershell
(Get-ChildItem -Recurse -File "<PROJECT>\usage").Count; (Get-ChildItem -Recurse -File "<BACKUP_DIR>\project\usage").Count
```

Read-only. The two numbers must match. Do not continue if they differ. The backup holds usage data and settings: keep it private.

## 3. Update the installed common module first

The new usage code needs `excluded_roots` and `folder_keys` from `agent_stack_common.py`. With an older module that lacks them, the failure is mostly silent:

- every file name in reports and the digest is hidden;
- no folder hashes are stored, so a session drops out of `--summary` once its transcript is deleted;
- rows that already have hashes are hidden when their transcript is gone.

With a much older module that lacks other functions the code uses, the hooks can record nothing without saying so. With no module, the hooks record nothing and the tools print `no_common` and refuse.

```powershell
Select-String -Path "<HOOKS_DIR>\agent_stack_common.py" -Pattern 'def excluded_roots|def folder_keys'
```

Read-only: two matching lines mean the installed module has both functions.

```powershell
"agent_stack_common.py","agent_log.py","agent_stack_cli.py","state_tool.py","retro_digest.py","retro_guard.py" | ForEach-Object { "$_ same=$((Get-FileHash "<STACK_DIR>\common\hooks\$_").Hash -eq (Get-FileHash "<HOOKS_DIR>\$_").Hash)" }
```

Read-only: compares the six installed hook files with the repository.

```powershell
Copy-Item "<STACK_DIR>\common\hooks\agent_stack_common.py" "<HOOKS_DIR>/"
```

Overwrites the one module; undo by copying it back from `<BACKUP_DIR>\user\hooks`. If any of the other five files showed `same=False`, copy all six with the command in `docs\install-common.md` step 4, so they come from one version.

```powershell
Test-Path "<CLAUDE_HOME>\agent-stack\DELEGATION.md"
```

`/token-review` cites this file. If it prints `False`, copy it as in `docs\install-common.md` step 6.

## 4. Install the scripts, command, agent and `/privacy` text

Check what already exists:

```powershell
"<HOOKS_DIR>\usage_report.py","<HOOKS_DIR>\token_digest.py","<HOOKS_DIR>\advice_guard.py","<CLAUDE_HOME>\commands\token-review.md","<CLAUDE_HOME>\agents\token-analyst.md" | ForEach-Object { "$_ exists=$(Test-Path $_)" }
```

Read-only. Every `exists=True` is overwritten below. Back up any of those files that Step 2 did not save, and port your own customisations by hand.

Then, from `docs\install-common.md`, in this order:

1. **14.1**: copy `usage_report.py`, `token_digest.py`, `advice_guard.py` into `<HOOKS_DIR>`, `token-review.md` into `<CLAUDE_HOME>\commands\`, `token-analyst.md` into `<CLAUDE_HOME>\agents\`.
2. **14.2**: replace `<PY>`, `<HOOKS_DIR>` and `<DELEGATION>` in the two installed `.md` files (forward slashes, no inner quotes, UTF-8 without byte-order mark).
3. **14.3**: create the barrier canary. Do not copy the old `barrier-canary.txt`.

Update the installed `/privacy` command, whose text also covers `usage\`:

```powershell
Copy-Item "<STACK_DIR>\common\commands\privacy.md" "<CLAUDE_HOME>\commands\privacy.md"
```

Overwrites `/privacy`; undo by copying `<BACKUP_DIR>\user\privacy.md` back.

```powershell
$PY = 'C:/path/to/python.exe'; $HD = 'C:/Users/you/.claude/agent-stack/hooks'; $f = "<CLAUDE_HOME>\commands\privacy.md"; $t = (Get-Content -Raw -Encoding utf8 $f) -replace '<PY>',$PY -replace '<HOOKS_DIR>',$HD; [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding $false))
```

Put your real forward-slash paths into `$PY` and `$HD` first. Rewrites only the installed `privacy.md`.

## 5. Switch the hooks and move the old command and agent away

**Why both sets of hooks must not stay.** User-level and project-level hooks all run. In `<PROJECT>` every compaction and session end would start the old script and the new one: double work inside the short `SessionEnd` time budget, and two indexes that drift apart. A project entry that runs the new `usage_report.py` as well can also add duplicate compaction marks and lose the index lock (`index_locked` in `errors.log`).

1. In an editor, delete from `<PROJECT>\.claude\settings.json` (and `settings.local.json`) **only** the `PreCompact` and `SessionEnd` entries whose command runs the old `usage_report.py`. Keep every other hook, including other hooks on the same events. Remove an event key only if its array is empty. Check the JSON is valid. If the file is tracked by the repository, this is a change in that repository.
2. Add the two entries to `<CLAUDE_HOME>\settings.json` as in `docs\install-common.md` 14.5, with the same checks as 14.4. Keep every hook you already have.
3. Check (read-only):

```powershell
Select-String -Path "<PROJECT>\.claude\settings.json","<PROJECT>\.claude\settings.local.json","<CLAUDE_HOME>\settings.json" -Pattern 'usage_report' -ErrorAction SilentlyContinue
```

Expect exactly two matches, both in `<CLAUDE_HOME>\settings.json` and both pointing to `<HOOKS_DIR>`. Also check any other project or worktree where you copied the old entries.

**Move the old command and agent out of `<PROJECT>\.claude`.** A project agent takes precedence over a user agent of the same name, so the old `token-analyst` would shadow the new one, even when the new `/token-review` launches it. For commands, the current Claude Code docs say the opposite (the user-level one wins over the project one); move the old command anyway, so that one definition exists.

```powershell
New-Item -ItemType Directory -Force "<BACKUP_DIR>\moved"
```

Creates the folder for the moved files.

```powershell
Move-Item "<PROJECT>\.claude\agents\token-analyst.md" "<BACKUP_DIR>\moved\token-analyst.md"
```

```powershell
Move-Item "<PROJECT>\.claude\commands\token-review.md" "<BACKUP_DIR>\moved\token-review.md"
```

Each moves one file; undo by moving it back.

Leave `<PROJECT>\usage\` where it is. If your project instructions or notes mention the old paths, update them by hand.

## 6. Bring over the old data (optional)

Do this **before** the first new session, while the new location has no index yet.

```powershell
"index.csv","reports","state","advice" | ForEach-Object { "$_ exists=$(Test-Path "<DATA_DIR>\usage\$_")" }
```

Read-only. Copy only into places that show `False`. If `index.csv` already exists, do not overwrite it blindly: either keep it and leave the old index in the backup, or replace it with the old one and then rebuild the newer rows from their transcripts (`usage_report.py <session-id>` or `--all`). It is saved in `<BACKUP_DIR>\user\usage`.

```powershell
New-Item -ItemType Directory -Force "<DATA_DIR>\usage\reports","<DATA_DIR>\usage\state","<DATA_DIR>\usage\advice"
```

Creates the folders.

```powershell
Copy-Item "<PROJECT>\usage\index.csv" "<DATA_DIR>\usage\index.csv"
```

```powershell
Copy-Item "<PROJECT>\usage\reports\*" "<DATA_DIR>\usage\reports\"
```

```powershell
Copy-Item "<PROJECT>\usage\state\*" "<DATA_DIR>\usage\state\"
```

```powershell
Copy-Item "<PROJECT>\usage\advice\*.md" "<DATA_DIR>\usage\advice\" -Exclude digest.md
```

Each copies old data (index, session reports, compaction marks, decisions and past advice reports); the originals stay. Undo by deleting the copies.

Do not copy: scripts, `tests\`, `__pycache__\`, `barrier-canary.txt`, `index.lock`, `digest.md`, `guard.log`, `hook-events.log`, `errors.log`, `summary.md`.

**`advice\state.json`** (the period mark and the history of previous runs) is a separate choice. It loads if it is a version 1 state file, but its previous numbers cover one project, while the new digest covers all of them, so the first comparison is not like for like. Without it, `/token-review` with no argument takes the last 7 days. To keep it, copy the file to `<DATA_DIR>\usage\advice\state.json`.

### What the new code does with old rows

- The first write to `index.csv` adds the missing columns (`project`, `cost_state_eff`, `diff_pct`) with empty values. Unknown old columns are kept.
- A row without `project`, whose transcript still exists, is shown in `--summary` as `(not recorded)`. The exclude list is checked against that transcript, and an excluded project's row is left out.
- A row without stored folder hashes, whose transcript was deleted, is **hidden**: not shown and not in the totals, only counted in a `Hidden:` line. It stays in `index.csv`, and its old report file stays readable. Expect this for older rows.
- A row whose `eff_formula` is empty or differs from the current version (2) is listed in the block `Rows of an old formula (not in the totals above)`. Rows with version 2 are counted normally.
- `--summary --root <folder>` filters by the `project` column, so it omits rows without one.

### Recompute old rows (optional, on a copy first)

Recomputing works only for sessions whose transcripts still exist; other rows are left as they are. It fills `project`, applies the current formula and stores folder hashes, so the row stays visible after the transcript is deleted.

```powershell
Get-ChildItem "<CLAUDE_HOME>\projects" -Directory -Name
```

Read-only: find `<PROJECT_FOLDER>`, the name built from the path of `<PROJECT>`.

```powershell
Copy-Item -Recurse "<DATA_DIR>\usage" "<BACKUP_DIR>\recompute"
```

Makes a working copy (`<BACKUP_DIR>\recompute` must not exist yet).

```powershell
& '<PY>' -I '<HOOKS_DIR>/usage_report.py' --all --root "<CLAUDE_HOME>\projects\<PROJECT_FOLDER>" --out "<BACKUP_DIR>\recompute"
```

Recomputes that project's sessions into the copy only; transcripts are only read.

```powershell
& '<PY>' -I '<HOOKS_DIR>/usage_report.py' --summary --out "<BACKUP_DIR>\recompute"
```

Writes `summary.md` in the copy and prints it. If the result looks right, run the `--all` command again without `--out` to apply it to the real data. That rewrites the rows and report files of those sessions.

## 7. Verify, or roll back

### Verify

```powershell
Select-String -Path "<CLAUDE_HOME>\commands\token-review.md","<CLAUDE_HOME>\agents\token-analyst.md","<CLAUDE_HOME>\commands\privacy.md" -Pattern '<PY>|<HOOKS_DIR>|<DELEGATION>'
```

Read-only. Must print nothing: no unreplaced tokens.

```powershell
"usage_report.py","token_digest.py","advice_guard.py" | ForEach-Object { "$_ same=$((Get-FileHash "<STACK_DIR>\common\usage\$_").Hash -eq (Get-FileHash "<HOOKS_DIR>\$_").Hash)" }
```

Read-only. All three must be `True`.

Then:

1. Run the checks of `docs\install-common.md` 14.6: in a session in `<PROJECT>` (if it is not excluded) send one prompt and `/exit`; a `SessionEnd` line must appear in `<DATA_DIR>\usage\hook-events.log`.
2. Confirm the old setup is quiet (read-only). Nothing may be newer than the moment you changed the hooks:

   ```powershell
   Get-ChildItem -Recurse -File "<PROJECT>\usage" | Sort-Object LastWriteTime -Descending | Select-Object -First 3 FullName, LastWriteTime
   ```
3. In a new session in `<PROJECT>`, run `/token-review last`. It builds a digest and, after your yes, launches an agent, so it spends tokens. With an argument it does not move the period mark. Its step `token_digest.py --check-run` must print exactly `Barrier: ok`; anything else means do not use the report. Repeat this check after every Claude Code update.

### Roll back

Close all sessions first.

1. Delete the two `usage_report.py` entries from `<CLAUDE_HOME>\settings.json` in an editor. Copying the backup over the file also works, but drops every later change to it.
2. Put the two old hook entries back into `<PROJECT>\.claude\settings.json` from `<BACKUP_DIR>\project`.
3. Move the old command and agent back from `<BACKUP_DIR>\moved\`.
4. Delete the files added in Step 4, and copy back from `<BACKUP_DIR>\user` any file that existed before (`docs\install-common.md` 14.7 lists them). Restore `privacy.md` the same way.
5. The updated `agent_stack_common.py` can stay. If another hook misbehaves, copy the whole old set back from `<BACKUP_DIR>\user\hooks`.
6. `<PROJECT>\usage\` was never changed by the steps above, apart from anything the old hooks wrote. Sessions recorded only by the new setup stay in `<DATA_DIR>\usage\`; deleting that folder is optional and irreversible.

Start a new session afterwards.
