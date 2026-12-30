"""Tier 2: Contact Center pm_overview on full mock HTTP ingest.

See docs/research/stress-test-program.md.
"""

from datetime import UTC, datetime

import pytest
from asgiref.sync import sync_to_async
from django.urls import reverse
from mcp.client import Client
from rest_framework.test import APIClient

from analytics_platform.events.models import Event
from analytics_platform.mcp_adapter.server import create_server

DASHBOARD_KEY = "pm_overview"
PRODUCT_KEY = "contact_center"
PERIOD_START = datetime(2026, 7, 5, tzinfo=UTC)
PERIOD_END = datetime(2026, 9, 15, tzinfo=UTC)

DASHBOARD_PARAMS = {
    "product_key": PRODUCT_KEY,
    "start": PERIOD_START.isoformat().replace("+00:00", "Z"),
    "end": PERIOD_END.isoformat().replace("+00:00", "Z"),
}

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def staff_dashboard_client(project, django_user_model):
    client = APIClient()
    client.force_authenticate(
        django_user_model.objects.create_user(
            username="cc-mock-validation",
            password="unused",
            is_staff=True,
        )
    )

    def get(dashboard_key=DASHBOARD_KEY, **params):
        endpoint = reverse(
            "dashboard-results",
            kwargs={"project_id": project.pk, "dashboard_key": dashboard_key},
        )
        response = client.get(endpoint, {**DASHBOARD_PARAMS, **params})
        assert response.status_code == 200, response.data
        return response

    return get


def _report_data(payload, report_key):
    for section in payload["sections"]:
        for item in section["reports"]:
            if item["report"]["key"] == report_key:
                return item["data"]
    raise AssertionError(f"report {report_key!r} not found in dashboard payload")


def _contact_center_call_events(project):
    return Event.objects.filter(
        project=project,
        event="call_initiated",
        timestamp__gte=PERIOD_START,
        timestamp__lt=PERIOD_END,
        properties__product=PRODUCT_KEY,
    )


def oracle_total_calls(project):
    return _contact_center_call_events(project).count()


def oracle_active_accounts(project):
    return (
        _contact_center_call_events(project)
        .exclude(groups__account=None)
        .values_list("groups__account", flat=True)
        .distinct()
        .count()
    )


@pytest.mark.anyio
async def test_pm_overview_full_mock_ingest_http_mcp_and_kpi_oracle(
    project, contact_center_pm_seeded, staff_dashboard_client
):
    http_payload = await sync_to_async(lambda: staff_dashboard_client().json())()

    async with Client(create_server(project.pk)) as client:
        result = await client.call_tool(
            "run_semantic_dashboard",
            {**DASHBOARD_PARAMS, "dashboard_key": DASHBOARD_KEY},
        )
    assert not result.is_error, result.content
    mcp_payload = result.structured_content
    assert http_payload == mcp_payload

    total_calls = _report_data(http_payload, "total_calls")
    active_accounts = _report_data(http_payload, "active_accounts")
    expected_total = await sync_to_async(oracle_total_calls)(project)
    expected_accounts = await sync_to_async(oracle_active_accounts)(project)

    assert total_calls["value"] == expected_total, (
        f"total_calls KPI: dashboard={total_calls['value']} oracle={expected_total}"
    )
    assert active_accounts["value"] == expected_accounts, (
        f"active_accounts KPI: dashboard={active_accounts['value']} oracle={expected_accounts}"
    )
    assert expected_total > 0
    assert expected_accounts > 0