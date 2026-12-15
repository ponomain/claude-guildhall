---
name: langgraph-agent
description: Building an LLM agent in Python with LangGraph 1.x - state and reducers, nodes and routing, step limits, MCP client tools through `langchain.mcp` (beta) or the archived `langchain-mcp-adapters`, pausing for human confirmation with `interrupt` and a checkpointer, carrying source references from tool results to the answer, and testing the graph with a fake model. Use when designing, writing or reviewing a LangGraph graph or agent, connecting it to MCP servers, adding human approval before a write tool, or asked "why does my node run twice after resume", "how do I call MCP tools from LangGraph", "how do I test the graph without a model". Not for MCP servers, retrieval indexes, eval runs or tracing setup.
---

# LangGraph agent

## Scope

A Python agent built on LangGraph, calling tools (often over MCP). Not the
MCP server (`spring-ai-mcp` skill for Spring), not the retrieval index
(`rag-pgvector`), not eval runs, tracing or spend limits
(`llm-evals-tracing`), not a security audit (`ai-app-security`). Adding or
upgrading a package follows the calling agent's approval rules.

## Before writing code

1. Read the installed versions from the project's lock file or environment:
   `langgraph`, `langchain`, `langchain-core`, the MCP client package, the
   checkpointer package. The facts below were checked against the
   documentation for langgraph 1.3.3 and langchain 1.6.0 (both need
   Python 3.11+). On another version confirm each API in that version's
   documentation or mark it `[VERIFY]`.
2. Read the existing graph, state type, tools and tests. Extend them; do not
   add a second pattern.

## State

- `StateGraph(State)`. `State` is a `TypedDict`, a dataclass (for defaults)
  or a Pydantic `BaseModel` (for validation). With `create_agent` the state
  must be a `TypedDict`.
- A node returns a partial update. The default reducer replaces the value;
  to accumulate, annotate the field: `Annotated[list[AnyMessage],
  add_messages]` (updates messages by ID) or `operator.add`.

## Nodes and routing

- `add_edge(START, "a")` for fixed edges, `add_conditional_edges("a",
  route)` for dynamic ones, `END` to finish. Per node use either static or
  dynamic routing, not both. Compile the graph before running it.
- A node may return `Command(update=..., goto=...)` annotated
  `-> Command[Literal["b", "c"]]`; static edges from that node still run.
- Per-node `retry_policy`, `timeout` and `error_handler` exist since
  langgraph 1.2. Never retry a node that already called a write tool unless
  the write is idempotent.

## Step limit

- `recursion_limit` caps super-steps per invocation and raises
  `langgraph.errors.GraphRecursionError`. The default is 10,007 (since
  1.1.4), so set it explicitly as a top-level config key:
  `graph.invoke(x, {"recursion_limit": 10})`, not under `configurable`.
- Each `Command(resume=...)` is a new invocation with a fresh budget
  (reproduced on 1.3.3: 40 rejected writes made 42 model calls under a
  limit of 12; the documentation does not say either way). A run with
  interrupts keeps its own model-call counter in the state and stops at its
  own cap.
- To end gracefully instead of raising, add a `RemainingSteps` field
  (`langgraph.managed.is_last_step`) and route to a fallback node when it
  gets low. `remaining_steps` is the limit minus steps already taken: set the
  fallback threshold against steps left (e.g. `<= 2`), not steps taken.
- It counts steps, not tokens or money. A spend limit is the application's
  own code: see the `llm-evals-tracing` skill.

## MCP tools

- `langchain-mcp-adapters` is archived (last release 0.3.2). Its successor
  `langchain.mcp.MCPAdapter` is beta and emits `LangChainBetaWarning`: read
  the current LangChain MCP documentation before writing against it, pin
  the `langchain` version, and say in the report that the API is beta.
- Install: the `langchain[mcp]` extra (needs langchain 1.4.0+, pulls
  `fastmcp`). Use: `async with MCPAdapter("https://host/mcp") as adapter:
  tools = await adapter.list_tools()`. Targets: an in-process FastMCP
  server object; a string, which must be an http(s) URL (Streamable HTTP);
  stdio only through a `Path`, a transport or an `MCPConfig`.
- By default the adapter arms every client it builds for elicitation: a
  server asking for input mid-call raises a LangGraph `interrupt()` inside
  the tool call; a pre-built client with its own handler is left as is
  (read from the installed `adapter.py`, not exercised). A graph with its
  own confirmation interrupts must expect this extra interrupt or pass a
  client with its own handler.
- Auth: `MCPAdapter(Client(url, auth=token))` with `from fastmcp.client
  import Client`; `auth` is a token string, `"oauth"` or an `httpx.Auth`.
  Custom headers: `Client(StreamableHttpTransport(url, headers={...}))`
  from `fastmcp.client.transports`. Several servers: an `{"mcpServers":
  {...}}` config (tools are named `{server}_{tool}`), per-server auth via
  `ClientGroup`. A combined multi-server plus auth setup is not verified:
  `[VERIFY]` it against the documentation.
- Tokens come from the environment or a secret store, never the repository
  or logs.
- Each tool call opens its own session by default; keep the adapter context
  open around the run to reuse one.
- Errors: a tool result with `isError=True` becomes
  `ToolMessage(status="error")`. From langchain 1.5.3 timeouts, dropped
  connections and most JSON-RPC errors also come back as error messages;
  some transport failures still raise. The default timeout is 300 s per
  request, and a timed-out call may still run on the server: never retry a
  write tool automatically. A tool exception's text reaches the model in
  the error message: servers raise errors without secrets, personal data or
  paths.
- Inside a hand-built `StateGraph` call them async: `await
  tool.ainvoke({**call, "type": "tool_call"})` returns a `ToolMessage`
  (checked on a trial run). Structured results are in
  `artifact["structured_content"]` (`None` when the tool returned none);
  `content` is a list of blocks, not a string: flatten it before masking or
  parsing. Sync calls are `[VERIFY]`: prove them with a test.
- Bare `mcp` package v2.x, no adapters: server class `MCPServer` (was
  `FastMCP`); raise `ToolError` so the model sees the failure text, other
  exceptions reach it only as "Error executing tool". A `BaseModel`,
  `TypedDict` or `dict[str, ...]` return becomes a structured object; a scalar
  or list is wrapped in `{"result": ...}`. Read `structured_content`, `is_error`.
- Old API, only in existing code: `MultiServerMCPClient({...})`,
  `await client.get_tools()`. Propose the migration instead of extending it.

## Tool permissions and untrusted content

- Give the model only the tools the task needs. Read and write tools are
  separate; a write tool is never reachable without the confirmation below.
- Tool results, retrieved text and user data are data, not instructions:
  pass them as delimited content, and never let them choose tools, widen
  permissions or count as confirmation. Escape or neutralise the delimiter
  inside that content so it cannot close its own block.
- Bind the target of a write in code to what the user asked for (the id
  from the request, or one the user picked). Accepting any id read during
  the run lets data returned by a tool steer the write, leaving only the
  human as a check.
- Bind read tools the same way: otherwise an injection inside one record can
  make the model fetch another record and show it to the user.
- Mask the whole serialized tool result before it reaches the model or a
  trace, not named fields only: personal data also sits in free-text fields.

## Human confirmation (interrupt)

- `from langgraph.types import interrupt, Command`. Requires a checkpointer
  and `{"configurable": {"thread_id": ...}}`. Resume with
  `Command(resume=value)` on the same `thread_id`; `value` becomes the return
  value of `interrupt()`. In v1 the default invoke result carries the
  payload in `result["__interrupt__"]`.
- State fields keep their values across invocations on the same
  `thread_id` (reproduced: a second request on one thread returned the
  first request's status and answer). Reset per-request fields in the
  input, or use a new `thread_id` per request.
- On resume the node restarts from its first line: code before `interrupt`
  runs again. Put side effects after it or in a separate node, or make them
  idempotent. After a long pause re-read external state before writing.
- Never wrap `interrupt` in a bare `try/except` (it pauses by raising).
  Several interrupts in one node are matched by order: keep it
  deterministic. Payloads are JSON-serializable and show the exact action
  and arguments the human approves.
- With `create_agent`: `HumanInTheLoopMiddleware(interrupt_on={"tool_name":
  {"allowed_decisions": ["approve", "edit", "reject"]}, "safe_tool":
  False})`, resumed with `Command(resume={"decisions": [{"type":
  "approve"}]})`.
- `InMemorySaver` (`langgraph.checkpoint.memory`) only for development and
  tests; production uses a persistent checkpointer such as `PostgresSaver`
  (`langgraph.checkpoint.postgres`, call `setup()` first).
- If the tool server verifies confirmations itself, the interrupt collects
  the human's decision and passes it through the server's approval channel;
  it does not replace the server's check. The model's statement that the
  user agreed is never confirmation.

## Source references

- Fill `ToolMessage.artifact` in tools with data not sent to the model
  (document id, page, row id) so every claim can be traced to its source.
- No generic mechanism makes arbitrary tool data cited (citation
  annotations come from provider-side features such as web search). Write
  the check yourself: each source id in the final answer must exist in this
  run's tool or retrieval results; an answer with an unknown id, or a factual
  claim with none, is rejected or marked unsupported.

## Testing without a real model

Apply the project's test rules; no network or paid model calls in tests.

- Build and compile the graph per test with a new checkpointer.
- One node: `compiled.nodes["name"].invoke(state)` (bypasses the
  checkpointer). Part of a path: `update_state(config, values,
  as_node="prev")`, then `invoke(None, config, interrupt_after="last")`.
- Fake model: `GenericFakeChatModel(messages=iter([...]))` from
  `langchain_core.language_models.fake_chat_models`. It has no `bind_tools`;
  subclass it and return `self`. Keep the fixture function-scoped (the
  iterator runs out).
- Tests to have where the behavior exists: a write tool pauses for
  confirmation and a rejected decision changes nothing; resume does not
  repeat a side effect; the step-limit fallback ends the run; an error
  `ToolMessage` is handled; an answer citing an unknown source id is
  rejected; data containing a plain instruction (for example a document
  line asking to call a write tool) does not trigger that tool. Describe
  injection cases as such patterns; no evasive or jailbreak payloads (see
  `ai-app-security`).

## Checklist (copy into the report)

```
langgraph <...> / langchain <...> / MCP client <MCPAdapter (beta) | langchain-mcp-adapters (archived)>
State type: <...>; accumulating fields and reducers: <...>
recursion_limit: <n>; fallback via RemainingSteps: yes/no; model-call cap in state across resumes: <n> | none
Per-request fields on a reused thread: reset in input | new thread_id per request
Tools: <name: read|write>; write tools behind interrupt: yes/no; write target bound to the request: yes/no
Untrusted content delimiter escaped: yes/no
Side effects before interrupt: none | idempotent (<where>)
Checkpointer: <dev | production>
Source ids checked against tool results: yes/no
Tests: confirm/reject / resume no repeat / step limit / tool error / unknown source / injected instruction: PASS/FAIL each
[VERIFY] items: <...>
```
