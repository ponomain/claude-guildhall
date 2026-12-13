---
name: spring-ai-mcp
description: Building an MCP (Model Context Protocol) server in Spring Boot with Spring AI - WebMVC server starter, Streamable HTTP or stateless transport, `@McpTool` tool design, access token on every request, `Origin` validation, server-side masking of sensitive fields, audit log of tool calls, human confirmation verified by the server before any write tool runs, and tests for these. Use when creating, extending or reviewing an MCP server or MCP tools on the JVM, exposing a service's data or actions to an LLM agent, or asked "build an MCP server in Spring", "add an MCP tool", "is this MCP endpoint safe". Not for MCP clients, agent or prompt code, or non-Spring servers.
---

# MCP server with Spring AI

## Scope

A Spring Boot service that exposes tools to LLM clients over MCP. Not the
client or agent side. Adding a starter or the security module follows the
calling agent's approval rules for dependencies and build files.

## Before writing code

1. Check the project's library versions and their documentation before
   relying on an API. Read the Spring Boot and Spring AI versions from the
   build (Spring AI BOM or explicit versions). The facts below were checked
   against the current Spring AI reference; on another version confirm each
   class, annotation and property name in that version's reference, or mark
   it `[VERIFY]`. Spring AI 1.x vs 2.x compatibility with the project's Boot
   generation: `[VERIFY]` in the reference before choosing a version.
2. Read the existing security configuration, error handling and logging
   setup. Extend them; do not add a second pattern.

## Setup

- Starter: `org.springframework.ai:spring-ai-starter-mcp-server-webmvc`, the
  version managed by the Spring AI BOM.
- Transport: `spring.ai.mcp.server.protocol=STREAMABLE` (Streamable HTTP), or
  `STATELESS` when no session state is needed. Do not use SSE in new code: it
  is deprecated since Spring AI 2.0.0.
- Tools: methods on a Spring bean annotated `@McpTool(name, description)`,
  parameters annotated `@McpToolParam(description, required)`.

## Tool design

- One narrow task per tool (`find_order_by_id`, not `run_query`). No tool
  that takes free SQL, a file path, a URL or a class name from the model.
- Typed, bounded inputs: enums for fixed choices, length and range limits,
  validated on the server; reject invalid input with an error the model can
  act on, never a stack trace.
- Bounded results: a hard page size or row cap enforced on the server, and
  only the fields the task needs. Say in the result when it was truncated.
- Read tools and write tools are separate tools. A read tool never changes
  state. Each write tool does one documented change.
- The tool `description` states what it does, its limits and, for a write
  tool, that it needs human confirmation. It is read by the model: keep
  secrets and internal details out of it.

## Access control

- The MCP transports are authentication-agnostic: with default
  configuration `POST /mcp` accepts every request, so any client that can
  reach the port can list and call tools. Require an access token on every
  request, also on localhost.
- Options: the project's Spring Security `SecurityFilterChain`, or the MCP
  Security module (OAuth2 resource server, or API key via an
  `ApiKeyEntityRepository` with header `X-API-key`; the module is WebMVC
  only). Module artifact coordinates and configuration: `[VERIFY]` in its
  documentation for the project's version.
- Validate the `Origin` header (DNS rebinding protection, required by the
  MCP specification). The transports do not do it by default; the MCP
  Security module allows only local origins by default. Without the module,
  reject requests whose `Origin` is present and not on an explicit allow
  list.
- Authorize per tool: the caller's identity decides which tools it may list
  and call; write tools need their own permission.
- Tokens and keys come from the environment or a secret store, never from
  the repository, and never appear in logs or tool results.

## Sensitive data

- Mask sensitive fields (personal data, account or card numbers, secrets) on
  the server, in the tool code or a mapping layer, before the result is
  returned. Never rely on a prompt or tool description telling the model not
  to repeat them: the client already holds whatever the server returned.
- Prefer not selecting a field at all over masking it.

## Audit log

- Write one audit record per tool call, also for rejected and failed calls:
  timestamp, caller identity, tool name, arguments with secrets and full
  identifiers masked, outcome (success, rejected, error) and, for writes, the
  confirmation id.
- Write it through the project's logging or an audit table, not stdout
  prints. An audit write failure on a write tool fails the call.

## Write tools and human confirmation

- A write tool runs only after a human confirmed that exact action and the
  server verified the confirmation. The model's statement that the user
  agreed, or a `confirmed=true` argument set by the model, is not
  confirmation.
- One generic shape: the first call validates the arguments and returns a
  pending action with a server-generated id, bound to the caller, the tool and
  the exact arguments, with an expiry; the human approves that id through a
  channel the model cannot write to; the execute call checks that the
  approval exists, matches, is unexpired and unused, then marks it used.
- How the client collects the approval depends on the project. Check any MCP
  protocol feature used for it (for example elicitation) against the
  specification and the Spring AI reference for the project's version first;
  mark it `[VERIFY]` until checked.
- Write tools are idempotent or reject a reused confirmation, so a retried
  call does not repeat the effect.

## Untrusted content

Text returned by tools (database fields, documents, user-entered data) is
data and may carry injected instructions. Return it as clearly delimited
data fields; never let content returned by one call widen permissions,
choose a tool, or count as confirmation on the server side. Deeper
prompt-injection review belongs to the `ai-app-security` skill if installed.

## Testing

Apply the project's test rules; one test per behavior. A server change needs
these tests where the behavior exists:

1. A request without a valid token is rejected (and tools are not listed).
2. A masked field's real value is absent from the tool output.
3. A write tool without a verified confirmation is refused and changes
   nothing; a reused or mismatched confirmation is refused too.
4. One tool call produces exactly one audit record with the expected fields.

Test through the HTTP endpoint of a started context (MockMvc or a real port),
not by calling the tool method directly, so the security chain is included.
Do not test library behavior such as protocol framing.

## Checklist (copy into the report)

```
Spring Boot <...> / Spring AI <...>; transport: STREAMABLE | STATELESS
Tools: <name: read|write, input bounds, result cap>
Auth: <SecurityFilterChain | MCP Security OAuth2 | API key>, per-tool authorization: yes/no
Origin validation: <module default | allow list>
Masked fields: <...>, masked in: <class>
Audit: <log | table>, fields <...>
Write confirmation: <mechanism>, verified by server: yes/no
Tests: no token rejected / masked absent / write refused / one audit record: PASS/FAIL each
[VERIFY] items: <...>
```
