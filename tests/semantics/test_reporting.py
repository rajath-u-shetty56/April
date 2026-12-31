from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.utils import timezone

from analytics_platform.analytics.contracts import AnalyticsInputError, TimeRange
from analytics_platform.event_catalog.models import EventDefinition
from analytics_platform.events.models import Event
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.account_health import execute_account_health
from analytics_platform.semantics.models import (
    BehaviorDefinition,
    DashboardDefinition,
    ReportDefinition,
    ReportType,
    SemanticDefinitionStatus,
)
from analytics_platform.semantics.reporting import (
    execute_dashboard,
    execute_report,
)

pytestmark = pytest.mark.django_db


def _period():
    return TimeRange.create(
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
    )


def _event(project, name, actor, account, timestamp):
    EventDefinition.objects.get_or_create(
        project=project,
        product_key="contact_center",
        name=name,
    )
    return Event.objects.create(
        project=project,
        uuid=uuid4(),
        event=name,
        distinct_id=actor,
        timestamp=timestamp,
        groups={"account": account},
        properties={"product": "contact_center"},
    )


def _report(project, key, report_type, configuration):
    return ReportDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key=key,
        name=key.replace("_", " ").title(),
        status=SemanticDefinitionStatus.PUBLISHED,
        report_type=report_type,
        configuration=configuration,
    )


def _seed(project):
    call_command("seed_contact_center_semantics", project_id=str(project.id))
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="acme",
        properties={
            "contact_center_status": "active",
            "contact_center_plan": "growth",
            "helpdesk_licensed_agents": 4,
        },
    )
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="bravo",
        properties={
            "contact_center_status": "active",
            "contact_center_plan": "basic",
            "helpdesk_licensed_agents": 5,
        },
    )
    _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, 5, tzinfo=UTC))
    _event(project, "call_initiated", "agent:2", "acme", datetime(2026, 1, 12, tzinfo=UTC))
    _event(project, "call_initiated", "agent:3", "bravo", datetime(2026, 1, 12, tzinfo=UTC))
    _event(project, "listen_started", "agent:1", "acme", datetime(2026, 1, 12, tzinfo=UTC))


def test_kpi_trend_ranking_and_adoption_reports(project):
    _seed(project)
    _report(project, "calls", ReportType.KPI, {"behavior_key": "call_started"})
    _report(
        project,
        "weekly_calls",
        ReportType.TREND,
        {"behavior_key": "call_started", "interval": "week"},
    )
    _report(
        project,
        "top_accounts",
        ReportType.RANKING,
        {"behavior_key": "call_started", "group_type": "account"},
    )
    _report(
        project,
        "listen_adoption",
        ReportType.FEATURE_ADOPTION,
        {
            "feature_key": "supervisor_listen",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
        },
    )

    assert execute_report(
        project, product_key="contact_center", report_key="calls", period=_period()
    )["data"]["value"] == 3
    trend = execute_report(
        project, product_key="contact_center", report_key="weekly_calls", period=_period()
    )["data"]
    assert trend["rows"] == [
        {"period_start": "2025-12-29T00:00:00Z", "value": 0},
        {"period_start": "2026-01-05T00:00:00Z", "value": 1},
        {"period_start": "2026-01-12T00:00:00Z", "value": 2},
        {"period_start": "2026-01-19T00:00:00Z", "value": 0},
        {"period_start": "2026-01-26T00:00:00Z", "value": 0},
    ]
    ranking = execute_report(
        project, product_key="contact_center", report_key="top_accounts", period=_period()
    )["data"]
    assert ranking["rows"]["items"] == [
        {"group_key": "acme", "value": 2},
        {"group_key": "bravo", "value": 1},
    ]
    assert ranking["rows"]["truncated"] is False
    adoption = execute_report(
        project, product_key="contact_center", report_key="listen_adoption", period=_period()
    )["data"]
    assert adoption["numerator"] == 1
    assert adoption["denominator"] == 2
    assert adoption["adoption_rate"] == 50.0


def test_funnel_report_reuses_generic_ordered_funnel(project):
    _seed(project)
    _event(project, "call_connected", "agent:1", "acme", datetime(2026, 1, 6, tzinfo=UTC))
    _report(
        project,
        "connection_funnel",
        ReportType.FUNNEL,
        {
            "steps": [
                {"label": "started", "event": "call_initiated", "product": "contact_center"},
                {"label": "connected", "event": "call_connected", "product": "contact_center"},
            ],
            "correlation": {"kind": "distinct_id"},
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="connection_funnel",
        period=_period(),
    )["data"]

    assert data["started_cohort_count"] == 3
    assert data["completed_cohort_count"] == 1


def test_dashboard_executes_ordered_sections(project):
    _seed(project)
    _report(project, "calls", ReportType.KPI, {"behavior_key": "call_started"})
    DashboardDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="pm_overview",
        name="PM overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "sections": [
                {"key": "overview", "title": "Overview", "reports": ["calls"]}
            ]
        },
    )

    result = execute_dashboard(
        project,
        product_key="contact_center",
        dashboard_key="pm_overview",
        period=_period(),
    )

    assert result["dashboard"]["key"] == "pm_overview"
    assert result["sections"][0]["reports"][0]["data"]["value"] == 3
    assert result["sections"][0]["reports"][0]["data"]["comparison"] == {
        "previous_value": 0,
        "change": 3,
        "change_percent": None,
    }


def test_dashboard_exposes_configured_group_display_metadata(project):
    _seed(project)
    _report(
        project,
        "calls",
        ReportType.RANKING,
        {"behavior_key": "call_started", "group_type": "account"},
    )
    DashboardDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="named_accounts",
        name="Named accounts",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "group_type": "account",
            "group_display_property": "account_name",
            "group_detail_properties": ["contact_center_plan", "segment"],
            "sections": [{"key": "overview", "title": "Overview", "reports": ["calls"]}],
        },
    )
    acme = GroupProfile.objects.get(project=project, group_key="acme")
    acme.properties |= {"account_name": "Acme Support", "segment": "mid_market"}
    acme.save(update_fields=["properties"])

    result = execute_dashboard(
        project,
        product_key="contact_center",
        dashboard_key="named_accounts",
        period=_period(),
    )

    assert result["groups"]["acme"] == {
        "display_name": "Acme Support",
        "properties": {"contact_center_plan": "growth", "segment": "mid_market"},
    }


def test_dashboard_filters_every_report_to_current_profile_traits(project):
    _seed(project)
    _report(project, "calls", ReportType.KPI, {"behavior_key": "call_started"})
    DashboardDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="filtered_overview",
        name="Filtered overview",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={
            "group_type": "account",
            "filter_properties": ["contact_center_plan"],
            "sections": [{"key": "overview", "title": "Overview", "reports": ["calls"]}],
        },
    )

    result = execute_dashboard(
        project,
        product_key="contact_center",
        dashboard_key="filtered_overview",
        period=_period(),
        profile_filters={"contact_center_plan": "growth"},
    )

    assert result["filters"] == {"contact_center_plan": "growth"}
    assert result["sections"][0]["reports"][0]["data"]["value"] == 2


def test_report_result_includes_generic_presentation_guidance(project):
    _seed(project)
    _report(project, "calls", ReportType.KPI, {"behavior_key": "call_started"})

    result = execute_report(
        project, product_key="contact_center", report_key="calls", period=_period()
    )

    assert result["presentation"]["visualization"] == "metric"
    assert result["presentation"]["suggested_follow_ups"]


def test_execution_rejects_invalid_published_configuration(project):
    _report(project, "broken", ReportType.KPI, {"unknown": "value"})

    with pytest.raises(AnalyticsInputError, match="configuration is invalid"):
        execute_report(
            project,
            product_key="contact_center",
            report_key="broken",
            period=_period(),
        )


def test_retention_reports_periodic_account_returning_usage(project):
    _seed(project)
    _report(
        project,
        "retention",
        ReportType.RETENTION,
        {
            "behavior_key": "call_started",
            "group_type": "account",
            "interval": "week",
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="retention",
        period=_period(),
    )["data"]

    cohorts = data["cohorts"]["items"]
    assert cohorts[0]["cohort_size"] == 1
    assert [period["retention_rate"] for period in cohorts[0]["periods"][:2]] == [
        100.0,
        100.0,
    ]
    assert cohorts[1]["cohort_size"] == 2


def test_retention_can_cohort_users_by_first_behavior(project):
    _seed(project)
    _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, 13, tzinfo=UTC))
    _report(
        project,
        "user_retention",
        ReportType.RETENTION,
        {
            "behavior_key": "call_started",
            "entity_kind": "distinct_id",
            "cohort_mode": "first_seen",
            "interval": "week",
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="user_retention",
        period=_period(),
    )["data"]

    cohorts = data["cohorts"]["items"]
    assert data["entity_kind"] == "distinct_id"
    assert data["cohort_mode"] == "first_seen"
    assert cohorts[0]["cohort_size"] == 1
    assert cohorts[0]["periods"][1]["retained_entities"] == 1
    assert cohorts[0]["periods"][1]["retention_rate"] == 100.0


def test_slipping_away_requires_prior_value_and_recent_inactivity(project):
    _seed(project)
    _event(project, "call_initiated", "agent:4", "acme", datetime(2026, 1, 25, tzinfo=UTC))
    _report(
        project,
        "slipping",
        ReportType.SLIPPING_AWAY,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "inactivity_days": 14,
            "minimum_prior_events": 1,
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="slipping",
        period=_period(),
    )["data"]

    assert data["slipping_group_count"] == 1
    assert data["groups"]["items"] == [
        {
            "group_key": "bravo",
            "last_seen_at": "2026-01-12T00:00:00Z",
            "inactive_days": 20,
            "prior_event_count": 1,
            "recent_event_count": 0,
        }
    ]


def test_slipping_away_does_not_count_days_that_have_not_happened(project):
    _seed(project)
    now = timezone.now()
    for days_ago in (30, 0):
        seen_at = now - timedelta(days=days_ago, hours=1)
        _event(project, "call_initiated", "agent:4", "acme", seen_at)
    Event.objects.filter(groups__account="bravo").delete()
    _event(project, "call_initiated", "agent:5", "bravo", now - timedelta(days=16, hours=1))
    _report(
        project,
        "slipping",
        ReportType.SLIPPING_AWAY,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "inactivity_days": 14,
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="slipping",
        period=TimeRange.create(now - timedelta(days=60), now + timedelta(days=20)),
    )["data"]

    assert [(row["group_key"], row["inactive_days"]) for row in data["groups"]["items"]] == [
        ("bravo", 16)
    ]


def test_seat_utilization_compares_active_users_with_licensed_seats(project):
    _seed(project)
    _report(
        project,
        "seat_utilization",
        ReportType.SEAT_UTILIZATION,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "licensed_seat_property": "helpdesk_licensed_agents",
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="seat_utilization",
        period=_period(),
    )["data"]

    assert data["summary"] == {
        "licensed_seats": 9,
        "active_seats": 3,
        "unused_seats": 6,
        "utilization_rate": 33.33,
        "accounts_with_missing_seat_data": 0,
    }
    assert data["accounts"]["items"] == [
        {
            "group_key": "bravo",
            "licensed_seats": 5,
            "active_seats": 1,
            "unused_seats": 4,
            "utilization_rate": 20.0,
        },
        {
            "group_key": "acme",
            "licensed_seats": 4,
            "active_seats": 2,
            "unused_seats": 2,
            "utilization_rate": 50.0,
        },
    ]


def test_account_health_combines_usage_features_and_risk(project):
    _seed(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))

    result = execute_account_health(
        project,
        product_key="contact_center",
        dashboard_key="pm_overview",
        group_key="acme",
        period=_period(),
    )

    assert result["account"]["group_key"] == "acme"
    assert result["account"]["traits"] == [
        {"key": "account_name", "label": "Account name", "value": None},
        {"key": "contact_center_plan", "label": "Plan", "value": "growth"},
        {
            "key": "contact_center_status",
            "label": "Entitlement status",
            "value": "active",
        },
        {"key": "segment", "label": "Customer segment", "value": None},
    ]
    assert result["health"]["status"] == "needs_attention"
    assert result["usage"]["current_event_count"] == 0
    assert result["usage"]["previous_event_count"] == 2
    assert result["usage"]["active_users"] == 2
    assert result["usage"]["behavior_name"] == "Call initiated"
    assert result["usage"]["weekly_trend"] == [
        {"period_start": "2025-12-29T00:00:00Z", "event_count": 0},
        {"period_start": "2026-01-05T00:00:00Z", "event_count": 1},
        {"period_start": "2026-01-12T00:00:00Z", "event_count": 1},
        {"period_start": "2026-01-19T00:00:00Z", "event_count": 0},
        {"period_start": "2026-01-26T00:00:00Z", "event_count": 0},
    ]
    assert "seats" not in result
    assert {feature["key"] for feature in result["features"]} == {
        "call_transfer",
        "callback",
        "supervisor_listen",
        "supervisor_whisper",
        "supervisor_barge",
        "ai_call_summary",
    }
    listen = next(
        feature for feature in result["features"] if feature["key"] == "supervisor_listen"
    )
    assert listen["adopted"] is True
    assert listen["event_count"] == 1
    assert result["recent_activity"][0] == {
        "event": "listen_started",
        "timestamp": "2026-01-12T00:00:00Z",
    }


@pytest.mark.parametrize(("account", "listens"), [("acme", True), ("bravo", False)])
def test_account_health_finds_each_account_despite_report_list_limits(project, account, listens):
    _seed(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))

    result = execute_account_health(
        project,
        product_key="contact_center",
        dashboard_key="pm_overview",
        group_key=account,
        period=_period(),
    )

    assert result["account"]["group_key"] == account
    assert result["usage"]["change_status"] == "became_inactive"
    features = {feature["key"]: feature["adopted"] for feature in result["features"]}
    assert features["supervisor_listen"] is listens


def test_account_health_marks_dormant_and_ineligible_accounts(project):
    _seed(project)
    call_command("seed_contact_center_reporting", project_id=str(project.id))
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="charlie",
        properties={"contact_center_status": "active", "contact_center_plan": "basic"},
    )
    dormant = execute_account_health(
        project,
        product_key="contact_center",
        dashboard_key="pm_overview",
        group_key="charlie",
        period=_period(),
    )
    assert dormant["health"]["status"] == "dormant"

    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="inactive",
        properties={"contact_center_status": "churned", "contact_center_plan": "basic"},
    )
    ineligible = execute_account_health(
        project,
        product_key="contact_center",
        dashboard_key="pm_overview",
        group_key="inactive",
        period=_period(),
    )
    assert ineligible["health"]["status"] == "not_eligible"


def test_engagement_can_normalize_thresholds_to_a_fixed_period(project):
    _seed(project)
    _report(
        project,
        "normalized_engagement",
        ReportType.ENGAGEMENT,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "active_min_events": 1,
            "power_min_events": 2,
            "normalization_days": 30,
        },
    )
    period = TimeRange.create(
        datetime(2025, 12, 1, tzinfo=UTC),
        datetime(2026, 1, 30, tzinfo=UTC),
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="normalized_engagement",
        period=period,
    )["data"]

    segments = {segment["key"]: segment for segment in data["segments"]}
    assert segments["active"]["groups"]["items"] == [
        {"group_key": "acme", "event_count": 2, "normalized_event_count": 1.0}
    ]
    assert data["thresholds"]["normalization_days"] == 30


def test_engagement_segments_include_eligible_accounts_with_no_usage(project):
    _seed(project)
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="charlie",
        properties={"contact_center_status": "active", "contact_center_plan": "basic"},
    )
    _report(
        project,
        "engagement",
        ReportType.ENGAGEMENT,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "active_min_events": 1,
            "power_min_events": 2,
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="engagement",
        period=_period(),
    )["data"]

    segments = {segment["key"]: segment for segment in data["segments"]}
    assert segments["power"]["label"] == "High-frequency usage"
    assert segments["active"]["label"] == "Established usage"
    assert segments["light"]["label"] == "Light usage"
    assert segments["dormant"]["label"] == "No observed usage"
    assert segments["power"]["groups"]["items"] == [
        {"group_key": "acme", "event_count": 2}
    ]
    assert segments["active"]["groups"]["items"] == [
        {"group_key": "bravo", "event_count": 1}
    ]
    assert segments["dormant"]["groups"]["items"] == [
        {"group_key": "charlie", "event_count": 0}
    ]


def test_engagement_can_classify_power_usage_by_distinct_active_days(project):
    _seed(project)
    _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, 6, tzinfo=UTC))
    _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, 13, tzinfo=UTC))
    _report(
        project,
        "active_day_engagement",
        ReportType.ENGAGEMENT,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "measurement": "active_days",
            "active_min_days": 2,
            "power_min_days": 4,
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="active_day_engagement",
        period=_period(),
    )["data"]

    segments = {segment["key"]: segment for segment in data["segments"]}
    assert data["measurement"] == "active_days"
    assert segments["power"]["groups"]["items"] == [
        {"group_key": "acme", "active_day_count": 4}
    ]
    assert segments["light"]["groups"]["items"] == [
        {"group_key": "bravo", "active_day_count": 1}
    ]


def test_activation_reports_unordered_milestone_completion(project):
    _seed(project)
    _report(
        project,
        "activation",
        ReportType.ACTIVATION,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "milestones": [
                {"key": "first_call", "label": "Started a call", "behavior_key": "call_started"},
                {
                    "key": "supervisor_listen",
                    "label": "Used supervisor listen",
                    "behavior_key": "supervisor_listen",
                },
            ],
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="activation",
        period=_period(),
    )["data"]

    assert data["basis"] == "unordered_milestones_in_period"
    assert data["activated_group_count"] == 1
    assert data["activation_rate"] == 50.0
    assert [item["completed_group_count"] for item in data["milestones"]] == [2, 1]
    assert data["groups"]["items"][0]["group_key"] == "acme"
    assert data["groups"]["items"][0]["activated"] is True


def test_feature_audit_compares_configured_features(project):
    _seed(project)
    _report(
        project,
        "feature_audit",
        ReportType.FEATURE_AUDIT,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "feature_keys": ["supervisor_listen", "supervisor_whisper"],
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="feature_audit",
        period=_period(),
    )["data"]

    assert data["eligible_group_count"] == 2
    assert [(row["feature_key"], row["adoption_rate"]) for row in data["features"]] == [
        ("supervisor_listen", 50.0),
        ("supervisor_whisper", 0.0),
    ]


def test_period_comparison_identifies_decline_inactivity_and_dormancy(project):
    _seed(project)
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="charlie",
        properties={"contact_center_status": "active", "contact_center_plan": "basic"},
    )
    _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, 20, tzinfo=UTC))
    _report(
        project,
        "usage_change",
        ReportType.PERIOD_COMPARISON,
        {
            "behavior_key": "call_started",
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "comparison_mode": "split_period",
            "change_threshold_percent": 40,
        },
    )

    data = execute_report(
        project,
        product_key="contact_center",
        report_key="usage_change",
        period=_period(),
    )["data"]

    accounts = {item["group_key"]: item for item in data["accounts"]["items"]}
    assert accounts["acme"]["status"] == "declined"
    assert accounts["acme"]["change_percent"] == -50.0
    assert accounts["bravo"]["status"] == "became_inactive"
    assert accounts["charlie"]["status"] == "dormant"
    assert data["summary"]["declined"] == 1
    assert data["summary"]["became_inactive"] == 1
    assert data["summary"]["previously_active"] == 2
    assert data["summary"]["currently_active"] == 1
    assert data["summary"]["active_change"] == -1


@pytest.mark.parametrize("entity_kind, expected", [("distinct_id", [1, 1]), ("group", [1, 0])])
def test_first_activity_trend_uses_prior_history(project, entity_kind, expected):
    _seed(project)
    _event(project, "call_initiated", "agent:3", "bravo", datetime(2025, 12, 1, tzinfo=UTC))
    _report(
        project,
        "new_entities",
        ReportType.TREND,
        {
            "behavior_key": "call_started",
            "metric": "distinct_group_count" if entity_kind == "group" else "distinct_id_count",
            "group_type": "account",
            "cohort_mode": "first_seen",
        },
    )
    data = execute_report(
        project,
        product_key="contact_center",
        report_key="new_entities",
        period=_period(),
    )["data"]
    assert [row["value"] for row in data["rows"] if row["value"]] == [
        count for count in expected if count
    ]


def test_retention_can_use_a_separate_return_behavior_and_weights_cohorts(project):
    _seed(project)
    _event(project, "listen_started", "agent:1", "acme", datetime(2026, 1, 12, tzinfo=UTC))
    _report(
        project,
        "retention",
        ReportType.RETENTION,
        {
            "behavior_key": "call_started",
            "return_behavior_key": "supervisor_listen",
            "entity_kind": "distinct_id",
            "cohort_mode": "first_seen",
        },
    )
    data = execute_report(
        project,
        product_key="contact_center",
        report_key="retention",
        period=_period(),
    )["data"]
    assert data["cohorts"]["items"][0]["periods"][1]["retained_entities"] == 1
    assert data["aggregate"][1] == {
        "offset": 1,
        "cohort_size": 3,
        "retained_entities": 1,
        "retention_rate": 33.33,
    }


def test_power_curve_uses_distinct_days_and_excludes_inactive_entities(project):
    _seed(project)
    for day in (5, 5, 6, 7):
        _event(project, "call_initiated", "agent:1", "acme", datetime(2026, 1, day, tzinfo=UTC))
    _event(project, "call_initiated", "agent:2", "acme", datetime(2026, 1, 5, tzinfo=UTC))
    _report(
        project,
        "power_usage",
        "power_usage",
        {
            "behavior_key": "call_started",
            "entity_kind": "distinct_id",
            "window_days": 7,
        },
    )
    data = execute_report(
        project,
        product_key="contact_center",
        report_key="power_usage",
        period=TimeRange.create(
            datetime(2026, 1, 5, tzinfo=UTC), datetime(2026, 1, 12, tzinfo=UTC)
        ),
    )["data"]
    assert data["active_entities"] == 2
    assert data["rows"][0] == {"active_days": 1, "entity_count": 1, "percentage": 50}
    assert data["rows"][2] == {"active_days": 3, "entity_count": 1, "percentage": 50}


def test_activation_anchors_each_account_and_requires_repeat_usage(project):
    _seed(project)
    for day in (4, 6, 7):
        _event(project, "listen_started", "agent:1", "acme", datetime(2026, 1, day, tzinfo=UTC))
    _report(
        project,
        "activation_window",
        ReportType.ACTIVATION,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "entry_behavior_key": "call_started",
            "window_days": 7,
            "milestones": [
                {
                    "key": "listen",
                    "label": "Listen",
                    "behavior_key": "supervisor_listen",
                    "minimum_events": 3,
                },
                {"key": "call", "label": "Call", "behavior_key": "call_started"},
            ],
        },
    )
    data = execute_report(
        project,
        product_key="contact_center",
        report_key="activation_window",
        period=_period(),
    )["data"]
    # Acme's Jan 4 event preceded entry, and Jan 12 is the exclusive window end.
    assert data["basis"] == "unordered_milestones_after_entry"
    assert data["eligible_group_count"] == 2
    assert data["milestones"][0]["completed_group_count"] == 0


def test_feature_audit_distinguishes_adoption_popularity_and_frequency(project):
    _seed(project)
    BehaviorDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="contact_center_activity",
        name="Contact Center activity",
        status=SemanticDefinitionStatus.PUBLISHED,
        condition={
            "any": [
                {"path": "event", "operator": "equals", "value": event}
                for event in ("call_initiated", "listen_started")
            ]
        },
    )
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="charlie",
        properties={"contact_center_status": "active", "contact_center_plan": "basic"},
    )
    _report(
        project,
        "feature_matrix",
        ReportType.FEATURE_AUDIT,
        {
            "audience_key": "active_contact_center_accounts",
            "group_type": "account",
            "feature_keys": ["supervisor_listen"],
            "feature_population_behavior_key": "call_started",
            "activity_behavior_key": "contact_center_activity",
        },
    )
    data = execute_report(
        project,
        product_key="contact_center",
        report_key="feature_matrix",
        period=_period(),
    )["data"]
    feature = data["features"][0]
    assert feature["adoption_rate"] == 33.33
    assert feature["popularity_rate"] == 50
    assert feature["frequency_rate"] == 33.33


def _behavior(project, key, condition):
    return BehaviorDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key=key,
        name=key.replace("_", " ").title(),
        status=SemanticDefinitionStatus.PUBLISHED,
        condition=condition,
    )


def _event_is(name):
    return {"path": "event", "operator": "equals", "value": name}


def _run(project, key):
    return execute_report(
        project, product_key="contact_center", report_key=key, period=_period()
    )["data"]


@pytest.mark.parametrize(
    ("finish_day", "window_days", "completed"),
    [(21, 7, 1), (27, 7, 1), (28, 7, 0), (28, None, 1)],
)
def test_funnel_conversion_window_restarts_when_a_step_repeats(
    project, finish_day, window_days, completed
):
    for name, day in (("started", 1), ("started", 20), ("finished", finish_day)):
        _event(project, name, "user:1", "acme", datetime(2026, 1, day, tzinfo=UTC))
    configuration = {
        "correlation": {"kind": "distinct_id"},
        "steps": [
            {"label": "started", "event": "started", "product": "contact_center"},
            {"label": "finished", "event": "finished", "product": "contact_center"},
        ],
    }
    if window_days:
        configuration["conversion_window_days"] = window_days
    _report(project, "flow", ReportType.FUNNEL, configuration)

    result = _run(project, "flow")

    assert result["started_cohort_count"] == 1
    assert result["completed_cohort_count"] == completed
    assert result["steps"][1]["conversion_rate_from_previous"] == completed * 100


def test_funnel_behavior_step_applies_the_complete_condition(project):
    for actor, name, plan in (
        ("free", "upgraded", "free"),
        ("paid", "upgraded", "paid"),
        ("trial", "converted", "paid"),
    ):
        Event.objects.create(
            project=project,
            uuid=uuid4(),
            event=name,
            distinct_id=actor,
            timestamp=datetime(2026, 1, 2, tzinfo=UTC),
            groups={"account": "acme"},
            properties={"product": "contact_center", "plan": plan},
        )
        _event(project, "finished", actor, "acme", datetime(2026, 1, 3, tzinfo=UTC))
    _behavior(
        project,
        "paid_start",
        {
            "all": [
                {"any": [_event_is("upgraded"), _event_is("converted")]},
                {"path": "properties.plan", "operator": "equals", "value": "paid"},
            ]
        },
    )
    _report(
        project,
        "paid_flow",
        ReportType.FUNNEL,
        {
            "correlation": {"kind": "distinct_id"},
            "steps": [
                {"behavior_key": "paid_start"},
                {"label": "finished", "event": "finished", "product": "contact_center"},
            ],
        },
    )

    result = _run(project, "paid_flow")

    assert result["steps"][0]["behavior_key"] == "paid_start"
    assert result["steps"][0]["label"] == "Paid Start"
    assert result["started_cohort_count"] == 2
    assert result["completed_cohort_count"] == 2


def test_dashboard_keeps_running_when_one_report_is_misconfigured(project):
    _seed(project)
    _report(project, "calls", ReportType.KPI, {"behavior_key": "call_started"})
    _report(project, "broken", ReportType.KPI, {"behavior_key": "missing_behavior"})
    DashboardDefinition.objects.create(
        project=project,
        product_key="contact_center",
        key="mixed",
        name="Mixed",
        status=SemanticDefinitionStatus.PUBLISHED,
        layout={"sections": [{"key": "all", "title": "All", "reports": ["broken", "calls"]}]},
    )

    result = execute_dashboard(
        project, product_key="contact_center", dashboard_key="mixed", period=_period()
    )

    broken, calls = result["sections"][0]["reports"]
    assert broken["data"] is None
    assert broken["report"]["type"] == ReportType.KPI
    assert broken["error"] == {"message": "published behavior was not found"}
    assert calls["data"]["value"] == 3


@pytest.mark.parametrize(
    ("entry_day", "status"), [(24, "not_activated"), (25, "not_activated"), (26, "in_progress")]
)
def test_activation_is_in_progress_only_while_its_window_is_open(project, entry_day, status):
    _seed(project)
    _behavior(project, "entered", _event_is("entered"))
    _behavior(project, "finished", _event_is("finished"))
    _event(project, "entered", "user:1", "acme", datetime(2026, 1, entry_day, tzinfo=UTC))
    _report(
        project,
        "onboarding",
        ReportType.ACTIVATION,
        {
            "group_type": "account",
            "audience_key": "active_contact_center_accounts",
            "entry_behavior_key": "entered",
            "window_days": 7,
            "milestones": [
                {"key": "entered", "label": "Entered", "behavior_key": "entered"},
                {"key": "finished", "label": "Finished", "behavior_key": "finished"},
            ],
        },
    )

    (account,) = _run(project, "onboarding")["groups"]["items"]

    assert account["activation_status"] == status


def test_publishing_rejects_missing_references_and_behavior_step_overrides(project):
    report = ReportDefinition(
        project=project,
        product_key="contact_center",
        key="missing",
        name="Missing",
        status=SemanticDefinitionStatus.PUBLISHED,
        report_type=ReportType.KPI,
        configuration={"behavior_key": "missing_behavior"},
    )
    with pytest.raises(ValidationError, match="missing_behavior"):
        report.full_clean()

    _behavior(project, "entered", _event_is("entered"))
    report.report_type = ReportType.FUNNEL
    report.configuration = {
        "correlation": {"kind": "distinct_id"},
        "steps": [{"behavior_key": "entered", "filters": []}, {"behavior_key": "entered"}],
    }
    with pytest.raises(ValidationError, match="behavior condition"):
        report.full_clean()


def test_activation_ignores_milestone_order_and_excludes_its_deadline(project):
    _seed(project)
    GroupProfile.objects.create(
        project=project,
        group_type="account",
        group_key="charlie",
        properties={"contact_center_status": "active", "contact_center_plan": "basic"},
    )
    for name in ("entered", "browsed", "posted"):
        _behavior(project, name, _event_is(name))
    # Entry is Jan 5, so the 14-day window ends at midnight on Jan 19.
    for account, browsed, posted in (
        ("acme", (6, 10), (6, 20)),
        ("bravo", (6, 20), (6, 10)),
        ("charlie", (6, 0), (19, 0)),
    ):
        for name, (day, hour) in (("entered", (5, 0)), ("browsed", browsed), ("posted", posted)):
            timestamp = datetime(2026, 1, day, hour, tzinfo=UTC)
            _event(project, name, f"user:{account}", account, timestamp)
    _report(
        project,
        "onboarding",
        ReportType.ACTIVATION,
        {
            "group_type": "account",
            "audience_key": "active_contact_center_accounts",
            "entry_behavior_key": "entered",
            "window_days": 14,
            "milestones": [
                {"key": "browsed", "label": "Browsed", "behavior_key": "browsed"},
                {"key": "posted", "label": "Posted", "behavior_key": "posted"},
            ],
        },
    )
    _report(
        project,
        "browse_then_post",
        ReportType.FUNNEL,
        {
            "correlation": {"kind": "distinct_id"},
            "steps": [{"behavior_key": "browsed"}, {"behavior_key": "posted"}],
        },
    )

    activation = _run(project, "onboarding")
    funnel = _run(project, "browse_then_post")

    assert activation["eligible_group_count"] == 3
    assert [item["completed_group_count"] for item in activation["milestones"]] == [3, 2]
    assert activation["activated_group_count"] == 2
    assert funnel["started_cohort_count"] == 3
    assert funnel["completed_cohort_count"] == 2
