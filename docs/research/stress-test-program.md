# Stress-test program

Last reviewed: December 30, 2026

## Purpose

Prove that April’s **generic** event model, semantic configuration, and reporting engine work across
multiple real-world shapes—not only the HappyFox Contact Center template. Stress tests answer:

1. Can we map another domain’s events and groups without schema changes?
2. Do **deterministic** metrics match an independent oracle (not only April’s own code path twice)?
3. Do **HTTP**, **MCP**, and **direct service** calls agree where required?
4. What breaks first when identity, cadence, volume, or time boundaries differ?

This program complements unit tests in `tests/*/`. Validation lives in `tests/validation/` and may
be slower or opt-in.

Related: [oulad-stress-test.md](oulad-stress-test.md), [june-feature-parity.md](june-feature-parity.md),
[../README.md](../README.md).

---

## Principles

| Principle | Meaning |
| --- | --- |
| **Triple oracle** | Where possible: independent calculation (CSV/script) → dashboard HTTP → MCP `run_semantic_dashboard`. OULAD uses this pattern. |
| **Configuration, not forks** | New domains add behaviors, audiences, reports, and dashboards—not product-specific Python metrics. |
| **Deterministic fixtures** | Stable UUIDs, fixed windows, reproducible seeds; document SHA for external archives. |
| **Tiered cost** | Tier 0 runs on every `pytest`; heavier tiers are opt-in or CI nightly. |
| **Fail with evidence** | Assertions name report key, period, population basis, and expected vs actual. |

---

## Tiers

| Tier | When it runs | What it proves |
| --- | --- | --- |
| **0 — Baseline** | Every `pytest` | Mock dataset shape; bulk ingest slice; generic analytics analysis; MCP tools on ingested mock |
| **1 — Full mock ingest** | Every `pytest` (DB) | Entire synthetic dataset through public HTTP ingestion + analysis assertions |
| **2 — Semantic (HappyFox)** | Every `pytest` | Contact Center seeds + full mock ingest; `pm_overview` HTTP/MCP parity + KPI event oracle |
| **3 — OULAD (education)** | Opt-in (`APRIL_OULAD_ZIP`) | Second domain, semantic dashboard, filters, replay, timestamp edge cases |
| **4 — New archetypes** | Every `pytest` (A4); future opt-in | Low-cadence B2B implemented; marketplace etc. TBD |

### Tier 0 command

```sh
uv run pytest tests/validation/ -q \
  --ignore=tests/validation/test_oulad_metrics.py
```

Or full validation excluding OULAD when the zip is unset (OULAD tests skip automatically):

```sh
uv run pytest tests/validation/ -q
```

### Tier 3 command

See [oulad-stress-test.md](oulad-stress-test.md).

---

## Archetypes

| ID | Domain | Data source | Group model | Activity cadence | Status |
| --- | --- | --- | --- | --- | --- |
| **A0** | Multi-product B2B SaaS | `scripts/mock_analytics_dataset.py` | `account` | Daily / weekly business events | **Tier 0–1 implemented** |
| **A1** | Contact Center PM | A0 + `seed_contact_center_*` | `account` | Call-centric workflows | **Tier 2** — `test_semantic_contact_center_mock.py` |
| **A2** | Higher ed / VLE | OULAD (UCI zip) | `course_offering`, `enrollment` | Learner-day clicks | **Tier 3 implemented** |
| **A3** | Two-sided marketplace | TBD public or synthetic | `buyer`, `seller`, `listing`? | Sparse + burst | Planned |
| **A4** | Low-frequency enterprise | `scripts/low_cadence_b2b_dataset.py` | `account` | Monthly logins | **Tier 4** — [stress-test-low-cadence-b2b.md](stress-test-low-cadence-b2b.md) |

Each new archetype needs a short subsection below (mapping, semantics keys, reports checked, env var gate).

### A4 — Low-cadence enterprise (implemented)

- Mapping and runbook: [stress-test-low-cadence-b2b.md](stress-test-low-cadence-b2b.md).
- Validation: `tests/validation/test_low_cadence_b2b_metrics.py` (ingest via `ingest_event`, ~seconds).
- Reports: monthly active accounts (`trend`), contract retention (`retention`), export adoption (`feature_adoption`).
- Triple check: independent oracle → HTTP → MCP.

---

## Metrics matrix (what to verify)

Use [june-feature-parity.md](june-feature-parity.md) for product importance; this table is **what we
actually assert** in validation today vs planned.

| Metric / capability | Generic analytics (A0) | Semantic reports (A1/A2) |
| --- | --- | --- |
| Ingestion + dedupe | Tier 1, scripts | OULAD replay |
| Catalog discovery | `test_mock_analysis` | OULAD |
| `query_events` / comparisons | `mock_analytics_analysis` | — |
| Group state / adoption / funnel | `test_mock_analysis`, MCP test | OULAD (7 reports) |
| `trend` / `kpi` / retention | — | OULAD |
| `power_usage` | — | OULAD |
| `activation` / `funnel` | — | OULAD |
| `feature_adoption` / `feature_audit` | — | OULAD |
| MCP parity with HTTP | `test_analytics_mcp` (generic tools) | OULAD filtered dashboards |
| Contact Center `pm_overview` | — | Tier 2 (`test_semantic_contact_center_mock.py`) |
| Low-cadence active / retention / adoption | — | Tier 4 (`test_low_cadence_b2b_metrics.py`) |

---

## Existing test map

| File | Tier | Role |
| --- | --- | --- |
| `test_mock_dataset.py` | 0 | Dataset determinism, conventions, schema-evolution window |
| `test_mock_ingestion_client.py` | 0 | Client/script contracts |
| `test_mock_ingestion_integration.py` | 1 | HTTP ingest slice + `analyze_project` |
| `test_mock_analysis.py` | 0–1 | Generic analytics oracle via `assert_expected_results` |
| `test_analytics_mcp.py` | 1 | Full mock ingest + MCP tool smoke |
| `test_semantic_contact_center_mock.py` | 2 | Full mock ingest + CC seeds; HTTP/MCP; KPI oracle |
| `conftest.py` | — | Shared `ingested_mock_dataset` fixture |
| `test_posthog_mock_dataset.py` | — | PostHog export script (parity tooling, not April runtime) |
| `test_oulad_metrics.py` | 3 | OULAD + semantics + HTTP/MCP triple oracle |
| `test_low_cadence_b2b_metrics.py` | 4 | Synthetic low-cadence B2B; active, retention, adoption oracles |
| `scripts/low_cadence_b2b_dataset.py` | — | Deterministic A4 event builder |

Maintainer notes: [tests/validation/AGENTS.md](../../tests/validation/AGENTS.md).

---

## Implementation phases

### Phase 1 — Baseline gate (current)

- [x] Document this program (this file) and validation AGENTS guide.
- [x] Confirm Tier 0–2 green in local `pytest tests/validation/` (45 passed, 2 skipped OULAD).
- [x] CI: `.github/workflows/validation.yml` on pull requests and `main` (Postgres + full validation suite).

### Phase 2 — HappyFox semantic golden path

- [x] `tests/validation/test_semantic_contact_center_mock.py`:
  - Full mock ingest via HTTP (`conftest.ingested_mock_dataset`).
  - `seed_contact_center_reporting` (includes semantics seed).
  - Async Tier 2 test with `django_db(transaction=True)` so ingested data is visible to the MCP
    connection; HTTP uses `sync_to_async`.
  - Window `2026-07-05T00:00:00Z` → `2026-09-15T00:00:00Z` on `pm_overview`.
  - HTTP dashboard == MCP `run_semantic_dashboard`.
  - KPI oracle: `total_calls` and `active_accounts` vs raw `call_initiated` / distinct `groups.account`.
- [ ] Extend oracle to additional reports (adoption, funnel) or golden subset as needed.

### Phase 3 — Expand OULAD optional CI

- [x] Document recommended sample sizes for PR vs nightly (`APRIL_OULAD_LEARNERS`, round-two flag)
  in [oulad-stress-test.md](oulad-stress-test.md#ci-and-local-tiers).
- [x] Nightly + manual workflow: `.github/workflows/validation-oulad.yml` (downloads public UCI zip;
  no secrets).

#### When to run which tier

| Context | Command / workflow | OULAD | Sample |
| --- | --- | --- | --- |
| Every PR / `main` push | `validation.yml` | Skipped (2 tests) | Full mock ingest in Tier 2 (~6 min) |
| Local smoke | `APRIL_OULAD_ZIP=… pytest tests/validation/test_oulad_metrics.py` | Yes | Default `APRIL_OULAD_LEARNERS=24` |
| Nightly CI | `validation-oulad.yml` schedule | Yes | 24 learners; round-two off |
| Deep OULAD | `workflow_dispatch` with **round_two** or local `APRIL_OULAD_ROUND_TWO=1` | Yes | Multi-offering replay (~300 enrollments) |

### Phase 4 — New archetype (pick one)

- [x] **A4** low-cadence B2B: [stress-test-low-cadence-b2b.md](stress-test-low-cadence-b2b.md),
  `scripts/low_cadence_b2b_dataset.py`, `tests/validation/test_low_cadence_b2b_metrics.py`.
- [x] One dashboard (`executive_overview`), three report types (active `trend`, `retention`,
  `feature_adoption`), triple oracle + HTTP/MCP parity.
- [ ] **A3** marketplace (or second archetype): mapping doc, synthetic/public data, env gate, validation file.

---

## Adding a new archetype (checklist)

1. **Mapping doc** — actor (`distinct_id`), groups, product key, `$groupidentify` rules, timestamp policy.
2. **Semantic seeds** — published behaviors, audiences, features, dashboard (idempotent command or test fixture).
3. **Independent oracle** — Python over source rows or a second implementation; not copy-paste from
   `reporting.py`.
4. **Tests** — ingest via `ingest_event` or public API; assert reports via `execute_dashboard` / HTTP / MCP.
5. **Update** this file’s archetype table and metrics matrix.
6. **Do not** add June-only metrics to `metric-reference.md` until the calculation ships.

---

## Success criteria for “schema valid”

We consider the current schema **validated for an archetype** when:

- Events and groups ingest without envelope changes.
- Published semantics compile and run without ad hoc SQL.
- Agreed metric set matches oracle within documented tolerances (exact integer counts for discrete metrics).
- HTTP and MCP semantic dashboard calls match for the same parameters.
- Replay/idempotency holds for producer UUIDs.

Failure modes to capture in issues: wrong population basis, current vs historical profile confusion,
partial windows, cross-product `distinct_id` assumptions, missing group context.

---

## Out of scope (this program)

- Load/concurrency benchmarking (OULAD prints smoke timings only).
- PostHog numerical parity (separate validation tool).
- UI/visual regression of demo templates.
- Production SDK or Segment adapter (tracked in product backlog).