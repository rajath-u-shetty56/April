from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from analytics_platform.catalog.models import Project
from analytics_platform.semantics.conditions import validate_condition
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    FeatureDefinition,
    SemanticDefinitionStatus,
)

PRODUCT_KEY = "contact_center"

BEHAVIORS = {
    "call_started": ("Call initiated", "call_initiated"),
    "call_connected": ("Call connected", "call_connected"),
    "call_ended": ("Call ended", "call_ended"),
    "call_transfer": ("Call transfer initiated", "call_transfer_initiated"),
    "callback": ("Callback requested", "callback_requested"),
    "callback_fulfilled": ("Callback fulfilled", "callback_fulfilled"),
    "supervisor_listen": ("Supervisor listen", "listen_started"),
    "supervisor_whisper": ("Supervisor whisper", "whisper_started"),
    "supervisor_barge": ("Supervisor barge", "barge_started"),
    "ai_call_summary": (
        "AI summary successfully generated",
        "call_summary_generated",
    ),
}

FEATURES = {
    "call_transfer": ("Call transfer initiated", "call_transfer"),
    "callback": ("Callback requested", "callback"),
    "supervisor_listen": ("Supervisor listen", "supervisor_listen"),
    "supervisor_whisper": ("Supervisor whisper", "supervisor_whisper"),
    "supervisor_barge": ("Supervisor barge", "supervisor_barge"),
    "ai_call_summary": ("AI summaries successfully generated", "ai_call_summary"),
}

AUDIENCES = {
    "active_contact_center_accounts": {
        "name": "Currently entitled Contact Center accounts",
        "condition": {
            "all": [
                {
                    "path": "group.contact_center_status",
                    "operator": "equals",
                    "value": "active",
                },
                {
                    "path": "group.contact_center_plan",
                    "operator": "in",
                    "value": ["basic", "growth", "pro", "enterprise"],
                },
            ]
        },
    },
    "contact_center_accounts": {
        "name": "Contact Center accounts",
        "condition": {
            "path": "group.contact_center_plan",
            "operator": "exists",
        },
    },
}


def _event_condition(event_name):
    return {
        "all": [
            {"path": "event", "operator": "equals", "value": event_name},
            {
                "path": "properties.product",
                "operator": "equals",
                "value": PRODUCT_KEY,
            },
        ]
    }


class Command(BaseCommand):
    help = "Create or update the Contact Center semantic definitions for a project."

    def add_arguments(self, parser):
        parser.add_argument("--project-id", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        project = self._project(options["project_id"])
        behaviors = {}

        behavior_specs = {
            key: {"name": name, "condition": _event_condition(event_name)}
            for key, (name, event_name) in BEHAVIORS.items()
        }
        behavior_specs["ai_call_summary"]["condition"]["all"].append(
            {
                "path": "properties.success",
                "operator": "equals",
                "value": True,
            }
        )
        behavior_specs["supervisor_assistance"] = {
            "name": "Supervisor assistance",
            "condition": {
                "all": [
                    {
                        "path": "properties.product",
                        "operator": "equals",
                        "value": PRODUCT_KEY,
                    },
                    {
                        "any": [
                            {"path": "event", "operator": "equals", "value": event_name}
                            for event_name in (
                                "listen_started",
                                "whisper_started",
                                "barge_started",
                            )
                        ]
                    },
                ]
            },
        }

        for key, spec in behavior_specs.items():
            validate_condition(spec["condition"])
            behavior, _ = BehaviorDefinition.objects.update_or_create(
                project=project,
                product_key=PRODUCT_KEY,
                key=key,
                defaults={
                    "name": spec["name"],
                    "description": "",
                    "status": SemanticDefinitionStatus.PUBLISHED,
                    "condition": spec["condition"],
                },
            )
            behaviors[key] = behavior

        for key, spec in AUDIENCES.items():
            validate_condition(spec["condition"])
            AudienceDefinition.objects.update_or_create(
                project=project,
                product_key=PRODUCT_KEY,
                key=key,
                defaults={
                    "name": spec["name"],
                    "description": "",
                    "status": SemanticDefinitionStatus.PUBLISHED,
                    "object_type": "account",
                    "condition": spec["condition"],
                },
            )

        for key, (name, behavior_key) in FEATURES.items():
            FeatureDefinition.objects.update_or_create(
                project=project,
                product_key=PRODUCT_KEY,
                key=key,
                defaults={
                    "name": name,
                    "description": "",
                    "status": SemanticDefinitionStatus.PUBLISHED,
                    "behavior": behaviors[behavior_key],
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Contact Center semantics ready: "
                f"{len(behavior_specs)} behaviors, {len(AUDIENCES)} audiences, "
                f"{len(FEATURES)} features."
            )
        )

    @staticmethod
    def _project(project_id):
        try:
            return Project.objects.get(pk=UUID(str(project_id)))
        except (TypeError, ValueError, Project.DoesNotExist) as error:
            raise CommandError("project-id must identify an existing project") from error
