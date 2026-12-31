"""Dashboard filters, group metadata, and account pages for arbitrary groups."""

from datetime import UTC, datetime
from urllib.parse import quote
from uuid import uuid4

import pytest

from analytics_platform.analytics.contracts import TimeRange
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile, GroupPropertyDefinition
from analytics_platform.semantics import views
from analytics_platform.semantics.account_health import execute_account_health
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    ReportDefinition,
)
from analytics_platform.semantics.reporting import execute_dashboard

pytestmark = pytest.mark.django_db

PRODUCT = "crm"
PERIOD = TimeRange.create(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC))
QUERY = {"start": "2026-01-01T00:00:00Z", "end": "2026-02-01T00:00:00Z"}


def _event(project, name, timestamp, groups, properties=None):
    return Event.objects.create(
        project=project,
        uuid=uuid4(),
        event=name,
        distinct_id="user:1",
        timestamp=timestamp,
        groups=groups,
        properties=properties or {"product": PRODUCT},
    )


def _identify(project, timestamp, properties):
    _event(
        project,
        "$groupidentify",
        timestamp,
        {},
        {"$group_type": "account", "$group_key": "acme", "$group_set": properties},
    )


def _report(project, key, report_type, configuration):
    ReportDefinition.objects.create(
        project=project,
        product_key=PRODUCT,
        key=key,
        name=key,
        status="published",
        report_type=report_type,
        configuration=configuration,
    )


def _behaviors(project, *names):
    for name in names:
        BehaviorDefinition.objects.create(
            project=project,
            product_key=PRODUCT,
            key=name,
            name=name,
            status="published",
            condition={"path": "event", "operator": "equals", "value": name},
        )


def _dashboard(project, reports, **layout):
    DashboardDefinition.objects.create(
        project=project,
        product_key=PRODUCT,
        key="home",
        name="Home",
        status="published",
        layout={"sections": [{"key": "main", "title": "Main", "reports": reports}], **layout},
    )


def _run(project, **filters):
    result = execute_dashboard(
        project, product_key=PRODUCT, dashboard_key="home", period=PERIOD, profile_filters=filters
    )
    return result, [report["data"] for report in result["sections"][0]["reports"]]


@pytest.fixture(params=["visible", "hidden"])
def filtered_funnel(project, request):
    """An account that was on trial at the period start and has since upgraded."""
    _identify(project, datetime(2025, 12, 1, tzinfo=UTC), {"plan": "trial", "region": "eu"})
    _identify(project, datetime(2026, 1, 20, tzinfo=UTC), {"plan": "paid"})
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="acme",
        properties={"plan": "paid", "region": "eu"},
    )
    for name, status in (("plan", "visible"), ("region", request.param)):
        GroupPropertyDefinition.objects.create(
            project=project,
            group_type="account",
            property_name=name,
            status=status,
            observed_non_null_types=["string"],
        )
    _behaviors(project, "started", "finished")
    _event(project, "started", datetime(2026, 1, 5, tzinfo=UTC), {"account": "acme"})
    _event(project, "finished", datetime(2026, 1, 6, tzinfo=UTC), {"account": "acme"})
    _report(
        project,
        "flow",
        "funnel",
        {
            "group_type": "account",
            "correlation": {"kind": "group_key", "group_type": "account"},
            "state_basis": "period_start",
            "group_filters": [{"property_name": "plan", "operator": "eq", "value": "trial"}],
            "steps": [{"behavior_key": "started"}, {"behavior_key": "finished"}],
        },
    )
    _report(project, "starts", "kpi", {"behavior_key": "started"})
    _dashboard(project, ["flow", "starts"], group_type="account", filter_properties=["region"])


def test_dashboard_filter_does_not_change_the_funnels_own_state_basis(project, filtered_funnel):
    _, (unfiltered, _) = _run(project)
    result, (matching, starts) = _run(project, region="eu")
    _, (excluded, _) = _run(project, region="us")

    assert "error" not in result["sections"][0]["reports"][0]
    assert unfiltered["completed_cohort_count"] == matching["completed_cohort_count"] == 1
    assert matching["state_basis"] == "period_start"
    assert matching["dashboard_filter_state_basis"] == "current_group_profile"
    assert "dashboard_filter_state_basis" not in unfiltered
    assert excluded["started_cohort_count"] == 0
    assert starts["value"] == 1


def test_filtered_kpi_reports_the_same_evidence_as_an_unfiltered_kpi(project, filtered_funnel):
    _, (_, unfiltered) = _run(project)
    _, (_, matching) = _run(project, region="eu")
    _, (_, excluded) = _run(project, region="us")

    assert matching["basis"] == {**unfiltered["basis"], "filtered": True}
    assert excluded["basis"]["event_count"] == 0


def test_dashboard_group_metadata_is_limited_to_groups_in_the_results(project):
    GroupProfile.objects.bulk_create(
        GroupProfile(
            project=project,
            group_type="account",
            group_key=f"account-{index}",
            properties={"name": f"Account {index}"},
        )
        for index in range(20)
    )
    _behaviors(project, "opened")
    _event(project, "opened", datetime(2026, 1, 5, tzinfo=UTC), {"account": "account-3"})
    _report(
        project, "ranking", "ranking", {"behavior_key": "opened", "group_type": "account"}
    )
    _dashboard(project, ["ranking"], group_type="account", group_display_property="name")

    result, _ = _run(project)

    assert result["groups"] == {"account-3": {"display_name": "Account 3", "properties": {}}}


def _seed_account_health(project, *, group_type="account", group_key="acme"):
    _behaviors(project, "opened")
    AudienceDefinition.objects.create(
        project=project,
        product_key=PRODUCT,
        key="customers",
        name="Customers",
        status="published",
        object_type=group_type,
        condition={"path": "group.plan", "operator": "exists"},
    )
    GroupProfile.objects.create(
        project=project, group_type=group_type, group_key=group_key, properties={"plan": "paid"}
    )
    _event(project, "opened", datetime(2026, 1, 10, tzinfo=UTC), {group_type: group_key})
    audience = {"audience_key": "customers", "group_type": group_type}
    base = {"behavior_key": "opened", **audience}
    _report(project, "change", "period_comparison", base)
    _report(
        project, "tiers", "engagement", {**base, "active_min_events": 1, "power_min_events": 5}
    )
    _report(project, "slipping", "slipping_away", {**base, "inactivity_days": 7})
    milestone = {"label": "Opened", "behavior_key": "opened"}
    _report(
        project,
        "activation",
        "activation",
        {**audience, "milestones": [{"key": "a", **milestone}, {"key": "b", **milestone}]},
    )
    _dashboard(
        project,
        ["change"],
        account_health={
            "group_type": group_type,
            "primary_behavior_key": "opened",
            "comparison_report_key": "change",
            "engagement_report_key": "tiers",
            "slipping_report_key": "slipping",
            "activation_report_key": "activation",
        },
    )


def test_account_health_supports_group_types_that_look_like_lookups(project):
    _seed_account_health(project, group_type="parent__org")

    health = execute_account_health(
        project, product_key=PRODUCT, dashboard_key="home", group_key="acme", period=PERIOD
    )

    assert [item["event"] for item in health["recent_activity"]] == ["opened"]


@pytest.fixture
def staff_client(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("staff", is_staff=True))
    return client


def _account_page(client, project, group_key):
    return client.get(
        f"/demo/projects/{project.pk}/products/{PRODUCT}/dashboards/home/accounts/"
        f"{quote(group_key, safe='')}/",
        QUERY,
    )


@pytest.mark.parametrize("group_key", ["acme/west", "acme/", "acme:west.example"])
def test_account_page_opens_for_any_ingestible_group_key(project, staff_client, group_key):
    _seed_account_health(project, group_key=group_key)

    response = _account_page(staff_client, project, group_key)

    assert response.status_code == 200
    assert response.context["health"]["account"]["group_key"] == group_key


def test_account_page_separates_missing_accounts_from_broken_configuration(project, staff_client):
    _seed_account_health(project)

    assert _account_page(staff_client, project, "unknown").status_code == 404

    BehaviorDefinition.objects.update(status="archived")
    broken = _account_page(staff_client, project, "acme")
    assert broken.status_code == 400
    assert b"published behavior was not found" in broken.content


def test_dashboard_page_filter_options_are_bounded_and_text_only(
    project, staff_client, monkeypatch
):
    monkeypatch.setattr(views, "MAX_FILTER_OPTIONS", 2)
    for index, plan in enumerate(["b", "a", "a", "c", 7, None, ""]):
        GroupProfile.objects.create(
            project=project,
            group_type="account",
            group_key=f"account-{index}",
            properties={"plan": plan},
        )
    _behaviors(project, "opened")
    _report(project, "opens", "kpi", {"behavior_key": "opened"})
    _dashboard(project, ["opens"], group_type="account", filter_properties=["plan"])

    response = staff_client.get(
        f"/demo/projects/{project.pk}/products/{PRODUCT}/dashboards/home/"
    )

    assert response.context["dashboard_bootstrap"]["filterOptions"] == [
        {"property": "plan", "label": "Plan", "values": ["a", "b"]}
    ]
