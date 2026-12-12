---
name: inherit-legacy-style
description: Learn the real, enforced conventions of an inherited or legacy Java/Kotlin JVM codebase (naming, layering, error handling, logging, DI, nullability, tests, formatting, commit style) by counting occurrences across modules, record them as a short style-rules file, and follow them in every change. Use before the first change to a foreign, legacy or client codebase, and on requests like "match the existing style", "make it look like the rest of the code", "what are this project's conventions", "learn the codebase style", "don't break their conventions".
---

# Inherit the style of a legacy codebase

## Scope

Before you write or change code in a codebase you did not author, find out
how it is actually written, so new code is indistinguishable from the old.
This skill covers detection, recording and applying conventions. It does not
cover mapping the architecture (use `codebase-onboarding`) or deciding a new
architecture (use `adr-hexagonal`).

## Hard rules

- Client code is confidential. Do not send code, file names or snippets to
  any external service, paste site or web search. Analyse locally only.
- Output goes to the chat or to `<DATA_DIR>\style\<project>.md`. Write
  nothing into the client repository (no `.editorconfig`, no rules file, no
  lint config) unless the user explicitly asks for it.
- Evidence beats documentation. A `CONTRIBUTING.md` that says one thing
  while 90% of the code does another describes a wish, not the convention.
  Record both and follow the code, unless the user decides otherwise.
- Never "fix" old style in passing. Report deviations as pre-existing
  problems instead of rewriting them.

## Procedure

### 1. Build a representative sample

1. List modules from the build: `settings.gradle(.kts)` `include(...)` or
   the `<modules>` block of the root `pom.xml`.
2. From each module, pick 5-10 production files and 2-5 test files. Mix
   ages: take files from old and recent commits (`git log --format=%ad
   --date=short -- <path>` shows age). Do not sample only the newest code;
   it may reflect one person's preferences, not the team's.
3. Include each layer that exists: controllers/handlers, services,
   repositories/DAOs, domain/model, configuration, mappers, jobs/listeners.
4. Skip generated code (`build/`, `target/`, `generated-sources`, OpenAPI,
   jOOQ, protobuf, MapStruct output).

### 2. Measure each dimension

Count occurrences per pattern with Grep across the sample (or the whole
source tree when cheap). Write the counts down; do not estimate by feel.

| Dimension | What to count |
|---|---|
| Naming | Class suffixes (`*Service`/`*ServiceImpl`, `*Repository`/`*Dao`), interface prefixes (`I*`), test names (`should...`, backticked Kotlin names, `methodName_condition_result`), constant style, package naming |
| Package/layer structure | Package-by-layer (`controller/`, `service/`) vs package-by-feature (`order/`, `billing/`); where DTOs and mappers live |
| Error handling | Custom exception hierarchy vs standard exceptions; checked vs unchecked; `@ControllerAdvice` vs per-controller handling; Kotlin `Result`/sealed classes vs throwing; `Optional` returns vs nulls |
| Logging | Logger type (SLF4J, kotlin-logging, Log4j2); declaration style (`LoggerFactory.getLogger`, Lombok `@Slf4j`, companion object); placeholders vs string concatenation; structured fields/MDC; log levels used for business errors |
| DI style | Constructor injection vs field `@Autowired` vs setter; Lombok `@RequiredArgsConstructor`; `@Component` scanning vs `@Bean` config classes; Guice/Dagger/Micronaut annotations if not Spring |
| Nullability and Kotlin idioms | `@Nullable`/`@NonNull` annotations (which package); Kotlin `!!` frequency, `?.let`, `requireNotNull`; data classes vs regular classes; extension functions; `object` vs companion; coroutines vs blocking |
| Immutability and models | Records, Lombok `@Value`/`@Data`/`@Builder`, Kotlin `val` vs `var`, defensive copies |
| Test style | JUnit 4 vs 5, Kotest, Spock; AssertJ vs Hamcrest vs JUnit asserts; Mockito vs MockK vs hand fakes; Testcontainers vs H2/in-memory; given/when/then comments; test data builders |
| Formatting and lint actually enforced | Spotless, ktlint, detekt, Checkstyle, PMD, ErrorProne, `.editorconfig`; check whether the build fails on violations (plugin bound to `check`/`verify`, CI runs it) or the config is dead |
| Commit/PR conventions | `git log --oneline -200`: Conventional Commits, ticket prefixes (`ABC-123:`), tense, length; branch naming from `git branch -r`; PR templates under `.github/` or similar |

### 3. Classify with thresholds

For each pattern, compute share = occurrences / all comparable cases.

| Share | Status | Action |
|---|---|---|
| >= 70% | Convention | Follow it in all new and changed code |
| 30-70% | Contested | Ask the user (see below); do not pick silently |
| < 30% | Noise | Ignore; do not imitate, do not remove |

If a pattern has fewer than 5 comparable cases, mark it "insufficient data"
and follow the nearest file's style.

Contested items: ask the user ONE question at a time. Give the options with
their counts and your recommendation, then wait for the answer before the
next question. Example:

> Field vs constructor injection is split: constructor 41 of 92 classes
> (45%), field `@Autowired` 51 (55%). Newer files lean constructor (18 of
> 22 since 2023). Which should new code use? (a) constructor, (b) field,
> (c) match the file being edited. I suggest (c).

### 4. Record the rules file

Save to `<DATA_DIR>\style\<project>.md` (or show it in the chat if the user
prefers). Keep it under one screen; it is a working checklist, not a report.

```markdown
# Style rules: <project>
Sampled: <N> files across <M> modules, <date>. Commit range: <oldest>..<newest>.

## Conventions (>= 70%) - follow
- <dimension>: <rule> (<count>/<total>, <share>%). Evidence: <path:line>, <path:line>

## Decided by user (was contested)
- <dimension>: <rule>. Options were: <a> <n>, <b> <n>. Decided <date>.

## Enforced tooling
- <tool> <version>: runs in <task/phase>, fails build: yes/no, CI: yes/no

## Pre-existing deviations (report, do not fix)
- <path>: <what deviates>

## Insufficient data
- <dimension>: follow the nearest file
```

Example entry:

```markdown
- Error handling: services throw subclasses of `DomainException`
  (unchecked); controllers never catch, a single `@RestControllerAdvice`
  maps them to HTTP codes (37/41, 90%). Evidence:
  order/OrderService.java:88, web/ApiExceptionHandler.java:24
```

### 5. Apply in every change

1. Before each edit, re-read the rules file and the neighbouring code in
   the same package; local file style wins over a project-wide rule when
   they disagree inside one file.
2. Use the enforced formatter/linter configuration as-is; run it through
   the project's own build task (e.g. `./gradlew spotlessCheck`,
   `mvn checkstyle:check`) if the user allows running the build.
3. Match commit message format from step 2 when proposing commit text.
4. Keep diffs minimal: no import reordering, reformatting or renaming
   outside the lines you change.
5. When you notice a deviation or an outright problem in old code, list it
   under "Pre-existing deviations" and mention it in your report; change
   it only if the user asks.

## Checklist before declaring the style learned

- [ ] Sample covers every module and every layer, old and new files
- [ ] Every rule has a count and at least one `path:line` evidence
- [ ] Enforced vs dead lint config distinguished
- [ ] Contested items resolved by the user, one question each
- [ ] Rules file saved to `<DATA_DIR>\style\<project>.md` or shown in chat;
      nothing written into the repository
