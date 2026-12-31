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
