import pytest

from analytics_platform.semantics.conditions import (
    ConditionConfigurationError,
    evaluate_condition,
    validate_condition,
)


def event_context(**overrides):
    event = {
        "event": "call_connected",
        "distinct_id": "helpdesk:47",
        "properties": {"product": "contact_center", "duration": 42, "nullable": None},
        "groups": {"account": "acme"},
    }
    event.update(overrides)
    return {"event": event, "group": {"contact_center_status": "active"}}


@pytest.mark.parametrize(
    "condition",
    [
        {"path": "event", "operator": "equals", "value": "call_connected"},
        {"path": "distinct_id", "operator": "exists"},
        {"path": "properties.duration", "operator": "greater_than", "value": 10},
        {"path": "groups.account", "operator": "in", "value": ["acme", "bravo"]},
        {"path": "group.contact_center_status", "operator": "equals", "value": "active"},
        {"all": [{"path": "event", "operator": "exists"}]},
        {"any": [{"path": "event", "operator": "exists"}]},
        {"not": {"path": "event", "operator": "equals", "value": "call_ended"}},
    ],
)
def test_supported_conditions_validate(condition):
    validate_condition(condition)


@pytest.mark.parametrize(
    "condition",
    [
        [],
        {},
        {"all": []},
        {"all": [], "any": []},
        {"path": "unknown.value", "operator": "equals", "value": 1},
        {"path": "properties.", "operator": "equals", "value": 1},
        {"path": "event", "operator": "unknown", "value": 1},
        {"path": "event", "operator": "equals"},
        {"path": "event", "operator": "in", "value": "call_connected"},
        {"path": "properties.duration", "operator": "greater_than", "value": "10"},
        {"path": "event", "operator": "equals", "value": "x", "extra": True},
    ],
)
def test_invalid_conditions_are_rejected(condition):
    with pytest.raises(ConditionConfigurationError):
        validate_condition(condition)


def test_condition_depth_is_limited():
    condition = {"not": {"not": {"not": {"path": "event", "operator": "exists"}}}}

    with pytest.raises(ConditionConfigurationError, match="maximum depth"):
        validate_condition(condition, max_depth=3)


def test_evaluates_event_property_group_and_group_state_paths():
    condition = {
        "all": [
            {"path": "event", "operator": "equals", "value": "call_connected"},
            {"path": "properties.product", "operator": "equals", "value": "contact_center"},
            {"path": "groups.account", "operator": "equals", "value": "acme"},
            {"path": "group.contact_center_status", "operator": "equals", "value": "active"},
        ]
    }

    assert evaluate_condition(condition, event_context()).matched is True


def test_types_are_not_coerced():
    condition = {"path": "properties.duration", "operator": "equals", "value": "42"}

    assert evaluate_condition(condition, event_context()).matched is False


def test_exists_distinguishes_null_from_missing():
    assert evaluate_condition(
        {"path": "properties.nullable", "operator": "exists"}, event_context()
    ).matched
    assert not evaluate_condition(
        {"path": "properties.missing", "operator": "exists"}, event_context()
    ).matched


def test_not_equals_does_not_match_missing_property():
    result = evaluate_condition(
        {"path": "properties.missing", "operator": "not_equals", "value": "x"},
        event_context(),
    )

    assert result.matched is False


def test_numeric_type_mismatch_returns_structured_warning():
    result = evaluate_condition(
        {"path": "properties.missing", "operator": "greater_than", "value": 10},
        event_context(),
    )

    assert result.matched is False
    assert result.warnings == (
        {
            "code": "incompatible_property_type",
            "path": "properties.missing",
            "expected": "number",
            "observed": "missing",
        },
    )


def test_successful_any_branch_discards_irrelevant_failure_warning():
    result = evaluate_condition(
        {
            "any": [
                {"path": "properties.missing", "operator": "greater_than", "value": 10},
                {"path": "event", "operator": "equals", "value": "call_connected"},
            ]
        },
        event_context(),
    )

    assert result.matched is True
    assert result.warnings == ()
