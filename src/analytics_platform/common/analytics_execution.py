from __future__ import annotations

import json
from collections.abc import Callable
from time import monotonic

from django.conf import settings
from django.db import OperationalError, connection, transaction
from psycopg.errors import QueryCanceled
from pydantic import BaseModel

from analytics_platform.analytics.contracts import AnalyticsInputError

TIME_LIMIT_MESSAGE = "Analytics query exceeded the configured time limit; narrow the query"


class AnalyticsLimitError(AnalyticsInputError):
    """A query exceeded a configured execution limit."""


def set_analytics_statement_timeout() -> None:
    if connection.get_autocommit():
        raise RuntimeError("analytics statement timeout requires an active transaction")
    timeout = settings.ANALYTICS_QUERY_TIMEOUT_MS
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('statement_timeout', %s, true)",
            [f"{timeout}ms"],
        )


def enforce_analytics_response_size(payload: object) -> None:
    if isinstance(payload, BaseModel):
        payload = payload.model_dump(mode="json")
    encoded = json.dumps(payload, default=str).encode("utf-8")
    if len(encoded) > settings.ANALYTICS_MAX_RESPONSE_BYTES:
        raise AnalyticsLimitError(
            "Analytics result exceeds the configured response size; narrow the query"
        )


def _request_budget():
    """Stop starting statements once a request has used its total time allowance."""
    deadline = monotonic() + settings.ANALYTICS_REQUEST_TIMEOUT_MS / 1000

    def execute_within_budget(execute, sql, params, many, context):
        if monotonic() > deadline:
            raise AnalyticsLimitError(TIME_LIMIT_MESSAGE)
        return execute(sql, params, many, context)

    return execute_within_budget


def run_bounded_analytics_query[T](operation: Callable[[], T]) -> T:
    """Run one HTTP or MCP analytics request within the configured time and size limits."""
    try:
        with transaction.atomic(), connection.execute_wrapper(_request_budget()):
            set_analytics_statement_timeout()
            result = operation()
            enforce_analytics_response_size(result)
            return result
    except OperationalError as error:
        if isinstance(error.__cause__, QueryCanceled):
            raise AnalyticsLimitError(TIME_LIMIT_MESSAGE) from error
        raise
