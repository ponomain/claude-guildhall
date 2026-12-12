---
name: adr-hexagonal
description: Write Architecture Decision Records (when, template, numbering, storage) and design or review hexagonal (ports and adapters) structure in Java/Kotlin JVM services - package layout, dependency rule, DTO-to-domain mapping, testing with fakes at ports, ArchUnit enforcement, and when not to use it. Use on "write an ADR", "record this decision", "should we go hexagonal", "ports and adapters", "clean architecture for this service", "enforce layering with ArchUnit", "domain depends on Spring".
---

# ADRs and hexagonal architecture for JVM services

## Hard rules

- Client code is confidential. Nothing is sent to external services.
- Output goes to the chat or to `<DATA_DIR>`. Write nothing into the client
  repository unless the user explicitly asks.
- Respect existing conventions: if the project already structures code or
  records decisions a certain way, follow that (see `inherit-legacy-style`)
  and propose changes through an ADR instead of applying them.

---

## Part A: Architecture Decision Records

### When to write one

Write an ADR when a decision is costly to reverse or will puzzle a future
reader. Typical triggers:

- choosing or replacing a framework, database, broker, build tool or JVM
  version;
- introducing or dropping an architectural style (e.g. hexagonal, modules,
  CQRS, event sourcing);
- a cross-cutting rule (error model, API versioning, transaction
  boundaries, idempotency, multi-tenancy);
- accepting a known risk or trade-off on purpose.

Do not write one for reversible, local choices (a library helper, a class
name) or for things the style rules already cover.

### Numbering and storage

- Sequential, zero-padded, never reused: `0001-use-flyway.md`,
  `0002-...`. Superseding creates a new number; the old ADR stays, with its
  status changed.
- Storage in `commercial` mode: write an ADR file into the project
  (`docs/adr/` or anywhere else) only when the user explicitly asks for
  it, even if the project already has an ADR folder. Otherwise show it in
  the chat or save it to `<DATA_DIR>\adr\<project>\`. When writing into
  the project is requested, use its existing ADR folder and numbering.
- One decision per ADR. Keep it under one page.

### Template

```markdown
# <NNNN>. <Decision as a short imperative phrase>

Status: Proposed | Accepted | Rejected | Deprecated | Superseded by <NNNN>
Date: <YYYY-MM-DD>
Deciders: <roles, not names, unless the user provides them>

## Context
The forces at play: problem, constraints (load, team size, deadlines,
compliance), current state with path:line evidence where relevant.

## Decision
What we will do, stated so it can be checked in code review.

## Alternatives considered
| Option | Pros | Cons | Why not chosen |

## Consequences
Positive, negative and neutral effects; follow-up work; how we will know
the decision was wrong (signals to revisit).
```

Rules for content: state facts with evidence, keep opinions labelled as
such, list at least two real alternatives (including "do nothing"), and
make the decision verifiable (e.g. "enforced by ArchUnit rule X").

---

## Part B: Hexagonal architecture (ports and adapters)

### Package layout

Package-by-feature at the top, hexagon inside each feature or bounded
context:

```text
com.example.orders
  domain/            # entities, value objects, domain services, domain events
  application/       # use cases (input ports) + their implementations
    port/in/         # PlaceOrderUseCase, GetOrderQuery
    port/out/        # LoadOrderPort, SaveOrderPort, PublishOrderEventPort
  adapter/
    in/web/          # REST controllers, request/response DTOs, web mappers
    in/messaging/    # Kafka/Rabbit listeners
    out/persistence/ # JPA entities, Spring Data repos, persistence mappers
    out/messaging/   # event publishers
    out/http/        # clients of external APIs
  config/            # wiring: @Configuration / bean definitions
```

In a multi-module build, the same split can be modules (`orders-domain`,
`orders-application`, `orders-adapters`, `app`), which lets the compiler
enforce the dependency rule.

### The dependency rule

- Dependencies point inward: `adapter -> application -> domain`.
- `domain` depends on nothing but the JDK/Kotlin stdlib (and small pure
  libraries if agreed). No Spring, JPA, Jackson, Kafka or HTTP types.
- `application` depends on `domain` and defines ports as interfaces.
  Framework annotations here are a team choice: allow `@Transactional`
  only if recorded in an ADR.
- Adapters implement output ports and call input ports. Adapters never call
  each other directly.
- Only `config` (or the app module) knows concrete adapter classes.

### DTO <-> domain mapping

- Each adapter owns its own models: web DTOs in `adapter/in/web`, JPA
  entities in `adapter/out/persistence`. Domain objects never carry
  `@Entity`, `@JsonProperty` or validation annotations of a transport.
- Map at the adapter boundary with explicit mapper functions/classes
  (hand-written, Kotlin extension functions, or MapStruct confined to the
  adapter package).
- Validate syntax (format, required fields) in the inbound adapter;
  enforce business invariants in domain constructors/factories.
- Accept the duplication cost consciously; if mapping code dominates the
  service, reconsider (see "When not to use it").

### Testing with fakes at ports

| Layer | Test style |
|---|---|
| Domain | Plain unit tests, no mocks, no Spring context |
| Application (use cases) | Unit tests with in-memory fakes implementing output ports (e.g. `InMemoryOrderRepository : LoadOrderPort, SaveOrderPort`); prefer fakes over mocks for stateful ports |
| Inbound adapters | Slice tests (`@WebMvcTest`, `@WebFluxTest`) with the use case mocked or faked |
| Outbound adapters | Integration tests against real infrastructure (Testcontainers) or WireMock for HTTP |
| Whole app | A few end-to-end tests through the real wiring |

Keep fakes in a shared test fixtures source set (Gradle `java-test-fixtures`)
so every use case test reuses them. Run the same contract test against the
fake and the real adapter to keep them in sync.

### Enforce with ArchUnit

Add as a normal test (JUnit 5, `com.tngtech.archunit:archunit-junit5`);
[VERIFY] the current version before adding the dependency, and add it only
with the user's approval.

```java
@AnalyzeClasses(packages = "com.example.orders",
        importOptions = ImportOption.DoNotIncludeTests.class)
class HexagonalArchitectureTest {

    @ArchTest
    static final ArchRule layers = layeredArchitecture().consideringAllDependencies()
            .layer("Domain").definedBy("..domain..")
            .layer("Application").definedBy("..application..")
            .layer("Adapters").definedBy("..adapter..")
            .layer("Config").definedBy("..config..")
            .whereLayer("Adapters").mayOnlyBeAccessedByLayers("Config")
            .whereLayer("Application").mayOnlyBeAccessedByLayers("Adapters", "Config")
            .whereLayer("Domain").mayOnlyBeAccessedByLayers("Application", "Adapters", "Config");

    @ArchTest
    static final ArchRule domainIsFrameworkFree = noClasses()
            .that().resideInAPackage("..domain..")
            .should().dependOnClassesThat()
            .resideInAnyPackage("org.springframework..", "jakarta.persistence..",
                    "com.fasterxml.jackson..", "org.apache.kafka..");

    @ArchTest
    static final ArchRule adaptersIndependent = slices()
            .matching("..adapter.(*).(*)..").should().notDependOnEachOther();
}
```

Kotlin works the same (ArchUnit reads bytecode). For a legacy codebase,
introduce rules with `FreezingArchRule.freeze(...)` so existing violations
are recorded and only new ones fail the build.

### When NOT to use it

Prefer a plain layered or package-by-feature structure when:

- the service is CRUD over a database with little business logic (the
  mapping layers would outweigh the logic);
- it is a thin proxy, BFF or glue service;
- it is short-lived (prototype, migration tool);
- the team does not want it and the codebase already has a consistent
  other style - a half-migrated hexagon is worse than either style.

Signals to adopt it: rich business rules, several inbound channels (HTTP +
messaging + batch), infrastructure likely to change, or tests that need a
database to check business logic.

### Migrating an existing service

1. Write an ADR (Part A) with the decision and scope.
2. Start with one feature: extract the domain model, define ports around
   the existing repository/client calls, move adapters.
3. Add ArchUnit rules frozen for legacy packages, strict for the migrated
   feature.
4. Migrate further features only when touched for other reasons.

## Checklist

- [ ] ADR written for the structural decision, numbered, stored per rules
- [ ] Domain has no framework or transport imports
- [ ] Ports are interfaces in `application`; adapters implement them
- [ ] Mapping happens only in adapters
- [ ] Use case tests use fakes at output ports
- [ ] ArchUnit rules present (frozen for legacy)
- [ ] "When not to use it" considered and the answer recorded in the ADR
