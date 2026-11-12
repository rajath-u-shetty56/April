# Semantic reporting

April's reporting layer turns published SaaS semantics into reusable report and
dashboard definitions. It avoids product-specific query code: Contact Center is
configured through seed data, while the runner understands only generic report
types.

## Report types

- `kpi`: one aggregate value for a behavior.
- `trend`: a behavior metric grouped by day, week, or month.
- `ranking`: accounts or another group type ordered by behavior usage.
- `feature_adoption`: eligible groups versus groups that used a feature.
- `funnel`: ordered correlated event steps using the existing funnel engine.

Published reports are validated before use. Definitions are resolved by project
and product, with project-wide definitions as a fallback. Results are calculated
on demand and are not saved in a metric-result table.

## Dashboards

A dashboard contains ordered sections, and each section contains report keys. The
runner resolves and executes those reports for one explicit time period. This
keeps the future frontend simple: it renders structured results rather than
rebuilding analytics logic.

## HTTP result endpoint

Staff users can execute a published dashboard with:

```text
GET /api/v1/projects/{project_id}/dashboards/{dashboard_key}/results/
    ?product_key=contact_center
    &start=2026-08-15T00:00:00Z
    &end=2026-09-14T00:00:00Z
```

The period is half-open (`start <= timestamp < end`), both timestamps must include
a timezone, and the existing 366-day analytics window applies. The response keeps
the dashboard's configured section and report order.

The staff-only demo page is available at:

```text
/demo/projects/{project_id}/products/{product_key}/dashboards/{dashboard_key}/
```

It is a generic renderer for the five supported report types. It does not contain
Contact Center queries or mock metric values in the frontend.

## MCP tools

`discover_semantic_reporting` lists published reports and dashboards, optionally
for one product. `run_semantic_dashboard` executes the same `execute_dashboard()`
service used by the HTTP endpoint. The MCP therefore receives the same ordered
metrics as the UI instead of maintaining another set of analytics calculations.

## Current boundary

There is no remote end-user authentication model or final customer-facing
frontend yet. Retention, anomaly detection, notifications, and
historical audience denominators remain separate future phases. Dashboard reports
are calculated synchronously on each request; caching and background materialization
have not been introduced for the demo.
