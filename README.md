# claude-guildhall

This is an unofficial project, not affiliated with or endorsed by Anthropic. The installed files and folders use the name `agent-stack`.

Claude Code agents, skills, slash commands, hooks and token accounting that you install into your own Claude Code setup, with an installer or by hand. Nothing runs until you run the installer and answer its questions, or run the manual steps yourself.

## What is in it

| Folder | What you get |
|---|---|
| `common\` | Hooks that log prompts and subagent runs; `github_guard`; a command-explanation hook for subagents; the commands `/guildhall`, `/jvm`, `/local-ai`, `/retro-review`, `/privacy`; the agent `retro-analyst`; the launch rule `announce-before-launch`; optional token accounting. |
| `jvm-backend\` | 11 agents and 6 skills for Java and Kotlin backend work, plus shared mode and scope rules (`COMMERCIAL.md`). Android and Kotlin Multiplatform are out of scope. |
| `local-ai\` | 9 agents and 15 skills for apps that run a model on the user's own GPU or CPU, plus shared rules (`LOCAL-AI-COMMON.md`). |
| `docs\` | Install and replacement guides, privacy notes, plugin notes, hook schema notes. |
| `tools\` | Checkers for the agent and skill files, with their tests. |
| `install.py`, `guildhall_setup\` | The installer and its tests. |

- `/guildhall` shows the help: the commands and agents of the parts you chose, what is recorded, and how to turn off, update and uninstall.
- `/jvm` and `/local-ai` resume work on a project: they show saved notes and ask what to continue.
- `/retro-review` reviews the worklog and the redacted prompt log and reports advice on agent instructions and your prompting habits. Its subagent reads that digest, so the digest goes to the model like other session content.
- `announce-before-launch`: before any subagent launch, Claude names the agent, model, task and file scope, then waits for your yes ([common/DELEGATION.md](common/DELEGATION.md)).
- `github_guard` forces a permission prompt before GitHub writes (and before some other actions, such as edits of `settings.json` or workflow files) and blocks force pushes and recursive deletes of a drive root, your home folder, `.claude` or `.git`. It is not a sandbox: see its [limitations](common/hooks/github_guard/README.md).
- The command-explanation hook (`explain_guard`): when a subagent's Bash, PowerShell or Monitor call is about to ask your permission without `what it does | why the task needs it` in its `description`, the call is refused so the agent can add it. After 2 refusals of the same subagent you get the prompt with a notice. It never approves anything, does not check that the explanation is true and ignores the main session. Off: `AGENT_STACK_EXPLAIN=off`. Details and unconfirmed points: [docs/hook-schema.md](docs/hook-schema.md), section 5.
- Token accounting (optional) writes a token report per session and adds `/token-review` and the agent `token-analyst`, which advise on cutting token spend. That subagent reads a token digest, so the digest goes to the model like other session content.

## Requirements

- Windows. The guides use PowerShell.
- Claude Code **2.1.139 or later** for the hooks (`logging`, `guard`, `tokens`): they use the exec form (`command` + `args`), which Claude Code starts without a shell, so they work without Git Bash. `/retro-review` and `/token-review` need **2.1.295 or later**: their agents rely on the hook option `onFailure: block` to limit what they can read. On older versions a read goes through if that hook fails to start.
- Git for Windows (Git Bash) for the slash commands: `/jvm`, `/local-ai`, `/privacy`, `/retro-review` and `/token-review` run their scripts with the Bash tool. They were not tried without it.
- Python 3.12 for the hooks, token accounting, tests and checkers. The scripts use the standard library only. The installer accepts 3.12 or newer and connects the hooks to the interpreter that runs it, so it refuses a virtual environment. The manual guides ask you for the full path to `python.exe`.
- For the one-line install: Git and the `py` launcher.
- Plugins are optional: [docs/plugins.md](docs/plugins.md). Two external skills mentioned by `local-ai\` files are not shipped here.

## Install

Logging is on by default: read [What is recorded on your machine](#what-is-recorded-on-your-machine) first. Start Claude Code once if you never have, then run in PowerShell:

```powershell
git clone https://github.com/ponomain/claude-guildhall; py claude-guildhall\install.py
```

This clones the repository into `claude-guildhall` under the current folder and starts the installer. It asks which parts you want and, with `logging`, which client or NDA folders must never be logged, shows the plan, and applies it only after you type `yes`. It backs up an existing `settings.json` before changing it and never edits `CLAUDE.md`. Restart Claude Code afterwards and run `/guildhall` for the help.

```powershell
py claude-guildhall\install.py --dry-run
py claude-guildhall\install.py --uninstall
```

- `--dry-run` asks which parts, shows the plan and changes nothing.
- `--uninstall` lists what it will remove and asks for `yes`. It removes the files and hook entries it installed and puts back copies it replaced. Files you edited, logs, reports and the exclude list are kept.
- With `AGENT_STACK_DATA` set (in your environment or in the `env` block of `settings.json`), the installer refuses to set up logging or add exclusions: it writes the exclude list to `~\.claude\agent-stack`, and the hooks could read another folder. Remove the variable first, or install logging by hand ([docs/install-common.md](docs/install-common.md)).
- Keep the cloned folder: you need it to uninstall, and to update (`git pull` in it, then run `install.py` again).

| Part | Installs | Default |
|---|---|---|
| `jvm` | 11 JVM agents, 6 skills, `COMMERCIAL.md`, `/jvm` | none, you answer |
| `local-ai` | 9 local-AI agents, 15 skills, shared rules, `/local-ai` | none, you answer |
| `logging` | hooks that log prompts and subagent runs, `/privacy`, `/retro-review`, `retro-analyst` | yes |
| `guard` | `github_guard` and the command-explanation hook | yes |
| `tokens` | token accounting hooks, `/token-review`, `token-analyst`; adds `logging` | no |

`/guildhall` is installed with every selection. `jvm` and `local-ai` add no hooks. On a later run your previous choice is the default, and answering no to an installed part removes it.

- A same-named file that the installer did not write, or that you edited after install, is kept unless you choose to replace it; a replaced file is first copied to `agent-stack\backup\`.
- It warns about older prompt-capture hooks (it does not remove them) and, for `logging` or `tokens`, about a Claude Code version below 2.1.295 or one it cannot determine. With `--yes`, older hooks or an older version stop the install (exit 1).
- With `logging`, `guard` or `tokens` and Claude Code below 2.1.139, it stops (exit 1), also without `--yes`: those versions cannot run the hooks. Update Claude Code first.
- Hook entries of an earlier install, or of the manual guide, in the older one-string (shell) form are switched to exec form in place, not added a second time; `--uninstall` removes both forms.
- Without questions: `--yes --parts logging,guard --no-exclude`. With `logging`, `--yes` needs `--no-exclude` or `--exclude PATH` (repeatable). On a first run without `--parts` it installs `logging` and `guard`. `--on-conflict replace` replaces the kept files.
- Exit codes: 0 done, 1 a check failed or an error, 2 bad arguments, 3 cancelled.

### Manual install

The guides call the repository folder `<STACK_DIR>`. Read a guide to the end before running anything from it.

| Part | Guide |
|---|---|
| Common layer: hooks, commands, optional token accounting | [docs/install-common.md](docs/install-common.md) |
| JVM agents and skills | [docs/swap-in.md](docs/swap-in.md), old agent names in [docs/rename-map.md](docs/rename-map.md) |
| Local-AI agents and skills | [docs/swap-in-local-ai.md](docs/swap-in-local-ai.md) |
| Replacing your own project-level token accounting | [docs/swap-in-usage.md](docs/swap-in-usage.md) |

- **Before installing the hooks, read the next section.** Logging is on by default.
- `--uninstall` does not remove a manual install; follow the guide's rollback steps.
- The JVM and local-AI guides are written for replacing agents you already have. They **overwrite** same-named files, so do the backup step first. Steps about old agent names matter only if you have those agents.

## What is recorded on your machine

Once the logging hooks are installed, **logging is on for every project**:

- Your prompts, one file per project and day. Keys, tokens, passwords and profile paths are redacted before saving, but redaction is best-effort: treat the logs as private.
- One worklog row per finished subagent run, with the files it changed and a project name derived from the folder.
- `reports\`, `retro\` and `state\` also keep short prompt excerpts.

The data is stored in `agent-stack\` inside your user-level `.claude` folder. The hooks write nothing into your projects, and the hooks and scripts make no network calls. What a session or subagent reads from this folder (digests, saved notes) does go to the model (Anthropic API) like other session content. Nothing is deleted automatically.

**Client or NDA projects: exclude them before first use.** The installer asks for these folders; in a manual install this is step 5 of the common install guide.

- `/privacy exclude` inside a project, or `/privacy exclude <absolute path>`, stops logging for that folder and everything under it.
- Prompts sent before you exclude a folder may already be logged. `/privacy forget` erases that project's prompt log and worklog rows after you confirm; it does not touch `reports\`, `retro\`, `state\` or `usage\`, so delete those by hand.
- `/privacy off`, or the environment variable `AGENT_STACK_LOG=off`, stops all logging. `/privacy` prompts are never logged.

Token accounting stores token numbers, model and tool names, times, file names from `Read` calls, subagent descriptions and salted folder hashes, not message text. Its `usage\index.csv` also shows project folder names (the names on each project's full path). Excluding a folder does not filter free text: a client name in a subagent description or task tag in a session that is not excluded still reaches the reports.

Full details: [docs/privacy.md](docs/privacy.md) and section 14.8 of the common install guide.

## Known limitations

- `github_guard` does not inspect script files, writes made from other programming languages, or `git`/`gh` aliases from your config. If the hook cannot start, the call proceeds unless `onFailure: "block"` is set.
- The command-explanation hook only checks that an explanation is present. After 2 refusals of one subagent, its later unexplained calls reach you with a notice; if the hook hits an error, the prompt appears as usual.
- Files changed only through Bash or PowerShell are not listed in the worklog.
- Some hook input field names are unconfirmed and marked `[VERIFY]` in [docs/hook-schema.md](docs/hook-schema.md). If a field is missing, the row is skipped.
- `SessionEnd` hooks have a time budget of about 1.5 s; a long transcript may not finish in it.
- If you have older prompt-capture hooks that write into a repository, neither the installer nor the guides' copy steps remove them. Step 3 of the common guide disables them by hand.
- Excluding a folder later does not erase reports already written.
- If the computer sleeps while a token report is being written, one index row or compaction mark can be lost.

## Tests and checkers

From the repository root, with `<PY>` as the full path to Python 3.12:

```powershell
& '<PY>' -I -m unittest discover -s common\hooks\tests -t common\hooks\tests
& '<PY>' -I -m unittest discover -s common\hooks\github_guard\tests
& '<PY>' -I -m unittest discover -s common\usage\tests
& '<PY>' -I -m unittest discover -s tools\tests
& '<PY>' -I -m unittest discover -s guildhall_setup\tests -t .
& '<PY>' -I tools\check_agents.py .
```

The last command checks the agent and skill files against the rules in `tools\`. Exit code 0 means no findings, 1 means findings.

The checker takes an optional `--private DIR` (or the variable `AGENT_STACK_PRIVATE`): the maintainer's own folder with a personal name list and baseline agent files. It is not part of this repository. Without it those checks are skipped, a note says so, and the generic checks still run.

## What has and has not been verified

- Tested on Windows only. macOS and Linux have not been tried.
- The tests and checkers cover the Python scripts and the form of the agent and skill files. They do not show that the agents give good results.
- Local-AI agents: three [dry runs](docs/dry-runs/p3.md) passed. A general-purpose agent followed the definition files (the agents were not installed), one throwaway project per scenario, no GPU, no network.
- The repository holds no record of such runs for the JVM agents.
- The installer and the command-explanation hook have unit tests (`guildhall_setup\tests`, `common\hooks\tests\test_explain_guard.py`). Parts of the hook's behaviour inside Claude Code are not checked live: see the [VERIFY] items in [docs/hook-schema.md](docs/hook-schema.md), section 5.
- Hook behaviour was observed on Claude Code 2.1.263. That is not the minimum version: `onFailure: block` needs the documented 2.1.295 (see Requirements). The exec form of the `settings.json` hooks follows the hooks documentation and the changelog (2.1.139); the tests start the hook scripts as an argument list without a shell, not through Claude Code itself. The documentation pages were partly read as summaries. Newer versions can change the behaviour; after each Claude Code update, check that `/retro-review` and `/token-review` still report `Barrier: ok`.

## Credits

The names and ideas of the JVM skills were inspired by the Everything Claude Code (ECC) project; their text was written anew.

## License

MIT. See [LICENSE](LICENSE).
