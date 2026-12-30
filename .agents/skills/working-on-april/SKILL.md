---
name: working-on-april
description: Use when implementing, reviewing, debugging, documenting, or planning changes in the April repository, especially ingestion, event catalogs, groups, semantic reporting, dashboards, analytics queries, MCP tools, mock data, or June-inspired SaaS analytics.
---

# Working on April

## Establish the current truth

1. Read [AGENTS.md](../../../AGENTS.md) (repository entry) and [docs/README.md](../../../docs/README.md) (doc + code router).
2. Read the nearest package `AGENTS.md` for the area you will touch (ingestion, semantics, mcp_adapter, scripts, research).
3. Inspect `git status`, branch, and recent commits. Preserve unrelated changes.
4. Read only the documents routed below for your task — not the entire `docs/` tree.
5. Verify claims in models, migrations, services, routes, and tests. Documentation can lag code.

## Route by task

| Task | Read first | Primary code |
| --- | --- | --- |
| Any / orientation | [docs/README.md](../../../docs/README.md) | [src/config/urls.py](../../../src/config/urls.py) |
| Architecture or models | [architecture.md](../../../docs/architecture.md), [data-model.md](../../../docs/data-model.md) | `src/analytics_platform/*/models.py` |
| Event ingestion or credentials | [event-contract.md](../../../docs/event-contract.md), [ingestion-credentials-decision.md](../../../docs/ingestion-credentials-decision.md) | [ingestion/service.py](../../../src/analytics_platform/ingestion/service.py) |
| Generic analytics queries | [architecture.md](../../../docs/architecture.md) (Analytics), [semantic-query-service.md](../../../docs/semantic-query-service.md) | [analytics/query.py](../../../src/analytics_platform/analytics/query.py), [group_queries.py](../../../src/analytics_platform/analytics/group_queries.py) |
| Semantic definitions, dashboards, reports | [semantic-reporting.md](../../../docs/semantic-reporting.md), [semantic-condition-engine.md](../../../docs/semantic-condition-engine.md), [metric-reference.md](../../../docs/metric-reference.md) | [semantics/reporting.py](../../../src/analytics_platform/semantics/reporting.py) |
| SaaS onboarding (design) | [customer-onboarding-and-semantic-configuration.md](../../../docs/customer-onboarding-and-semantic-configuration.md) | [pm_template.py](../../../src/analytics_platform/semantics/pm_template.py), `seed_*` commands |
| June parity / backlog | [june-feature-parity.md](../../../docs/research/june-feature-parity.md) | Research first; then metric skill |
| Mock or comparison datasets | [scripts/AGENTS.md](../../../scripts/AGENTS.md), [README.md](../../../README.md) | `scripts/mock_analytics_*.py`, `tests/validation/` |
| MCP | [mcp_adapter/AGENTS.md](../../../src/analytics_platform/mcp_adapter/AGENTS.md) | [mcp_adapter/server.py](../../../src/analytics_platform/mcp_adapter/server.py) |

For **metrics** (new, changed, or vendor parity), switch to [adding-april-metrics](../adding-april-metrics/SKILL.md).

## Protect the product boundary

April is a generic B2B SaaS analytics platform. Preserve the generic event foundation; express product
meaning through semantic configuration. Seeds and demo dashboards are examples, not platform requirements.

Before adding a model, metric, endpoint, or MCP tool:

- Can the existing event, group, property, or semantic model express it?
- Can a generic report type plus configuration answer it?
- Will the dashboard and MCP use the same deterministic service?
- Are population, denominator, time basis, and reliability limits explicit?

Do not let an LLM invent semantic definitions, identity links, eligibility, or metric formulas at query time.
Separate: raw events → configured meaning → deterministic calculation → LLM explanation.

## Debug playbook

1. Reproduce with the narrowest `pytest` path or a single API/script call ([docs/README.md](../../../docs/README.md#something-is-broken)).
2. Trace adapter → service → compiler/query → model.
3. Fix services; keep views/MCP thin.
4. Add a regression test in the matching `tests/<app>/` package.

## Implement and verify

- Behavior changes: failing focused test first; migrations for schema changes.
- Update the nearest contract doc when behavior or responsibility changes.
- Research: confirmed vs inference vs April decision ([docs/research/AGENTS.md](../../../docs/research/AGENTS.md)).
- Full gate: commands in [AGENTS.md](../../../AGENTS.md#verification); report observed output only.

Hand off with: files changed, architectural decisions, known limitations, and tests/checks run.