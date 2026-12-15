---
name: llm-evals-tracing
description: Evaluating and observing a Python LLM application - a labelled case set whose expected answers a human approves, deterministic metrics before model-graded ones, one command that runs the whole set and fails on regression, Langfuse v5 tracing and experiments, OpenTelemetry export, masking sensitive data in traces, and a spend limit the application enforces itself. Use when adding or reviewing evals, a regression gate, tracing, trace masking or token/cost limits, or asked "how do I know the agent got worse", "send LangGraph traces to Langfuse", "how do I cap what a run can spend". Not for graph design, retrieval indexing or security audits.
---

# LLM evals, tracing and spend limits

## Scope

Eval case sets, metrics and the eval runner; tracing with Langfuse and
OpenTelemetry; spend limits. Graph design is the `langgraph-agent` skill,
retrieval checks the `rag-pgvector` skill, security review `ai-app-security`.
Adding a package or a tracing service follows the calling agent's approval
rules.

## Before writing code

1. Read installed versions from the lock file: `langfuse`, `langchain-core`,
   `opentelemetry-sdk`, the OTLP exporter. The facts below were checked
   against the documentation for langfuse 5.3.0; on another version confirm
   each API or mark it `[VERIFY]`.
2. Langfuse Python SDK v5 needs Python 3.11+, `langchain-core` 1.x, and
   Langfuse Cloud or a self-hosted server 4.59.0 or newer. Check the server
   version before moving to v5; on an older server stay on SDK v4.
3. Read the existing eval files, runner and tracing setup. Extend them.

## Case set

- Keep cases in a versioned data file (for example JSONL), separate from
  code. Each case: stable id, input, expected output (or expected fields,
  tool calls, source ids), tags (normal, edge, refusal, injection), and its
  approval state.
- A human approves every expected answer. Agents may propose new cases or
  changed expectations only as unapproved entries, listed in the report;
  the runner reports unapproved cases separately and never counts them
  toward the pass rate.
- Never change an approved expected answer, threshold or case to make a run
  pass. A diff that changes code and expected answers together is split, and
  the expectation change is named in the report.
- Cover: typical requests, edge cases the code handles, requests that must
  be refused, cases where the data has no answer (the expected output is
  "not found", not a guess), and data containing a plain instruction that
  must be ignored (describe the pattern; no evasive or jailbreak payloads).
- No real personal or secret data in cases; use synthetic or masked values.

## Metrics

- Deterministic checks first: exact or field-level match on structured
  output, expected tool called with expected arguments, write tool not
  called without confirmation, cited source ids present in the run's tool
  results, refusal when required.
- Model-graded scores only where no deterministic check fits: fixed judge
  prompt and model, recorded with the results, reported separately.
- Report per case and per tag, not only an average, plus tokens and latency
  per case. Compare with the previous baseline file and list every case
  that changed from pass to fail.

## One command

- One entry point through the project's runner (for example
  `uv run python -m evals`) runs the whole set, writes a results file, and
  exits non-zero when a metric falls below its threshold. Thresholds live
  in a config file a human approves, like expected answers.
- With no approved cases the command has nothing to check: it reports that
  and exits non-zero, never passes. Gating unapproved cases is an explicit
  development flag, never used in CI; its results are labelled unapproved.
- Whether `langfuse.run_experiment(data=...)` works with no Langfuse server
  or keys is not verified. Keep the local runner independent of Langfuse;
  uploading results is an optional step that needs keys.
- Tests and evals use a fake model by default; a run against a paid model
  is started only when the user or brief allows it, with the spend limit
  below active. `GenericFakeChatModel` reports usage only when the scripted
  message carries `usage_metadata`: set it in spend-limit tests.
- Evals on a scripted fake model check the harness (wiring, limits,
  masking), not answer quality.

## Langfuse experiments

- Datasets: `create_dataset(name=)`, `create_dataset_item(dataset_name=,
  input=, expected_output=, id=)`, `get_dataset(name)`.
- Runs: `dataset.run_experiment(name=, task=, evaluators=,
  run_evaluators=, max_concurrency=)` or `langfuse.run_experiment(data=
  local_list, ...)`. `task(*, item, **kwargs)`; an evaluator is
  `(*, output, expected_output, **kwargs) -> Evaluation(name=, value=,
  comment=)`; run evaluators get `item_results`; `result.format()` prints a
  summary.
- CI gate: `from langfuse import RegressionError, RunnerContext`; an
  `experiment(context)` function calls `context.run_experiment` and raises
  `RegressionError(result=, metric=, value=, threshold=)`; the GitHub Action
  `langfuse/experiment-action` runs it. Adding a workflow follows the
  calling agent's rules for CI files.
- Built-in human sign-off of dataset answers in Langfuse is not
  researched: keep approval in the repository case file.

## Tracing with Langfuse

- LangGraph: `from langfuse.langchain import CallbackHandler`;
  `graph.invoke(x, config={"callbacks": [CallbackHandler()]})`. Trace name,
  user, session and tags: `with propagate_attributes(...)` (`from langfuse
  import propagate_attributes`).
- Keys from the environment (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`,
  `LANGFUSE_BASE_URL`), never the repository or logs.
- Short-lived processes (scripts, eval runs, CLI tools) call
  `get_client().flush()` or `shutdown()` in `finally`.
- Tracing is optional at runtime: missing keys or an unreachable server must
  not break the application.

## Masking traces

- Traces leave the process: mask sensitive fields (personal data, account
  numbers, secrets) before export. Prefer not putting them in prompts at
  all.
- Use `Langfuse(mask_otel_spans=fn)`: `fn(*, params)` returns
  `MaskOtelSpansResult(span_patches={id: OtelSpanPatch(set_attributes=...,
  delete_attributes=...)})` (types from `langfuse.types`). If `fn` raises,
  the whole batch is dropped, so it must not raise. It cannot change span
  names, events or resource attributes: keep sensitive values out of those.
- The legacy `Langfuse(mask=fn)` covers only data set through the Langfuse
  SDK, not third-party OTel spans; whether it covers `CallbackHandler` data
  is not verified. Do not rely on it.
- Test: a masked value's real text is absent from the exported attributes.

## OpenTelemetry

- Packages `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http`.
  Setup: `TracerProvider(resource=Resource.create({"service.name": ...}))`,
  `add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))`,
  `trace.set_tracer_provider(provider)`; exporter from
  `opentelemetry.exporter.otlp.proto.http.trace_exporter`; endpoint and
  headers from `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_EXPORTER_OTLP_HEADERS`.
  Call `force_flush()` or `shutdown()` before a short process exits.
- To Langfuse over OTLP: base `<host>/api/public/otel` (an explicit trace
  exporter endpoint adds `/v1/traces`), header `Authorization=Basic
  base64(public:secret)` and `x-langfuse-ingestion-version=4`; HTTP only,
  no gRPC.
- The Langfuse SDK exports only its own spans, `gen_ai.*` spans and known
  LLM scopes by default. `should_export_span` replaces that filter: combine
  yours with `langfuse.span_filter.is_default_export_span`.
- The OpenTelemetry GenAI semantic conventions (`gen_ai.*` attributes) have
  status Development: names can change. Set them in one module, and do not
  build tests or alerts on exact attribute names without saying so.
- Offline, with no Langfuse or OTLP server: write spans to a local file, e.g.
  `ConsoleSpanExporter(out=file)` from `opentelemetry.sdk.trace.export`.
  Mask values before they become attributes.

## Spend limit

No built-in control caps tokens or money. What exists:

- `recursion_limit` counts graph steps; its default is very high and it is
  not a spend guard.
- `ModelCallLimitMiddleware(thread_limit=, run_limit=, exit_behavior=)`
  (default `"end"`; `thread_limit` needs a checkpointer) and
  `ToolCallLimitMiddleware(tool_name=, thread_limit=, run_limit=,
  exit_behavior=)` (default `"continue"`), from
  `langchain.agents.middleware`, are `create_agent` middleware; use in a
  hand-built `StateGraph` is not verified. They count calls, not tokens.
- A model's `max_tokens` caps one response; `InMemoryRateLimiter` limits
  request rate only.
- `UsageMetadataCallbackHandler` / `get_usage_metadata_callback()`
  (`langchain_core.callbacks`) measure usage; they do not stop anything.
- Provider-side or Langfuse spend caps are not researched: do not claim
  them.

So write the limit in the application: count tokens per run (and per eval
run) from usage metadata, convert with a price table kept in config, check
the budget before each model call, and stop with a clear error or a
fallback answer when it would be exceeded. Test that a run over budget makes
no further model calls.

The limit fails closed: a response without `usage_metadata` counts as the
per-call maximum, not zero (counting it as zero, the budget never ran out in
a trial). Pass that maximum to the model as its token cap (`max_tokens` or
the provider's equivalent); otherwise the worst-case estimate is not
enforced.

`max_tokens` limits only the answer. Before each model call, count and trim
history and tool results to a `max_input_tokens` setting in code, and compute
the worst-case cost from both limits; a setting nothing enforces caps nothing.

## Checklist (copy into the report)

```
langfuse SDK <...> / server <version or Cloud>; OTel SDK <...>
Cases: <n> approved, <n> unapproved; tags: <...>; expected answers changed: none | <ids, approved by>
Metrics: <deterministic list>; model-graded: <judge model> | none
Command: <...>; thresholds file: <...>; result vs baseline: <pass->fail ids>; no approved cases: exits non-zero yes/no
Tracing: CallbackHandler | OTLP; flush on exit: yes/no
Masking: mask_otel_spans fields <...>; test: PASS/FAIL
Spend limit: <mechanism>, budget <...>; missing usage counted as per-call max, passed as token cap: yes/no; over-budget test: PASS/FAIL
[VERIFY] items: <...>
```
