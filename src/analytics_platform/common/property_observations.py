from django.db import models
from django.utils import timezone

OBSERVATION_FIELDS = ("observed_non_null_types", "nullable", "first_seen_at", "last_seen_at")


def observed_non_null_type(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    raise TypeError(f"Unsupported JSON property value: {type(value).__name__}")


def observe_properties(
    model: type[models.Model],
    scope: dict[str, object],
    properties: dict[str, object],
    occurred_at,
) -> None:
    """Merge type and timestamp observations without retaining property values.

    Observations only ever widen, so an unlocked read can safely decide that nothing changed.
    Rows that do change are locked together, in one order, and merged again before saving.
    """
    observed = {
        model.hash_property_name(name): (name, value)
        for name, value in sorted(properties.items())
        if isinstance(name, str)
    }
    known = {
        definition.property_name_hash: definition
        for definition in model.objects.filter(**scope, property_name_hash__in=observed)
    }
    changed_hashes = []
    for name_hash, (name, value) in observed.items():
        definition = known.get(name_hash)
        if definition is None:
            property_type = observed_non_null_type(value)
            definition, created = model.objects.get_or_create(
                **scope,
                property_name_hash=name_hash,
                defaults={
                    "property_name": name,
                    "observed_non_null_types": [property_type] if property_type else [],
                    "nullable": value is None,
                    "first_seen_at": occurred_at,
                    "last_seen_at": occurred_at,
                },
            )
            if created:
                continue
        if definition.property_name != name:
            raise RuntimeError("Property name hash collision")
        if _merge_observation(definition, value, occurred_at):
            changed_hashes.append(name_hash)
    if not changed_hashes:
        return

    locked = list(
        model.objects.select_for_update()
        .filter(**scope, property_name_hash__in=changed_hashes)
        .order_by("pk")
    )
    now = timezone.now()
    for definition in locked:
        _merge_observation(definition, observed[definition.property_name_hash][1], occurred_at)
        definition.updated_at = now
    model.objects.bulk_update(locked, (*OBSERVATION_FIELDS, "updated_at"))


def _merge_observation(definition, value, occurred_at) -> bool:
    before = [getattr(definition, field) for field in OBSERVATION_FIELDS]
    types = set(definition.observed_non_null_types)
    if (property_type := observed_non_null_type(value)) is not None:
        types.add(property_type)
    definition.observed_non_null_types = sorted(types)
    definition.nullable = definition.nullable or value is None
    definition.first_seen_at = min(definition.first_seen_at or occurred_at, occurred_at)
    definition.last_seen_at = max(definition.last_seen_at or occurred_at, occurred_at)
    return before != [getattr(definition, field) for field in OBSERVATION_FIELDS]
