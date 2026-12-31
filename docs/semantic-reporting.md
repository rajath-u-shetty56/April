# Semantic reporting

April's reporting layer turns published SaaS semantics into reusable report and
dashboard definitions. It avoids product-specific query code: Contact Center is
configured through seed data, while the runner understands only generic report
types.

## Report types

See the [metric reference](metric-reference.md) for formulas, populations, time rules, and examples.

- `kpi`: one aggregate value for a behavior.
- `trend`: a behavior metric grouped by day, week, or month.
- `power_usage`: distribution of distinct active days among active users or groups.
- `ranking`: accounts or another group type ordered by behavior usage.
- `feature_adoption`: eligible groups versus groups that used a feature.
- `feature_audit`: multiple configured features compared in one adoption table.
- `funnel`: ordered correlated event steps using the existing funnel engine.
- `activation`: an unordered checklist of configured behaviors that eligible groups should complete.
- `retention`: periodic repeat-usage cohorts or first-seen cohorts and the percentage
  seen again in later periods.
- `engagement`: eligible groups classified as power, active, light, or dormant from configured
  event-count or distinct-active-day thresholds. The Contact Center demo uses active days so
  repeated activity on one busy day does not by itself place an account in the
  high-frequency usage tier. This tier is an April classification, not June's
  power-company distribution curve.
- `period_comparison`: group usage changes between two equal windows, including newly active,
  declined, and inactive signals.
- `slipping_away`: eligible groups with meaningful earlier activity but no recent activity.
- `seat_utilization`: distinct active users compared with a licensed-seat group property.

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

It is a generic renderer for the supported report types. It does not contain
Contact Center queries or mock metric values in the frontend. The Contact Center
configuration currently presents four sections: product health, progression and
repeat usage, usage tiers and feature adoption, and accounts needing attention.

Account names in ranking, risk, and comparison reports link to a
staff-only account-health page. Its configuration lives in the dashboard definition
and combines the existing semantic reports with per-account feature usage; it does
not introduce a separate health-score model or product-specific query path.

Account retention starts with groups active in one interval. User retention starts
with users when they first perform the configured behavior. Both measure whether the
same identifiers appear again later; neither is subscription retention. Engagement,
slipping-away, seat-utilization, and comparison reports use the configured audience's
current group-profile state. Behavioral risk signals do not establish churn,
cancellation, or causation.

The generic `seat_utilization` report remains available when a product has an authoritative
licensed-seat property. It is intentionally absent from the Contact Center demo because the
available Helpdesk staff limit is not a confirmed Contact Center seat entitlement.

## MCP tools

`discover_semantic_reporting` lists published reports, their configurations, and dashboards,
optionally for one product. `run_semantic_dashboard` executes the same `execute_dashboard()`
service used by the HTTP endpoint. `run_semantic_report` executes one focused trusted report and
accepts the same optional `dashboard_key` plus `profile_filters` pair as the dashboard runner when
you need dashboard-scoped group filters on a single report. `get_account_health` returns the same
account-level evidence and deterministic health classification shown by the UI. The MCP therefore
uses the same calculations as the dashboard instead of maintaining a parallel analytics
implementation. Analytics MCP tools, the dashboard results API, and the account health page apply
a configured per-statement timeout, a total time limit per request, and a response-size bound through the shared analytics execution
helpers. The HTTP endpoints return 400 when a limit is exceeded.

If one dashboard report has invalid input or configuration, its entry contains `data: null` and
`error.message` while the other reports still run. Exceeding a limit fails the whole dashboard.

The internal dashboard supports date presets and current-profile filters configured by the
dashboard definition. Contact Center currently exposes customer segment, plan, and entitlement
status. Filters scope every report in the dashboard, including KPIs, retention, activation,
feature adoption, funnels, and risk signals. They select groups by their current profile and do
not change a funnel's own `state_basis`; a filtered funnel reports both bases, the second as
`dashboard_filter_state_basis`. The page offers at most 200 text values per filter property.

`groups` in a dashboard result describes only the groups that appear in its report rows.

Dashboard discovery lists configured `filter_properties` when present. Pass an optional
`profile_filters` object to `run_semantic_dashboard`, for example
`{"segment": "enterprise"}`. The HTTP result endpoint accepts the same object as a JSON
query parameter. Both invoke the shared dashboard runner, which applies exact matches against
current group profiles. Use the same project, product, dashboard, period, limit, and filters
when comparing results or following up from a filtered dashboard. An MCP call does not
automatically inherit the state of an open dashboard.


## Current boundary

There is no remote end-user authentication model or final customer-facing
frontend yet. Automated anomaly detection, notifications, and historical audience
denominators remain separate future phases. Dashboard reports
are calculated synchronously on each request; caching and background materialization
have not been introduced for the demo.
