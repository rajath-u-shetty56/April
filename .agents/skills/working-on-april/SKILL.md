---
name: working-on-april
description: Use when implementing, reviewing, debugging, documenting, or planning changes in the April repository, especially ingestion, event catalogs, groups, semantic reporting, dashboards, analytics queries, MCP tools, mock data, or June-inspired SaaS analytics.
---

# Working on April

## Establish the current truth

1. Read the nearest `AGENTS.md`, including the root guide and any guide inside the area being changed.
2. Inspect `git status`, the active branch, and recent commits. Preserve unrelated changes.
3. Read only the relevant architecture documents routed below.
4. Verify claims in code, migrations, routes, and tests. Documentation describes intent but may lag.

## Route by task

| Task | Read first |
| --- | --- |
| Overall architecture or models | `docs/architecture.md`, `docs/data-model.md` |
| Event ingestion or credentials | `docs/event-contract.md`, `docs/ingestion-credentials-decision.md` |
| Analytics query behavior | `docs/semantic-query-service.md` |
| Semantic definitions or dashboards | `docs/semantic-reporting.md`, `docs/semantic-condition-engine.md` |
| SaaS onboarding and configuration | `docs/customer-onboarding-and-semantic-configuration.md` |
| June comparison or product direction | `docs/research/june-platform-research.md` |
| Mock or comparison datasets | `scripts/AGENTS.md` and the target script |

## Protect the product boundary

April is a generic B2B SaaS analytics platform. Preserve the generic event foundation and express
product meaning through semantic configuration. Product-specific fixtures and dashboards are
examples, not shared platform requirements.

Before adding a model, metric, endpoint, or MCP tool, ask:

- Can the existing event, group, property, or semantic model express it?
- Can a generic report type plus configuration answer it?
- Will the dashboard and MCP use the same deterministic service?
- Are the population, denominator, time basis, and reliability limits explicit?

Do not let an LLM invent semantic definitions, identity links, eligibility, or metric formulas.
Keep raw observations, configured business meaning, deterministic calculations, and LLM explanation
as separate layers.

## Implement and verify

For behavior changes, write a failing focused test first. Keep adapters thin and place reusable rules
in services. Update the nearest architecture document when a contract or responsibility changes.
When external prior art influences a decision, record confirmed behavior, inference, and April's
choice separately; public behavior is not proof of private implementation.

Run focused checks while iterating. For a completed cross-layer change, run the repository's full
Ruff, Django system, migration-drift, and pytest checks listed in the root `AGENTS.md`. Report the
commands and observed outcomes; do not claim unrun checks passed.
Also report the files changed, architectural decisions, and known limitations.
