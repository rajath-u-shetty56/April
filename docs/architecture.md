# Architecture

For documentation routing, code locations, and fix/build workflows, see [README.md](README.md) and the
repository [AGENTS.md](../AGENTS.md).

## Application structure

The application is divided into small Django apps. Each app has one main
responsibility:

```text
analytics_platform
├── catalog        # Workspaces and projects
├── event_catalog  # Event names and per-event property definitions
├── events         # Events that have been received and stored
├── group_analytics # Group profiles and project/group-type property definitions
├── ingestion      # Credentials, authentication, validation, and ingestion
├── analytics      # Structured, bounded read-only query services
├── semantics      # Reviewed behaviors, audiences, reports, and dashboard execution
├── mcp_adapter    # Typed local MCP tools over the query services
└── common         # Shared model fields such as UUIDs and timestamps
```

The event envelope is defined in `ingestion/contracts.py`. This is the common
structure that every product uses when it sends an event.

## How an event is ingested

An event goes through the following steps:

```text
Request
  → authenticate the ingestion credential
  → validate the event envelope
  → check whether the event was already received
  → update its group profile or discover its business event definition
  → merge observational event/group property metadata
  → store the event
  → commit the PostgreSQL transaction
  → return the result
```

Both `/capture/` and `/bulk/` use the same `ingest_event` service. `/capture/`
processes one event. `/bulk/` processes a list of events in order and returns a
separate result for each item.

The HTTP views are intentionally small. They authenticate the request, reject
malformed or oversized JSON, and pass valid request data to the ingestion
service. The service contains the shared validation and storage logic, so
another interface can reuse it later.

Ingestion is currently synchronous. When the API returns an accepted result,
the event has already been committed to PostgreSQL. There is no Celery, Redis,
or Kafka dependency. If a queue is introduced later, we must define whether
"accepted" means queued or fully stored because those are different guarantees.

## Transactions, retries, and concurrent requests

Each event is stored in its own database transaction. This also applies to bulk
requests: one event failing does not roll back events that were already accepted.

The transaction uses `transaction.atomic(durable=True)`. This prevents the
ingestion service from being wrapped inside another transaction that could roll
back after the API has already returned success.

Every stored event has a `uuid`. Producers should supply one and reuse it when
retrying an event. If a producer does not supply one, the platform generates
one, but that producer cannot safely retry unless it saves the returned UUID.
The combination of `project` and `uuid` is unique:

- Sending the same UUID with the same event data is treated as a safe retry. A
  second event is not created.
- Sending the same UUID with different data returns a conflict.
- The database constraint remains the final protection if two requests with the
  same UUID arrive at the same time.

Event names are discovered automatically. The combination of `project`, product
key, and event name is unique in `EventDefinition`. The product key is copied from
`properties.product`, or left empty for project-wide events that do not supply a
product. This keeps identically named events from different products separate in
the catalog. Concurrent requests can still discover the same product event without
creating duplicate definitions. Ingestion never overwrites an existing
definition's status, owner, or description. It only advances `last_seen_at` when
the newly accepted event has a later occurrence timestamp. A retry does not
change the definition.

Storage errors during event processing roll back that event and return a
sanitized error. Database error details and event data are not returned to the
producer.

## Group analytics

An event's `groups` object records explicit associations as `group type → group
key`. Ordinary grouped events create or touch a project-scoped `GroupProfile` and
advance its `last_seen_at` only when the event occurrence time is newer.

The reserved `$groupidentify` event merges current properties into one profile.
It goes through the same authentication, validation, UUID deduplication, and
transactional storage path as every other event. It remains in immutable event
storage, but is excluded from the business event catalog.

Profile changes run only after the early duplicate/conflict check and in the same
transaction as the event insert. Therefore a conflicting UUID or storage failure
cannot leave a profile update behind. Concurrent changes to one profile use a row
lock so separate property updates are not lost.

No association is inferred. A group identified today is not written onto older
events that arrived without it. Profile properties describe current state; business
transitions that matter over time must be captured as events.

Event properties are scoped to `EventDefinition`; group properties are scoped to project and group
type. Producers may continue sending flexible JSON without a fixed property schema. The catalogs
record observed non-null JSON types, nullability separately, and first/last occurrence timestamps,
but never retain sample values. Null plus one non-null type is not a type conflict; a conflict means
multiple incompatible non-null types.

The property catalog schema migrations do not contain data scans. Existing rows are discovered with
`backfill_property_catalog`, which reads bounded batches ordered and filtered by `Event.id`. The
`--after-event-pk` cursor is the last processed Event primary key, and `--through-event-pk` fixes the
high-water primary key for a resumable run. The merge is idempotent, so completed ranges may be
repeated safely. The cursor does not refer to the producer UUID stored in `Event.uuid`.

## Analytics and MCP execution

Analytics inputs are structured filters, dimensions, aggregations, labeled activity rules, and
periods. The query service compiles only supported operations; it accepts no SQL or caller
predicate. Event property references are scoped to an event definition. Group property references
require a group type. Visible and verified properties appear in discovery and can be queried;
hidden properties are excluded from discovery and rejected when explicitly referenced.

Event and product filters are resolved against visible or verified event definitions; unknown
selectors are input errors, and an explicit selector does not include hidden event definitions.
An empty product selects events that arrived without one, as the catalog lists them. Range filters
never match a null value.
Event-property references require an event and may omit product to span every matching visible
definition across products. Property queries return coverage per definition: base event count,
property-present count (including explicit JSON null), explicit-null count, missing-property count,
and final matched count. Property dimensions encode scalar values, explicit nulls, and missing keys
as separate buckets; nested objects and arrays cannot be grouping keys. A property filter or
dimension limits the whole query to the definitions that have the property. A property aggregation
covers only those definitions and leaves the other aggregations unchanged. Reserved profile-update
events are excluded from general event queries. The maximum window is 366 days, `in` and `not_in`
accept at most 100 values, and a comparison period must have the same duration as its current
period. A missing comparison group uses zero for counts and sums, but `null` for averages, minima,
and maxima.

Group analyses that read profile state require a declared time basis: `current`, `period_start`,
`period_end`, or `event_time`, with each tool limiting that set to the semantics it supports. Group activity uses
multiple labeled event rules with explicit `match=all` or `match=any`. Adoption requires explicit
eligibility filters. With event-time eligibility, the denominator includes each group that matched
the eligibility filters at any point in the period; matching activity counts only while the group
was eligible. Adoption returns matching event depth as total events and median events per adopting
group. Funnels can correlate ordered steps by group key, exact `distinct_id`, or a shared observed
string or number event property. Each step requires a distinct later occurrence, and correlation
values are not returned. A funnel needs `state_basis` only when group filters read profile state.
A group activity comparison covers every group that matches in either window and uses its actual
counts in both. Funnels, event-time analyses, and profile history break timestamp ties by arrival
time. Items in one bulk request arrive in list order.
Comparisons reuse a shared comparison
service so event and group tools report aligned current, baseline, delta, and percent-change rows
through one contract.

HTTP and MCP analytics requests share `common/analytics_execution.py`. It sets PostgreSQL
`statement_timeout` from `ANALYTICS_QUERY_TIMEOUT_MS` (default 15 seconds) with transaction-local
`set_config(..., true)`, and starts no further statement once the request has used
`ANALYTICS_REQUEST_TIMEOUT_MS` (default 60 seconds). It does not put a timeout in Django's global database
configuration, so ingestion, migrations, admin operations, and catalog backfills do not inherit the
analytics limit.
Responses are limited by `ANALYTICS_MAX_RESPONSE_BYTES`, which defaults to 1 MiB. Historical
group reconstruction is capped at 100,000 matching profile events, and unscoped current-state
analysis is capped at 20,000 groups. Oversized work fails explicitly instead of returning partial
results.

The MCP server also exposes semantic reporting tools that call the same services as the dashboard
API: `discover_semantic_reporting`, `run_semantic_dashboard`, `run_semantic_report`, and
`get_account_health`. Its startup instructions tell clients to begin with semantic discovery when a
published dashboard can answer the question.

## Semantic reporting

The `semantics` app stores reviewed configuration on top of generic events. `BehaviorDefinition`,
`AudienceDefinition`, and `FeatureDefinition` describe meaningful actions, eligible populations,
and stable product capabilities. `ReportDefinition` and `DashboardDefinition` compose those keys into
reusable calculations and ordered sections. Definitions are project-scoped with optional
`product_key`; execution resolves product-specific definitions first and can fall back to
project-wide definitions where configured.

Conditions use the shared grammar documented in `docs/semantic-condition-engine.md`. Published
behavior conditions compile to PostgreSQL event filters through `semantics/query_compiler.py` and
`semantics/services.py` (`query_behavior_usage`, `analyze_feature_adoption`). The reporting runner in
`semantics/reporting.py` executes published report types on demand, reuses generic analytics services
where a report needs funnels or structured group analysis, and returns evidence suitable for a UI or
MCP explanation layer. Calculated metric values are not persisted.

Staff can request dashboard results at
`GET /api/v1/projects/{project_id}/dashboards/{dashboard_key}/results/`. A staff-only demo UI under
`/demo/` renders the same response structure. Management commands seed example Contact Center
configuration (`seed_contact_center_semantics`, `seed_contact_center_reporting`) or compose a PM
dashboard from published keys (`configure_pm_dashboard`). See `docs/semantic-reporting.md` and
`docs/metric-reference.md` for report types, populations, and formulas.

Most semantic reports that apply audiences, engagement tiers, slipping-away lists, and similar
population-scoped calculations evaluate audience conditions against **current** `GroupProfile`
state. The generic group query services in `analytics/` additionally support explicit historical
state bases (`period_start`, `period_end`, `event_time`) with reliability metadata. Historical
audience reconstruction for semantic reporting remains deferred.

## Stored events are append-only

An accepted event represents something that already happened, so normal
application code must not edit it. The model blocks:

- Saving changes to an existing event.
- Queryset updates.
- Bulk updates.
- Bulk inserts that update an existing row on conflict.

There is no event-editing API or admin screen.

The database does not use triggers to block every possible update or deletion.
This is deliberate: controlled deletion may be needed later for retention,
privacy requests, or recovery work. A project cannot be deleted while it still
owns events, which protects against accidental cascading deletion.

## Ingestion credentials

Each ingestion credential belongs to one project. The credential tells the
platform which project should receive an event, so producers must not send a
`project_id` in the event body.

A credential has two parts:

```text
public prefix.random secret
```

The prefix is used to find the credential efficiently. The secret is generated
from 256 bits of secure random data. The complete credential is shown only when
it is created or rotated.

The database stores a SHA-256 hash of the complete credential, not the secret
itself. SHA-256 is suitable here because the secret is long and randomly
generated rather than chosen by a person. Authentication compares hashes using
`hmac.compare_digest`, which avoids ordinary string-comparison timing leaks.

A credential is rejected when:

- The secret is invalid.
- The credential has been revoked.
- Its project is inactive.
- Its workspace is inactive.

The application checks the credential during authentication and checks its
status again before storing each event. The second check matters for bulk
requests because a credential could be revoked while the request is still being
processed.

Rotating a credential creates a new credential. The old one stays active until
it is explicitly revoked, allowing producers to switch without downtime. A
revoked credential cannot be reactivated.

Only staff users can manage ingestion credentials. An ingestion credential can
send events, but it cannot access staff-only catalog or management APIs.

## Rejection logging and monitoring

Rejected requests and rejected bulk items are written to the
`analytics.ingestion` logger as structured JSON.

The log contains only information that is useful for troubleshooting:

- Project ID, when it is known.
- A valid event UUID, when supplied.
- A SHA-256 hash of the event name.
- Error code and field.
- Server timestamp.
- Request ID.

The raw event, properties, authorization header, actor ID, account ID, and
database exception details are not logged. The event name is hashed because it
is producer-controlled text and could accidentally contain sensitive data.

Each rejection log also contains:

```text
metric = ingestion_rejections_total
value = 1
```

A deployment's log collector can sum these values by error code and, when
appropriate, by project. Request IDs, event UUIDs, and event-name hashes should
not be used as metric labels because they create too many unique label values.

The application currently writes these records to standard error. It does not
include a metrics database, a scraping endpoint, or a separate table for invalid
events. The deployment is responsible for collecting and retaining the logs.

## Deployment model

Testing, staging, and production are separate deployments. Each deployment has
its own PostgreSQL database and ingestion credentials.

Multiple products can send events to the same project within one deployment.
The event's `properties.product` value distinguishes Helpdesk, Contact Center,
BI, Workflows, and other products. Account-level relationships can be expressed
through the event's `groups` data.

Queries must always include a project context. This prevents data from one
project from being mixed with another project accidentally.

## Current scope and deferred work

The current code includes the catalog, synchronous ingestion, generic event and
group queries, semantic definitions, on-demand report and dashboard execution, a
staff semantic dashboard demo, comparison queries, and a read-only local MCP. The
MCP uses deterministic tools rather than generating or executing arbitrary SQL.

The following remain intentionally deferred:

- A queue-based ingestion pipeline and ingestion backpressure.
- ClickHouse or another dedicated analytical store.
- A production SDK and browser-event collection.
- A hosted MCP transport and end-user authentication.
- A production frontend beyond the current semantic-reporting demo.
- A separate `Product` or `DeploymentEnvironment` model.
- A strict event-schema registry.
- Cross-product identity resolution for users whose IDs differ by product.
- Data-retention, privacy-deletion, and archival workflows.

These can be considered when production volume or product requirements justify
them. They are not required for validating the current event model and analytics
semantics with the deterministic mock dataset.
