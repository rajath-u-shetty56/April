from django.urls import path

from analytics_platform.semantics.views import dashboard_demo

urlpatterns = [
    path(
        "projects/<uuid:project_id>/products/<slug:product_key>/dashboards/"
        "<slug:dashboard_key>/",
        dashboard_demo,
        name="dashboard-demo",
    ),
]
