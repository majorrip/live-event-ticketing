"""For pytest. Needs only a database and Redis; the secrets here protect nothing."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only")
os.environ.setdefault("PAYMENT_WEBHOOK_SECRET", "test-only")
os.environ["DB_POOL"] = "0"  # each test thread opens its own real connection
os.environ["ALLOW_TEST_CLOCK"] = "0"

from .settings import *  # noqa: F403
