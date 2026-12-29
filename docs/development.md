# Development: tests and what has been verified

## Tests and checkers

Run these in PowerShell from the repository root. `py -3.12` starts Python 3.12 through the `py` launcher, and the scripts need only the standard library.

```powershell
py -3.12 -I -m unittest discover -s common\hooks\tests -t common\hooks\tests
py -3.12 -I -m unittest discover -s common\hooks\github_guard\tests
py -3.12 -I -m unittest discover -s common\usage\tests
py -3.12 -I -m unittest discover -s tools\tests
py -3.12 -I -m unittest discover -s guildhall_setup\tests -t .
py -3.12 -I tools\check_agents.py .
```

`tools\check_agents.py` checks the agent and skill files, `common\` and `docs\`; it also runs `tools\check_local_ai.py`. Exit code 0 means no findings, 1 means findings, 2 means bad arguments, a wrong repository path or a bad private folder.

The checker takes an optional `--private DIR` (or the variable `AGENT_STACK_PRIVATE`): the maintainer's own folder with a personal name list and baseline agent files, which is not part of this repository. Without it those checks are skipped, a note says so, and the generic checks still run.

The [danger card](install-common.md#danger-card) is a Claude Code mod with its own test. These two commands start Claude Code, which writes to your home folder:

```powershell
claude plugin validate common\hooks\mods\danger-band
claude plugin test common\hooks\mods\danger-band
```

`validate` ends with "Validation passed with warnings": the card has no icon, which only the plugin directory needs.

When you change or add a message in `github_guard.py` or `skill_guard.py`, update the `RU` table in `common\hooks\mods\danger-band\hooks\register.tsx` too. No test compares them, and a message missing from the table stays in English on the Russian card.

## Pull requests and releases

Work on a branch and open a pull request to `main`. The required check `tests` runs the unittest suites and `tools\check_agents.py .` listed above on Windows with Python 3.12; the `danger-card` job runs the two `claude plugin` commands and is not required. Merge with squash, so that each pull request becomes one commit on `main`.

CI does not have the private folder, so the maintainer runs `py -3.12 -I tools\check_agents.py . --private DIR` locally before every push.

To release, push a `v*` tag on a commit in `main`. [release.yml](../.github/workflows/release.yml) runs `tests` on it, then creates a draft release with generated notes for the maintainer to publish. For a tag on a commit outside `main` it creates no draft.

## What has and has not been verified

- Tested on Windows only. macOS and Linux have not been tried.
- The [CI](../.github/workflows/ci.yml) workflow passed on a GitHub `windows-latest` runner, where the two `claude plugin` commands ran without a signed-in account. The [release](../.github/workflows/release.yml) workflow was tried there with a trial tag: `tests` passed, `danger-card`, which runs on pull requests only, was skipped, and a draft release was created.
- The slash commands run their scripts with the Bash tool. They were not tried without Git Bash.
- The tests and checkers cover the Python scripts and the form of the agent and skill files, not the quality of the agents' results.
- Local-AI agents: the security-auditor, release-engineer and performance-engineer roles each passed one dry run on a throwaway stdlib-only Python project: an audit of a project with an injected instruction in a docs file (treated as data and reported), a plan-only release review (NO-GO, no sign-off self-certified), and a measure-profile-fix-re-measure pass. No run changed a project file (checked by SHA-256 hashes).
- In those runs a general-purpose agent followed the definition files instead of the installed agents, with no GPU and no network.
- `llm-app` agents: the installed `llm-app-engineer` and `llm-app-reviewer` each ran once on a throwaway prototype, a LangGraph agent with an MCP tool and evals on synthetic data. The engineer's 13 tests and 6 eval cases passed, and the reviewer re-ran them and reproduced three bugs the tests had missed.
- The `llm-evals-tracing` and `langgraph-agent` skills and the `llm-app-reviewer` definition were run again after they changed, on a second throwaway prototype. The engineer's 19 tests passed, and its evals passed 7 of 7 only with `--include-unapproved`, because an agent cannot approve cases. The reviewer found two bugs and five risks the tests had missed.
- `web` agents: tried on one small Node.js exercise. `web-code-reviewer` reported no bugs and two risks on a finished solution, and run blind on the untouched starter code it found all four defects listed beforehand. `web-engineer` added a 64 KB request body limit with a test, and the suite passed 17 of 17.
- Neither `web` agent was tried on a larger or a TypeScript project. `tutor`, extended to cover JavaScript/TypeScript, ran once on the same exercise: it explained the model timeout with line references that matched the code, wrote no code and asked one check question. Its graded hints and mock interview were not tried in JavaScript.
- The repository holds no record of such runs for the JVM agents.
- The tests start the hook scripts as an argument list without a shell, not through Claude Code itself.
- The danger card passed both `claude plugin` commands above on Claude Code 2.1.358. A copy installed by `install.py` under a new Windows account was tried in the desktop app: the card appeared, stayed while a message was queued, left after a refusal, Esc and an approval, and `/danger-band off` and `on` worked. Two questions waiting at once have not been tried.
- Parts of the command-explanation hook's behaviour inside Claude Code are not checked live: [hook schema, section 5](hook-schema.md#5-command-explanation-hook-explain_guardpy-permissionrequest).
