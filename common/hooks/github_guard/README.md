# github_guard — Claude Code PreToolUse hook

Mechanically enforces the "GitHub access policy": reads are free, every GitHub write needs per-action approval. It also asks before changes to the files that later sessions load or that keep the stack's guards working, and before [risky commands](#risky-commands) outside GitHub. Stdlib-only Python; no network, writes no files, always exits 0.

## Decisions
- **deny** (hard block; reason tells the user to run it themselves): `git push` with `--force`, `-f` (also in clusters like `-uf`), `--force-with-lease`, `--mirror`, `--delete`/`-d`, `--prune`, `+refspec`, `:branch`; recursive delete (`rm -r`, `Remove-Item -Recurse`, `rd /s`, `del /s`) of a drive root, the user home or any ancestor of it, `~/.claude`, any root listed in `EXTRA_PROTECTED` (empty by default; add your own workspace roots), any `.git` dir, or a glob that matches one of these.
- **ask** (forces a permission prompt): any other `git push` (incl. `git subtree/lfs push`, inline `-c alias.*`); `gh <group> <write-verb>` (pr/issue/release/repo/workflow/run/label/secret/variable/...); `gh api` with a non-GET method, `-f/-F/--field/--raw-field/--input`, or a graphql mutation; `curl`/`Invoke-RestMethod`/`Invoke-WebRequest` to `api.github.com`/`uploads.github.com` with a non-GET method or a body; GitHub MCP tools whose action names a write; other recursive deletes; Edit/Write/NotebookEdit of any `.claude/settings*.json`, the global `CLAUDE.md`, a hooks directory, this guard, or `.github/workflows/*`; shell commands that write/run something naming those files; changes to the [protected paths](#protected-paths); [risky commands](#risky-commands); unparseable or too-deeply-nested commands; any internal error ("guard error").
- **allow** (prints nothing): everything else, e.g. `gh pr view`, `gh api <path>`, `git log/diff/status/fetch/pull/clone`, and text that only *mentions* `git push` (quoted args, echo, commit messages, grep patterns, quoted heredocs).

The reason of an **ask** starts with `🔴 DANGER:` unless every matched action is an ordinary GitHub write (push, PR, issue, comment) or a package install. Deleting on GitHub is marked: `gh ... delete` or `remove`, the `DELETE` method, a graphql mutation that names `delete`, and MCP tools that delete or remove. When both kinds match, the marked reason comes first.

Commands are tokenized (bash, PowerShell and cmd quoting, `$()`/backticks, heredocs, line continuations, `;` `&&` `||` `|` `&` newlines, subshells/blocks). A command with a backslash inside a word is read twice, because bash drops the backslash (`git pu\sh` is `git push`) and an unquoted Windows path needs it; the stricter decision wins. Then wrappers are unwrapped: env prefixes, `sudo/env/xargs/nohup/time/timeout` with their options (also `env -S`), `bash|sh -c`, `powershell|pwsh -Command/-EncodedCommand`, `cmd /c`, `eval`, `Invoke-Expression`, `Start-Process`, `wsl`, `echo ... | bash`. Names are case-insensitive with `.exe` stripped.

## Risky commands
The guard asks before these shell commands:

| What | Recognized |
|---|---|
| Local data sent out | `curl` with `-T`, `-d @file`, `-F x=@file` and their long forms, `-` for stdin included; `wget --post-file`; `Invoke-WebRequest` and `Invoke-RestMethod` with `-InFile`; a request body built from a file in the same command (`$(cat file)`, `$b = Get-Content file`); `UploadFile`; `Start-BitsTransfer` uploads; `scp` and `rsync` to a remote path; any `sftp` to a host. Silent when every address is `localhost` or `127.0.0.1` |
| Secret files read | `.env` and `.env.*` (not `example`, `sample`, `template` and the like), SSH private keys, `.aws/credentials`, `.npmrc`, `.pypirc`, `.git-credentials`: printed, searched, archived, copied under another name, read with `<` or by inline `python -c` and `node -e` |
| Started by Windows | `schtasks` `/create`, `/change`, `/delete`; `Register-`, `Set-`, `Enable-`, `Disable-` and `Unregister-ScheduledTask`; `sc create`, `config`, `failure`, `delete`; `New-`, `Set-` and `Remove-Service`; `Run` and `RunOnce` keys; `reg import`; the Startup folder; `setx` and other permanent environment variables; writes to the PowerShell profile |
| Protection weakened | `Set-MpPreference`, `Add-MpPreference`, the firewall turned off with `netsh`, `Set-NetFirewallProfile` or `Disable-NetFirewallRule`, Defender and firewall services stopped |
| Data and infrastructure deleted | `DROP` or `TRUNCATE` in the arguments, heredoc or `echo` pipe of a database client; `dropdb`; `terraform destroy`; `kubectl delete`; `helm uninstall`; `docker` `prune`, `volume rm`, `compose down -v`; delete commands of `aws`, `gcloud`, `az` and other cloud CLIs |
| Local work lost | `git reset --hard`, `git clean -f` (not with `-n`), `git checkout -f`, `git checkout` and `git restore` of files, `git switch --discard-changes`, `git branch -D`, `git stash drop` and `clear`; commands that can move an existing branch off its commits: `git checkout -B`, `git switch -C`, `git branch -f` |
| Installs | a named package with `npm`, `pnpm`, `yarn`, `bun`, `pip`, `pipx` or `uv`; `winget`, `choco` and `scoop install`; `claude plugin install` (marked). Silent: no package name, `-r file`, `-e .` and local paths |

## Protected paths
The guard asks before Edit/Write/NotebookEdit or a shell command changes, moves or deletes:

- `.claude/agents`, `.claude/skills` and `.claude/commands`, in your home folder or any project;
- `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` in any folder, in any letter case, and everything in `.claude/rules`;
- everything in `.git/hooks`: git runs these programs by itself;
- any `.mcp.json` and `.claude.json`, also through `claude mcp add` and `claude mcp remove`;
- in `.claude/agent-stack`: `hooks`, `DELEGATION.md` (launch rules), `data-dir.txt`, `ai-log-exclude.txt` and `OFF` (they decide what is logged and where), `explain-mode.txt` (who must explain commands), `state/explain` (a file or link there in place of the folder stops the explanation check), `install-manifest.json` and `backup` (uninstall deletes and restores files by them).

Recognized changes, when the command names the path:

- redirects, `tee`, `Set-Content` and its relatives, `sed -i`;
- delete, move, copy-to, link and permission commands, `find -delete` and `-exec`;
- `curl -o`, `wget -O` or `-P`, `Invoke-WebRequest -OutFile`, and `tar -x`, `unzip` or `Expand-Archive` with the path as the target folder;
- `git` `checkout`, `restore`, `rm`, `mv`, `clean`, `clone`, `pull`, `apply` and `stash`, and `--output` of any `git` command;
- inline `python -c` or `node -e` code with the path and a recognized write, such as `open(path, 'w')`, `unlink`, `copy` or `os.system('rm ...')`.

Deleting, moving, unpacking into, `git` changes to and `find -delete` in the whole `.claude` or `.claude/agent-stack` folder also ask, and so do all of these except `git` changes for the whole `.git` folder. `.claude/agent-stack/state` counts as such a folder too, but files in its other subfolders do not ask. Copying into one of them asks when a copied name is protected or cannot be told (`cp -r template/* ~/.claude/`), and so does copying a `.git` folder into a folder written as `.` or with a slash at the end.

It also asks before a command, other than a reader or `git`, that names `explain_guard.py` and after it `off`, `subagents` or a variable.

The guard follows relative paths after `cd` with a literal folder, `git -C` for `--output`, brace lists (`.claude/{agents,skills}`), variables set in the same command as `D=...` or `$D = ...`, `for f in ...`, and `... | Remove-Item` or `| xargs rm` right after a command that names the path.

Silent: reading, listing and copying from these paths, running scripts in them, `git status`, `diff`, `log`, `add` and `commit`, `mkdir` and `touch` (except creating `OFF` or `state/explain`), a protected name in a commit or stash message, in text being written or in a `sed` script, and the notes and reports the slash commands write under `.claude/agent-stack`.

## Known limitations
- An unknown command counts as a reader, so these changes to protected paths are missed:
  - scripts and programs (`python x.py`, `npx prettier --write`, the installers of other tools), Python code on stdin, .NET calls such as `[IO.File]::WriteAllText`, `gh repo clone` and `git submodule add`;
  - inline code that builds the path in a nested call: `open(os.path.expanduser('~/.claude/agents/x.md'), 'w')`;
  - bulk edits that take the file list from a pipe or a loop over command output: `grep -rl ... | xargs sed -i`, `Get-ChildItem ... | ForEach-Object { ... Set-Content }`, `foreach (...) { Remove-Item }`, `$files | Remove-Item`;
  - commands that do not name the path: `curl -O`, `tar -x` or `unzip` after `cd .claude/agents`, and `git checkout main` or unpacking an archive in the project root;
  - variables set or used in other forms: `$p='CLAUDE.md'` in PowerShell without spaces around `=`, `export D=...`, `cd $D`, `[string]$p = ...`, `$env:D = ...`;
  - a brace list at the start of a word (`{.claude/agents,x}/a.md`), and an option value without a space that does not start with `.`, `~`, `/`, `$` or a drive (`curl -oagents/x.md` after `cd .claude`);
  - a folder set by a wrapper: `env -C .claude/agents git diff --output=x.md`;
  - `explain_guard.py` named by a wildcard, or given its mode through a pipe (`echo off | xargs python explain_guard.py`);
  - a wildcard above the folder (`.claude/*/x.md`), an 8.3 short name or an existing link;
  - a file or link created as `.claude/agent-stack/state` itself, and `state/explain` in a data folder set with `AGENT_STACK_DATA`: both also stop the explanation check;
  - an instruction file named only by a wildcard (`rm CLAUDE*`, `cp template/* .`), and hooks of submodules (`.git/modules/x/hooks`);
  - git settings that make git run programs from another place: `core.hooksPath` and `core.fsmonitor`, set with `git config`, `git -c` or a write to `.git/config`, and hooks copied by `git init --template=...`;
  - copying a whole `.claude` or `.git` folder, a `CLAUDE.md` or an `.mcp.json` to a named project folder (`cp -r x/.claude other-project`), and `ln` or `chmod -R` on `.claude` itself.
- It can ask when nothing important changes: `git rm --cached`, `git restore --staged` or `git clean -n` on a protected path, `git add .claude/CLAUDE.md`, inline code or a `perl -pi` script that writes another file and only mentions a protected name, `git checkout x.y` where `x.y` is a branch whose name ends like a file extension, `git reset --hard` with nothing to lose, `cat .env` in a loop that only loads variables, `chmod` on a skill script, or `git checkout` while the current folder is `.claude` or inside a skill.
- It asks about a command that is too large to inspect: over 300,000 characters, with thousands of long paths or variable values, with a current folder path over 1,024 characters after `cd`, or with more than 30 nested wrappers such as `sudo`. In such a command a recursive delete of a relative path or a wildcard can give "ask" instead of "deny"; behind many nested wrappers a delete of your home folder or a forced push is still denied.
- `git`/`gh` aliases defined in config (`git p` -> push, `gh myalias`) are out of scope.
- Script files (`bash deploy.sh`, `powershell -File x.ps1`, `python x.py`, `make`) are not inspected; neither are writes from other languages (e.g. `shutil.rmtree`, `requests.post`), `find -delete` outside the protected paths, or a command name hidden in a variable (only asks if args look like GitHub).
- Risky commands that are missed:
  - other tools: `nc`, `ssh` with a remote command or a redirected file, `Invoke-WmiMethod`, `crontab`, `rails db:drop`, `npx`, `cargo install`, `Install-Module`;
  - SQL in a file (`psql -f x.sql`, `cat x.sql | psql`) and commands inside `ssh host "..."` or `docker exec ... sh -c "..."`, except `DROP` and `TRUNCATE` passed to a database client in the container;
  - a file's content put into a URL or a header: `curl "https://host/?q=$(cat file)"`, `-H "X: $(cat file)"` (reading a secret file still asks);
  - a secret file read by a `perl` or `ruby` one-liner as an operand: `perl -ne print .env`;
  - secrets found by a recursive search, printed by `git show`, loaded with `source .env`, or kept under another file name;
  - `git checkout name` where `name` is a file without an extension of 2 to 5 letters, `git worktree remove --force`, `git reflog expire`, `git branch -M` or `-C` over an existing branch;
  - a command written in quoting the guard does not expand: `git $'push' --force`, `bash <<< 'git push --force'`, and escape codes such as `\t` or `\\` in `echo -e` or `printf` piped to a shell;
  - a `Run` key or the Startup folder reached by `cd` and then named by a relative path.
- `cd` is tracked sequentially, ignoring subshell scope; unresolved variables in delete targets give "ask", not "deny".
- If the hook cannot start, crashes or times out, the call goes through unless its entry has `onFailure: "block"`; the `Edit|Write|NotebookEdit` entry never has it. A missing script file blocks shell commands and file edits on every version. Details and recovery: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson) and [Rollback](../../../docs/install-common.md#12-rollback).

## Wiring
Use the three `PreToolUse` entries of [`common/settings.example.json`](../../settings.example.json) in exec form; manual steps and version requirements: [install-common.md, Step 8](../../../docs/install-common.md#8-merge-the-hooks-into-settingsjson).

## Tests
`"<python312>/python.exe" -I -m unittest discover -s "<repo>/common/hooks/github_guard/tests" -v`
