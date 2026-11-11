from datetime import UTC, datetime
from uuid import uuid4

import pytest

from analytics_platform.analytics.contracts import AnalyticsInputError, TimeRange
from analytics_platform.events.models import Event
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.services import (
    query_behavior_usage,
    resolve_audience,
    resolve_behavior,
    resolve_feature,
)

pytestmark = pytest.mark.django_db


def _period():
    return TimeRange.create(
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
    )


def _behavior(project, *, product_key="contact_center", key="connected", status="published"):
    return BehaviorDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name=f"{product_key or 'Shared'} connected",
        status=status,
        condition={"path": "event", "operator": "equals", "value": "call_connected"},
    )


def _audience(project, *, product_key="contact_center", key="active", status="published"):
    return AudienceDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name="Active accounts",
        status=status,
        object_type="account",
        condition={"path": "group.status", "operator": "equals", "value": "active"},
    )


def _feature(project, behavior, *, product_key="contact_center", key="calling", status="published"):
    return FeatureDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name="Calling",
        status=status,
        behavior=behavior,
    )


def _event(project, *, timestamp, name="call_connected", actor="agent:1", account="acme"):
    return Event.objects.create(
        project=project,
        uuid=uuid4(),
        event=name,
        distinct_id=actor,
        timestamp=timestamp,
        groups={"account": account},
        properties={"product": "contact_center"},
    )


def test_resolution_prefers_published_product_definition_then_falls_back(project):
    shared_behavior = _behavior(project, product_key="")
    product_behavior = _behavior(project)
    shared_audience = _audience(project, product_key="")
    product_audience = _audience(project)
    shared_feature = _feature(project, shared_behavior, product_key="")
    product_feature = _feature(project, product_behavior)

    assert resolve_behavior(project, "contact_center", "connected") == product_behavior
    assert resolve_audience(project, "contact_center", "active") == product_audience
    assert resolve_feature(project, "contact_center", "calling") == product_feature

    product_behavior.status = SemanticDefinitionStatus.ARCHIVED
    product_behavior.save(update_fields=["status"])
    product_audience.status = SemanticDefinitionStatus.DRAFT
    product_audience.save(update_fields=["status"])
    product_feature.status = SemanticDefinitionStatus.ARCHIVED
    product_feature.save(update_fields=["status"])

    assert resolve_behavior(project, "contact_center", "connected") == shared_behavior
    assert resolve_audience(project, "contact_center", "active") == shared_audience
    assert resolve_feature(project, "contact_center", "calling") == shared_feature


def test_resolution_rejects_missing_or_unpublished_definition(project):
    _behavior(project, status=SemanticDefinitionStatus.DRAFT)

    with pytest.raises(AnalyticsInputError, match="published behavior"):
        resolve_behavior(project, "contact_center", "connected")


def test_resolved_feature_requires_published_compatible_behavior(project):
    behavior = _behavior(project, status=SemanticDefinitionStatus.DRAFT)
    _feature(project, behavior)

    with pytest.raises(AnalyticsInputError, match="published behavior"):
        resolve_feature(project, "contact_center", "calling")


def test_query_behavior_usage_returns_bounded_aggregate_counts(project):
    _behavior(project)
    inside = datetime(2026, 1, 10, tzinfo=UTC)
    _event(project, timestamp=inside, actor="agent:1", account="acme")
    _event(project, timestamp=inside, actor="agent:1", account="acme")
    _event(project, timestamp=inside, actor="agent:2", account="bravo")
    _event(project, timestamp=inside, name="call_ended", actor="agent:3", account="acme")
    _event(project, timestamp=datetime(2026, 2, 1, tzinfo=UTC), actor="agent:4")

    result = query_behavior_usage(
        project,
        product_key="contact_center",
        behavior_key="connected",
        period=_period(),
        group_type="account",
    ).to_dict()

    assert result["definition"] == {
        "key": "connected",
        "name": "contact_center connected",
        "product_key": "contact_center",
    }
    assert result["event_count"] == 3
    assert result["distinct_id_count"] == 2
    assert result["distinct_group_count"] == 2
    assert result["group_type"] == "account"
    assert result["period"] == {
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-02-01T00:00:00Z",
    }
    assert result["scope"] == {"project_id": str(project.id)}


def test_query_behavior_usage_omits_group_aggregation_when_not_requested(project):
    _behavior(project)

    result = query_behavior_usage(
        project,
        product_key="contact_center",
        behavior_key="connected",
        period=_period(),
    ).to_dict()

    assert result["event_count"] == 0
    assert "group_type" not in result
    assert "distinct_group_count" not in result
