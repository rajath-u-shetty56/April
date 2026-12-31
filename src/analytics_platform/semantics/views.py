import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import CharField, Func
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response

from analytics_platform.analytics.contracts import (
    AnalyticsInputError,
    AnalyticsNotFoundError,
    TimeRange,
)
from analytics_platform.catalog.models import Project
from analytics_platform.common.analytics_execution import run_bounded_analytics_query
from analytics_platform.common.views import StaffAPIView
from analytics_platform.group_analytics.models import GroupProfile
from analytics_platform.semantics.account_health import execute_account_health
from analytics_platform.semantics.reporting import execute_dashboard, resolve_dashboard
from analytics_platform.semantics.reporting_contracts import (
    validate_dashboard_profile_filters,
)
from analytics_platform.semantics.serializers import DashboardResultQuerySerializer

MAX_FILTER_OPTIONS = 200


class DashboardResultView(StaffAPIView):
    def get(self, request, project_id, dashboard_key):
        project = get_object_or_404(Project, pk=project_id)
        serializer = DashboardResultQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data
        try:
            period = TimeRange.create(query["start"], query["end"])
            result = run_bounded_analytics_query(
                lambda: execute_dashboard(
                    project,
                    product_key=query["product_key"],
                    dashboard_key=dashboard_key,
                    period=period,
                    limit=query["limit"],
                    profile_filters=query["profile_filters"],
                )
            )
        except AnalyticsInputError as error:
            return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


@staff_member_required
def dashboard_demo(request, project_id, product_key, dashboard_key):
    project = get_object_or_404(Project, pk=project_id)

    def load_page():
        dashboard = resolve_dashboard(project, product_key, dashboard_key)
        return dashboard, _dashboard_filter_options(project, dashboard)

    try:
        dashboard, filter_options = run_bounded_analytics_query(load_page)
    except AnalyticsNotFoundError as error:
        raise Http404(str(error)) from error
    except AnalyticsInputError as error:
        return HttpResponse(str(error), status=400, content_type="text/plain")
    api_url = reverse(
        "dashboard-results",
        kwargs={"project_id": project.pk, "dashboard_key": dashboard.key},
    )
    initial_period = _initial_period(request)
    account_url_template = None
    if dashboard.layout.get("account_health"):
        account_url_template = reverse(
            "account-health-demo",
            kwargs={
                "project_id": project.pk,
                "product_key": product_key,
                "dashboard_key": dashboard.key,
                "group_key": "__group_key__",
            },
        )
    return render(
        request,
        "semantics/dashboard_demo.html",
        {
            "dashboard_name": dashboard.name,
            "product_key": product_key,
            "product_name": product_key.replace("_", " ").title(),
            "api_url": api_url,
            "dashboard_bootstrap": {
                "apiUrl": api_url,
                "dashboardName": dashboard.name,
                "productKey": product_key,
                "initialStart": initial_period["start"] if initial_period else None,
                "initialEnd": initial_period["end"] if initial_period else None,
                "accountUrlTemplate": account_url_template,
                "groupType": dashboard.layout.get("group_type"),
                "filterOptions": filter_options,
            },
        },
    )


@staff_member_required
def account_health_demo(
    request,
    project_id,
    product_key,
    dashboard_key,
    group_key,
):
    project = get_object_or_404(Project, pk=project_id)
    period = _requested_period(request)
    if period is None:
        end = datetime.now(UTC)
        period = TimeRange.create(end - timedelta(days=30), end)
    try:
        health = run_bounded_analytics_query(
            lambda: execute_account_health(
                project,
                product_key=product_key,
                dashboard_key=dashboard_key,
                group_key=group_key,
                period=period,
            )
        )
    except AnalyticsNotFoundError as error:
        raise Http404(str(error)) from error
    except AnalyticsInputError as error:
        return HttpResponse(str(error), status=400, content_type="text/plain")
    dashboard_url = reverse(
        "dashboard-demo",
        kwargs={
            "project_id": project.pk,
            "product_key": product_key,
            "dashboard_key": dashboard_key,
        },
    )
    dashboard_query = period.as_dict()
    raw_filters = request.GET.get("profile_filters")
    if raw_filters:
        try:
            filters = validate_dashboard_profile_filters(json.loads(raw_filters))
        except ValueError:
            pass
        else:
            dashboard_query["profile_filters"] = json.dumps(filters)
    dashboard_url = f"{dashboard_url}?{urlencode(dashboard_query)}"
    return render(
        request,
        "semantics/account_health.html",
        {
            "health": health,
            "product_key": product_key,
            "product_name": product_key.replace("_", " ").title(),
            "dashboard_url": dashboard_url,
        },
    )


def _initial_period(request):
    period = _requested_period(request)
    return period.as_dict() if period else None


def _requested_period(request):
    start = request.GET.get("start")
    end = request.GET.get("end")
    if not start or not end:
        return None
    try:
        return TimeRange.create(
            datetime.fromisoformat(start),
            datetime.fromisoformat(end),
        )
    except (AnalyticsInputError, TypeError, ValueError):
        return None


def _dashboard_filter_options(project, dashboard):
    properties = dashboard.layout.get("filter_properties", [])
    group_type = dashboard.layout.get("group_type")
    if not properties or not group_type:
        return []
    labels = (dashboard.layout.get("account_health") or {}).get("profile_property_labels", {})
    profiles = GroupProfile.objects.filter(project=project, group_type=group_type)
    return [
        {
            "property": property_name,
            "label": labels.get(property_name, property_name.replace("_", " ").title()),
            "values": list(
                profiles.alias(
                    _type=Func(
                        KeyTransform(property_name, "properties"),
                        function="jsonb_typeof",
                        output_field=CharField(),
                    )
                )
                .annotate(_value=KeyTextTransform(property_name, "properties"))
                .filter(_type="string")
                .exclude(_value="")
                .order_by("_value")
                .values_list("_value", flat=True)
                .distinct()[:MAX_FILTER_OPTIONS]
            ),
        }
        for property_name in properties
    ]
