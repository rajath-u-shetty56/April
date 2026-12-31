import pytest

from analytics_platform.semantics.conditions import (
    ConditionConfigurationError,
    validate_condition,
)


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
