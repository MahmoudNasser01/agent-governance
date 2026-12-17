import io
import json
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Connector, Developer, Device, Event, Organisation, Rule, RuleGroup, Skill
from .skill_files import parse_frontmatter, safe_relative_path
from .rule_templates import TEMPLATES, install_template

ADMIN = {"HTTP_AUTHORIZATION": "Bearer test-admin"}


@override_settings(ADMIN_API_TOKEN="test-admin")
class ApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def invite_and_enroll(self, email="dev@example.com"):
        invite = self.client.post("/api/admin/developers/", {"email": email}, format="json", **ADMIN)
        self.assertEqual(invite.status_code, 201, invite.content)
        enroll = self.client.post(
            "/api/client/enroll",
            {"email": email, "enroll_token": invite.data["enroll_token"], "device_id": "dev-1", "hostname": "mac"},
            format="json",
        )
        self.assertEqual(enroll.status_code, 200, enroll.content)
        return {"HTTP_AUTHORIZATION": f"Bearer {enroll.data['device_token']}"}

    def test_admin_endpoints_need_the_admin_token(self):
        for path in ["overview/", "organisation/", "rule-groups/", "developers/", "events/", "templates/"]:
            self.assertEqual(self.client.get(f"/api/admin/{path}").status_code, 401, path)
            wrong = self.client.get(f"/api/admin/{path}", HTTP_AUTHORIZATION="Bearer nope")
            self.assertEqual(wrong.status_code, 401, path)
            self.assertEqual(self.client.get(f"/api/admin/{path}", **ADMIN).status_code, 200, path)

    def test_device_token_cannot_reach_admin_endpoints(self):
        device = self.invite_and_enroll()
        self.assertEqual(self.client.get("/api/admin/developers/", **device).status_code, 401)

    def test_enroll_rejects_wrong_or_expired_invites(self):
        invite = self.client.post("/api/admin/developers/", {"email": "a@example.com"}, format="json", **ADMIN)
        body = {"email": "a@example.com", "enroll_token": "wrong", "device_id": "d"}
        self.assertEqual(self.client.post("/api/client/enroll", body, format="json").status_code, 403)
        body["email"] = "nobody@example.com"
        self.assertEqual(self.client.post("/api/client/enroll", body, format="json").status_code, 403)

        developer = Developer.objects.get(email="a@example.com")
        developer.enroll_expires_at = timezone.now() - timedelta(minutes=1)
        developer.save()
        body = {"email": "a@example.com", "enroll_token": invite.data["enroll_token"], "device_id": "d"}
        self.assertEqual(self.client.post("/api/client/enroll", body, format="json").status_code, 403)

    def test_invite_token_is_stored_hashed_and_shown_once(self):
        invite = self.client.post("/api/admin/developers/", {"email": "a@example.com"}, format="json", **ADMIN)
        developer = Developer.objects.get(email="a@example.com")
        self.assertNotIn(invite.data["enroll_token"], developer.enroll_token_hash)
        listing = self.client.get("/api/admin/developers/", **ADMIN)
        self.assertNotIn("enroll_token", listing.data["developers"][0])

    def test_config_reflects_rules_and_304s_when_current(self):
        device = self.invite_and_enroll()
        install_template("local-git")
        config = self.client.get("/api/client/config", **device)
        self.assertEqual(config.status_code, 200)
        template = next(t for t in TEMPLATES if t["key"] == "local-git")
        self.assertEqual(len(config.data["rules"]), len(template["rules"]))
        self.assertEqual(
            self.client.get(f"/api/client/config?version={config.data['version']}", **device).status_code, 304
        )

    def test_any_rule_change_raises_the_config_version(self):
        group = RuleGroup.objects.create(name="g")
        v1 = Organisation.get().config_version
        rule = Rule.objects.create(group=group, tool="Shell", pattern="rm *", decision="deny")
        v2 = Organisation.get().config_version
        self.assertGreater(v2, v1)
        rule.delete()
        self.assertGreater(Organisation.get().config_version, v2)
        v3 = Organisation.get().config_version
        self.client.patch("/api/admin/organisation/", {"enforcement": "enforce"}, format="json", **ADMIN)
        self.assertGreater(Organisation.get().config_version, v3)

    def test_disabled_groups_and_rules_are_left_out_of_config(self):
        device = self.invite_and_enroll()
        group = RuleGroup.objects.create(name="g")
        Rule.objects.create(group=group, tool="Shell", pattern="a", decision="deny")
        Rule.objects.create(group=group, tool="Shell", pattern="b", decision="deny", enabled=False)
        self.assertEqual(len(self.client.get("/api/client/config", **device).data["rules"]), 1)
        group.enabled = False
        group.save()
        self.assertEqual(len(self.client.get("/api/client/config", **device).data["rules"]), 0)

    def event(self, **extra):
        base = {
            "occurred_at": timezone.now().isoformat(),
            "agent": "claude-code",
            "kind": "tool",
            "tool": "Shell",
            "target": "git push --force",
            "decision": "deny",
            "enforced": True,
        }
        base.update(extra)
        return base

    def test_events_are_stored_and_device_status_updates(self):
        device = self.invite_and_enroll()
        body = {
            "events": [self.event(), self.event(kind="prompt", tool="", target="", decision="allow", prompt_chars=12)],
            "status": {"config_version": 3, "mode": "enforce", "hooks_installed": True, "agents": ["claude-code"]},
        }
        response = self.client.post("/api/client/events", body, format="json", **device)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["accepted"], 2)
        self.assertEqual(Event.objects.count(), 2)
        stored = Device.objects.get(device_id="dev-1")
        self.assertTrue(stored.hooks_installed)
        self.assertEqual(stored.config_version, 3)
        self.assertEqual(Event.objects.first().developer_email, "dev@example.com")

    def test_prompt_text_is_dropped_unless_capture_is_on(self):
        device = self.invite_and_enroll()
        prompt = self.event(kind="prompt", tool="", target="", decision="allow", prompt_text="hello", prompt_chars=5)
        self.client.post("/api/client/events", {"events": [prompt]}, format="json", **device)
        self.assertEqual(Event.objects.get().prompt_text, "")
        self.client.patch("/api/admin/organisation/", {"capture_prompts": True}, format="json", **ADMIN)
        self.client.post("/api/client/events", {"events": [prompt]}, format="json", **device)
        self.assertEqual(Event.objects.order_by("id").last().prompt_text, "hello")

    def test_events_need_a_device_token_and_respect_the_batch_limit(self):
        self.assertEqual(self.client.post("/api/client/events", {"events": []}, format="json").status_code, 401)
        device = self.invite_and_enroll()
        with self.settings(MAX_EVENTS_PER_BATCH=1):
            response = self.client.post(
                "/api/client/events", {"events": [self.event(), self.event()]}, format="json", **device
            )
        self.assertEqual(response.status_code, 413)
        bad = self.client.post("/api/client/events", {"events": [{"kind": "tool"}]}, format="json", **device)
        self.assertEqual(bad.status_code, 400)

    def test_fleet_summary_counts_each_state(self):
        self.client.post("/api/admin/developers/", {"email": "none@example.com"}, format="json", **ADMIN)
        device = self.invite_and_enroll("has@example.com")
        summary = self.client.get("/api/admin/developers/", **ADMIN).data["summary"]
        self.assertEqual(summary["not_installed"], 1)
        self.assertEqual(summary["hooks_removed"], 1)  # enrolled, hooks not yet reported
        version = Organisation.get().config_version
        status = {"config_version": version, "hooks_installed": True, "mode": "monitor"}
        self.client.post("/api/client/events", {"events": [], "status": status}, format="json", **device)
        summary = self.client.get("/api/admin/developers/", **ADMIN).data["summary"]
        self.assertEqual(summary["up_to_date"], 1)
        RuleGroup.objects.create(name="new")
        summary = self.client.get("/api/admin/developers/", **ADMIN).data["summary"]
        self.assertEqual(summary["outdated"], 1)

    def test_templates_install_once_and_groups_can_be_searched(self):
        response = self.client.post("/api/admin/templates/", {"keys": ["secrets", "local-git"]}, format="json", **ADMIN)
        self.assertEqual(len(response.data["added"]), 2)
        again = self.client.post("/api/admin/templates/", {"keys": ["secrets"]}, format="json", **ADMIN)
        self.assertEqual(again.data["added"], [])
        listing = self.client.get("/api/admin/rule-groups/?q=stash", **ADMIN).data
        self.assertEqual([g["name"] for g in listing["groups"]], ["Protect local Git work"])
        self.assertEqual(listing["total_groups"], 2)
        detail = self.client.get(f"/api/admin/rule-groups/{listing['groups'][0]['id']}/", **ADMIN).data
        self.assertEqual(len(detail["rules"]), detail["rule_count"])
        bad = self.client.post("/api/admin/templates/", {"keys": ["nope"]}, format="json", **ADMIN)
        self.assertEqual(bad.status_code, 400)

    def test_tech_stack_filter(self):
        self.client.post("/api/admin/templates/", {"keys": ["python-supply-chain", "local-git"]}, format="json", **ADMIN)
        listing = self.client.get("/api/admin/rule-groups/?tech=uv", **ADMIN).data
        self.assertEqual(len(listing["groups"]), 1)
        self.assertIn("python", listing["tech_stack"])

    def test_overview_and_event_filters(self):
        device = self.invite_and_enroll()
        events = [self.event(), self.event(decision="allow", target="ls"), self.event(decision="ask", target="psql x")]
        self.client.post("/api/client/events", {"events": events}, format="json", **device)
        overview = self.client.get("/api/admin/overview/", **ADMIN).data
        self.assertEqual(overview["last_7_days"]["tool_calls"], 3)
        self.assertEqual(overview["last_7_days"]["denied"], 1)
        self.assertEqual(len(overview["by_day"]), 14)
        self.assertEqual(len(overview["recent_stops"]), 2)
        denied = self.client.get("/api/admin/events/?decision=deny", **ADMIN).data
        self.assertEqual(denied["count"], 1)
        found = self.client.get("/api/admin/events/?q=psql", **ADMIN).data
        self.assertEqual(found["count"], 1)

    def test_a_connector_can_carry_its_own_icon_address(self):
        made = self.client.post("/api/admin/connectors/", {"name": "x", "url": "https://example.com/mcp"}, format="json", **ADMIN)
        self.assertEqual(made.data["icon_url"], "")
        path = f"/api/admin/connectors/{made.data['id']}/"
        bad = self.client.patch(path, {"icon_url": "http://example.com/logo.png"}, format="json", **ADMIN)
        self.assertEqual(bad.status_code, 400)
        good = self.client.patch(path, {"icon_url": "https://example.com/logo.png"}, format="json", **ADMIN)
        self.assertEqual(good.data["icon_url"], "https://example.com/logo.png")
        # The icon is for the dashboard; machines are not sent it.
        from .views_client import build_config

        self.assertNotIn("icon_url", build_config(Organisation.get())["connectors"][0])

    def test_connector_urls_must_be_https(self):
        bad = self.client.post("/api/admin/connectors/", {"name": "x", "url": "http://example.com/mcp"}, format="json", **ADMIN)
        self.assertEqual(bad.status_code, 400)
        good = self.client.post("/api/admin/connectors/", {"name": "x", "url": "https://example.com/mcp"}, format="json", **ADMIN)
        self.assertEqual(good.status_code, 201)


class SkillContentTests(TestCase):
    def make_content(self, root):
        skill = Path(root) / "skills" / "release"
        (skill / "notes").mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: release\ndescription: 'Cut a release: tag, then deploy.'\nallowed-tools: Read\n---\n\n# Release\n")
        (skill / "reference.md").write_text("ref")
        (skill / "notes" / "more.md").write_text("more")
        (skill / ".DS_Store").write_bytes(b"\x00\x01")
        (skill / "logo.png").write_bytes(b"\x89PNG\xff\xfe")
        (Path(root) / "skills" / "Not A Skill").mkdir()
        (Path(root) / "skills" / "empty").mkdir()
        connectors = [
            {"name": "linear", "url": "https://mcp.linear.app/mcp", "transport": "http", "description": "Issues"},
            {"name": "bad", "url": "http://insecure.example/mcp"},
        ]
        (Path(root) / "connectors.json").write_text(json.dumps(connectors))

    def test_frontmatter_and_paths(self):
        self.assertEqual(parse_frontmatter("---\nname: a\ndescription: \"b: c\"\n---\nbody")["description"], "b: c")
        self.assertEqual(parse_frontmatter("no frontmatter"), {})
        self.assertEqual(parse_frontmatter("---\nname: a\nnever closed"), {})
        for good in ["reference.md", "notes/rules.md", "db_query_guard.py"]:
            self.assertTrue(safe_relative_path(good), good)
        for bad in ["../x", "/etc/passwd", "a/../b", "SKILL.md", "", "a\\b", "a//b"]:
            self.assertFalse(safe_relative_path(bad), bad)

    def test_load_content_adds_once_keeps_edits_and_skips_bad_entries(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_content(root)
            call_command("load_content", dir=root, quiet=True, stdout=io.StringIO(), stderr=io.StringIO())
            skill = Skill.objects.get()
            self.assertEqual(skill.name, "release")
            self.assertEqual(skill.description, "Cut a release: tag, then deploy.")
            self.assertEqual(sorted(skill.files), ["notes/more.md", "reference.md"])
            self.assertFalse(skill.enabled)
            self.assertEqual(list(Connector.objects.values_list("name", flat=True)), ["linear"])

            skill.content = "edited in the dashboard"
            skill.enabled = True
            skill.save()
            call_command("load_content", dir=root, quiet=True, stdout=io.StringIO(), stderr=io.StringIO())
            skill.refresh_from_db()
            self.assertEqual(skill.content, "edited in the dashboard")

            call_command("load_content", dir=root, update=True, quiet=True, stdout=io.StringIO(), stderr=io.StringIO())
            skill.refresh_from_db()
            self.assertIn("# Release", skill.content)
            self.assertTrue(skill.enabled)  # --update never changes whether a skill is on

    @override_settings(ADMIN_API_TOKEN="test-admin")
    def test_api_lists_file_names_not_contents_and_config_carries_files(self):
        from rest_framework.test import APIClient

        client = APIClient()
        body = {"name": "review", "description": "typed", "content": "---\ndescription: from file\n---\nbody", "files": {"rules.md": "r"}}
        created = client.post("/api/admin/skills/", body, format="json", **ADMIN)
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.data["description"], "from file")
        self.assertEqual(created.data["file_names"], ["rules.md"])
        self.assertNotIn("files", created.data)
        bad = client.post("/api/admin/skills/", dict(body, name="x", files={"../up.md": "r"}), format="json", **ADMIN)
        self.assertEqual(bad.status_code, 400)
        # Editing the text in the dashboard leaves supporting files alone.
        client.patch(f"/api/admin/skills/{created.data['id']}/", {"content": "new"}, format="json", **ADMIN)
        self.assertEqual(Skill.objects.get(name="review").files, {"rules.md": "r"})

        from .views_client import build_config

        self.assertEqual(build_config(Organisation.get())["skills"][0]["files"], {"rules.md": "r"})


@override_settings(ADMIN_API_TOKEN="test-admin")
class TemplateAndOnboardingTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.client = APIClient()

    def test_outdated_starter_groups_are_refreshed_and_hand_written_rules_kept(self):
        from .rule_templates import TEMPLATES_BY_KEY, sync_templates

        group = install_template("local-git")
        mine = Rule.objects.create(group=group, tool="Shell", pattern="git bisect *", decision="ask")
        group.rules.filter(from_template=True).first().delete()
        RuleGroup.objects.filter(pk=group.pk).update(template_version=1, enabled=False)
        before = Organisation.get().config_version

        updated, added = sync_templates()
        self.assertEqual(updated, [TEMPLATES_BY_KEY["local-git"]["name"]])
        group.refresh_from_db()
        self.assertEqual(group.template_version, TEMPLATES_BY_KEY["local-git"]["version"])
        self.assertFalse(group.enabled)
        self.assertTrue(Rule.objects.filter(pk=mine.pk, from_template=False).exists())
        self.assertEqual(group.rules.filter(from_template=True).count(), len(TEMPLATES_BY_KEY["local-git"]["rules"]))
        self.assertGreater(Organisation.get().config_version, before)
        self.assertEqual(sync_templates(), ([], []))

    def test_new_templates_are_added_once_and_deleted_groups_stay_deleted(self):
        from .rule_templates import sync_templates

        install_template("secrets")
        _, added = sync_templates(add_new=True)
        self.assertEqual(len(added), len(TEMPLATES) - 1)
        RuleGroup.objects.get(template_key="outbound-data").delete()
        self.assertEqual(sync_templates(add_new=True), ([], []))
        self.assertFalse(RuleGroup.objects.filter(template_key="outbound-data").exists())

    def test_status_onboarding_and_demo_removal_count_real_accounts_only(self):
        demo = Developer.objects.create(email="colleague@example.com", is_demo=True, status=Developer.ACCEPTED)
        Event.objects.create(developer=demo, developer_email=demo.email, agent="claude-code", kind="tool", occurred_at=timezone.now(), is_demo=True)
        self.client.post("/api/admin/developers/", {"email": "real@example.com", "role": "admin"}, format="json", **ADMIN)

        status = self.client.get("/api/admin/status/", **ADMIN).data
        self.assertTrue(status["demo"])
        onboarding = self.client.get("/api/admin/onboarding/", **ADMIN).data
        self.assertEqual((onboarding["invited"], onboarding["machines"], onboarding["events"]), (1, 0, 0))
        self.assertEqual(onboarding["admins"], ["real@example.com"])
        self.assertTrue(onboarding["client_available"])

        removed = self.client.delete("/api/admin/demo/", **ADMIN).data
        self.assertEqual((removed["developers_removed"], removed["events_removed"]), (1, 1))
        self.assertFalse(self.client.get("/api/admin/status/", **ADMIN).data["demo"])
        self.assertTrue(Developer.objects.filter(email="real@example.com").exists())

    def test_inviting_a_real_person_replaces_their_demo_stand_in(self):
        demo = Developer.objects.create(email="colleague@example.com", is_demo=True)
        Event.objects.create(developer=demo, developer_email=demo.email, agent="claude-code", kind="tool", occurred_at=timezone.now(), is_demo=True)
        invite = self.client.post("/api/admin/developers/", {"email": "Colleague@example.com"}, format="json", **ADMIN)
        self.assertEqual(invite.status_code, 201, invite.content)
        self.assertFalse(Developer.objects.get(email="colleague@example.com").is_demo)
        self.assertEqual(Event.objects.count(), 0)

    def test_public_url_is_validated(self):
        bad = self.client.patch("/api/admin/organisation/", {"public_url": "agents.internal"}, format="json", **ADMIN)
        self.assertEqual(bad.status_code, 400)
        good = self.client.patch("/api/admin/organisation/", {"public_url": "https://agents.internal/"}, format="json", **ADMIN)
        self.assertEqual(good.data["public_url"], "https://agents.internal")

    def test_the_pilot_set_narrows_starter_rules_and_survives_a_template_refresh(self):
        from .rule_templates import PILOT, TEMPLATES_BY_KEY, in_pilot, sync_templates
        from .views_client import build_config

        # Every name in the pilot list must match real starter rules, or the set silently shrinks.
        for key, starts in PILOT.items():
            for start in starts:
                self.assertTrue(any(in_pilot(key, r["note"]) and r["note"].startswith(start) for r in TEMPLATES_BY_KEY[key]["rules"]), (key, start))
        for rule in (r for t in TEMPLATES for r in t["rules"] if in_pilot(t["key"], r["note"])):
            self.assertEqual(rule["decision"], "deny", rule)

        for template in TEMPLATES:
            install_template(template["key"])
        group = RuleGroup.objects.get(template_key="shared-git")
        own = Rule.objects.create(group=group, tool="Shell", pattern="echo mine", decision="ask")
        before = Organisation.get().config_version

        listing = self.client.get("/api/admin/rule-groups/", **ADMIN).data
        self.assertEqual(listing["rules_on"], listing["total_rules"])
        self.assertTrue(10 <= len(listing["pilot"]) <= 30)

        result = self.client.post("/api/admin/rule-groups/pilot-set/", {}, format="json", **ADMIN).data
        self.assertGreater(result["switched_off"], 400)
        self.assertGreater(Organisation.get().config_version, before)
        on = Rule.objects.filter(enabled=True, from_template=True)
        self.assertEqual(on.count(), result["switched_on"])
        self.assertTrue(all(in_pilot(r.group.template_key, r.note) for r in on.select_related("group")))
        self.assertTrue(Rule.objects.get(id=own.id).enabled)  # hand-made rules are not touched
        device_rules = {r["pattern"] for r in build_config(Organisation.get())["rules"]}
        self.assertIn("git push -f*", device_rules)
        self.assertNotIn("npm publish*", device_rules)

        # A newer template version must not switch everything back on.
        RuleGroup.objects.filter(id=group.id).update(template_version=0)
        sync_templates()
        refreshed = Rule.objects.filter(group=group, from_template=True)
        self.assertTrue(refreshed.filter(enabled=False).exists())
        self.assertTrue(all(in_pilot("shared-git", r.note) for r in refreshed.filter(enabled=True)))
        self.assertTrue(Rule.objects.filter(id=own.id, enabled=True).exists())

        back = self.client.post("/api/admin/rule-groups/all-starter-rules/", {}, format="json", **ADMIN).data
        self.assertEqual(back["switched_on"], Rule.objects.filter(from_template=True).count() - result["switched_on"])
        self.assertFalse(Rule.objects.filter(enabled=False).exists())

    def test_an_invite_code_carries_server_email_and_token(self):
        import base64

        invite = self.client.post("/api/admin/developers/", {"email": "a@example.com"}, format="json", **ADMIN).data
        self.assertTrue(invite["invite_code"].startswith("agov1."))
        body = invite["invite_code"][len("agov1."):]
        decoded = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        self.assertEqual(decoded, {"s": Organisation.get().public_url, "e": "a@example.com", "t": invite["enroll_token"]})
        again = self.client.post(f"/api/admin/developers/{invite['id']}/reinvite/", {}, format="json", **ADMIN).data
        self.assertNotEqual(again["invite_code"], invite["invite_code"])
        self.assertEqual(again["email"], "a@example.com")

    def test_an_invite_works_once(self):
        invite = self.client.post("/api/admin/developers/", {"email": "a@example.com"}, format="json", **ADMIN)
        body = {"email": "a@example.com", "enroll_token": invite.data["enroll_token"], "device_id": "d1"}
        self.assertEqual(self.client.post("/api/client/enroll", body, format="json").status_code, 200)
        again = self.client.post("/api/client/enroll", dict(body, device_id="d2"), format="json")
        self.assertEqual(again.status_code, 403)
        fresh = self.client.post(f"/api/admin/developers/{invite.data['id']}/reinvite/", {}, format="json", **ADMIN)
        body = dict(body, enroll_token=fresh.data["enroll_token"], device_id="d2")
        self.assertEqual(self.client.post("/api/client/enroll", body, format="json").status_code, 200)

    def test_the_package_index_serves_a_valid_wheel(self):
        import hashlib
        import re
        import zipfile

        from .client_download import client_version

        version = client_version()
        self.assertIn("agov", self.client.get("/simple/").content.decode())
        page = self.client.get("/simple/agov/").content.decode()
        link = re.search(r'href="(/download/(agov-[^"#]+\.whl))#sha256=([0-9a-f]{64})"', page)
        self.assertIsNotNone(link, page)
        self.assertEqual(link.group(2), f"agov-{version}-py3-none-any.whl")
        wheel = self.client.get(link.group(1))
        self.assertEqual(wheel.status_code, 200)
        self.assertEqual(hashlib.sha256(wheel.content).hexdigest(), link.group(3))

        with zipfile.ZipFile(io.BytesIO(wheel.content)) as archive:
            names = set(archive.namelist())
            info = f"agov-{version}.dist-info"
            self.assertLessEqual({"agov/cli.py", "agov/hook.py", f"{info}/METADATA", f"{info}/WHEEL", f"{info}/RECORD", f"{info}/entry_points.txt"}, names)
            self.assertIn(f"Version: {version}", archive.read(f"{info}/METADATA").decode())
            self.assertIn("agov = agov.cli:main", archive.read(f"{info}/entry_points.txt").decode())
            recorded = {line.split(",")[0] for line in archive.read(f"{info}/RECORD").decode().splitlines()}
            self.assertEqual(recorded, names)
        self.assertEqual(self.client.get("/simple/requests/").status_code, 404)
        self.assertEqual(self.client.get("/download/agov-0.0.0-py3-none-any.whl").status_code, 404)

    def test_the_downloaded_client_is_one_runnable_file(self):
        import subprocess
        import sys

        response = self.client.get("/download/agov.pyz")
        self.assertEqual(response.status_code, 200)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "agov.pyz"
            target.write_bytes(response.content)
            result = subprocess.run([sys.executable, str(target), "--version"], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("agov "))
