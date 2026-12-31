"""Checks that a published definition can run, and stays runnable while it is in use."""

from __future__ import annotations

from collections.abc import Iterator

from django.apps import apps
from django.db.models import Q

from analytics_platform.semantics.reporting_contracts import (
    ACCOUNT_HEALTH_REPORTS,
    ReportConfigurationError,
)

PUBLISHED = "published"
MODELS = {
    "behavior": "BehaviorDefinition",
    "audience": "AudienceDefinition",
    "feature": "FeatureDefinition",
    "report": "ReportDefinition",
    "dashboard": "DashboardDefinition",
}
REFERENCE_FIELDS = {
    "behavior_key": "behavior",
    "return_behavior_key": "behavior",
    "entry_behavior_key": "behavior",
    "feature_population_behavior_key": "behavior",
    "activity_behavior_key": "behavior",
    "primary_behavior_key": "behavior",
    "audience_key": "audience",
    "feature_key": "feature",
    "feature_keys": "feature",
    "reports": "report",
    **dict.fromkeys(ACCOUNT_HEALTH_REPORTS, "report"),
}


def publish_definition(model, *, project, product_key: str, key: str, **values):
    """Create or replace one published definition with the same checks as the admin."""
    scope = {"project": project, "product_key": product_key, "key": key}
    definition = model.objects.filter(**scope).first() or model(**scope)
    for name, value in {"description": "", **values, "status": PUBLISHED}.items():
        setattr(definition, name, value)
    definition.full_clean()
    definition.save()
    return definition


def validate_report_references(
    project, *, product_key: str, configuration: dict[str, object]
) -> None:
    for kind, key in sorted(set(_references(configuration))):
        definition = _find(kind, project, key, product_key)
        if definition is None:
            raise ReportConfigurationError(f"Published {kind} {key!r} was not found.")
        if kind == "audience" and definition.object_type != configuration["group_type"]:
            raise ReportConfigurationError(
                f"Audience {key!r} has object type {definition.object_type!r}, "
                f"but the report uses group_type {configuration['group_type']!r}."
            )


def validate_dashboard_references(
    project,
    *,
    product_key: str,
    layout: dict[str, object],
    extra_report_keys: set[str] = frozenset(),
) -> None:
    """Check references; a project-wide dashboard runs for whichever product defines them."""
    scope = product_key or None
    for section in layout["sections"]:
        for key in section["reports"]:
            if key not in extra_report_keys and _find("report", project, key, scope) is None:
                raise ReportConfigurationError(
                    f"Dashboard references unknown published reports: {key!r}."
                )
    account_health = layout.get("account_health")
    if account_health is None:
        return
    for field, report_type in ACCOUNT_HEALTH_REPORTS.items():
        key = account_health[field]
        if _find("report", project, key, scope, report_type=report_type) is None:
            raise ReportConfigurationError(
                f"account_health.{field} {key!r} must be a published {report_type} report."
            )
    for kind, key in sorted(set(_references(account_health))):
        if kind != "report" and _find(kind, project, key, scope) is None:
            raise ReportConfigurationError(f"Published {kind} {key!r} was not found.")


def validate_not_in_use(definition) -> None:
    """Reject archiving or re-keying a published definition that others still resolve to."""
    model = type(definition)
    stored = model.objects.filter(pk=definition.pk, status=PUBLISHED).first()
    if stored is None:
        return
    withdrawn = definition.status != PUBLISHED
    if not withdrawn and (stored.key, stored.product_key) == (
        definition.key,
        definition.product_key,
    ):
        return
    kind = next(kind for kind, name in MODELS.items() if name == model.__name__)
    dependents = [
        (dependent_kind, dependent.key)
        for dependent_kind, field in (("report", "configuration"), ("dashboard", "layout"))
        for dependent in _published(dependent_kind, stored.project)
        if (kind, stored.key) in _references(getattr(dependent, field))
        and _breaks(dependent_kind, dependent, kind, stored, definition, withdrawn)
    ]
    if kind == "behavior" and withdrawn:
        features = stored.features.filter(status=PUBLISHED)
        dependents += [("feature", key) for key in features.values_list("key", flat=True)]
    if dependents:
        users = ", ".join(f"{kind} {key!r}" for kind, key in sorted(dependents))
        raise ReportConfigurationError(f"{stored.key!r} is still used by published {users}.")


def _breaks(dependent_kind, dependent, kind, stored, changed, withdrawn) -> bool:
    scope = dependent.product_key
    if dependent_kind == "dashboard":
        scope = scope or None
    if scope is not None and stored.product_key not in {scope, ""}:
        return False  # The dependent resolves this key in another product.
    if (
        not withdrawn
        and changed.key == stored.key
        and (scope is None or changed.product_key in {scope, ""})
    ):
        return False
    return not _published(kind, stored.project, stored.key, scope).exclude(pk=stored.pk).exists()


def _references(value: object) -> Iterator[tuple[str, str]]:
    """Yield every (kind, key) that a report configuration or dashboard layout refers to."""
    if isinstance(value, list):
        for item in value:
            yield from _references(item)
    elif isinstance(value, dict):
        for field, item in value.items():
            if kind := REFERENCE_FIELDS.get(field):
                keys = item if isinstance(item, list) else [item]
                yield from ((kind, key) for key in keys if isinstance(key, str) and key)
            else:
                yield from _references(item)


def _published(kind: str, project, key: str | None = None, product_key: str | None = None):
    """Published definitions of one kind; no product_key means any product."""
    query = apps.get_model("semantics", MODELS[kind]).objects.filter(
        project=project, status=PUBLISHED
    )
    if key is not None:
        query = query.filter(key=key)
    if product_key is not None:
        query = query.filter(Q(product_key=product_key) | Q(product_key=""))
    return query


def _find(kind, project, key, product_key, **expected):
    """Resolve like execution does: the product's own definition before a project-wide one."""
    candidates = _published(kind, project, key, product_key).order_by("-product_key")
    if product_key is not None:
        candidates = candidates[:1]
    return next(
        (
            definition
            for definition in candidates
            if all(getattr(definition, name) == value for name, value in expected.items())
        ),
        None,
    )
