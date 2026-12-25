# github_guard — Claude Code PreToolUse hook

Mechanically enforces the "GitHub access policy": reads are free, every GitHub write needs per-action approval. It also asks before changes to the files that later sessions load or that keep the stack's guards working. Stdlib-only Python; no network, writes no files, always exits 0.

## Decisions
- **deny** (hard block; reason tells the user to run it themselves): `git push` with `--force`, `-f` (also in clusters like `-uf`), `--force-with-lease`, `--mirror`, `--delete`/`-d`, `--prune`, `+refspec`, `:branch`; recursive delete (`rm -r`, `Remove-Item -Recurse`, `rd /s`, `del /s`) of a drive root, the user home or any ancestor of it, `~/.claude`, any root listed in `EXTRA_PROTECTED` (empty by default; add your own workspace roots), any `.git` dir, or a glob that matches one of these.
- **ask** (forces a permission prompt): any other `git push` (incl. `git subtree/lfs push`, inline `-c alias.*`); `gh <group> <write-verb>` (pr/issue/release/repo/workflow/run/label/secret/variable/...); `gh api` with a non-GET method, `-f/-F/--field/--raw-field/--input`, or a graphql mutation; `curl`/`Invoke-RestMethod`/`Invoke-WebRequest` to `api.github.com`/`uploads.github.com` with a non-GET method or a body; GitHub MCP tools whose action names a write; other recursive deletes; Edit/Write/NotebookEdit of any `.claude/settings*.json`, the global `CLAUDE.md`, a hooks directory, this guard, or `.github/workflows/*`; shell commands that write/run something naming those files; changes to the [protected paths](#protected-paths); unparseable or too-deeply-nested commands; any internal error ("guard error").
- **allow** (prints nothing): everything else, e.g. `gh pr view`, `gh api <path>`, `git log/diff/status/fetch/pull/clone`, and text that only *mentions* `git push` (quoted args, echo, commit messages, grep patterns, quoted heredocs).

Commands are tokenized (bash, PowerShell and cmd quoting, `$()`/backticks, heredocs, line continuations, `;` `&&` `||` `|` `&` newlines, subshells/blocks), then wrappers are unwrapped: env prefixes, `sudo/env/xargs/nohup/time/timeout` with their options (also `env -S`), `bash|sh -c`, `powershell|pwsh -Command/-EncodedCommand`, `cmd /c`, `eval`, `Invoke-Expression`, `Start-Process`, `wsl`, `echo ... | bash`. Names are case-insensitive with `.exe` stripped.

## Protected paths
The guard asks before Edit/Write/NotebookEdit or a shell command changes, moves or deletes:

- `.claude/agents`, `.claude/skills` and `.claude/commands`, in your home folder or any project;
- any `.mcp.json` and `.claude.json`, also through `claude mcp add` and `claude mcp remove`;
- in `.claude/agent-stack`: `hooks`, `DELEGATION.md` (launch rules), `data-dir.txt`, `ai-log-exclude.txt` and `OFF` (they decide what is logged and where), `explain-mode.txt` (who must explain commands), `install-manifest.json` and `backup` (uninstall deletes and restores files by them).

Recognized changes, when the command names the path:

- redirects, `tee`, `Set-Content` and its relatives, `sed -i`;
- delete, move, copy-to, link and permission commands, `find -delete` and `-exec`;
- `curl -o`, `wget -O` or `-P`, `Invoke-WebRequest -OutFile`, and `tar -x`, `unzip` or `Expand-Archive` with the path as the target folder;
- `git` `checkout`, `restore`, `rm`, `mv`, `clean`, `clone`, `pull`, `apply` and `stash`, and `--output` of any `git` command;
- inline `python -c` or `node -e` code with the path and a recognized write, such as `open(path, 'w')`, `unlink`, `copy` or `os.system('rm ...')`.

Deleting, moving, unpacking into, `git` changes to and `find -delete` in the whole `.claude` or `.claude/agent-stack` folder also ask. Copying into one of them asks when a copied name is protected or cannot be told (`cp -r template/* ~/.claude/`).

It also asks before a command, other than a reader or `git`, that names `explain_guard.py` and after it `off`, `subagents` or a variable.

The guard follows relative paths after `cd` with a literal folder, `git -C` for `--output`, brace lists (`.claude/{agents,skills}`), variables set in the same command as `D=...` or `$D = ...`, `for f in ...`, and `... | Remove-Item` or `| xargs rm` right after a command that names the path.

Silent: reading, listing and copying from these paths, running scripts in them, `git status`, `diff`, `log`, `add` and `commit`, `mkdir` and `touch` (except creating `OFF`), and the notes and reports the slash commands write under `.claude/agent-stack`.

## Known limitations
- An unknown command counts as a reader, so these changes to protected paths are missed:
  - scripts and programs (`python x.py`, `npx prettier --write`, the installers of other tools), Python code on stdin, .NET calls such as `[IO.File]::WriteAllText`, `gh repo clone`, `git submodule add` and `git reset --hard`;
  - inline code that builds the path in a nested call: `open(os.path.expanduser('~/.claude/agents/x.md'), 'w')`;
  - bulk edits that take the file list from a pipe or a loop over command output: `grep -rl ... | xargs sed -i`, `Get-ChildItem ... | ForEach-Object { ... Set-Content }`, `foreach (...) { Remove-Item }`, `$files | Remove-Item`;
  - commands that do not name the path: `curl -O`, `tar -x` or `unzip` after `cd .claude/agents`, and `git checkout main`, `git clean -fdx` or unpacking an archive in the project root;
  - variables set or used in other forms: `export D=...`, `cd $D`, `[string]$p = ...`, `$env:D = ...`;
  - a brace list at the start of a word (`{.claude/agents,x}/a.md`), and an option value without a space that does not start with `.`, `~`, `/`, `$` or a drive (`curl -oagents/x.md` after `cd .claude`);
  - a folder set by a wrapper: `env -C .claude/agents git diff --output=x.md`;
  - `explain_guard.py` named by a wildcard, or given its mode through a pipe (`echo off | xargs python explain_guard.py`);
  - a wildcard above the folder (`.claude/*/x.md`), an 8.3 short name or an existing link;
  - copying a whole `.claude` folder or an `.mcp.json` to a named project folder (`cp -r x/.claude other-project`), and `ln` or `chmod -R` on `.claude` itself.
- It can ask when nothing important changes: `git rm --cached`, `git restore --staged` or `git clean -n` on a protected path, `chmod` on a skill script, or `git checkout` while the current folder is `.claude` or inside a skill.
- It asks about a command that is too large to inspect: over 300,000 characters, with thousands of long paths or variable values, with a current folder path over 1,024 characters after `cd`, or with more than 30 nested wrappers such as `sudo`. In such a command a recursive delete of a relative path or a wildcard can give "ask" instead of "deny"; behind many nested wrappers a delete of your home folder or a forced push is still denied.
- `git`/`gh` aliases defined in config (`git p` -> push, `gh myalias`) are out of scope.
- Script files (`bash deploy.sh`, `powershell -File x.ps1`, `python x.py`, `make`) are not inspected; neither are writes from other languages (e.g. `shutil.rmtree`, `requests.post`), `find -delete` and `git clean` outside the protected paths, or a command name hidden in a variable (only asks if args look like GitHub).
- `cd` is tracked sequentially, ignoring subshell scope; unresolved variables in delete targets give "ask", not "deny".
- If the hook cannot start, crashes or times out, the call goes through unless its entry has `onFailure: "block"`; the `Edit|Write|NotebookEdit` entry never has it. A missing script file blocks shell commands and file edits on every version. Details and recovery: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson) and [Rollback](../../../docs/install-common.md#12-rollback).

## Wiring
Use the three `PreToolUse` entries of [`common/settings.example.json`](../../settings.example.json) in exec form; manual steps and version requirements: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson).

## Tests
`"<python312>/python.exe" -I -m unittest discover -s "<repo>/common/hooks/github_guard/tests" -v`
