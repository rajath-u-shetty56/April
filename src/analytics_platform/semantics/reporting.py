"""Run published reports and dashboards for the dashboard API, demo pages, and MCP."""

from __future__ import annotations

from collections.abc import Iterator

from analytics_platform.analytics.arguments import nonblank
from analytics_platform.analytics.contracts import (
    AnalyticsInputError,
    AnalyticsNotFoundError,
    BoundedList,
    Scope,
    TimeRange,
    validate_limit,
)
from analytics_platform.catalog.models import Project
from analytics_platform.common.analytics_execution import AnalyticsLimitError
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.query_compiler import apply_group_condition
from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    validate_dashboard_layout,
    validate_dashboard_profile_filters,
    validate_report_configuration,
)
from analytics_platform.semantics.reporting_executors import EXECUTORS
from analytics_platform.semantics.services import resolve_published

GroupScope = tuple[str, set[str]]

VISUALIZATIONS = {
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
}
DEFAULT_FOLLOW_UP = "How does this compare with the previous period?"
FOLLOW_UPS = {
    ReportType.ACTIVATION: "Which accounts are missing each milestone?",
    ReportType.FEATURE_AUDIT: "Which eligible accounts have not adopted each feature?",
    ReportType.ENGAGEMENT: "Which accounts moved between usage tiers?",
    ReportType.SLIPPING_AWAY: "When was each account last active?",
}


def execute_report(
    project: Project,
    *,
    product_key: str,
    report_key: str,
    period: TimeRange,
    limit: int = 50,
    group_scope: GroupScope | None = None,
) -> dict[str, object]:
    limit = validate_limit(limit)
    report = resolve_report(project, product_key, report_key)
    data = EXECUTORS[report.report_type](
        project,
        product_key,
        report.configuration,
        period,
        limit=limit,
        group_scope=group_scope,
    )
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "report": definition_metadata(report),
        "data": data,
        "presentation": {
            "visualization": VISUALIZATIONS[report.report_type],
            "suggested_follow_ups": [FOLLOW_UPS.get(report.report_type, DEFAULT_FOLLOW_UP)],
        },
    }


def resolve_dashboard_scope(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    profile_filters: dict[str, str],
) -> GroupScope | None:
    """Return the groups selected by a dashboard's filters, for running one of its reports."""
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    return _dashboard_group_scope(project, dashboard.layout, profile_filters)


def execute_dashboard(
    project: Project,
    *,
    product_key: str,
    dashboard_key: str,
    period: TimeRange,
    limit: int = 50,
    profile_filters: dict[str, str] | None = None,
) -> dict[str, object]:
    limit = validate_limit(limit)
    dashboard = resolve_dashboard(project, product_key, dashboard_key)
    profile_filters = {} if profile_filters is None else profile_filters
    group_scope = _dashboard_group_scope(project, dashboard.layout, profile_filters)
    sections = [
        {
            "key": section["key"],
            "title": section["title"],
            "reports": [
                _execute_dashboard_report(
                    project,
                    product_key=product_key,
                    report_key=report_key,
                    period=period,
                    limit=limit,
                    group_scope=group_scope,
                )
                for report_key in section["reports"]
            ],
        }
        for section in dashboard.layout["sections"]
    ]
    return {
        "scope": Scope(project.pk).to_dict(),
        "period": period.as_dict(),
        "dashboard": definition_metadata(dashboard),
        "sections": sections,
        "filters": profile_filters,
        "groups": _dashboard_group_metadata(project, dashboard.layout, sections),
    }


def _execute_dashboard_report(project, *, report_key, period, **arguments) -> dict[str, object]:
    """Run one dashboard report; a report that cannot run does not hide the others."""
    try:
        return execute_report(project, report_key=report_key, period=period, **arguments)
    except AnalyticsLimitError:
        raise
    except AnalyticsInputError as error:
        try:
            report = resolve_published(
                ReportDefinition, project, arguments["product_key"], report_key, label="report"
            )
            metadata = definition_metadata(report)
        except AnalyticsInputError:
            metadata = {"key": report_key, "name": report_key}
        return {
            "scope": Scope(project.pk).to_dict(),
            "period": period.as_dict(),
            "report": metadata,
            "data": None,
            "presentation": {},
            "error": {"message": str(error)},
        }


def _dashboard_group_scope(project, layout, profile_filters) -> GroupScope | None:
    try:
        validate_dashboard_profile_filters(profile_filters)
    except ReportConfigurationError as error:
        raise AnalyticsInputError(str(error)) from error
    if not profile_filters:
        return None
    if not set(profile_filters) <= set(layout.get("filter_properties", [])):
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
    return group_type, set(profiles.values_list("group_key", flat=True))


def _dashboard_group_metadata(project, layout, sections) -> dict[str, object]:
    """Describe the groups that appear in the results, not every group in the project."""
    display_property = layout.get("group_display_property")
    detail_properties = layout.get("group_detail_properties", [])
    if not display_property and not detail_properties:
        return {}
    profiles = GroupProfile.objects.filter(
        project=project,
        group_type=layout["group_type"],
        group_key__in=set(_result_group_keys(sections)),
    )
    return {
        profile.group_key: {
            "display_name": profile.properties.get(display_property) or profile.group_key,
            "properties": {
                key: profile.properties[key]
                for key in detail_properties
                if key in profile.properties
            },
        }
        for profile in profiles.order_by("group_key").only("group_key", "properties")
    }


def _result_group_keys(value: object) -> Iterator[str]:
    if isinstance(value, list):
        for item in value:
            yield from _result_group_keys(item)
    elif isinstance(value, dict):
        if isinstance(value.get("group_key"), str):
            yield value["group_key"]
        for item in value.values():
            yield from _result_group_keys(item)


def definition_metadata(definition) -> dict[str, object]:
    metadata = {
        "key": definition.key,
        "name": definition.name,
        "product_key": definition.product_key,
        "description": definition.description,
    }
    if isinstance(definition, ReportDefinition):
        metadata["type"] = definition.report_type
    return metadata


def discover_semantic_reporting(
    project: Project,
    *,
    product_key: str | None = None,
    limit: int = 50,
) -> dict[str, object]:
    limit = validate_limit(limit)
    if product_key is not None:
        nonblank(product_key, "product_key")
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
    report = resolve_published(ReportDefinition, project, product_key, key, label="report")
    try:
        validate_report_configuration(report.report_type, report.configuration)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published report configuration is invalid") from error
    return report


def resolve_dashboard(project: Project, product_key: str, key: str) -> DashboardDefinition:
    dashboard = resolve_published(
        DashboardDefinition,
        project,
        product_key,
        key,
        label="dashboard",
        missing_error=AnalyticsNotFoundError,
    )
    try:
        validate_dashboard_layout(dashboard.layout)
    except ReportConfigurationError as error:
        raise AnalyticsInputError("published dashboard layout is invalid") from error
    return dashboard
