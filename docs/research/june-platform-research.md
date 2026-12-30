# June platform research

Last reviewed: December 1, 2026

For a per-feature June vs April status table with individual sources and backlog decisions, see
[june-feature-parity.md](june-feature-parity.md) (updated separately when parity research changes).

## Why this document exists

This document records what we learned about June while designing April's generic SaaS analytics
layer and validating it with a disposable product template.

The goal is to preserve the research separately from any implementation experiment. An individual
prototype may be discarded; these findings should not be.

The document separates:

- **Confirmed behavior** — documented by June or visible in an archived June website.
- **Inference** — a likely design conclusion based on the public behavior. June's private backend implementation is not public.
- **Recommendation for April** — a decision we may consider. It is not automatically an approved requirement.

## Executive summary

June did not appear to replace a generic event model with a rigid SaaS-specific event database. It accepted generic events, users, groups, properties, and traits from sources such as Segment and its own SDK.

June's main value was the opinionated SaaS layer above that data:

- standard reports such as active users, retention, feature adoption, funnels, and power users;
- company-level analysis for B2B products;
- reusable audiences;
- company and user profiles;
- computed traits derived from product behavior;
- notifications and CRM workflows;
- dashboards that could also be shared with an individual customer.

This supports retaining April's generic event foundation. The next design problem is a semantic layer that defines meaningful behaviors, populations, and SaaS calculations.

## 1. June's data foundation

### Confirmed

June's published SQL Explorer exposed three ClickHouse tables:

```text
events
├── type
├── name
├── timestamp
├── group_id
├── user_id
├── properties
└── context

users
├── user identity
├── traits
└── associated groups

companies
├── group identity and type
├── traits
└── associated users
```

The `events` table contained track and page events. Event-specific data was stored in `properties`; source/device information could be stored in `context`.

June's SDK followed a Segment-style API:

- `track` records an action and its properties;
- `identify` associates traits with a user;
- `group` associates a user with an account, workspace, organization, or another B2B grouping and records group traits.

For account-level attribution, June expected stable user and group identifiers to be supplied by the
producer. Its Segment setup guidance recommended including group context on tracked events and using
the same identifiers in identify and group calls so user, company, and event data could be reconciled.

June recommended tracking a small set of important backend business events rather than every possible UI interaction. Its tracking-plan guidance suggested concentrating on important workflows, a limited number of events, and useful user/company traits.

Sources:

- [June SQL Explorer and published schema](https://help.june.so/en/articles/7229521-how-to-use-sql-to-explore-your-data-in-june)
- [June Node SDK](https://www.npmjs.com/package/@june-so/analytics-node)
- [How to track your customers](https://help.june.so/en/articles/6816482-how-to-track-your-customers)
- [Segment setup](https://help.june.so/en/articles/5988266-segment-setup)

### Inference

June's raw storage remained generic enough to accept data from different products and event sources. SaaS concepts such as retention, activation, power usage, and account health were not fixed columns on every event.

### Recommendation for April

Keep the generic event foundation. Do not redesign every event around one product template or one
SaaS report.

## 2. Source normalization

### Confirmed

June accepted data from its SDK and external event sources. PostHog's official open-source June destination maps PostHog events into June-style messages:

- identify-like PostHog events become identify operations;
- page and screen events become page operations;
- other events become track operations;
- event properties, timestamps, identities, and selected context are forwarded.

Source:

- [PostHog's June destination template](https://github.com/PostHog/posthog/blob/master/posthog/cdp/templates/june/template_june.py)

### Inference

June's reports were not tied to one SDK's physical payload. Source adapters normalized different inputs into a common event/user/group representation.

### Recommendation for April

April can keep one canonical event model and later add source adapters. Report definitions should depend on canonical behaviors, not on whether an event arrived from the April SDK, PostHog, or another source.

## 3. Reports and graphs

### Confirmed

June provided standard report types instead of requiring every user to construct a query from scratch. Its graph setup exposed:

- **Measure** — active, new, feature, retention, funnel, or power-user analysis;
- **Object** — user, company, or another configured object;
- **Event** — selected track events or page views, including property and frequency filters;
- **Audience** — the population included in the calculation;
- **Design** — visualization, calculation style, size, color, and time range.

Events could be combined using `AND` and `OR` conditions.

Source:

- [Graphs in dashboards](https://help.june.so/en/articles/10709966-graphs-in-dashboards)

### Inference

June had a logical semantic/report configuration layer, even though its exact internal database tables are not public. A saved report had to retain the measure, object, event conditions, audience, time settings, and display choices.

### Recommendation for April

Do not create a custom MCP tool or database metric for every product question. Define reusable
behavior and audience conditions, then apply a smaller set of deterministic SaaS calculations.

## 4. Active users and active companies

### Confirmed

June's active reports counted distinct users or companies performing selected actions in a period. By default, activity could be based on any meaningful event, but the report could be configured around a core event and an audience.

An identify call by itself did not represent product usage.

Sources:

- [Active users](https://help.june.so/en/articles/5978684-active-users)
- [Active companies](https://help.june.so/en/articles/5982555-active-companies)

### Recommendation for April

The definition of an active account must be explicit. For example, it might mean performing at least
one core product action rather than merely generating an administrative event.

## 5. New users

### Confirmed

June treated a user as new when they performed a selected action for the first time. The default could be the user's first observed event, but the action was configurable.

Source:

- [New users](https://help.june.so/en/articles/5983110-new-users)

### Recommendation for April

Distinguish first appearance in the dataset from first meaningful product use.

## 6. Retention

### Confirmed

June retention reports used:

- an entry condition;
- a returning condition;
- an analysis object such as a user or company;
- a time cadence and cohort view.

User and company retention were supported separately. The entry and returning behaviors could be configured rather than being fixed to login.

Sources:

- [User retention](https://help.june.so/en/articles/5978485-user-retention)
- [Company retention](https://help.june.so/en/articles/5983047-company-retention)

### Recommendation for April

For a product template, retained accounts could mean accounts that performed a configured core action
in both the entry and returning periods. Test whether that is more meaningful than using any event.

## 7. Power users and power companies

### Confirmed

June's power-user analysis was based on the distribution of distinct active days during a week or month. It was not simply a ranking by raw event volume. The event representing meaningful activity and the audience could be selected.

Sources:

- [Power users](https://help.june.so/en/articles/5982196-power-users)
- [Power companies](https://help.june.so/en/articles/5992311-power-companies)

### Recommendation for April

Power usage may need at least two views:

- breadth or consistency: number of active days;
- depth or volume: core actions, active users, or feature uses.

We should not label the highest-volume caller a power customer without defining what power usage means.

## 8. Feature adoption and feature audit

### Confirmed

June allowed one logical feature to be represented by one or more events or page views.

Its feature reports exposed concepts such as:

- how many users or companies used a feature at least once;
- total feature usage;
- popularity relative to usage of other features;
- frequency relative to the days on which a user was active.

Sources:

- [Feature report](https://help.june.so/en/articles/5982606-feature-report)
- [Feature audit](https://help.june.so/en/articles/5978280-feature-audit)

### Inference

A product feature did not have to equal one raw event. June needed a reusable mapping from a meaningful feature to event conditions.

### Recommendation for April

Define reusable product behaviors such as:

```text
Collaboration feature
    collaboration_started OR review_started

Successful workflow
    workflow_completed

Advanced feature use
    advanced_feature_used
```

These definitions can be reused by reports without changing the raw event schema.

## 9. Activation and funnels

### Confirmed

June distinguished activation from a conventional funnel:

- a funnel represented an ordered sequence of steps;
- activation could be represented as a checklist of milestones completed within a time window, without requiring every milestone to occur in a strict order.

June also provided an activation explorer intended to help identify actions and occurrence thresholds associated with later retention.

Sources:

- [Funnel report](https://help.june.so/en/articles/5978640-funnel)
- [Funnel or activation report](https://help.june.so/en/articles/7330591-funnel-or-activation-report)
- [Activation explorer](https://help.june.so/en/articles/5982850-activation-explorer)

### Recommendation for April

For a SaaS product:

- an onboarding or task workflow can be an ordered funnel;
- account onboarding may be an activation checklist;
- the two should not be forced into the same calculation.

## 10. Slipping-away and engaged accounts

### Confirmed

June supported reports for:

- users or companies that stopped performing selected core actions for a configured inactivity period;
- users or companies with the highest number of interactions with selected features.

June suggested choosing an inactivity window based on normal product cadence rather than using one universal threshold.

Sources:

- [Slipping-away companies](https://help.june.so/en/articles/5982956-slipping-away-companies)
- [Most engaged users and companies](https://help.june.so/en/articles/5978547-most-engaged-users-companies)

### Recommendation for April

The prototype should make cadence visible. An account with no calls for seven days may be at risk for a high-volume support center but normal for a low-volume account.

## 11. Audiences

### Confirmed

June audiences supported reusable filtering based on:

- user traits;
- company traits;
- event behavior;
- property conditions;
- event frequencies and time windows;
- nested `AND` and `OR` groups.

Audiences could be reused in reports, people/company views, saved audiences, live feeds, and alerts. Filters could cross levels: user conditions could affect a company-level report, and company conditions could affect a user-level report.

Source:

- [How audiences work](https://help.june.so/en/articles/8053235-how-audiences-work)

### Recommendation for April

Use one reusable condition representation for audiences and report filters. Avoid implementing unrelated filtering rules separately in each report or MCP tool.

## 12. Users, groups, and companies

### Confirmed

June distinguished:

- users identified using identify calls;
- custom groups explicitly sent by a product, such as accounts, workspaces, or organizations;
- automatically generated companies, which June could infer from user email domains.

June's public documentation warns that if one user belongs to multiple accounts, events need the appropriate group context. Otherwise, account-level attribution can be incorrect.

Sources:

- [Objects in June](https://help.june.so/en/articles/8736312-objects)
- [Tracking companies](https://help.june.so/en/articles/6789004-how-to-track-companies-in-june)
- [Users belonging to multiple companies](https://help.june.so/en/articles/7188058-users-belonging-to-multiple-companies)

### Recommendation for April

April should rely on an explicit, stable account group key supplied with each event. The producer is
responsible for selecting an immutable identifier and using it consistently across related event,
identify, and group calls. Human-readable names and mutable domains belong in group properties, not
in the identity contract.

## 13. Traits and current profile state

### Confirmed

June used identify calls for user traits and group calls for company/group traits. Examples included:

- subscription status;
- role;
- plan;
- industry and company size;
- setup status;
- installed integrations.

These traits were used for profiles, filtering, audiences, reporting, and CRM synchronization.

Sources:

- [Traits to track](https://help.june.so/en/articles/6817653-which-traits-you-should-be-tracking)
- [Creating or updating traits](https://help.june.so/en/articles/8148766-how-to-create-or-update-user-and-group-traits)

### Limitation

A current profile represents the latest known state. Historical questions such as plan attribution during an earlier month require timestamped history, not only the latest profile row.

### Recommendation for April

Keep immutable group-identification events for historical reconstruction and a current GroupProfile for fast access to the latest state.

## 14. Computed traits

### Confirmed

June could derive traits from events and attach the result to a user or company profile. Supported examples included:

- total event count;
- unique users in a company performing selected events;
- whether an event occurred;
- first-seen and last-seen timestamps;
- a calculation window such as the previous 14 or 30 days.

June documented examples such as:

- active seats in the previous 14 days;
- core actions in the previous 14 or 30 days;
- activation completed;
- last seen.

The documented computed traits were recalculated daily and could be used in audiences, reports, CRM integrations, and workflows.

Source:

- [Computed traits](https://help.june.so/en/articles/8394436-computed-traits)

### Recommendation for April

Do not materialize every metric immediately. First make behavior definitions reusable and calculate the values on demand. Add materialized computed traits later when they are needed for performance, alerts, CRM synchronization, or account profiles.

## 15. Alerts and operational workflows

### Confirmed

June supported at least two deterministic alert styles:

1. Event alerts for important actions or milestones.
2. Audience-transition alerts when a user or company entered or exited a saved audience.

Audience alerts could be sent through Slack or email on daily, weekly, or monthly schedules. June documented use cases including churn-risk alerts and users who completed one milestone but not the next within seven days.

Sources:

- [How audiences work](https://help.june.so/en/articles/8053235-how-audiences-work)
- [Event notification use cases](https://help.june.so/en/articles/5682247-event-slack-notification-use-cases)

### Not confirmed

The public research did not establish that June had a general statistical anomaly-detection engine. References to usage surges or pulses may have been implemented through comparisons, thresholds, scheduled summaries, or audience transitions.

### Recommendation for April

Start with deterministic event and audience-transition alerts. Treat statistical anomaly detection as a separate later investigation.

## 16. Product Manager, Customer Success, and Sales use cases

### Confirmed

June documented role-specific use cases, but it did not present them as three separate data platforms.

Product Manager use cases included:

- feature audit;
- feature retention;
- power-user and power-company analysis.

Customer Success use cases included:

- understanding one user or company's behavior;
- identifying slipping-away users or companies;
- activation analysis.

Sales use cases included:

- targeting power users and companies;
- receiving notifications when users interacted with paywalled features.

Source:

- [Role-specific use cases](https://help.june.so/en/articles/6022637-role-specific-use-cases)

June later described its B2B platform as serving product, marketing, Customer Success, and Sales teams using shared company-level product data.

Source:

- [Announcing June 3.0](https://www.june.so/blog/announcing-june-3-0)

### Inference

The same events, identities, groups, behaviors, and audiences could support different role-specific workflows. The distinction was mainly in which reports, profiles, alerts, and actions each person used.

### Recommendation for April

April's first shipped experiences are PM- and CS-oriented views over shared semantic definitions. A
disposable prototype can show different role-specific views without inventing separate schemas:

```text
Product Manager
    adoption, retention, funnels, feature health

Customer Success
    account profile, usage trend, inactivity, risks

Sales or Account Management
    trial progress, paywall interest, expansion signals
```

These are views over shared semantic definitions, not independent analytics systems.

## 17. CRM integrations and actionability

### Confirmed

June synchronized user, company, and group traits with CRM systems such as HubSpot, Salesforce, and Attio. Computed product-usage traits could be used in CRM workflows for concepts such as health scores and product-qualified leads.

June's HubSpot guidance combined product-usage values such as active seats and core actions with subscription status. The final health or PQL property could then drive CRM automation.

Sources:

- [Powering HubSpot workflows](https://help.june.so/en/articles/8360978-powering-hubspot-workflows)
- [Salesforce integration](https://help.june.so/en/articles/10576277-salesforce-integration)
- [Attio integration](https://help.june.so/en/articles/8376351-attio-integration)

### Inference

June's health score was not necessarily a raw event or a universal hidden formula. Public examples show that health and PQL definitions could be assembled from reusable product traits and business state.

### Recommendation for April

Do not hardcode a universal account-health formula. Make the underlying behaviors and computed values explainable, then let an approved rule combine them into a health or opportunity signal.

## 18. AI and flexible exploration

### Confirmed

June AI translated natural-language questions into SQL over the analytics database. June warned that generated SQL could sometimes fail. Its SQL documentation exposed the schema to help users understand and correct those queries.

June introduced AI after users requested questions that its ready-made reports could not answer, such as company averages or users active last week but not this week.

Sources:

- [June SQL Explorer](https://help.june.so/en/articles/7229521-how-to-use-sql-to-explore-your-data-in-june)
- [June AI announcement](https://www.june.so/blog/june-ai-2-more-things)

### Inference

AI was a flexible escape hatch alongside deterministic reports. It was not the source of truth for the standard definitions of retention, adoption, and power usage.

### Recommendation for April

Use MCP/LLM capabilities to discover, select, compose, and explain trusted analytics operations. Do not ask the model to invent the meaning of a business metric every time it receives a question.

## 19. Dashboards and customer-facing portals

### Confirmed

June dashboards combined graphs, audiences, and notes. June also allowed a dashboard to be shared externally as a Portal.

A shared dashboard could be filtered to one `group_id`, restricting the displayed information to one company or workspace. June documented optional password protection and notes for success plans, QBR links, and Customer Success contact information.

June also had an embed API that could issue a token restricted to one `group_id`, allowing charts to be embedded inside another product without exposing other customers' data.

Sources:

- [Public dashboards and portals](https://help.june.so/en/articles/10743311-public-dashboards-portals)
- [Reports Embed API](https://help.june.so/en/articles/10269374-reports-embed-api)

### What this means

There were two possible audiences for a June dashboard:

1. The SaaS company's own teams, using analytics across all customers.
2. One customer of that SaaS company, viewing only its own account's usage.

In the second case, a customer administrator could see only their own account's usage, adoption,
active users, and trends.

### Recommendation for April

This is a possible future capability, not the current primary goal. April should first validate
internal Product and Customer Success use. External customer dashboards should not silently expand
the initial scope.

## 20. Benchmarks and interpretation

### Confirmed

June published benchmarks and interpretation guidance for metrics such as stickiness, feature adoption, and retention. This added guidance above the raw calculation.

Sources:

- [Stickiness benchmark](https://help.june.so/en/articles/4752354-stickiness-benchmark)
- [Feature-adoption guidance](https://help.june.so/en/articles/5426722-how-to-improve-feature-adoption)
- [Retention benchmark](https://help.june.so/en/articles/5508221-user-retention-benchmark)

### Recommendation for April

Separate a calculation from its interpretation:

```text
Calculation
    Feature adoption = 62%

Interpretation
    Below an approved internal target of 70%
```

Benchmarks and interpretation rules can be added after the underlying calculations are trusted.

## 21. Product evolution observed in archived websites

Archived landing pages show an approximate product progression.

### 2021: templates over generic event data

June emphasized instant reports and alerts on top of Segment, including feature adoption, activation, top users, feature audits, funnels, Slack updates, goals, and milestones.

- [Archived June website, 2021](https://arquivo.pt/wayback/20211103171841/https://june.so/)

### 2023: company-level B2B analytics

June emphasized acquisition, activation, active usage, retention, power users, churn, company metrics, and company profiles.

- [Archived June website, 2023](https://arquivo.pt/wayback/20230909172243/https://www.june.so/)

### 2024: account health and Customer Success

June emphasized dashboards for customers, understanding retention causes, customer health, and taking action before churn.

- [Archived June website, 2024](https://arquivo.pt/wayback/20241024044656/https://www.june.so/)

### 2025: customer portals, retention, renewal, and expansion

June emphasized dashboards for individual customers, sharing data externally, renewals, upsells, and integrations.

- [Archived June website, 2025](https://arquivo.pt/wayback/20250323101035/https://www.june.so/)

### Inference

June appears to have evolved in layers:

```text
Generic event ingestion
        ↓
Opinionated SaaS reports
        ↓
Company profiles and audiences
        ↓
Computed signals and alerts
        ↓
CRM actions and customer-facing portals
```

This is product-positioning evidence, not proof of June's internal database migrations.

## 22. What a product template should validate

A product template should not hardcode finished metric values. It should derive them from event data
and explicit semantic definitions.

It should test at least:

1. Can one raw event support multiple valid analyses?
2. Can multiple events represent one meaningful feature or behavior?
3. Can the same behavior be measured at user and account level?
4. Can audiences combine profile state and event behavior?
5. Can we distinguish observed usage from entitlement?
6. Can current profile state and historical state be kept separate?
7. Can the same semantic definitions serve PM and Customer Success views?
8. Can explanations show the numerator, denominator, period, population, and data limitations?
9. What happens when data is late, missing, duplicated, renamed, or introduced in a newer schema version?
10. Can a new reasonable question be answered without adding product-specific backend code?

## 23. Minimal semantic concepts to explore

The smallest useful conceptual layer appears to be:

```text
BehaviorDefinition
    A named, reusable set of event and property conditions.

AudienceDefinition
    A named, reusable population based on user traits, group traits,
    event behavior, frequency, and time windows.

ReportDefinition
    A deterministic SaaS calculation using an object, behavior,
    audience, period, cadence, and comparison.
```

Possible later concepts:

```text
Dashboard / DashboardCard
ComputedTraitDefinition
AlertDefinition
BenchmarkDefinition
InterpretationRule
```

These names are April design proposals, not confirmed June model names.

## 24. What not to conclude from this research

The public material does not reveal:

- June's exact ORM or internal table structure;
- its complete query planner or caching architecture;
- exact deduplication and late-event behavior;
- its internal versioning approach for report definitions;
- one universal health-score formula;
- a confirmed general anomaly-detection engine;
- how every historical profile mutation was represented internally.

We should not copy speculative internals. We should reproduce the useful behavior using the simplest design that fits April.

## 25. Current direction for April

The current direction is:

1. Keep April's generic event, property, identity, and group foundation.
2. Keep ingestion and event catalogs generic; configure product meaning in the semantic layer.
3. Use behaviors, audiences, features, reports, and dashboards as reviewed semantic definitions.
4. Reuse the same deterministic reporting services for the UI and MCP interface.
5. Make calculations, populations, time bases, and explanations inspectable.
6. Validate each new product through configuration and representative data before adding a new shared
   platform primitive.
7. Stress-test incomplete data, evolving properties, late events, historical state, and new questions.

April is intended as a **standalone** B2B SaaS analytics product inspired by June-style company-level
reporting, with deterministic services exposed through dashboards and MCP. Near-term engineering
focus is validating the schema across multiple real-world use cases, shipping ingestion SDKs, and
closing metric gaps against June's documented report set before production rollout. Customer-facing
portals, CRM synchronization, automated alerts, and Sales workflows remain optional extensions
unless explicitly brought into scope.

