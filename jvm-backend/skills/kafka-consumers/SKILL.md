---
name: kafka-consumers
description: Reliable Kafka consumers on the JVM with Spring for Apache Kafka or the plain Kafka client - offset commits and AckMode, at-least-once delivery, idempotent consumers deduplicated by event id or business key, bounded retries, dead-letter topics, poison records and deserialization failures, message keys and ordering, and Testcontainers tests for redelivery and poison records. Use when writing or reviewing a `@KafkaListener` or consumer loop, configuring an error handler or dead-letter topic, choosing a message key, or asked "can this message be processed twice", "how do I retry or skip a bad message", "is this consumer idempotent". Not for broker operations, Kafka Streams or Kafka Connect.
---

# Kafka consumers (Spring for Apache Kafka / plain client)

## Scope

Code that consumes Kafka records in a JVM service and applies an effect
(database write, external call, produced record). Not broker setup, topic
administration in shared environments, Kafka Streams or Kafka Connect. Adding
a Kafka dependency, a broker, or a Compose service follows the calling
agent's approval rules for dependencies and build files.

## Before writing code

1. Read the versions in use: `spring-kafka` (usually managed by the Spring
   Boot BOM) and `kafka-clients`, from the build's dependency tree. Use the
   reference documentation of that version for every class, constructor,
   property name and default you rely on. The defaults below were checked
   against the current Spring for Apache Kafka reference; on another version
   confirm them or mark `[VERIFY]`.
2. Read the existing consumer setup before adding to it: `spring.kafka.*`
   properties, container factory beans, the error handler, existing
   listeners, topic and group-id naming. Extend it; do not add a second
   pattern next to it.

## Delivery semantics

- Design for at-least-once: any record can be delivered again (rebalance,
  crash between the effect and the offset commit, retry). Every consumer
  whose effect is not naturally idempotent needs deduplication (next section).
- Spring for Apache Kafka: the container sets `enable.auto.commit` to `false`
  unless it is set explicitly; do not set it to `true`. Default `AckMode` is
  `BATCH`; `RECORD` commits after each processed record; `MANUAL` and
  `MANUAL_IMMEDIATE` leave acknowledging to the listener. Keep the project's
  current mode unless the task needs another, and state why in the report.
  With a manual mode, every code path either acknowledges or deliberately
  leaves the record for redelivery.
- Plain client: disable auto-commit and commit offsets only after the
  record's effect is durable.
- Kafka transactions give exactly-once only for the Kafka read-process-write
  sequence; reading and processing stay at-least-once. A database write or
  external call inside the listener still needs an idempotent consumer. Never
  present Kafka transactions as deduplication of such effects.

## Idempotent consumer

- Deduplicate by a stable event id carried in the record (set once by the
  producer, unchanged on resend) or by a business key that identifies the
  effect. Not by offset or timestamp: a producer resend can store the same
  event at a different offset.
- Enforce it with a database unique constraint (a processed-events table
  keyed by event id, or a unique key on the effect's business key), written
  in the same database transaction as the effect. A check-then-insert without
  the constraint is a race between concurrent deliveries.
- A unique-constraint violation on that key means "already processed":
  commit the offset and skip, do not retry and do not send it to the
  dead-letter topic. Do not catch it inside the transactional method: the
  transaction is left rollback-only (in PostgreSQL it is aborted), so the
  redelivery can fail and go to retries or the dead-letter topic. Either catch
  it outside the transactional method, after the rollback, or insert the
  dedup row with insert-if-absent (PostgreSQL `ON CONFLICT DO NOTHING`) and
  skip the effect when no row was inserted. Only a violation of the dedup
  constraint counts; any other violation is a real error.
- The table or constraint is a schema change through the project's migration
  tool (`db-migrations` skill). State how long dedup rows are kept; it must
  exceed the longest redelivery or replay window.
- An external call that cannot join the database transaction: pass the event
  id as the target's idempotency key if it supports one; otherwise report the
  duplicate-effect risk instead of hiding it.

## Keys and ordering

- Kafka orders records only within a partition. Key records by the entity
  whose events must be applied in order (for example the aggregate id).
  Records with different keys have no order relative to each other; do not
  write consumer logic that assumes one.
- Changing the key of an existing topic, or the partition count of a keyed
  topic, moves keys to other partitions: report it as a breaking change.
- Retrying in place holds back later records of the partition, which keeps
  order. Moving a record to another topic for retry or dead-lettering gives
  up its order relative to later records with the same key; say so when
  ordering matters to the effect.

## Errors, retries, dead-letter topic

- Spring for Apache Kafka: configure `DefaultErrorHandler` with a `BackOff`
  (`FixedBackOff`, `ExponentialBackOffWithMaxRetries`) and a recoverer.
  Retries are always bounded.
- Retry only transient failures (timeouts, unavailable dependency). Register
  permanent failures (validation, unknown event type, business-rule
  rejection) with `addNotRetryableExceptions`. Some exceptions are already
  fatal by default and skip retries; read that list for the project's version.
- `DeadLetterPublishingRecoverer` publishes by default to the original
  topic's dead-letter topic on the same partition, so the dead-letter topic
  needs at least as many partitions as the original; a destination resolver
  overrides topic and partition. The default suffix (`-dlt` in the current
  reference) is version-dependent: read it for the project's version, or set
  the destination explicitly, and name the dead-letter topic in the report.
- Wrap the real deserializer in `ErrorHandlingDeserializer` so a record that
  cannot be deserialized goes to the error handler instead of stalling the
  consumer.
- Do not catch, log and swallow exceptions inside the listener: the offset is
  committed and the record is lost without a trace. Let the error handler
  decide.
- State who reads the dead-letter topic and how records are replayed; a
  replay goes through the same idempotent path.
- Plain client: there is no container error handler. Bounded retries,
  publishing to a dead-letter topic and skipping undeserializable records are
  the consumer loop's own code, and each needs the tests below.

## Testing

Apply the project's test rules; one test per behavior. A consumer change
needs these two tests:

1. Redelivering the same event (same event id) produces exactly one effect:
   send it twice, assert one row or one outgoing call.
2. A poison record (undeserializable, or failing with a non-retryable error)
   reaches the dead-letter topic, and a later record on the same partition is
   still processed.

Run them against a real broker and the project's real database engine through
Testcontainers; adding Testcontainers follows the project's existing approval
rules for test dependencies. Wait for asynchronous results with bounded
polling (Awaitility if present), never `Thread.sleep`. Do not test library
behavior such as back-off timing.

## Checklist (copy into the report)

```
Listener / topic / group id: <...>
AckMode (or plain-client commit point) and why: <...>
Dedup key and constraint: <event id | business key>, <table.constraint>, same transaction as effect: yes/no
Retries: back-off <...>, not-retryable exceptions <...>
Dead-letter topic: <name>, partitions >= original: yes/no/[VERIFY], replay owner: <...>
Deserialization: ErrorHandlingDeserializer on <key/value> | n/a (reason)
Ordering: key = <...>; order-sensitive effect: yes/no
Tests: redelivery -> one effect PASS/FAIL; poison record -> DLT, next record processed PASS/FAIL
Library versions read: spring-kafka <...>, kafka-clients <...>
[VERIFY] items: <...>
```
