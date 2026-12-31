import pytest
from asgiref.sync import SyncToAsync
from django.db import connections

from analytics_platform.catalog.models import Project, Workspace


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup):
    """Close the connection of asgiref's shared thread so the test database can be dropped."""
    yield
    SyncToAsync.single_thread_executor.submit(connections.close_all).result()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def workspace(db):
    return Workspace.objects.create(key="acme", name="Acme")


@pytest.fixture
def project(workspace):
    return Project.objects.create(workspace=workspace, key="main", name="Main")
