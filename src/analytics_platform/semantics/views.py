from datetime import datetime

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
from analytics_platform.semantics.reporting import execute_dashboard, resolve_dashboard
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
            },
        },
    )


def _initial_period(request):
    start = request.GET.get("start")
    end = request.GET.get("end")
    if not start or not end:
        return None
    try:
        return TimeRange.create(
            datetime.fromisoformat(start),
            datetime.fromisoformat(end),
        ).as_dict()
    except (AnalyticsInputError, TypeError, ValueError):
        return None
