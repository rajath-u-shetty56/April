# Validation / stress-test guidance

Repository entry: `AGENTS.md`, `docs/README.md`. Program overview:
`docs/research/stress-test-program.md`.

## Role

`tests/validation/` holds **cross-layer** checks: real HTTP ingestion, full mock datasets, MCP
clients, and semantic dashboards. Prefer adding coverage here when
the risk is integration or metric correctness across adapters—not when a unit test in `tests/semantics/`
is enough.

## Patterns

- **Self-contained:** every test must run from a fresh clone with only PostgreSQL (`compose.yaml`)
  running. No downloads, personal databases, `.env` values, or skip-unless-configured tests. Build
  data in code, as `scripts/*_dataset.py` does; do not commit data files.
- **Triple oracle:** independent counter (CSV/script) → HTTP → MCP when testing trusted dashboards.
- **Determinism:** stable UUIDs (`uuid5` namespaces), fixed periods, no `datetime.now()` in expectations.
- **Ingestion path:** use public `/capture/` and `/bulk/` when the scenario is producer-realistic;
  use `ingest_event` only when HTTP is not the subject under test. Ingesting the full mock dataset
  takes over a minute, so use the `stored_mock_dataset` fixture when ingestion is not the subject.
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
# Same tests CI runs
uv run pytest tests/validation/ -q
```
