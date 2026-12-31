"""Settings for pytest: identical on every machine, whatever the local .env contains.

Only DATABASE_URL is read from the environment or .env, for example to use another PostgreSQL
port. Django always creates a separate test database on that server. Values are set in the
environment so that server processes started by a test inherit them.
"""

import os
from pathlib import Path

from dotenv import dotenv_values

dotenv = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
os.environ.setdefault(
    "DATABASE_URL",
    dotenv.get("DATABASE_URL") or "postgresql://analytics:analytics@localhost:5432/analytics",
)
os.environ.update(
    DJANGO_SECRET_KEY="test-only-secret",
    DJANGO_DEBUG="false",
    DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1",
    INGESTION_MAX_REQUEST_BYTES="1048576",
    INGESTION_MAX_PROPERTY_BYTES="65536",
    INGESTION_MAX_BATCH_EVENTS="500",
    INGESTION_MAX_GROUPS="5",
    ANALYTICS_QUERY_TIMEOUT_MS="15000",
    ANALYTICS_REQUEST_TIMEOUT_MS="60000",
    ANALYTICS_MAX_RESPONSE_BYTES="1048576",
)

from config.settings import *  # noqa: E402, F403
