# April documentation index

Use this map to choose **what to read** and **where behavior lives in code**. April is a B2B SaaS
analytics platform: generic events in PostgreSQL, reviewed semantic definitions, deterministic
reports, staff dashboard demo, and a local MCP over the same services.

**Ground rule:** Research documents describe intent and vendor evidence. **Current behavior** comes
from models, migrations, services, routes, and tests. When docs disagree with code, fix the code or
update the doc in the same change.

---

## Start here by goal

| Goal | Read | Verify in |
| --- | --- | --- |
| Understand the whole system | [architecture.md](architecture.md) | `src/analytics_platform/*`, [config/urls.py](../src/config/urls.py) |
| Add or change an event field / ingestion | [event-contract.md](event-contract.md) | [ingestion/service.py](../src/analytics_platform/ingestion/service.py), [ingestion/contracts.py](../src/analytics_platform/ingestion/contracts.py) |
| Fix ingestion auth or credentials | [ingestion-credentials-decision.md](ingestion-credentials-decision.md), event-contract | [ingestion/authentication.py](../src/analytics_platform/ingestion/) (package), tests in `tests/ingestion/` |
| Query events or groups (generic analytics) | [architecture.md](architecture.md) (Analytics section), [semantic-query-service.md](semantic-query-service.md) | [analytics/query.py](../src/analytics_platform/analytics/query.py), [analytics/group_queries.py](../src/analytics_platform/analytics/group_queries.py) |
| Add or change a **report type** or dashboard | [semantic-reporting.md](semantic-reporting.md), [metric-reference.md](metric-reference.md) | [semantics/reporting.py](../src/analytics_platform/semantics/reporting.py), [semantics/reporting_contracts.py](../src/analytics_platform/semantics/reporting_contracts.py) |
| Add behaviors, audiences, features | [semantic-condition-engine.md](semantic-condition-engine.md), [data-model.md](data-model.md) | [semantics/models.py](../src/analytics_platform/semantics/models.py), [semantics/conditions.py](../src/analytics_platform/semantics/conditions.py), [semantics/query_compiler.py](../src/analytics_platform/semantics/query_compiler.py) |
| MCP tool or schema change | [architecture.md](architecture.md) (MCP section) | [mcp_adapter/server.py](../src/analytics_platform/mcp_adapter/server.py), `tests/mcp_adapter/` |
| Product onboarding / PM templates (design) | [customer-onboarding-and-semantic-configuration.md](customer-onboarding-and-semantic-configuration.md) | [semantics/pm_template.py](../src/analytics_platform/semantics/pm_template.py), seed commands under `semantics/management/commands/` |
| June parity / backlog | [research/june-feature-parity.md](research/june-feature-parity.md) | Cross-check [metric-reference.md](metric-reference.md); do not implement from research alone |
| Mock data or PostHog parity scripts | [../scripts/AGENTS.md](../scripts/AGENTS.md), [../README.md](../README.md) | `scripts/mock_analytics_*.py`, `tests/validation/` |
| Stress-test program (tiers, archetypes) | [research/stress-test-program.md](research/stress-test-program.md) | `tests/validation/` |
| Cross-domain stress test (education) | [research/oulad-stress-test.md](research/oulad-stress-test.md) | `tests/validation/test_oulad_metrics.py` |

Repository entry for agents: [../AGENTS.md](../AGENTS.md). Skill routers:
[../.agents/skills/working-on-april/SKILL.md](../.agents/skills/working-on-april/SKILL.md),
[../.agents/skills/adding-april-metrics/SKILL.md](../.agents/skills/adding-april-metrics/SKILL.md).

---

## Document catalog

| Document | What it contains | What it does **not** contain |
| --- | --- | --- |
| [architecture.md](architecture.md) | Django apps, ingestion flow, group analytics, generic analytics limits, semantic reporting overview, deferred platform work | Per-metric formulas (see metric-reference) |
| [data-model.md](data-model.md) | Entities, relationships, semantic definition lifecycle, 13 report types, not-implemented list | HTTP/MCP API details |
| [event-contract.md](event-contract.md) | Producer envelope, limits, errors, retries, `$groupidentify` | Staff admin APIs |
| [ingestion-credentials-decision.md](ingestion-credentials-decision.md) | Credential format, hashing, rotation ADR | — |
| [semantic-condition-engine.md](semantic-condition-engine.md) | Condition JSON grammar, publish rules, compile vs evaluate boundary | Report configuration fields |
| [semantic-query-service.md](semantic-query-service.md) | Query compiler, `query_behavior_usage`, `analyze_feature_adoption` | Full dashboard runner |
| [semantic-reporting.md](semantic-reporting.md) | Report types, dashboard HTTP/MCP, demo scope, profile filters | Detailed formulas |
| [metric-reference.md](metric-reference.md) | **Implemented** formulas, populations, edge cases | June marketing claims |
| [customer-onboarding-and-semantic-configuration.md](customer-onboarding-and-semantic-configuration.md) | Target customer setup flow; what is implemented vs deferred | Step-by-step UI spec |
| [research/june-platform-research.md](research/june-platform-research.md) | June narrative research (confirmed / inference / recommendation) | April implementation status table |
| [research/june-feature-parity.md](research/june-feature-parity.md) | Per-feature June vs April status and backlog | Metric formulas for shipped code |
| [research/oulad-stress-test.md](research/oulad-stress-test.md) | OULAD dataset validation procedure | — |
| [research/AGENTS.md](research/AGENTS.md) | Rules for writing research and promoting to metric-reference | — |
| [../README.md](../README.md) | Local setup, mock load, MCP config, verification commands | Architecture depth |

---

## Code map (where to implement)

```text
src/analytics_platform/
├── catalog/              Workspaces, projects
├── ingestion/            contracts.py, service.py, capture/bulk views, credentials
├── events/               Immutable Event model
├── event_catalog/        EventDefinition, EventPropertyDefinition
├── group_analytics/      GroupProfile, GroupPropertyDefinition, $groupidentify handling
├── analytics/            query_events, group adoption/funnel/state/transitions, catalogs
├── semantics/            Behavior/Audience/Feature/Report/Dashboard models;
│                         conditions.py, query_compiler.py, services.py, reporting.py
├── mcp_adapter/          MCP tools → same services as HTTP demo
└── common/               Shared fields, property catalog merge helpers

src/config/urls.py        Health, admin, demo UI, API mounts
tests/                    Mirror app names; validation/ for mock + OULAD integration
scripts/                  Mock ingest, analysis, PostHog export, MCP runner
prototypes/contact-center-pm/   Pre-Django semantic experiment (not production)
```

**Staff HTTP surfaces**

- Ingestion: `POST /api/v1/capture/`, `POST /api/v1/bulk/` (Bearer credential).
- Catalog: `/api/v1/workspaces/`, projects, event-definitions (staff token).
- Dashboard results: `GET /api/v1/projects/{id}/dashboards/{key}/results/`.
- Demo UI: `/demo/projects/{id}/products/{product}/dashboards/{key}/`.

**MCP:** `scripts/run_analytics_mcp.py` — project fixed via `ANALYTICS_PROJECT_ID`; see README.

---

## Test map

| Area | Typical test paths |
| --- | --- |
| Ingestion | `tests/ingestion/` |
| Generic analytics | `tests/analytics/` |
| Semantics / reporting | `tests/semantics/` |
| MCP | `tests/mcp_adapter/` |
| End-to-end mock dataset | `tests/validation/test_mock_*.py`, `scripts/mock_analytics_analysis.py` |
| OULAD (opt-in) | `tests/validation/test_oulad_metrics.py` |

Run focused tests while iterating. Full gate is listed in [../AGENTS.md](../AGENTS.md).

---

## Subsystem agent guides

Deeper constraints live next to the code:

| Path | Scope |
| --- | --- |
| [../src/analytics_platform/ingestion/AGENTS.md](../src/analytics_platform/ingestion/AGENTS.md) | Capture, bulk, transactions, logging |
| [../src/analytics_platform/semantics/AGENTS.md](../src/analytics_platform/semantics/AGENTS.md) | Definitions, runner, no product-specific calculations |
| [../src/analytics_platform/mcp_adapter/AGENTS.md](../src/analytics_platform/mcp_adapter/AGENTS.md) | Tool boundaries, errors, parity with services |
| [../scripts/AGENTS.md](../scripts/AGENTS.md) | Fixtures, parity scripts, secrets |
| [research/AGENTS.md](research/AGENTS.md) | Research quality, parity doc rules |

---

## Common workflows

### Something is broken

1. Reproduce with a **focused pytest** or the smallest API/script call.
2. Route using the table above; read the **subsystem AGENTS.md**.
3. Trace: HTTP/MCP adapter → service → compiler/query → models.
4. Fix in the **service** unless the bug is purely adapter validation.
5. Add or tighten a test that would have caught the regression.
6. Update the **nearest doc** only if the contract or responsibility changed.

### Add or change a metric / report

1. Use skill [adding-april-metrics](../.agents/skills/adding-april-metrics/SKILL.md).
2. If June-related, check [research/june-feature-parity.md](research/june-feature-parity.md) for gap status; research before new report types.
3. Prefer extending **generic** `ReportType` + configuration over product-named code.
4. Update [metric-reference.md](metric-reference.md) when behavior ships.
5. Ensure dashboard API, demo, and MCP use [semantics/reporting.py](../src/analytics_platform/semantics/reporting.py) — no parallel math in MCP or templates.

### Add MCP exposure for existing behavior

1. Read [mcp_adapter/AGENTS.md](../src/analytics_platform/mcp_adapter/AGENTS.md).
2. Add a thin tool in [mcp_adapter/server.py](../src/analytics_platform/mcp_adapter/server.py) calling an existing service.
3. Extend [mcp_adapter/schemas.py](../src/analytics_platform/mcp_adapter/schemas.py) and `tests/mcp_adapter/`.

### Change the event envelope or ingestion

1. [event-contract.md](event-contract.md) + [ingestion/AGENTS.md](../src/analytics_platform/ingestion/AGENTS.md).
2. Update [ingestion/contracts.py](../src/analytics_platform/ingestion/contracts.py) and [ingestion/service.py](../src/analytics_platform/ingestion/service.py).
3. Migration only if persistence changes; run `makemigrations --check --dry-run`.

### Documentation-only change

- **Implemented behavior:** cite code/tests; update architecture, data-model, or metric-reference.
- **Future / June gaps:** research/ only until code exists; follow [research/AGENTS.md](research/AGENTS.md).