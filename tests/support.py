"""Helpers shared by tests in more than one module."""

from datetime import datetime
from uuid import UUID

from django.core.management import call_command

from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from scripts.mock_analytics_dataset import build_dataset


def error_text(result) -> str:
    """Join the text of an MCP tool error."""
    return " ".join(block.text for block in result.content if hasattr(block, "text"))


def report_data(payload, report_key):
    """Return one report's data from a dashboard result."""
    for section in payload["sections"]:
        for item in section["reports"]:
            if item["report"]["key"] == report_key:
                return item["data"]
    raise AssertionError(f"report {report_key!r} not found in dashboard payload")


def store_mock_dataset(project):
    """Load the full synthetic dataset without the per-event cost of public ingestion."""
    dataset = build_dataset()
    current_profiles = {}
    for envelope in dataset.profile_events:
        properties = envelope["properties"]
        account = properties["$group_key"]
        current_profiles[account] = {
            **current_profiles.get(account, {}),
            **properties["$group_set"],
        }
    GroupProfile.objects.bulk_create(
        GroupProfile(
            project=project,
            group_type="account",
            group_key=account,
            properties=properties,
        )
        for account, properties in current_profiles.items()
    )
    envelopes = (*dataset.profile_events, *dataset.behavioral_events)
    Event.objects.bulk_create(
        Event(
            project=project,
            uuid=UUID(envelope["uuid"]),
            event=envelope["event"],
            distinct_id=envelope["distinct_id"],
            timestamp=datetime.fromisoformat(envelope["timestamp"].replace("Z", "+00:00")),
            groups=envelope["groups"],
            properties=envelope["properties"],
        )
        for envelope in envelopes
    )
    call_command(
        "backfill_property_catalog",
        project_id=str(project.pk),
        batch_size=150,
        verbosity=0,
    )
    return dataset
