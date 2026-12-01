from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Count
from django.db.models.fields.json import KeyTextTransform

from analytics_platform.analytics.contracts import (
    AnalyticsInputError,
    BoundedList,
    Scope,
    TimeRange,
    validate_limit,
)
from analytics_platform.catalog.models import Project
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GROUP_TYPE_MAX_LENGTH, GroupProfile
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.query_compiler import (
    apply_event_condition,
    apply_group_condition,
)

RESERVED_PROFILE_EVENT = "$groupidentify"
MAX_ELIGIBLE_GROUPS = 20_000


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


@dataclass(frozen=True)
class FeatureAdoptionResult:
    scope: Scope
    period: TimeRange
    feature: FeatureDefinition
    audience: AudienceDefinition
    group_type: str
    numerator: int
    denominator: int
    total_matching_events: int
    adopting_groups: BoundedList[dict[str, object]]
    eligible_group_keys: BoundedList[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "scope": self.scope.to_dict(),
            "period": self.period.as_dict(),
            "feature": {
                "key": self.feature.key,
                "name": self.feature.name,
                "product_key": self.feature.product_key,
                "behavior_key": self.feature.behavior.key,
            },
            "audience": {
                "key": self.audience.key,
                "name": self.audience.name,
                "product_key": self.audience.product_key,
                "object_type": self.audience.object_type,
            },
            "group_type": self.group_type,
            "state_basis": "current_group_profile",
            "numerator": self.numerator,
            "denominator": self.denominator,
            "adoption_rate": (
                round(self.numerator * 100 / self.denominator, 2) if self.denominator else 0.0
            ),
            "event_depth": {
                "total_matching_events": self.total_matching_events,
                "groups": self.adopting_groups.to_dict(),
            },
            "eligible_group_keys": self.eligible_group_keys.to_dict(),
        }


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
    query = _apply_event_condition(query, behavior.condition)
    aggregations = {
        "event_count": Count("id"),
        "distinct_id_count": Count("distinct_id", distinct=True),
    }
    normalized_group_type = None
    if group_type is not None:
        normalized_group_type = _group_type(group_type)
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


def analyze_feature_adoption(
    project: Project,
    *,
    product_key: str,
    feature_key: str,
    audience_key: str,
    period: TimeRange,
    group_type: str,
    limit: int = 50,
    eligible_group_keys: set[str] | None = None,
) -> FeatureAdoptionResult:
    limit = validate_limit(limit)
    group_type = _group_type(group_type)
    feature = resolve_feature(project, product_key, feature_key)
    audience = resolve_audience(project, product_key, audience_key)
    if audience.object_type != group_type:
        raise AnalyticsInputError("audience object type does not match group_type")

    eligible = GroupProfile.objects.filter(
        project=project,
        group_type=group_type,
    )
    eligible = _apply_group_condition(eligible, audience.condition)
    if eligible_group_keys is not None:
        eligible = eligible.filter(group_key__in=eligible_group_keys)
    denominator = eligible.count()
    if denominator > MAX_ELIGIBLE_GROUPS:
        raise AnalyticsInputError(
            f"feature adoption is limited to {MAX_ELIGIBLE_GROUPS} eligible groups; "
            "use a narrower audience"
        )

    behavior_events = Event.objects.filter(
        project=project,
        timestamp__gte=period.start,
        timestamp__lt=period.end,
    ).exclude(event=RESERVED_PROFILE_EVENT)
    behavior_events = _apply_event_condition(behavior_events, feature.behavior.condition)
    behavior_events = behavior_events.annotate(
        _semantic_group_key=KeyTextTransform(group_type, "groups")
    ).filter(_semantic_group_key__in=eligible.values("group_key"))

    grouped = (
        behavior_events.values("_semantic_group_key")
        .annotate(
            event_count=Count("id"),
            distinct_id_count=Count("distinct_id", distinct=True),
        )
        .order_by("-event_count", "_semantic_group_key")
    )
    numerator = grouped.count()
    group_rows = [
        {
            "group_key": row["_semantic_group_key"],
            "event_count": row["event_count"],
            "distinct_id_count": row["distinct_id_count"],
        }
        for row in grouped[:limit]
    ]
    eligible_keys = list(
        eligible.order_by("group_key").values_list("group_key", flat=True)[:limit]
    )
    return FeatureAdoptionResult(
        scope=Scope(project.pk),
        period=period,
        feature=feature,
        audience=audience,
        group_type=group_type,
        numerator=numerator,
        denominator=denominator,
        total_matching_events=behavior_events.count(),
        adopting_groups=BoundedList.from_items(
            group_rows,
            limit=limit,
            total_count=numerator,
        ),
        eligible_group_keys=BoundedList.from_items(
            eligible_keys,
            limit=limit,
            total_count=denominator,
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


def _group_type(value: object) -> str:
    value = _nonblank(value, "group_type")
    if len(value) > GROUP_TYPE_MAX_LENGTH:
        raise AnalyticsInputError(
            f"group_type must be at most {GROUP_TYPE_MAX_LENGTH} characters"
        )
    return value


def _apply_event_condition(queryset, condition):
    try:
        return apply_event_condition(queryset, condition)
    except ValueError as error:
        raise AnalyticsInputError("published behavior condition cannot be queried") from error


def _apply_group_condition(queryset, condition):
    try:
        return apply_group_condition(queryset, condition)
    except ValueError as error:
        raise AnalyticsInputError("published audience condition cannot be queried") from error
