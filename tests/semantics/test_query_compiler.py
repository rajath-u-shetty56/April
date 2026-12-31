from datetime import UTC, datetime
from uuid import uuid4

import pytest

from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.query_compiler import (
    SemanticQueryError,
    apply_event_condition,
    apply_group_condition,
)

pytestmark = pytest.mark.django_db


def _event(project, *, name="call_connected", properties=None, groups=None, actor="agent:1"):
    return Event.objects.create(
        project=project,
        uuid=uuid4(),
        event=name,
        distinct_id=actor,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        properties=properties or {},
        groups=groups or {},
    )


def _matching_ids(queryset, condition):
    return set(apply_event_condition(queryset, condition).values_list("id", flat=True))


def test_event_compiler_supports_nested_logic_and_paths(project):
    matching = _event(
        project,
        properties={"product": "contact_center", "call": {"duration": 42}},
        groups={"account": "acme"},
    )
    _event(
        project,
        name="call_ended",
        properties={"product": "contact_center", "call": {"duration": 5}},
        groups={"account": "bravo"},
    )
    condition = {
        "all": [
            {"path": "properties.product", "operator": "equals", "value": "contact_center"},
            {
                "any": [
                    {"path": "event", "operator": "equals", "value": "call_connected"},
                    {"path": "groups.account", "operator": "equals", "value": "charlie"},
                ]
            },
            {"not": {"path": "properties.call.duration", "operator": "less_than", "value": 10}},
        ]
    }

    assert _matching_ids(Event.objects.filter(project=project), condition) == {matching.id}


@pytest.mark.parametrize(
    ("operator", "value", "expected_names"),
    [
        ("equals", 10, {"ten"}),
        ("not_equals", 10, {"twenty", "string", "boolean"}),
        ("in", [10, 30], {"ten"}),
        ("greater_than", 10, {"twenty"}),
        ("greater_than_or_equal", 10, {"ten", "twenty"}),
        ("less_than", 20, {"ten"}),
        ("less_than_or_equal", 20, {"ten", "twenty"}),
    ],
)
def test_event_compiler_supports_leaf_operators(project, operator, value, expected_names):
    for name, score in (("ten", 10), ("twenty", 20), ("string", "20"), ("boolean", True)):
        _event(project, actor=name, properties={"score": score})
    condition = {"path": "properties.score", "operator": operator, "value": value}

    matched = apply_event_condition(Event.objects.filter(project=project), condition)

    assert set(matched.values_list("distinct_id", flat=True)) == expected_names


def test_exists_distinguishes_json_null_from_missing(project):
    null_event = _event(project, actor="null", properties={"value": None})
    _event(project, actor="missing", properties={"other": None})

    present = apply_event_condition(
        Event.objects.filter(project=project),
        {"path": "properties.value", "operator": "exists"},
    )
    missing = apply_event_condition(
        Event.objects.filter(project=project),
        {"path": "properties.value", "operator": "exists", "value": False},
    )

    assert set(present.values_list("id", flat=True)) == {null_event.id}
    assert set(missing.values_list("distinct_id", flat=True)) == {"missing"}


def test_equals_json_null_does_not_match_a_missing_property(project):
    null_event = _event(project, actor="null", properties={"value": None})
    _event(project, actor="missing", properties={"other": None})

    matched = apply_event_condition(
        Event.objects.filter(project=project),
        {"path": "properties.value", "operator": "equals", "value": None},
    )

    assert set(matched.values_list("id", flat=True)) == {null_event.id}


def test_not_can_match_a_missing_property(project):
    missing = _event(project, actor="missing", properties={})
    _event(project, actor="high", properties={"priority": "high"})

    matched = apply_event_condition(
        Event.objects.filter(project=project),
        {"not": {"path": "properties.priority", "operator": "equals", "value": "high"}},
    )

    assert set(matched.values_list("id", flat=True)) == {missing.id}


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (
            {"path": "properties.call.duration", "operator": "exists", "value": False},
            {"no parent", "empty parent", "list parent", "text parent", "null parent"},
        ),
        (
            {"not": {"path": "properties.call.duration", "operator": "equals", "value": 5}},
            {"no parent", "empty parent", "list parent", "text parent", "null parent", "long"},
        ),
        (
            {"not": {"path": "properties.call.duration", "operator": "less_than", "value": 10}},
            {"no parent", "empty parent", "list parent", "text parent", "null parent", "long"},
        ),
        ({"path": "properties.call.duration", "operator": "exists"}, {"short", "long"}),
        (
            {"path": "properties.call.duration", "operator": "not_equals", "value": 5},
            {"long"},
        ),
    ],
)
def test_nested_paths_treat_an_absent_parent_as_missing(project, condition, expected):
    for actor, properties in {
        "no parent": {},
        "empty parent": {"call": {}},
        "list parent": {"call": ["duration"]},
        "text parent": {"call": "duration"},
        "null parent": {"call": None},
        "short": {"call": {"duration": 5}},
        "long": {"call": {"duration": 50}},
    }.items():
        _event(project, actor=actor, properties=properties)

    matched = apply_event_condition(Event.objects.filter(project=project), condition)

    assert set(matched.values_list("distinct_id", flat=True)) == expected


def test_group_compiler_filters_current_profile_properties(project):
    active = GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="acme",
        properties={"status": "active", "plan": {"name": "growth"}},
    )
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="bravo",
        properties={"status": "inactive", "plan": {"name": "growth"}},
    )
    condition = {
        "all": [
            {"path": "group.status", "operator": "equals", "value": "active"},
            {"path": "group.plan.name", "operator": "equals", "value": "growth"},
        ]
    }

    matched = apply_group_condition(GroupProfile.objects.filter(project=project), condition)

    assert set(matched.values_list("id", flat=True)) == {active.id}


def test_compiler_rejects_paths_for_the_wrong_target(project):
    with pytest.raises(SemanticQueryError, match="group profile"):
        apply_event_condition(
            Event.objects.filter(project=project),
            {"path": "group.status", "operator": "equals", "value": "active"},
        )

    with pytest.raises(SemanticQueryError, match="event"):
        apply_group_condition(
            GroupProfile.objects.filter(project=project),
            {"path": "event", "operator": "equals", "value": "call_connected"},
        )
