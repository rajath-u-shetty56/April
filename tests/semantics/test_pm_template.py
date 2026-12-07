import json
from datetime import UTC, datetime
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from analytics_platform.analytics.contracts import TimeRange
from analytics_platform.events.models import Event
from analytics_platform.semantics.models import DashboardDefinition, ReportDefinition
from analytics_platform.semantics.reporting import execute_dashboard

pytestmark = pytest.mark.django_db


def apply_template(project, tmp_path, config, *, apply=False):
    source = tmp_path / "pm.json"
    source.write_text(json.dumps(config), encoding="utf-8")
    stdout = StringIO()
    call_command(
        "configure_pm_dashboard",
        project_id=str(project.pk),
        config=str(source),
        apply=apply,
        stdout=stdout,
    )
    return json.loads(stdout.getvalue())


def test_pm_template_previews_publishes_and_preserves_existing_reports(project, tmp_path):
    call_command("seed_contact_center_reporting", project_id=str(project.pk))
    config = {
        "product_key": "contact_center",
        "dashboard_key": "shared_pm",
        "activity_behavior_key": "call_started",
        "group_type": "account",
        "audience_key": "active_contact_center_accounts",
        "feature_keys": ["callback"],
        "inactivity_days": 7,
        "filter_properties": ["contact_center_plan"],
    }
    preview = apply_template(project, tmp_path, config)
    assert preview["published"] is False
    assert set(preview["omitted"]) == {"activation"}
    assert [item["key"] for item in preview["dashboard"]["layout"]["sections"]] == [
        "activity",
        "retention",
        "features",
        "attention",
    ]
    assert DashboardDefinition.objects.filter(project=project).count() == 1
    assert ReportDefinition.objects.filter(project=project).count() == 22

    published = apply_template(project, tmp_path, config, apply=True)
    assert published["published"] is True
    assert published["reports"] == preview["reports"]
    apply_template(project, tmp_path, config, apply=True)
    assert DashboardDefinition.objects.filter(project=project).count() == 2
    assert ReportDefinition.objects.filter(project=project).count() == 22 + len(preview["reports"])
    assert DashboardDefinition.objects.get(project=project, key="shared_pm").layout[
        "filter_properties"
    ] == ["contact_center_plan"]

    for actor in ("first", "second"):
        Event.objects.create(
            project=project,
            uuid=uuid4(),
            event="call_initiated",
            distinct_id=actor,
            timestamp=datetime(2026, 1, 6, tzinfo=UTC),
            groups={"account": "sample"},
            properties={"product": "contact_center"},
        )
    result = execute_dashboard(
        project,
        product_key="contact_center",
        dashboard_key="shared_pm",
        period=TimeRange.create(
            datetime(2026, 1, 5, tzinfo=UTC), datetime(2026, 1, 12, tzinfo=UTC)
        ),
    )
    data = {
        report["report"]["key"]: report["data"]
        for section in result["sections"]
        for report in section["reports"]
    }
    assert data["shared_pm_active_users"]["rows"][0]["value"] == 2
    assert data["shared_pm_active_groups"]["rows"][0]["value"] == 1

    with pytest.raises(CommandError, match="different definition"):
        apply_template(project, tmp_path, {**config, "activity_interval": "day"}, apply=True)
    assert (
        ReportDefinition.objects.get(project=project, key="shared_pm_active_users").configuration[
            "interval"
        ]
        == "week"
    )
