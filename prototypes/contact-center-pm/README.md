# Contact Center PM analytics prototype

This is a disposable experiment for validating a SaaS-specific semantic layer before changing April's production schema. It turns raw mock events and account history into four PM views: adoption, depth, stickiness, and abandonment.

It is intentionally separate from Django, PostgreSQL, the MCP, and PostHog. Nothing here writes to production services.

## Run it

From the repository root:

```bash
node prototypes/contact-center-pm/data/generate-mock-data.mjs
node --test prototypes/contact-center-pm/tests/*.test.mjs
uv run python -m http.server 8000 --directory prototypes/contact-center-pm
```

Then open [http://localhost:8000](http://localhost:8000). If your normal Python installation is available, `python -m http.server ...` works too.

## What each JSON file controls

- `data/mock-data.json` is generated raw evidence: accounts, immutable events, timestamped `$groupidentify` history, and instrumentation coverage.
- `data/analytics-definitions.json` contains the editable meaning of the data: behavior mappings, the eligible audience, six features, and four report definitions.
- `data/expected-results.json` pins a small set of independently checked results so changes cannot silently alter the demo.
- `data/generate-mock-data.mjs` is the deterministic source of the mock dataset. Edit this file, not the generated JSON.

The browser never receives final metric values. It loads the raw fixtures and definitions, reconstructs account state at the relevant time, and calculates every displayed result.

## Rules being tested

- Intervals are half-open UTC ranges: the start is included and the end is excluded.
- Adoption uses the eligible account population at the period endpoint.
- Depth is the median number of qualifying events per adopting account, so one very active account does not dominate the result.
- Stickiness considers only complete Monday-to-Sunday weeks.
- Abandonment means prior observed usage followed by no current observed usage while the account remained eligible. It does not mean churn or explain why usage stopped.
- Missing account context is excluded explicitly.
- Incomplete instrumentation creates a warning; it never turns missing data into a confident zero.

## Repeatable stress tests

| Experiment | How to try it | What should happen |
| --- | --- | --- |
| Add an optional property | Add a property to some generated feature events. | Existing behavior mappings and metrics remain unchanged. |
| Change a property type | Send a string where a numeric condition expects a number. | The event does not match and evidence contains `incompatible_property_type`; no coercion occurs. |
| Rename an event | Add the new name to the behavior's `any` condition while retaining the old name. | Both event names contribute to one feature without changing the feature key. |
| Change the eligible audience | Change the status or plan condition in `analytics-definitions.json`. | Denominators and account memberships recalculate without editing JavaScript. |
| Change account plan/status over time | Add a later `$groupidentify` update. | Reports before and after the transition use the state known at their own endpoint. |
| Remove account context | Remove `groups.account` from an event. | The event is excluded and counted under `missing_account_context`. |
| Mark coverage incomplete | Add or extend a `partial` coverage range. | Values still render with an explicit reliability warning. |
| Add a high-volume customer | Increase one account's generated events. | Evidence exposes the outlier while median depth remains representative. |
| Ask an unplanned PM question | Derive “Which eligible accounts did not adopt?” from eligible minus adopting accounts. | The evidence is sufficient without adding a custom metric. |

After an experiment, regenerate twice. The second run should produce no diff:

```bash
node prototypes/contact-center-pm/data/generate-mock-data.mjs
node prototypes/contact-center-pm/data/generate-mock-data.mjs
git diff -- prototypes/contact-center-pm/data/mock-data.json
```

## Findings to carry forward

- Raw events alone are not enough for a useful SaaS product view. We need explicit behavior, feature, audience, and report definitions above the generic event model.
- Historical account state is essential. Current profile state cannot answer what an account was entitled to in an earlier period.
- Coverage metadata and exclusion reasons are part of the metric, not optional documentation.
- One feature can map to evolving event names and properties, so the durable feature key should not be coupled to one event shape.
- Adoption, stickiness, and abandonment need a defined eligible population. “Accounts with at least one event” is usage, not adoption.
- The dashboard layout, labels, and quadrant presentation are presentation choices. The definitions and evidence contracts are the concepts worth carrying into production.

## Deliberate limits

This prototype does not include customer-facing dashboards, Customer Success or Sales workflows, anomaly notifications, AI-written explanations, a database, authentication, or production-scale querying. Those should be considered only after the Contact Center definitions survive review and stress testing.
