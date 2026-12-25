"""Settings. Everything secret or environment-specific comes from the environment.

Any variable FOO can also be given as FOO_FILE, a path to a file holding the value
(how docker compose passes the secrets it generates on first start).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str:
    if value := os.environ.get(name):
        return value
    if path := os.environ.get(f"{name}_FILE"):
        return Path(path).read_text().strip()
    if default is None:
        raise ImproperlyConfigured(f"Set {name} or {name}_FILE")
    return default


SECRET_KEY = env("DJANGO_SECRET_KEY")
PAYMENT_WEBHOOK_SECRET = env("PAYMENT_WEBHOOK_SECRET")

DEBUG = env("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = env("ALLOWED_HOSTS", "localhost,127.0.0.1,api").split(",")
CSRF_TRUSTED_ORIGINS = env("PUBLIC_URL", "http://localhost:8080").split(",")
PUBLIC_URL = CSRF_TRUSTED_ORIGINS[0]

# Lets the demo move the server clock (see ticketing/clock.py). Never set in production.
ALLOW_TEST_CLOCK = env("ALLOW_TEST_CLOCK", "0") == "1"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.postgres",
    "rest_framework",
    "channels",
    "ticketing",
    "gateway",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "ticketing.middleware.server_time",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "ticketing"),
        "USER": env("POSTGRES_USER", "ticketing"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "OPTIONS": {
            # SSD storage, and queries too short to be worth compiling.
            "options": "-c random_page_cost=1.1 -c jit=off",
            # Tests open one connection per thread instead.
            "pool": False
            if env("DB_POOL", "1") == "0"
            else {"min_size": 2, "max_size": 20, "timeout": 10},
        },
    }
}

REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [REDIS_URL], "capacity": 500},
    }
}

AUTH_USER_MODEL = "ticketing.User"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env("COOKIE_SECURE", "0") == "1"
SESSION_COOKIE_AGE = 60 * 60 * 12

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["ticketing.api.auth.SessionAuth"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "ticketing.api.errors.exception_handler",
}

CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_IGNORE_RESULT = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 2}
CELERY_BEAT_SCHEDULE = {
    "sweep-expired-holds": {"task": "ticketing.tasks.sweep_expired_holds", "schedule": 5},
    "issue-missing-tickets": {"task": "ticketing.tasks.issue_missing_tickets", "schedule": 15},
    "prune-seat-changes": {"task": "ticketing.tasks.prune_seat_changes", "schedule": 3600},
}

# Where the fake gateway sends its webhooks (server to server, not through the browser).
GATEWAY_WEBHOOK_URL = env("GATEWAY_WEBHOOK_URL", "http://localhost:8000/webhooks/payment")

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
APPEND_SLASH = False
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
