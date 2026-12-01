import pytest
from django.contrib import admin

from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    FeatureDefinition,
    ReportDefinition,
)


@pytest.mark.parametrize(
    "model",
    [
        BehaviorDefinition,
        AudienceDefinition,
        FeatureDefinition,
        ReportDefinition,
        DashboardDefinition,
    ],
)
def test_semantic_definition_is_registered_with_admin(model):
    assert model in admin.site._registry


@pytest.mark.parametrize(
    "model",
    [
        BehaviorDefinition,
        AudienceDefinition,
        FeatureDefinition,
        ReportDefinition,
        DashboardDefinition,
    ],
)
def test_semantic_definition_admin_keeps_identity_and_timestamps_read_only(model):
    model_admin = admin.site._registry[model]

    assert {"id", "created_at", "updated_at"}.issubset(model_admin.readonly_fields)
