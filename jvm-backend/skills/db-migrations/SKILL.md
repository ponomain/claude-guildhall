---
name: db-migrations
description: Safe relational schema changes on JVM backends with Flyway or Liquibase - expand/migrate/contract, additive-first columns, batched backfills, concurrent index builds, lock and statement timeouts, multi-release renames and drops, rollback strategy, and testing on production-sized data. Use when writing or reviewing a migration, adding/renaming/dropping a column or table, adding an index to a large table, resolving Flyway version conflicts between branches, editing Liquibase changesets, or asked "is this migration safe to deploy", "zero-downtime schema change", "how do I roll this back".
---

# Safe database migrations (Flyway / Liquibase)

## Scope

Schema and data changes shipped as versioned migrations in a JVM service.
Not about ORM mapping design or query tuning (hand query performance to the
performance role). Write nothing into the client repository unless the user
explicitly asks; propose migration files in the report otherwise. Client
schemas and data are confidential: never paste them into external services.

## Non-negotiable rules

1. **Never edit an applied migration.** Once a versioned migration has run in
   any shared environment, its file is frozen. Fix mistakes with a new
   migration. Editing it breaks checksums (Flyway `validate`, Liquibase
   `MD5SUM`) and leaves environments divergent.
2. **Expand -> migrate -> contract.** Every incompatible change is split:
   - *Expand*: add new structures; old code keeps working.
   - *Migrate*: deploy code that writes both / reads new; backfill data.
   - *Contract*: remove old structures only after no running version uses them.
3. **Additive first.** New columns are nullable or have a constant default.
   Add `NOT NULL` only after the backfill, ideally via a validated `CHECK`
   constraint first (PostgreSQL: `ADD CONSTRAINT ... NOT VALID`, then
   `VALIDATE CONSTRAINT`), then `SET NOT NULL`.
4. **Backfill in bounded batches, outside the DDL transaction.** Never
   `UPDATE` millions of rows in one statement inside the schema migration.
   Use batches (e.g. 1,000-10,000 rows keyed by primary key range), commit
   per batch, make the job resumable and idempotent, and run it as a separate
   migration, a Java-based migration with its own transactions, or an
   application job.
5. **Index large tables online.** PostgreSQL: `CREATE INDEX CONCURRENTLY` in
   a migration that is *not* wrapped in a transaction (see Flyway/Liquibase
   specifics). MySQL/InnoDB: `ALGORITHM=INPLACE, LOCK=NONE`. Other engines:
   use the documented online option or mark the change as needing a
   maintenance window. A failed concurrent build leaves an `INVALID` index:
   drop it and retry.
6. **Set lock and statement timeouts** on DDL against hot tables, so a
   blocked `ALTER` fails fast instead of queueing every query behind it.
   PostgreSQL example: `SET lock_timeout = '5s'; SET statement_timeout = '15min';`
   (statement timeout must not apply to the concurrent index build if it is
   expected to run long - set it explicitly per migration).
7. **Renames are add-copy-switch-drop across releases**, never `RENAME COLUMN`
   while old code runs: add new column -> dual-write + backfill -> switch
   reads -> stop writing old -> drop old a release later.
8. **Destructive changes go last, and a release later.** `DROP COLUMN`,
   `DROP TABLE`, narrowing a type, or tightening a constraint ship only after
   the release that stopped using the object is fully deployed and the
   rollback window for it has closed.
9. **State the rollback strategy per change** before it merges (see below).

## Rollback strategy

Pick one per change and write it in the checklist:

| Strategy | Use when | Notes |
|---|---|---|
| Forward fix | Default for additive changes | Ship a new migration that corrects the state. Old app version still runs against the expanded schema. |
| Undo script | Change is reversible without data loss | Flyway: `U<version>__...sql` (Teams/Enterprise feature [VERIFY edition]); Liquibase: `<rollback>` block. Test it like the forward script. |
| Restore from backup | Destructive change went wrong | Confirm a backup/PITR point exists *before* the deploy; state expected restore time. |

A drop cannot be undone by a script: the data is gone. That is why drops
wait a release.

## Testing

- Run every migration from an empty database and from the current
  production version up, in CI, using Testcontainers with the same engine
  and major version as production (not H2 or another substitute).
- For changes on large tables, rehearse on a production-sized **anonymized**
  copy and record: duration, locks taken (PostgreSQL `pg_locks`), replication
  lag, and table/index size growth. Never copy real personal data to a dev
  machine.
- Run the old application version's tests against the expanded schema to
  prove backward compatibility.
- Test the undo script if one is declared.

## Branch version-number conflicts

Two branches both adding `V42__...` collide on merge.

- Prefer timestamp-based versions (`V20261210143000__add_x.sql`) or a team
  convention that reserves numbers.
- On conflict, renumber the **unmerged** migration, never the one already
  applied anywhere shared.
- Check ordering semantics: if the renumbered migration lands below one
  already applied, it needs `outOfOrder` (Flyway) or it will be rejected.

## Flyway specifics

- **Versioned** `V<n>__desc.sql`: runs once, checksum-verified. **Repeatable**
  `R__desc.sql`: re-runs when its checksum changes, after all versioned ones;
  use only for idempotent objects (views, functions, grants).
- **Java migrations** (`BaseJavaMigration`) for batched backfills needing
  loops and per-batch commits.
- **Non-transactional statements** (`CREATE INDEX CONCURRENTLY`): put the
  statement alone in its own migration; on recent Flyway versions add a
  script config `executeInTransaction=false` [VERIFY behaviour for the
  project's Flyway version]. Do not mix it with transactional statements.
- `baselineOnMigrate`: only for adopting Flyway on an existing schema. Never
  enable it as a fix for a "non-empty schema" error on a database that should
  already be managed - investigate instead.
- `outOfOrder=true`: allows applying lower versions late. Enable only
  deliberately, per environment, and document why.
- `validateOnMigrate` stays on. `repair` only after understanding the
  checksum mismatch; it rewrites history.
- Spring Boot: properties under `spring.flyway.*`; confirm which datasource
  and schema the migration targets.

## Liquibase specifics

- Changeset identity is `id` + `author` + file path. Never change any of the
  three after apply; never reuse an id.
- One logical change per changeset; keep DDL and large data changes in
  separate changesets.
- `runInTransaction="false"` for `CREATE INDEX CONCURRENTLY`.
- **Preconditions** (`tableExists`, `columnExists`, `sqlCheck`) with an
  explicit `onFail` (`HALT`, `MARK_RAN`, `CONTINUE`) - choose deliberately;
  `MARK_RAN` hides drift.
- **Rollback**: auto-rollback exists only for some change types; write an
  explicit `<rollback>` for raw SQL. Place `tagDatabase` at each release
  boundary so `rollback <tag>` has a target.
- `runOnChange` / `runAlways` only for idempotent objects.
- Do not use `clearCheckSums` or `validCheckSum` to silence a modified
  changeset without stating why in the report.

## Per-change checklist (copy into the report)

```
Migration: <file name / changeset id>
Phase: expand | migrate | contract
Release order: ships in release N; depends on <code change> in release <N or N-1>;
               cleanup (drop/contract) planned for release <N+1>
Statement(s): <ADD COLUMN ... / CREATE INDEX CONCURRENTLY ... / batched UPDATE ...>
Lock risk: none | brief ACCESS EXCLUSIVE | long lock - <table, est. rows, est. duration>
Timeouts set: lock_timeout=<..> statement_timeout=<..> | n/a
Transactional: yes | no (reason)
Backfill: n/a | batched, size <n>, resumable: yes/no, runs as <migration|job>
Compatibility:
  REST/OpenAPI contract changed: yes/no (details)
  DB schema compatible with previous app version: yes/no
  Messages/events (payload or topic) changed: yes/no
  Config keys added/renamed/removed: yes/no
Rollback: forward fix | undo script <file> | restore from backup (PITR point confirmed: yes/no)
Tested: Testcontainers <engine version> up from empty: PASS/FAIL;
        up from current prod version: PASS/FAIL;
        prod-sized anonymized rehearsal: duration <..> / not done (reason)
Open questions / [VERIFY] items: <...>
```

Report any item that is "unknown" as unknown; do not guess table sizes,
engine versions or lock behaviour - mark `[VERIFY]` and say how to check.
