"""Report-type executors for semantic reporting."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from django.db.models import Count, F, Max, Min, OuterRef, Q, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek
from django.utils import timezone

from analytics_platform.analytics.contracts import BoundedList, TimeRange, iso_utc
from analytics_platform.analytics.group_queries import analyze_group_funnel
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.funnel_steps import resolve_funnel_steps
from analytics_platform.semantics.models import ReportType
from analytics_platform.semantics.reporting_helpers import (
    _activity_buckets,
    _bucket_period_end,
    _bucket_start,
    _comparison_periods,
    _eligible_group_keys,
    _entity_activity,
    _first_activity,
    _group_active_day_counts,
    _group_event_counts,
    _metric_expression,
    _require_matching_group_scope,
    _time_buckets,
)
from analytics_platform.semantics.services import (
    analyze_feature_adoption,
    behavior_events,
    query_behavior_usage,
    resolve_behavior,
)


def _execute_kpi(project, product_key, config, period, *, limit, group_scope=None):
    metric = config.get("metric", "event_count")
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    aggregation = _metric_expression(metric, config.get("group_type"))

    def metric_value(target_period):
        return behavior_events(
            project,
            behavior.condition,
            target_period,
            group_scope=group_scope,
        ).aggregate(value=aggregation)["value"] or 0

    value = metric_value(period)
    duration = period.end - period.start
    previous_period = TimeRange.create(period.start - duration, period.start)
    previous_value = metric_value(previous_period)
    change = value - previous_value
    change_percent = (
        round(change * 100 / previous_value, 2) if previous_value else None
    )
    basis = query_behavior_usage(
        project,
        product_key=product_key,
        behavior_key=config["behavior_key"],
        period=period,
        group_type=config.get("group_type"),
        group_scope=group_scope,
    ).to_dict()
    if group_scope is not None:
        basis["filtered"] = True
    return {
        "metric": metric,
        "value": value,
        "basis": basis,
        "comparison": {
            "previous_value": previous_value,
            "change": change,
            "change_percent": change_percent,
        },
    }


def _execute_trend(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    query = behavior_events(project, behavior.condition, period, group_scope=group_scope)
    interval = config.get("interval", "week")
    bucket = {
        "day": TruncDay("timestamp", tzinfo=UTC),
        "week": TruncWeek("timestamp", tzinfo=UTC),
        "month": TruncMonth("timestamp", tzinfo=UTC),
    }[interval]
    metric = config.get("metric", "event_count")
    if config.get("cohort_mode") == "first_seen":
        entity_kind = "group" if metric == "distinct_group_count" else "distinct_id"
        events = behavior_events(project, behavior.condition, group_scope=group_scope)
        counts = Counter(
            _bucket_start(row["first_seen"], interval)
            for row in _first_activity(events, entity_kind, config.get("group_type"), period)
        )
        return {
            "metric": metric,
            "interval": interval,
            "cohort_mode": "first_seen",
            "rows": [
                {"period_start": iso_utc(start), "value": counts[start]}
                for start in _time_buckets(period, interval)
            ],
        }
    aggregation = _metric_expression(metric, config.get("group_type"))
    rows = (
        query.annotate(_report_bucket=bucket)
        .values("_report_bucket")
        .annotate(value=aggregation)
        .order_by("_report_bucket")
    )
    counts = {row["_report_bucket"]: row["value"] for row in rows}
    return {
        "metric": metric,
        "interval": interval,
        "rows": [
            {"period_start": iso_utc(start), "value": counts.get(start, 0)}
            for start in _time_buckets(period, interval)
        ],
    }


def _execute_ranking(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    _require_matching_group_scope(group_scope, group_type)
    metric = config.get("metric", "event_count")
    query = behavior_events(
        project, behavior.condition, period, group_scope=group_scope
    ).annotate(
        _report_group_key=KeyTextTransform(group_type, "groups")
    ).filter(_report_group_key__isnull=False)
    rows = query.values("_report_group_key").annotate(
        value=_metric_expression(metric, None)
    )
    direction = config.get("direction", "desc")
    ordering = "value" if direction == "asc" else "-value"
    rows = rows.order_by(ordering, "_report_group_key")
    total_count = rows.count()
    items = [
        {"group_key": row["_report_group_key"], "value": row["value"]}
        for row in rows[:limit]
    ]
    return {
        "metric": metric,
        "group_type": group_type,
        "direction": direction,
        "rows": BoundedList.from_items(
            items,
            limit=limit,
            total_count=total_count,
        ).to_dict(),
    }


def _execute_retention(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    entity_kind = config.get("entity_kind", "group")
    cohort_mode = config.get("cohort_mode", "active_period")
    group_type = config.get("group_type")
    if entity_kind == "group":
        _require_matching_group_scope(group_scope, group_type)
    interval = config.get("interval", "week")
    return_key = config.get("return_behavior_key")
    return_behavior = resolve_behavior(project, product_key, return_key) if return_key else behavior
    activity_by_bucket = _activity_buckets(
        behavior_events(project, return_behavior.condition, period, group_scope=group_scope),
        entity_kind,
        group_type,
        period,
        interval,
    )
    buckets = sorted(activity_by_bucket)
    if cohort_mode == "first_seen":
        entry_events = behavior_events(project, behavior.condition, group_scope=group_scope)
        cohorts_by_bucket = {bucket: set() for bucket in buckets}
        for row in _first_activity(entry_events, entity_kind, group_type, period):
            cohorts_by_bucket[_bucket_start(row["first_seen"], interval)].add(
                row["_report_entity_key"]
            )
    elif return_behavior != behavior:
        cohorts_by_bucket = _activity_buckets(
            behavior_events(project, behavior.condition, period, group_scope=group_scope),
            entity_kind,
            group_type,
            period,
            interval,
        )
    else:
        cohorts_by_bucket = activity_by_bucket
    cohorts = []
    for index, cohort_start in enumerate(buckets):
        cohort = cohorts_by_bucket.get(cohort_start, set())
        if not cohort:
            continue
        periods = []
        for offset, activity_start in enumerate(buckets[index:]):
            # Offset zero is the acquisition baseline.
            retained = (
                len(cohort) if offset == 0 else len(cohort & activity_by_bucket[activity_start])
            )
            period_end = _bucket_period_end(activity_start, interval)
            complete = period_end <= period.end
            periods.append(
                {
                    "offset": offset,
                    "period_start": iso_utc(activity_start),
                    "retained_groups": retained,
                    "retained_entities": retained,
                    "retention_rate": round(retained * 100 / len(cohort), 2),
                    "complete": complete,
                }
            )
        cohorts.append(
            {
                "cohort_start": iso_utc(cohort_start),
                "cohort_size": len(cohort),
                "periods": periods,
            }
        )
    aggregate_counts = {}
    for cohort in cohorts:
        for row in cohort["periods"]:
            if not row.get("complete", True):
                continue
            retained, size = aggregate_counts.get(row["offset"], (0, 0))
            aggregate_counts[row["offset"]] = (
                retained + row["retained_entities"],
                size + cohort["cohort_size"],
            )
    return {
        "behavior_key": behavior.key,
        "return_behavior_key": return_behavior.key,
        "aggregate": [
            {
                "offset": offset,
                "cohort_size": size,
                "retained_entities": retained,
                "retention_rate": round(retained * 100 / size, 2),
            }
            for offset, (retained, size) in sorted(aggregate_counts.items())
        ],
        "entity_kind": entity_kind,
        "cohort_mode": cohort_mode,
        "group_type": group_type,
        "interval": interval,
        "basis": (
            "entities_first_seen_in_each_period_and_seen_again_later"
            if cohort_mode == "first_seen"
            else "entities_active_in_each_period_and_seen_again_later"
        ),
        "cohorts": BoundedList.from_items(
            cohorts,
            limit=limit,
            total_count=len(cohorts),
        ).to_dict(),
    }


def _execute_power_usage(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    entity_kind = config.get("entity_kind", "distinct_id")
    group_type = config.get("group_type")
    window_days = config["window_days"]
    end = _bucket_start(period.end, "day")
    start = end - timedelta(days=window_days)
    if start < period.start:
        return {
            "entity_kind": entity_kind,
            "group_type": group_type,
            "window": None,
            "window_days": window_days,
            "active_entities": None,
            "rows": [],
        }
    window = TimeRange.create(start, end)
    events = behavior_events(project, behavior.condition, window, group_scope=group_scope)
    days_per_entity = (
        _entity_activity(events, entity_kind, group_type)
        .values("_report_entity_key")
        .annotate(active_days=Count(TruncDay("timestamp", tzinfo=UTC), distinct=True))
        .values_list("active_days", flat=True)
    )
    distribution = Counter(days_per_entity)
    total = sum(distribution.values())
    return {
        "entity_kind": entity_kind,
        "group_type": group_type,
        "window": window.as_dict(),
        "window_days": window_days,
        "active_entities": total,
        "rows": [
            {
                "active_days": day,
                "entity_count": distribution[day],
                "percentage": round(100 * distribution[day] / total, 2) if total else None,
            }
            for day in range(1, window_days + 1)
        ],
    }


def _execute_slipping_away(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(project, product_key, config, group_scope)
    inactivity_days = config["inactivity_days"]
    minimum_prior_events = config.get("minimum_prior_events", 1)
    # Days that have not happened yet are not inactivity.
    observed_until = min(period.end, timezone.now())
    inactivity_cutoff = observed_until - timedelta(days=inactivity_days)
    aggregates = {
        row["_report_group_key"]: row
        for row in (
            behavior_events(project, behavior.condition, period=None)
            .filter(timestamp__lt=period.end)
            .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
            .filter(_report_group_key__in=eligible_keys)
            .values("_report_group_key")
            .annotate(
                prior_event_count=Count("id", filter=Q(timestamp__lt=inactivity_cutoff)),
                recent_event_count=Count("id", filter=Q(timestamp__gte=inactivity_cutoff)),
                last_seen_at=Max("timestamp"),
            )
        )
    }
    slipping = []
    for group_key in eligible_keys:
        values = aggregates.get(
            group_key,
            {"prior_event_count": 0, "recent_event_count": 0, "last_seen_at": None},
        )
        prior = values["prior_event_count"] or 0
        recent = values["recent_event_count"] or 0
        last_seen = values["last_seen_at"]
        if prior < minimum_prior_events or recent or last_seen is None:
            continue
        slipping.append(
            {
                "group_key": group_key,
                "last_seen_at": iso_utc(last_seen),
                "inactive_days": (observed_until - last_seen).days,
                "prior_event_count": prior,
                "recent_event_count": recent,
            }
        )
    slipping.sort(key=lambda item: (-item["inactive_days"], item["group_key"]))
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "inactivity_days": inactivity_days,
        "minimum_prior_events": minimum_prior_events,
        "inactivity_cutoff": iso_utc(inactivity_cutoff),
        "slipping_group_count": len(slipping),
        "groups": BoundedList.from_items(
            slipping,
            limit=limit,
            total_count=len(slipping),
        ).to_dict(),
        "interpretation": (
            "Observed inactivity indicates behavioral risk only; it does not establish "
            "subscription churn or cancellation."
        ),
    }


def _execute_seat_utilization(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(project, product_key, config, group_scope)
    licensed_property = config["licensed_seat_property"]
    active_rows = (
        behavior_events(project, behavior.condition, period)
        .annotate(_report_group_key=KeyTextTransform(group_type, "groups"))
        .filter(_report_group_key__in=eligible_keys)
        .values("_report_group_key")
        .annotate(active_seats=Count("distinct_id", distinct=True))
    )
    active_by_group = {
        row["_report_group_key"]: row["active_seats"] for row in active_rows
    }
    profiles = GroupProfile.objects.filter(
        project=project,
        group_type=group_type,
        group_key__in=eligible_keys,
    ).values("group_key", "properties")
    accounts = []
    missing = 0
    for profile in profiles:
        licensed = profile["properties"].get(licensed_property)
        if isinstance(licensed, bool) or not isinstance(licensed, (int, float)) or licensed < 0:
            missing += 1
            continue
        licensed = int(licensed)
        active = active_by_group.get(profile["group_key"], 0)
        accounts.append(
            {
                "group_key": profile["group_key"],
                "licensed_seats": licensed,
                "active_seats": active,
                "unused_seats": max(licensed - active, 0),
                "utilization_rate": round(active * 100 / licensed, 2) if licensed else 0.0,
            }
        )
    accounts.sort(key=lambda item: (item["utilization_rate"], item["group_key"]))
    licensed_total = sum(item["licensed_seats"] for item in accounts)
    active_total = sum(item["active_seats"] for item in accounts)
    unused_total = sum(item["unused_seats"] for item in accounts)
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "licensed_seat_property": licensed_property,
        "summary": {
            "licensed_seats": licensed_total,
            "active_seats": active_total,
            "unused_seats": unused_total,
            "utilization_rate": (
                round(active_total * 100 / licensed_total, 2)
                if licensed_total
                else 0.0
            ),
            "accounts_with_missing_seat_data": missing,
        },
        "accounts": BoundedList.from_items(
            accounts,
            limit=limit,
            total_count=len(accounts),
        ).to_dict(),
    }


def _execute_engagement(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(project, product_key, config, group_scope)
    measurement = config.get("measurement", "event_count")
    if measurement == "active_days":
        counts = _group_active_day_counts(
            project, behavior.condition, period, group_type, eligible_keys
        )
        count_field = "active_day_count"
        normalized_field = "normalized_active_day_count"
        active_field = "active_min_days"
        power_field = "power_min_days"
    else:
        counts = _group_event_counts(
            project, behavior.condition, period, group_type, eligible_keys
        )
        count_field = "event_count"
        normalized_field = "normalized_event_count"
        active_field = "active_min_events"
        power_field = "power_min_events"
    active_min = config[active_field]
    power_min = config[power_field]
    normalization_days = config.get("normalization_days")
    period_days = (period.end - period.start).total_seconds() / 86_400
    segment_rows = {"power": [], "active": [], "light": [], "dormant": []}
    for group_key in eligible_keys:
        observed_count = counts.get(group_key, 0)
        normalized_count = (
            observed_count * normalization_days / period_days
            if normalization_days is not None
            else observed_count
        )
        if normalized_count >= power_min:
            segment = "power"
        elif normalized_count >= active_min:
            segment = "active"
        elif observed_count:
            segment = "light"
        else:
            segment = "dormant"
        item = {"group_key": group_key, count_field: observed_count}
        if normalization_days is not None:
            item[normalized_field] = round(normalized_count, 2)
        segment_rows[segment].append(item)
    labels = {
        "power": "High-frequency usage",
        "active": "Established usage",
        "light": "Light usage",
        "dormant": "No observed usage",
    }
    segments = []
    for key in ("power", "active", "light", "dormant"):
        items = sorted(
            segment_rows[key],
            key=lambda item: (-item[count_field], item["group_key"]),
        )
        segments.append(
            {
                "key": key,
                "label": labels[key],
                "count": len(items),
                "groups": BoundedList.from_items(
                    items,
                    limit=limit,
                    total_count=len(items),
                ).to_dict(),
            }
        )
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "measurement": measurement,
        "state_basis": "current_group_profile",
        "thresholds": {
            active_field: active_min,
            power_field: power_min,
            **(
                {"normalization_days": normalization_days}
                if normalization_days is not None
                else {}
            ),
        },
        "eligible_group_count": len(eligible_keys),
        "segments": segments,
    }


def _execute_activation(project, product_key, config, period, *, limit, group_scope=None):
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(project, product_key, config, group_scope)
    entry_key = config.get("entry_behavior_key")
    entry_time = None
    if entry_key:
        entry_behavior = resolve_behavior(project, product_key, entry_key)
        entries = _entity_activity(
            behavior_events(project, entry_behavior.condition), "group", group_type
        ).filter(_report_entity_key__in=eligible_keys)
        eligible_keys = {
            row["_report_entity_key"]
            for row in entries.values("_report_entity_key")
            .annotate(first_seen=Min("timestamp"))
            .filter(first_seen__gte=period.start, first_seen__lt=period.end)
        }
        entry_time = Subquery(
            entries.filter(_report_entity_key=OuterRef("_report_entity_key"))
            .order_by("timestamp")
            .values("timestamp")[:1]
        )
    completion_by_group = {key: [] for key in eligible_keys}
    milestones = []
    for milestone in config["milestones"]:
        behavior = resolve_behavior(project, product_key, milestone["behavior_key"])
        events = _entity_activity(
            behavior_events(project, behavior.condition, period), "group", group_type
        ).filter(_report_entity_key__in=eligible_keys)
        if entry_time is not None:
            events = events.alias(_entry_time=entry_time).filter(
                timestamp__gte=F("_entry_time"),
                timestamp__lt=F("_entry_time") + timedelta(days=config["window_days"]),
            )
        completed_keys = set(
            events.values("_report_entity_key")
            .annotate(event_count=Count("id"))
            .filter(event_count__gte=milestone.get("minimum_events", 1))
            .values_list("_report_entity_key", flat=True)
        )
        for key in completed_keys:
            completion_by_group[key].append(milestone["key"])
        milestones.append(
            {
                "key": milestone["key"],
                "label": milestone["label"],
                "behavior_key": behavior.key,
                "completed_group_count": len(completed_keys),
                "completion_rate": (
                    round(len(completed_keys) * 100 / len(eligible_keys), 2)
                    if eligible_keys
                    else 0.0
                ),
            }
        )
    required_count = len(milestones)
    entry_times = {}
    if entry_key:
        entry_times = {
            row["_report_entity_key"]: row["first_seen"]
            for row in entries.values("_report_entity_key").annotate(
                first_seen=Min("timestamp")
            )
        }
    window_days = config.get("window_days")
    groups = []
    for key in eligible_keys:
        completed = completion_by_group[key]
        activated = len(completed) == required_count
        if activated:
            activation_status = "activated"
        elif entry_key and key in entry_times and window_days is not None:
            window_end = entry_times[key] + timedelta(days=window_days)
            activation_status = (
                "in_progress" if period.end < window_end else "not_activated"
            )
        else:
            activation_status = "not_activated"
        groups.append(
            {
                "group_key": key,
                "completed_milestone_keys": completed,
                "completed_milestone_count": len(completed),
                "activated": activated,
                "activation_status": activation_status,
            }
        )
    groups.sort(key=lambda row: (-row["completed_milestone_count"], row["group_key"]))
    activated_count = sum(row["activated"] for row in groups)
    return {
        "audience_key": audience.key,
        "group_type": group_type,
        "basis": "unordered_milestones_after_entry"
        if entry_key
        else "unordered_milestones_in_period",
        **(
            {"entry_behavior_key": entry_key, "window_days": config["window_days"]}
            if entry_key
            else {}
        ),
        "eligible_group_count": len(eligible_keys),
        "activated_group_count": activated_count,
        "activation_rate": (
            round(activated_count * 100 / len(eligible_keys), 2) if eligible_keys else 0.0
        ),
        "milestones": milestones,
        "groups": BoundedList.from_items(groups, limit=limit, total_count=len(groups)).to_dict(),
    }


def _execute_feature_audit(project, product_key, config, period, *, limit, group_scope=None):
    _require_matching_group_scope(group_scope, config["group_type"])
    features = []
    eligible_count = 0
    population_key = config.get("feature_population_behavior_key")
    if population_key:
        group_type = config["group_type"]
        eligible_keys, _ = _eligible_group_keys(project, product_key, config, group_scope)

        active_day_cache: dict[str, set[tuple[str, datetime]]] = {}

        def active_days(behavior_key):
            if behavior_key not in active_day_cache:
                behavior = resolve_behavior(project, product_key, behavior_key)
                events = behavior_events(project, behavior.condition, period)
                active_day_cache[behavior_key] = set(
                    _entity_activity(events, "group", group_type)
                    .filter(_report_entity_key__in=eligible_keys)
                    .annotate(_day=TruncDay("timestamp", tzinfo=UTC))
                    .values_list("_report_entity_key", "_day")
                    .distinct()
                )
            return active_day_cache[behavior_key]

        feature_population = {key for key, _ in active_days(population_key)}
        product_days = active_days(config["activity_behavior_key"])
    for feature_key in config["feature_keys"]:
        result = analyze_feature_adoption(
            project,
            product_key=product_key,
            feature_key=feature_key,
            audience_key=config["audience_key"],
            period=period,
            group_type=config["group_type"],
            limit=limit,
            eligible_group_keys=group_scope[1] if group_scope else None,
        ).to_dict()
        eligible_count = result["denominator"]
        features.append(
            {
                "feature_key": result["feature"]["key"],
                "feature_name": result["feature"]["name"],
                "behavior_key": result["feature"]["behavior_key"],
                "adopting_group_count": result["numerator"],
                "eligible_group_count": result["denominator"],
                "adoption_rate": result["adoption_rate"],
                "event_count": result["event_depth"]["total_matching_events"],
            }
        )
        if population_key:
            feature_days = active_days(result["feature"]["behavior_key"])
            feature_groups = {key for key, _ in feature_days}
            popularity_count = len(feature_groups & feature_population)
            frequency_count = len(feature_days & product_days)
            features[-1].update(
                {
                    "popularity_numerator": popularity_count,
                    "popularity_denominator": len(feature_population),
                    "popularity_rate": (
                        round(100 * popularity_count / len(feature_population), 2)
                        if feature_population
                        else None
                    ),
                    "frequency_numerator": frequency_count,
                    "frequency_denominator": len(product_days),
                    "frequency_rate": (
                        round(100 * frequency_count / len(product_days), 2)
                        if product_days
                        else None
                    ),
                }
            )
    return {
        "audience_key": config["audience_key"],
        "group_type": config["group_type"],
        "eligible_group_count": eligible_count,
        "features": features,
    }


def _execute_period_comparison(project, product_key, config, period, *, limit, group_scope=None):
    behavior = resolve_behavior(project, product_key, config["behavior_key"])
    group_type = config["group_type"]
    eligible_keys, audience = _eligible_group_keys(project, product_key, config, group_scope)
    comparison_mode = config.get("comparison_mode", "previous_period")
    comparison_period, current_period = _comparison_periods(config, period)
    previous = _group_event_counts(
        project,
        behavior.condition,
        comparison_period,
        group_type,
        eligible_keys,
    )
    current = _group_event_counts(
        project,
        behavior.condition,
        current_period,
        group_type,
        eligible_keys,
    )
    threshold = float(config.get("change_threshold_percent", 50))
    summary = {
        "newly_active": 0,
        "became_inactive": 0,
        "declined": 0,
        "increased": 0,
        "steady": 0,
        "dormant": 0,
        "previously_active": 0,
        "currently_active": 0,
        "active_change": 0,
    }
    accounts = []
    for group_key in eligible_keys:
        previous_events = previous.get(group_key, 0)
        current_events = current.get(group_key, 0)
        summary["previously_active"] += int(previous_events > 0)
        summary["currently_active"] += int(current_events > 0)
        if previous_events == 0 and current_events == 0:
            status = "dormant"
            change_percent = None
            summary["dormant"] += 1
        elif previous_events == 0:
            status = "newly_active"
            change_percent = None
            summary["newly_active"] += 1
        elif current_events == 0:
            status = "became_inactive"
            change_percent = -100.0
            summary["became_inactive"] += 1
        else:
            change_percent = round(
                (current_events - previous_events) * 100 / previous_events,
                2,
            )
            if change_percent <= -threshold:
                status = "declined"
                summary["declined"] += 1
            elif change_percent >= threshold:
                status = "increased"
                summary["increased"] += 1
            else:
                status = "steady"
                summary["steady"] += 1
        accounts.append(
            {
                "group_key": group_key,
                "previous_events": previous_events,
                "current_events": current_events,
                "change_percent": change_percent,
                "status": status,
            }
        )
    priority = {
        "became_inactive": 0,
        "declined": 1,
        "newly_active": 2,
        "increased": 3,
        "steady": 4,
        "dormant": 5,
    }
    summary["active_change"] = summary["currently_active"] - summary["previously_active"]
    accounts.sort(
        key=lambda item: (
            priority[item["status"]],
            item["change_percent"] if item["change_percent"] is not None else 0,
            item["group_key"],
        )
    )
    return {
        "behavior_key": behavior.key,
        "audience_key": audience.key,
        "group_type": group_type,
        "state_basis": "current_group_profile",
        "comparison_mode": comparison_mode,
        "comparison_period": comparison_period.as_dict(),
        "current_period": current_period.as_dict(),
        "change_threshold_percent": threshold,
        "summary": summary,
        "accounts": BoundedList.from_items(
            accounts,
            limit=limit,
            total_count=len(accounts),
        ).to_dict(),
        "interpretation": (
            "Statuses describe observed behavior changes and do not establish churn, "
            "cancellation, or causation."
        ),
    }


def _execute_feature_adoption(project, product_key, config, period, *, limit, group_scope=None):
    _require_matching_group_scope(group_scope, config["group_type"])
    return analyze_feature_adoption(
        project,
        product_key=product_key,
        feature_key=config["feature_key"],
        audience_key=config["audience_key"],
        period=period,
        group_type=config["group_type"],
        limit=limit,
        eligible_group_keys=group_scope[1] if group_scope else None,
    ).to_dict()


def _execute_funnel(project, product_key, config, period, *, limit, group_scope=None):
    if group_scope is not None:
        group_type = config["correlation"].get("group_type", config.get("group_type"))
        _require_matching_group_scope(group_scope, group_type)
    window_days = config.get("conversion_window_days")
    data = analyze_group_funnel(
        project,
        group_type=config.get("group_type"),
        period=period,
        steps=resolve_funnel_steps(project, product_key, config["steps"], period),
        correlation=config["correlation"],
        group_filters=config.get("group_filters", ()),
        state_basis=config.get("state_basis"),
        conversion_window=timedelta(days=window_days) if window_days is not None else None,
        allowed_group_keys=group_scope[1] if group_scope else None,
    )
    if group_scope is not None:
        # Dashboard filters select accounts by their profile today; the report's own group
        # filters keep the state basis that was reviewed.
        data["dashboard_filter_state_basis"] = "current_group_profile"
    return data


EXECUTORS = {
    ReportType.KPI: _execute_kpi,
    ReportType.TREND: _execute_trend,
    ReportType.RANKING: _execute_ranking,
    ReportType.FEATURE_ADOPTION: _execute_feature_adoption,
    ReportType.FUNNEL: _execute_funnel,
    ReportType.RETENTION: _execute_retention,
    ReportType.POWER_USAGE: _execute_power_usage,
    ReportType.ENGAGEMENT: _execute_engagement,
    ReportType.PERIOD_COMPARISON: _execute_period_comparison,
    ReportType.SLIPPING_AWAY: _execute_slipping_away,
    ReportType.SEAT_UTILIZATION: _execute_seat_utilization,
    ReportType.ACTIVATION: _execute_activation,
    ReportType.FEATURE_AUDIT: _execute_feature_audit,
}
