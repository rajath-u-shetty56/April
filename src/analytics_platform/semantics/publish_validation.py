from __future__ import annotations

from django.db import models

from analytics_platform.semantics.reporting_contracts import ReportConfigurationError


def validate_report_references(
    project,
    *,
    product_key: str,
    report_type: str,
    configuration: dict[str, object],
) -> None:
    from analytics_platform.semantics.models import (
        AudienceDefinition,
        BehaviorDefinition,
        FeatureDefinition,
    )

    if report_type in {"kpi", "trend", "ranking", "power_usage"}:
        _require_published(
            BehaviorDefinition,
            project,
            product_key=product_key,
            key=configuration["behavior_key"],
            label="behavior",
        )
    elif report_type == "feature_adoption":
        _require_published(
            FeatureDefinition,
            project,
            product_key=product_key,
            key=configuration["feature_key"],
            label="feature",
        )
        _require_published(
            AudienceDefinition,
            project,
            product_key=product_key,
            key=configuration["audience_key"],
            label="audience",
        )
    elif report_type == "feature_audit":
        _require_published(
            AudienceDefinition,
            project,
            product_key=product_key,
            key=configuration["audience_key"],
            label="audience",
        )
        for feature_key in configuration["feature_keys"]:
            _require_published(
                FeatureDefinition,
                project,
                product_key=product_key,
                key=feature_key,
                label="feature",
            )
        if population := configuration.get("feature_population_behavior_key"):
            _require_published(
                BehaviorDefinition,
                project,
                product_key=product_key,
                key=population,
                label="behavior",
            )
        if activity := configuration.get("activity_behavior_key"):
            _require_published(
                BehaviorDefinition,
                project,
                product_key=product_key,
                key=activity,
                label="behavior",
            )
    elif report_type == "retention":
        _require_published(
            BehaviorDefinition,
            project,
            product_key=product_key,
            key=configuration["behavior_key"],
            label="behavior",
        )
        if return_key := configuration.get("return_behavior_key"):
            _require_published(
                BehaviorDefinition,
                project,
                product_key=product_key,
                key=return_key,
                label="behavior",
            )
    elif report_type in {"engagement", "period_comparison", "slipping_away", "seat_utilization"}:
        _require_published(
            BehaviorDefinition,
            project,
            product_key=product_key,
            key=configuration["behavior_key"],
            label="behavior",
        )
        _require_published(
            AudienceDefinition,
            project,
            product_key=product_key,
            key=configuration["audience_key"],
            label="audience",
        )
    elif report_type == "activation":
        _require_published(
            AudienceDefinition,
            project,
            product_key=product_key,
            key=configuration["audience_key"],
            label="audience",
        )
        if entry := configuration.get("entry_behavior_key"):
            _require_published(
                BehaviorDefinition,
                project,
                product_key=product_key,
                key=entry,
                label="behavior",
            )
        for milestone in configuration["milestones"]:
            _require_published(
                BehaviorDefinition,
                project,
                product_key=product_key,
                key=milestone["behavior_key"],
                label="behavior",
            )
    elif report_type == "funnel":
        for step in configuration["steps"]:
            if step.get("behavior_key"):
                _require_published(
                    BehaviorDefinition,
                    project,
                    product_key=product_key,
                    key=step["behavior_key"],
                    label="behavior",
                )


def validate_dashboard_references(
    project,
    *,
    product_key: str,
    layout: dict[str, object],
    extra_report_keys: set[str] | None = None,
) -> None:
    from analytics_platform.semantics.models import (
        BehaviorDefinition,
        FeatureDefinition,
        ReportDefinition,
        SemanticDefinitionStatus,
    )

    report_keys = [
        report_key
        for section in layout["sections"]
        for report_key in section["reports"]
    ]
    existing = set(
        ReportDefinition.objects.filter(
            project=project,
            key__in=report_keys,
            status=SemanticDefinitionStatus.PUBLISHED,
        )
        .filter(models.Q(product_key=product_key) | models.Q(product_key=""))
        .values_list("key", flat=True)
    )
    if extra_report_keys:
        existing |= extra_report_keys
    missing = [key for key in report_keys if key not in existing]
    if missing:
        raise ReportConfigurationError(
            f"Dashboard references unknown published reports: {missing[0]!r}."
        )

    account_health = layout.get("account_health")
    if not isinstance(account_health, dict):
        return
    for field in (
        "comparison_report_key",
        "engagement_report_key",
        "slipping_report_key",
        "activation_report_key",
    ):
        _require_published_report(
            project,
            product_key=product_key,
            key=account_health[field],
        )
    _require_published(
        BehaviorDefinition,
        project,
        product_key=product_key,
        key=account_health["primary_behavior_key"],
        label="behavior",
    )
    for feature_key in account_health.get("feature_keys", []):
        _require_published(
            FeatureDefinition,
            project,
            product_key=product_key,
            key=feature_key,
            label="feature",
        )


def _require_published(model, project, *, product_key: str, key: str, label: str) -> None:
    from analytics_platform.semantics.models import SemanticDefinitionStatus

    queryset = model.objects.filter(
        project=project,
        key=key,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    if not queryset.filter(models.Q(product_key=product_key) | models.Q(product_key="")).exists():
        raise ReportConfigurationError(f"Published {label} {key!r} was not found.")


def _require_published_report(project, *, product_key: str, key: str) -> None:
    from analytics_platform.semantics.models import ReportDefinition, SemanticDefinitionStatus

    queryset = ReportDefinition.objects.filter(
        project=project,
        key=key,
        status=SemanticDefinitionStatus.PUBLISHED,
    )
    if not queryset.filter(models.Q(product_key=product_key) | models.Q(product_key="")).exists():
        raise ReportConfigurationError(f"Published report {key!r} was not found.")