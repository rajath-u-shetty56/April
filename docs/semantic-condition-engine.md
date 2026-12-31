# Semantic condition engine

The condition engine turns configured SaaS concepts into reusable rules over the
generic event model. It contains no Helpdesk or Contact Center names. Product
meaning belongs in semantic definitions; the engine only validates their condition
JSON and compiles it to PostgreSQL.

## Condition shape

A leaf compares one supported path:

```json
{
  "path": "properties.product",
  "operator": "equals",
  "value": "contact_center"
}
```

Rules can be combined:

```json
{
  "all": [
    {"path": "event", "operator": "equals", "value": "call_connected"},
    {"path": "groups.account", "operator": "exists"}
  ]
}
```

Supported logical nodes are `all`, `any`, and `not`. Supported paths are:

- `event` and `distinct_id` for common event fields;
- `properties.*` for event properties;
- `groups.*` for group keys attached to an event;
- `group.*` for the current group profile supplied by the caller.

Supported operators are `equals`, `not_equals`, `in`, `exists`, `greater_than`,
`greater_than_or_equal`, `less_than`, and `less_than_or_equal`.

Types are strict. A string number does not equal or compare as a JSON number.
`exists` distinguishes a present `null` from a missing path. A nested path is missing
when any parent is absent or is not an object. A missing or non-numeric value does not
match a numeric comparison, and `not` therefore matches it.

## Definition lifecycle

Draft behavior and audience definitions may contain an unfinished JSON object.
Publishing requires a fully valid executable condition. This lets an administrator
save work without allowing broken definitions into trusted analytics.

## Contact Center setup

The initial Contact Center definitions are ordinary configuration created by:

```text
python manage.py seed_contact_center_semantics --project-id <project UUID>
```

Running the command again updates the known Contact Center definitions without
creating duplicates. It does not change other products or projects.

## Current boundary

**Implemented:** validate conditions in Python; compile published
behavior and current group-profile audience conditions to PostgreSQL through
`semantics/query_compiler.py`; enforce publish-time validation so draft definitions
can be incomplete while published definitions must execute safely.

**Deferred:** reconstruct historical group profile state for semantic audience
evaluation at report time; change the grammar or strict typing rules without a
documented migration path.

Report and dashboard models, the reporting runner, and MCP or HTTP adapters reuse
this grammar but are documented in `docs/semantic-reporting.md` and
`docs/semantic-query-service.md`.
