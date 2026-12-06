from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from django.db.models import Count, F, Max, Min, OuterRef, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek

from analytics_platform.analytics.contracts import (
    AnalyticsInputError,
    BoundedList,
    Scope,
    TimeRange,
    validate_limit,
)
from analytics_platform.analytics.group_queries import analyze_group_funnel
from analytics_platform.catalog.models import Project
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.query_compiler import (
    apply_event_condition,
    apply_group_condition,
)
from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    validate_dashboard_layout,
    validate_dashboard_profile_filters,
    validate_report_configuration,
)
from analytics_platform.semantics.services import (
    analyze_feature_adoption,
    query_behavior_usage,
    resolve_audience,
    resolve_behavior,
    resolve_feature,
)

MAX_REPORT_GROUPS = 20_000


def execute_report(
    project: Project,
    *,
    product_key: str,
    report_key: str,
    period: TimeRange,
    limit: int = 50,
    group_scope: tuple[str, set[str]] | None = None,
    profile_filters: dict[str, str] | None = None,
) -> dict[str, object]:
    limit = validate_limit(limit)
    report = resolve_report(project, product_key, report_key)
    config = report.configuration
    try:
        validate_report_configuration(report.report_type, config)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published report configuration is invalid") from error
    if report.report_type == ReportType.KPI:
        data = _execute_kpi(project, product_key, config, period, group_scope)
    elif report.report_type == ReportType.TREND:
        data = _execute_trend(project, product_key, config, period, group_scope)
    elif report.report_type == ReportType.POWER_USAGE:
        data = _execute_power_usage(project, product_key, config, period, group_scope)
    elif report.report_type == ReportType.RANKING:
        data = _execute_ranking(project, product_key, config, period, limit, group_scope)
    elif report.report_type == ReportType.FEATURE_ADOPTION:
        data = analyze_feature_adoption(
            project,
            product_key=product_key,
            feature_key=config["feature_key"],
            audience_key=config["audience_key"],
            period=period,
            group_type=config["group_type"],
            limit=limit,
            eligible_group_keys=group_scope[1] if group_scope else None,
        ).to_dict()
    elif report.report_type == ReportType.FEATURE_AUDIT:
        data = _execute_feature_audit(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    elif report.report_type == ReportType.ACTIVATION:
        data = _execute_activation(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    elif report.report_type == ReportType.FUNNEL:
        data = analyze_group_funnel(
            project,
            group_type=config.get("group_type"),
            period=period,
            steps=config["steps"],
            correlation=config["correlation"],
            group_filters=[
                *config.get("group_filters", ()),
                *[
                    {"property_name": key, "operator": "eq", "value": value}
                    for key, value in (profile_filters or {}).items()
                ],
            ],
            state_basis=("current" if profile_filters else config.get("state_basis")),
        )
    elif report.report_type == ReportType.RETENTION:
        data = _execute_retention(project, product_key, config, period, limit, group_scope)
    elif report.report_type == ReportType.ENGAGEMENT:
        data = _execute_engagement(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    elif report.report_type == ReportType.PERIOD_COMPARISON:
        data = _execute_period_comparison(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    elif report.report_type == ReportType.SLIPPING_AWAY:
        data = _execute_slipping_away(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    else:
        data = _execute_seat_utilization(
            project, product_key, config, period, limit, group_scope=group_scope
        )
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "report": _definition_metadata(report),
        "data": data,
        "presentation": _report_presentation(report.report_type),
    }


def execute_dashboard(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    period: TimeRange,
    limit: int = 50,
    profile_filters: dict[str, str] | None = None,
) -> dict[str, object]:
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    try:
        validate_dashboard_layout(dashboard.layout)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published dashboard layout is invalid") from error
    try:
        profile_filters = validate_dashboard_profile_filters(
            {} if profile_filters is None else profile_filters
        )
    except ReportConfigurationError as error:
        raise AnalyticsInputError(str(error)) from error
    group_scope = _dashboard_group_scope(project, dashboard.layout, profile_filters)
    sections = []
    for section in dashboard.layout["sections"]:
        sections.append(
            {
                "key": section["key"],
                "title": section["title"],
                "reports": [
                    execute_report(
                        project,
                        product_key=product_key,
                        report_key=report_key,
                        period=period,
                        limit=limit,
                        group_scope=group_scope,
                        profile_filters=profile_filters,
                    )
                    for report_key in section["reports"]
                ],
            }
        )
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "dashboard": _definition_metadata(dashboard),
        "sections": sections,
        "filters": profile_filters,
        "groups": _dashboard_group_metadata(project, dashboard.layout, group_scope),
    }


def execute_account_health(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    group_key: str,
    period: TimeRange,
) -> dict[str, object]:
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    try:
        validate_dashboard_layout(dashboard.layout)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published dashboard layout is invalid") from error
    config = dashboard.layout.get("account_health")
    if not isinstance(config, dict):
        raise AnalyticsInputError("dashboard does not configure account health")
    group_type = config["group_type"]
    profile = GroupProfile.objects.filter(
        project=project,
        group_type=group_type,
        group_key=group_key,
    ).first()
    if profile is None:
        raise AnalyticsInputError("account profile was not found")

    behavior = resolve_behavior(project, product_key, config["primary_behavior_key"])
    comparison_report = _execute_period_comparison(
        project,
        product_key,
        _account_report_configuration(
            project, product_key, config["comparison_report_key"], ReportType.PERIOD_COMPARISON
        ),
        period,
        1,
        group_key=group_key,
    )
    comparison = _account_report_item(comparison_report.get("accounts"), group_key)
    current_period = _time_range_from_dict(comparison_report["current_period"])
    previous_period = _time_range_from_dict(comparison_report["comparison_period"])
    current_usage = _account_behavior_usage(
        project, behavior.condition, current_period, group_type, group_key
    )
    selected_usage = _account_behavior_usage(
        project, behavior.condition, period, group_type, group_key
    )
    previous_usage = _account_behavior_usage(
        project, behavior.condition, previous_period, group_type, group_key
    )
    slipping_report = _execute_slipping_away(
        project,
        product_key,
        _account_report_configuration(
            project, product_key, config["slipping_report_key"], ReportType.SLIPPING_AWAY
        ),
        period,
        1,
        group_key=group_key,
    )
    slipping = _account_report_item(slipping_report.get("groups"), group_key)
    engagement = _execute_engagement(
        project,
        product_key,
        _account_report_configuration(
            project, product_key, config["engagement_report_key"], ReportType.ENGAGEMENT
        ),
        period,
        1,
        group_key=group_key,
    )
    engagement_segment = _account_engagement_segment(engagement, group_key)
    activation = _execute_activation(
        project,
        product_key,
        _account_report_configuration(
            project, product_key, config["activation_report_key"], ReportType.ACTIVATION
        ),
        period,
        1,
        group_scope=(group_type, {group_key}),
    )

    features = []
    for feature_key in config.get("feature_keys", []):
        feature = resolve_feature(project, product_key, feature_key)
        usage = _account_behavior_usage(
            project,
            feature.behavior.condition,
            period,
            group_type,
            group_key,
        )
        features.append(
            {
                "key": feature.key,
                "name": feature.name,
                "adopted": usage["event_count"] > 0,
                "event_count": usage["event_count"],
                "active_users": usage["active_users"],
                "last_seen_at": usage["last_seen_at"],
            }
        )

    reasons = []
    if slipping is not None:
        reasons.append(
            f"No observed core activity in the last {slipping_report['inactivity_days']} days."
        )
    if comparison and comparison["status"] == "declined":
        reasons.append(f"Core usage declined by {abs(comparison['change_percent'])}%.")
    elif comparison and comparison["status"] == "became_inactive":
        reasons.append("Core usage stopped in the later comparison period.")
    if slipping is not None:
        health_status = "slipping_away"
    elif comparison and comparison["status"] in {"declined", "became_inactive"}:
        health_status = "needs_attention"
    else:
        health_status = "healthy"

    selected_properties = {
        key: profile.properties.get(key)
        for key in config.get("profile_properties", [])
        if key in profile.properties
    }
    property_labels = config.get("profile_property_labels", {})
    traits = [
        {
            "key": key,
            "label": property_labels.get(key, key.replace("_", " ").title()),
            "value": profile.properties.get(key),
        }
        for key in config.get("profile_properties", [])
    ]
    recent_activity = list(
        Event.objects.filter(
            project=project,
            properties__product=product_key,
            **{f"groups__{group_type}": group_key},
        )
        .exclude(event="$groupidentify")
        .order_by("-timestamp", "-event")
        .values("event", "timestamp")[:8]
    )
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "current_period": current_period.as_dict(),
        "previous_period": previous_period.as_dict(),
        "dashboard": _definition_metadata(dashboard),
        "account": {
            "group_type": group_type,
            "group_key": group_key,
            "properties": selected_properties,
            "traits": traits,
        },
        "health": {
            "status": health_status,
            "label": health_status.replace("_", " ").title(),
            "reasons": reasons,
        },
        "usage": {
            "behavior_key": behavior.key,
            "behavior_name": behavior.name,
            "current_event_count": current_usage["event_count"],
            "previous_event_count": previous_usage["event_count"],
            "active_users": selected_usage["active_users"],
            "last_seen_at": selected_usage["last_seen_at"],
            "change_percent": comparison.get("change_percent") if comparison else None,
            "change_status": comparison.get("status") if comparison else None,
            "weekly_trend": _account_behavior_trend(
                project, behavior.condition, period, group_type, group_key
            ),
        },
        "engagement_segment": engagement_segment,
        "activation": activation,
        "features": features,
        "recent_activity": [
            {"event": item["event"], "timestamp": _iso(item["timestamp"])}
            for item in recent_activity
        ],
        "interpretation": (
            "Health is based on observed product behavior and current account traits; "
            "it does not establish subscription churn or causation."
        ),
    }


def discover_semantic_reporting(
    project: Project,
    *,
    product_key: str | None = None,
    limit: int = 50,
) -> dict[str, object]:
    limit = validate_limit(limit)
    if product_key is not None and (
        not isinstance(product_key, str) or not product_key.strip()
    ):
        raise AnalyticsInputError("product_key must be a nonblank string when supplied")
    reports = ReportDefinition.objects.filter(
        project=project,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    dashboards = DashboardDefinition.objects.filter(
        project=project,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    if product_key is not None:
        reports = reports.filter(product_key__in=("", product_key))
        dashboards = dashboards.filter(product_key__in=("", product_key))
    report_count = reports.count()
    dashboard_count = dashboards.count()
    report_items = [
        {
            "key": report.key,
            "name": report.name,
            "description": report.description,
            "product_key": report.product_key,
            "type": report.report_type,
            "configuration": report.configuration,
        }
        for report in reports[:limit]
    ]
    dashboard_items = [
        {
            "key": dashboard.key,
            "name": dashboard.name,
            "description": dashboard.description,
            "product_key": dashboard.product_key,
            "sections": dashboard.layout["sections"],
            **(
                {"filter_properties": dashboard.layout["filter_properties"]}
                if dashboard.layout.get("filter_properties")
                else {}
            ),
        }
        for dashboard in dashboards[:limit]
    ]
    return {
        "scope": Scope(project.pk).to_dict(),
        "product_key": product_key,
        "reports": BoundedList.from_items(
            report_items,
            limit=limit,
            total_count=report_count,
        ).to_dict(),
        "dashboards": BoundedList.from_items(
            dashboard_items,
            limit=limit,
            total_count=dashboard_count,
        ).to_dict(),
    }


def resolve_report(project: Project, product_key: str, key: str) -> ReportDefinition:
    return _resolve_definition(ReportDefinition, project, product_key, key, "report")


def resolve_dashboard(project: Project, product_key: str, key: str) -> DashboardDefinition:
    return _resolve_definition(DashboardDefinition, project, product_key, key, "dashboard")


def _account_report_configuration(project, product_key, report_key, expected_type):
    report = resolve_report(project, product_key, report_key)
    if report.report_type != expected_type:
        raise AnalyticsInputError("account health report has an incompatible type")
    try:
        validate_report_configuration(report.report_type, report.configuration)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published report configuration is invalid") from error
    return report.configuration


def _execute_kpi(project, product_key, config, period, group_scope=None):
    metric = config.get("metric", "event_count")
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    aggregation = _metric_expression(metric, config.get("group_type"))

    def metric_value(target_period):
        return _behavior_events(
            project,
            behavior.condition,
            target_period,
            group_scope=group_scope,
        ).aggregate(value=aggregation)["value"] or 0

    value = metric_value(period)
    duration = period.end - period.start
    previous_period = TimeRange.create(period.start - duration, period.start)
    previous_value = metric_value(previous_period)
    change = value - previous_value
    change_percent = (
        round(change * 100 / previous_value, 2) if previous_value else None
    )
    basis = {"filtered": True} if group_scope is not None else query_behavior_usage(
        project,
        product_key=product_key,
        behavior_key=config["behavior_key"],
        period=period,
        group_type=config.get("group_type"),
    ).to_dict()
    return {
        "metric": metric,
        "value": value,
        "basis": basis,
        "comparison": {
            "previous_value": previous_value,
            "change": change,
            "change_percent": change_percent,
        },
    }


def _execute_trend(project, product_key, config, period, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    query = _behavior_events(project, behavior.condition, period, group_scope=group_scope)
    interval = config.get("interval", "week")
    bucket = {
        "day": TruncDay("timestamp", tzinfo=UTC),
        "week": TruncWeek("timestamp", tzinfo=UTC),
        "month": TruncMonth("timestamp", tzinfo=UTC),
    }[interval]
    metric = config.get("metric", "event_count")
    if config.get("cohort_mode") == "first_seen":
        entity_kind = "group" if metric == "distinct_group_count" else "distinct_id"
        events = _behavior_events(project, behavior.condition, group_scope=group_scope)
        counts = Counter(
            _bucket_start(row["first_seen"], interval)
            for row in _first_activity(events, entity_kind, config.get("group_type"), period)
        )
        return {
            "metric": metric,
            "interval": interval,
            "cohort_mode": "first_seen",
            "rows": [
                {"period_start": _iso(start), "value": counts[start]}
                for start in _time_buckets(period, interval)
            ],
        }
    aggregation = _metric_expression(metric, config.get("group_type"))
    rows = (
        query.annotate(_report_bucket=bucket)
        .values("_report_bucket")
        .annotate(value=aggregation)
        .order_by("_report_bucket")
    )
    return {
        "metric": metric,
        "interval": interval,
        "rows": [
            {"period_start": _iso(row["_report_bucket"]), "value": row["value"]}
            for row in rows
        ],
    }


def _execute_ranking(project, product_key, config, period, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    metric = config.get("metric", "event_count")
    query = _behavior_events(
        project, behavior.condition, period, group_scope=group_scope
    ).annotate(
        _report_group_key=KeyTextTransform(group_type, "groups")
    ).filter(_report_group_key__isnull=False)
    rows = query.values("_report_group_key").annotate(
        value=_metric_expression(metric, None)
    )
    direction = config.get("direction", "desc")
    ordering = "value" if direction == "asc" else "-value"
    rows = rows.order_by(ordering, "_report_group_key")
    total_count = rows.count()
    items = [
        {"group_key": row["_report_group_key"], "value": row["value"]}
        for row in rows[:limit]
    ]
    return {
        "metric": metric,
        "group_type": group_type,
        "direction": direction,
        "rows": BoundedList.from_items(
            items,
            limit=limit,
            total_count=total_count,
        ).to_dict(),
    }


def _execute_retention(project, product_key, config, period, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    entity_kind = config.get("entity_kind", "group")
    cohort_mode = config.get("cohort_mode", "active_period")
    group_type = config.get("group_type")
    interval = config.get("interval", "week")
    return_key = config.get("return_behavior_key")
    return_behavior = resolve_behavior(project, product_key, return_key) if return_key else behavior
    activity_by_bucket = _activity_buckets(
        _behavior_events(project, return_behavior.condition, period, group_scope=group_scope),
        entity_kind,
        group_type,
        period,
        interval,
    )
    buckets = sorted(activity_by_bucket)
    if cohort_mode == "first_seen":
        entry_events = _behavior_events(project, behavior.condition, group_scope=group_scope)
        cohorts_by_bucket = {bucket: set() for bucket in buckets}
        for row in _first_activity(entry_events, entity_kind, group_type, period):
            cohorts_by_bucket[_bucket_start(row["first_seen"], interval)].add(
                row["_report_entity_key"]
            )
    elif return_behavior != behavior:
        cohorts_by_bucket = _activity_buckets(
            _behavior_events(project, behavior.condition, period, group_scope=group_scope),
            entity_kind,
            group_type,
            period,
            interval,
        )
    else:
        cohorts_by_bucket = activity_by_bucket
    cohorts = []
    for index, cohort_start in enumerate(buckets):
        cohort = cohorts_by_bucket.get(cohort_start, set())
        if not cohort:
            continue
        periods = []
        for offset, activity_start in enumerate(buckets[index:]):
            # Offset zero is the acquisition baseline.
            retained = (
                len(cohort) if offset == 0 else len(cohort & activity_by_bucket[activity_start])
            )
            periods.append(
                {
                    "offset": offset,
                    "period_start": _iso(activity_start),
                    "retained_groups": retained,
                    "retained_entities": retained,
                    "retention_rate": round(retained * 100 / len(cohort), 2),
                }
            )
        cohorts.append(
            {
                "cohort_start": _iso(cohort_start),
                "cohort_size": len(cohort),
                "periods": periods,
            }
        )
    aggregate_counts = {}
    for cohort in cohorts:
        for row in cohort["periods"]:
            retained, size = aggregate_counts.get(row["offset"], (0, 0))
            aggregate_counts[row["offset"]] = (
                retained + row["retained_entities"],
                size + cohort["cohort_size"],
            )
    return {
        "behavior_key": behavior.key,
        "return_behavior_key": return_behavior.key,
        "aggregate": [
            {
                "offset": offset,
                "cohort_size": size,
                "retained_entities": retained,
                "retention_rate": round(retained * 100 / size, 2),
            }
            for offset, (retained, size) in sorted(aggregate_counts.items())
        ],
        "entity_kind": entity_kind,
        "cohort_mode": cohort_mode,
        "group_type": group_type,
        "interval": interval,
        "basis": (
            "entities_first_seen_in_each_period_and_seen_again_later"
            if cohort_mode == "first_seen"
            else "entities_active_in_each_period_and_seen_again_later"
        ),
        "cohorts": BoundedList.from_items(
            cohorts,
            limit=limit,
            total_count=len(cohorts),
        ).to_dict(),
    }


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


def _execute_power_usage(project, product_key, config, period, group_scope):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    entity_kind = config.get("entity_kind", "distinct_id")
    group_type = config.get("group_type")
    window_days = config["window_days"]
    end = _bucket_start(period.end, "day")
    start = end - timedelta(days=window_days)
    if start < period.start:
        return {
            "entity_kind": entity_kind,
            "group_type": group_type,
            "window": None,
            "window_days": window_days,
            "active_entities": None,
            "rows": [],
        }
    window = TimeRange.create(start, end)
    events = _behavior_events(project, behavior.condition, window, group_scope=group_scope)
    days_per_entity = (
        _entity_activity(events, entity_kind, group_type)
        .values("_report_entity_key")
        .annotate(active_days=Count(TruncDay("timestamp", tzinfo=UTC), distinct=True))
        .values_list("active_days", flat=True)
    )
    distribution = Counter(days_per_entity)
    total = sum(distribution.values())
    return {
        "entity_kind": entity_kind,
        "group_type": group_type,
        "window": window.as_dict(),
        "window_days": window_days,
        "active_entities": total,
        "rows": [
            {
                "active_days": day,
                "entity_count": distribution[day],
                "percentage": round(100 * distribution[day] / total, 2) if total else None,
            }
            for day in range(1, window_days + 1)
        ],
    }


def _execute_slipping_away(
    project, product_key, config, period, limit, *, group_key=None, group_scope=None
):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(
        project,
        product_key,
        config["audience_key"],
        group_type,
        group_key=group_key,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    inactivity_days = config["inactivity_days"]
    minimum_prior_events = config.get("minimum_prior_events", 1)
    inactivity_cutoff = period.end - timedelta(days=inactivity_days)
    rows = (
        _behavior_events(project, behavior.condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key", "timestamp")
        .order_by("_report_group_key", "timestamp")
    )
    activity = {
        key: {"prior": 0, "recent": 0, "last_seen": None}
        for key in eligible_keys
    }
    for row in rows:
        values = activity[row["_report_group_key"]]
        if row["timestamp"] < inactivity_cutoff:
            values["prior"] += 1
        else:
            values["recent"] += 1
        values["last_seen"] = row["timestamp"]
    slipping = []
    for group_key, values in activity.items():
        if values["prior"] < minimum_prior_events or values["recent"]:
            continue
        last_seen = values["last_seen"]
        slipping.append(
            {
                "group_key": group_key,
                "last_seen_at": _iso(last_seen),
                "inactive_days": (period.end - last_seen).days,
                "prior_event_count": values["prior"],
                "recent_event_count": values["recent"],
            }
        )
    slipping.sort(key=lambda item: (-item["inactive_days"], item["group_key"]))
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "inactivity_days": inactivity_days,
        "minimum_prior_events": minimum_prior_events,
        "inactivity_cutoff": _iso(inactivity_cutoff),
        "slipping_group_count": len(slipping),
        "groups": BoundedList.from_items(
            slipping,
            limit=limit,
            total_count=len(slipping),
        ).to_dict(),
        "interpretation": (
            "Observed inactivity indicates behavioral risk only; it does not establish "
            "subscription churn or cancellation."
        ),
    }


def _execute_seat_utilization(
    project, product_key, config, period, limit, *, group_key=None, group_scope=None
):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(
        project,
        product_key,
        config["audience_key"],
        group_type,
        group_key=group_key,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    licensed_property = config["licensed_seat_property"]
    active_rows = (
        _behavior_events(project, behavior.condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(active_seats=Count("distinct_id", distinct=True))
    )
    active_by_group = {
        row["_report_group_key"]: row["active_seats"] for row in active_rows
    }
    profiles = GroupProfile.objects.filter(
        project=project,
        group_type=group_type,
        group_key__in=eligible_keys,
    ).values("group_key", "properties")
    accounts = []
    missing = 0
    for profile in profiles:
        licensed = profile["properties"].get(licensed_property)
        if isinstance(licensed, bool) or not isinstance(licensed, (int, float)) or licensed < 0:
            missing += 1
            continue
        licensed = int(licensed)
        active = active_by_group.get(profile["group_key"], 0)
        accounts.append(
            {
                "group_key": profile["group_key"],
                "licensed_seats": licensed,
                "active_seats": active,
                "unused_seats": max(licensed - active, 0),
                "utilization_rate": round(active * 100 / licensed, 2) if licensed else 0.0,
            }
        )
    accounts.sort(key=lambda item: (item["utilization_rate"], item["group_key"]))
    licensed_total = sum(item["licensed_seats"] for item in accounts)
    active_total = sum(item["active_seats"] for item in accounts)
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "licensed_seat_property": licensed_property,
        "summary": {
            "licensed_seats": licensed_total,
            "active_seats": active_total,
            "unused_seats": max(licensed_total - active_total, 0),
            "utilization_rate": (
                round(active_total * 100 / licensed_total, 2)
                if licensed_total
                else 0.0
            ),
            "accounts_with_missing_seat_data": missing,
        },
        "accounts": BoundedList.from_items(
            accounts,
            limit=limit,
            total_count=len(accounts),
        ).to_dict(),
    }


def _execute_engagement(
    project, product_key, config, period, limit, *, group_key=None, group_scope=None
):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(
        project,
        product_key,
        config["audience_key"],
        group_type,
        group_key=group_key,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    measurement = config.get("measurement", "event_count")
    if measurement == "active_days":
        counts = _group_active_day_counts(
            project, behavior.condition, period, group_type, eligible_keys
        )
        count_field = "active_day_count"
        normalized_field = "normalized_active_day_count"
        active_field = "active_min_days"
        power_field = "power_min_days"
    else:
        counts = _group_event_counts(
            project, behavior.condition, period, group_type, eligible_keys
        )
        count_field = "event_count"
        normalized_field = "normalized_event_count"
        active_field = "active_min_events"
        power_field = "power_min_events"
    active_min = config[active_field]
    power_min = config[power_field]
    normalization_days = config.get("normalization_days")
    period_days = (period.end - period.start).total_seconds() / 86_400
    segment_rows = {"power": [], "active": [], "light": [], "dormant": []}
    for group_key in eligible_keys:
        observed_count = counts.get(group_key, 0)
        normalized_count = (
            observed_count * normalization_days / period_days
            if normalization_days is not None
            else observed_count
        )
        if normalized_count >= power_min:
            segment = "power"
        elif normalized_count >= active_min:
            segment = "active"
        elif observed_count:
            segment = "light"
        else:
            segment = "dormant"
        item = {"group_key": group_key, count_field: observed_count}
        if normalization_days is not None:
            item[normalized_field] = round(normalized_count, 2)
        segment_rows[segment].append(item)
    labels = {
        "power": "High-frequency usage",
        "active": "Established usage",
        "light": "Light usage",
        "dormant": "No observed usage",
    }
    segments = []
    for key in ("power", "active", "light", "dormant"):
        items = sorted(
            segment_rows[key],
            key=lambda item: (-item[count_field], item["group_key"]),
        )
        segments.append(
            {
                "key": key,
                "label": labels[key],
                "count": len(items),
                "groups": BoundedList.from_items(
                    items,
                    limit=limit,
                    total_count=len(items),
                ).to_dict(),
            }
        )
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "measurement": measurement,
        "state_basis": "current_group_profile",
        "thresholds": {
            active_field: active_min,
            power_field: power_min,
            **(
                {"normalization_days": normalization_days}
                if normalization_days is not None
                else {}
            ),
        },
        "eligible_group_count": len(eligible_keys),
        "segments": segments,
    }


def _execute_activation(project, product_key, config, period, limit, *, group_scope=None):
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(
        project,
        product_key,
        config["audience_key"],
        group_type,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    entry_key = config.get("entry_behavior_key")
    entry_time = None
    if entry_key:
        entry_behavior = resolve_behavior(project, product_key, entry_key)
        entries = _entity_activity(
            _behavior_events(project, entry_behavior.condition), "group", group_type
        ).filter(_report_entity_key__in=eligible_keys)
        eligible_keys = {
            row["_report_entity_key"]
            for row in entries.values("_report_entity_key")
            .annotate(first_seen=Min("timestamp"))
            .filter(first_seen__gte=period.start, first_seen__lt=period.end)
        }
        entry_time = Subquery(
            entries.filter(_report_entity_key=OuterRef("_report_entity_key"))
            .order_by("timestamp")
            .values("timestamp")[:1]
        )
    completion_by_group = {key: [] for key in eligible_keys}
    milestones = []
    for milestone in config["milestones"]:
        behavior = resolve_behavior(project, product_key, milestone["behavior_key"])
        events = _entity_activity(
            _behavior_events(project, behavior.condition, period), "group", group_type
        ).filter(_report_entity_key__in=eligible_keys)
        if entry_time is not None:
            events = events.alias(_entry_time=entry_time).filter(
                timestamp__gte=F("_entry_time"),
                timestamp__lt=F("_entry_time") + timedelta(days=config["window_days"]),
            )
        completed_keys = set(
            events.values("_report_entity_key")
            .annotate(event_count=Count("id"))
            .filter(event_count__gte=milestone.get("minimum_events", 1))
            .values_list("_report_entity_key", flat=True)
        )
        for key in completed_keys:
            completion_by_group[key].append(milestone["key"])
        milestones.append(
            {
                "key": milestone["key"],
                "label": milestone["label"],
                "behavior_key": behavior.key,
                "completed_group_count": len(completed_keys),
                "completion_rate": (
                    round(len(completed_keys) * 100 / len(eligible_keys), 2)
                    if eligible_keys
                    else 0.0
                ),
            }
        )
    required_count = len(milestones)
    groups = [
        {
            "group_key": key,
            "completed_milestone_keys": completion_by_group[key],
            "completed_milestone_count": len(completion_by_group[key]),
            "activated": len(completion_by_group[key]) == required_count,
        }
        for key in eligible_keys
    ]
    groups.sort(key=lambda row: (-row["completed_milestone_count"], row["group_key"]))
    activated_count = sum(row["activated"] for row in groups)
    return {
        "audience_key": audience.key,
        "group_type": group_type,
        "basis": "unordered_milestones_after_entry"
        if entry_key
        else "unordered_milestones_in_period",
        **(
            {"entry_behavior_key": entry_key, "window_days": config["window_days"]}
            if entry_key
            else {}
        ),
        "eligible_group_count": len(eligible_keys),
        "activated_group_count": activated_count,
        "activation_rate": (
            round(activated_count * 100 / len(eligible_keys), 2) if eligible_keys else 0.0
        ),
        "milestones": milestones,
        "groups": BoundedList.from_items(groups, limit=limit, total_count=len(groups)).to_dict(),
    }


def _execute_feature_audit(project, product_key, config, period, limit, *, group_scope=None):
    features = []
    eligible_count = 0
    population_key = config.get("feature_population_behavior_key")
    if population_key:
        group_type = config["group_type"]
        eligible_keys, _ = _eligible_group_keys(
            project,
            product_key,
            config["audience_key"],
            group_type,
            allowed_keys=group_scope[1] if group_scope else None,
        )

        def active_days(behavior_key):
            behavior = resolve_behavior(project, product_key, behavior_key)
            events = _behavior_events(project, behavior.condition, period)
            return set(
                _entity_activity(events, "group", group_type)
                .filter(_report_entity_key__in=eligible_keys)
                .annotate(_day=TruncDay("timestamp", tzinfo=UTC))
                .values_list("_report_entity_key", "_day")
                .distinct()
            )

        feature_population = {key for key, _ in active_days(population_key)}
        product_days = active_days(config["activity_behavior_key"])
    for feature_key in config["feature_keys"]:
        result = analyze_feature_adoption(
            project,
            product_key=product_key,
            feature_key=feature_key,
            audience_key=config["audience_key"],
            period=period,
            group_type=config["group_type"],
            limit=limit,
            eligible_group_keys=group_scope[1] if group_scope else None,
        ).to_dict()
        eligible_count = result["denominator"]
        features.append(
            {
                "feature_key": result["feature"]["key"],
                "feature_name": result["feature"]["name"],
                "behavior_key": result["feature"]["behavior_key"],
                "adopting_group_count": result["numerator"],
                "eligible_group_count": result["denominator"],
                "adoption_rate": result["adoption_rate"],
                "event_count": result["event_depth"]["total_matching_events"],
            }
        )
        if population_key:
            feature_days = active_days(result["feature"]["behavior_key"])
            feature_groups = {key for key, _ in feature_days}
            popularity_count = len(feature_groups & feature_population)
            frequency_count = len(feature_days & product_days)
            features[-1].update(
                {
                    "popularity_numerator": popularity_count,
                    "popularity_denominator": len(feature_population),
                    "popularity_rate": (
                        round(100 * popularity_count / len(feature_population), 2)
                        if feature_population
                        else None
                    ),
                    "frequency_numerator": frequency_count,
                    "frequency_denominator": len(product_days),
                    "frequency_rate": (
                        round(100 * frequency_count / len(product_days), 2)
                        if product_days
                        else None
                    ),
                }
            )
    return {
        "audience_key": config["audience_key"],
        "group_type": config["group_type"],
        "eligible_group_count": eligible_count,
        "features": features,
    }


def _execute_period_comparison(
    project, product_key, config, period, limit, *, group_key=None, group_scope=None
):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(
        project,
        product_key,
        config["audience_key"],
        group_type,
        group_key=group_key,
        allowed_keys=group_scope[1] if group_scope else None,
    )
    comparison_mode = config.get("comparison_mode", "previous_period")
    if comparison_mode == "split_period":
        midpoint = period.start + (period.end - period.start) / 2
        comparison_period = TimeRange.create(period.start, midpoint)
        current_period = TimeRange.create(midpoint, period.end)
    else:
        duration = period.end - period.start
        comparison_period = TimeRange.create(period.start - duration, period.start)
        current_period = period
    previous = _group_event_counts(
        project,
        behavior.condition,
        comparison_period,
        group_type,
        eligible_keys,
    )
    current = _group_event_counts(
        project,
        behavior.condition,
        current_period,
        group_type,
        eligible_keys,
    )
    threshold = float(config.get("change_threshold_percent", 50))
    summary = {
        "newly_active": 0,
        "became_inactive": 0,
        "declined": 0,
        "increased": 0,
        "steady": 0,
        "dormant": 0,
        "previously_active": 0,
        "currently_active": 0,
        "active_change": 0,
    }
    accounts = []
    for group_key in eligible_keys:
        previous_events = previous.get(group_key, 0)
        current_events = current.get(group_key, 0)
        summary["previously_active"] += int(previous_events > 0)
        summary["currently_active"] += int(current_events > 0)
        if previous_events == 0 and current_events == 0:
            status = "dormant"
            change_percent = None
            summary["dormant"] += 1
        elif previous_events == 0:
            status = "newly_active"
            change_percent = None
            summary["newly_active"] += 1
        elif current_events == 0:
            status = "became_inactive"
            change_percent = -100.0
            summary["became_inactive"] += 1
        else:
            change_percent = round(
                (current_events - previous_events) * 100 / previous_events,
                2,
            )
            if change_percent <= -threshold:
                status = "declined"
                summary["declined"] += 1
            elif change_percent >= threshold:
                status = "increased"
                summary["increased"] += 1
            else:
                status = "steady"
                summary["steady"] += 1
        accounts.append(
            {
                "group_key": group_key,
                "previous_events": previous_events,
                "current_events": current_events,
                "change_percent": change_percent,
                "status": status,
            }
        )
    priority = {
        "became_inactive": 0,
        "declined": 1,
        "newly_active": 2,
        "increased": 3,
        "steady": 4,
        "dormant": 5,
    }
    summary["active_change"] = summary["currently_active"] - summary["previously_active"]
    accounts.sort(
        key=lambda item: (
            priority[item["status"]],
            item["change_percent"] if item["change_percent"] is not None else 0,
            item["group_key"],
        )
    )
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "comparison_mode": comparison_mode,
        "comparison_period": comparison_period.as_dict(),
        "current_period": current_period.as_dict(),
        "change_threshold_percent": threshold,
        "summary": summary,
        "accounts": BoundedList.from_items(
            accounts,
            limit=limit,
            total_count=len(accounts),
        ).to_dict(),
        "interpretation": (
            "Statuses describe observed behavior changes and do not establish churn, "
            "cancellation, or causation."
        ),
    }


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


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
