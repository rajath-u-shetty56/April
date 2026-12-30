# MCP adapter guidance

Repository entry: `AGENTS.md` and `docs/README.md`. Read the analytics and MCP sections of
`docs/architecture.md`, `docs/semantic-reporting.md`, and `docs/semantic-query-service.md` before
editing.

- MCP is an interface over deterministic analytics services, not a second analytics engine.
- Prefer a small set of composable discovery and query tools. Add a specialized tool only when it
  encodes a reusable SaaS concept with semantics that a generic query cannot safely express.
- Scope every request to the configured project. Callers cannot override it.
- Keep inputs typed and bounded: time windows, dimensions, filters, limits, and supported operations.
- Do not expose arbitrary SQL, raw identity lists, secrets, internal paths, tracebacks, or database
  errors.
- Return interpretation metadata, population bases, truncation state, and reliability limitations so
  the LLM does not invent them.
- Let the LLM choose tools and explain results; keep counting, joins, funnels, comparisons, adoption,
  and state reconstruction deterministic in application code.
- Use the same report/query services as the dashboard. A presentation-layer difference must not
  produce a different metric.
- Use stable, sanitized errors and verify that one failed tool call does not break later calls.

Tests should assert tool schemas, project isolation, error sanitization, response limits, and parity
with the underlying service result.
