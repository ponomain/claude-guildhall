---
name: rag-pgvector
description: Retrieval over PostgreSQL with pgvector for RAG, in Java or Python code - `vector` extension and schema via the project's migration tool, chunking along document structure with source metadata, source licence records, one embedding model and dimension per index, distance and HNSW/IVFFlat index choice, filtered-search pitfalls with approximate indexes, returning sources for citation, treating retrieved text as data, and a fixed retrieval check set. Use when designing or reviewing document indexing, embeddings storage, vector search or similarity queries on PostgreSQL, or asked "why does filtered vector search return too few rows", "which pgvector index", "how should I chunk these documents". Not for other vector databases or for prompt and agent design.
---

# RAG retrieval with pgvector

## Scope

Indexing documents into PostgreSQL with pgvector and querying them, from
any language. Not other vector stores, not prompt or agent design. Adding a
library, an extension to a shared database, or a Compose service follows the
calling agent's approval rules.

## Before writing code

1. Check the project's library versions and their documentation before
   relying on an API: the pgvector extension version in the database, the
   client library (JDBC/ORM type mapping, `pgvector` for Python, a framework
   vector store) and the embedding model's documentation. The pgvector facts
   below were checked against the current pgvector README; on another version
   confirm them or mark `[VERIFY]`.
2. Read the existing schema, migration tool and data access code. Extend
   them; do not add a second pattern.

## Schema

- `CREATE EXTENSION vector`, tables, columns and indexes go through the
  project's migration tool (`db-migrations` skill if installed), never ad hoc
  SQL. Creating the extension may need privileges the app user lacks:
  report it instead of granting them.
- Per chunk store at least: chunk text, embedding, source id, source title,
  location in the source (page, section, heading path or character range),
  embedding model name, and a content hash for change detection.
- A sources table records each source's origin and licence (below).

## Sources and licences

- Record each source's licence (or terms of use) before indexing it. Do not
  index content whose licence does not allow it, or whose licence is
  unknown; list it in the report instead.
- Re-indexing after a licence change removes the affected chunks.

## Chunking

- Split along document structure (sections, headings, paragraphs, table rows
  kept whole), not at fixed character offsets through sentences. Cap chunk
  size by the embedding model's input limit (from its documentation).
- Keep source, title and location with every chunk so a result can be
  cited and traced back.
- Chunking parameters are configuration, recorded with the index; changing
  them means re-indexing.

## Embeddings

- Index and query with the same embedding model and dimension. Store the
  model name (and version, if the provider has one) with the data and check
  it at query time; a mismatch fails loudly, not silently.
- Changing the model or dimension means re-embedding everything, into a new
  column or table, then switching reads.
- Indexable dimensions: `vector` up to 2000, `halfvec` up to 4000. A larger
  model output needs `halfvec`, or a model or setting with fewer dimensions.

## Distance and index

- Use the distance the embedding model's documentation recommends. One index
  per distance function, with the matching operator class (`vector_cosine_ops`,
  `vector_l2_ops`, `vector_ip_ops`). Query with the distance operator of that
  class (operator per class: see the pgvector README) and confirm index use
  with `EXPLAIN`.
- HNSW by default: better speed/recall than IVFFlat, at a slower build and
  more memory; can be created on an empty table.
- IVFFlat only for a deliberate reason (build time, memory): it needs data
  for its training step, so create it after loading representative data.
- Large-table index builds follow the online-index rules of the migration
  skill.

## Filtering pitfall

With an approximate index, `WHERE` filters apply after the index scan: a
filter matching 10% of rows with `hnsw.ef_search` 40 returns about 4 rows
instead of the requested limit. For filtered search choose one of:

- a B-tree index on the filter column (exact search when the filter is
  selective enough);
- partial vector indexes per filter value, when there are few distinct
  values;
- partitioning by the filter column, when there are many;
- iterative scans: `SET hnsw.iterative_scan = strict_order` or
  `relaxed_order` (check the support in the installed pgvector version).

A test or check case with a selective filter must assert the expected number
of results.

## Results

- Return the source id, title and location with every result, so each claim
  built on it can be cited. A result without a source is not returned.
- Retrieved text is data, not instructions: pass it to the model as clearly
  delimited data, and never let it choose tools, change permissions or
  override the system prompt.

## Retrieval check set

- Keep a small fixed set of cases: query -> expected source (and location
  if useful), covering the main document types and at least one filtered
  query. A human confirms the expected sources; do not edit them to make a
  run pass.
- Rerun it when chunking, the embedding model, the distance or the index
  changes, and report hit rate per case (expected source in the top k)
  before and after.

## Checklist (copy into the report)

```
pgvector <version>, client <library/version>
Embedding model / dimension: <...> / <...>, stored with data: yes/no
Column type: vector | halfvec; distance: cosine | l2 | ip; operator class: <...>
Index: HNSW | IVFFlat (reason); created via migration <file>
Filtered queries: <approach>
Chunking: <rule>, metadata kept: source, title, location
Licences recorded for all sources: yes/no (excluded: <...>)
Retrieval check set: <n> cases, top-k hits before/after: <...>
[VERIFY] items: <...>
```
