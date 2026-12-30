"""Shared helpers for semantic reporting execution."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.db.models import Count, F, Max, Min
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek

from analytics_platform.analytics.contracts import AnalyticsInputError, Scope, TimeRange
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.models import (
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.query_compiler import apply_event_condition, apply_group_condition
from analytics_platform.semantics.reporting_contracts import ReportConfigurationError
from analytics_platform.semantics.services import resolve_audience

MAX_REPORT_GROUPS = 20_000


def _entity_activity(events, entity_kind, group_type):
    if entity_kind == "group":
        return events.annotate(_report_entity_key=KeyTextTransform(group_type, "groups")).filter(
            _report_entity_key__isnull=False
        )
    return events.annotate(_report_entity_key=F("distinct_id")).exclude(_report_entity_key="")


def _first_activity(events, entity_kind, group_type, period):
    return (
        _entity_activity(events, entity_kind, group_type)
        .filter(timestamp__lt=period.end)
        .values("_report_entity_key")
        .annotate(first_seen=Min("timestamp"))
        .filter(first_seen__gte=period.start)
    )


def _activity_buckets(events, entity_kind, group_type, period, interval):
    bucket = {"week": TruncWeek, "month": TruncMonth}[interval]
    rows = (
        _entity_activity(events, entity_kind, group_type)
        .annotate(_report_bucket=bucket("timestamp", tzinfo=UTC))
        .values_list("_report_bucket", "_report_entity_key")
        .distinct()
    )
    result = {start: set() for start in _time_buckets(period, interval)}
    for start, entity in rows:
        result[start].add(entity)
    return result



def _eligible_group_keys(
    project, product_key, audience_key, group_type, *, group_key=None, allowed_keys=None
):
    audience = resolve_audience(project, product_key, audience_key)
    if audience.object_type != group_type:
        raise AnalyticsInputError("audience object type does not match group_type")
    eligible = GroupProfile.objects.filter(project=project, group_type=group_type)
    try:
        eligible = apply_group_condition(eligible, audience.condition)
    except ValueError as error:
        raise AnalyticsInputError("published audience condition cannot be queried") from error
    if group_key is not None:
        eligible = eligible.filter(group_key=group_key)
    if allowed_keys is not None:
        eligible = eligible.filter(group_key__in=allowed_keys)
    total = eligible.count()
    if total > MAX_REPORT_GROUPS:
        raise AnalyticsInputError(
            f"semantic reports are limited to {MAX_REPORT_GROUPS} eligible groups"
        )
    return list(eligible.order_by("group_key").values_list("group_key", flat=True)), audience


def _group_event_counts(
    project,
    condition,
    period,
    group_type,
    eligible_keys,
):
    rows = (
        _behavior_events(project, condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(event_count=Count("id"))
    )
    return {row["_report_group_key"]: row["event_count"] for row in rows}


def _group_active_day_counts(project, condition, period, group_type, eligible_keys):
    rows = (
        _behavior_events(project, condition, period)
        .annotate(
            _report_group_key=KeyTextTransform(group_type, "groups"),
            _report_day=TruncDay("timestamp", tzinfo=UTC),
        )
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(active_day_count=Count("_report_day", distinct=True))
    )
    return {row["_report_group_key"]: row["active_day_count"] for row in rows}


def _account_behavior_usage(project, condition, period, group_type, group_key):
    values = (
        _behavior_events(project, condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key=group_key)
        .aggregate(
            event_count=Count("id"),
            active_users=Count("distinct_id", distinct=True),
            last_seen_at=Max("timestamp"),
        )
    )
    return {
        "event_count": values["event_count"] or 0,
        "active_users": values["active_users"] or 0,
        "last_seen_at": (
            _iso(values["last_seen_at"]) if values["last_seen_at"] is not None else None
        ),
    }


def _account_behavior_trend(project, condition, period, group_type, group_key):
    rows = (
        _behavior_events(project, condition, period)
        .annotate(
            _report_group_key=KeyTextTransform(group_type, "groups"),
            _report_bucket=TruncWeek("timestamp", tzinfo=UTC),
        )
        .filter(_report_group_key=group_key)
        .values("_report_bucket")
        .annotate(event_count=Count("id"))
        .order_by("_report_bucket")
    )
    counts = {row["_report_bucket"]: row["event_count"] for row in rows}
    return [
        {"period_start": _iso(bucket), "event_count": counts.get(bucket, 0)}
        for bucket in _time_buckets(period, "week")
    ]


def _account_report_item(bounded_list, group_key):
    if not isinstance(bounded_list, dict):
        return None
    return next(
        (
            item
            for item in bounded_list.get("items", [])
            if item.get("group_key") == group_key
        ),
        None,
    )


def _account_engagement_segment(engagement, group_key):
    for segment in engagement.get("segments", []):
        if _account_report_item(segment.get("groups"), group_key) is not None:
            return {"key": segment["key"], "label": segment["label"]}
    return None


def _time_range_from_dict(value):
    return TimeRange.create(
        datetime.fromisoformat(value["start"]),
        datetime.fromisoformat(value["end"]),
    )


def _time_buckets(period, interval):
    current = _bucket_start(period.start, interval)
    buckets = []
    while current < period.end:
        buckets.append(current)
        if interval == "day":
            current += timedelta(days=1)
        elif interval == "week":
            current += timedelta(days=7)
        elif current.month == 12:
            current = current.replace(year=current.year + 1, month=1)
        else:
            current = current.replace(month=current.month + 1)
    return buckets


def _bucket_start(value, interval):
    value = value.astimezone(UTC)
    if interval == "day":
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    if interval == "week":
        return (value - timedelta(days=value.weekday())).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
    return value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _behavior_events(project, condition, period=None, *, group_scope=None):
    query = Event.objects.filter(project=project).exclude(event="$groupidentify")
    if period is not None:
        query = query.filter(
            timestamp__gte=period.start,
            timestamp__lt=period.end,
        )
    if group_scope is not None:
        group_type, group_keys = group_scope
        query = query.annotate(
            _dashboard_group_key=KeyTextTransform(group_type, "groups")
        ).filter(_dashboard_group_key__in=group_keys)
    try:
        return apply_event_condition(query, condition)
    except ValueError as error:
        raise AnalyticsInputError("published report behavior cannot be queried") from error


def _metric_expression(metric, group_type):
    if metric == "event_count":
        return Count("id")
    if metric == "distinct_id_count":
        return Count("distinct_id", distinct=True)
    return Count(KeyTextTransform(group_type, "groups"), distinct=True)


def _resolve_definition(model, project, product_key, key, label):
    if not isinstance(product_key, str) or not product_key.strip():
        raise AnalyticsInputError("product_key must be a nonblank string")
    if not isinstance(key, str) or not key.strip():
        raise AnalyticsInputError(f"{label}_key must be a nonblank string")
    query = model.objects.filter(
        project=project,
        key=key,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    definition = query.filter(product_key=product_key).first()
    if definition is None:
        definition = query.filter(product_key="").first()
    if definition is None:
        raise AnalyticsInputError(f"published {label} was not found")
    return definition


def _definition_metadata(definition):
    metadata = {
        "key": definition.key,
        "name": definition.name,
        "product_key": definition.product_key,
        "description": definition.description,
    }
    if hasattr(definition, "report_type"):
        metadata["type"] = definition.report_type
    return metadata


def _dashboard_group_scope(project, layout, profile_filters):
    if not profile_filters:
        return None
    allowed = set(layout.get("filter_properties", []))
    if not allowed or any(key not in allowed for key in profile_filters):
        raise AnalyticsInputError("dashboard filter is not configured")
    group_type = layout["group_type"]
    condition = {
        "all": [
            {"path": f"group.{key}", "operator": "equals", "value": value}
            for key, value in profile_filters.items()
        ]
    }
    profiles = GroupProfile.objects.filter(project=project, group_type=group_type)
    try:
        profiles = apply_group_condition(profiles, condition)
    except ValueError as error:
        raise AnalyticsInputError("dashboard filter cannot be queried") from error
    keys = set(profiles.values_list("group_key", flat=True))
    return group_type, keys


def _dashboard_group_metadata(project, layout, group_scope):
    group_type = layout.get("group_type")
    display_property = layout.get("group_display_property")
    detail_properties = layout.get("group_detail_properties", [])
    if not group_type or (not display_property and not detail_properties):
        return {}
    profiles = GroupProfile.objects.filter(project=project, group_type=group_type)
    if group_scope is not None:
        profiles = profiles.filter(group_key__in=group_scope[1])
    profiles = profiles.order_by("group_key")[:MAX_REPORT_GROUPS]
    result = {}
    for profile in profiles.only("group_key", "properties"):
        display_name = profile.properties.get(display_property) if display_property else None
        result[profile.group_key] = {
            "display_name": display_name or profile.group_key,
            "properties": {
                key: profile.properties.get(key)
                for key in detail_properties
                if key in profile.properties
            },
        }
    return result


def _report_presentation(report_type):
    visualization = {
        ReportType.KPI: "metric",
        ReportType.TREND: "time_series",
        ReportType.RANKING: "horizontal_bar",
        ReportType.FEATURE_ADOPTION: "progress",
        ReportType.FEATURE_AUDIT: "comparison_table",
        ReportType.FUNNEL: "funnel",
        ReportType.ACTIVATION: "checklist",
        ReportType.RETENTION: "cohort_heatmap",
        ReportType.ENGAGEMENT: "segments",
        ReportType.POWER_USAGE: "horizontal_bar",
        ReportType.PERIOD_COMPARISON: "comparison_table",
        ReportType.SLIPPING_AWAY: "attention_list",
        ReportType.SEAT_UTILIZATION: "comparison_table",
    }[report_type]
    follow_ups = {
        ReportType.ACTIVATION: ["Which accounts are missing each milestone?"],
        ReportType.FEATURE_AUDIT: ["Which eligible accounts have not adopted each feature?"],
        ReportType.ENGAGEMENT: ["Which accounts moved between usage tiers?"],
        ReportType.SLIPPING_AWAY: ["When was each account last active?"],
    }.get(report_type, ["How does this compare with the previous period?"])
    return {"visualization": visualization, "suggested_follow_ups": follow_ups}




def _execute_dashboard_report(
    project,
    *,
    product_key: str,
    report_key: str,
    period: TimeRange,
    limit: int,
    group_scope: tuple[str, set[str]] | None,
    profile_filters: dict[str, str] | None,
) -> dict[str, object]:
    from analytics_platform.semantics.reporting import execute_report

    try:
        return execute_report(
            project,
            product_key=product_key,
            report_key=report_key,
            period=period,
            limit=limit,
            group_scope=group_scope,
            profile_filters=profile_filters,
        )
    except (AnalyticsInputError, ReportConfigurationError) as error:
        try:
            report = _definition_metadata(
                _resolve_definition(ReportDefinition, project, product_key, report_key, "report")
            )
        except AnalyticsInputError:
            report = {"key": report_key, "name": report_key}
        return {
            "scope": Scope(project.pk).to_dict(),
            "period": period.as_dict(),
            "report": report,
            "data": None,
            "presentation": {},
            "error": {"message": str(error)},
        }


def _require_matching_group_scope(
    group_scope: tuple[str, set[str]] | None,
    group_type: str | None,
) -> None:
    if group_scope is None or group_type is None:
        return
    if group_scope[0] != group_type:
        raise AnalyticsInputError("dashboard group filter does not match report group_type")


def _bucket_period_end(bucket_start: datetime, interval: str) -> datetime:
    if interval == "week":
        return bucket_start + timedelta(days=7)
    if interval == "month":
        year = bucket_start.year + (1 if bucket_start.month == 12 else 0)
        month = 1 if bucket_start.month == 12 else bucket_start.month + 1
        return bucket_start.replace(year=year, month=month)
    return bucket_start + timedelta(days=1)

def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
