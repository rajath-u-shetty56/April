"""Results must not change meaning because of filters, extra metrics, or tied timestamps."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from analytics_platform.analytics.contracts import TimeRange
from analytics_platform.analytics.group_queries import analyze_group_state, compare_group_activity
from analytics_platform.analytics.query import query_events
from analytics_platform.event_catalog.models import EventDefinition, EventPropertyDefinition
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.group_analytics.services import identify_group

pytestmark = pytest.mark.django_db

BASELINE = TimeRange.create(datetime(2025, 12, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC))
CURRENT = TimeRange.create(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC))


def _event(project, name, timestamp, *, account="acme", **properties):
    EventDefinition.objects.get_or_create(project=project, product_key="crm", name=name)
    return Event.objects.create(
        project=project,
        uuid=uuid4(),
        event=name,
        distinct_id="user:1",
        timestamp=timestamp,
        groups={"account": account},
        properties={"product": "crm", **properties},
    )


def _changes(project, match):
    result = compare_group_activity(
        project,
        group_type="account",
        period=CURRENT,
        comparison_period=BASELINE,
        state_basis="current",
        activity_rules=[
            {"label": "opened", "event": "opened", "product": "crm"},
            {"label": "closed", "event": "closed", "product": "crm"},
        ],
        match=match,
    )
    return {row["group_key"]: row for row in result["comparison"]["changes"]["items"]}


def test_match_all_comparison_keeps_real_counts_for_a_partly_matching_window(project):
    for _ in range(3):
        _event(project, "opened", datetime(2025, 12, 10, tzinfo=UTC))
        _event(project, "opened", datetime(2026, 1, 10, tzinfo=UTC))
    _event(project, "closed", datetime(2026, 1, 11, tzinfo=UTC))
    # Never meets both rules in either window, so it stays out of the comparison.
    _event(project, "opened", datetime(2026, 1, 10, tzinfo=UTC), account="bravo")

    changes = _changes(project, "all")

    assert set(changes) == {"acme"}
    assert changes["acme"]["baseline"]["opened.events"] == 3
    assert changes["acme"]["delta"]["opened.events"] == 0
    assert changes["acme"]["baseline"]["closed.events"] == 0
    assert changes["acme"]["delta"]["closed.events"] == 1


def _amount_aggregation():
    return {
        "kind": "sum_property",
        "label": "amount",
        "event": "purchased",
        "product": "crm",
        "property_name": "amount",
    }


def _seed_purchases(project):
    for amount in (5, 10):
        _event(project, "purchased", datetime(2026, 1, 5, tzinfo=UTC), amount=amount)
    for _ in range(3):
        _event(project, "viewed", datetime(2026, 1, 6, tzinfo=UTC))
    EventPropertyDefinition.objects.create(
        event_definition=EventDefinition.objects.get(name="purchased"),
        property_name="amount",
        observed_non_null_types=["number"],
    )


def test_property_aggregation_does_not_change_other_aggregations(project):
    _seed_purchases(project)

    result = query_events(
        project,
        period=CURRENT,
        aggregations=[{"kind": "event_count", "label": "events"}, _amount_aggregation()],
    ).to_dict()

    assert result["rows"]["items"] == [{"events": 5, "amount": 15.0}]
    (coverage,) = result["property_coverage"]["current"]["items"]
    assert (coverage["event"], coverage["matched_count"]) == ("purchased", 2)


def test_property_filter_still_selects_only_its_event(project):
    _seed_purchases(project)

    result = query_events(
        project,
        period=CURRENT,
        filters=[
            {
                "field": "property",
                "event": "purchased",
                "product": "crm",
                "property_name": "amount",
                "operator": "gt",
                "value": 5,
            }
        ],
        aggregations=[{"kind": "event_count", "label": "events"}, _amount_aggregation()],
    ).to_dict()

    assert result["rows"]["items"] == [{"events": 1, "amount": 10.0}]


def test_tied_identifications_give_the_same_current_and_historical_state(project):
    occurred_at = datetime(2026, 1, 5, tzinfo=UTC)
    # The later arrival has the lower UUID, so ordering by UUID alone would pick the wrong one.
    for arrival, (uuid, plan) in enumerate(
        [
            ("ffffffff-ffff-4fff-8fff-ffffffffffff", "trial"),
            ("00000000-0000-4000-8000-000000000000", "paid"),
        ]
    ):
        Event.objects.create(
            project=project,
            uuid=UUID(uuid),
            event="$groupidentify",
            distinct_id="system",
            timestamp=occurred_at,
            received_at=occurred_at + timedelta(seconds=arrival),
            groups={},
            properties={
                "$group_type": "account",
                "$group_key": "acme",
                "$group_set": {"plan": plan},
            },
        )
        identify_group(
            project=project,
            group_type="account",
            group_key="acme",
            properties={"plan": plan},
            occurred_at=occurred_at,
        )
    from analytics_platform.group_analytics.models import GroupPropertyDefinition

    GroupPropertyDefinition.objects.create(
        project=project,
        group_type="account",
        property_name="plan",
        observed_non_null_types=["string"],
    )

    historical = analyze_group_state(
        project, group_type="account", state_basis="period_end", period=CURRENT
    )

    assert GroupProfile.objects.get(project=project).properties == {"plan": "paid"}
    assert historical["groups"]["items"][0]["properties"] == {"plan": "paid"}
