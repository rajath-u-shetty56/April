# Script guidance

Repository entry: `AGENTS.md` and `docs/README.md` (mock data and validation tests). Scripts provide
reproducible setup, mock ingestion, verification, and external comparison data.

| Script | Role |
| --- | --- |
| `mock_analytics_dataset.py` | Tier 0–2 synthetic multi-product dataset |
| `low_cadence_b2b_dataset.py` | Tier 4 sparse monthly enterprise fixture — see `docs/research/stress-test-low-cadence-b2b.md` |

- Keep fixtures deterministic: fixed seeds, explicit time ranges, stable account and actor keys.
- Treat generated data as realistic B2B SaaS behavior, not as a hidden dependency of production code.
- Use the public ingestion contract whenever the script is meant to simulate a producer.
- Reuse event UUIDs on retries and make reruns safe or clearly document when a clean project is needed.
- Keep local and external comparison scripts semantically aligned so equivalent questions use the
  same events, timestamps, groups, and properties.
- Generate local and external comparison payloads from the same canonical dataset when parity is the
  purpose of the script.
- Never commit real credentials. Read secrets and endpoints from environment variables.
- Do not encode platform rules solely in a fixture; shared behavior must be implemented and tested in
  application services.
- Include enough variation to exercise growth, stable usage, limited decline, feature adoption,
  inactivity, and missing optional properties without making every account an extreme case.
- When deterministic event content changes, prefer a new disposable project over conflicting with
  event UUIDs that were already ingested. Update manifests, expected counts, and validation assertions
  together.
