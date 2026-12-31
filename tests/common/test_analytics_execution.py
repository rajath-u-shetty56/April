"""HTTP and MCP must apply, and explain, the same execution limits."""

import pytest
from django.db import connection
from mcp.server.mcpserver.exceptions import ToolError

from analytics_platform.common.analytics_execution import (
    AnalyticsLimitError,
    run_bounded_analytics_query,
)
from analytics_platform.mcp_adapter import server

pytestmark = pytest.mark.django_db(transaction=True)


def _sleep(seconds, times=1):
    with connection.cursor() as cursor:
        for _ in range(times):
            cursor.execute("SELECT pg_sleep(%s)", [seconds])


def test_http_and_mcp_explain_a_slow_statement_the_same_way(project, settings):
    settings.ANALYTICS_QUERY_TIMEOUT_MS = 50

    with pytest.raises(AnalyticsLimitError, match="time limit") as http_error:
        run_bounded_analytics_query(lambda: _sleep(2))
    with pytest.raises(ToolError) as mcp_error:
        server._execute(lambda _project: _sleep(2), project.pk)

    assert str(mcp_error.value) == str(http_error.value)


def test_many_fast_statements_share_one_time_budget(settings):
    settings.ANALYTICS_REQUEST_TIMEOUT_MS = 100

    with pytest.raises(AnalyticsLimitError, match="time limit"):
        run_bounded_analytics_query(lambda: _sleep(0.03, times=20))


def test_other_database_errors_are_not_reported_as_limits(settings):
    from django.db import ProgrammingError

    def broken():
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM missing_table")

    with pytest.raises(ProgrammingError):
        run_bounded_analytics_query(broken)
