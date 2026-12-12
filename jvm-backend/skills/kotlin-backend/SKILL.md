---
name: kotlin-backend
description: Server-side Kotlin on the JVM - idioms (data classes, sealed types, null-safety, scope functions), Spring Boot with Kotlin (compiler plugins, constructor injection, @ConfigurationProperties data classes), coroutines and Flow (structured concurrency, dispatchers, cancellation, blocking calls), Java interop, testing (JUnit 5/Kotest, MockK, runTest, Kover), Ktor, Exposed, Gradle Kotlin DSL, detekt/ktlint, and incremental Java-to-Kotlin conversion. Use when writing, reviewing or converting Kotlin backend code, or asked about "Kotlin with Spring", "coroutines in a service", "suspend function blocking", "convert this Java class to Kotlin". Mobile and multiplatform client code is out of scope.
---

# Kotlin on the backend

## Scope

Kotlin services and libraries running on the JVM. Mobile and multiplatform
client targets are out of scope. Write nothing into the client repository
unless the user explicitly asks; client code is confidential and is never
sent to external services.

## Idioms

- **Data classes** for values and DTOs; keep them immutable (`val`). Do not
  use data classes for JPA entities (generated `equals`/`hashCode`/`toString`
  break with lazy proxies and mutable ids).
- **Sealed types** for closed result/state hierarchies; `when` over them
  without `else` so the compiler flags new cases. Prefer a sealed result
  over exceptions for expected domain outcomes.
- **Null-safety**: model optionality in types. No `!!` in production code
  except with a comment proving non-null; prefer `?:`, `requireNotNull`,
  `checkNotNull` with a message.
- **Scope functions** moderately: `apply` for configuring a new object,
  `let` for a nullable chain, `also` for side effects. No nesting beyond one
  level; no `run`/`with` where a local `val` reads better.
- `value class` for typed ids and units (`OrderId`, `Cents`); check
  framework support (Jackson, JPA) before using one in a mapped field.
- Prefer top-level/extension functions over utility objects; keep
  extensions near the type they extend and out of public API unless meant.

## Spring with Kotlin

- Apply compiler plugins: `kotlin("plugin.spring")` (all-open for
  `@Component`, `@Configuration`, `@Transactional`, etc.) and
  `kotlin("plugin.jpa")` (no-arg constructors for `@Entity`). Without
  all-open, proxies fail on final classes/methods.
- For entities also open them (all-open configured for `@Entity`,
  `@MappedSuperclass`, `@Embeddable`) so lazy loading works.
- **Constructor injection** only: `class OrderService(private val repo: OrderRepository)`.
  No `lateinit var` + `@Autowired` fields.
- `@ConfigurationProperties` with immutable data classes and constructor
  binding; validate with `@Validated` + Bean Validation annotations using
  `@field:` use-site targets (e.g. `@field:NotBlank`).
- Jackson: register `jackson-module-kotlin` (Boot does when on the classpath)
  so default values and nullability are respected.
- `@Transactional` and other proxy-based annotations do not apply to
  `private` functions or self-invocation, same as in Java.

## Coroutines and Flow

- **Structured concurrency**: launch work in a scope tied to a lifecycle
  (request, `coroutineScope { }`, a bean-owned `CoroutineScope` cancelled on
  shutdown). Never `GlobalScope`.
- **Dispatchers**: `Dispatchers.Default` for CPU work, `Dispatchers.IO` for
  blocking I/O. Wrap every blocking call (JDBC, blocking HTTP clients, file
  I/O, `Thread.sleep`) in `withContext(Dispatchers.IO)`; a blocking call on
  an event-loop or Default thread stalls unrelated requests.
- **Cancellation**: keep it cooperative - do not catch
  `CancellationException` (or catch `Exception`/`Throwable` without
  rethrowing it). Use `ensureActive()`/`yield()` in long loops. Use
  `withTimeout` for bounded calls.
- **`runBlocking`**: only at a top-level boundary (a `main`, a blocking
  framework callback with no coroutine alternative). Never inside a suspend
  function or on a request/event-loop thread - it can deadlock or exhaust
  the pool. In tests use `runTest`.
- `supervisorScope` when one child's failure must not cancel siblings;
  otherwise the default failure propagation is correct.
- **Flow**: cold by default; use `flowOn` to change upstream dispatcher,
  never `withContext` inside `flow { }`. Bound buffers (`buffer(n)`), and
  pick `StateFlow`/`SharedFlow` deliberately with explicit replay/overflow.
- Spring WebFlux/MVC support `suspend` controller functions and `Flow`
  returns; transactions with coroutines need the reactive transaction
  manager - JDBC `@Transactional` is thread-bound.
- `ThreadLocal`-based context (MDC, security context) does not follow
  coroutines automatically; propagate via `MDCContext` or the framework's
  context element.

## Java interop

- **Platform types** (`String!`) from Java are unchecked: assign them to an
  explicitly typed `val` (`String` or `String?`) at the boundary.
- Annotate Java APIs consumed from Kotlin with nullability annotations
  (JSpecify, `org.jetbrains.annotations`, or the framework's) so Kotlin sees
  real types.
- Exposing Kotlin to Java: `@JvmStatic` on companion members, `@JvmOverloads`
  for default parameters, `@JvmField` for constants, `@Throws` for checked
  exceptions Java callers must handle, `@file:JvmName` for top-level
  function classes.
- Collections: Kotlin read-only `List` is a Java `List` - Java code can
  mutate it. Copy at boundaries when ownership matters.

## Testing

- JUnit 5 (with backtick test names) or Kotest - follow what the project
  uses; do not introduce a second framework.
- **MockK** over Mockito for Kotlin classes (final by default, suspend
  functions): `coEvery`/`coVerify` for suspend calls. `springmockk` for
  `@MockkBean` in Spring tests.
- `runTest` (kotlinx-coroutines-test) for suspend code; inject dispatchers
  so tests can pass a `StandardTestDispatcher`; virtual time skips delays.
- Testcontainers for database and broker integration tests.
- Coverage: Kover (`./gradlew koverVerify`/`koverHtmlReport`) or JaCoCo if
  configured; do not add one unasked.

## Ktor (short)

- Organise as modules (`fun Application.module()`), install plugins
  explicitly (ContentNegotiation, StatusPages, Authentication,
  CallLogging). Handlers are suspend - same blocking rules as above.
- Test with `testApplication { }`; no real port needed.
- Configuration via `application.conf`/`yaml`; secrets from environment,
  never committed.

## Exposed (short)

- Every DB access inside `transaction { }` (blocking) or
  `newSuspendedTransaction(Dispatchers.IO) { }` from coroutines.
- Choose DSL or DAO style per module and stay consistent.
- Schema changes still go through Flyway/Liquibase (see `db-migrations`);
  do not use `SchemaUtils.create`/`createMissingTablesAndColumns` outside
  tests.

## Gradle Kotlin DSL

- `build.gradle.kts` with a version catalog (`gradle/libs.versions.toml`)
  where the project has one; no hard-coded versions scattered across modules.
- Keep the Kotlin Gradle plugin, compiler plugins and `kotlinx` libraries on
  compatible versions; set `jvmToolchain(<n>)` explicitly.
- Shared configuration via convention plugins in `buildSrc`/`build-logic`,
  not `allprojects { }`.
- Explain before changing any dependency or plugin version; do not upgrade
  for tidiness.

## detekt / ktlint

- Run in check mode (`./gradlew detekt`, `./gradlew ktlintCheck`) - never
  auto-correct during verification (see `verification-loop`).
- Respect the existing config and baseline; do not regenerate a baseline to
  hide new findings, and do not suppress a rule without a comment saying why.

## Incremental Java -> Kotlin conversion

1. Convert **one module or package at a time**, never the whole codebase in
   one change. Each step builds, passes tests and ships on its own.
2. Start with leaf code (DTOs, utilities, tests), then services, then
   framework-heavy code (entities, configuration).
3. Add the Kotlin plugin and compiler plugins first, in a change with no
   conversions, and confirm the mixed build passes.
4. Before converting a class, add nullability annotations or tests that pin
   current behaviour; after automatic conversion, review every `!!`,
   platform type and `lateinit` the converter produced.
5. Preserve the Java-facing API of converted classes (`@JvmStatic`,
   `@JvmOverloads`, `@Throws`) until all Java callers are gone.
6. Keep a conversion commit separate from behaviour changes so review sees a
   pure translation.
7. Do not convert JPA entities to data classes as part of the conversion.
