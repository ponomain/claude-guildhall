# claude-guildhall

This is an unofficial project, not affiliated with or endorsed by Anthropic. The installed files and folders use the name `agent-stack`.

Claude Code agents, skills, slash commands, hooks and token accounting that you install into your own Claude Code setup. Nothing installs itself: you read a guide and run each command yourself.

## What is in it

| Folder | What you get |
|---|---|
| `common\` | Hooks that log prompts and subagent runs; `github_guard`; the commands `/jvm`, `/local-ai`, `/retro-review`, `/privacy`; the agent `retro-analyst`; the launch rule `announce-before-launch`; optional token accounting. |
| `jvm-backend\` | 11 agents and 6 skills for Java and Kotlin backend work, plus shared mode and scope rules (`COMMERCIAL.md`). Android and Kotlin Multiplatform are out of scope. |
| `local-ai\` | 9 agents and 15 skills for apps that run a model on the user's own GPU or CPU, plus shared rules (`LOCAL-AI-COMMON.md`). |
| `docs\` | Install and replacement guides, privacy notes, plugin notes, hook schema notes. |
| `tools\` | Checkers for the agent and skill files, with their tests. |

- `/jvm` and `/local-ai` resume work on a project: they show saved notes and ask what to continue.
- `/retro-review` reviews the worklog and the redacted prompt log and reports advice on agent instructions and your prompting habits. Its subagent reads that digest, so the digest goes to the model like other session content.
- `announce-before-launch`: before any subagent launch, Claude names the agent, model, task and file scope, then waits for your yes ([common/DELEGATION.md](common/DELEGATION.md)).
- `github_guard` forces a permission prompt before GitHub writes (and before some other actions, such as edits of `settings.json` or workflow files) and blocks force pushes and recursive deletes of a drive root, your home folder, `.claude` or `.git`. It is not a sandbox: see its [limitations](common/hooks/github_guard/README.md).
- Token accounting (optional) writes a token report per session and adds `/token-review` and the agent `token-analyst`, which advise on cutting token spend. That subagent reads a token digest, so the digest goes to the model like other session content.

## Requirements

- Windows. The guides use PowerShell.
- Claude Code. `/retro-review` and `/token-review` need **2.1.295 or later**: their agents rely on the hook option `onFailure: block` to limit what they can read. On older versions a read goes through if that hook fails to start. No other minimum version is documented.
- Python 3.12 (you give the full path to `python.exe`) for the hooks, token accounting, tests and checkers. The scripts use the standard library only.
- Plugins are optional: [docs/plugins.md](docs/plugins.md). Two external skills mentioned by `local-ai\` files are not shipped here.

## Install

Download or clone this repository. The guides call that folder `<STACK_DIR>`. Read a guide to the end before running anything from it.

| Part | Guide |
|---|---|
| Common layer: hooks, commands, optional token accounting | [docs/install-common.md](docs/install-common.md) |
| JVM agents and skills | [docs/swap-in.md](docs/swap-in.md), old agent names in [docs/rename-map.md](docs/rename-map.md) |
| Local-AI agents and skills | [docs/swap-in-local-ai.md](docs/swap-in-local-ai.md) |
| Replacing your own project-level token accounting | [docs/swap-in-usage.md](docs/swap-in-usage.md) |

- **Before installing the hooks, read the next section.** Logging is on by default.
- The JVM and local-AI guides are written for replacing agents you already have. They **overwrite** same-named files, so do the backup step first. Steps about old agent names matter only if you have those agents.

## What is recorded on your machine

Once the hooks are installed, **logging is on for every project**:

- Your prompts, one file per project and day. Keys, tokens, passwords and profile paths are redacted before saving, but redaction is best-effort: treat the logs as private.
- One worklog row per finished subagent run, with the files it changed and a project name derived from the folder.
- `reports\`, `retro\` and `state\` also keep short prompt excerpts.

The data is stored in `agent-stack\` inside your user-level `.claude` folder. The hooks write nothing into your projects, and the hooks and scripts make no network calls. What a session or subagent reads from this folder (digests, saved notes) does go to the model (Anthropic API) like other session content. Nothing is deleted automatically.

**Client or NDA projects: exclude them before first use** (step 5 of the common install guide).

- `/privacy exclude` inside a project, or `/privacy exclude <absolute path>`, stops logging for that folder and everything under it.
- Prompts sent before you exclude a folder may already be logged. `/privacy forget` erases that project's prompt log and worklog rows after you confirm; it does not touch `reports\`, `retro\`, `state\` or `usage\`, so delete those by hand.
- `/privacy off`, or the environment variable `AGENT_STACK_LOG=off`, stops all logging. `/privacy` prompts are never logged.

Token accounting stores token numbers, model and tool names, times, file names from `Read` calls, subagent descriptions and salted folder hashes, not message text. Excluding a folder does not filter free text: a client name in a subagent description or task tag in a session that is not excluded still reaches the reports.

Full details: [docs/privacy.md](docs/privacy.md) and section 14.8 of the common install guide.

## Known limitations

- `github_guard` does not inspect script files, writes made from other programming languages, or `git`/`gh` aliases from your config. If the hook cannot start, the call proceeds unless `onFailure: "block"` is set.
- Files changed only through Bash or PowerShell are not listed in the worklog.
- Some hook input field names are unconfirmed and marked `[VERIFY]` in [docs/hook-schema.md](docs/hook-schema.md). If a field is missing, the row is skipped.
- `SessionEnd` hooks have a time budget of about 1.5 s; a long transcript may not finish in it.
- If you have older prompt-capture hooks that write into a repository, the install does not remove them. Step 3 of the common guide disables them by hand.
- Excluding a folder later does not erase reports already written.
- If the computer sleeps while a token report is being written, one index row or compaction mark can be lost.

## Tests and checkers

From the repository root, with `<PY>` as the full path to Python 3.12:

```powershell
& '<PY>' -I -m unittest discover -s common\hooks\tests -t common\hooks\tests
& '<PY>' -I -m unittest discover -s common\hooks\github_guard\tests
& '<PY>' -I -m unittest discover -s common\usage\tests
& '<PY>' -I -m unittest discover -s tools\tests
& '<PY>' -I tools\check_agents.py .
```

The last command checks the agent and skill files against the rules in `tools\`. Exit code 0 means no findings, 1 means findings.

The checker takes an optional `--private DIR` (or the variable `AGENT_STACK_PRIVATE`): the maintainer's own folder with a personal name list and baseline agent files. It is not part of this repository. Without it those checks are skipped, a note says so, and the generic checks still run.

## What has and has not been verified

- Tested on Windows only. macOS and Linux have not been tried.
- The tests and checkers cover the Python scripts and the form of the agent and skill files. They do not show that the agents give good results.
- Local-AI agents: three [dry runs](docs/dry-runs/p3.md) passed. A general-purpose agent followed the definition files (the agents were not installed), one throwaway project per scenario, no GPU, no network.
- The repository holds no record of such runs for the JVM agents.
- Hook behaviour was observed on Claude Code 2.1.263. That is not the minimum version: `onFailure: block` needs the documented 2.1.295 (see Requirements). The documentation pages were partly read as summaries. Newer versions can change the behaviour; after each Claude Code update, check that `/retro-review` and `/token-review` still report `Barrier: ok`.

## Credits

The names and ideas of the JVM skills were inspired by the Everything Claude Code (ECC) project; their text was written anew.

## License

MIT. See [LICENSE](LICENSE).
