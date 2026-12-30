# Semantic reporting guidance

Repository entry: `AGENTS.md` and `docs/README.md` (routing and code map). Read
`docs/metric-reference.md`, `docs/semantic-reporting.md`, `docs/semantic-condition-engine.md`, and
`docs/customer-onboarding-and-semantic-configuration.md` before changing semantics.

- Semantic definitions are reviewed configuration layered over generic events; they are not inferred
  automatically at query time.
- Keep definitions project-scoped with optional product scope and documented project-wide fallback.
- Preserve lifecycle meaning: draft can be incomplete, published must be executable, and archived is
  retained but not used normally.
- Behaviors define meaningful actions, audiences define eligible populations, features name stable
  capabilities, reports define calculations, and dashboards only compose reports.
- Store definitions, not calculated report results. Execute reports on demand unless a separate
  caching or materialization design is approved.
- Conditions must remain declarative, bounded, type-aware, and compilable through parameterized ORM
  expressions. Never accept SQL fragments.
- Every denominator, time window, state basis, and comparison basis must be explicit in the result.
- Keep observed usage separate from eligibility, entitlement, plan state, and interpretation.
- Reconstruct historical profile state from immutable, timestamped identification events. Current
  group-profile state is not evidence of past state.
- Reuse generic report types. Do not add a backend calculation named for one customer or product when
  the same result can be represented by configuration.
- Keep product-specific semantics in reviewed definitions or seed templates. Shared services must
  remain useful to an unrelated SaaS product.
- A dashboard and an MCP tool asking the same question must call the same runner and return compatible
  evidence.

When adding a semantic primitive, test validation, scope resolution, compilation, execution, empty
populations, missing data, and interpretation metadata.
