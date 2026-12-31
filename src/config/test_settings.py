"""Settings for pytest: defaults match compose.yaml, so no .env file is required.

An exported variable or a local .env still wins, for example to use another PostgreSQL port.
Django always creates a separate test database on that server.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
os.environ.setdefault("DATABASE_URL", "postgresql://analytics:analytics@localhost:5432/analytics")
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret")

from config.settings import *  # noqa: E402, F403
