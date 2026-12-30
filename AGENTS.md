# April repository guidance

## Product direction

April is a generic analytics platform for B2B SaaS products. It accepts flexible business events,
adds reviewed semantic definitions, and exposes deterministic reporting through dashboards and MCP
tools. Product-specific examples, seed data, and demo dashboards are templates; they must not become
assumptions in the shared platform.

## Read before changing code

Start with the smallest relevant set of documents:

- `docs/architecture.md` — component boundaries and end-to-end data flow.
- `docs/data-model.md` — model responsibilities and deferred concepts.
- `docs/event-contract.md` — accepted event envelope.
- `docs/semantic-reporting.md` — semantic definitions and report execution.
- `docs/metric-reference.md` — implemented metrics, formulas, and edge cases.
- `docs/semantic-query-service.md` — bounded analytics query behavior.
- `docs/research/june-platform-research.md` — evidence behind the SaaS reporting direction.
- `docs/research/june-feature-parity.md` — per-feature June vs April status (research backlog).
- `docs/customer-onboarding-and-semantic-configuration.md` — how raw events become a configured
  SaaS analytics experience.

Do not infer current behavior from research notes alone. Verify it in models, migrations, services,
routes, and tests.

Use the repository skill `$working-on-april` when a fresh chat lacks context or the correct subsystem
and reference documents are unclear. When researching, adding, or changing a metric, use
[the adding-april-metrics skill](.agents/skills/adding-april-metrics/SKILL.md).

## Architecture invariants

- Every event and definition is project-scoped. A project is the data and access boundary.
- Accepted events are append-only. Retries are idempotent by project plus producer event UUID.
- The event envelope is stable while `properties` remains flexible.
- `distinct_id` identifies the actor as supplied by the producer. Do not invent identity links.
- `groups` maps a group type to a group key. Group profiles hold current descriptive state; immutable
  group-identification events preserve history.
- Event and property catalogs are observational metadata, not strict ingestion schemas.
- Semantic definitions give generic events business meaning. They are reviewed configuration, not
  facts guessed by an LLM.
- Dashboard and MCP answers must use the same deterministic query/reporting services.
- MCP tools are bounded and structured. Do not expose arbitrary SQL or raw identities.
- Shared code must remain product-neutral. Put product-specific meaning in semantic configuration,
  fixtures, or seed commands.
- PostgreSQL and synchronous ingestion are deliberate current choices. Introduce queues or separate
  analytical storage only with explicit delivery and consistency semantics.

## Working rules

1. Inspect the current branch and dirty files before editing; preserve unrelated user work.
2. For behavioral changes, add or update a failing test before implementation.
3. Keep HTTP and MCP adapters thin; business rules belong in reusable services.
4. Make model changes through migrations, and check migration drift before completion.
5. Update the nearest architecture document when a responsibility or contract changes.
6. Prefer a small generic primitive over a product-specific metric or tool.
7. Keep external research factual: separate confirmed behavior, inference, and April's decision.
8. Run focused tests while iterating. Before handing off a cross-layer change, run:

   ```text
   uv run ruff check .
   uv run python manage.py check
   uv run python manage.py makemigrations --check --dry-run
   uv run pytest
   ```

Never claim a check passed unless its output was observed in the current worktree.
