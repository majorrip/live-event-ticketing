import json
from pathlib import Path

from django.core.management.base import BaseCommand

from ticketing.models import User
from ticketing.venue import load_event


class Command(BaseCommand):
    help = "Load an event and its venue from a JSON file (see seed/*.json for the format)."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--slug", help="Load it under another slug, for a second copy")
        parser.add_argument("--organizer", default="organizer@example.com")

    def handle(self, *args, **options):
        organizer = User.objects.get(email=options["organizer"], role="organizer")
        data = json.loads(options["file"].read_text())
        if options["slug"]:
            data["slug"] = options["slug"]
        event = load_event(data, organizer)
        self.stdout.write(self.style.SUCCESS(f"Loaded event {event.pk}: {event.name}"))
