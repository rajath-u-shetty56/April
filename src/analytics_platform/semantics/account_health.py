"""Explain one group's product health from its dashboard's reviewed reports."""

from __future__ import annotations

from datetime import UTC

from django.db.models import Count, Max
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncWeek

from analytics_platform.analytics.contracts import (
    AnalyticsInputError,
    AnalyticsNotFoundError,
    Scope,
    TimeRange,
    iso_utc,
)
from analytics_platform.catalog.models import Project
from analytics_platform.events.models import GROUP_IDENTIFY_EVENT, Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.reporting import (
    definition_metadata,
    resolve_dashboard,
    resolve_report,
)
from analytics_platform.semantics.reporting_contracts import ACCOUNT_HEALTH_REPORTS
from analytics_platform.semantics.reporting_executors import EXECUTORS
from analytics_platform.semantics.reporting_helpers import (
    _comparison_periods,
    _eligible_group_keys,
    _time_buckets,
)
from analytics_platform.semantics.services import (
    behavior_events,
    resolve_behavior,
    resolve_feature,
)

FEATURE_LIMIT = 200
RECENT_ACTIVITY_LIMIT = 8


def execute_account_health(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    group_key: str,
    period: TimeRange,
) -> dict[str, object]:
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    config = dashboard.layout.get("account_health")
    if config is None:
        raise AnalyticsNotFoundError("dashboard does not configure account health")
    group_type = config["group_type"]
    profile = GroupProfile.objects.filter(
        project=project, group_type=group_type, group_key=group_key
    ).first()
    if profile is None:
        raise AnalyticsNotFoundError("account profile was not found")

    scope = (group_type, {group_key})
    configurations = {
        report_type: _report_configuration(project, product_key, config[field], report_type)
        for field, report_type in ACCOUNT_HEALTH_REPORTS.items()
    }
    results = {
        report_type: EXECUTORS[report_type](
            project, product_key, configuration, period, limit=1, group_scope=scope
        )
        for report_type, configuration in configurations.items()
    }
    comparison = _first_item(results["period_comparison"]["accounts"])
    slipping = _first_item(results["slipping_away"]["groups"])
    segment = next(
        (
            {"key": item["key"], "label": item["label"]}
            for item in results["engagement"]["segments"]
            if item["count"]
        ),
        None,
    )
    eligible_keys, _ = _eligible_group_keys(
        project, product_key, configurations["engagement"], scope
    )
    status = _health_status(bool(eligible_keys), slipping, comparison, segment)

    behavior = resolve_behavior(project, product_key, config["primary_behavior_key"])
    previous_period, current_period = _comparison_periods(
        configurations["period_comparison"], period
    )
    selected_usage = _usage(project, behavior.condition, period, scope)
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "current_period": current_period.as_dict(),
        "previous_period": previous_period.as_dict(),
        "dashboard": definition_metadata(dashboard),
        "account": {
            "group_type": group_type,
            "group_key": group_key,
            **_account_traits(profile, config),
        },
        "health": {
            "status": status,
            "label": status.replace("_", " ").title(),
            "reasons": _health_reasons(
                slipping, comparison, results["slipping_away"]["inactivity_days"]
            ),
        },
        "usage": {
            "behavior_key": behavior.key,
            "behavior_name": behavior.name,
            "current_event_count": _usage(project, behavior.condition, current_period, scope)[
                "event_count"
            ],
            "previous_event_count": _usage(project, behavior.condition, previous_period, scope)[
                "event_count"
            ],
            "active_users": selected_usage["active_users"],
            "last_seen_at": selected_usage["last_seen_at"],
            "change_percent": comparison["change_percent"] if comparison else None,
            "change_status": comparison["status"] if comparison else None,
            "weekly_trend": _weekly_trend(project, behavior.condition, period, scope),
        },
        "engagement_segment": segment,
        "activation": results["activation"],
        "features": [
            _feature_usage(project, product_key, key, period, scope)
            for key in config.get("feature_keys", [])[:FEATURE_LIMIT]
        ],
        "recent_activity": _recent_activity(project, product_key, group_type, group_key),
        "interpretation": (
            "Health is based on observed product behavior and current account traits; "
            "it does not establish subscription churn or causation."
        ),
    }


def _report_configuration(project, product_key, report_key, expected_type):
    report = resolve_report(project, product_key, report_key)
    if report.report_type != expected_type:
        raise AnalyticsInputError("account health report has an incompatible type")
    return report.configuration


def _first_item(bounded_list):
    """Return the only row of a report that was scoped to one group, if it has one."""
    return next(iter(bounded_list["items"]), None)


def _health_status(eligible, slipping, comparison, segment) -> str:
    if not eligible:
        return "not_eligible"
    if slipping is not None:
        return "slipping_away"
    if comparison and comparison["status"] in {"declined", "became_inactive"}:
        return "needs_attention"
    if segment and segment["key"] == "dormant":
        return "dormant"
    return "healthy"


def _health_reasons(slipping, comparison, inactivity_days) -> list[str]:
    reasons = []
    if slipping is not None:
        reasons.append(f"No observed core activity in the last {inactivity_days} days.")
    if comparison and comparison["status"] == "declined":
        reasons.append(f"Core usage declined by {abs(comparison['change_percent'])}%.")
    elif comparison and comparison["status"] == "became_inactive":
        reasons.append("Core usage stopped in the later comparison period.")
    return reasons


def _account_traits(profile, config) -> dict[str, object]:
    keys = config.get("profile_properties", [])
    labels = config.get("profile_property_labels", {})
    return {
        "properties": {
            key: profile.properties[key] for key in keys if key in profile.properties
        },
        "traits": [
            {
                "key": key,
                "label": labels.get(key, key.replace("_", " ").title()),
                "value": profile.properties.get(key),
            }
            for key in keys
        ],
    }


def _usage(project, condition, period, scope) -> dict[str, object]:
    values = behavior_events(project, condition, period, group_scope=scope).aggregate(
        event_count=Count("id"),
        active_users=Count("distinct_id", distinct=True),
        last_seen_at=Max("timestamp"),
    )
    last_seen_at = values["last_seen_at"]
    return {**values, "last_seen_at": iso_utc(last_seen_at) if last_seen_at else None}


def _weekly_trend(project, condition, period, scope) -> list[dict[str, object]]:
    counts = dict(
        behavior_events(project, condition, period, group_scope=scope)
        .annotate(_report_bucket=TruncWeek("timestamp", tzinfo=UTC))
        .values("_report_bucket")
        .annotate(event_count=Count("id"))
        .values_list("_report_bucket", "event_count")
    )
    return [
        {"period_start": iso_utc(bucket), "event_count": counts.get(bucket, 0)}
        for bucket in _time_buckets(period, "week")
    ]


def _feature_usage(project, product_key, feature_key, period, scope) -> dict[str, object]:
    feature = resolve_feature(project, product_key, feature_key)
    usage = _usage(project, feature.behavior.condition, period, scope)
    return {
        "key": feature.key,
        "name": feature.name,
        "adopted": usage["event_count"] > 0,
        **usage,
    }


def _recent_activity(project, product_key, group_type, group_key) -> list[dict[str, object]]:
    events = (
        Event.objects.filter(project=project, properties__product=product_key)
        .exclude(event=GROUP_IDENTIFY_EVENT)
        # A transform, unlike a groups__<type> lookup, accepts any group type name.
        .alias(_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_group_key=group_key)
        .order_by("-timestamp", "-event")
        .values("event", "timestamp")[:RECENT_ACTIVITY_LIMIT]
    )
    return [{"event": row["event"], "timestamp": iso_utc(row["timestamp"])} for row in events]
