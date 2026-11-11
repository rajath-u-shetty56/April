from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Count
from django.db.models.fields.json import KeyTextTransform

from analytics_platform.analytics.contracts import AnalyticsInputError, Scope, TimeRange
from analytics_platform.catalog.models import Project
from analytics_platform.events.models import Event
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.query_compiler import apply_event_condition

RESERVED_PROFILE_EVENT = "$groupidentify"


@dataclass(frozen=True)
class BehaviorUsageResult:
    scope: Scope
    period: TimeRange
    behavior: BehaviorDefinition
    event_count: int
    distinct_id_count: int
    group_type: str | None = None
    distinct_group_count: int | None = None

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "scope": self.scope.to_dict(),
            "period": self.period.as_dict(),
            "definition": {
                "key": self.behavior.key,
                "name": self.behavior.name,
                "product_key": self.behavior.product_key,
            },
            "event_count": self.event_count,
            "distinct_id_count": self.distinct_id_count,
            "identifier_semantics": "exact_distinct_id_equality",
        }
        if self.group_type is not None:
            result["group_type"] = self.group_type
            result["distinct_group_count"] = self.distinct_group_count
        return result


def resolve_behavior(
    project: Project,
    product_key: str,
    key: str,
) -> BehaviorDefinition:
    return _resolve_published(
        BehaviorDefinition,
        project,
        product_key,
        key,
        label="behavior",
    )


def resolve_audience(
    project: Project,
    product_key: str,
    key: str,
) -> AudienceDefinition:
    return _resolve_published(
        AudienceDefinition,
        project,
        product_key,
        key,
        label="audience",
    )


def resolve_feature(
    project: Project,
    product_key: str,
    key: str,
) -> FeatureDefinition:
    feature = _resolve_published(
        FeatureDefinition.objects.select_related("behavior"),
        project,
        product_key,
        key,
        label="feature",
    )
    behavior = feature.behavior
    if behavior.status != SemanticDefinitionStatus.PUBLISHED:
        raise AnalyticsInputError("feature requires a published behavior")
    if behavior.project_id != project.pk or (
        behavior.product_key and behavior.product_key != feature.product_key
    ):
        raise AnalyticsInputError("feature behavior has an incompatible scope")
    return feature


def query_behavior_usage(
    project: Project,
    *,
    product_key: str,
    behavior_key: str,
    period: TimeRange,
    group_type: str | None = None,
) -> BehaviorUsageResult:
    behavior = resolve_behavior(project, product_key, behavior_key)
    query = Event.objects.filter(
        project=project,
        timestamp__gte=period.start,
        timestamp__lt=period.end,
    ).exclude(event=RESERVED_PROFILE_EVENT)
    query = apply_event_condition(query, behavior.condition)
    aggregations = {
        "event_count": Count("id"),
        "distinct_id_count": Count("distinct_id", distinct=True),
    }
    normalized_group_type = None
    if group_type is not None:
        normalized_group_type = _nonblank(group_type, "group_type")
        aggregations["distinct_group_count"] = Count(
            KeyTextTransform(normalized_group_type, "groups"),
            distinct=True,
        )
    values = query.aggregate(**aggregations)
    return BehaviorUsageResult(
        scope=Scope(project.pk),
        period=period,
        behavior=behavior,
        event_count=values["event_count"] or 0,
        distinct_id_count=values["distinct_id_count"] or 0,
        group_type=normalized_group_type,
        distinct_group_count=(
            values.get("distinct_group_count") or 0
            if normalized_group_type is not None
            else None
        ),
    )


def _resolve_published(model_or_queryset, project, product_key, key, *, label):
    product_key = _nonblank(product_key, "product_key")
    key = _nonblank(key, f"{label}_key")
    queryset = (
        model_or_queryset.objects.all()
        if hasattr(model_or_queryset, "objects")
        else model_or_queryset
    )
    queryset = queryset.filter(
        project=project,
        key=key,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    definition = queryset.filter(product_key=product_key).first()
    if definition is None:
        definition = queryset.filter(product_key="").first()
    if definition is None:
        raise AnalyticsInputError(f"published {label} was not found")
    return definition


def _nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AnalyticsInputError(f"{name} must be a nonblank string")
    return value
