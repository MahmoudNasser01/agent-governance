"""Bring starter rule groups up to date with the templates shipped in this version."""
from django.core.management.base import BaseCommand

from core.rule_templates import sync_templates


class Command(BaseCommand):
    help = "Update starter rule groups whose template has a newer version."

    def add_arguments(self, parser):
        parser.add_argument("--add-new", action="store_true", help="also add templates this install has never seen")
        parser.add_argument("--quiet", action="store_true")

    def handle(self, *args, **options):
        updated, added = sync_templates(add_new=options["add_new"])
        if updated or added or not options["quiet"]:
            self.stdout.write(f"Rule groups updated: {len(updated)}. Added: {len(added)}.")
            for name in updated:
                self.stdout.write(f"  updated  {name}")
            for name in added:
                self.stdout.write(f"  added    {name}")
