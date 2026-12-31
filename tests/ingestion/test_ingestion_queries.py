"""Ingestion query counts, row locks, and concurrent catalog updates."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from analytics_platform.event_catalog.models import EventDefinition, EventPropertyDefinition
from analytics_platform.event_catalog.services import touch_event_definition
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.ingestion.credentials import create_credential
from analytics_platform.ingestion.service import ingest_event

pytestmark = pytest.mark.django_db(transaction=True)


def _envelope(count, timestamp="2026-01-01T00:00:00Z"):
    return {
        "uuid": str(uuid4()),
        "event": "opened",
        "distinct_id": "user:1",
        "timestamp": timestamp,
        "groups": {"account": "acme"},
        "properties": {"product": "crm", **{f"p{index}": index for index in range(count)}},
    }


def _queries(credential, envelope):
    with CaptureQueriesContext(connection) as captured:
        _, status = ingest_event(credential, envelope, request_id="test")
    assert status == 201
    return [query["sql"] for query in captured]


@pytest.fixture
def credential(project):
    return create_credential(project, name="producer")[0]


@pytest.mark.parametrize("timestamp", ["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"])
def test_known_properties_add_no_queries(credential, timestamp):
    counts = []
    for size in (1, 25):
        ingest_event(credential, _envelope(size), request_id="test")
        counts.append(len(_queries(credential, _envelope(size, timestamp))))
        EventDefinition.objects.all().delete()
        GroupProfile.objects.all().delete()

    assert counts[0] == counts[1]


def test_an_event_that_teaches_nothing_new_takes_no_row_locks(credential):
    ingest_event(credential, _envelope(5), request_id="test")

    locks = ("FOR UPDATE", "FOR NO KEY UPDATE")
    queries = _queries(credential, _envelope(5))
    assert not [sql for sql in queries if any(lock in sql for lock in locks)]


def test_a_definition_update_does_not_block_new_properties(credential, project):
    """Blocking here deadlocks writers that already hold property rows."""
    ingest_event(credential, _envelope(1), request_id="test")

    def ingest_new_property():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '2s'")
            return ingest_event(credential, _envelope(2), request_id="test")[1]
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as executor, transaction.atomic():
        touch_event_definition(
            project=project,
            product_key="crm",
            name="opened",
            occurred_at=datetime(2026, 1, 2, tzinfo=UTC),
        )
        assert executor.submit(ingest_new_property).result(timeout=10) == 201


def test_catalog_observations_still_merge(credential):
    ingest_event(credential, _envelope(1), request_id="test")
    later = _envelope(1, "2026-01-03T00:00:00Z")
    later["properties"]["p0"] = "text"
    ingest_event(credential, later, request_id="test")
    earlier = _envelope(1, "2025-12-01T00:00:00Z")
    earlier["properties"]["p0"] = None
    ingest_event(credential, earlier, request_id="test")

    definition = EventPropertyDefinition.objects.get(property_name="p0")
    assert definition.observed_non_null_types == ["number", "string"]
    assert definition.nullable is True
    assert definition.first_seen_at.isoformat() == "2025-12-01T00:00:00+00:00"
    assert definition.last_seen_at.isoformat() == "2026-01-03T00:00:00+00:00"
