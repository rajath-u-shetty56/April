from django.urls import path

from analytics_platform.semantics.views import DashboardResultView

urlpatterns = [
    path(
        "projects/<uuid:project_id>/dashboards/<slug:dashboard_key>/results/",
        DashboardResultView.as_view(),
        name="dashboard-results",
    ),
]
