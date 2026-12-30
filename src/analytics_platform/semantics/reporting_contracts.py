from __future__ import annotations


class ReportConfigurationError(ValueError):
    """Raised when a published report or dashboard configuration is invalid."""


MAX_DASHBOARD_PROFILE_FILTERS = 10

REPORT_TYPES = frozenset(
    {
        "kpi",
        "trend",
        "ranking",
        "feature_adoption",
        "funnel",
        "retention",
        "engagement",
        "power_usage",
        "period_comparison",
        "slipping_away",
        "seat_utilization",
        "activation",
        "feature_audit",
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
        if report_type == "trend":
            mode = config.get("cohort_mode", "active_period")
            if mode not in ("active_period", "first_seen"):
                raise ReportConfigurationError("Unsupported trend cohort mode.")
            if mode == "first_seen" and metric == "event_count":
                raise ReportConfigurationError(
                    "First-seen trends require a distinct entity metric."
                )
        if report_type == "ranking" and config.get("direction", "desc") not in {"asc", "desc"}:
            raise ReportConfigurationError("Ranking direction must be asc or desc.")
        return
    if report_type == "feature_adoption":
        _nonblank(config.get("feature_key"), "feature_key")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        return
    if report_type == "feature_audit":
        if "feature_population_behavior_key" in config or "activity_behavior_key" in config:
            for field in ("feature_population_behavior_key", "activity_behavior_key"):
                _nonblank(config.get(field), field)
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        feature_keys = config.get("feature_keys")
        if (
            not isinstance(feature_keys, list)
            or not feature_keys
            or any(not isinstance(key, str) or not key.strip() for key in feature_keys)
            or len(set(feature_keys)) != len(feature_keys)
        ):
            raise ReportConfigurationError(
                "feature_keys must be a non-empty list of unique nonblank strings."
            )
        return
    if report_type == "activation":
        if "entry_behavior_key" in config or "window_days" in config:
            _nonblank(config.get("entry_behavior_key"), "entry_behavior_key")
            _positive_integer(config.get("window_days"), "window_days")
            if config["window_days"] > 366:
                raise ReportConfigurationError("Activation window_days must be at most 366.")
        _nonblank(config.get("audience_key"), "audience_key")
        _nonblank(config.get("group_type"), "group_type")
        milestones = config.get("milestones")
        if not isinstance(milestones, list) or len(milestones) < 2:
            raise ReportConfigurationError("Activation reports require at least two milestones.")
        milestone_keys = []
        for index, milestone in enumerate(milestones):
            if not isinstance(milestone, dict):
                raise ReportConfigurationError(f"milestones[{index}] must be an object.")
            for field in ("key", "label", "behavior_key"):
                _nonblank(milestone.get(field), f"milestones[{index}].{field}")
            _positive_integer(milestone.get("minimum_events", 1), "minimum_events")
            milestone_keys.append(milestone["key"])
        if len(set(milestone_keys)) != len(milestone_keys):
            raise ReportConfigurationError("Activation milestone keys must be unique.")
        return
    if report_type == "power_usage":
        _nonblank(config.get("behavior_key"), "behavior_key")
        entity_kind = config.get("entity_kind", "distinct_id")
        if entity_kind not in ("group", "distinct_id"):
            raise ReportConfigurationError("Power usage entity_kind must be group or distinct_id.")
        if entity_kind == "group":
            _nonblank(config.get("group_type"), "group_type")
        if config.get("window_days") not in (7, 30):
            raise ReportConfigurationError("Power usage window_days must be 7 or 30.")
        _positive_integer(config["window_days"], "window_days")
        return
    if report_type == "retention":
        _nonblank(config.get("behavior_key"), "behavior_key")
        if "return_behavior_key" in config:
            _nonblank(config["return_behavior_key"], "return_behavior_key")
        entity_kind = config.get("entity_kind", "group")
        if entity_kind not in {"group", "distinct_id"}:
            raise ReportConfigurationError("Retention entity_kind must be group or distinct_id.")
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
        measurement = config.get("measurement", "event_count")
        if measurement not in {"event_count", "active_days"}:
            raise ReportConfigurationError(
                "Engagement measurement must be event_count or active_days."
            )
        suffix = "events" if measurement == "event_count" else "days"
        active_field = f"active_min_{suffix}"
        power_field = f"power_min_{suffix}"
        active_min = _positive_integer(config.get(active_field), active_field)
        power_min = _positive_integer(config.get(power_field), power_field)
        if power_min <= active_min:
            raise ReportConfigurationError(
                f"{power_field} must be greater than {active_field}."
            )
        if "normalization_days" in config:
            _positive_integer(config["normalization_days"], "normalization_days")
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
        if step.get("behavior_key"):
            _nonblank(step["behavior_key"], f"steps[{index}].behavior_key")
            if step.get("label") is not None:
                _nonblank(step["label"], f"steps[{index}].label")
            if set(step) - {"behavior_key", "label"}:
                raise ReportConfigurationError(
                    f"steps[{index}] uses a behavior; put its event, product, and filters "
                    "in the behavior condition."
                )
            continue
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
    if "conversion_window_days" in config:
        _positive_integer(config["conversion_window_days"], "conversion_window_days")
        if config["conversion_window_days"] > 366:
            raise ReportConfigurationError(
                "conversion_window_days must be at most 366."
            )


def validate_dashboard_profile_filters(filters: object) -> dict[str, str]:
    if not isinstance(filters, dict) or len(filters) > MAX_DASHBOARD_PROFILE_FILTERS:
        raise ReportConfigurationError(
            f"Must be an object with at most {MAX_DASHBOARD_PROFILE_FILTERS} filters."
        )
    if any(
        not isinstance(key, str)
        or not key.strip()
        or not isinstance(value, str)
        or not value.strip()
        for key, value in filters.items()
    ):
        raise ReportConfigurationError("Filter names and values must be nonblank strings.")
    return filters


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

    filter_properties = layout.get("filter_properties", [])
    if (
        not isinstance(filter_properties, list)
        or any(not isinstance(value, str) or not value.strip() for value in filter_properties)
        or len(set(filter_properties)) != len(filter_properties)
    ):
        raise ReportConfigurationError(
            "filter_properties must be a list of unique nonblank strings."
        )
    if filter_properties:
        _nonblank(layout.get("group_type"), "group_type")

    group_display_property = layout.get("group_display_property")
    if group_display_property is not None:
        _nonblank(group_display_property, "group_display_property")
        _nonblank(layout.get("group_type"), "group_type")
    group_detail_properties = layout.get("group_detail_properties", [])
    if (
        not isinstance(group_detail_properties, list)
        or any(
            not isinstance(value, str) or not value.strip()
            for value in group_detail_properties
        )
        or len(set(group_detail_properties)) != len(group_detail_properties)
    ):
        raise ReportConfigurationError(
            "group_detail_properties must be a list of unique nonblank strings."
        )
    if group_detail_properties:
        _nonblank(layout.get("group_type"), "group_type")

    account_health = layout.get("account_health")
    if account_health is None:
        return
    if not isinstance(account_health, dict):
        raise ReportConfigurationError("account_health must be an object.")
    for field in (
        "group_type",
        "primary_behavior_key",
        "comparison_report_key",
        "engagement_report_key",
        "slipping_report_key",
        "activation_report_key",
    ):
        _nonblank(account_health.get(field), f"account_health.{field}")
    for field in ("feature_keys", "profile_properties"):
        values = account_health.get(field, [])
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ReportConfigurationError(
                f"account_health.{field} must be a list of nonblank strings."
            )
    labels = account_health.get("profile_property_labels", {})
    if not isinstance(labels, dict) or any(
        not isinstance(key, str)
        or not key.strip()
        or not isinstance(value, str)
        or not value.strip()
        for key, value in labels.items()
    ):
        raise ReportConfigurationError(
            "account_health.profile_property_labels must map nonblank strings."
        )


def _nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReportConfigurationError(f"{name} must be a nonblank string.")
    return value


def _positive_integer(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ReportConfigurationError(f"{name} must be a positive integer.")
    return value
