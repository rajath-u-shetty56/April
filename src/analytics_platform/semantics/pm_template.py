"""Compose a PM dashboard from reviewed semantic definitions."""

from typing import Annotated, Literal

from django.core.exceptions import ValidationError
from django.db import transaction
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from analytics_platform.analytics.contracts import AnalyticsInputError
from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.publish_validation import (
    validate_dashboard_references,
    validate_report_references,
)
from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    validate_dashboard_layout,
    validate_report_configuration,
)
from analytics_platform.semantics.services import (
    resolve_audience,
    resolve_behavior,
    resolve_feature,
)

Slug = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]+$", max_length=120)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Days = Annotated[int, Field(ge=1, le=366)]


class Milestone(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    key: Slug
    label: Label
    behavior_key: Slug
    minimum_events: Annotated[int, Field(ge=1)] = 1


class ActivationWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    window_days: Days
    milestones: Annotated[list[Milestone], Field(min_length=2)]


class PMTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    product_key: Slug
    dashboard_key: Slug = "product_health"
    name: Label = "Product health"
    activity_behavior_key: Slug
    group_type: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    activity_interval: Literal["day", "week", "month"] = "week"
    power_window_days: Literal[7, 30] = 7
    entry_behavior_key: Slug | None = None
    audience_key: Slug | None = None
    activation: ActivationWindow | None = None
    feature_keys: list[Slug] = Field(default_factory=list)
    inactivity_days: Days | None = None
    filter_properties: list[Label] = Field(default_factory=list)


def prepare_pm_dashboard(project, template: PMTemplate):
    product = template.product_key
    behavior = template.activity_behavior_key
    entry = template.entry_behavior_key
    group = template.group_type
    audience = template.audience_key
    resolve_behavior(project, product, behavior)
    if entry:
        resolve_behavior(project, product, entry)
    if audience and resolve_audience(project, product, audience).object_type != group:
        raise AnalyticsInputError("Template audience object type must match group_type")
    for feature in template.feature_keys:
        resolve_feature(project, product, feature)
    if template.activation:
        for milestone in template.activation.milestones:
            resolve_behavior(project, product, milestone.behavior_key)

    sections = {}
    reports = []
    omitted = {}

    def add(section, title, key, name, report_type, configuration):
        key = f"{template.dashboard_key}_{key}"
        reports.append(
            {
                "key": key,
                "name": name,
                "report_type": report_type,
                "configuration": configuration,
            }
        )
        sections.setdefault(section, {"key": section, "title": title, "reports": []})[
            "reports"
        ].append(key)

    for entity, metric, scope in (
        ("users", "distinct_id_count", {}),
        ("groups", "distinct_group_count", {"group_type": group}),
    ):
        trend = {
            "behavior_key": behavior,
            "metric": metric,
            "interval": template.activity_interval,
            **scope,
        }
        add("activity", "Activity", f"active_{entity}", f"Active {entity}", ReportType.TREND, trend)
        add(
            "activity",
            "Activity",
            f"new_{entity}",
            f"First-time active {entity}",
            ReportType.TREND,
            {**trend, "cohort_mode": "first_seen"},
        )
        add(
            "activity",
            "Activity",
            f"power_{entity}",
            f"Active days by {entity[:-1]}",
            ReportType.POWER_USAGE,
            {
                "behavior_key": behavior,
                "entity_kind": "group" if scope else "distinct_id",
                "window_days": template.power_window_days,
                **scope,
            },
        )
        add(
            "retention",
            "Activation and retention",
            f"retention_{entity}",
            f"Weekly retention by {entity[:-1]}",
            ReportType.RETENTION,
            {
                "behavior_key": entry or behavior,
                "return_behavior_key": behavior,
                "cohort_mode": "first_seen",
                "entity_kind": "group" if scope else "distinct_id",
                "interval": "week",
                **scope,
            },
        )

    audience_scope = {"group_type": group, "audience_key": audience}
    if template.activation and entry and audience:
        add(
            "retention",
            "Activation and retention",
            "activation",
            "Activation milestones",
            ReportType.ACTIVATION,
            {**audience_scope, "entry_behavior_key": entry, **template.activation.model_dump()},
        )
    else:
        omitted["activation"] = "Configure an entry behavior, group audience, and milestones."

    if template.feature_keys and audience:
        add(
            "features",
            "Feature usage",
            "feature_audit",
            "Feature adoption",
            ReportType.FEATURE_AUDIT,
            {**audience_scope, "feature_keys": template.feature_keys},
        )
    else:
        omitted["feature_audit"] = "Configure feature keys and a group audience."

    if template.inactivity_days and audience:
        add(
            "attention",
            "Groups needing attention",
            "slipping_away",
            "Groups slipping away",
            ReportType.SLIPPING_AWAY,
            {
                **audience_scope,
                "behavior_key": behavior,
                "inactivity_days": template.inactivity_days,
            },
        )
    else:
        omitted["slipping_away"] = "Configure an inactivity window and a group audience."

    sections["activity"]["reports"] = [
        f"{template.dashboard_key}_{metric}_{entity}"
        for metric in ("active", "new", "power")
        for entity in ("users", "groups")
    ]
    dashboard = {
        "key": template.dashboard_key,
        "name": template.name,
        "layout": {
            "group_type": group,
            "filter_properties": template.filter_properties,
            "sections": list(sections.values()),
        },
    }
    preview_report_keys = {report["key"] for report in reports}
    for report in reports:
        validate_report_configuration(report["report_type"], report["configuration"])
        validate_report_references(
            project,
            product_key=product,
            report_type=report["report_type"],
            configuration=report["configuration"],
        )
        ReportDefinition(
            project=project,
            product_key=product,
            status=SemanticDefinitionStatus.PUBLISHED,
            **report,
        ).full_clean(validate_unique=False, validate_constraints=False)
    try:
        validate_dashboard_layout(dashboard["layout"])
        validate_dashboard_references(
            project,
            product_key=product,
            layout=dashboard["layout"],
            extra_report_keys=preview_report_keys,
        )
        instance = DashboardDefinition(
            project=project,
            product_key=product,
            status=SemanticDefinitionStatus.PUBLISHED,
            **dashboard,
        )
        instance.clean_fields()
    except ReportConfigurationError as error:
        raise ValidationError({"layout": str(error)}) from error
    return {"dashboard": dashboard, "reports": reports, "omitted": omitted}


@transaction.atomic
def publish_pm_dashboard(project, template: PMTemplate, preview):
    for model, definition in (
        *((ReportDefinition, report) for report in preview["reports"]),
        (DashboardDefinition, preview["dashboard"]),
    ):
        defaults = {
            "status": SemanticDefinitionStatus.PUBLISHED,
            **{key: value for key, value in definition.items() if key != "key"},
        }
        stored, created = model.objects.get_or_create(
            project=project,
            product_key=template.product_key,
            key=definition["key"],
            defaults=defaults,
        )
        if not created and any(getattr(stored, key) != value for key, value in defaults.items()):
            raise AnalyticsInputError(
                f"{definition['key']} already has a different definition; "
                "choose another dashboard key"
            )
