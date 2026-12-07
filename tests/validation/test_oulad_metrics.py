"""Opt-in public-data verification. See docs/research/oulad-stress-test.md."""

import csv
import io
import json
import os
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from io import StringIO
from statistics import median
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

import pytest
from asgiref.sync import async_to_sync
from django.core.management import call_command
from django.urls import reverse
from mcp.client import Client
from rest_framework.test import APIClient

from analytics_platform.analytics.contracts import TimeRange
from analytics_platform.events.models import Event
from analytics_platform.ingestion.credentials import create_credential
from analytics_platform.ingestion.service import ingest_event
from analytics_platform.mcp_adapter.server import create_server
from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    FeatureDefinition,
    ReportDefinition,
)
from analytics_platform.semantics.reporting import execute_report

PRODUCT = "open_university"
MODULE = "BBB"
PRESENTATION = "2014J"
ANCHOR = datetime(2014, 10, 1, tzinfo=UTC)
START_DAY, END_DAY = -30, 47  # Monday-to-Monday, with earlier activity retained.
DAY = timedelta(days=1)
ARCHIVE = os.getenv("APRIL_OULAD_ZIP")

pytestmark = pytest.mark.django_db(transaction=True)
requires_oulad = pytest.mark.skipif(
    not ARCHIVE, reason="set APRIL_OULAD_ZIP to run the public-data test"
)


def read_rows(archive, filename):
    with archive.open(filename) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig") as stream:
        yield from csv.reader(stream)


def load_offerings(sizes, *, before_day=None):
    registrations = {module: {} for module in sizes}
    activity = {module: [] for module in sizes}
    with ZipFile(ARCHIVE) as archive:
        for module, presentation, student, registered, _ in read_rows(
            archive, "studentRegistration.csv"
        ):
            if module in sizes and presentation == PRESENTATION and registered not in ("", "?"):
                registrations[module][student] = int(registered)

        overlap = Counter(student for enrolled in registrations.values() for student in enrolled)
        for module, enrolled in registrations.items():
            # Select shared learners first so cross-offering deduplication is exercised.
            ranked = sorted(
                enrolled, key=lambda key: (-overlap[key], uuid5(NAMESPACE_URL, f"oulad:{key}"))
            )
            registrations[module] = {
                student: enrolled[student] for student in ranked[: sizes[module]]
            }
        resources = {
            (module, site): kind
            for site, module, presentation, kind, *_ in read_rows(archive, "vle.csv")
            if module in sizes and presentation == PRESENTATION
        }
        for module, presentation, student, site, day, clicks in read_rows(
            archive, "studentVle.csv"
        ):
            if (
                presentation == PRESENTATION
                and student in registrations.get(module, ())
                and (before_day is None or int(day) < before_day)
            ):
                activity[module].append(
                    (student, site, resources[module, site], int(day), int(clicks))
                )
    assert {module: len(enrolled) for module, enrolled in registrations.items()} == sizes
    assert all(activity.values())
    return registrations, activity


def load_slice():
    sample_size = int(os.getenv("APRIL_OULAD_LEARNERS", "24"))
    assert sample_size > 0
    registrations, activity = load_offerings({MODULE: sample_size})
    return registrations[MODULE], activity[MODULE]


def payload(event, student, day, groups, properties, source_key, *, module=MODULE):
    return {
        "uuid": str(uuid5(NAMESPACE_URL, f"oulad:{module}:{PRESENTATION}:{event}:{source_key}")),
        "event": event,
        "distinct_id": student,
        "timestamp": (ANCHOR + day * DAY).isoformat(),
        "groups": groups,
        "properties": properties,
    }


def dataset_events(registrations, activity, *, module=MODULE):
    course = f"{module}-{PRESENTATION}"
    for student, day in registrations.items():
        enrollment = f"{course}:{student}"
        yield payload(
            "$groupidentify",
            student,
            day,
            {},
            {
                "$group_type": "enrollment",
                "$group_key": enrollment,
                "$group_set": {"course": course},
            },
            student,
            module=module,
        )
        yield payload(
            "registration",
            student,
            day,
            {"course_offering": course, "enrollment": enrollment},
            {"product": PRODUCT},
            student,
            module=module,
        )
    occurrences = Counter()
    for student, site, kind, day, clicks in activity:
        row_key = (student, site, day, clicks)
        occurrences[row_key] += 1
        yield payload(
            "learning_activity",
            student,
            day,
            {"course_offering": course, "enrollment": f"{course}:{student}"},
            {"product": PRODUCT, "resource": site, "activity_type": kind, "sum_click": clicks},
            f"{student}:{site}:{day}:{clicks}:{occurrences[row_key]}",
            module=module,
        )


def configure_dashboard(project):
    scope = {"project": project, "product_key": PRODUCT, "status": "published"}

    def equals(path, value):
        return {"path": path, "operator": "equals", "value": value}

    for key, condition in {
        "learning": equals("event", "learning_activity"),
        "registration": equals("event", "registration"),
        "forum": {
            "all": [
                equals("event", "learning_activity"),
                equals("properties.activity_type", "forumng"),
            ],
        },
    }.items():
        BehaviorDefinition.objects.create(**scope, key=key, name=key, condition=condition)
    AudienceDefinition.objects.create(
        **scope,
        key="enrolled",
        name="Enrolled sample",
        object_type="enrollment",
        condition={"path": "group.course", "operator": "exists"},
    )
    FeatureDefinition.objects.create(
        **scope,
        key="forum",
        name="Forum",
        behavior=BehaviorDefinition.objects.get(
            project=project,
            key="forum",
        ),
    )
    learning = {"behavior_key": "learning"}
    group = {"group_type": "enrollment", "audience_key": "enrolled"}
    reports = {
        "active": ("trend", {**learning, "metric": "distinct_id_count", "interval": "day"}),
        "new": (
            "trend",
            {
                **learning,
                "metric": "distinct_id_count",
                "interval": "day",
                "cohort_mode": "first_seen",
            },
        ),
        "power_7": ("power_usage", {**learning, "window_days": 7}),
        "power_30": ("power_usage", {**learning, "window_days": 30}),
        "retention": (
            "retention",
            {
                "behavior_key": "registration",
                "return_behavior_key": "learning",
                "entity_kind": "distinct_id",
                "cohort_mode": "first_seen",
            },
        ),
        "forum_audit": (
            "feature_audit",
            {
                **group,
                "feature_keys": ["forum"],
                "feature_population_behavior_key": "learning",
                "activity_behavior_key": "learning",
            },
        ),
        "activation": (
            "activation",
            {
                **group,
                "entry_behavior_key": "registration",
                "window_days": 14,
                "milestones": [
                    {
                        "key": "learning",
                        "label": "Learning",
                        "behavior_key": "learning",
                        "minimum_events": 2,
                    },
                    {"key": "forum", "label": "Forum", "behavior_key": "forum"},
                ],
            },
        ),
    }
    for key, (report_type, configuration) in reports.items():
        ReportDefinition.objects.create(
            **scope,
            key=key,
            name=key,
            report_type=report_type,
            configuration=configuration,
        )
    DashboardDefinition.objects.create(
        **scope,
        key="validation",
        name="OULAD verification",
        layout={
            "group_type": "enrollment",
            "filter_properties": ["course"],
            "sections": [{"key": "metrics", "title": "Metrics", "reports": list(reports)}],
        },
    )


def check_csv_results(data, registrations, activity):
    all_days = defaultdict(set)
    in_range = defaultdict(set)
    forum = set()
    for student, _, kind, day, _ in activity:
        all_days[student].add(day)
        if START_DAY <= day < END_DAY:
            in_range[student].add(day)
            if kind == "forumng":
                forum.add((student, day))
    assert forum
    assert sum(len(days) for days in in_range.values()) > len(forum)

    def day_number(timestamp):
        return (datetime.fromisoformat(timestamp) - ANCHOR).days

    assert {day_number(row["period_start"]): row["value"] for row in data["active"]["rows"]} == {
        day: sum(day in days for days in all_days.values())
        for day in range(START_DAY, END_DAY)
        if any(day in days for days in all_days.values())
    }
    assert [row["value"] for row in data["new"]["rows"]] == [
        sum(min(days) == day for days in all_days.values()) for day in range(START_DAY, END_DAY)
    ]
    for width in (7, 30):
        used = Counter(
            sum(END_DAY - width <= day < END_DAY for day in days) for days in all_days.values()
        )
        active = sum(count for days, count in used.items() if days)
        result = data[f"power_{width}"]
        assert result["active_entities"] == active
        assert result["rows"] == [
            {
                "active_days": days,
                "entity_count": used[days],
                "percentage": round(100 * used[days] / active, 2) if active else None,
            }
            for days in range(1, width + 1)
        ]
    feature = data["forum_audit"]["features"][0]
    adopters = len({student for student, _ in forum})
    assert feature["adopting_group_count"] == adopters
    assert feature["eligible_group_count"] == len(registrations)
    assert feature["popularity_denominator"] == len(in_range)
    assert feature["frequency_numerator"] == len(forum)
    assert feature["frequency_denominator"] == sum(map(len, in_range.values()))
    assert feature["adoption_rate"] == round(100 * adopters / len(registrations), 2)
    assert feature["popularity_rate"] == round(100 * adopters / len(in_range), 2)
    assert feature["frequency_rate"] == round(
        100 * len(forum) / sum(map(len, in_range.values())), 2
    )

    entrants = {
        student: day for student, day in registrations.items() if START_DAY <= day < END_DAY
    }
    assert entrants
    cohorts = data["retention"]["cohorts"]["items"]
    assert sum(cohort["cohort_size"] for cohort in cohorts) == len(entrants)
    weighted = defaultdict(lambda: [0, 0])
    for cohort in cohorts:
        start = day_number(cohort["cohort_start"])
        students = {student for student, day in entrants.items() if start <= day < start + 7}
        assert cohort["cohort_size"] == len(students)
        for cell in cohort["periods"]:
            offset = cell["offset"]
            next_week = start + 7 * offset
            returned = sum(
                offset == 0 or any(next_week <= day < next_week + 7 for day in in_range[student])
                for student in students
            )
            assert cell["retained_entities"] == returned
            weighted[offset][0] += returned
            weighted[offset][1] += len(students)
    assert data["retention"]["aggregate"] == [
        {
            "offset": offset,
            "retained_entities": count,
            "cohort_size": size,
            "retention_rate": round(100 * count / size, 2),
        }
        for offset, (count, size) in sorted(weighted.items())
    ]

    qualifying = Counter(
        student
        for student, _, _, day, _ in activity
        if student in entrants and entrants[student] <= day < min(entrants[student] + 14, END_DAY)
    )
    forum_activated = {
        student
        for student, day in forum
        if student in entrants and entrants[student] <= day < entrants[student] + 14
    }
    activation = data["activation"]
    assert activation["eligible_group_count"] == len(entrants)
    assert [item["completed_group_count"] for item in activation["milestones"]] == [
        sum(count >= 2 for count in qualifying.values()),
        len(forum_activated),
    ]
    assert activation["activated_group_count"] == sum(
        qualifying[student] >= 2 for student in forum_activated
    )


def ingest_events(credential, events, expected_status=201):
    start = perf_counter()
    for event in events:
        result, status = ingest_event(credential, event, request_id="oulad")
        assert status == expected_status, result
    return perf_counter() - start


@pytest.fixture
def dashboard_client(project, django_user_model):
    http = APIClient()
    http.force_authenticate(
        django_user_model.objects.create_user(username="oulad-review", is_staff=True)
    )

    def get(params, *, dashboard_key="validation"):
        endpoint = reverse(
            "dashboard-results", kwargs={"project_id": project.pk, "dashboard_key": dashboard_key}
        )
        response = http.get(endpoint, params)
        assert response.status_code == 200, response.data
        return response

    return get


def dashboard_params(start=START_DAY, end=END_DAY):
    return {
        "product_key": PRODUCT,
        "start": (ANCHOR + start * DAY).isoformat(),
        "end": (ANCHOR + end * DAY).isoformat(),
    }


async def mcp_dashboard(client, params, *, dashboard_key="validation"):
    result = await client.call_tool(
        "run_semantic_dashboard", {**params, "dashboard_key": dashboard_key}
    )
    assert not result.is_error, result.content
    return result.structured_content


@requires_oulad
def test_oulad_csv_agrees_with_dashboard_and_mcp(project, dashboard_client, tmp_path):
    registrations, activity = load_slice()
    ingest_started = perf_counter()
    credential, _ = create_credential(project, name="OULAD fixture")
    events = iter(dataset_events(registrations, activity))
    first = next(events)
    ingest_events(credential, (first,))
    ingest_events(credential, (first,), expected_status=200)
    ingest_events(credential, events)
    ingest_seconds = perf_counter() - ingest_started

    configure_dashboard(project)
    params = dashboard_params()
    dashboard_started = perf_counter()
    response = dashboard_client(params)
    dashboard_seconds = perf_counter() - dashboard_started

    async def mcp_results():
        async with Client(create_server(project.pk)) as client:
            return await mcp_dashboard(client, params)

    mcp_started = perf_counter()
    mcp_result = async_to_sync(mcp_results)()
    mcp_seconds = perf_counter() - mcp_started
    assert response.json() == mcp_result
    reports = report_data(response.json())
    check_csv_results(reports, registrations, activity)
    print(
        f"OULAD: {len(registrations)} enrollments, {len(activity)} activity rows; "
        f"{len(reports)} reports matched CSV, HTTP and MCP. "
        f"Ingest {ingest_seconds:.2f}s, dashboard {dashboard_seconds:.3f}s, "
        f"MCP {mcp_seconds:.3f}s, HTTP response {len(response.content)} bytes."
    )

    config = tmp_path / "learning-pm.json"
    config.write_text(
        json.dumps(
            {
                "product_key": PRODUCT,
                "dashboard_key": "learning_pm",
                "name": "Learning activity overview",
                "activity_behavior_key": "learning",
                "activity_interval": "day",
                "entry_behavior_key": "registration",
                "group_type": "enrollment",
                "audience_key": "enrolled",
                "feature_keys": ["forum"],
                "inactivity_days": 14,
                "filter_properties": ["course"],
                "activation": {
                    "window_days": 14,
                    "milestones": [
                        {
                            "key": "learning",
                            "label": "Learning",
                            "behavior_key": "learning",
                            "minimum_events": 2,
                        },
                        {"key": "forum", "label": "Forum", "behavior_key": "forum"},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    call_command(
        "configure_pm_dashboard",
        project_id=str(project.pk),
        config=str(config),
        apply=True,
        stdout=StringIO(),
    )
    template_http = dashboard_client(params, dashboard_key="learning_pm").json()

    async def template_mcp():
        async with Client(create_server(project.pk)) as client:
            discovery = await client.call_tool(
                "discover_semantic_reporting", {"product_key": PRODUCT}
            )
            assert not discovery.is_error, discovery.content
            assert any(
                dashboard["key"] == "learning_pm"
                for dashboard in discovery.structured_content["dashboards"]["items"]
            )
            return await mcp_dashboard(client, params, dashboard_key="learning_pm")

    assert async_to_sync(template_mcp)() == template_http
    template_reports = report_data(template_http)
    for legacy_key, template_key in (
        ("active", "active_users"),
        ("new", "new_users"),
        ("power_7", "power_users"),
        ("retention", "retention_users"),
        ("activation", "activation"),
    ):
        assert template_reports[f"learning_pm_{template_key}"] == reports[legacy_key]
    feature = template_reports["learning_pm_feature_audit"]["features"][0]
    print(
        f"Reusable PM template: {len(template_reports)} discovered reports; "
        f"forum adoption {feature['adopting_group_count']}/{feature['eligible_group_count']}."
    )


def report_data(response):
    return {
        report["report"]["key"]: report["data"]
        for section in response["sections"]
        for report in section["reports"]
    }


def assert_multi_course_totals(data, registrations, activity):
    actors_by_day = defaultdict(set)
    enrollments_by_day = defaultdict(set)
    learning_days, forum_days = set(), set()
    first_activity = {}
    for module, rows in activity.items():
        for student, _, kind, day, _ in rows:
            first_activity[student] = min(first_activity.get(student, day), day)
            if START_DAY <= day < END_DAY:
                actors_by_day[day].add(student)
                enrollments_by_day[day].add((module, student))
                learning_days.add((module, student, day))
                if kind == "forumng":
                    forum_days.add((module, student, day))

    assert any(len(enrollments_by_day[day]) > len(actors) for day, actors in actors_by_day.items())
    assert [row["value"] for row in data["active"]["rows"]] == [
        len(actors_by_day[day]) for day in sorted(actors_by_day)
    ]
    assert [row["value"] for row in data["new"]["rows"]] == [
        sum(first == day for first in first_activity.values()) for day in range(START_DAY, END_DAY)
    ]
    for width in (7, 30):
        active_days = Counter(
            student
            for day, actors in actors_by_day.items()
            if END_DAY - width <= day < END_DAY
            for student in actors
        )
        histogram = Counter(active_days.values())
        curve = data[f"power_{width}"]
        assert curve["active_entities"] == len(active_days)
        assert [row["entity_count"] for row in curve["rows"]] == [
            histogram[day] for day in range(1, width + 1)
        ]

    first_registration = {}
    for enrolled in registrations.values():
        for student, day in enrolled.items():
            first_registration[student] = min(first_registration.get(student, day), day)
    active_weeks = {
        day: set().union(*(actors_by_day[date] for date in range(day, day + 7)))
        for day in range(START_DAY, END_DAY, 7)
    }
    weighted = defaultdict(lambda: [0, 0])
    for start in active_weeks:
        entrants = {actor for actor, day in first_registration.items() if start <= day < start + 7}
        if not entrants:
            continue
        for offset, week in enumerate(range(start, END_DAY, 7)):
            weighted[offset][0] += len(entrants)
            weighted[offset][1] += len(entrants if offset == 0 else entrants & active_weeks[week])
    assert data["retention"]["aggregate"] == [
        {
            "offset": offset,
            "cohort_size": size,
            "retained_entities": returned,
            "retention_rate": round(100 * returned / size, 2),
        }
        for offset, (size, returned) in sorted(weighted.items())
    ]

    active_enrollments = {(module, student) for module, student, _ in learning_days}
    adopting = {(module, student) for module, student, _ in forum_days}
    audit = data["forum_audit"]["features"][0]
    population = sum(map(len, registrations.values()))
    assert audit["eligible_group_count"] == population
    assert audit["adopting_group_count"] == audit["popularity_numerator"] == len(adopting)
    assert audit["popularity_denominator"] == len(active_enrollments)
    assert audit["frequency_denominator"] == len(learning_days)
    assert audit["frequency_numerator"] == len(forum_days)
    assert audit["adoption_rate"] == round(100 * len(adopting) / population, 2)
    assert audit["frequency_rate"] == round(100 * len(forum_days) / len(learning_days), 2)
    assert audit["popularity_rate"] == round(100 * len(adopting) / len(active_enrollments), 2)

    entrants = {
        (module, student): day
        for module, enrolled in registrations.items()
        for student, day in enrolled.items()
        if START_DAY <= day < END_DAY
    }
    qualifying = Counter()
    forum = set()
    for module, rows in activity.items():
        for student, _, kind, day, _ in rows:
            key = module, student
            if key in entrants and entrants[key] <= day < min(entrants[key] + 14, END_DAY):
                qualifying[key] += 1
                if kind == "forumng":
                    forum.add(key)
    activation = data["activation"]
    assert activation["eligible_group_count"] == len(entrants)
    assert activation["activated_group_count"] == sum(qualifying[key] >= 2 for key in forum)


@requires_oulad
@pytest.mark.skipif(
    not os.getenv("APRIL_OULAD_ROUND_TWO"),
    reason="set APRIL_OULAD_ROUND_TWO=1 to run the multi-offering replay",
)
def test_oulad_multiple_offerings_and_replay(project, dashboard_client):
    registrations, activity = load_offerings(
        {"DDD": 60, "EEE": 100, "CCC": 140}, before_day=END_DAY
    )
    events = [
        event
        for module, enrolled in registrations.items()
        for event in dataset_events(enrolled, activity[module], module=module)
    ]
    configure_dashboard(project)
    credential, _ = create_credential(project, name="OULAD round two")

    # Hold back all the first-day activity for one learner who has a later day in range.
    actor_days = defaultdict(set)
    for rows in activity.values():
        for student, _, _, day, _ in rows:
            actor_days[student].add(day)
    late_actor, delayed_first, later_day = next(
        (actor, *sorted(days)[:2])
        for actor, days in sorted(actor_days.items())
        if len(days) >= 2 and min(days) >= START_DAY and sorted(days)[1] < END_DAY
    )
    late, initial = [], []
    for event in events:
        is_late = (
            event["event"] == "learning_activity"
            and event["distinct_id"] == late_actor
            and event["timestamp"] == (ANCHOR + delayed_first * DAY).isoformat()
        )
        (late if is_late else initial).append(event)
    assert late
    initial_seconds = ingest_events(credential, initial)
    before = report_data(dashboard_client(dashboard_params()).json())["new"]["rows"]
    late_seconds = ingest_events(credential, late)
    complete_response = dashboard_client(dashboard_params())
    complete = complete_response.json()
    results = report_data(complete)
    after = results["new"]["rows"]
    assert (
        after[delayed_first - START_DAY]["value"] == before[delayed_first - START_DAY]["value"] + 1
    )
    assert after[later_day - START_DAY]["value"] == before[later_day - START_DAY]["value"] - 1
    assert_multi_course_totals(results, registrations, activity)
    print(
        f"Round two loaded {len(events)} events in {initial_seconds + late_seconds:.2f}s.",
        flush=True,
    )

    scoped_dashboards = {}
    for module, enrolled in registrations.items():
        course = f"{module}-{PRESENTATION}"
        scoped = dashboard_client(
            {**dashboard_params(), "profile_filters": json.dumps({"course": course})}
        ).json()
        check_csv_results(report_data(scoped), enrolled, activity[module])
        scoped_dashboards[course] = scoped

    later = report_data(dashboard_client(dashboard_params(19, END_DAY)).json())
    assert later["new"]["rows"] == after[19 - START_DAY :]
    empty = report_data(dashboard_client(dashboard_params(300, 307)).json())
    assert empty["active"]["rows"] == []
    assert empty["power_7"]["active_entities"] == 0
    assert all(row["percentage"] is None for row in empty["power_7"]["rows"])
    short = report_data(dashboard_client(dashboard_params(END_DAY - 3, END_DAY)).json())
    assert short["power_7"]["window"] is None
    assert short["power_7"]["active_entities"] is None

    limited = report_data(dashboard_client({**dashboard_params(), "limit": 5}).json())
    assert limited["activation"]["groups"]["returned_count"] == 5
    assert (
        limited["activation"]["groups"]["total_count"]
        == results["activation"]["eligible_group_count"]
    )
    assert (
        limited["activation"]["activated_group_count"]
        == results["activation"]["activated_group_count"]
    )
    assert limited["retention"]["aggregate"] == results["retention"]["aggregate"]

    replay_seconds = ingest_events(credential, events, expected_status=200)
    assert Event.objects.filter(project=project).count() == len(events)
    assert dashboard_client(dashboard_params()).json() == complete

    http_times = []
    for _ in range(3):
        start = perf_counter()
        assert dashboard_client(dashboard_params()).json() == complete
        http_times.append(perf_counter() - start)

    async def check_mcp():
        times = []
        async with Client(create_server(project.pk)) as client:
            for _ in range(3):
                start = perf_counter()
                assert await mcp_dashboard(client, dashboard_params()) == complete
                times.append(perf_counter() - start)
            for course, expected in scoped_dashboards.items():
                params = {**dashboard_params(), "profile_filters": {"course": course}}
                assert await mcp_dashboard(client, params) == expected
        return times

    mcp_times = async_to_sync(check_mcp)()
    print(
        f"Round two: {sum(map(len, registrations.values()))} enrollments, "
        f"{sum(map(len, activity.values()))} activity rows, {len(events)} total events; "
        f"replay {replay_seconds:.2f}s, HTTP median {median(http_times):.3f}s, "
        f"MCP median {median(mcp_times):.3f}s, response {len(complete_response.content)} bytes."
    )


def test_learning_activation_and_funnel_timestamp_boundaries(project):
    """Use explicit synthetic timestamps for boundaries the source CSV cannot show."""
    registrations = {"ordered": 5, "reversed": 5, "deadline": 5}
    activity = [
        ("ordered", "browse", "resource", 6, 1),
        ("ordered", "forum", "forumng", 6, 1),
        ("reversed", "forum", "forumng", 6, 1),
        ("reversed", "browse", "resource", 6, 1),
        ("deadline", "browse", "resource", 6, 1),
        ("deadline", "forum", "forumng", 19, 1),
    ]
    credential, _ = create_credential(project, name="Timestamp fixture")
    minutes = {
        ("ordered", "browse"): 10,
        ("ordered", "forum"): 20,
        ("reversed", "forum"): 10,
        ("reversed", "browse"): 20,
    }
    for event in dataset_events(registrations, activity):
        if event["event"] == "learning_activity":
            minute = minutes.get((event["distinct_id"], event["properties"]["resource"]), 0)
            event["timestamp"] = (
                datetime.fromisoformat(event["timestamp"]) + timedelta(minutes=minute)
            ).isoformat()
        result, status = ingest_event(credential, event, request_id="oulad-boundary")
        assert status == 201, result

    configure_dashboard(project)
    ReportDefinition.objects.create(
        project=project,
        product_key=PRODUCT,
        status="published",
        key="browse_then_forum",
        name="Browse then forum",
        report_type="funnel",
        configuration={
            "correlation": {"kind": "distinct_id"},
            "steps": [
                {
                    "event": "learning_activity",
                    "product": PRODUCT,
                    "label": kind,
                    "filters": [
                        {"property_name": "activity_type", "operator": "eq", "value": kind}
                    ],
                }
                for kind in ("resource", "forumng")
            ],
        },
    )
    # The report ends after the activation deadline, so exclusion comes from the deadline.
    period = TimeRange.create(ANCHOR + 5 * DAY, ANCHOR + 20 * DAY)
    activation = execute_report(
        project,
        product_key=PRODUCT,
        report_key="activation",
        period=period,
    )["data"]
    funnel = execute_report(
        project,
        product_key=PRODUCT,
        report_key="browse_then_forum",
        period=period,
    )["data"]

    assert activation["eligible_group_count"] == 3
    assert activation["activated_group_count"] == 2
    assert [item["completed_group_count"] for item in activation["milestones"]] == [2, 2]
    assert funnel["started_cohort_count"] == 3
    assert funnel["completed_cohort_count"] == 2
