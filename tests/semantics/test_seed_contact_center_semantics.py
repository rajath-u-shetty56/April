import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)


@pytest.mark.django_db
def test_seed_creates_published_contact_center_semantics(project):
    call_command("seed_contact_center_semantics", project_id=str(project.id))

    assert BehaviorDefinition.objects.filter(
        project=project,
        product_key="contact_center",
        status=SemanticDefinitionStatus.PUBLISHED,
    ).count() == 11
    assert AudienceDefinition.objects.filter(
        project=project,
        product_key="contact_center",
        status=SemanticDefinitionStatus.PUBLISHED,
    ).count() == 2
    assert FeatureDefinition.objects.filter(
        project=project,
        product_key="contact_center",
        status=SemanticDefinitionStatus.PUBLISHED,
    ).count() == 6

    assistance = BehaviorDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="supervisor_assistance",
    )
    assert len(assistance.condition["all"][1]["any"]) == 3
    active_accounts = AudienceDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="active_contact_center_accounts",
    )
    assert active_accounts.name == "Currently entitled Contact Center accounts"
    assert active_accounts.condition["all"][1]["value"] == [
        "basic",
        "growth",
        "pro",
        "enterprise",
    ]
    assert FeatureDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="supervisor_listen",
    ).behavior.key == "supervisor_listen"
    assert BehaviorDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="call_started",
    ).name == "Call initiated"
    ai_summary = BehaviorDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="ai_call_summary",
    )
    assert {
        "path": "properties.success",
        "operator": "equals",
        "value": True,
    } in ai_summary.condition["all"]
    assert FeatureDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="ai_call_summary",
    ).name == "AI summaries successfully generated"


@pytest.mark.django_db
def test_seed_is_idempotent_and_restores_known_definition(project):
    call_command("seed_contact_center_semantics", project_id=str(project.id))
    behavior = BehaviorDefinition.objects.get(
        project=project,
        product_key="contact_center",
        key="call_connected",
    )
    behavior.name = "Changed locally"
    behavior.save(update_fields=["name"])

    call_command("seed_contact_center_semantics", project_id=str(project.id))

    assert BehaviorDefinition.objects.filter(
        project=project, product_key="contact_center"
    ).count() == 11
    behavior.refresh_from_db()
    assert behavior.name == "Call connected"


@pytest.mark.django_db
def test_seed_does_not_touch_other_product_definitions(project):
    BehaviorDefinition.objects.create(
        project=project,
        product_key="helpdesk",
        key="ticket_created",
        name="Ticket created",
        condition={"path": "event", "operator": "equals", "value": "ticket_created"},
    )

    call_command("seed_contact_center_semantics", project_id=str(project.id))

    assert (
        BehaviorDefinition.objects.filter(project=project, product_key="helpdesk").count()
        == 1
    )


@pytest.mark.django_db
def test_seed_rejects_unknown_project():
    with pytest.raises(CommandError, match="existing project"):
        call_command(
            "seed_contact_center_semantics",
            project_id="00000000-0000-0000-0000-000000000000",
        )
