from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import connection
from rest_framework.test import APIClient

from analytics_platform.event_catalog.models import EventDefinition
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics import views
from analytics_platform.semantics.models import (
    BehaviorDefinition,
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def staff_user(db, django_user_model):
    return django_user_model.objects.create_user(
        username="report-admin",
        password="test-password",
        is_staff=True,
    )


def _seed_dashboard(project):
    BehaviorDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="call_started",
        name="Call started",
        status=SemanticDefinitionStatus.PUBLISHED,
        condition={
            "all": [
                {"path": "event", "operator": "equals", "value": "call_initiated"},
                {
                    "path": "properties.product",
                    "operator": "equals",
                    "value": "contact_center",
                },
            ]
        },
    )
    ReportDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="total_calls",
        name="Total calls",
        status=SemanticDefinitionStatus.PUBLISHED,
        report_type=ReportType.KPI,
        configuration={"behavior_key": "call_started"},
    )
    DashboardDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="pm_overview",
        name="Contact Center overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "sections": [
                {"key": "overview", "title": "Overview", "reports": ["total_calls"]}
            ]
        },
    )
    EventDefinition.objects.create(
        project=project,
        product_key="contact_center",
        name="call_initiated",
    )
    Event.objects.create(
        project=project,
        uuid=uuid4(),
        event="call_initiated",
        distinct_id="agent:1",
        timestamp=datetime(2026, 1, 10, tzinfo=UTC),
        groups={"account": "acme"},
        properties={"product": "contact_center"},
    )


def test_staff_can_execute_a_published_dashboard(api_client, staff_user, project):
    _seed_dashboard(project)
    api_client.force_authenticate(staff_user)

    response = api_client.get(
        f"/api/v1/projects/{project.id}/dashboards/pm_overview/results/",
        {
            "product_key": "contact_center",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-02-01T00:00:00Z",
        },
    )

    assert response.status_code == 200, response.data
    assert response.data["scope"] == {"project_id": str(project.id)}
    assert response.data["dashboard"]["key"] == "pm_overview"
    assert response.data["sections"][0]["reports"][0]["data"]["value"] == 1


def test_dashboard_results_require_staff_authentication(api_client, project):
    response = api_client.get(
        f"/api/v1/projects/{project.id}/dashboards/pm_overview/results/"
    )

    assert response.status_code == 401


def test_dashboard_results_reject_timestamps_without_timezone(
    api_client,
    staff_user,
    project,
):
    _seed_dashboard(project)
    api_client.force_authenticate(staff_user)

    response = api_client.get(
        f"/api/v1/projects/{project.id}/dashboards/pm_overview/results/",
        {
            "product_key": "contact_center",
            "start": "2026-01-01T00:00:00",
            "end": "2026-02-01T00:00:00Z",
        },
    )

    assert response.status_code == 400
    assert response.data == {"start": ["Timestamp must include a timezone offset."]}


def test_staff_can_open_dashboard_demo_page(api_client, staff_user, project):
    _seed_dashboard(project)
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/pm_overview/"
    )

    assert response.status_code == 200
    assert response.context["dashboard_name"] == "Contact Center overview"
    assert response.context["product_key"] == "contact_center"
    assert response.context["dashboard_bootstrap"]["accountUrlTemplate"] is None
    assert (
        response.context["api_url"]
        == f"/api/v1/projects/{project.id}/dashboards/pm_overview/results/"
    )


def test_dashboard_demo_accepts_an_initial_period_from_the_url(
    api_client,
    staff_user,
    project,
):
    _seed_dashboard(project)
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/pm_overview/",
        {
            "start": "2026-07-05T00:00:00Z",
            "end": "2026-09-15T00:00:00Z",
        },
    )

    assert response.status_code == 200
    assert response.context["dashboard_bootstrap"]["initialStart"] == (
        "2026-07-05T00:00:00Z"
    )
    assert response.context["dashboard_bootstrap"]["initialEnd"] == "2026-09-15T00:00:00Z"


def test_dashboard_demo_page_redirects_anonymous_users_to_login(api_client, project):
    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/pm_overview/"
    )

    assert response.status_code == 302
    assert response.url.startswith("/admin/login/")


def test_staff_can_open_seeded_account_health_page(api_client, staff_user, project):
    _seed_dashboard(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="acme",
        properties={
            "account_name": "Acme",
            "contact_center_status": "active",
            "contact_center_plan": "growth",
            "helpdesk_licensed_agents": 4,
        },
    )
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/"
        "pm_overview/accounts/acme/",
        {
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-02-01T00:00:00Z",
            "profile_filters": '{"contact_center_plan": "growth"}',
        },
    )

    assert response.status_code == 200
    assert parse_qs(urlsplit(response.context["dashboard_url"]).query)["profile_filters"] == [
        '{"contact_center_plan": "growth"}'
    ]
    assert response.context["health"]["account"]["group_key"] == "acme"
    assert b"Account health" in response.content
    assert b"Entitlement status" in response.content
    assert b"Usage tier" in response.content
    assert b"Later-window usage" in response.content
    assert b"Needs Attention" in response.content
    assert b"Users with core activity" in response.content
    assert b"Latest product events across all available dates." in response.content
    assert b"Usage health" in response.content
    assert b"Last core activity" in response.content
    assert b"Last observed Call initiated" not in response.content
    assert b"Weekly core activity" in response.content
    assert b"Weekly activity totals" not in response.content
    assert b"Licensed-agent usage" not in response.content
    assert b"Feature and capability usage" in response.content
    assert b'data-timestamp="2026-01-10T00:00:00Z"' in response.content
    assert b"Recent account activity" in response.content


def test_dashboard_uses_honest_labels_for_derived_reports(
    api_client,
    staff_user,
    project,
):
    _seed_dashboard(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/pm_overview/"
    )

    assert response.status_code == 200
    assert response.context["dashboard_bootstrap"]["accountUrlTemplate"].endswith(
        "/accounts/__group_key__/"
    )
    assert b'feature_audit: "adoption summary"' in response.content
    assert b'engagement: "usage tiers"' in response.content
    assert b'"repeat usage"' in response.content
    assert b"At a glance" in response.content
    assert b"distinct group count" not in response.content
    assert b"distinct id count" not in response.content
    assert b"renderSlippingAway" in response.content


def test_dashboard_template_uses_compact_desktop_layout(
    api_client,
    staff_user,
    project,
):
    _seed_dashboard(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/pm_overview/"
    )

    assert response.status_code == 200
    assert b'class="control-panel"' in response.content
    assert b'class="executive-grid"' in response.content
    assert b"ranked ${groupLabel} shown" in response.content
    assert b"hover for values" not in response.content


def test_account_health_page_supports_generic_group_keys_and_zero_values(
    api_client,
    staff_user,
    project,
):
    _seed_dashboard(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="acme:west.example",
        properties={
            "account_name": "Acme West",
            "contact_center_status": "active",
            "contact_center_plan": "basic",
            "helpdesk_licensed_agents": 4,
        },
    )
    api_client.force_login(staff_user)

    response = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/"
        "pm_overview/accounts/acme:west.example/",
        {
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-02-01T00:00:00Z",
        },
    )

    assert response.status_code == 200
    assert b"Licensed-agent usage" not in response.content
    assert b"No activity" in response.content


def _slow_query(*args, **kwargs):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_sleep(5)")


@pytest.mark.skipif(connection.vendor != "postgresql", reason="PostgreSQL statement timeout")
def test_reporting_endpoints_return_400_when_a_query_times_out(
    api_client, staff_user, project, settings, monkeypatch
):
    _seed_dashboard(project)
    settings.ANALYTICS_QUERY_TIMEOUT_MS = 50
    monkeypatch.setattr(views, "execute_dashboard", _slow_query)
    monkeypatch.setattr(views, "execute_account_health", _slow_query)
    period = {"start": "2026-01-01T00:00:00Z", "end": "2026-02-01T00:00:00Z"}
    api_client.force_login(staff_user)

    page = api_client.get(
        f"/demo/projects/{project.id}/products/contact_center/dashboards/"
        "pm_overview/accounts/acme/",
        period,
    )
    api_client.force_authenticate(staff_user)
    results = api_client.get(
        f"/api/v1/projects/{project.id}/dashboards/pm_overview/results/",
        {"product_key": "contact_center", **period},
    )

    assert page.status_code == 400
    assert b"time limit" in page.content
    assert results.status_code == 400
    assert "time limit" in results.data["error"]
