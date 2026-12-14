# Plugins

Plugins are optional: the stack works without them. Installing any plugin or external skill is a separate, explicit decision. Plugins run with broad reach, so read what one does before enabling it.

Install form: `/plugin install <name>@claude-plugins-official`.

## Used by this stack

| Plugin | What it gives | Note |
|---|---|---|
| context7 | Up-to-date library documentation lookup through a hosted MCP server (https://mcp.context7.com/mcp, by Upstash) | Your queries go to that service. In commercial mode never put client code or secrets into them. |
| jdtls-lsp | Java code intelligence (Eclipse JDT.LS) | Declares only the `jdtls` command. See the LSP note below. |
| kotlin-lsp | Kotlin code intelligence | Declares only `kotlin-lsp --stdio`. See the LSP note below. |
| pyright-lsp | Python type checking and code intelligence (Pyright) | Declares only `pyright-langserver --stdio`. See the LSP note below. |
| plugin-dev | Skills for building Claude Code plugins: agents, commands, hooks, MCP integrations | Only if you build plugins. Skip otherwise. |
| agent-sdk-dev | Development kit for the Claude Agent SDK | Only if you build Agent SDK apps. Skip otherwise. |
| superpowers | Skills that set the process for implementation work | Optional; nothing shipped requires it. When present, it sets the process and the stack's agents still do the work. Id: `superpowers@claude-plugins-official`. |

LSP note: the plugin does not ship the language server. Install the server program separately and put it on `PATH`, or the plugin does nothing.

## Used for documentation

The maintainer writes and reviews documentation with [humanize-writing](https://github.com/Traction-AI-Labs/skills) by Traction Studio (MIT). No shipped file depends on it. It comes from its own marketplace:

```text
/plugin marketplace add Traction-AI-Labs/skills
/plugin install humanize-writing@traction
```

## External skills referenced by shipped skills

These skills are not shipped in this repository; a shipped file mentions each as optional. Their availability and source are not verified: check before relying on one.

| Skill | Referenced by | Note |
|---|---|---|
| frontend-design | ai-designer | External, optional. |
| engineering:documentation | local-ai-app-repo-maintainer (agent) | External, optional. General technical-writing craft. |

## Considered, not recommended

- grill-me: overlaps `superpowers:brainstorming`.
- ralph-loop: autonomous iterations conflict with the announce-before-launch rule in `common/DELEGATION.md`.
- commit-commands: commits belong to `git-repo-maintainer` (JVM stack) or `local-ai-app-repo-maintainer` (local-ai stack), each only with the user's approval of that specific commit; pushes need explicit approval.
- github MCP: writes to GitHub. The stack keeps GitHub read-only by default and guards it with `github_guard`.
- greptile: sends code to a third party.
- remember: duplicates built-in memory.
- hookify: hooks in this stack are written and tested by hand.
