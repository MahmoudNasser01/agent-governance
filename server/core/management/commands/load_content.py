"""Bring the database in line with what ships in this repository: starter
rule groups, and the skills and MCP connectors kept as files.

Starter rule groups whose template has a newer version are refreshed, and
templates this install has never seen are added (see rule_templates.py).

    content/skills/<name>/SKILL.md      plus any supporting text files
    content/connectors.json             [{"name", "url", "transport", "description", "enabled"}]

By default this only adds what is missing, so edits made in the dashboard are
kept. New skills arrive switched off: nothing reaches developer machines until
an admin switches a skill on.
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import Connector, Skill
from core.serializers import ConnectorSerializer
from core.rule_templates import sync_templates
from core.skill_files import read_skill_folder


class Command(BaseCommand):
    help = "Add skills and connectors from the content folder."

    def add_arguments(self, parser):
        parser.add_argument("--dir", help="content folder (default: ../content next to server/)")
        parser.add_argument("--skills-dir", help="read skills from this folder instead of <dir>/skills")
        parser.add_argument("--update", action="store_true", help="also overwrite entries that already exist")
        parser.add_argument("--enable-skills", action="store_true", help="switch newly added skills on")
        parser.add_argument("--quiet", action="store_true")

    def handle(self, *args, **options):
        root = Path(options["dir"]) if options["dir"] else settings.BASE_DIR.parent / "content"
        skills_dir = Path(options["skills_dir"]).expanduser() if options["skills_dir"] else root / "skills"
        counts = {"skills_added": 0, "skills_updated": 0, "connectors_added": 0, "connectors_updated": 0}

        groups_updated, groups_added = sync_templates(add_new=True)
        if groups_updated or groups_added:
            self.stdout.write(f"Starter rule groups: {len(groups_updated)} updated, {len(groups_added)} added.")

        if skills_dir.is_dir():
            for folder in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
                fields, warnings = read_skill_folder(folder)
                for warning in warnings:
                    self.stderr.write(f"warning: {warning}")
                if fields is None:
                    continue
                existing = Skill.objects.filter(name=fields["name"]).first()
                if existing is None:
                    Skill.objects.create(enabled=options["enable_skills"], **fields)
                    counts["skills_added"] += 1
                elif options["update"]:
                    for key in ("description", "content", "files"):
                        setattr(existing, key, fields[key])
                    existing.save()
                    counts["skills_updated"] += 1
        elif options["skills_dir"]:
            raise CommandError(f"{skills_dir} is not a folder.")

        connectors_file = root / "connectors.json"
        if connectors_file.is_file():
            try:
                entries = json.loads(connectors_file.read_text(encoding="utf-8"))
            except ValueError as error:
                raise CommandError(f"{connectors_file}: {error}")
            for entry in entries:
                existing = Connector.objects.filter(name=entry.get("name")).first()
                if existing is not None and not options["update"]:
                    continue
                serializer = ConnectorSerializer(existing, data=entry, partial=existing is not None)
                if not serializer.is_valid():
                    self.stderr.write(f"warning: connector {entry.get('name')}: {serializer.errors}")
                    continue
                serializer.save()
                counts["connectors_updated" if existing else "connectors_added"] += 1

        if not options["quiet"] or any(counts.values()):
            self.stdout.write(
                f"Skills: {counts['skills_added']} added, {counts['skills_updated']} updated. "
                f"Connectors: {counts['connectors_added']} added, {counts['connectors_updated']} updated."
            )
