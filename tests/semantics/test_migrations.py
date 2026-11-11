from django.db import models

from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
)


def constraint_names(model):
    return {constraint.name for constraint in model._meta.constraints}


def test_behavior_condition_uses_json_field():
    field = BehaviorDefinition._meta.get_field("condition")

    assert isinstance(field, models.JSONField)
    assert "sem_behavior_scope_key_unique" in constraint_names(BehaviorDefinition)


def test_audience_schema_records_object_type_and_json_condition():
    object_type = AudienceDefinition._meta.get_field("object_type")
    condition = AudienceDefinition._meta.get_field("condition")

    assert object_type.max_length == 80
    assert isinstance(condition, models.JSONField)
    assert "sem_audience_scope_key_unique" in constraint_names(AudienceDefinition)


def test_feature_protects_behavior_and_has_scoped_key_constraint():
    behavior = FeatureDefinition._meta.get_field("behavior")

    assert behavior.remote_field.on_delete is models.PROTECT
    assert "sem_feature_scope_key_unique" in constraint_names(FeatureDefinition)
