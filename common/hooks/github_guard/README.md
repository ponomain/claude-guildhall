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
- Fail-open if the hook cannot start, crashes or times out: Claude Code then treats it as a non-blocking error unless `onFailure: "block"` is set (needs Claude Code >= 2.1.295). The example and `install.py` (on 2.1.295+) set it on the `Bash|PowerShell|Monitor` and GitHub MCP entries only; the `Edit|Write|NotebookEdit` entry stays fail-open so files can be repaired when the guard is broken. With the key set, a broken guard blocks every Bash/PowerShell/Monitor call: recovery is in `docs/install-common.md`, Rollback. Exception: if the script file itself is missing, Python exits with code 2, which blocks shell commands, GitHub MCP calls and file edits on every version, with or without `onFailure`; edit `settings.json` by hand outside Claude Code.

## Wiring
Add PreToolUse entries to `<home>/.claude/settings.json` with matchers `Bash|PowerShell|Monitor`, `Edit|Write|NotebookEdit`, `mcp__.*[Gg][Ii][Tt][Hh][Uu][Bb].*`, each in exec form (no shell; Claude Code 2.1.139 or later), as in `common/settings.example.json`:
`{"type": "command", "command": "<python312>/python.exe", "args": ["-I", "<home>/.claude/agent-stack/hooks/github_guard/github_guard.py"], "timeout": 10, "onFailure": "block"}` (drop `onFailure` on the `Edit|Write|NotebookEdit` entry, and on all three below Claude Code 2.1.295).
Plain forward-slash paths, no quotes inside the strings. An older one-string `"command"` without `args` runs through a shell and fails where Claude Code uses PowerShell.

## Tests
`"<python312>/python.exe" -I -m unittest discover -s "<repo>/common/hooks/github_guard/tests" -v`
