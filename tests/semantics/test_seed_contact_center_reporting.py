import pytest
from django.core.management import call_command

from analytics_platform.semantics.models import DashboardDefinition, ReportDefinition


@pytest.mark.django_db
def test_seed_contact_center_reporting_is_complete_and_idempotent(project):
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    call_command("seed_contact_center_reporting", project_id=str(project.id))

    assert ReportDefinition.objects.filter(
        project=project, product_key="contact_center"
    ).count() == 16
    dashboard = DashboardDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="pm_overview",
    )
    assert [section["key"] for section in dashboard.layout["sections"]] == [
        "product_health",
        "activation_retention",
        "power_adoption",
        "needs_attention",
    ]
    assert dashboard.layout["sections"][1]["reports"][:2] == [
        "account_activation_funnel",
        "weekly_user_retention",
    ]
    assert dashboard.layout["sections"][3]["reports"] == [
        "slipping_away_accounts",
        "account_usage_change",
        "seat_utilization",
    ]
