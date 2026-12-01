import pytest

from analytics_platform.ingestion.contracts import EventPayloadSerializer, validate_event
from analytics_platform.ingestion.errors import IngestionError


def test_event_payload_accepts_tracking_metadata_and_arbitrary_properties():
    serializer = EventPayloadSerializer(
        data={
            "event": "call_completed",
            "distinct_id": "acme",
            "timestamp": "2026-09-08T10:30:00Z",
            "properties": {
                "account_id": "acme",
                "product": "contact_center",
                "version": "1",
                "agent_id": 41,
                "new_property_added_by_product": {"nested": True},
            },
        }
    )

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["properties"]["version"] == "1"
    assert serializer.validated_data["properties"]["new_property_added_by_product"] == {
        "nested": True
    }


def test_event_payload_requires_distinct_id():
    serializer = EventPayloadSerializer(
        data={
            "event": "call_completed",
            "properties": {"account_id": "acme"},
        }
    )

    assert not serializer.is_valid()
    assert serializer.errors.keys() == {"distinct_id"}


def test_event_payload_properties_default_to_empty_object():
    serializer = EventPayloadSerializer(
        data={"event": "call_completed", "distinct_id": "acme"}
    )

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["properties"] == {}


def test_project_id_is_rejected_as_an_unknown_envelope_field():
    with pytest.raises(IngestionError) as error:
        validate_event({"project_id": "a-project"})

    assert error.value.code == "UNKNOWN_ENVELOPE_FIELD"
    assert error.value.field is None


@pytest.mark.parametrize(
    "groups",
    [
        {"": "acme"},
        {" account": "acme"},
        {1: "acme"},
        {"x" * 81: "acme"},
        {"account": ""},
        {"account": " acme"},
        {"account": 12},
        {"account": {"id": "acme"}},
        {"account": "x" * 401},
    ],
)
def test_groups_require_bounded_trimmed_string_types_and_keys(groups):
    with pytest.raises(IngestionError) as error:
        validate_event(
            {
                "event": "ticket_created",
                "distinct_id": "helpdesk:agent:47",
                "groups": groups,
            }
        )

    assert error.value.code == "INVALID_GROUPS"
    assert error.value.field == "groups"
