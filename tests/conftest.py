from urllib.parse import quote

import pytest
from django.db import connection

from analytics_platform.catalog.models import Project, Workspace


@pytest.fixture
def workspace(db):
    return Workspace.objects.create(key="acme", name="Acme")


@pytest.fixture
def project(workspace):
    return Project.objects.create(workspace=workspace, key="main", name="Main")


@pytest.fixture
def active_test_database_url(db) -> str:
    """URL of the migrated test database, for tests that start a separate process."""
    settings = connection.settings_dict
    user = quote(str(settings.get("USER") or ""), safe="")
    password = quote(str(settings.get("PASSWORD") or ""), safe="")
    credentials = user
    if password:
        credentials = f"{user}:{password}"
    if credentials:
        credentials += "@"
    host = settings.get("HOST") or "localhost"
    port = f":{settings['PORT']}" if settings.get("PORT") else ""
    name = quote(str(settings["NAME"]), safe="")
    return f"postgresql://{credentials}{host}{port}/{name}"
