"""Tier 4: low-cadence enterprise B2B. See docs/research/stress-test-low-cadence-b2b.md."""

from collections import defaultdict
from datetime import UTC, datetime

import pytest
from asgiref.sync import sync_to_async
from django.urls import reverse
from mcp.client import Client
from rest_framework.test import APIClient

from analytics_platform.events.models import Event
from analytics_platform.ingestion.credentials import create_credential
from analytics_platform.ingestion.service import ingest_event
from analytics_platform.mcp_adapter.server import create_server
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    FeatureDefinition,
    ReportDefinition,
)
from scripts.low_cadence_b2b_dataset import (
    PERIOD_END,
    PERIOD_START,
    PRODUCT,
    SCENARIOS,
    build_events,
)

DASHBOARD_KEY = "executive_overview"
DASHBOARD_PARAMS = {
    "product_key": PRODUCT,
    "start": PERIOD_START.isoformat().replace("+00:00", "Z"),
    "end": PERIOD_END.isoformat().replace("+00:00", "Z"),
}

pytestmark = pytest.mark.django_db(transaction=True)


def configure_semantics(project):
    scope = {"project": project, "product_key": PRODUCT, "status": "published"}

    def equals(path, value):
        return {"path": path, "operator": "equals", "value": value}

    behaviors = {
        "contract_signed": equals("event", "contract_signed"),
        "user_login": equals("event", "user_login"),
        "bulk_export": equals("event", "bulk_export"),
    }
    for key, condition in behaviors.items():
        BehaviorDefinition.objects.create(**scope, key=key, name=key, condition=condition)

    AudienceDefinition.objects.create(
        **scope,
        key="paying_accounts",
        name="Active paying accounts",
        object_type="account",
        condition=equals("group.status", "active"),
    )
    export_behavior = BehaviorDefinition.objects.get(project=project, key="bulk_export")
    FeatureDefinition.objects.create(
        **scope,
        key="bulk_export",
        name="Bulk export",
        behavior=export_behavior,
    )

    login = {"behavior_key": "user_login"}
    group = {"group_type": "account", "audience_key": "paying_accounts"}
    reports = {
        "active_accounts": (
            "trend",
            {
                **login,
                "metric": "distinct_group_count",
                "group_type": "account",
                "interval": "month",
            },
        ),
        "contract_retention": (
            "retention",
            {
                "behavior_key": "contract_signed",
                "return_behavior_key": "user_login",
                "entity_kind": "group",
                "group_type": "account",
                "cohort_mode": "first_seen",
                "interval": "month",
            },
        ),
        "export_adoption": (
            "feature_adoption",
            {**group, "feature_key": "bulk_export"},
        ),
    }
    for key, (report_type, configuration) in reports.items():
        ReportDefinition.objects.create(
            **scope,
            key=key,
            name=key,
            report_type=report_type,
            configuration=configuration,
        )
    DashboardDefinition.objects.create(
        **scope,
        key=DASHBOARD_KEY,
        name="Executive overview",
        layout={
            "sections": [
                {
                    "key": "overview",
                    "title": "Overview",
                    "reports": list(reports),
                }
            ]
        },
    )


@pytest.fixture
def ingested_low_cadence_dataset(project):
    credential, _ = create_credential(project, name="low-cadence-a4")
    for envelope in build_events():
        result, status = ingest_event(credential, envelope, request_id="a4-stress")
        assert status == 201, result
    configure_semantics(project)
    return build_events()


@pytest.fixture
def staff_dashboard_client(project, django_user_model):
    client = APIClient()
    client.force_authenticate(
        django_user_model.objects.create_user(
            username="a4-validation",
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
    raise AssertionError(f"report {report_key!r} not found")


def _login_events(project):
    return Event.objects.filter(
        project=project,
        event="user_login",
        timestamp__gte=PERIOD_START,
        timestamp__lt=PERIOD_END,
        properties__product=PRODUCT,
    )


def _period_label(value: datetime) -> str:
    month = _month_start(value)
    return month.isoformat().replace("+00:00", "Z")


def _month_start(value: datetime) -> datetime:
    normalized = value.astimezone(UTC)
    return datetime(normalized.year, normalized.month, 1, tzinfo=UTC)


def _next_month(start: datetime) -> datetime:
    year = start.year + (1 if start.month == 12 else 0)
    month = 1 if start.month == 12 else start.month + 1
    return datetime(year, month, 1, tzinfo=UTC)


def oracle_active_accounts_by_month(project):
    counts: dict[datetime, set[str]] = defaultdict(set)
    for event in _login_events(project):
        account = (event.groups or {}).get("account")
        if account:
            counts[_month_start(event.timestamp)].add(account)
    months = []
    cursor = _month_start(PERIOD_START)
    while cursor < PERIOD_END:
        months.append((cursor, len(counts.get(cursor, set()))))
        cursor = _next_month(cursor)
    return {_period_label(start): value for start, value in months}


def oracle_export_adoption(project):
    active_accounts = {
        scenario.key for scenario in SCENARIOS if scenario.status == "active"
    }
    exporters = {
        event.groups["account"]
        for event in Event.objects.filter(
            project=project,
            event="bulk_export",
            timestamp__gte=PERIOD_START,
            timestamp__lt=PERIOD_END,
            properties__product=PRODUCT,
        )
    }
    adopters = active_accounts & exporters
    return len(adopters), len(active_accounts)


def oracle_retention_aggregate(project, retention_data):
    login_days_by_account: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for event in _login_events(project):
        account = (event.groups or {}).get("account")
        if account:
            when = event.timestamp.astimezone(UTC)
            login_days_by_account[account].add((when.year, when.month))

    entrants = [
        scenario
        for scenario in SCENARIOS
        if PERIOD_START <= scenario.contract_at < PERIOD_END
    ]
    weighted: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    for cohort in retention_data["cohorts"]["items"]:
        cohort_start = datetime.fromisoformat(cohort["cohort_start"].replace("Z", "+00:00"))
        cohort_month = (cohort_start.year, cohort_start.month)
        members = {
            scenario.key
            for scenario in entrants
            if (scenario.contract_at.year, scenario.contract_at.month) == cohort_month
        }
        assert cohort["cohort_size"] == len(members)
        for cell in cohort["periods"]:
            offset = cell["offset"]
            target_year, target_month = cohort_month
            for _ in range(offset):
                target_month += 1
                if target_month > 12:
                    target_month = 1
                    target_year += 1
            retained = sum(
                (target_year, target_month) in login_days_by_account.get(account, set())
                for account in members
            )
            assert cell["retained_entities"] == retained
            weighted[offset][0] += retained
            weighted[offset][1] += len(members)

    expected = [
        {
            "offset": offset,
            "retained_entities": counts[0],
            "cohort_size": counts[1],
            "retention_rate": round(100 * counts[0] / counts[1], 2) if counts[1] else None,
        }
        for offset, counts in sorted(weighted.items())
    ]
    return expected


@pytest.mark.anyio
async def test_low_cadence_b2b_dashboard_http_mcp_and_metric_oracles(
    project, ingested_low_cadence_dataset, staff_dashboard_client
):
    _ = ingested_low_cadence_dataset
    http_payload = await sync_to_async(lambda: staff_dashboard_client().json())()

    async with Client(create_server(project.pk)) as client:
        result = await client.call_tool(
            "run_semantic_dashboard",
            {**DASHBOARD_PARAMS, "dashboard_key": DASHBOARD_KEY},
        )
    assert not result.is_error, result.content
    assert http_payload == result.structured_content

    active = _report_data(http_payload, "active_accounts")
    expected_months = await sync_to_async(oracle_active_accounts_by_month)(project)
    for row in active["rows"]:
        assert row["value"] == expected_months[row["period_start"]]

    adoption = _report_data(http_payload, "export_adoption")
    numerator, denominator = await sync_to_async(oracle_export_adoption)(project)
    assert adoption["numerator"] == numerator
    assert adoption["denominator"] == denominator
    assert adoption["adoption_rate"] == round(100 * numerator / denominator, 2)

    retention = _report_data(http_payload, "contract_retention")
    expected_aggregate = await sync_to_async(oracle_retention_aggregate)(project, retention)
    assert retention["aggregate"] == expected_aggregate