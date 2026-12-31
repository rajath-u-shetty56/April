from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Case, CharField, F, Func, JSONField, Q, QuerySet, Value, When
from django.db.models.fields.json import HasKey, KeyTransform
from django.db.models.lookups import Exact

from analytics_platform.semantics.conditions import validate_condition


class SemanticQueryError(ValueError):
    """Raised when a valid condition cannot be applied to a query target."""


_LOOKUPS = {
    "equals": "exact",
    "not_equals": "exact",
    "in": "in",
    "greater_than": "gt",
    "greater_than_or_equal": "gte",
    "less_than": "lt",
    "less_than_or_equal": "lte",
}
_NUMERIC_OPERATORS = {
    "greater_than",
    "greater_than_or_equal",
    "less_than",
    "less_than_or_equal",
}


@dataclass
class _Compiler:
    target: str
    aliases: dict[str, object] = field(default_factory=dict)
    alias_index: int = 0

    def compile(self, node: dict[str, object]) -> Q:
        if "all" in node:
            result = Q()
            for child in node["all"]:
                result &= self.compile(child)
            return result
        if "any" in node:
            result = Q(pk__in=[])
            for child in node["any"]:
                result |= self.compile(child)
            return result
        if "not" in node:
            return ~self.compile(node["not"])
        return self._predicate(node)

    def _predicate(self, node: dict[str, object]) -> Q:
        path = node["path"]
        operator = node["operator"]
        value = node.get("value")
        parts = path.split(".")

        if self.target == "event" and path in {"event", "distinct_id"}:
            return self._direct_predicate(path, operator, value)
        if self.target == "event" and parts[0] in {"properties", "groups"}:
            return self._json_predicate(parts[0], parts[1:], operator, value)
        if self.target == "group" and parts[0] == "group":
            return self._json_predicate("properties", parts[1:], operator, value)

        expected = (
            "event, distinct_id, properties.*, or groups.*"
            if self.target == "event"
            else "group.*"
        )
        subject = "event" if self.target == "group" else "group profile"
        raise SemanticQueryError(f"{path!r} is an {subject} path; expected {expected}.")

    def _direct_predicate(self, field_name: str, operator: str, value: object) -> Q:
        if operator == "exists":
            return Q(**{f"{field_name}__isnull": not node_exists(value)})
        if operator in _NUMERIC_OPERATORS:
            raise SemanticQueryError(f"Numeric comparison is not supported for {field_name}.")
        candidates = value if operator == "in" else [value]
        if not isinstance(candidates, list) or any(
            not isinstance(item, str) for item in candidates
        ):
            raise SemanticQueryError(f"{field_name} conditions require string values.")
        lookup = _LOOKUPS[operator]
        result = Q(**{f"{field_name}__{lookup}": value})
        if operator == "not_equals":
            result = ~result
        return result

    def _json_predicate(
        self,
        field_name: str,
        keys: list[str],
        operator: str,
        value: object,
    ) -> Q:
        parent: object = F(field_name)
        for key in keys[:-1]:
            parent = _object_or_empty(KeyTransform(key, parent))
        present = Q(HasKey(parent, keys[-1]))
        if operator == "exists":
            return present if node_exists(value) else ~present

        expression = KeyTransform(keys[-1], parent)
        alias = self._alias("value", expression)
        comparison = Q(**{f"{alias}__{_LOOKUPS[operator]}": value})
        if operator == "not_equals":
            comparison = ~comparison
        if operator in _NUMERIC_OPERATORS:
            type_alias = self._alias(
                "type",
                Func(expression, function="jsonb_typeof", output_field=CharField()),
            )
            comparison = Q(**{type_alias: "number"}) & comparison
        return present & comparison

    def _alias(self, label: str, expression: object) -> str:
        alias = f"_semantic_{label}_{self.alias_index}"
        self.alias_index += 1
        self.aliases[alias] = expression
        return alias


def _object_or_empty(expression: object) -> Case:
    """Read an absent or non-object parent as {}, so its keys are missing instead of NULL."""
    json_type = Func(expression, function="jsonb_typeof", output_field=CharField())
    return Case(
        When(Exact(json_type, Value("object")), then=expression),
        default=Value({}, output_field=JSONField()),
        output_field=JSONField(),
    )


def node_exists(value: object) -> bool:
    return True if value is None else bool(value)


def apply_event_condition(queryset: QuerySet, condition: dict[str, object]) -> QuerySet:
    return _apply_condition(queryset, condition, target="event")


def apply_group_condition(queryset: QuerySet, condition: dict[str, object]) -> QuerySet:
    return _apply_condition(queryset, condition, target="group")


def _apply_condition(
    queryset: QuerySet,
    condition: dict[str, object],
    *,
    target: str,
) -> QuerySet:
    validate_condition(condition)
    compiler = _Compiler(target=target)
    predicate = compiler.compile(condition)
    return queryset.alias(**compiler.aliases).filter(predicate)
