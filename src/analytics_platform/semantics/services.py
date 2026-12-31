from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Count, QuerySet
from django.db.models.fields.json import KeyTextTransform

from analytics_platform.analytics.arguments import group_type_name, nonblank
from analytics_platform.analytics.contracts import (
    MAX_ANALYSIS_GROUPS,
    AnalyticsInputError,
    BoundedList,
    Scope,
    TimeRange,
    validate_limit,
)
from analytics_platform.catalog.models import Project
from analytics_platform.events.models import GROUP_IDENTIFY_EVENT, Event
from analytics_platform.group_analytics.models import GroupProfile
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

MAX_ELIGIBLE_GROUPS = MAX_ANALYSIS_GROUPS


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


def resolve_published(
    model_or_queryset,
    project: Project,
    product_key: str,
    key: str,
    *,
    label: str,
    missing_error: type[AnalyticsInputError] = AnalyticsInputError,
):
    """Resolve a key to the product's own published definition, then a project-wide one."""
    product_key = nonblank(product_key, "product_key")
    key = nonblank(key, f"{label}_key")
    queryset = getattr(model_or_queryset, "objects", model_or_queryset)
    definition = (
        queryset.filter(
            project=project,
            key=key,
            status=SemanticDefinitionStatus.PUBLISHED,
            product_key__in=(product_key, ""),
        )
        .order_by("-product_key")
        .first()
    )
    if definition is None:
        raise missing_error(f"published {label} was not found")
    return definition


def resolve_behavior(
    project: Project,
    product_key: str,
    key: str,
) -> BehaviorDefinition:
    return resolve_published(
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
    return resolve_published(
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
    feature = resolve_published(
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


def behavior_events(
    project: Project,
    condition: dict[str, object],
    period: TimeRange | None = None,
    *,
    group_scope: tuple[str, set[str]] | None = None,
) -> QuerySet:
    """Select the business events that match a reviewed behavior condition."""
    query = Event.objects.filter(project=project).exclude(event=GROUP_IDENTIFY_EVENT)
    if period is not None:
        query = query.filter(timestamp__gte=period.start, timestamp__lt=period.end)
    if group_scope is not None:
        group_type, group_keys = group_scope
        query = query.annotate(_scope_group_key=KeyTextTransform(group_type, "groups")).filter(
            _scope_group_key__in=group_keys
        )
    try:
        return apply_event_condition(query, condition)
    except ValueError as error:
        raise AnalyticsInputError("published behavior condition cannot be queried") from error


def eligible_groups(
    project: Project,
    product_key: str,
    audience_key: str,
    group_type: str,
    *,
    allowed_keys: set[str] | None = None,
) -> tuple[QuerySet, AudienceDefinition]:
    """Select the current group profiles that match a reviewed audience."""
    audience = resolve_audience(project, product_key, audience_key)
    if audience.object_type != group_type:
        raise AnalyticsInputError("audience object type does not match group_type")
    profiles = GroupProfile.objects.filter(project=project, group_type=group_type)
    try:
        profiles = apply_group_condition(profiles, audience.condition)
    except ValueError as error:
        raise AnalyticsInputError("published audience condition cannot be queried") from error
    if allowed_keys is not None:
        profiles = profiles.filter(group_key__in=allowed_keys)
    return profiles, audience


def query_behavior_usage(
    project: Project,
    *,
    product_key: str,
    behavior_key: str,
    period: TimeRange,
    group_type: str | None = None,
    group_scope: tuple[str, set[str]] | None = None,
) -> BehaviorUsageResult:
    behavior = resolve_behavior(project, product_key, behavior_key)
    aggregations = {
        "event_count": Count("id"),
        "distinct_id_count": Count("distinct_id", distinct=True),
    }
    if group_type is not None:
        group_type = group_type_name(group_type)
        aggregations["distinct_group_count"] = Count(
            KeyTextTransform(group_type, "groups"), distinct=True
        )
    values = behavior_events(
        project, behavior.condition, period, group_scope=group_scope
    ).aggregate(**aggregations)
    return BehaviorUsageResult(
        scope=Scope(project.pk),
        period=period,
        behavior=behavior,
        group_type=group_type,
        **values,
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
    group_type = group_type_name(group_type)
    feature = resolve_feature(project, product_key, feature_key)
    eligible, audience = eligible_groups(
        project, product_key, audience_key, group_type, allowed_keys=eligible_group_keys
    )
    denominator = eligible.count()
    if denominator > MAX_ELIGIBLE_GROUPS:
        raise AnalyticsInputError(
            f"feature adoption is limited to {MAX_ELIGIBLE_GROUPS} eligible groups; "
            "use a narrower audience"
        )

    events = (
        behavior_events(project, feature.behavior.condition, period)
        .annotate(_semantic_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_semantic_group_key__in=eligible.values("group_key"))
    )

    grouped = (
        events.values("_semantic_group_key")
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
        total_matching_events=events.count(),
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
