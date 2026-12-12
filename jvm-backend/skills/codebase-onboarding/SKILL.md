---
name: codebase-onboarding
description: Turn an unfamiliar Java/Kotlin JVM backend codebase (Maven/Gradle, Spring or other frameworks) into a map and a short onboarding guide - layout, modules, entry points, data stores, integrations, configuration, build/run/test, CI, traced key flows with file:line evidence, glossary and open questions. Use when the user says "onboard me", "explain this codebase", "map this repo", "where do I start", "how does this service work", "I inherited this project", or before auditing or teaching an unknown codebase.
---

# Codebase onboarding for JVM backends

## Scope

Produce a factual map of an unfamiliar JVM codebase and a guide a new
developer can read in ten minutes. Used by the `tutor` agent (interactive:
walk the user through the map step by step, checking understanding) and by
the `jvm-codebase-auditor` agent (written: deliver the guide as a report).
Learning coding conventions is a separate skill (`inherit-legacy-style`).

## Hard rules

- Client code is confidential. Do not send code, names or snippets to any
  external service or web search. Work locally.
- Output goes to the chat or to `<DATA_DIR>\reports\<project>-onboarding.md`.
  Write nothing into the client repository unless the user explicitly asks.
- The `tutor` has no Write tool and answers in chat only. Saving under
  `<DATA_DIR>` applies only to agents that have Write (e.g.
  `jvm-codebase-auditor`).
- Every claim about behaviour carries `path:line` evidence. If you could not
  verify something, put it under "Open questions" instead of guessing.
- Read large files in ranges: Grep for the symbol first, then read around
  the hit.

## Procedure

### 1. Layout, build tool and modules

1. Identify the build: `pom.xml` (Maven), `build.gradle(.kts)` +
   `settings.gradle(.kts)` (Gradle), wrapper versions
   (`gradle/wrapper/gradle-wrapper.properties`, `.mvn/wrapper/`).
2. List modules and their dependencies on each other (`<modules>`,
   `include(...)`, `project(":x")` dependencies). Note which module produces
   the deployable artifact (boot jar, war, distribution, container image).
3. Record JVM target (`release`/`jvmToolchain`/`maven.compiler.release`),
   languages (Java, Kotlin, both), and the main framework with its version
   (Spring Boot parent/BOM, Micronaut, Quarkus, Ktor, Dropwizard, plain).

### 2. Entry points

Find every way execution starts:

| Kind | What to search |
|---|---|
| Main | `public static void main`, `fun main`, `@SpringBootApplication` |
| HTTP | `@RestController`, `@Controller`, `@RequestMapping`, router functions, Ktor `routing {}`, JAX-RS `@Path` |
| Messaging | `@KafkaListener`, `@RabbitListener`, `@JmsListener`, `@SqsListener`, consumer loops |
| Scheduled | `@Scheduled`, Quartz jobs, ShedLock, cron config |
| Batch/CLI | Spring Batch `Job`, `CommandLineRunner`, `ApplicationRunner`, picocli |
| Events | `@EventListener`, `@TransactionalEventListener`, domain event handlers |
| gRPC/GraphQL | `*ImplBase` subclasses, `@QueryMapping`, schema files |

Count them per module; list the important ones with `path:line`.

### 3. Data stores and migrations

- Datasources and drivers (`spring.datasource.*`, R2DBC, Mongo, Redis,
  Elasticsearch, Cassandra).
- Persistence style: JPA/Hibernate entities, Spring Data repositories,
  jOOQ, MyBatis, JDBC templates, Exposed.
- Migrations: Flyway (`db/migration/V*__*.sql`) or Liquibase changelogs;
  latest version number; whether migrations run on startup.
- Caches and their invalidation.

### 4. External integrations

HTTP clients (`RestTemplate`, `WebClient`, `RestClient`, Feign, Retrofit,
OkHttp), message brokers, object storage, identity providers, payment or
other third-party APIs. For each: what it calls, where it is configured,
timeouts/retries, and how it is stubbed in tests (WireMock, MockServer,
fakes).

### 5. Configuration and profiles

- `application*.yml|properties`, profile list, `@Profile`, `@ConfigurationProperties`
  classes, feature flags.
- Which values come from environment variables or a secret store. Name the
  keys; never copy secret values into the guide.

### 6. Build, run and test locally

Write the exact commands as found in the project (README, `Makefile`,
scripts, CI file), e.g. `./gradlew build`, `mvn -pl app spring-boot:run`,
`docker compose up -d`. Note required local services, test types
(unit/integration/Testcontainers/contract), and test count per module if
cheap. Mark commands you did not run as "not verified".

### 7. CI pipeline

Find the CI definition (`.github/workflows/`, `.gitlab-ci.yml`,
`Jenkinsfile`, `azure-pipelines.yml`, `.circleci/`). Record stages, quality
gates (tests, lint, coverage, security scans), artifact publishing and
deploy targets.

### 8. Trace one or two key flows end to end

Pick the flow the business depends on most (usually the busiest endpoint or
consumer). Follow it hop by hop:

```text
1. POST /orders              web/OrderController.kt:42
2. validate + map DTO        web/OrderMapper.kt:15
3. OrderService.place()      domain/OrderService.kt:61  (@Transactional)
4. persist                   persistence/OrderRepository.kt:12 -> table orders
5. publish OrderPlaced       messaging/OrderEvents.kt:30 -> topic orders.v1
6. response 201              web/OrderController.kt:55
```

Note transactions boundaries, async hand-offs, and error paths.

### 9. Glossary

List domain terms as used in code (class/table/topic names) with a
one-line meaning and where they are defined. Flag terms used with two
meanings or two names for one concept.

### 10. Open questions

Everything you could not confirm from the code: unclear ownership, dead
modules, missing docs, config values that only exist in deployment. Each
question names who could answer it (team, ops, product) if that is evident.

## Output: the onboarding guide

At most two pages. Template:

```markdown
# <project> - onboarding guide (<date>)

## In one paragraph
What the service does, for whom, main tech (JVM version, framework, build).

## Map
| Module | Purpose | Entry points | Depends on |

## Data and integrations
Stores, migrations tool + latest version, external systems.

## Run it
Build / run / test commands (verified or not verified).

## CI
Stages and gates.

## Key flow: <name>
Hop list with path:line.

## Glossary
| Term | Meaning | Defined at |

## Open questions
- ...
```

## Optional: suggested project instruction file

After the guide, offer (do not write) a short draft of a project
instruction file (e.g. a `CLAUDE.md`) containing build/test commands,
module map and gotchas. Show it in the chat or save it under
`<DATA_DIR>\reports\`. Put it into the repository only if the user
explicitly asks.

## Mode notes

- `tutor`: present one section at a time, ask the user to predict where a
  request goes before revealing the traced flow, and adjust depth to their
  answers.
- `jvm-codebase-auditor`: produce the full guide in one pass, then hand
  over to the audit; do not mix findings into the guide.

## Checklist

- [ ] Build tool, modules, JVM and framework versions recorded from files
- [ ] All entry point kinds searched; important ones with `path:line`
- [ ] Data stores, migrations, integrations, config keys listed
- [ ] Run/test commands marked verified or not verified
- [ ] At least one flow traced end to end with evidence
- [ ] Glossary and open questions present; guide fits two pages
- [ ] Nothing written into the repository; nothing sent externally
