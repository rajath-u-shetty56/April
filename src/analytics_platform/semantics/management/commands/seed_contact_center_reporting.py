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
    "total_calls": ("Calls initiated", ReportType.KPI, {"behavior_key": "call_started"}),
    "active_accounts": (
        "Accounts with call activity",
        ReportType.KPI,
        {
            "behavior_key": "call_started",
            "metric": "distinct_group_count",
            "group_type": "account",
        },
    ),
    "active_agents": (
        "Agents who initiated calls",
        ReportType.KPI,
        {
            "behavior_key": "call_started",
            "metric": "distinct_id_count",
        },
    ),
    "call_volume_trend": (
        "Weekly calls initiated",
        ReportType.TREND,
        {"behavior_key": "call_started", "interval": "week"},
    ),
    "top_accounts": (
        "Accounts with most initiated calls",
        ReportType.RANKING,
        {"behavior_key": "call_started", "group_type": "account", "direction": "desc"},
    ),
    "weekly_account_retention": (
        "Weekly account usage retention",
        ReportType.RETENTION,
        {
            "behavior_key": "call_started",
            "group_type": "account",
            "interval": "week",
        },
    ),
    "weekly_user_retention": (
        "Weekly agent retention",
        ReportType.RETENTION,
        {
            "behavior_key": "call_started",
            "entity_kind": "distinct_id",
            "cohort_mode": "first_seen",
            "interval": "week",
        },
    ),
    "account_engagement": (
        "Account usage tiers",
        ReportType.ENGAGEMENT,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "active_min_events": 20,
            "power_min_events": 80,
        },
    ),
    "account_usage_change": (
        "Accounts needing attention",
        ReportType.PERIOD_COMPARISON,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "comparison_mode": "split_period",
            "change_threshold_percent": 50,
        },
    ),
    "slipping_away_accounts": (
        "Accounts slipping away",
        ReportType.SLIPPING_AWAY,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "inactivity_days": 7,
            "minimum_prior_events": 5,
        },
    ),
    "seat_utilization": (
        "Licensed-agent usage",
        ReportType.SEAT_UTILIZATION,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "licensed_seat_property": "helpdesk_licensed_agents",
        },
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
    "account_activation_funnel": (
        "Contact Center capability progression",
        ReportType.FUNNEL,
        {
            "group_type": "account",
            "steps": [
                {
                    "label": "Started calling",
                    "event": "call_initiated",
                    "product": PRODUCT_KEY,
                },
                {
                    "label": "Connected a call",
                    "event": "call_connected",
                    "product": PRODUCT_KEY,
                },
                {
                    "label": "Used supervisor listen",
                    "event": "listen_started",
                    "product": PRODUCT_KEY,
                },
            ],
            "correlation": {"kind": "group_key", "group_type": "account"},
        },
    ),
}

DASHBOARD_LAYOUT = {
    "account_health": {
        "group_type": "account",
        "primary_behavior_key": "call_started",
        "comparison_report_key": "account_usage_change",
        "engagement_report_key": "account_engagement",
        "slipping_report_key": "slipping_away_accounts",
        "seat_report_key": "seat_utilization",
        "feature_keys": [
            "call_transfer",
            "callback",
            "supervisor_listen",
            "supervisor_whisper",
            "supervisor_barge",
            "ai_call_summary",
        ],
        "profile_properties": [
            "account_name",
            "contact_center_plan",
            "contact_center_status",
            "segment",
        ],
        "profile_property_labels": {
            "account_name": "Account name",
            "contact_center_plan": "Plan",
            "contact_center_status": "Entitlement status",
            "segment": "Customer segment",
        },
    },
    "sections": [
        {
            "key": "product_health",
            "title": "Product health",
            "reports": [
                "total_calls",
                "active_accounts",
                "active_agents",
                "call_volume_trend",
            ],
        },
        {
            "key": "activation_retention",
            "title": "Progression and retention",
            "reports": [
                "account_activation_funnel",
                "weekly_user_retention",
                "weekly_account_retention",
                "call_connection_funnel",
            ],
        },
        {
            "key": "power_adoption",
            "title": "Usage tiers and feature adoption",
            "reports": [
                "account_engagement",
                "top_accounts",
                "supervisor_listen_adoption",
                "supervisor_whisper_adoption",
                "supervisor_barge_adoption",
            ],
        },
        {
            "key": "needs_attention",
            "title": "Accounts needing attention",
            "reports": [
                "slipping_away_accounts",
                "account_usage_change",
                "seat_utilization",
            ],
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
