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
        "Weekly account repeat usage",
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
            "measurement": "active_days",
            "active_min_days": 2,
            "power_min_days": 4,
            "normalization_days": 30,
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
    "account_activation": (
        "Account activation checklist",
        ReportType.ACTIVATION,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "milestones": [
                {
                    "key": "started_calling",
                    "label": "Started calling",
                    "behavior_key": "call_started",
                },
                {
                    "key": "connected_call",
                    "label": "Connected a call",
                    "behavior_key": "call_connected",
                },
                {
                    "key": "used_supervisor_feature",
                    "label": "Used supervisor listen",
                    "behavior_key": "supervisor_listen",
                },
            ],
        },
    ),
    "supervisor_feature_audit": (
        "Supervisor feature adoption summary",
        ReportType.FEATURE_AUDIT,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "feature_keys": [
                "supervisor_listen",
                "supervisor_whisper",
                "supervisor_barge",
            ],
        },
    ),
}


for entity, label, metric in (
    ("account", "accounts", "distinct_group_count"),
    ("agent", "agents", "distinct_id_count"),
):
    scope = {"group_type": "account"} if entity == "account" else {}
    REPORTS[f"weekly_new_{label}"] = (
        f"Weekly first-time calling {label}",
        ReportType.TREND,
        {"behavior_key": "call_started", "metric": metric, "cohort_mode": "first_seen", **scope},
    )
    REPORTS[f"weekly_power_{label}"] = (
        f"Calling frequency by {entity}",
        ReportType.POWER_USAGE,
        {
            "behavior_key": "call_started",
            "entity_kind": "group" if scope else "distinct_id",
            "window_days": 7,
            **scope,
        },
    )


DASHBOARD_LAYOUT = {
    "group_type": "account",
    "group_display_property": "account_name",
    "group_detail_properties": [
        "contact_center_plan",
        "contact_center_status",
        "segment",
    ],
    "filter_properties": [
        "segment",
        "contact_center_plan",
        "contact_center_status",
    ],
    "account_health": {
        "group_type": "account",
        "primary_behavior_key": "call_started",
        "comparison_report_key": "account_usage_change",
        "engagement_report_key": "account_engagement",
        "slipping_report_key": "slipping_away_accounts",
        "activation_report_key": "account_activation",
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
                "top_accounts",
                "weekly_new_accounts",
                "weekly_new_agents",
            ],
        },
        {
            "key": "activation_retention",
            "title": "Progression and repeat usage",
            "reports": [
                "account_activation",
                "call_connection_funnel",
                "weekly_account_retention",
            ],
        },
        {
            "key": "power_adoption",
            "title": "Usage tiers and feature adoption",
            "reports": [
                "account_engagement",
                "weekly_power_accounts",
                "weekly_power_agents",
                "supervisor_feature_audit",
            ],
        },
        {
            "key": "needs_attention",
            "title": "Accounts needing attention",
            "reports": [
                "slipping_away_accounts",
                "account_usage_change",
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
                    "description": _report_description(report_type, configuration),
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


def _report_description(report_type, configuration):
    if report_type == ReportType.POWER_USAGE:
        return "Shows the distribution of distinct active days among active entities."
    if report_type == ReportType.ENGAGEMENT:
        return "Classifies eligible accounts by normalized distinct active days."
    if report_type == ReportType.ACTIVATION:
        return "Measures completion of an unordered checklist of account milestones."
    if report_type == ReportType.FEATURE_AUDIT:
        return "Summarizes adoption and observed usage of configured features."
    if report_type == ReportType.RETENTION:
        return "Shows whether entities active in one period return in later periods."
    if report_type == ReportType.PERIOD_COMPARISON:
        return "Compares account activity across two equal periods."
    if report_type == ReportType.SLIPPING_AWAY:
        return "Finds previously active accounts with no recent core activity."
    behavior = configuration.get("behavior_key")
    return f"Configured {report_type.replace('_', ' ')} report for {behavior or 'product usage'}."
