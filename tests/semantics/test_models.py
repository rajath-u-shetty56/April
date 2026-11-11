import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from analytics_platform.catalog.models import Project, Workspace
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)


def create_behavior(project, *, product_key="contact_center", key="call_connected"):
    return BehaviorDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name="Call connected",
        condition={"path": "event", "operator": "equals", "value": "call_connected"},
    )


def create_audience(project, *, product_key="contact_center", key="active_accounts"):
    return AudienceDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name="Active accounts",
        object_type="account",
        condition={
            "path": "group.contact_center_status",
            "operator": "equals",
            "value": "active",
        },
    )


def create_feature(
    project,
    behavior,
    *,
    product_key="contact_center",
    key="connected_calls",
):
    return FeatureDefinition.objects.create(
        project=project,
        product_key=product_key,
        key=key,
        name="Connected calls",
        behavior=behavior,
    )


@pytest.mark.django_db
def test_behavior_definition_defaults_to_draft(project):
    behavior = create_behavior(project)

    assert behavior.status == SemanticDefinitionStatus.DRAFT
    assert str(behavior) == f"{project}:contact_center/call_connected"


@pytest.mark.django_db
def test_behavior_key_is_unique_within_project_and_product(project):
    create_behavior(project)

    with pytest.raises(IntegrityError), transaction.atomic():
        create_behavior(project)


@pytest.mark.django_db
def test_same_behavior_key_is_allowed_for_different_products(project):
    create_behavior(project, product_key="contact_center")

    behavior = create_behavior(project, product_key="helpdesk")

    assert behavior.product_key == "helpdesk"


@pytest.mark.django_db
def test_same_behavior_key_is_allowed_in_another_project(project):
    create_behavior(project)
    workspace = Workspace.objects.create(key="other", name="Other")
    other_project = Project.objects.create(workspace=workspace, key="main", name="Main")

    behavior = create_behavior(other_project)

    assert behavior.project == other_project


@pytest.mark.django_db
def test_audience_key_is_unique_within_project_and_product(project):
    create_audience(project)

    with pytest.raises(IntegrityError), transaction.atomic():
        create_audience(project)


@pytest.mark.django_db
def test_feature_key_is_unique_within_project_and_product(project):
    behavior = create_behavior(project)
    create_feature(project, behavior)

    with pytest.raises(IntegrityError), transaction.atomic():
        create_feature(project, behavior)


@pytest.mark.django_db
@pytest.mark.parametrize("invalid", [None, [], "call_connected", 1, True])
def test_behavior_condition_must_be_a_json_object(project, invalid):
    behavior = BehaviorDefinition(
        project=project,
        product_key="contact_center",
        key="call_connected",
        name="Call connected",
        condition=invalid,
    )

    with pytest.raises(ValidationError) as error:
        behavior.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_audience_condition_must_be_a_json_object(project):
    audience = AudienceDefinition(
        project=project,
        product_key="contact_center",
        key="active_accounts",
        name="Active accounts",
        object_type="account",
        condition=[{"path": "group.status", "operator": "equals", "value": "active"}],
    )

    with pytest.raises(ValidationError) as error:
        audience.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_draft_definition_accepts_incomplete_condition(project):
    behavior = BehaviorDefinition(
        project=project,
        product_key="contact_center",
        key="draft_behavior",
        name="Draft behavior",
        condition={"planned": "later"},
    )

    behavior.full_clean()


@pytest.mark.django_db
@pytest.mark.parametrize("model", [BehaviorDefinition, AudienceDefinition])
def test_published_definition_requires_executable_condition(project, model):
    values = {
        "project": project,
        "product_key": "contact_center",
        "key": "invalid_published",
        "name": "Invalid published definition",
        "status": SemanticDefinitionStatus.PUBLISHED,
        "condition": {"planned": "later"},
    }
    if model is AudienceDefinition:
        values["object_type"] = "account"
    definition = model(**values)

    with pytest.raises(ValidationError) as error:
        definition.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_published_behavior_rejects_group_profile_path(project):
    behavior = BehaviorDefinition(
        project=project,
        product_key="contact_center",
        key="active_calling",
        name="Active calling",
        status=SemanticDefinitionStatus.PUBLISHED,
        condition={"path": "group.status", "operator": "equals", "value": "active"},
    )

    with pytest.raises(ValidationError) as error:
        behavior.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_published_behavior_rejects_numeric_event_comparison(project):
    behavior = BehaviorDefinition(
        project=project,
        product_key="contact_center",
        key="invalid_event_comparison",
        name="Invalid event comparison",
        status=SemanticDefinitionStatus.PUBLISHED,
        condition={"path": "event", "operator": "greater_than", "value": 10},
    )

    with pytest.raises(ValidationError) as error:
        behavior.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_published_audience_rejects_event_path(project):
    audience = AudienceDefinition(
        project=project,
        product_key="contact_center",
        key="connected_accounts",
        name="Connected accounts",
        status=SemanticDefinitionStatus.PUBLISHED,
        object_type="account",
        condition={"path": "event", "operator": "equals", "value": "call_connected"},
    )

    with pytest.raises(ValidationError) as error:
        audience.full_clean()

    assert "condition" in error.value.message_dict


@pytest.mark.django_db
def test_feature_rejects_behavior_from_another_project(project):
    workspace = Workspace.objects.create(key="other", name="Other")
    other_project = Project.objects.create(workspace=workspace, key="main", name="Main")
    behavior = create_behavior(other_project)
    feature = FeatureDefinition(
        project=project,
        product_key="contact_center",
        key="connected_calls",
        name="Connected calls",
        behavior=behavior,
    )

    with pytest.raises(ValidationError) as error:
        feature.full_clean()

    assert "behavior" in error.value.message_dict


@pytest.mark.django_db
def test_feature_rejects_behavior_from_another_product(project):
    behavior = create_behavior(project, product_key="helpdesk")
    feature = FeatureDefinition(
        project=project,
        product_key="contact_center",
        key="connected_calls",
        name="Connected calls",
        behavior=behavior,
    )

    with pytest.raises(ValidationError) as error:
        feature.full_clean()

    assert "behavior" in error.value.message_dict


@pytest.mark.django_db
def test_product_feature_accepts_project_wide_behavior(project):
    behavior = create_behavior(project, product_key="")
    feature = FeatureDefinition(
        project=project,
        product_key="contact_center",
        key="connected_calls",
        name="Connected calls",
        behavior=behavior,
    )

    feature.full_clean()


@pytest.mark.django_db
def test_deleting_referenced_behavior_is_protected(project):
    behavior = create_behavior(project)
    create_feature(project, behavior)

    with pytest.raises(ProtectedError):
        behavior.delete()
