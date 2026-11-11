from datetime import UTC, datetime
from uuid import uuid4

import pytest

from analytics_platform.analytics.contracts import AnalyticsInputError, TimeRange
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.services import (
    analyze_feature_adoption,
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


def test_query_behavior_usage_has_a_bounded_query_count(project, django_assert_max_num_queries):
    _behavior(project)

    with django_assert_max_num_queries(2):
        query_behavior_usage(
            project,
            product_key="contact_center",
            behavior_key="connected",
            period=_period(),
        )


def _profile(project, key, *, status):
    return GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key=key,
        properties={"status": status},
    )


def test_feature_adoption_uses_current_audience_and_behavior_events(project):
    behavior = _behavior(project)
    _feature(project, behavior)
    _audience(project)
    _profile(project, "acme", status="active")
    _profile(project, "bravo", status="active")
    _profile(project, "charlie", status="inactive")
    inside = datetime(2026, 1, 10, tzinfo=UTC)
    _event(project, timestamp=inside, actor="agent:1", account="acme")
    _event(project, timestamp=inside, actor="agent:2", account="acme")
    _event(project, timestamp=inside, actor="agent:3", account="charlie")

    result = analyze_feature_adoption(
        project,
        product_key="contact_center",
        feature_key="calling",
        audience_key="active",
        period=_period(),
        group_type="account",
        limit=1,
    ).to_dict()

    assert result["state_basis"] == "current_group_profile"
    assert result["numerator"] == 1
    assert result["denominator"] == 2
    assert result["adoption_rate"] == 50.0
    assert result["event_depth"]["total_matching_events"] == 2
    assert result["event_depth"]["groups"] == {
        "items": [{"group_key": "acme", "event_count": 2, "distinct_id_count": 2}],
        "returned_count": 1,
        "total_count": 1,
        "truncated": False,
    }
    assert result["eligible_group_keys"] == {
        "items": ["acme"],
        "returned_count": 1,
        "total_count": 2,
        "truncated": True,
    }
    assert result["feature"]["behavior_key"] == "connected"
    assert result["audience"]["key"] == "active"


def test_feature_adoption_handles_an_empty_audience(project):
    behavior = _behavior(project)
    _feature(project, behavior)
    _audience(project)

    result = analyze_feature_adoption(
        project,
        product_key="contact_center",
        feature_key="calling",
        audience_key="active",
        period=_period(),
        group_type="account",
    ).to_dict()

    assert result["numerator"] == 0
    assert result["denominator"] == 0
    assert result["adoption_rate"] == 0.0


def test_feature_adoption_rejects_audience_for_another_object_type(project):
    behavior = _behavior(project)
    _feature(project, behavior)
    audience = _audience(project)
    audience.object_type = "team"
    audience.save(update_fields=["object_type"])

    with pytest.raises(AnalyticsInputError, match="object type"):
        analyze_feature_adoption(
            project,
            product_key="contact_center",
            feature_key="calling",
            audience_key="active",
            period=_period(),
            group_type="account",
        )


def test_feature_adoption_rejects_population_above_bound(project, monkeypatch):
    behavior = _behavior(project)
    _feature(project, behavior)
    _audience(project)
    _profile(project, "acme", status="active")
    _profile(project, "bravo", status="active")
    monkeypatch.setattr("analytics_platform.semantics.services.MAX_ELIGIBLE_GROUPS", 1)

    with pytest.raises(AnalyticsInputError, match="limited to 1 eligible groups"):
        analyze_feature_adoption(
            project,
            product_key="contact_center",
            feature_key="calling",
            audience_key="active",
            period=_period(),
            group_type="account",
        )
