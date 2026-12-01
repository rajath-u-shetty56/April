from collections import Counter
from datetime import UTC, datetime, timedelta

from scripts.mock_analytics_dataset import (
    ANALYSIS_CUTOFF,
    DATASET_START,
    build_dataset,
)


def test_dataset_is_deterministic_and_includes_the_schema_evolution_period():
    first = build_dataset()
    second = build_dataset()

    assert first == second
    assert 11_000 <= len(first.behavioral_events) <= 11_500
    assert len(first.profile_events) == 36
    timestamps = [event["timestamp"] for event in first.behavioral_events]
    assert min(timestamps) == "2026-07-06T08:03:00Z"
    assert max(timestamps) == "2026-09-19T10:16:00Z"


def test_behavioral_events_follow_product_and_account_identity_conventions():
    dataset = build_dataset()

    expected_user_store = {
        "helpdesk": "helpdesk",
        "contact_center": "helpdesk",
        "rise": "helpdesk",
        "bi": "bi",
    }

    assert {event["groups"]["account"] for event in dataset.behavioral_events} == {
        "acme",
        "bravo",
        "charlie",
        "delta",
        "echo",
        "foxtrot",
        "golf",
        "india",
        "juliet",
        "kilo",
        "lima",
        "mike",
        "november",
        "papa",
        "quartz",
        "redwood",
        "summit",
        "atlas",
        "beacon",
        "cedar",
        "harbor",
        "juniper",
        "kinetic",
        "lumen",
        "mosaic",
        "northstar",
        "orbit",
        "pioneer",
        "solstice",
    }
    for event in dataset.behavioral_events:
        product = event["properties"]["product"]
        account = event["groups"]["account"]
        assert event["distinct_id"].startswith(
            f"{expected_user_store[product]}:{account}:user:"
        )
        assert event["timestamp"].endswith("Z")
        assert event["uuid"]


def test_ticket_created_schema_evolves_without_rewriting_historical_events():
    ticket_created = [
        event
        for event in build_dataset().behavioral_events
        if event["event"] == "ticket_created"
        and event["properties"]["product"] == "helpdesk"
    ]
    version_one = [event for event in ticket_created if event["properties"]["version"] == 1]
    version_two = [event for event in ticket_created if event["properties"]["version"] == 2]

    assert len(version_one) == 275
    assert len(version_two) == 3
    assert max(event["timestamp"] for event in version_one) < min(
        event["timestamp"] for event in version_two
    )
    assert all(
        not {"channel", "priority", "requester_type"} & event["properties"].keys()
        for event in version_one
    )
    assert {
        (
            event["groups"]["account"],
            event["properties"]["channel"],
            event["properties"]["priority"],
            event["properties"]["requester_type"],
        )
        for event in version_two
    } == {
        ("acme", "email", "high", "contact"),
        ("charlie", "portal", "normal", "contact"),
        ("juliet", "email", "urgent", "agent"),
    }


def test_products_using_the_helpdesk_user_store_share_user_identity():
    events = build_dataset().behavioral_events

    acme_helpdesk_user = next(
        event
        for event in events
        if event["groups"]["account"] == "acme"
        and event["properties"]["product"] == "helpdesk"
        and event["distinct_id"].endswith(":user:1")
    )
    acme_contact_center_user = next(
        event
        for event in events
        if event["groups"]["account"] == "acme"
        and event["properties"]["product"] == "contact_center"
        and event["distinct_id"].endswith(":user:1")
    )

    assert acme_helpdesk_user["distinct_id"] == acme_contact_center_user["distinct_id"]


def test_inactive_hotel_has_no_behavioral_activity():
    hotel_events = [
        event
        for event in build_dataset().behavioral_events
        if event["groups"]["account"] == "hotel"
    ]

    assert hotel_events == []


def test_profile_events_cover_entitlement_and_trial_transitions():
    dataset = build_dataset()
    updates = [event["properties"] for event in dataset.profile_events]

    assert all(event["event"] == "$groupidentify" for event in dataset.profile_events)
    assert all(event["groups"] == {} for event in dataset.profile_events)
    assert any(
        update["$group_key"] == "echo"
        and update["$group_set"]["contact_center_status"] == "active"
        for update in updates
    )
    assert any(
        update["$group_key"] == "foxtrot"
        and update["$group_set"]["contact_center_status"] == "expired"
        for update in updates
    )
    assert any(
        update["$group_key"] == "charlie"
        and update["$group_set"]["contact_center_status"] == "active"
        for update in updates
    )
    assert all(
        "helpdesk_licensed_agents" not in update["$group_set"] for update in updates
    )


def test_dataset_includes_staggered_growth_risk_power_and_dormant_scenarios():
    dataset = build_dataset()
    events_by_account = {}
    for event in dataset.behavioral_events:
        events_by_account.setdefault(event["groups"]["account"], []).append(event)

    assert "oscar" not in events_by_account
    assert min(event["timestamp"] for event in events_by_account["orbit"]).startswith("2026-08")
    assert max(event["timestamp"] for event in events_by_account["mike"]) >= "2026-09-14"
    assert len(events_by_account["november"]) > len(events_by_account["bravo"])
    assert max(event["timestamp"] for event in events_by_account["papa"]).startswith(
        "2026-09"
    )


def test_contact_center_portfolio_has_believable_usage_changes():
    dataset = build_dataset()
    midpoint = DATASET_START + (ANALYSIS_CUTOFF - DATASET_START) / 2
    previous = Counter()
    current = Counter()
    last_seen = {}

    for event in dataset.behavioral_events:
        if event["event"] != "call_initiated":
            continue
        account = event["groups"]["account"]
        occurred_at = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        (previous if occurred_at < midpoint else current)[account] += 1
        last_seen[account] = max(last_seen.get(account, occurred_at), occurred_at)

    active_profiles = {
        event["properties"]["$group_key"]
        for event in dataset.profile_events
        if event["properties"]["$group_set"].get("contact_center_status") == "active"
    }
    active_profiles -= {
        event["properties"]["$group_key"]
        for event in dataset.profile_events
        if event["properties"]["$group_set"].get("contact_center_status")
        in {"inactive", "expired"}
    }
    established = {
        account
        for account in active_profiles
        if previous[account] > 0 and current[account] > 0
    }
    changes = {
        account: (current[account] - previous[account]) * 100 / previous[account]
        for account in established
    }

    assert {
        account for account, change in changes.items() if change <= -30
    } == {"echo", "golf"}
    assert -50 <= changes["golf"] <= -35
    assert {
        account for account, change in changes.items() if change >= 50
    } == set()
    assert {
        account
        for account in active_profiles
        if previous[account] == 0 and current[account] > 0
    } == {"orbit", "papa"}
    assert {
        account
        for account in active_profiles
        if previous[account] == 0 and current[account] == 0
    } == {"charlie", "oscar"}
    assert {
        account
        for account in established
        if last_seen[account] < ANALYSIS_CUTOFF - timedelta(days=7)
    } == {"echo"}


def test_weekly_contact_center_volume_is_stable_around_account_level_changes():
    dataset = build_dataset()
    weekly_calls = Counter()
    for event in dataset.behavioral_events:
        if event["event"] != "call_initiated":
            continue
        occurred_at = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        week = (occurred_at - DATASET_START).days // 7
        weekly_calls[week] += 1

    totals = [weekly_calls[week] for week in range(11)]

    assert min(totals) >= max(totals) * 0.85
    assert len(set(totals)) >= 4


def test_demo_profiles_and_call_durations_look_like_real_customer_data():
    dataset = build_dataset()
    initial_profiles = {
        event["properties"]["$group_key"]: event["properties"]["$group_set"]
        for event in dataset.profile_events
        if "account_name" in event["properties"]["$group_set"]
    }
    durations = {
        event["properties"]["duration_seconds"]
        for event in dataset.behavioral_events
        if event["event"] == "call_ended"
    }

    assert initial_profiles["acme"]["account_name"] == "Acme Support"
    assert len(initial_profiles) == 32
    assert len(durations) > 100
    assert min(durations) >= 90
    assert max(durations) < 870


def test_all_event_uuids_are_unique_and_timezone_aware():
    dataset = build_dataset()
    events = (*dataset.profile_events, *dataset.behavioral_events)

    assert len({event["uuid"] for event in events}) == len(events)
    assert ANALYSIS_CUTOFF.tzinfo is UTC
