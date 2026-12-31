"""Published definitions must be executable, and must stay executable while in use."""

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command

from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    FeatureDefinition,
    ReportDefinition,
)

pytestmark = pytest.mark.django_db

PRODUCT = "crm"


@pytest.fixture
def scope(project):
    return {"project": project, "product_key": PRODUCT, "status": "published"}


@pytest.fixture
def definitions(scope):
    """Real references, so a rejected report can only be rejected for its configuration."""
    behavior = BehaviorDefinition.objects.create(
        **scope,
        key="opened",
        name="Opened",
        condition={"path": "event", "operator": "equals", "value": "opened"},
    )
    condition = {"path": "group.plan", "operator": "exists"}
    AudienceDefinition.objects.create(
        **scope, key="customers", name="Customers", object_type="account", condition=condition
    )
    AudienceDefinition.objects.create(
        **scope, key="teams", name="Teams", object_type="team", condition=condition
    )
    FeatureDefinition.objects.create(**scope, key="opening", name="Opening", behavior=behavior)
    return behavior


ACCOUNT_REPORT = {
    "behavior_key": "opened",
    "audience_key": "customers",
    "group_type": "account",
}
STEPS = [{"behavior_key": "opened"}, {"behavior_key": "opened", "label": "Again"}]
FUNNEL = {"correlation": {"kind": "distinct_id"}, "steps": STEPS}
MILESTONES = [
    {"key": "first", "label": "First", "behavior_key": "opened"},
    {"key": "second", "label": "Second", "behavior_key": "opened"},
]
VALID_REPORTS = {
    "kpi": {"behavior_key": "opened"},
    "trend": {"behavior_key": "opened", "interval": "day"},
    "ranking": {"behavior_key": "opened", "group_type": "account"},
    "feature_adoption": {
        "feature_key": "opening",
        "audience_key": "customers",
        "group_type": "account",
    },
    "feature_audit": {
        "feature_keys": ["opening"],
        "audience_key": "customers",
        "group_type": "account",
    },
    "funnel": FUNNEL,
    "retention": {"behavior_key": "opened", "group_type": "account"},
    "power_usage": {"behavior_key": "opened", "window_days": 7},
    "engagement": {**ACCOUNT_REPORT, "active_min_events": 1, "power_min_events": 5},
    "period_comparison": ACCOUNT_REPORT,
    "slipping_away": {**ACCOUNT_REPORT, "inactivity_days": 7},
    "seat_utilization": {**ACCOUNT_REPORT, "licensed_seat_property": "seats"},
    "activation": {
        "audience_key": "customers",
        "group_type": "account",
        "milestones": MILESTONES,
    },
}


def _report(scope, report_type, configuration, key="report"):
    return ReportDefinition(
        **scope, key=key, name=key, report_type=report_type, configuration=configuration
    )


@pytest.mark.parametrize("report_type", VALID_REPORTS)
def test_valid_reports_can_be_published(scope, definitions, report_type):
    _report(scope, report_type, VALID_REPORTS[report_type]).full_clean()


@pytest.mark.parametrize("report_type", VALID_REPORTS)
def test_publishing_rejects_unknown_settings_for_every_report_type(
    scope, definitions, report_type
):
    configuration = {**VALID_REPORTS[report_type], "conversion_windw_days": 7}

    with pytest.raises(ValidationError, match="conversion_windw_days"):
        _report(scope, report_type, configuration).full_clean()


@pytest.mark.parametrize(
    ("report_type", "change", "message"),
    [
        ("trend", {"interval": "quarter"}, "interval must be"),
        ("retention", {"interval": "quarter"}, "interval must be"),
        ("engagement", {"active_min_events": 20, "power_min_events": 10}, "must be greater"),
        (
            "engagement",
            {"measurement": "active_days", "active_min_days": 10, "power_min_days": 5},
            "must be greater",
        ),
        ("period_comparison", {"change_threshold_percent": 0}, "change_threshold_percent"),
        ("slipping_away", {"inactivity_days": 0}, "inactivity_days"),
        ("seat_utilization", {"licensed_seat_property": ""}, "licensed_seat_property"),
        ("activation", {"milestones": MILESTONES[:1]}, "at least two milestones"),
        (
            "activation",
            {"milestones": [{**MILESTONES[0], "minimum_event": 3}, MILESTONES[1]]},
            "minimum_event",
        ),
        ("feature_audit", {"feature_keys": []}, "feature_keys"),
        ("slipping_away", {"audience_key": "teams"}, "object type"),
        ("feature_adoption", {"audience_key": "teams"}, "object type"),
        (
            "funnel",
            {"steps": [{"behavior_key": "opened", "label": str(i)} for i in range(11)]},
            "at most 10 steps",
        ),
        (
            "funnel",
            {
                "group_type": "account",
                "group_filters": [{"property_name": "plan", "operator": "eq", "value": "paid"}],
            },
            "state_basis",
        ),
        (
            "funnel",
            {
                "state_basis": "current",
                "group_filters": [{"property_name": "plan", "operator": "eq", "value": "paid"}],
            },
            "group_type",
        ),
        ("funnel", {"correlation": {"kind": "distinct_id", "group": "x"}}, "group"),
    ],
)
def test_publishing_rejects_configuration_that_cannot_run(
    scope, definitions, report_type, change, message
):
    with pytest.raises(ValidationError, match=message):
        _report(scope, report_type, {**VALID_REPORTS[report_type], **change}).full_clean()


def _dashboard(scope, layout, **changes):
    return DashboardDefinition(**{**scope, **changes}, key="home", name="Home", layout=layout)


def _sections(*reports):
    return [{"key": "main", "title": "Main", "reports": list(reports)}]


def test_project_wide_dashboard_requires_reports_that_exist_in_some_product(scope, definitions):
    with pytest.raises(ValidationError, match="missing"):
        _dashboard(scope, {"sections": _sections("missing")}, product_key="").full_clean()

    _report(scope, "kpi", VALID_REPORTS["kpi"], key="opens").save()
    _dashboard(scope, {"sections": _sections("opens")}, product_key="").full_clean()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"filter_propertys": ["plan"]}, "filter_propertys"),
        ({"group_type": "account", "filter_properties": ["plan", "plan"]}, "filter_properties"),
        ({"group_type": "account", "group_display_property": ""}, "group_display_property"),
        ({"group_type": "account", "group_detail_properties": [""]}, "group_detail_properties"),
        ({"account_health": {"group_type": "account"}}, "account_health.primary_behavior_key"),
    ],
)
def test_dashboard_layout_errors_are_not_hidden_by_missing_reports(
    scope, definitions, change, message
):
    _report(scope, "kpi", VALID_REPORTS["kpi"], key="opens").save()

    with pytest.raises(ValidationError, match=message):
        _dashboard(scope, {"sections": _sections("opens"), **change}).full_clean()


def test_account_health_requires_reports_of_the_right_type(scope, definitions):
    for report_type in ("period_comparison", "engagement", "slipping_away", "activation"):
        _report(scope, report_type, VALID_REPORTS[report_type], key=report_type).save()
    health = {
        "group_type": "account",
        "primary_behavior_key": "opened",
        "comparison_report_key": "period_comparison",
        "engagement_report_key": "engagement",
        "slipping_report_key": "slipping_away",
        "activation_report_key": "activation",
    }
    layout = {"sections": _sections("engagement"), "account_health": health}
    _dashboard(scope, layout).full_clean()

    health["engagement_report_key"] = "activation"
    with pytest.raises(ValidationError, match="must be a published engagement report"):
        _dashboard(scope, layout).full_clean()


def test_published_feature_requires_a_published_behavior(scope, definitions):
    BehaviorDefinition.objects.filter(pk=definitions.pk).update(status="draft")
    definitions.refresh_from_db()

    with pytest.raises(ValidationError, match="published behavior"):
        FeatureDefinition(**scope, key="other", name="Other", behavior=definitions).full_clean()


@pytest.mark.parametrize("change", [{"status": "archived"}, {"key": "renamed"}])
def test_definitions_in_use_cannot_be_withdrawn(scope, definitions, change):
    FeatureDefinition.objects.all().delete()
    report = _report(scope, "kpi", VALID_REPORTS["kpi"], key="opens")
    report.save()
    dashboard = _dashboard(scope, {"sections": _sections("opens")})
    dashboard.save()

    def withdraw(definition):
        for name, value in change.items():
            setattr(definition, name, value)
        definition.full_clean()

    with pytest.raises(ValidationError, match="opens"):
        withdraw(definitions)
    with pytest.raises(ValidationError, match="home"):
        withdraw(ReportDefinition.objects.get(pk=report.pk))

    dashboard.status = "archived"
    dashboard.full_clean()
    dashboard.save()
    withdraw(report)
    report.status = "archived"
    report.save()
    withdraw(definitions)


def test_definition_can_be_archived_when_a_project_wide_one_replaces_it(scope, definitions):
    FeatureDefinition.objects.all().delete()
    _report(scope, "kpi", VALID_REPORTS["kpi"], key="opens").save()
    BehaviorDefinition.objects.create(
        **{**scope, "product_key": ""},
        key="opened",
        name="Opened anywhere",
        condition=definitions.condition,
    )

    definitions.status = "archived"
    definitions.full_clean()


def test_behavior_used_by_a_published_feature_cannot_be_archived(definitions):
    definitions.status = "archived"

    with pytest.raises(ValidationError, match="opening"):
        definitions.full_clean()


def test_every_seeded_definition_passes_publish_validation(project):
    call_command("seed_contact_center_reporting", project_id=str(project.pk))

    for model in (
        BehaviorDefinition,
        AudienceDefinition,
        FeatureDefinition,
        ReportDefinition,
        DashboardDefinition,
    ):
        seeded = model.objects.filter(project=project)
        assert seeded.exists()
        for definition in seeded:
            definition.full_clean()
