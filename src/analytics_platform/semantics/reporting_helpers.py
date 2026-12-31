"""Shared helpers for semantic reporting execution."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.db.models import Count, F, Min
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek

from analytics_platform.analytics.contracts import (
    MAX_ANALYSIS_GROUPS,
    AnalyticsInputError,
    TimeRange,
)
from analytics_platform.semantics.services import behavior_events, eligible_groups

MAX_REPORT_GROUPS = MAX_ANALYSIS_GROUPS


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


def _eligible_group_keys(project, product_key, config, group_scope=None):
    """Resolve the current members of a report's audience within the dashboard's filters."""
    group_type = config["group_type"]
    _require_matching_group_scope(group_scope, group_type)
    eligible, audience = eligible_groups(
        project,
        product_key,
        config["audience_key"],
        group_type,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    if eligible.count() > MAX_REPORT_GROUPS:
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
        behavior_events(project, condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(event_count=Count("id"))
    )
    return {row["_report_group_key"]: row["event_count"] for row in rows}


def _group_active_day_counts(project, condition, period, group_type, eligible_keys):
    rows = (
        behavior_events(project, condition, period)
        .annotate(
            _report_group_key=KeyTextTransform(group_type, "groups"),
            _report_day=TruncDay("timestamp", tzinfo=UTC),
        )
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(active_day_count=Count("_report_day", distinct=True))
    )
    return {row["_report_group_key"]: row["active_day_count"] for row in rows}


def _time_buckets(period, interval):
    current = _bucket_start(period.start, interval)
    buckets = []
    while current < period.end:
        buckets.append(current)
        current = _bucket_period_end(current, interval)
    return buckets


def _comparison_periods(config, period) -> tuple[TimeRange, TimeRange]:
    """Return the earlier and later windows that a period comparison report contrasts."""
    if config.get("comparison_mode", "previous_period") == "split_period":
        midpoint = period.start + (period.end - period.start) / 2
        return TimeRange.create(period.start, midpoint), TimeRange.create(midpoint, period.end)
    return TimeRange.create(period.start - (period.end - period.start), period.start), period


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


def _metric_expression(metric, group_type):
    if metric == "event_count":
        return Count("id")
    if metric == "distinct_id_count":
        return Count("distinct_id", distinct=True)
    return Count(KeyTextTransform(group_type, "groups"), distinct=True)


def _require_matching_group_scope(
    group_scope: tuple[str, set[str]] | None,
    group_type: str | None,
) -> None:
    if group_scope is None or group_type is None:
        return
    if group_scope[0] != group_type:
        raise AnalyticsInputError("dashboard group filter does not match report group_type")


def _bucket_period_end(bucket_start: datetime, interval: str) -> datetime:
    if interval == "month":
        return (bucket_start + timedelta(days=32)).replace(day=1)
    return bucket_start + timedelta(days=7 if interval == "week" else 1)
