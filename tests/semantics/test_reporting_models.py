import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)

pytestmark = pytest.mark.django_db


def test_report_definition_is_scoped_by_project_product_and_key(project):
    values = {
        "project": project,
        "product_key": "contact_center",
        "key": "call_volume",
        "name": "Call volume",
        "report_type": ReportType.KPI,
        "configuration": {"behavior_key": "call_started"},
    }
    ReportDefinition.objects.create(**values)

    with pytest.raises(IntegrityError), transaction.atomic():
        ReportDefinition.objects.create(**values)


def test_published_report_requires_valid_typed_configuration(project):
    report = ReportDefinition(
        project=project,
        product_key="contact_center",
        key="broken_trend",
        name="Broken trend",
        status=SemanticDefinitionStatus.PUBLISHED,
        report_type=ReportType.TREND,
        configuration={"behavior_key": "call_started", "interval": "quarter"},
    )

    with pytest.raises(ValidationError) as error:
        report.full_clean()

    assert "configuration" in error.value.message_dict


def test_draft_report_can_hold_incomplete_configuration(project):
    report = ReportDefinition(
        project=project,
        product_key="contact_center",
        key="draft_report",
        name="Draft report",
        report_type=ReportType.KPI,
        configuration={"planned": "later"},
    )

    report.full_clean()


@pytest.mark.parametrize(
    ("report_type", "configuration"),
    [
        (
            ReportType.RETENTION,
            {"behavior_key": "calls", "group_type": "account", "interval": "quarter"},
        ),
        (
            ReportType.ENGAGEMENT,
            {
                "behavior_key": "calls",
                "audience_key": "customers",
                "group_type": "account",
                "active_min_events": 20,
                "power_min_events": 10,
            },
        ),
        (
            ReportType.PERIOD_COMPARISON,
            {
                "behavior_key": "calls",
                "audience_key": "customers",
                "group_type": "account",
                "change_threshold_percent": 0,
            },
        ),
        (
            ReportType.SLIPPING_AWAY,
            {
                "behavior_key": "calls",
                "audience_key": "customers",
                "group_type": "account",
                "inactivity_days": 0,
                "minimum_prior_events": 1,
            },
        ),
        (
            ReportType.SEAT_UTILIZATION,
            {
                "behavior_key": "calls",
                "audience_key": "customers",
                "group_type": "account",
                "licensed_seat_property": "",
            },
        ),
        (
            ReportType.ENGAGEMENT,
            {
                "behavior_key": "calls",
                "audience_key": "customers",
                "group_type": "account",
                "measurement": "active_days",
                "active_min_days": 10,
                "power_min_days": 5,
            },
        ),
        (
            ReportType.ACTIVATION,
            {
                "audience_key": "customers",
                "group_type": "account",
                "milestones": [{"key": "call", "label": "Call", "behavior_key": "calls"}],
            },
        ),
        (
            ReportType.FEATURE_AUDIT,
            {
                "audience_key": "customers",
                "group_type": "account",
                "feature_keys": [],
            },
        ),
    ],
)
def test_published_saas_reports_reject_invalid_configuration(
    project,
    report_type,
    configuration,
):
    report = ReportDefinition(
        project=project,
        product_key="contact_center",
        key=f"invalid-{report_type}",
        name="Invalid report",
        status=SemanticDefinitionStatus.PUBLISHED,
        report_type=report_type,
        configuration=configuration,
    )

    with pytest.raises(ValidationError) as error:
        report.full_clean()

    assert "configuration" in error.value.message_dict


def test_published_dashboard_requires_sections_with_report_keys(project):
    dashboard = DashboardDefinition(
        project=project,
        product_key="contact_center",
        key="pm_overview",
        name="PM overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={"sections": [{"key": "overview", "title": "Overview", "reports": []}]},
    )

    with pytest.raises(ValidationError) as error:
        dashboard.full_clean()

    assert "layout" in error.value.message_dict
def test_published_dashboard_validates_account_health_configuration(project):
    dashboard = DashboardDefinition(
        project=project,
        product_key="contact_center",
        key="pm_overview",
        name="PM overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "sections": [
                {"key": "overview", "title": "Overview", "reports": ["total_calls"]}
            ],
            "account_health": {"group_type": "account"},
        },
    )

    with pytest.raises(ValidationError) as error:
        dashboard.full_clean()

    assert "layout" in error.value.message_dict


def test_dashboard_filter_properties_must_be_unique_nonblank_strings(project):
    dashboard = DashboardDefinition(
        project=project,
        product_key="contact_center",
        key="pm_overview",
        name="PM overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "group_type": "account",
            "filter_properties": ["segment", "segment"],
            "sections": [{"key": "overview", "title": "Overview", "reports": ["calls"]}],
        },
    )

    with pytest.raises(ValidationError):
        dashboard.full_clean()


def test_dashboard_validates_optional_group_presentation_configuration(project):
    dashboard = DashboardDefinition(
        project=project,
        product_key="contact_center",
        key="invalid_group_display",
        name="Invalid group display",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "group_type": "account",
            "group_display_property": "",
            "group_detail_properties": ["plan", ""],
            "sections": [{"key": "overview", "title": "Overview", "reports": ["calls"]}],
        },
    )

    with pytest.raises(ValidationError):
        dashboard.full_clean()
