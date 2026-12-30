from __future__ import annotations

from datetime import timedelta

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
from analytics_platform.semantics import reporting_executors
from analytics_platform.semantics.funnel_steps import resolve_funnel_steps
from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    validate_dashboard_layout,
    validate_dashboard_profile_filters,
    validate_report_configuration,
)
from analytics_platform.semantics.reporting_helpers import (
    _account_behavior_trend,
    _account_behavior_usage,
    _account_engagement_segment,
    _account_report_item,
    _dashboard_group_metadata,
    _dashboard_group_scope,
    _definition_metadata,
    _eligible_group_keys,
    _execute_dashboard_report,
    _iso,
    _report_presentation,
    _require_matching_group_scope,
    _resolve_definition,
    _time_range_from_dict,
)
from analytics_platform.semantics.services import (
    analyze_feature_adoption,
    resolve_behavior,
    resolve_feature,
)

ACCOUNT_HEALTH_FEATURE_LIMIT = 200

_execute_kpi = reporting_executors._execute_kpi
_execute_trend = reporting_executors._execute_trend
_execute_power_usage = reporting_executors._execute_power_usage
_execute_ranking = reporting_executors._execute_ranking
_execute_retention = reporting_executors._execute_retention
_execute_slipping_away = reporting_executors._execute_slipping_away
_execute_seat_utilization = reporting_executors._execute_seat_utilization
_execute_engagement = reporting_executors._execute_engagement
_execute_activation = reporting_executors._execute_activation
_execute_feature_audit = reporting_executors._execute_feature_audit
_execute_period_comparison = reporting_executors._execute_period_comparison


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
        _require_matching_group_scope(group_scope, config["group_type"])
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
        if group_scope is not None:
            _require_matching_group_scope(group_scope, config.get("group_type"))
        window_days = config.get("conversion_window_days")
        data = analyze_group_funnel(
            project,
            group_type=config.get("group_type"),
            period=period,
            steps=resolve_funnel_steps(project, product_key, config["steps"], period),
            correlation=config["correlation"],
            group_filters=[
                *config.get("group_filters", ()),
                *[
                    {"property_name": key, "operator": "eq", "value": value}
                    for key, value in (profile_filters or {}).items()
                ],
            ],
            state_basis=("current" if profile_filters else config.get("state_basis")),
            conversion_window=(
                timedelta(days=window_days) if window_days is not None else None
            ),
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


def resolve_dashboard_filters(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    profile_filters: dict[str, str] | None = None,
) -> tuple[tuple[str, set[str]] | None, dict[str, str]]:
    if not profile_filters:
        return None, {}
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    try:
        validate_dashboard_layout(dashboard.layout)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published dashboard layout is invalid") from error
    try:
        validated = validate_dashboard_profile_filters(profile_filters)
    except ReportConfigurationError as error:
        raise AnalyticsInputError(str(error)) from error
    return _dashboard_group_scope(project, dashboard.layout, validated), validated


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
        reports = []
        for report_key in section["reports"]:
            reports.append(
                _execute_dashboard_report(
                    project,
                    product_key=product_key,
                    report_key=report_key,
                    period=period,
                    limit=limit,
                    group_scope=group_scope,
                    profile_filters=profile_filters,
                )
            )
        sections.append(
            {
                "key": section["key"],
                "title": section["title"],
                "reports": reports,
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

    engagement_cfg = _account_report_configuration(
        project,
        product_key,
        config["engagement_report_key"],
        ReportType.ENGAGEMENT,
    )
    eligible_keys, _audience = _eligible_group_keys(
        project,
        product_key,
        engagement_cfg["audience_key"],
        group_type,
        group_key=group_key,
    )
    audience_eligible = bool(eligible_keys)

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
    feature_keys = list(config.get("feature_keys", []))[:ACCOUNT_HEALTH_FEATURE_LIMIT]
    for feature_key in feature_keys:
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
    if not audience_eligible:
        health_status = "not_eligible"
    elif slipping is not None:
        health_status = "slipping_away"
    elif comparison and comparison["status"] in {"declined", "became_inactive"}:
        health_status = "needs_attention"
    elif engagement_segment and engagement_segment.get("key") == "dormant":
        health_status = "dormant"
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
