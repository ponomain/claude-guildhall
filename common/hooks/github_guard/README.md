# github_guard — Claude Code PreToolUse hook

Mechanically enforces the "GitHub access policy": reads are free, every GitHub write needs per-action approval. Stdlib-only Python; no network, writes no files, always exits 0.

## Decisions
- **deny** (hard block; reason tells the user to run it themselves): `git push` with `--force`, `-f` (also in clusters like `-uf`), `--force-with-lease`, `--mirror`, `--delete`/`-d`, `--prune`, `+refspec`, `:branch`; recursive delete (`rm -r`, `Remove-Item -Recurse`, `rd /s`, `del /s`) of a drive root, the user home or any ancestor of it, `~/.claude`, any root listed in `EXTRA_PROTECTED` (empty by default; add your own workspace roots), any `.git` dir, or a glob that matches one of these.
- **ask** (forces a permission prompt): any other `git push` (incl. `git subtree/lfs push`, inline `-c alias.*`); `gh <group> <write-verb>` (pr/issue/release/repo/workflow/run/label/secret/variable/...); `gh api` with a non-GET method, `-f/-F/--field/--raw-field/--input`, or a graphql mutation; `curl`/`Invoke-RestMethod`/`Invoke-WebRequest` to `api.github.com`/`uploads.github.com` with a non-GET method or a body; GitHub MCP tools whose action names a write; other recursive deletes; Edit/Write/NotebookEdit of any `.claude/settings*.json`, the global `CLAUDE.md`, a hooks directory, this guard, or `.github/workflows/*`; shell commands that write/run something naming those files; unparseable or too-deeply-nested commands; any internal error ("guard error").
- **allow** (prints nothing): everything else, e.g. `gh pr view`, `gh api <path>`, `git log/diff/status/fetch/pull/clone`, and text that only *mentions* `git push` (quoted args, echo, commit messages, grep patterns, quoted heredocs).

Commands are tokenized (bash, PowerShell and cmd quoting, `$()`/backticks, heredocs, line continuations, `;` `&&` `||` `|` `&` newlines, subshells/blocks), then wrappers are unwrapped: env prefixes, `sudo/env/xargs/nohup/time/timeout`, `bash|sh -c`, `powershell|pwsh -Command/-EncodedCommand`, `cmd /c`, `eval`, `Invoke-Expression`, `Start-Process`, `wsl`, `echo ... | bash`. Names are case-insensitive with `.exe` stripped.

## Known limitations
- `git`/`gh` aliases defined in config (`git p` -> push, `gh myalias`) are out of scope.
- Script files (`bash deploy.sh`, `powershell -File x.ps1`, `python x.py`, `make`) are not inspected; neither are writes from other languages (e.g. `shutil.rmtree`, `requests.post`), `find -delete`, `git clean`, or a command name hidden in a variable (only asks if args look like GitHub).
- `cd` is tracked sequentially, ignoring subshell scope; unresolved variables in delete targets give "ask", not "deny".
- If the hook cannot start, crashes or times out, the call goes through unless its entry has `onFailure: "block"`; the `Edit|Write|NotebookEdit` entry never has it. A missing script file blocks shell commands and file edits on every version. Details and recovery: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson) and [Rollback](../../../docs/install-common.md#12-rollback).

## Wiring
Use the three `PreToolUse` entries of [`common/settings.example.json`](../../settings.example.json) in exec form; manual steps and version requirements: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson).

## Tests
`"<python312>/python.exe" -I -m unittest discover -s "<repo>/common/hooks/github_guard/tests" -v`
