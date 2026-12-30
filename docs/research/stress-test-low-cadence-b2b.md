# Low-cadence enterprise B2B stress test (A4)

Last reviewed: December 30, 2026

Program context: [stress-test-program.md](stress-test-program.md).

## Purpose

Exercise April on a **sparse, account-centric** pattern: contracts and logins on a **monthly**
cadence, current-profile audiences, and semantic reports for **active**, **retention**, and
**feature adoption**—without Contact Center or OULAD semantics.

## Mapping

| Concept | April field | Value |
| --- | --- | --- |
| Product | `properties.product` | `enterprise_console` |
| Actor | `distinct_id` | `user:{account}:primary` (one primary user per account) |
| Company | `groups.account` | Stable account keys (`acme`, `bravo`, `charlie`, `hotel`) |
| Profile | `$groupidentify` on `account` | `status` (`active` / `inactive`), `plan` |
| Contract / entry | `contract_signed` | Retention entry behavior; cohort `first_seen` |
| Activity | `user_login` | Low-frequency returns (often one login per month) |
| Feature | `bulk_export` | Feature adoption numerator |

`hotel` is **inactive** in profile state to verify adoption denominators use the published audience,
not all accounts with events.

## Dataset

Built deterministically by [`scripts/low_cadence_b2b_dataset.py`](../../scripts/low_cadence_b2b_dataset.py)
(namespace UUID, fixed timestamps anchored to **2025-01-01 UTC**).

## Semantics (test fixture)

Published definitions in `tests/validation/test_low_cadence_b2b_metrics.py`:

| Report key | Type | Role |
| --- | --- | --- |
| `active_accounts` | `trend` | Monthly distinct **accounts** with `user_login` |
| `contract_retention` | `retention` | Monthly cohorts on `contract_signed`, returns on `user_login` |
| `export_adoption` | `feature_adoption` | `bulk_export` among **active** accounts (audience) |

Dashboard key: `executive_overview`.

## Verification window

Default period: `2025-01-01T00:00:00Z` → `2025-05-01T00:00:00Z` (start inclusive, end exclusive).

## Run

Tier 4 is part of the default validation suite (small synthetic ingest via `ingest_event`):

```sh
uv run pytest tests/validation/test_low_cadence_b2b_metrics.py -q
```

Full validation including A4:

```sh
uv run pytest tests/validation/ -q
```

## Success criteria

- Events ingest without envelope changes.
- Independent oracle agrees with dashboard values for all three reports.
- HTTP dashboard results match MCP `run_semantic_dashboard` for the same parameters.