from __future__ import annotations


class ReportConfigurationError(ValueError):
    """Raised when a published report or dashboard configuration is invalid."""


REPORT_TYPES = frozenset(
    {
        "kpi",
        "trend",
        "ranking",
        "feature_adoption",
        "funnel",
        "retention",
        "engagement",
        "period_comparison",
        "slipping_away",
        "seat_utilization",
    }
)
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
    if report_type == "retention":
        _nonblank(config.get("behavior_key"), "behavior_key")
        entity_kind = config.get("entity_kind", "group")
        if entity_kind not in {"group", "distinct_id"}:
            raise ReportConfigurationError(
                "Retention entity_kind must be group or distinct_id."
            )
        if entity_kind == "group":
            _nonblank(config.get("group_type"), "group_type")
        if config.get("cohort_mode", "active_period") not in {
            "active_period",
            "first_seen",
        }:
            raise ReportConfigurationError(
                "Retention cohort_mode must be active_period or first_seen."
            )
        if config.get("interval", "week") not in {"week", "month"}:
            raise ReportConfigurationError("Retention interval must be week or month.")
        return
    if report_type == "engagement":
        _nonblank(config.get("behavior_key"), "behavior_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        active_min = _positive_integer(config.get("active_min_events"), "active_min_events")
        power_min = _positive_integer(config.get("power_min_events"), "power_min_events")
        if power_min <= active_min:
            raise ReportConfigurationError(
                "power_min_events must be greater than active_min_events."
            )
        return
    if report_type == "period_comparison":
        _nonblank(config.get("behavior_key"), "behavior_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        threshold = config.get("change_threshold_percent", 50)
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not 0 < threshold <= 100
        ):
            raise ReportConfigurationError(
                "change_threshold_percent must be greater than 0 and at most 100."
            )
        if config.get("comparison_mode", "previous_period") not in {
            "previous_period",
            "split_period",
        }:
            raise ReportConfigurationError(
                "comparison_mode must be previous_period or split_period."
            )
        return
    if report_type == "slipping_away":
        _nonblank(config.get("behavior_key"), "behavior_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        _positive_integer(config.get("inactivity_days"), "inactivity_days")
        _positive_integer(
            config.get("minimum_prior_events", 1), "minimum_prior_events"
        )
        return
    if report_type == "seat_utilization":
        _nonblank(config.get("behavior_key"), "behavior_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        _nonblank(config.get("licensed_seat_property"), "licensed_seat_property")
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


def _positive_integer(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ReportConfigurationError(f"{name} must be a positive integer.")
    return value
