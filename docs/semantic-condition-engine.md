# Semantic condition engine

The condition engine turns configured SaaS concepts into reusable rules over the
generic event model. It contains no Helpdesk or Contact Center names. Product
meaning belongs in semantic definitions; the engine only validates and evaluates
their condition JSON.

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
`exists` distinguishes a present `null` from a missing path. Numeric type problems
become structured warnings in the evaluation result.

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

This phase evaluates one condition against an event and optional group state. It
does not yet translate conditions into database queries, reconstruct historical
group state, define reports, or render dashboards. Those consumers can reuse this
grammar without changing the event schema.
