# What the stack does not protect against

The guard hooks and permission rules reduce the damage an agent can do by mistake. They are not a security boundary: each hook checks a tool call against known patterns and lets through what it does not recognize. The sections below say what can still happen and what to do about it.

## Text the agent reads can steer it

A web page, an issue, a README or a file in a repository can contain instructions, and an agent may follow them (prompt injection). Many of the stack's agents are told to treat such text as data, but that is an instruction to a model, not a check in code.

When a task involves text from strangers, give the agent only the files and tools the task needs. If it proposes something you did not ask for, refuse and find out where the idea came from.

## Third-party skills, plugins, MCP servers and repositories

A skill or plugin can bring scripts, an MCP server is a program or service that gets your agent's requests, and a repository can carry its own `CLAUDE.md`, `.claude` settings, hooks and `.mcp.json`. Claude Code takes `CLAUDE.md` as instructions, so read all of these before you install the extension or trust the folder, and keep Claude Code updated.

- The skill guard asks before a skill's script runs, but not for plugin folders or for a script copied elsewhere first. If its own script crashes or times out, the command goes through ([limits](hook-schema.md#6-skill-guard-skill_guardpy-pretooluse)).
- `!` shell lines in a skill or command run without any guard check. Answer yes when the installer offers to turn them off; a project's `settings.local.json` can turn them on again ([skill settings](install-common.md#skill-settings)).
- The guard does not ask before a plugin is installed.

## Packages

A model can invent a package name that someone has registered, or misspell one into a malicious lookalike, and a new release of a real package can be poisoned. The guard does not check `npm install` or `pip install`. Before you approve an install, look the package up yourself: exact name, publisher and source repository.

With npm 11.10.0 or later you can also refuse releases younger than 7 days:

```powershell
npm config set min-release-age 7
```

npm then stops with an error if no version is old enough, and `npm audit fix` can be blocked from installing a fix that has just been published. To let one package through, use `min-release-age-exclude`.

## Model files

Model files in pickle-based formats can run code when they are loaded. Prefer safetensors files from publishers you know.

## Credentials

The guard does not check what an agent reads or sends to sites other than GitHub: `cat .env` passes without a question from it. Do not keep secrets in files agents can read, and give each token the narrowest scopes that work.

## Lost files

The guard asks before a recursive delete and refuses one that targets your home folder, a drive root or a `.git` folder. It does not ask about `git reset --hard`, deleting a single file, overwriting an ordinary file, or `git clean` and `find -delete` outside [the paths it protects](../common/hooks/github_guard/README.md#protected-paths).

Commit often, and keep a backup that commands on this computer cannot delete.

## Code you do not trust

Run it in a virtual machine or on another isolated computer. Claude Code's built-in sandbox works on macOS, Linux and WSL2 but not on native Windows, and it is not a security boundary either.

## Browser and computer-use tools

These tools act in the sessions you are logged in to, so a wrong click can send, buy or delete as you. The guard does not check them, nor MCP tools other than GitHub's. Log out of accounts the task does not need, or use a separate browser profile.

## Approving without reading

With `guard` you see more prompts, and a prompt you approve without reading protects nothing. Read the command itself: the explanation next to it comes from the agent, and the hook that requires it checks that it is present, not that it is true. That hook covers only Bash, PowerShell and Monitor calls, and after two refusals the prompt appears without an explanation. If you do not understand a command, refuse it and ask.

Some approvals are only instructions to the agents, with no hook behind them, such as the one before each commit. The [control gates](workflows.md#control-gates) table shows which is which.

## Where the guard itself stops

- It does not look inside script files, code in other programming languages, or `git` and `gh` aliases.
- It asks before recognized changes to agents, skills, commands, MCP server lists, `.claude` settings and the stack's own hooks. It does not see changes made by a script or another program, and it misses many bulk edits, less common commands and variable forms ([full list](../common/hooks/github_guard/README.md#known-limitations)).
- If it crashes or times out, file edits still go through. On Claude Code below 2.1.295 shell commands do too.
- If its script file goes missing, shell commands and file edits are all blocked until you edit `settings.json` by hand ([Rollback](install-common.md#12-rollback)).
- It does not control hooks you added yourself. One that logs prompts into any repository with a marker line can write them into a client's repository, so check the `hooks` section of `settings.json` before working on client code.
