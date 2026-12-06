import pytest
from django.core.management import call_command

from analytics_platform.semantics.models import DashboardDefinition, ReportDefinition


@pytest.mark.django_db
def test_seed_contact_center_reporting_is_complete_and_idempotent(project):
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    call_command("seed_contact_center_reporting", project_id=str(project.id))

    assert ReportDefinition.objects.filter(
        project=project, product_key="contact_center"
    ).count() == 22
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
    assert dashboard.layout["sections"][1]["reports"] == [
        "account_activation",
        "call_connection_funnel",
        "weekly_account_retention",
    ]
    assert dashboard.layout["sections"][3]["reports"] == [
        "slipping_away_accounts",
        "account_usage_change",
    ]
    assert dashboard.layout["sections"][2]["reports"] == [
        "account_engagement",
        "weekly_power_accounts",
        "weekly_power_agents",
        "supervisor_feature_audit",
    ]
    assert dashboard.layout["group_display_property"] == "account_name"
    assert dashboard.layout["group_detail_properties"] == [
        "contact_center_plan",
        "contact_center_status",
        "segment",
    ]
    assert dashboard.layout["sections"][0]["reports"] == [
        "total_calls",
        "active_accounts",
        "active_agents",
        "call_volume_trend",
        "top_accounts",
        "weekly_new_accounts",
        "weekly_new_agents",
    ]
    assert "seat_report_key" not in dashboard.layout["account_health"]
    names = dict(
        ReportDefinition.objects.filter(
            project=project,
            product_key="contact_center",
        ).values_list("key", "name")
    )
    assert names["total_calls"] == "Calls initiated"
    assert names["active_accounts"] == "Accounts with call activity"
    assert names["active_agents"] == "Agents who initiated calls"
    assert names["call_volume_trend"] == "Weekly calls initiated"
    assert names["weekly_account_retention"] == "Weekly account repeat usage"
    assert names["seat_utilization"] == "Licensed-agent usage"
    assert names["account_activation_funnel"] == "Contact Center capability progression"
    assert names["account_activation"] == "Account activation checklist"
    assert names["supervisor_feature_audit"] == "Supervisor feature adoption summary"
    assert dashboard.layout["sections"][1]["title"] == "Progression and repeat usage"
