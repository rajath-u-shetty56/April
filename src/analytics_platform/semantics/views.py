from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from rest_framework import status
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from analytics_platform.analytics.contracts import AnalyticsInputError, TimeRange
from analytics_platform.catalog.models import Project
from analytics_platform.semantics.reporting import (
    execute_account_health,
    execute_dashboard,
    resolve_dashboard,
)
from analytics_platform.semantics.serializers import DashboardResultQuerySerializer


class DashboardResultView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, project_id, dashboard_key):
        project = get_object_or_404(Project, pk=project_id)
        serializer = DashboardResultQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data
        try:
            period = TimeRange.create(query["start"], query["end"])
            result = execute_dashboard(
                project,
                product_key=query["product_key"],
                dashboard_key=dashboard_key,
                period=period,
                limit=query["limit"],
            )
        except AnalyticsInputError as error:
            return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


@staff_member_required
def dashboard_demo(request, project_id, product_key, dashboard_key):
    project = get_object_or_404(Project, pk=project_id)
    try:
        dashboard = resolve_dashboard(project, product_key, dashboard_key)
    except AnalyticsInputError as error:
        raise Http404(str(error)) from error
    api_url = reverse(
        "dashboard-results",
        kwargs={"project_id": project.pk, "dashboard_key": dashboard.key},
    )
    initial_period = _initial_period(request)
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
            "api_url": api_url,
            "dashboard_bootstrap": {
                "apiUrl": api_url,
                "dashboardName": dashboard.name,
                "productKey": product_key,
                "initialStart": initial_period["start"] if initial_period else None,
                "initialEnd": initial_period["end"] if initial_period else None,
                "accountUrlTemplate": account_url_template,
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
        health = execute_account_health(
            project,
            product_key=product_key,
            dashboard_key=dashboard_key,
            group_key=group_key,
            period=period,
        )
    except AnalyticsInputError as error:
        raise Http404(str(error)) from error
    dashboard_url = reverse(
        "dashboard-demo",
        kwargs={
            "project_id": project.pk,
            "product_key": product_key,
            "dashboard_key": dashboard_key,
        },
    )
    dashboard_url = f"{dashboard_url}?{urlencode(period.as_dict())}"
    return render(
        request,
        "semantics/account_health.html",
        {
            "health": health,
            "product_key": product_key,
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
