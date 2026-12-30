from __future__ import annotations

from analytics_platform.analytics.group_queries import BehaviorStep
from analytics_platform.semantics.reporting_helpers import _behavior_events
from analytics_platform.semantics.services import resolve_behavior


def resolve_funnel_steps(project, product_key: str, steps: list[dict[str, object]], period):
    """Resolve behavior steps to their complete condition; pass raw event steps through."""
    resolved = []
    for step in steps:
        if not step.get("behavior_key"):
            resolved.append(step)
            continue
        behavior = resolve_behavior(project, product_key, step["behavior_key"])
        resolved.append(
            BehaviorStep(
                label=step.get("label") or behavior.name,
                behavior_key=behavior.key,
                events=_behavior_events(project, behavior.condition, period),
            )
        )
    return resolved
