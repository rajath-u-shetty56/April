from uuid import UUID

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from analytics_platform.catalog.models import Project
from analytics_platform.semantics.models import (
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.reporting_contracts import (
    validate_dashboard_layout,
    validate_report_configuration,
)

PRODUCT_KEY = "contact_center"

REPORTS = {
    "total_calls": ("Total calls", ReportType.KPI, {"behavior_key": "call_started"}),
    "active_accounts": (
        "Active accounts",
        ReportType.KPI,
        {
            "behavior_key": "call_started",
            "metric": "distinct_group_count",
            "group_type": "account",
        },
    ),
    "call_volume_trend": (
        "Weekly call volume",
        ReportType.TREND,
        {"behavior_key": "call_started", "interval": "week"},
    ),
    "top_accounts": (
        "Highest-volume accounts",
        ReportType.RANKING,
        {"behavior_key": "call_started", "group_type": "account", "direction": "desc"},
    ),
    "supervisor_listen_adoption": (
        "Supervisor listen adoption",
        ReportType.FEATURE_ADOPTION,
        {
            "feature_key": "supervisor_listen",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
        },
    ),
    "supervisor_whisper_adoption": (
        "Supervisor whisper adoption",
        ReportType.FEATURE_ADOPTION,
        {
            "feature_key": "supervisor_whisper",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
        },
    ),
    "supervisor_barge_adoption": (
        "Supervisor barge adoption",
        ReportType.FEATURE_ADOPTION,
        {
            "feature_key": "supervisor_barge",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
        },
    ),
    "call_connection_funnel": (
        "Call connection funnel",
        ReportType.FUNNEL,
        {
            "group_type": "account",
            "steps": [
                {"label": "Initiated", "event": "call_initiated", "product": PRODUCT_KEY},
                {"label": "Connected", "event": "call_connected", "product": PRODUCT_KEY},
                {"label": "Ended", "event": "call_ended", "product": PRODUCT_KEY},
            ],
            "correlation": {"kind": "property", "property_name": "call_id"},
        },
    ),
}

DASHBOARD_LAYOUT = {
    "sections": [
        {
            "key": "overview",
            "title": "Overview",
            "reports": ["total_calls", "active_accounts", "call_volume_trend", "top_accounts"],
        },
        {
            "key": "supervisor_features",
            "title": "Supervisor feature adoption",
            "reports": [
                "supervisor_listen_adoption",
                "supervisor_whisper_adoption",
                "supervisor_barge_adoption",
            ],
        },
        {
            "key": "call_journey",
            "title": "Call journey",
            "reports": ["call_connection_funnel"],
        },
    ]
}


class Command(BaseCommand):
    help = "Create or update the Contact Center PM dashboard definitions for a project."

    def add_arguments(self, parser):
        parser.add_argument("--project-id", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        project = self._project(options["project_id"])
        call_command("seed_contact_center_semantics", project_id=str(project.pk), verbosity=0)
        for key, (name, report_type, configuration) in REPORTS.items():
            validate_report_configuration(report_type, configuration)
            ReportDefinition.objects.update_or_create(
                project=project,
                product_key=PRODUCT_KEY,
                key=key,
                defaults={
                    "name": name,
                    "description": "",
                    "status": SemanticDefinitionStatus.PUBLISHED,
                    "report_type": report_type,
                    "configuration": configuration,
                },
            )
        validate_dashboard_layout(DASHBOARD_LAYOUT)
        DashboardDefinition.objects.update_or_create(
            project=project,
            product_key=PRODUCT_KEY,
            key="pm_overview",
            defaults={
                "name": "Contact Center PM overview",
                "description": "",
                "status": SemanticDefinitionStatus.PUBLISHED,
                "layout": DASHBOARD_LAYOUT,
            },
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Contact Center reporting ready: {len(REPORTS)} reports, 1 dashboard."
            )
        )

    @staticmethod
    def _project(project_id):
        try:
            return Project.objects.get(pk=UUID(str(project_id)))
        except (TypeError, ValueError, Project.DoesNotExist) as error:
            raise CommandError("project-id must identify an existing project") from error
