from __future__ import annotations

from dataclasses import dataclass


class ConditionConfigurationError(ValueError):
    """Raised when a semantic condition does not follow the supported grammar."""


@dataclass(frozen=True)
class EvaluationResult:
    matched: bool
    reasons: tuple[str, ...] = ()
    warnings: tuple[dict[str, object], ...] = ()


_MISSING = object()
_LOGICAL_KEYS = frozenset({"all", "any", "not"})
_OPERATORS = frozenset(
    {
        "equals",
        "not_equals",
        "in",
        "exists",
        "greater_than",
        "greater_than_or_equal",
        "less_than",
        "less_than_or_equal",
    }
)
_NUMERIC_OPERATORS = frozenset(
    {"greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal"}
)
_PATH_ROOTS = frozenset({"properties", "groups", "group"})


def validate_condition(condition: object, *, max_depth: int = 10) -> None:
    """Validate a condition without evaluating product-specific meaning."""

    if max_depth < 1:
        raise ValueError("max_depth must be at least 1")
    _validate_node(condition, depth=1, max_depth=max_depth)


def evaluate_condition(
    condition: dict[str, object], context: dict[str, object]
) -> EvaluationResult:
    """Evaluate a valid condition against an event and optional group state."""

    validate_condition(condition)
    return _evaluate_node(condition, context)


def condition_paths(condition: dict[str, object]) -> tuple[str, ...]:
    """Return predicate paths after validating the complete condition."""

    return tuple(predicate["path"] for predicate in condition_predicates(condition))


def condition_predicates(condition: dict[str, object]) -> tuple[dict[str, object], ...]:
    """Return leaf predicates after validating the complete condition."""

    validate_condition(condition)
    predicates: list[dict[str, object]] = []
    _collect_predicates(condition, predicates)
    return tuple(predicates)


def _collect_predicates(
    node: dict[str, object], predicates: list[dict[str, object]]
) -> None:
    if "all" in node:
        for child in node["all"]:
            _collect_predicates(child, predicates)
    elif "any" in node:
        for child in node["any"]:
            _collect_predicates(child, predicates)
    elif "not" in node:
        _collect_predicates(node["not"], predicates)
    else:
        predicates.append(node)


def _validate_node(node: object, *, depth: int, max_depth: int) -> None:
    if depth > max_depth:
        raise ConditionConfigurationError(f"Condition exceeds maximum depth of {max_depth}.")
    if not isinstance(node, dict):
        raise ConditionConfigurationError("Each condition node must be an object.")

    logical_keys = _LOGICAL_KEYS.intersection(node)
    if logical_keys:
        if len(logical_keys) != 1 or len(node) != 1:
            raise ConditionConfigurationError(
                "A logical condition must contain exactly one of: all, any, or not."
            )
        key = next(iter(logical_keys))
        value = node[key]
        if key in {"all", "any"}:
            if not isinstance(value, list) or not value:
                raise ConditionConfigurationError(f"'{key}' must be a non-empty list.")
            for child in value:
                _validate_node(child, depth=depth + 1, max_depth=max_depth)
        else:
            _validate_node(value, depth=depth + 1, max_depth=max_depth)
        return

    allowed = {"path", "operator", "value"}
    unknown = set(node) - allowed
    if unknown:
        raise ConditionConfigurationError(
            f"Unknown condition field(s): {', '.join(sorted(unknown))}."
        )
    if "path" not in node or "operator" not in node:
        raise ConditionConfigurationError("A predicate requires 'path' and 'operator'.")

    path = node["path"]
    operator = node["operator"]
    _validate_path(path)
    if not isinstance(operator, str) or operator not in _OPERATORS:
        raise ConditionConfigurationError(f"Unsupported operator: {operator!r}.")

    if operator == "exists":
        if "value" in node and not isinstance(node["value"], bool):
            raise ConditionConfigurationError("'exists' value must be a boolean when provided.")
        return
    if "value" not in node:
        raise ConditionConfigurationError(f"'{operator}' requires a value.")
    if operator == "in" and not isinstance(node["value"], list):
        raise ConditionConfigurationError("'in' requires a list value.")
    if operator in _NUMERIC_OPERATORS and not _is_number(node["value"]):
        raise ConditionConfigurationError(f"'{operator}' requires a numeric value.")


def _validate_path(path: object) -> None:
    if not isinstance(path, str) or not path:
        raise ConditionConfigurationError("Condition path must be a non-empty string.")
    if path in {"event", "distinct_id"}:
        return
    parts = path.split(".")
    if parts[0] not in _PATH_ROOTS or len(parts) < 2 or any(not part for part in parts):
        raise ConditionConfigurationError(
            "Path must be event, distinct_id, properties.*, groups.*, or group.*."
        )


def _evaluate_node(node: dict[str, object], context: dict[str, object]) -> EvaluationResult:
    if "all" in node:
        reasons: list[str] = []
        warnings: list[dict[str, object]] = []
        for child in node["all"]:  # type: ignore[union-attr]
            result = _evaluate_node(child, context)
            reasons.extend(result.reasons)
            warnings.extend(result.warnings)
            if not result.matched:
                return EvaluationResult(False, tuple(reasons), tuple(warnings))
        return EvaluationResult(True, tuple(reasons), tuple(warnings))

    if "any" in node:
        reasons = []
        warnings = []
        for child in node["any"]:  # type: ignore[union-attr]
            result = _evaluate_node(child, context)
            if result.matched:
                return result
            reasons.extend(result.reasons)
            warnings.extend(result.warnings)
        return EvaluationResult(False, tuple(reasons), tuple(warnings))

    if "not" in node:
        result = _evaluate_node(node["not"], context)  # type: ignore[arg-type]
        return EvaluationResult(not result.matched, result.reasons, result.warnings)

    path = node["path"]
    operator = node["operator"]
    actual = _read_path(path, context)
    expected = node.get("value")

    if operator == "exists":
        expected_exists = node.get("value", True)
        matched = (actual is not _MISSING) is expected_exists
        return _predicate_result(matched, path, operator)

    if operator in _NUMERIC_OPERATORS:
        if not _is_number(actual):
            warning = {
                "code": "incompatible_property_type",
                "path": path,
                "expected": "number",
                "observed": _json_type(actual),
            }
            return EvaluationResult(
                False,
                (f"{path} could not be compared with {operator}.",),
                (warning,),
            )
        comparisons = {
            "greater_than": actual > expected,
            "greater_than_or_equal": actual >= expected,
            "less_than": actual < expected,
            "less_than_or_equal": actual <= expected,
        }
        return _predicate_result(comparisons[operator], path, operator)

    if actual is _MISSING:
        return _predicate_result(False, path, operator)
    if operator == "equals":
        matched = type(actual) is type(expected) and actual == expected
    elif operator == "not_equals":
        matched = not (type(actual) is type(expected) and actual == expected)
    else:
        matched = any(type(actual) is type(item) and actual == item for item in expected)
    return _predicate_result(matched, path, operator)


def _read_path(path: str, context: dict[str, object]) -> object:
    event = context.get("event")
    event_data = event if isinstance(event, dict) else {}
    if path in {"event", "distinct_id"}:
        return event_data.get(path, _MISSING)

    root, *parts = path.split(".")
    if root in {"properties", "groups"}:
        current: object = event_data.get(root, _MISSING)
    else:
        current = context.get("group", _MISSING)
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _predicate_result(matched: bool, path: str, operator: str) -> EvaluationResult:
    if matched:
        return EvaluationResult(True)
    return EvaluationResult(False, (f"{path} did not satisfy {operator}.",))


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _json_type(value: object) -> str:
    if value is _MISSING:
        return "missing"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if _is_number(value):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__
