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

## Current boundary

There is no HTTP endpoint, MCP tool, or final dashboard frontend yet. Retention,
anomaly detection, notifications, and historical audience denominators remain
separate future phases.
