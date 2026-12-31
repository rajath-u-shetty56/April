"""Results must not change meaning because of filters, extra metrics, nulls, or tied timestamps."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from analytics_platform.analytics.contracts import TimeRange
from analytics_platform.analytics.group_queries import (
    analyze_group_adoption,
    analyze_group_funnel,
    analyze_group_state,
    compare_group_activity,
    query_group_activity,
)
from analytics_platform.analytics.query import query_events
from analytics_platform.event_catalog.models import EventDefinition, EventPropertyDefinition
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile, GroupPropertyDefinition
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


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [("gt", 1, {"acme"}), ("gte", 5, {"acme"}), ("lt", 10, {"acme"}), ("lte", 5, {"acme"})],
)
def test_group_range_filters_skip_null_values(project, operator, value, expected):
    for key, seats in (("acme", 5), ("bravo", None)):
        GroupProfile.objects.create(
            project=project, group_type="account", group_key=key, properties={"seats": seats}
        )
    GroupPropertyDefinition.objects.create(
        project=project,
        group_type="account",
        property_name="seats",
        observed_non_null_types=["number"],
        nullable=True,
    )

    result = analyze_group_state(
        project,
        group_type="account",
        state_basis="current",
        group_filters=[{"property_name": "seats", "operator": operator, "value": value}],
    )

    assert {row["group_key"] for row in result["groups"]["items"]} == expected


@pytest.mark.parametrize(
    ("stored", "json_type", "value"), [(5, "number", 10), ("apple", "string", "banana")]
)
@pytest.mark.parametrize("operator", ["lt", "lte"])
def test_event_range_filters_skip_null_values(project, stored, json_type, value, operator):
    for amount in (stored, None):
        _event(project, "purchased", datetime(2026, 1, 5, tzinfo=UTC), amount=amount)
    EventPropertyDefinition.objects.create(
        event_definition=EventDefinition.objects.get(name="purchased"),
        property_name="amount",
        observed_non_null_types=[json_type],
        nullable=True,
    )

    result = query_events(
        project,
        period=CURRENT,
        filters=[
            {
                "field": "property",
                "event": "purchased",
                "product": "crm",
                "property_name": "amount",
                "operator": operator,
                "value": value,
            }
        ],
        aggregations=[{"kind": "event_count", "label": "events"}],
    ).to_dict()

    assert result["rows"]["items"] == [{"events": 1}]


TIED_AT = datetime(2026, 1, 5, tzinfo=UTC)
LOW_UUID = UUID("00000000-0000-4000-8000-000000000000")
HIGH_UUID = UUID("ffffffff-ffff-4fff-8fff-ffffffffffff")


def _tied_event(project, name, uuid, arrival, properties=None):
    if not name.startswith("$"):
        EventDefinition.objects.get_or_create(project=project, product_key="crm", name=name)
    return Event.objects.create(
        project=project,
        uuid=uuid,
        event=name,
        distinct_id="user:1",
        timestamp=TIED_AT,
        received_at=TIED_AT + timedelta(seconds=arrival),
        groups={"account": "acme"},
        properties=properties or {"product": "crm"},
    )


@pytest.mark.parametrize("uuids", [(LOW_UUID, HIGH_UUID), (HIGH_UUID, LOW_UUID)])
@pytest.mark.parametrize(("arrivals", "completed"), [((0, 1), 1), ((1, 0), 0)])
def test_tied_funnel_steps_follow_arrival_order(project, uuids, arrivals, completed):
    for name, uuid, arrival in zip(("opened", "closed"), uuids, arrivals, strict=True):
        _tied_event(project, name, uuid, arrival)

    result = analyze_group_funnel(
        project,
        group_type="account",
        period=CURRENT,
        steps=[
            {"label": "opened", "event": "opened", "product": "crm"},
            {"label": "closed", "event": "closed", "product": "crm"},
        ],
    )

    assert result["completed_cohort_count"] == completed


@pytest.mark.parametrize("uuids", [(LOW_UUID, HIGH_UUID), (HIGH_UUID, LOW_UUID)])
def test_tied_event_time_adoption_follows_arrival_order(project, uuids):
    _tied_event(
        project,
        "$groupidentify",
        uuids[0],
        0,
        {"$group_type": "account", "$group_key": "acme", "$group_set": {"plan": "paid"}},
    )
    _tied_event(project, "opened", uuids[1], 1)
    GroupPropertyDefinition.objects.create(
        project=project,
        group_type="account",
        property_name="plan",
        observed_non_null_types=["string"],
    )

    result = analyze_group_adoption(
        project,
        group_type="account",
        period=CURRENT,
        state_basis="event_time",
        eligibility_filters=[{"property_name": "plan", "operator": "eq", "value": "paid"}],
        activity_rule={"label": "opened", "event": "opened", "product": "crm"},
    )

    assert (result["numerator"], result["denominator"]) == (1, 1)


def _events_without_product(project):
    for name in ("opened", "closed"):
        EventDefinition.objects.create(project=project, product_key="", name=name)
        Event.objects.create(
            project=project,
            uuid=uuid4(),
            event=name,
            distinct_id="user:1",
            timestamp=TIED_AT,
            groups={"account": "acme"},
            properties={},
        )
    _event(project, "opened", TIED_AT, account="bravo")


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [("eq", "", 2), ("in", ["", "crm"], 3), ("eq", "crm", 1)],
)
def test_product_filter_selects_events_without_a_product(project, operator, value, expected):
    _events_without_product(project)

    result = query_events(
        project,
        period=CURRENT,
        filters=[{"field": "product", "operator": operator, "value": value}],
        aggregations=[{"kind": "event_count", "label": "events"}],
    ).to_dict()

    assert result["rows"]["items"] == [{"events": expected}]


def test_activity_rules_select_events_without_a_product(project):
    _events_without_product(project)

    result = query_group_activity(
        project,
        group_type="account",
        period=CURRENT,
        state_basis="current",
        activity_rules=[
            {"label": "opened", "event": "opened", "product": ""},
            {"label": "closed", "event": "closed", "product": ""},
        ],
        match="all",
    ).to_dict()

    assert [row["group_key"] for row in result["groups"]["items"]] == ["acme"]
