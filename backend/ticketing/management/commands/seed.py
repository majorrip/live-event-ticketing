from django.core.management.base import BaseCommand
from django.db import transaction

from ticketing.models import Event, User
from ticketing.seed_data import DEMO_PASSWORD, DEMO_USERS, load_appendix_b, read
from ticketing.venue import load_event


class Command(BaseCommand):
    help = "Load the demo accounts, both events and the Appendix B bookings. Safe to run again."

    @transaction.atomic
    def handle(self, *args, **options):
        users = {}
        for email, name, role in DEMO_USERS:
            users[email] = User.objects.filter(email=email).first() or User.objects.create_user(
                email, DEMO_PASSWORD, name=name, role=role
            )
        for name in ("winter_concert", "riverside_theatre"):
            data = read(name)
            if Event.objects.filter(slug=data["slug"]).exists():
                continue
            event = load_event(data, users["organizer@example.com"])
            if name == "winter_concert":
                load_appendix_b(event, users["customer2@example.com"])
            self.stdout.write(f"Loaded {event.name}")
        self.stdout.write(self.style.SUCCESS("Seed data is ready"))
