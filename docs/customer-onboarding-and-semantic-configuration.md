# Customer onboarding and semantic configuration

Status: product design. The semantic registry, reporting runner, staff dashboard demo,
PM template command, and MCP semantic tools are implemented in code. The
customer-facing onboarding experience described below is not.

## Why this document exists

April accepts generic analytics events, but it is intended to provide useful SaaS reports such as active accounts, power users, feature adoption, retention, funnels, and slipping-away accounts.

The raw events do not contain enough information for April to understand every product automatically. For example, April may discover events called `call_connected`, `listen_started`, and `settings_opened`, but it cannot safely decide which one represents meaningful product usage or which accounts are entitled to a feature.

This document explains how April can remain generic while still understanding the business meaning of each customer's product.

## Main principle

April has two layers:

```text
April platform — shared by every SaaS product
├── Event ingestion
├── Actor and group identity (distinct_id and groups; no cross-product person graph)
├── Event and property discovery
├── Behavior condition engine
├── Audience condition engine
├── Active-user and active-account calculations
├── Adoption, retention, power-usage and funnel calculations
└── Dashboard rendering

Product configuration — different for each product
├── What counts as meaningful activity?
├── What are the product's features?
├── Which events represent each feature?
├── Which users or accounts are eligible?
├── What is the activation journey?
└── Which reports should appear on the dashboard?
```

The calculation engine stays generic. The product configuration supplies the meaning.

## What April discovers automatically

When a customer starts sending events, April can build a catalog containing:

- event names;
- event properties and their observed types;
- group types such as `account`, `workspace`, or `organization`;
- user and account identifiers;
- user and account traits;
- first-seen and last-seen timestamps;
- event frequency and account coverage;
- common event sequences and shared correlation properties.

For example, April may discover:

```text
Events
├── call_initiated
├── call_connected
├── call_ended
├── listen_started
├── whisper_started
└── call_transfer_completed

Event properties
├── call_id
├── direction
├── duration_seconds
├── product
└── version

Group type
└── account

Account traits
├── contact_center_plan
├── contact_center_status
├── segment
└── account_name
```

This discovery helps April suggest useful definitions, but it does not establish their business meaning.

## What must be configured or confirmed

April cannot safely infer the following from event names alone:

- which event represents meaningful product activity;
- which events belong to one product feature;
- which plans or account states are entitled to a feature;
- which actions define activation or retention;
- which steps form a funnel and how they are correlated;
- what makes a user or company a power user;
- whether trial, expired, internal, or test accounts belong in a report.

An administrator, product analyst, or implementation owner must confirm these meanings during setup. April may suggest definitions, but a human-approved configuration becomes the source of truth.

## Customer onboarding flow

### 1. Connect the data source

The customer installs an SDK, uses April's ingestion API, or connects another supported event source. April collects a representative sample before suggesting reports.

### 2. Discover the event catalog

April displays what it found:

```text
24 event types
103 event properties
1 account/group type
9 account properties
2,400 users
180 accounts
```

The customer can inspect event names, properties, observed types, volume, and sample usage without querying the complete event table manually.

### 3. Choose the main analysis object

For B2B analytics, April asks which group represents the customer:

```text
Which group represents a customer account?

○ account
○ workspace
○ organization
```

For HappyFox Contact Center, the initial choice is:

```text
Group type: account
Group key: Helpdesk subdomain
```

Events must carry the correct group context when account-level attribution is required.

### 4. Define meaningful activity

April asks which action means that a user or account actively used the product. It can suggest high-coverage or frequently repeated events, but the product owner confirms the result.

For example:

```text
Suggested Contact Center activity:
    call_connected

Reason:
    Represents a completed product workflow
    Appears across many active accounts
    Repeats consistently across multiple weeks
```

The confirmed selection becomes a reusable `BehaviorDefinition`.

### 5. Define product features

The customer groups raw events into stable product concepts:

```text
Supervisor Assistance
├── listen_started
├── whisper_started
└── barge_started

Call Transfer
├── call_transfer_initiated
└── call_transfer_completed

Callback
├── callback_requested
└── callback_fulfilled
```

A product feature does not have to equal one raw event. The stable feature can continue to exist when event names or payloads evolve.

### 6. Define eligible audiences

The customer maps account and user traits to reusable populations:

```text
Plan property:
    contact_center_plan

Subscription status:
    contact_center_status

Eligible status:
    active

Trial status:
    trial
```

An audience can then be defined as:

```text
Active Contact Center accounts =
    contact_center_status = active
    AND contact_center_plan exists
```

Audiences establish the population and denominator for reports. Without them, April can measure observed usage but cannot claim a reliable adoption rate.

### 7. Configure activation, retention, and funnels

The customer confirms the product journey rather than relying on event-name guesses.

For Contact Center:

```text
Call funnel
    call_initiated
    → call_connected
    → call_ended

Correlation property
    call_id

Retained account
    connected a call in the entry period
    AND connected a call in the returning period
```

Activation may be an ordered funnel or a checklist of milestones completed within a time window. The configuration must state which interpretation is intended.

### 8. Select standard SaaS reports

April provides reusable report types:

```text
Active accounts
Active users
New accounts and users
Power accounts and users
Feature adoption
Feature usage depth
Retention
Feature abandonment
Funnel conversion
Slipping-away accounts
```

The customer selects the analysis object, behavior, audience, period, and filters. They do not write a new calculation for every product question.

### 9. Generate the initial dashboard

April creates a starting dashboard from the confirmed definitions. The customer can edit the selected reports, filters, layout, and presentation without changing product instrumentation or backend application code.

## Semantic definitions

### BehaviorDefinition

A named and reusable set of event and property conditions.

```json
{
  "key": "supervisor_assistance",
  "condition": {
    "any": [
      { "event": "listen_started" },
      { "event": "whisper_started" },
      { "event": "barge_started" }
    ]
  }
}
```

### AudienceDefinition

A named population based on group traits, user traits, event behavior, frequency, and time windows.

```json
{
  "key": "active_contact_center_accounts",
  "condition": {
    "all": [
      { "path": "group.contact_center_status", "operator": "equals", "value": "active" },
      { "path": "group.contact_center_plan", "operator": "exists" }
    ]
  }
}
```

### FeatureDefinition

A stable product concept connected to one or more behaviors.

```json
{
  "key": "supervisor_assistance",
  "label": "Supervisor Assistance",
  "behavior": "supervisor_assistance"
}
```

### ReportDefinition

A deterministic SaaS calculation using an object, behavior or feature, audience, period, cadence, and filters.

```json
{
  "key": "supervisor_assistance_adoption",
  "type": "feature_adoption",
  "object": "account",
  "feature": "supervisor_assistance",
  "audience": "active_contact_center_accounts",
  "window_days": 30
}
```

### DashboardDefinition

A collection and layout of report definitions. It controls presentation rather than metric meaning.

```json
{
  "key": "contact_center_product_health",
  "title": "Contact Center Product Health",
  "reports": [
    "active_contact_center_accounts",
    "supervisor_assistance_adoption",
    "callback_completion",
    "feature_abandonment"
  ]
}
```

## Configuration scope

Semantic definitions normally belong to a product or project, not to each customer account.

For example, Acme and Bravo use the same Contact Center feature and report definitions. Their account traits and events determine how they appear in each report.

| Concept | Creation method | Typical scope |
| --- | --- | --- |
| `EventDefinition` | Automatic discovery | Project |
| `EventPropertyDefinition` | Automatic discovery | Project and event |
| `GroupProfile` | Updated from group-identification data | Project and group |
| `BehaviorDefinition` | Suggested, then confirmed | Product or project |
| `FeatureDefinition` | Suggested, templated, or manually configured | Product or project |
| `AudienceDefinition` | Templated or manually configured | Product or project |
| `ReportDefinition` | Selected from standard report types | Project or dashboard |
| `DashboardDefinition` | Generated from a template, then editable | Project |
| Metric result | Calculated from stored data | Requested period and filters |

## Templates

Templates reduce repeated setup without placing one company's rules inside April's generic calculation engine.

### Generic B2B SaaS template

```text
Active accounts
Active users
New accounts
Account retention
Power accounts
Slipping-away accounts
```

### Contact Center template

```text
Calls handled
Connection funnel
Transfer completion
Callback fulfilment
Supervisor-feature adoption
AI-summary adoption
```

### Helpdesk template

```text
Tickets created
Tickets resolved
Resolution workflow
SLA usage
Automation adoption
```

Templates are starting points. The customer must still confirm that the mapped behaviors and audiences match their instrumentation and business meaning.

## Suggested definitions and human confirmation

April can suggest semantic definitions using:

- event naming patterns;
- frequency and account coverage;
- common event sequences;
- shared properties and correlation identifiers;
- product templates;
- an LLM reviewing catalog metadata and representative samples.

Suggestions must explain their evidence. For example:

```text
Suggested core activity: call_connected

Why:
- used by 82% of active accounts;
- observed consistently across multiple weeks;
- appears after call_initiated;
- represents a completed product workflow.
```

The customer approves or changes the suggestion. April should not silently treat an inferred meaning as an authoritative metric definition.

## When calculations happen

Events, event catalog entries, property observations, and current group profiles are updated during ingestion. Semantic definitions are configured independently.

Metric values are initially calculated when a report or dashboard is requested:

```text
Dashboard request
    → load DashboardDefinition
    → load ReportDefinition
    → resolve FeatureDefinition and BehaviorDefinition
    → resolve AudienceDefinition
    → query events and applicable group state (current profile for most semantic
      reports today; historical state bases exist in generic group query services)
    → calculate the metric
    → return the value and supporting evidence
```

This allows a definition to change without rewriting immutable historical events. Performance optimizations such as cached results, daily summaries, materialized views, or scheduled computed traits can be added later without changing the semantic meaning.

## Current implementation status

The backend path for a configured product demo exists today:

1. Events arrive through normal ingestion (mock loaders or API).
2. PostgreSQL stores immutable events, group profiles, and observational catalogs.
3. Staff or seed commands publish `BehaviorDefinition`, `AudienceDefinition`,
   `FeatureDefinition`, `ReportDefinition`, and `DashboardDefinition` records.
4. `semantics/reporting.py` calculates reports on demand when the dashboard API, MCP,
   or staff demo requests results.
5. The staff demo UI renders API responses without embedding product-specific metric
   logic in the browser.

**Configuration entry points today**

- Django Admin for semantic definitions.
- `seed_contact_center_semantics` and `seed_contact_center_reporting` for the Contact
  Center reference template.
- `configure_pm_dashboard` to preview or publish a generic PM dashboard from already
  published behavior, audience, and feature keys (see below).

**Still deferred**

- Customer-facing onboarding UI (connect data, review catalog, approve suggestions,
  publish a first dashboard without staff access).
- Automated semantic suggestions with human approval workflow.
- Connect-time auto-generation of a default dashboard without explicit configuration.

## Relationship to the June research

June's public documentation confirms configurable report measures, analysis objects, events, audiences, and visualizations. It also confirms that logical features could contain multiple events or page views.

June's exact onboarding flow and private database models are not public. April should therefore use the confirmed product behavior as design evidence without claiming parity with an undocumented internal implementation.

See [June platform research](research/june-platform-research.md) for the collected evidence, inferences, and recommendations.


## Preview and publish the PM template

`configure_pm_dashboard` composes existing report types and uses published,
project-scoped behavior, audience, and feature keys as inputs. It prints the
proposed dashboard, report configurations, and any omitted sections or reports.
The preview does not write definitions or query metric values. Review the preview
and use `--apply` to publish the package atomically. Reapplying an identical package
is safe. A conflicting existing dashboard or report key causes the entire apply
to fail. Choose a new dashboard key for a separately configured dashboard.

Example configuration for a project with the Contact Center semantic definitions
already seeded:

```json
{
  "product_key": "contact_center",
  "dashboard_key": "shared_pm",
  "name": "Contact Center product health",
  "activity_behavior_key": "call_started",
  "group_type": "account",
  "audience_key": "active_contact_center_accounts",
  "feature_keys": ["callback", "call_transfer"],
  "inactivity_days": 7,
  "filter_properties": ["contact_center_plan"]
}
```

```sh
uv run python manage.py configure_pm_dashboard --project-id PROJECT_UUID --config pm.json
uv run python manage.py configure_pm_dashboard --project-id PROJECT_UUID --config pm.json --apply
```

The package includes active and first-active trends, power usage, and weekly
retention for users and groups. Trends default to a weekly interval, and power
usage defaults to seven complete days. Without an entry behavior, retention
starts with the first qualifying core activity. An explicit entry behavior can
also anchor activation when you supply an activation window, at least two
milestones, and a group audience. Group feature adoption and inactivity each
need an audience plus their corresponding feature keys or inactivity window. The audience
supplies the eligible group population for activation, adoption, and inactivity. Activity,
power, and retention use their configured behaviors and any selected dashboard filters.
The template generates behavioral reports. Subscription metrics require their
own authoritative inputs and calculation.

Open the staff dashboard at
`/demo/projects/PROJECT_UUID/products/contact_center/dashboards/shared_pm/`.
Supply a `start` and `end` covering the project’s data. The same dashboard is
discoverable via `discover_semantic_reporting` and runs through
`run_semantic_dashboard` with matching dates and profile filters. Use
`run_semantic_report` for a standalone published report and generic event or
group tools when the published package cannot answer a question.
