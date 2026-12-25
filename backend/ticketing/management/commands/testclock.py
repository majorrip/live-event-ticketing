from django.core.management.base import BaseCommand

from ticketing import clock


class Command(BaseCommand):
    help = "Show or move the clock of every running process. Needs ALLOW_TEST_CLOCK=1."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["show", "shift", "set", "reset"])
        parser.add_argument("value", nargs="?", help="seconds, or an ISO time with offset")

    def handle(self, action, value, **options):
        if action == "shift":
            clock.shift(float(value))
        elif action == "set":
            from datetime import datetime

            clock.shift((datetime.fromisoformat(value) - clock.now()).total_seconds())
        elif action == "reset":
            clock.reset()
        self.stdout.write(clock.now().isoformat())
