"""First-run setup: organisation, starter rules and the first admin invite."""
from django.conf import settings
from django.core.management.base import BaseCommand

from core.models import Developer, Organisation
from core.rule_templates import TEMPLATES, install_template


class Command(BaseCommand):
    help = "Create the organisation, add the starter rule groups and invite the first admin."

    def add_arguments(self, parser):
        parser.add_argument("--org", default="My organisation")
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--skip-rules", action="store_true")

    def handle(self, *args, **options):
        org = Organisation.get()
        org.name = options["org"]
        org.save(update_fields=["name"])

        added = 0
        if options["skip_rules"]:
            # Remember the templates as offered, so a later content load does not add them.
            org.seen_templates = sorted(t["key"] for t in TEMPLATES)
            org.save(update_fields=["seen_templates"])
        else:
            added = sum(1 for t in TEMPLATES if install_template(t["key"]) is not None)

        developer, _ = Developer.objects.get_or_create(
            email=options["admin_email"].strip().lower(), defaults={"role": Developer.ADMIN}
        )
        token = developer.issue_enroll_token(settings.ENROLL_TOKEN_DAYS)

        self.stdout.write(f"Organisation: {org.name}")
        self.stdout.write(f"Rule groups added: {added}")
        self.stdout.write(f"Invite for {developer.email} (valid {settings.ENROLL_TOKEN_DAYS} days):")
        self.stdout.write(f"ENROLL_TOKEN={token}")
        from core.views_admin import invite_code

        self.stdout.write("To connect that person's machine:")
        self.stdout.write(f"  uv tool install agov --default-index {org.public_url}/simple/")
        self.stdout.write(f"  agov setup --invite {invite_code(org, developer, token)}")
