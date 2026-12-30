# Validation / stress-test guidance

Repository entry: `AGENTS.md`, `docs/README.md`. Program overview:
`docs/research/stress-test-program.md`. OULAD detail: `docs/research/oulad-stress-test.md`.

## Role

`tests/validation/` holds **cross-layer** checks: real HTTP ingestion, full mock datasets, MCP
clients, optional public-data archives, and semantic dashboards. Prefer adding coverage here when
the risk is integration or metric correctness across adapters—not when a unit test in `tests/semantics/`
is enough.

## Patterns

- **Opt-in heavy data:** gate with `pytest.mark.skipif` and an env var (`APRIL_OULAD_ZIP`). Document
  the variable in the stress-test doc.
- **Triple oracle:** independent counter (CSV/script) → HTTP → MCP when testing trusted dashboards.
- **Determinism:** stable UUIDs (`uuid5` namespaces), fixed periods, no `datetime.now()` in expectations.
- **Ingestion path:** use public `/capture/` and `/bulk/` when the scenario is producer-realistic;
  use `ingest_event` only when HTTP is not the subject under test.
- **Semantics:** create definitions in test setup or via management commands; use `published` status.
- **Failures:** assert with report key, product, period, and population basis in the message.

## Before adding a test

1. Assign a **tier** and **archetype** ID in `stress-test-program.md`.
2. Confirm the metric is not already covered at unit level only.
3. Avoid golden files that duplicate the reporting implementation; prefer an independent oracle.
4. Keep runtime reasonable for default `pytest`; mark slow tests with `@pytest.mark.slow` if we adopt
   that marker later.

## Commands

```sh
# Tier 0–4 default gate (matches CI validation.yml; OULAD still skips without zip)
uv run pytest tests/validation/ -q

# OULAD opt-in (Tier 3; see validation-oulad.yml for nightly)
APRIL_OULAD_ZIP=/path/to/oulad.zip uv run pytest tests/validation/test_oulad_metrics.py -q -s

# OULAD multi-offering replay (deep stress)
APRIL_OULAD_ZIP=/path/to/oulad.zip APRIL_OULAD_ROUND_TWO=1 \
  uv run pytest tests/validation/test_oulad_metrics.py -q -s -k multiple_offerings
```