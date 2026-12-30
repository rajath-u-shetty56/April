from __future__ import annotations

import json
from collections.abc import Callable

from django.conf import settings
from django.db import connection, transaction

from analytics_platform.analytics.contracts import AnalyticsInputError


def set_analytics_statement_timeout() -> None:
    if connection.vendor != "postgresql":
        return
    if connection.get_autocommit():
        raise RuntimeError("analytics statement timeout requires an active transaction")
    timeout = settings.ANALYTICS_QUERY_TIMEOUT_MS
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('statement_timeout', %s, true)",
            [f"{timeout}ms"],
        )


def enforce_analytics_response_size(payload: object) -> None:
    encoded = json.dumps(payload, default=str).encode("utf-8")
    if len(encoded) > settings.ANALYTICS_MAX_RESPONSE_BYTES:
        raise AnalyticsInputError(
            "Analytics result exceeds the configured response size; narrow the query"
        )


def run_bounded_analytics_query[T](operation: Callable[[], T]) -> T:
    with transaction.atomic():
        set_analytics_statement_timeout()
        result = operation()
        enforce_analytics_response_size(result)
        return result