"""Starts the real thing (API, worker, web) on its own database and Redis number, then drives it
with a browser. Needs a local PostgreSQL, Redis and Chrome; see README."""

import os
import re
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

import pytest
import redis
from playwright.sync_api import Browser, Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
API, WEB = 8001, 8081
BASE = f"http://localhost:{WEB}"
ENV = os.environ | {
    "POSTGRES_DB": "ticketing_e2e",
    # Another Redis database than the app or the backend tests use.
    "REDIS_URL": os.environ.get("REDIS_URL", "redis://localhost:6379/0").rsplit("/", 1)[0] + "/1",
    "ALLOW_TEST_CLOCK": "1",
    "DJANGO_SECRET_KEY": "e2e",
    "PAYMENT_WEBHOOK_SECRET": "e2e",
    "PUBLIC_URL": BASE,
    "GATEWAY_WEBHOOK_URL": f"http://localhost:{API}/webhooks/payment",
    "API_URL": f"http://localhost:{API}",
}


def manage(*args: str) -> str:
    done = subprocess.run(
        ["python", "manage.py", *args],
        cwd=ROOT / "backend",
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


CREATE_DB = """
import psycopg
from django.conf import settings
d = settings.DATABASES['default']
with psycopg.connect(host=d['HOST'], port=d['PORT'], user=d['USER'], password=d['PASSWORD'],
                     dbname='postgres', autocommit=True) as c:
    c.execute('DROP DATABASE IF EXISTS ticketing_e2e WITH (FORCE)')
    c.execute('CREATE DATABASE ticketing_e2e')
"""


@pytest.fixture(scope="session", autouse=True)
def app(tmp_path_factory):
    logs = tmp_path_factory.mktemp("logs")
    subprocess.run(
        ["python", "-c", "import django;django.setup()\n" + CREATE_DB],
        cwd=ROOT / "backend",
        env=ENV | {"DJANGO_SETTINGS_MODULE": "config.settings"},
        check=True,
    )
    manage("migrate")
    manage("testclock", "reset")
    manage("seed")
    subprocess.run(
        ["npx", "vite", "build", "--logLevel", "error"], cwd=ROOT / "frontend", check=True
    )
    commands = [
        (["uvicorn", "config.asgi:application", "--port", str(API)], "backend"),
        (
            ["celery", "-A", "config", "worker", "-B", "-c", "2", "-s", str(logs / "beat")],
            "backend",
        ),
        (["npx", "vite", "preview", "--port", str(WEB), "--strictPort"], "frontend"),
    ]
    running = [
        subprocess.Popen(
            c, cwd=ROOT / d, env=ENV, stdout=open(logs / c[0], "w"), stderr=subprocess.STDOUT
        )
        for c, d in commands
    ]
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"{BASE}/api/session")
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError(f"The app did not start, see {logs}")
        yield
    finally:
        for process in running:
            process.terminate()
        for process in running:
            process.wait(timeout=20)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        path = os.environ.get("CHROME_PATH", "/usr/bin/google-chrome")
        chrome = p.chromium.launch(
            executable_path=path if os.path.exists(path) else None, args=["--no-sandbox"]
        )
        yield chrome
        chrome.close()


@pytest.fixture(autouse=True)
def fresh_limits():
    """All tests share two accounts, so together they would hit the limits meant for one person."""
    client = redis.Redis.from_url(ENV["REDIS_URL"])
    for key in client.scan_iter("limit:*"):
        client.delete(key)


@pytest.fixture(autouse=True)
def real_time():
    yield
    manage("testclock", "reset")


@pytest.fixture
def event() -> int:
    out = manage("load_event", "seed/winter_concert.json", "--slug", f"e2e-{uuid.uuid4().hex[:8]}")
    return int(re.search(r"event (\d+)", out)[1])


@pytest.fixture
def open_as(browser: Browser):
    """Sign in with a fresh browser profile and open a path."""
    contexts = []

    def open_page(who: str | None, path: str = "/", width: int = 1280, height: int = 900) -> Page:
        context = browser.new_context(viewport={"width": width, "height": height})
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(10_000)
        if who is None:
            page.goto(BASE + path)
            return page
        page.goto(BASE + "/sign-in")
        page.get_by_label("Email").fill(f"{who}@example.com")
        page.get_by_label("Password").fill("concert-demo")
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("button", name="Sign out").wait_for()
        page.goto(BASE + path)
        return page

    yield open_page
    for context in contexts:
        context.close()
