# Semantic query service design

## Intent

April already stores generic events and can define business concepts such as
`supervisor_assistance` or `active_contact_center_accounts`. The next step is to
execute those published definitions against PostgreSQL so reports can ask for a
feature or audience by stable key instead of rebuilding raw event filters.

This phase is backend-only. It creates the reusable query layer needed by later
report definitions, MCP tools, APIs, and dashboards.

## Goals

- Translate published behavior conditions into PostgreSQL event queries.
- Translate published audience conditions into PostgreSQL group-profile queries.
- Resolve definitions only inside the caller's project and compatible product scope.
- Calculate behavior usage and current-state feature adoption.
- Preserve strict JSON types, missing-versus-null behavior, query limits, and
  sanitized errors.
- Keep the compiler generic; Contact Center names remain configuration.

## Non-goals

- Report and dashboard models.
- HTTP or MCP tools.
- Frontend work.
- Historical audience reconstruction.
- Arbitrary SQL or user-provided field names outside the condition grammar.
- Saving calculated results.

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

The compiler produces a Django `Q` predicate plus any safe expression aliases
needed to read JSON paths. It has two entry points:

- event conditions support `event`, `distinct_id`, `properties.*`, and `groups.*`;
- group-profile conditions support `group.*`.

Using an unsupported path for the target produces a sanitized configuration error.
This means a published behavior cannot silently apply a current group property to
historical events, and an audience cannot accidentally query event fields.

Operators retain the existing evaluator semantics:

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

## Limits and failures

- Existing 366-day query windows remain in force.
- Returned group lists use the existing 1–200 limit.
- Adoption refuses populations above the existing bounded group-analysis limit
  rather than returning a partial rate.
- Invalid, unpublished, cross-project, or incompatible definitions produce
  `AnalyticsInputError` without leaking SQL or internal exceptions.

## Verification

Tests will cover every logical operator, strict types, JSON null versus missing,
nested property paths, scope resolution, unpublished definitions, behavior counts,
adoption numerator and denominator, current-state labeling, population limits, and
query-count regressions. The complete suite, lint, and migration-drift checks must
pass before the phase is complete.

## Implemented boundary

The compiler and semantic service now execute behavior usage and current-state
feature adoption in PostgreSQL. They do not yet reconstruct historical audience
state, define reports, expose MCP or HTTP tools, save calculated results, or render
dashboards.
