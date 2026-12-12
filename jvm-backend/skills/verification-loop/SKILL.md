---
name: verification-loop
description: Fixed pre-report verification sequence for a JVM backend change (Maven or Gradle) - build, format/lint in check mode, tests and coverage, dependency scan if already configured, secrets scan of the diff, diff review - producing a PASS/FAIL/SKIPPED report with exact commands and evidence. Use before declaring any change done, before handing work back, when asked to "verify", "run the checks", "is this ready", "pre-PR check"; run by jvm-engineer before reporting and by jvm-qa-engineer when validating a change.
---

# Verification loop

## Scope

The last thing done before reporting a change as finished. `jvm-engineer`
runs it before every "done" report; `jvm-qa-engineer` runs it (or re-runs
it independently) when validating someone else's change. It does not
replace targeted testing during development; it is the final gate.

## Ground rules

- **Run phases in the order below. Stop at the first FAIL** and report,
  unless the user or brief says to continue through all phases.
- **Check mode only.** Never run a formatter or linter in fix/apply mode
  during verification. Auto-fixing changes the diff under review; report the
  violations instead and let the implementer fix them as a separate step.
- **Use the project's own tooling.** Prefer the wrapper (`./mvnw`,
  `./gradlew`; `mvnw.cmd`/`gradlew.bat` on Windows) and tasks already
  configured in the build. Do not add plugins, tasks or dependencies to make
  a phase runnable; mark it SKIPPED with the reason.
- **Nothing leaves the machine without approval.** Client code is
  confidential. Do not upload code, diffs or build output to external
  services. Any phase needing network (dependency vulnerability databases,
  remote caches you were not told to use) requires the user's explicit
  approval first; without it the phase is SKIPPED.
- **Evidence or it did not happen.** Each PASS cites a concrete line from
  the tool output (e.g. `BUILD SUCCESSFUL`, `Tests run: 412, Failures: 0`).
  Never report PASS from memory or from an earlier run before the last edit.
- **Do not write into the client repository** beyond the build's normal
  output directories (`target/`, `build/`). Redirect long logs to a scratch
  location outside the repository and read only the tail and failures.

## Phases

### 1. Build

- Maven: `./mvnw -B -DskipTests package` (tests run in phase 3; `verify`
  may bind lint/scan plugins that belong to later phases).
- Gradle: `./gradlew assemble` (or `./gradlew :module:assemble` for a
  single affected module, then the full build in phase 3).
- Evidence: `BUILD SUCCESS` / `BUILD SUCCESSFUL`, plus any compiler warnings
  newly introduced by the change.
- Stop rule: compilation error -> FAIL, stop.

### 2. Format / lint (check mode)

Use whatever is configured; examples:

| Tool | Check command |
|---|---|
| Spotless | `./gradlew spotlessCheck` / `./mvnw spotless:check` |
| Checkstyle | `./gradlew checkstyleMain` / `./mvnw checkstyle:check` |
| ktlint | `./gradlew ktlintCheck` (plugin-dependent task name) |
| detekt | `./gradlew detekt` |
| PMD / SpotBugs / Error Prone | the configured `check`-bound task or goal |

- Never `spotlessApply`, `ktlintFormat`, `detekt --auto-correct`, or IDE
  reformat during this phase.
- Evidence: task result line and violation count.
- Stop rule: any violation in files touched by the change -> FAIL. Violations
  only in untouched files -> PASS with a note (pre-existing).
- None configured -> SKIPPED ("no formatter/linter configured").

### 3. Tests and coverage

- Maven: `./mvnw -B verify`; Gradle: `./gradlew check` (or `test` +
  integration test task if separate).
- Testcontainers-based tests need a running container runtime; if absent,
  report those tests as SKIPPED with the reason, not as PASS.
- Coverage only if configured (JaCoCo, Kover): run its report/verification
  task and quote the threshold result. Do not add a coverage tool.
- Evidence: totals line (run / failed / errors / skipped) and, for coverage,
  the verification result.
- Stop rule: any failing or erroring test -> FAIL. A test newly
  `@Disabled`/`@Ignore`d by the change -> FAIL unless the brief allows it.
  Flaky test suspected -> rerun once in isolation, report both results; do
  not claim flakiness without the rerun.

### 4. Dependency scan (only if already configured)

- Run only a scanner already wired into the build (e.g. OWASP
  Dependency-Check, a configured `dependencyCheckAnalyze`, a Gradle/Maven
  audit plugin) and only after the user approves its network access.
- State a CVE only when the scanner output shows it; quote the identifier,
  artifact and version from that output. Do not infer vulnerabilities from
  memory.
- Evidence: scanner summary line.
- Stop rule: new finding at or above the project's configured fail
  threshold -> FAIL.
- Not configured, or no network approval -> SKIPPED with that reason.

### 5. Secrets scan of the diff

- Scope: the change only - `git diff <base>...HEAD` plus uncommitted
  changes (`git diff`, `git diff --cached`), and new untracked files.
- Use a configured local scanner (e.g. gitleaks with `--no-git`/staged
  mode) if present; otherwise grep the diff for: private key headers,
  `password=`, `secret`, `token`, `apikey`, connection strings with
  credentials, cloud key prefixes, `.env`/`*.pem`/`*.p12`/`*.jks` files.
- Evidence: scanner result or "N patterns searched, 0 hits" with the pattern
  list.
- Stop rule: any real credential -> FAIL; report file and line, never print
  the secret value itself (mask it).

### 6. Diff review

Read the full diff against the base and check:

- [ ] Unrelated changes (formatting churn, files outside the task).
- [ ] Leftover debug code: `println`, `System.out`, `printStackTrace`,
      temporary log levels, commented-out code.
- [ ] New `TODO`/`FIXME` without an owner or ticket reference.
- [ ] Scope creep: behaviour beyond what the task asked.
- [ ] Breaking contract changes: REST/OpenAPI (paths, fields, status codes,
      required-ness), DB schema (see `db-migrations` skill), message/event
      payloads and topics, configuration keys and defaults, public library
      API.
- [ ] Tests added or updated for the changed behaviour.

- Stop rule: a breaking contract change not stated in the task -> FAIL.
  Other items -> PASS with listed notes, or FAIL if the brief demands a
  clean diff.

## Report template

```
Verification: <change / branch / commit>
Base: <base ref>   Build tool: Maven|Gradle <wrapper version if known>
Stopped at first FAIL: yes|no (continued on request)

| # | Phase | Result | Command (or reason skipped) | Evidence |
|---|-------|--------|-----------------------------|----------|
| 1 | Build | PASS | ./gradlew assemble | BUILD SUCCESSFUL in 41s |
| 2 | Format/lint | PASS | ./gradlew spotlessCheck detekt | 0 violations |
| 3 | Tests/coverage | FAIL | ./gradlew check | Tests: 318 run, 1 failed (OrderServiceTest.refund) |
| 4 | Dependency scan | SKIPPED | no scanner configured | - |
| 5 | Secrets scan | NOT RUN | stopped after phase 3 | - |
| 6 | Diff review | NOT RUN | stopped after phase 3 | - |

Failures: <test/file:line and the key error line for each FAIL>
Notes: <pre-existing violations, flaky reruns, contract changes, [VERIFY] items>
Overall: PASS | FAIL | PASS WITH SKIPS (list skipped phases)
```

`Overall: PASS` requires every phase PASS. Any SKIPPED phase makes it
`PASS WITH SKIPS` - never round SKIPPED up to PASS.
