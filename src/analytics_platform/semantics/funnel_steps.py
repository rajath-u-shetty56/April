from __future__ import annotations

from analytics_platform.semantics.conditions import condition_predicates
from analytics_platform.semantics.reporting_contracts import ReportConfigurationError
from analytics_platform.semantics.services import resolve_behavior


def resolve_funnel_steps(project, product_key: str, steps: list[dict[str, object]]) -> list[dict]:
    resolved = []
    for index, step in enumerate(steps):
        if step.get("behavior_key"):
            behavior = resolve_behavior(project, product_key, step["behavior_key"])
            label = step.get("label") or behavior.name
            event_name = _primary_event_name(behavior.condition, index)
            resolved_product = behavior.product_key or product_key
            if not resolved_product:
                raise ReportConfigurationError(
                    f"steps[{index}] behavior requires a product scope."
                )
            resolved.append(
                {
                    "label": label,
                    "event": event_name,
                    "product": resolved_product,
                    **({"filters": step["filters"]} if step.get("filters") else {}),
                }
            )
            continue
        for field in ("label", "event", "product"):
            if not isinstance(step.get(field), str) or not step[field].strip():
                raise ReportConfigurationError(f"steps[{index}].{field} must be a nonblank string.")
        resolved.append(step)
    return resolved


def _primary_event_name(condition: dict[str, object], index: int) -> str:
    for predicate in condition_predicates(condition):
        if predicate["path"] == "event" and predicate["operator"] == "equals":
            value = predicate["value"]
            if isinstance(value, str) and value.strip():
                return value
    raise ReportConfigurationError(
        f"steps[{index}] behavior must include a single event equals condition."
    )