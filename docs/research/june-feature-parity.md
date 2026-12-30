# June feature and metric parity

Last reviewed: December 30, 2026

## Purpose

This document records **per-feature research** for April's June-aligned product direction. It
complements the narrative synthesis in [June platform research](june-platform-research.md). Use it
to decide backlog order; do not treat inference as April requirements until promoted into
`docs/metric-reference.md` or `docs/architecture.md` **after** implementation is verified in code
and tests.

June's standalone product wound down in August 2025; many `help.june.so` articles now return 404.
Where the help center is unavailable, this note cites changelogs, first-party blogs, Segment's
destination documentation, and archived secondary summaries. Each section separates **confirmed**,
**inference**, and **April status**.

## Summary matrix

| Capability | April status | Primary April surface |
| --- | --- | --- |
| Active users / companies | Implemented | `trend`, `kpi` |
| New users / companies | Implemented | `trend` (`cohort_mode: first_seen`) |
| User / company retention | Implemented | `retention` |
| Power users / companies | Implemented | `power_usage` |
| Feature adoption | Implemented | `feature_adoption` |
| Feature audit | Implemented | `feature_audit` |
| Funnel | Implemented | `funnel`, semantic wrapper |
| Activation (milestones) | Implemented | `activation` |
| Slipping away | Implemented | `slipping_away` |
| Period usage change | Implemented | `period_comparison` |
| Engagement tiers | Implemented (April-specific) | `engagement` |
| Seat utilization | Implemented | `seat_utilization` |
| Group / account ranking | Implemented | `ranking` |
| Account health composition | Partial | `get_account_health`, demo UI |
| Stickiness ratios (DAU/WAU, DAU/MAU, WAU/MAU) | Gap | — |
| Feature retention template | Partial | Configurable via `retention` |
| Sign-up / onboarding template pack | Partial | `funnel` + `activation` seeds |
| Explorer report (feature comparison) | Gap | — |
| Activation explorer (retention correlation) | Gap | — |
| Benchmarks / interpretation layer | Gap | — |
| Computed traits | Gap | — |
| Event and audience alerts | Gap | — |
| Live activity feed | Gap | — |
| User / company profile pages | Partial | Account health only |
| Auto-generated dashboard on connect | Gap | Seeds / `configure_pm_dashboard` |
| Customer portal / embed API | Gap | — |
| CRM sync (HubSpot, Salesforce, Attio) | Gap | — |
| Source adapters (Segment, SDK, PostHog-style) | Partial | Ingestion API; PostHog mock script |
| Page / screen events as first-class | Partial | Any event name; no `page` type |
| June AI / SQL Explorer | By design different | Bounded MCP tools |
| Most engaged users / companies | Partial | `ranking` (verify templates) |

---

## Core report templates

### Active users and active companies

**Confirmed.** June counted distinct users or companies performing selected actions in a period.
The meaningful activity event and audience were configurable. Identify-only traffic did not count
as product usage.

Sources: [Active users](https://help.june.so/en/articles/5978684-active-users),
[Active companies](https://help.june.so/en/articles/5982555-active-companies) (help URLs may 404);
[b2b+active-users benchmarks](https://www.june.so/benchmarks/b2b+active-users) (Nov 2023 sample).

**April status:** **Implemented** — `ReportType.TREND` and `KPI` with behavior keys and
`distinct_id_count` / `distinct_group_count`. See `docs/metric-reference.md` (Activity).

**April decision:** No separate report type required if templates expose DAU/WAU/MAU buckets via
`trend` interval configuration.

---

### New users and new companies

**Confirmed.** A user was "new" when they performed a selected action for the first time; default
could be first observed event but was configurable.

Source: [New users](https://help.june.so/en/articles/5983110-new-users) (may 404).

**April status:** **Implemented** — `trend` with `cohort_mode: first_seen`. Company "new" uses
group type + first qualifying behavior in history.

**April decision:** Distinguish first dataset appearance from first **meaningful** use via behavior
configuration (already supported).

---

### User retention and company retention

**Confirmed.** Retention used configurable entry and returning conditions, user or company object,
and cohort tables with chosen cadence (daily / weekly / monthly). Company retention required group
tracking.

Sources: [User retention](https://help.june.so/en/articles/5978485-user-retention),
[Company retention](https://help.june.so/en/articles/5983047-company-retention) (help may 404);
[How to improve user retention](https://help.june.so/en/articles/6819735-how-to-improve-user-retention)
(2022, cohort best practices).

**April status:** **Partial** — `retention` with `first_seen` and `active_period` modes, separate
return behavior, and user or group entity. Intervals are **week** and **month** only (no daily
cadence yet).

**April decision:** Add `day` interval if product templates require daily cohorts.

---

### Power users and power companies

**Confirmed.** Power analysis used the **distribution of distinct active days** in a week or month,
not raw event volume alone. Activity event and audience were selectable.

Sources: [Power users](https://help.june.so/en/articles/5982196-power-users),
[Power companies](https://help.june.so/en/articles/5992311-power-companies) (may 404).

**April status:** **Implemented** — `power_usage` over trailing complete UTC days.

**Inference.** June "power companies" and "power users" were the same measure at different objects.

**April decision:** Keep one generic `power_usage` report; configure object via user vs group scope.

---

### Stickiness ratios (DAU/WAU, DAU/MAU, WAU/MAU)

**Confirmed.** June's active-users template exposed headline stickiness ratios: DAU÷WAU, DAU÷MAU,
WAU÷MAU, with qualitative targets in marketing content (for example ~60% WAU/MAU for B2B weekly
products). June also published benchmark content for DAU/MAU tiers.

Sources:
[FullStory vs June (active template)](https://www.june.so/blog/fullstory-vs-june-how-does-this-alternative-stack-up)
(2022); [DAU blog](https://www.june.so/blog/daily-active-users-dau-definition-how-to-calculate-growth-strategies);
[Reveal case study](https://www.june.so/customer-stories/reveal) (WAU/MAU > 60% goal);
[Stickiness benchmark](https://help.june.so/en/articles/4752354-stickiness-benchmark) (may 404).

**April status:** **Gap.** April can compute active counts per period via `trend`/`kpi` but has no
first-class stickiness report or dashboard section that divides two active counts for the same
population and window.

**April decision (backlog):** Prefer a small generic report type or validated `kpi` configuration
pack (numerator/denominator behaviors + intervals) rather than three hard-coded ratios. Record
formulas in `metric-reference.md` when implemented.

---

### Feature adoption (feature report)

**Confirmed.** One logical feature could map to multiple events or page views. Reports showed users
or companies with at least one use, total usage, and audience scoping.

Source: [Feature report](https://help.june.so/en/articles/5982606-feature-report) (may 404);
[CommandBar case study](https://www.june.so/customer-stories/commandbar).

**April status:** **Implemented** — `FeatureDefinition` + `feature_adoption`; denominator uses
`current_group_profile` audience basis unless extended.

---

### Feature audit

**Confirmed.** Ranked cross-feature view: adoption breadth, relative popularity, and frequency vs
active days. June fixed a bug where denominators incorrectly used all users instead of the selected
event population.

Sources: [Feature audit](https://help.june.so/en/articles/5978280-feature-audit) (may 404);
[Feature retention changelog](https://changelog.june.so/changelogs/feature-retention-template) (May
2021, audit bugfix note).

**April status:** **Partial** — `feature_audit` supports popularity and active-day frequency when
`feature_population_behavior_key` and `activity_behavior_key` are configured. The Contact Center PM
seed and demo dashboards ship adoption-only audits until those keys are added to the template.

---

### Feature retention

**Confirmed.** June added a **feature retention template** (May 2021) distinct from general
retention: cohorts enter on first feature interaction and return on feature (or core) actions over
time. PM workflows used feature retention curves for launch follow-up.

Sources: [Feature retention changelog](https://changelog.june.so/changelogs/feature-retention-template);
[CommandBar case study](https://www.june.so/customer-stories/commandbar); [Feature requests
blog](https://www.june.so/blog/how-to-manage-product-feature-requests) (mentions Feature & User
Retention reports).

**April status:** **Partial.** `retention` supports entry and return behavior keys per entity; no
dedicated template or report type named feature retention.

**April decision (backlog):** Add PM template presets (documentation + seed keys) before a new
report type unless configuration is too error-prone in practice.

---

### Funnel

**Confirmed.** Ordered steps, conversion from prior step and from start, drill-down to stuck users
or companies.

Source: [Funnel report](https://help.june.so/en/articles/5978640-funnel) (may 404);
[Finding activation milestones guide](https://www.june.so/guides/finding-activation-milestones)
(onboarding = funnel when steps are ordered and fast).

**April status:** **Implemented** — generic `analyze_group_funnel` + semantic `funnel` report.

---

### Activation (milestones / checklist)

**Confirmed.** June distinguished **funnel** (ordered onboarding) from **activation** (unordered
milestones, often 7–10 days). Milestones could combine multiple events and frequency thresholds per
step.

Sources: [Funnel or activation](https://help.june.so/en/articles/7330591-funnel-or-activation-report)
(may 404); [Finding activation milestones](https://www.june.so/guides/finding-activation-milestones)
(Mar 2024); [SaaSFrame activation UI capture](https://www.saasframe.io/examples/june-report) (Signed
up → Setup → Used → Aha!, Nov 2023).

**April status:** **Implemented** — `activation` with milestones, optional entry window.

**Inference.** June UI also showed "struggling" and "hottest" user lists beside milestone funnels;
April returns structured evidence lists in reports but does not mirror every list UX.

---

### Sign-up conversion

**Confirmed.** June marketed sign-up conversion funnels as part of auto-generated templates
(SaaSTracker summary). Public material is mostly **generic funnel analysis** plus growth advice, not
a separate calculation engine. June's own signup flow was tracked as a multi-step funnel in product
analytics UI.

Sources: [Funnel analysis blog](https://www.june.so/blog/funnel-analysis-improve-conversions-examples);
[Improve sign-up conversion](https://help.june.so/en/articles/5562053-how-to-improve-your-sign-up-conversion-rate)
(growth tactics, not a metric spec); TechCrunch 2021 on template library including acquisition funnel.

**April status:** **Partial** — same as ordered `funnel` with signup-step behaviors; no packaged
"sign-up conversion" template on connect.

**April decision (backlog):** Template pack only (behaviors + funnel report definitions), not a new
metric primitive.

---

### Slipping-away users and companies

**Confirmed.** Reports listed users or companies that stopped performing selected core actions for a
configured inactivity period; window should match product cadence.

Sources: [Slipping-away companies](https://help.june.so/en/articles/5982956-slipping-away-companies)
(may 404); [How June uses June](https://www.june.so/blog/how-june-uses-june) (weekly outreach);
SaaSTracker feature list.

**April status:** **Implemented** — `slipping_away` at **group** scope with current-profile
audiences. There are no user profiles yet, so June-style user slipping-away requires a future user
profile model or distinct-id audiences with documented limits. Eligibility uses **current** group
profile unless historical basis is added platform-wide.

---

### Most engaged users and companies

**Confirmed.** June reported users or companies with the highest interaction counts on selected
features.

Source: [Most engaged](https://help.june.so/en/articles/5978547-most-engaged-users-companies) (may
404).

**April status:** **Partial** — `ranking` by event or actor counts; verify default PM templates
expose user- and company-level "most engaged" views for feature behaviors.

---

### Period comparison / usage change

**Confirmed.** June users compared activity across weeks (blog workflows, Slack digests). Not always
a separate branded report; often active users + retention + slipping-away together.

**April status:** **Implemented** — `period_comparison` and KPI previous-period compare.

---

### Engagement tiers vs power curve

**Confirmed.** June emphasized **power curve** (distribution of active days). June did not document
identical power/active/light/dormant tier labels in first-party help reviewed here.

**April status:** **Implemented (April extension)** — `engagement` tiers are documented as an April
classification, not a confirmed June clone (`docs/semantic-reporting.md`).

**April decision:** Keep tiers; document separately from June power usage in all customer-facing
copy.

---

### Seat utilization / active seats

**Confirmed.** June surfaces active seats on company profiles and in computed traits (14-day
windows in help examples). HubSpot workflows combined active seats with subscription traits.

Sources: `june-platform-research.md` §14–17; [HubSpot workflows](https://help.june.so/en/articles/8360978-powering-hubspot-workflows) (may 404).

**April status:** **Implemented** — `seat_utilization`; Contact Center demo may omit when license
property is not authoritative (`docs/semantic-reporting.md`).

---

## Exploration and interpretation

### Explorer report (feature comparison)

**Confirmed.** June changelog (Jun 3, 2022) introduced a savable **explorer report** for questions
such as comparative feature usage across audiences (for example paid users signing up with Google
vs Slack).

Source: [Introducing the explorer report](https://changelog.june.so/changelogs/introducing-the-explorer-report).

**April status:** **Gap** — no equivalent saved comparison report; generic `query_events` / MCP
tools require manual composition.

**April decision (backlog):** Defer until stress tests show a recurring pattern; may be MCP workflow
rather than a new report type.

---

### Activation explorer (correlation with retention)

**Confirmed (inference heavy).** Secondary descriptions position an "activation explorer" as
helping find early behaviors correlated with retained users before defining milestones. June's
public **explorer changelog** describes feature comparison, not statistical correlation. Growth
content describes manual correlation analysis (10–20 candidate behaviors).

Sources: SaaSTracker feature breakdown; [Activation playbook](https://www.june.so/blog/activation-playbook);
[Building a modern growth function](https://www.june.so/blog/building-a-modern-growth-function-with-darius-contractor-june-templates).

**April status:** **Gap** — April has configurable `activation` but no exploratory correlation tool.

**April decision (backlog):** Treat as **research / data science workflow**, not a trusted metric.
Optional offline analysis or future assisted suggestion pipeline; do not silently auto-publish
behaviors.

---

### Benchmarks and interpretation

**Confirmed.** June published benchmarks and guidance (stickiness, retention, feature adoption)
separate from raw calculations.

Sources: [Stickiness benchmark](https://help.june.so/en/articles/4752354-stickiness-benchmark),
[Retention benchmark](https://help.june.so/en/articles/5508221-user-retention-benchmark),
[Feature adoption guidance](https://help.june.so/en/articles/5426722-how-to-improve-feature-adoption)
(may 404); [b2b+active-users benchmarks](https://www.june.so/benchmarks/b2b+active-users).

**April status:** **Gap** — April returns evidence and presentation hints; no benchmark comparison
layer.

**April decision (backlog):** Configuration (targets per project) over hard-coded industry stats.

---

### June AI and SQL Explorer

**Confirmed.** Natural language to SQL over ClickHouse schema; fallback when templates insufficient.
June positioned AI as auxiliary to deterministic templates.

Sources: [June AI announcement](https://www.june.so/blog/june-ai-2-more-things);
[SQL Explorer](https://help.june.so/en/articles/7229521-how-to-use-sql-to-explore-your-data-in-june)
(may 404).

**April status:** **By design different** — MCP selects bounded tools; no arbitrary SQL.

**April decision:** Maintain parity on **trusted metrics**, not on SQL escape hatch. Re-evaluate if
a recurring question class fails MCP composition tests.

---

## Profiles, traits, and enrichment

### User and company profiles

**Confirmed.** June provided profile pages with traits, activity feed, feature adoption context, and
CRM fields. CS workflows drilled into individual users from retention and new-user reports.

Sources: [Track companies](https://help.june.so/en/articles/6789004-how-to-track-companies-in-june)
(Dec 2024); [Finding activation milestones](https://www.june.so/guides/finding-activation-milestones)
(profile inspection); SaaSTracker "Company profiles".

**April status:** **Partial** — `get_account_health` + staff account-health demo; no full user
profile product or immutable activity feed UI.

---

### Computed traits

**Confirmed.** June derived traits from events (counts, active seats in window, first/last seen,
booleans) and recalculated **daily** for audiences, reports, and CRM. Also shipped built-in traits
such as `june_is_professional_email` from identify email domains.

Sources: `june-platform-research.md` §14 citing
[Computed traits](https://help.june.so/en/articles/8394436-computed-traits) (404 Dec 2026);
[Professional email trait](https://help.june.so/en/articles/10159970-how-does-the-june_is_professional_email-trait-work)
(Nov 2024).

**April status:** **Gap** — on-demand metrics only; group profiles updated via `$groupidentify` at
ingestion.

**April decision (backlog):** Add materialized computed traits only after on-demand semantics and
SDK traffic justify cost; reuse behavior definitions as the source expression.

---

## Operations: alerts, feeds, connect experience

### Event notifications and audience alerts

**Confirmed.** Event milestones to Slack; audience entry/exit alerts on schedules (daily / weekly /
monthly). Use cases: churn-risk, incomplete milestone sequences within seven days.

Sources: `june-platform-research.md` §15;
[Event notification use cases](https://help.june.so/en/articles/5682247-event-slack-notification-use-cases)
(may 404); [How audiences work](https://help.june.so/en/articles/8053235-how-audiences-work) (may
404).

**April status:** **Gap.**

**April decision (backlog):** Deterministic event + audience-transition alerts before anomaly
detection.

---

### Live activity feed

**Confirmed.** Segment setup docs reference "View live feed" for verifying ingestion; June marketed
real-time visibility of events.

Source: [How to connect Segment](https://help.june.so/en/articles/4804643-how-to-connect-segment)
(Aug 2023).

**April status:** **Gap** — ingestion logs rejections; no customer live feed UI.

---

### Auto-generated dashboard on data connect

**Confirmed.** On Segment connect, June auto-generated reports: active users, retention, new users,
power users; expanded template set included company metrics, feature reports, funnels, slipping
away (SaaSTracker, TechCrunch 2021, [How June uses June](https://www.june.so/blog/how-june-uses-june)).

**April status:** **Gap** — manual seeds and `configure_pm_dashboard`; no connect-time automation.

**April decision (backlog):** Tie to onboarding doc flow: discover catalog → suggest semantics →
publish `configure_pm_dashboard` package.

---

## Customer-facing sharing and CRM

### Customer portal, public dashboards, embed API

**Confirmed.** Shared dashboards filtered to one workspace/company; password protection; text blocks
(Mar 2025 customer portal changelog). Embed API and UI embedding for customer-facing usage
dashboards (Oct 2024 embedded dashboards changelog; Jan 2025 SQL embed UI parity).

Sources: [Customer portal changelog](https://changelog.june.so/changelogs/customer-portal) (Mar 7,
2025); [Embedded dashboards changelog](https://changelog.june.so/changelogs/embedded-dashboards)
(Oct 25, 2024); `june-platform-research.md` §19.

**April status:** **Gap** — staff demo only; no end-customer auth or embed tokens.

**April decision:** Defer until internal MCP and dashboard bootstrap are solid; requires strong
group-scoped auth design.

---

### CRM integrations

**Confirmed.** Sync traits to HubSpot, Salesforce, Attio; computed usage fields drive workflows and
PQL-style properties.

Sources: `june-platform-research.md` §17 (help URLs may 404).

**April status:** **Gap.**

---

## Data ingestion and normalization

### April SDK and Segment-style sources

**Confirmed.** June accepted Segment (track, identify, group, page), own SDKs, RudderStack,
Freshpaste per SaaSTracker; normalized into generic events/users/companies. PostHog published an
open-source June destination (see `june-platform-research.md` §2).

Sources: [Segment destination docs](https://www.twilio.com/docs/segment/connections/destinations/catalog/june);
[How to connect Segment](https://help.june.so/en/articles/4804643-how-to-connect-segment).

**April status:** **Partial** — canonical envelope and ingestion API; PostHog mock export for
validation only; **no April SDK** or Segment destination yet.

**April decision (backlog):** April SDK first; adapters map into the same envelope and behaviors,
not parallel metric definitions.

---

### Page / screen events

**Confirmed.** Segment `page` calls became `pageview` events in June.

Source: Segment June destination documentation.

**April status:** **Partial** — producers may send `page_view` as a track-style event name; April has
no separate page schema or autotracking.

---

## Account health

**Confirmed.** June CS motion combined usage trends, slipping-away, feature adoption, and CRM
subscription fields; no single universal health-score formula in public docs.

**April status:** **Partial** — `get_account_health` composes configured dashboard evidence with
deterministic precedence rules (`docs/metric-reference.md`).

**April decision:** Keep explainable composition; avoid opaque scores.

---

## How to use this document

1. Pick a **Gap** or **Partial** row for implementation.
2. If the row needs a new calculation, follow [Adding April metrics](../../.agents/skills/adding-april-metrics/SKILL.md).
3. After shipping, update `docs/metric-reference.md` and tests—not this file alone.
4. Re-run research when adding CRM, portals, or computed traits; June help links may stay dead.

## Related documents

- [June platform research](june-platform-research.md) — narrative research and recommendations
- [Semantic reporting](../semantic-reporting.md) — implemented report types
- [Metric reference](../metric-reference.md) — formulas for implemented reports
- [Customer onboarding](../customer-onboarding-and-semantic-configuration.md) — target setup flow