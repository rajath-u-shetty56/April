from __future__ import annotations


class ReportConfigurationError(ValueError):
    """Raised when a published report or dashboard configuration is invalid."""


REPORT_TYPES = frozenset({"kpi", "trend", "ranking", "feature_adoption", "funnel"})
METRICS = frozenset({"event_count", "distinct_id_count", "distinct_group_count"})


def validate_report_configuration(report_type: str, config: object) -> None:
    if report_type not in REPORT_TYPES:
        raise ReportConfigurationError("Unsupported report type.")
    if not isinstance(config, dict):
        raise ReportConfigurationError("Report configuration must be an object.")
    if report_type in {"kpi", "trend", "ranking"}:
        _nonblank(config.get("behavior_key"), "behavior_key")
        metric = config.get("metric", "event_count")
        if metric not in METRICS:
            raise ReportConfigurationError("Unsupported report metric.")
        if metric == "distinct_group_count" or report_type == "ranking":
            _nonblank(config.get("group_type"), "group_type")
        if report_type == "ranking" and metric == "distinct_group_count":
            raise ReportConfigurationError(
                "Ranking metric must be event_count or distinct_id_count."
            )
        if report_type == "trend" and config.get("interval", "week") not in {
            "day",
            "week",
            "month",
        }:
            raise ReportConfigurationError("Trend interval must be day, week, or month.")
        if report_type == "ranking" and config.get("direction", "desc") not in {"asc", "desc"}:
            raise ReportConfigurationError("Ranking direction must be asc or desc.")
        return
    if report_type == "feature_adoption":
        _nonblank(config.get("feature_key"), "feature_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        return

    steps = config.get("steps")
    if not isinstance(steps, list) or len(steps) < 2:
        raise ReportConfigurationError("Funnel reports require at least two steps.")
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ReportConfigurationError(f"Funnel step {index} must be an object.")
        for field in ("label", "event", "product"):
            _nonblank(step.get(field), f"steps[{index}].{field}")
    correlation = config.get("correlation")
    if not isinstance(correlation, dict) or correlation.get("kind") not in {
        "group_key",
        "distinct_id",
        "property",
    }:
        raise ReportConfigurationError("Funnel correlation is required.")
    if correlation["kind"] == "property":
        _nonblank(correlation.get("property_name"), "correlation.property_name")


def validate_dashboard_layout(layout: object) -> None:
    if not isinstance(layout, dict):
        raise ReportConfigurationError("Dashboard layout must be an object.")
    sections = layout.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ReportConfigurationError("Dashboard layout requires at least one section.")
    section_keys = set()
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            raise ReportConfigurationError(f"Dashboard section {index} must be an object.")
        key = _nonblank(section.get("key"), f"sections[{index}].key")
        _nonblank(section.get("title"), f"sections[{index}].title")
        reports = section.get("reports")
        if not isinstance(reports, list) or not reports:
            raise ReportConfigurationError(f"sections[{index}].reports must be a non-empty list.")
        if any(not isinstance(item, str) or not item.strip() for item in reports):
            raise ReportConfigurationError(f"sections[{index}].reports contains an invalid key.")
        if key in section_keys:
            raise ReportConfigurationError("Dashboard section keys must be unique.")
        section_keys.add(key)


def _nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReportConfigurationError(f"{name} must be a nonblank string.")
    return value
