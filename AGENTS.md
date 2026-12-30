# April repository guidance

Instructions for humans and **AI agents** working in this repository. Read this file first, then use
[docs/README.md](docs/README.md) to route to detailed documents and code locations.

## Product direction

April is a **standalone** B2B SaaS product analytics platform (June-inspired company-level reporting,
MCP as a first-class interface). It accepts flexible business events, adds **reviewed** semantic
definitions, and exposes **deterministic** reporting through dashboards and MCP tools.

- **Generic platform:** ingestion, catalogs, group profiles, query compiler, report runner, MCP.
- **Product templates:** Contact Center seeds, mock datasets, demo dashboards — configuration
  examples, not hard-coded platform rules.
- **Research vs code:** [docs/research/june-feature-parity.md](docs/research/june-feature-parity.md)
  tracks gaps; [docs/metric-reference.md](docs/metric-reference.md) describes **shipped** metrics only.

Do not infer runtime behavior from research notes alone. Verify in models, migrations, services,
routes, and tests.

## Agent quickstart

1. **Orient:** `git status`, branch, recent commits. Preserve unrelated dirty files.
2. **Route:** Use [docs/README.md](docs/README.md) (“Start here by goal”) for docs + code paths.
3. **Skills:** Invoke when the task matches:
   - General April work → [.agents/skills/working-on-april/SKILL.md](.agents/skills/working-on-april/SKILL.md)
   - New or changed metrics → [.agents/skills/adding-april-metrics/SKILL.md](.agents/skills/adding-april-metrics/SKILL.md)
4. **Subsystem rules:** Read the nearest `AGENTS.md` under the package you edit (listed below).
5. **Implement:** Failing test first for behavior changes; thin HTTP/MCP adapters; services own rules.
6. **Verify:** Run checks listed under [Verification](#verification); report actual command output.

## Documentation map (summary)

Full index, code map, test map, and workflows: **[docs/README.md](docs/README.md)**.

| Document | Use when |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Boundaries, ingestion flow, analytics/MCP limits, semantic overview |
| [docs/data-model.md](docs/data-model.md) | Models, report types, deferred concepts |
| [docs/event-contract.md](docs/event-contract.md) | Producer API, envelope, errors |
| [docs/semantic-reporting.md](docs/semantic-reporting.md) | Dashboards, report types, HTTP/MCP reporting |
| [docs/metric-reference.md](docs/metric-reference.md) | Formulas and edge cases for **implemented** reports |
| [docs/semantic-query-service.md](docs/semantic-query-service.md) | Condition compiler, behavior usage, adoption services |
| [docs/semantic-condition-engine.md](docs/semantic-condition-engine.md) | Condition JSON grammar |
| [docs/customer-onboarding-and-semantic-configuration.md](docs/customer-onboarding-and-semantic-configuration.md) | Target onboarding; what exists vs deferred |
| [docs/research/june-feature-parity.md](docs/research/june-feature-parity.md) | June backlog and per-feature research |
| [docs/research/stress-test-program.md](docs/research/stress-test-program.md) | Validation tiers, archetypes, implementation phases |
| [docs/research/june-platform-research.md](docs/research/june-platform-research.md) | June narrative evidence |
| [README.md](README.md) | Local dev, mock data, MCP env, pytest |

## Codebase map

```text
src/analytics_platform/
  catalog/           workspaces, projects
  ingestion/         capture, bulk, credentials, ingest_event
  events/            append-only Event
  event_catalog/     discovered event + property metadata
  group_analytics/   GroupProfile, group property catalog
  analytics/         generic event + group query services
  semantics/         definitions, reporting runner, PM template, demo API
  mcp_adapter/       read-only MCP tools (project-scoped at startup)
  common/            shared model + catalog helpers
```

Entry URLs: [src/config/urls.py](src/config/urls.py). MCP runner: [scripts/run_analytics_mcp.py](scripts/run_analytics_mcp.py).

## Subsystem AGENTS.md

| Path | Read before editing |
| --- | --- |
| [src/analytics_platform/ingestion/AGENTS.md](src/analytics_platform/ingestion/AGENTS.md) | Ingestion, credentials, bulk |
| [src/analytics_platform/semantics/AGENTS.md](src/analytics_platform/semantics/AGENTS.md) | Definitions, reporting, conditions |
| [src/analytics_platform/mcp_adapter/AGENTS.md](src/analytics_platform/mcp_adapter/AGENTS.md) | MCP tools and schemas |
| [scripts/AGENTS.md](scripts/AGENTS.md) | Mock scripts and parity loaders |
| [docs/research/AGENTS.md](docs/research/AGENTS.md) | Research and parity documentation |

## Task playbooks

### Fix a bug

1. Reproduce with the smallest `pytest` case or HTTP/script call.
2. Follow [docs/README.md → Something is broken](docs/README.md#something-is-broken).
3. Fix logic in **services**, not duplicate rules in MCP/views unless validation-only.
4. Add a regression test; update docs **only** if the public contract changed.

### Build a feature (platform)

1. Confirm the generic model can express it (behaviors, audiences, report type, query primitive).
2. Read architecture + data-model + subsystem AGENTS.md.
3. Migrations for schema; `reporting_contracts.py` + `reporting.py` for new report types.
4. Dashboard API and MCP must call the **same** runner ([semantics/reporting.py](src/analytics_platform/semantics/reporting.py)).
5. Update [docs/metric-reference.md](docs/metric-reference.md) and [docs/README.md](docs/README.md) if routing changes.

### Build or extend June parity

1. Open [docs/research/june-feature-parity.md](docs/research/june-feature-parity.md) for the row status.
2. Follow [adding-april-metrics](.agents/skills/adding-april-metrics/SKILL.md) — research with sources **before** new formulas in metric-reference.
3. Prefer configuration + generic report types over product-specific backends.

### Change documentation

- **Shipped behavior:** sync with code/tests ([docs/research/AGENTS.md](docs/research/AGENTS.md)).
- **Backlog / June:** stay in `docs/research/` until implemented.

## Architecture invariants

- Every event and definition is **project-scoped**. Ingestion credential selects project.
- Accepted events are **append-only**; retries idempotent on `(project, uuid)`.
- Event envelope is stable; `properties` and `groups` are flexible within documented limits.
- `distinct_id` is producer-supplied; **no** cross-product identity graph.
- `groups` on an event = association for that event; `$groupidentify` = current profile state.
- Event/property catalogs are **observational**, not strict ingestion schemas.
- Semantic definitions are **reviewed configuration** — not LLM-invented at query time.
- Dashboard, HTTP dashboard API, and MCP must use the **same** deterministic reporting services.
- MCP: bounded structured inputs; no arbitrary SQL or bulk raw identity export.
- Product meaning lives in **semantic config / seeds**, not shared platform conditionals.
- PostgreSQL + synchronous ingestion are current defaults; queues or OLAP need explicit semantics.

## Working rules

1. Inspect branch and dirty files before editing; preserve unrelated user work.
2. Behavioral changes: add or update a **failing test** first.
3. Keep HTTP and MCP adapters thin; business rules in reusable services.
4. Model changes via migrations; run migration drift check before completion.
5. Update the nearest architecture or contract doc when responsibility changes.
6. Prefer one generic primitive over a customer-specific metric or tool.
7. Research: separate confirmed behavior, inference, and April's decision.
8. Only create git commits when the user asks.

## Verification

PostgreSQL must be available for the full suite (see [README.md](README.md)). Before handing off a
cross-layer change, run and report output:

```text
uv run ruff check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest
```

Never claim a check passed unless its output was observed in the current worktree.