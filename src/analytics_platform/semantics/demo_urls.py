from django.urls import path

from analytics_platform.semantics.views import account_health_demo, dashboard_demo

urlpatterns = [
    path(
        "projects/<uuid:project_id>/products/<slug:product_key>/dashboards/"
        "<slug:dashboard_key>/",
        dashboard_demo,
        name="dashboard-demo",
    ),
    path(
        "projects/<uuid:project_id>/products/<slug:product_key>/dashboards/"
        "<slug:dashboard_key>/accounts/<slug:group_key>/",
        account_health_demo,
        name="account-health-demo",
    ),
]
