# Semantic query service design

## Role in the stack

April stores generic events and reviewed semantic definitions such as
`supervisor_assistance` or `active_contact_center_accounts`. This document
describes the **query compiler and semantic services** that execute published
behavior and audience conditions in PostgreSQL.

Report composition, dashboard execution, HTTP and MCP adapters, and staff demo UI
live in `semantics/reporting.py` and are documented in `docs/semantic-reporting.md`.
Those layers call the services below; they do not duplicate condition compilation.

## Goals

- Translate published behavior conditions into PostgreSQL event queries.
- Translate published audience conditions into PostgreSQL group-profile queries.
- Resolve definitions only inside the caller's project and compatible product scope.
- Calculate behavior usage and current-state feature adoption.
- Preserve strict JSON types, missing-versus-null behavior, query limits, and
  sanitized errors.
- Keep the compiler generic; Contact Center names remain configuration.

## Out of scope for this layer

- Defining report types or dashboard layout (see `docs/semantic-reporting.md`).
- Historical audience reconstruction at period boundaries for semantic reporting.
- Arbitrary SQL or caller-supplied field names outside the condition grammar.
- Persisting calculated metric results.

HTTP, MCP, and frontend adapters are implemented elsewhere but depend on this layer
for compiled behavior and audience filtering.

## Approaches considered

### Compile conditions to database expressions — chosen

Compile `all`, `any`, `not`, and leaf predicates to Django/PostgreSQL expressions.
PostgreSQL performs the filtering and aggregation without loading event rows into
Python. This supports the complete condition grammar and is suitable for production
data volumes.

### Lower conditions to existing structured event filters

This would reuse `query_events` directly, but its filters are a flat AND-list. It
cannot correctly represent OR and NOT conditions such as the seeded supervisor
assistance behavior.

### Evaluate matching rows in Python

This would reuse the pure condition evaluator but would require loading bounded
event sets into memory. Row limits could make analytics incomplete, so this is not
appropriate for trusted metrics.

## Query compiler

The compiler in `semantics/query_compiler.py` produces a Django `Q` predicate plus
any safe expression aliases needed to read JSON paths. It has two entry points:

- event conditions support `event`, `distinct_id`, `properties.*`, and `groups.*`;
- group-profile conditions support `group.*`.

Using an unsupported path for the target produces a sanitized configuration error.
This means a published behavior cannot silently apply a current group property to
historical events, and an audience cannot accidentally query event fields.

Operators retain the existing evaluator semantics documented in
`docs/semantic-condition-engine.md`:

- equality and membership use strict JSON types;
- missing properties do not match equality, inequality, membership, or numeric
  comparisons;
- `exists` matches a present key even when its value is JSON null;
- numeric comparisons require an actual JSON number;
- `not` negates the complete child condition, including its missing-value behavior.

The compiler never interpolates paths or values into raw SQL. Dynamic JSON keys are
passed through Django expressions and query parameters.

## Definition resolution

The service accepts definition keys rather than condition JSON supplied by the
caller. It resolves only `published` definitions in the selected project.

Product resolution is explicit. A request supplies a product key, and April first
looks for that product's definition. A project-wide definition is a permitted
fallback. Ambiguous or missing definitions fail with a sanitized error.

A feature must point to a published behavior. An audience must have the requested
group type as its `object_type` and must be either in the same product scope or
project-wide.

## Services

Implementation: `semantics/services.py`.

### Behavior usage

`query_behavior_usage` receives a project, product key, behavior key, period, and
optional group type. It returns:

- event count;
- distinct actor count;
- optional distinct group count;
- the resolved definition identity and exact time window.

Reserved profile events remain excluded.

### Feature adoption

`analyze_feature_adoption` receives a project, product key, feature key, audience
key, period, group type, and result limit.

The denominator is the number of current `GroupProfile` records matching the
published audience. The numerator is the subset of those group keys with at least
one matching feature-behavior event during the period. The response makes this
basis explicit as `current_group_profile` and returns bounded adopting and eligible
group lists, event depth, and the adoption percentage.

Current state is intentional for this phase. It must not be presented as historical
period-end entitlement. Historical adoption will later reuse immutable
`$groupidentify` history with a clearly different state basis.

The reporting runner may call these services directly or apply equivalent compiled
filters as part of a larger report calculation.

## Limits and failures

- Existing 366-day query windows remain in force.
- Returned group lists use the existing 1–200 limit.
- Adoption refuses populations above the existing bounded group-analysis limit
  rather than returning a partial rate.
- Invalid, unpublished, cross-project, or incompatible definitions produce
  `AnalyticsInputError` without leaking SQL or internal exceptions.

## Verification

Tests in `tests/semantics/` cover logical operators, strict types, JSON null versus
missing, nested property paths, scope resolution, unpublished definitions, behavior
counts, adoption numerator and denominator, current-state labeling, population
limits, and query-count regressions. Cross-layer dashboard and MCP tests assert that
report execution uses the same compiled semantics.

## Current boundary

**Implemented:** condition evaluation in Python (`semantics/conditions.py`);
compilation to PostgreSQL for published behaviors and current group-profile
audiences; `query_behavior_usage` and `analyze_feature_adoption`; integration with
the generic reporting runner and analytics group services for reports that need
funnels or structured group analysis.

**Deferred:** historical audience and entitlement evaluation for semantic reporting
(for example period-end profile state for adoption denominators); persisting metric
results; letting callers supply ad hoc condition JSON at query time instead of
published definition keys.