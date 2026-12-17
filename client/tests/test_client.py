import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from agov import hook, install, store, sync
from agov.adapters import ADAPTERS

POLICY = {
    "version": 7,
    "organisation": "Acme",
    "enforcement": "enforce",
    "capture_prompts": False,
    "enabled_tools": ["claude-code"],
    "rules": [
        {"id": 1, "group": "Git", "tool": "Shell", "pattern": "git push --force*", "decision": "deny", "note": "Force push"},
        {"id": 2, "group": "Git", "tool": "Shell", "pattern": "git rebase *", "decision": "ask", "note": ""},
        {"id": 3, "group": "Secrets", "tool": "FileRead", "pattern": "**/.env", "decision": "deny", "note": ""},
    ],
    "skills": [],
    "connectors": [],
}


def tool_payload(name, tool_input, cwd="/tmp"):
    return {"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": cwd, "tool_name": name, "tool_input": tool_input}


class Sandbox(unittest.TestCase):
    """Every test gets its own ~/.agov and ~/.claude, and never starts a real sync."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"AGOV_HOME": os.path.join(self.tmp, "agov"), "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "claude")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        popen = mock.patch("agov.sync._spawn")
        self.popen = popen.start()
        self.addCleanup(popen.stop)
        # Never start a real Claude Code from a test.
        no_claude = mock.patch("agov.connectors.find_claude", return_value=None)
        no_claude.start()
        self.addCleanup(no_claude.stop)

    def queued(self):
        try:
            with open(store.path("queue.jsonl"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except OSError:
            return []


class AdapterTests(unittest.TestCase):
    def test_claude_code_tools_map_to_common_actions(self):
        adapter = ADAPTERS["claude-code"]
        cases = [
            ("Bash", {"command": "ls"}, ("Shell", "ls")),
            ("Read", {"file_path": "/a/b"}, ("FileRead", "/a/b")),
            ("Edit", {"file_path": "/a/b"}, ("FileWrite", "/a/b")),
            ("NotebookEdit", {"notebook_path": "/a/n.ipynb"}, ("FileWrite", "/a/n.ipynb")),
            ("WebFetch", {"url": "https://x"}, ("WebFetch", "https://x")),
            ("mcp__orders__getOrder", {}, ("MCP", "orders/getOrder")),
            ("TodoWrite", {}, ("TodoWrite", "")),
        ]
        for name, tool_input, expected in cases:
            with self.subTest(name=name):
                parsed = adapter.parse(tool_payload(name, tool_input))
                self.assertEqual((parsed["tool"], parsed["target"]), expected)
        self.assertIsNone(adapter.parse({"hook_event_name": "Stop"}))

    def test_allow_prints_nothing_so_normal_prompts_still_happen(self):
        adapter = ADAPTERS["claude-code"]
        self.assertEqual(adapter.respond("allow", "x"), "")
        body = json.loads(adapter.respond("deny", "because"))
        self.assertEqual(body["hookSpecificOutput"]["permissionDecision"], "deny")


class HookTests(Sandbox):
    def run_hook(self, payload):
        return hook.handle("claude-code", payload)

    def test_enforce_mode_denies_and_asks(self):
        store.write_json("rules.json", POLICY)
        denied = json.loads(self.run_hook(tool_payload("Bash", {"command": "git push --force"})))
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("Acme", denied["hookSpecificOutput"]["permissionDecisionReason"])
        asked = json.loads(self.run_hook(tool_payload("Bash", {"command": "git rebase main"})))
        self.assertEqual(asked["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(self.run_hook(tool_payload("Bash", {"command": "ls"})), "")
        events = self.queued()
        self.assertEqual([e["decision"] for e in events], ["deny", "ask", "allow"])
        self.assertEqual([e["enforced"] for e in events], [True, True, False])
        self.assertEqual(events[0]["rule_id"], 1)

    def test_monitor_mode_records_but_never_blocks(self):
        store.write_json("rules.json", dict(POLICY, enforcement="monitor"))
        self.assertEqual(self.run_hook(tool_payload("Bash", {"command": "git push --force"})), "")
        event = self.queued()[0]
        self.assertEqual((event["decision"], event["enforced"]), ("deny", False))

    def test_developer_choice_uses_the_local_mode(self):
        store.write_json("rules.json", dict(POLICY, enforcement="developer_choice"))
        self.assertEqual(self.run_hook(tool_payload("Read", {"file_path": "/x/.env"})), "")
        config = store.load_config()
        config["mode"] = "enforce"
        store.save_config(config)
        self.assertNotEqual(self.run_hook(tool_payload("Read", {"file_path": "/x/.env"})), "")

    def test_prompt_text_stays_local_unless_capture_is_on(self):
        store.write_json("rules.json", POLICY)
        prompt = {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": "/tmp", "prompt": "use token ghp_abcdefghijklmnopqrstuvwxyz0123456789"}
        self.assertEqual(self.run_hook(prompt), "")
        event = self.queued()[0]
        self.assertNotIn("prompt_text", event)
        self.assertEqual(event["prompt_chars"], len(prompt["prompt"]))

        store.write_json("rules.json", dict(POLICY, capture_prompts=True))
        self.run_hook(prompt)
        captured = self.queued()[1]["prompt_text"]
        self.assertIn("[REDACTED:github-token]", captured)
        self.assertNotIn("ghp_", captured)

    def test_command_targets_are_redacted_before_queueing(self):
        store.write_json("rules.json", POLICY)
        self.run_hook(tool_payload("Bash", {"command": "curl -H 'Authorization: Bearer abcdef0123456789abcdef' https://x"}))
        self.assertNotIn("abcdef0123456789abcdef", json.dumps(self.queued()))

    def test_repo_and_branch_come_from_dot_git(self):
        repo = os.path.join(self.tmp, "payments-api")
        os.makedirs(os.path.join(repo, ".git"))
        os.makedirs(os.path.join(repo, "src"))
        with open(os.path.join(repo, ".git", "HEAD"), "w") as handle:
            handle.write("ref: refs/heads/feature/x\n")
        self.run_hook(tool_payload("Bash", {"command": "ls"}, cwd=os.path.join(repo, "src")))
        event = self.queued()[0]
        self.assertEqual((event["repo"], event["branch"]), ("payments-api", "feature/x"))

    def test_local_history_keeps_what_was_recorded_and_stays_small(self):
        store.write_json("rules.json", POLICY)
        self.run_hook(tool_payload("Bash", {"command": "git rebase main"}))
        sync.sync_in_background_if_due(store.load_config())
        self.assertEqual([e["target"] for e in store.recent(5)], ["git rebase main"])
        with mock.patch.object(store, "HISTORY_LIMIT_BYTES", 2000):
            for number in range(60):
                self.run_hook(tool_payload("Bash", {"command": f"echo {number}"}))
        self.assertLess(os.path.getsize(store.path("history.jsonl")), 6000)
        self.assertEqual(store.recent(1)[0]["target"], "echo 59")

    def test_main_never_raises_and_fails_open(self):
        with mock.patch("sys.stdin", io.StringIO("this is not json")):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(hook.main("claude-code"), 0)
        self.assertEqual(out.getvalue(), "")
        with open(store.path("errors.log")) as handle:
            self.assertIn("hook claude-code", handle.read())

    def test_background_sync_starts_at_most_once_a_minute(self):
        config = store.load_config()
        config.update(server="http://x", device_token="t")
        store.save_config(config)
        self.run_hook(tool_payload("Bash", {"command": "ls"}))
        self.run_hook(tool_payload("Bash", {"command": "ls"}))
        self.assertEqual(self.popen.call_count, 1)


class InstallTests(Sandbox):
    def test_install_keeps_existing_settings_and_is_repeatable(self):
        path = install.claude_settings_path()
        os.makedirs(os.path.dirname(path))
        existing = {
            "model": "opus",
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "./mine.sh"}]}]},
        }
        with open(path, "w") as handle:
            json.dump(existing, handle)

        self.assertFalse(install.is_installed("claude-code"))
        install.install("claude-code")
        install.install("claude-code")
        with open(path) as handle:
            settings = json.load(handle)
        self.assertEqual(settings["model"], "opus")
        commands = [h["command"] for g in settings["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertEqual(commands.count("./mine.sh"), 1)
        self.assertEqual(sum(install.MARKER in c for c in commands), 1)
        self.assertIn("UserPromptSubmit", settings["hooks"])
        self.assertTrue(install.is_installed("claude-code"))
        backups = [n for n in os.listdir(os.path.dirname(path)) if "agov-backup" in n]
        self.assertEqual(len(backups), 1)

        self.assertTrue(install.uninstall("claude-code"))
        with open(path) as handle:
            self.assertEqual(json.load(handle), existing)
        self.assertFalse(install.uninstall("claude-code"))

    def test_a_broken_settings_file_is_not_overwritten(self):
        path = install.claude_settings_path()
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as handle:
            handle.write("{ not json")
        with self.assertRaises(ValueError):
            install.install("claude-code")
        with open(path) as handle:
            self.assertEqual(handle.read(), "{ not json")

    def test_the_installed_command_really_runs(self):
        import subprocess

        store.write_json("rules.json", POLICY)
        command = install.hook_command("claude-code")
        payload = json.dumps(tool_payload("Bash", {"command": "git push --force"}))
        result = subprocess.run(command, shell=True, input=payload, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


class ServiceAndInviteTests(Sandbox):
    def test_invite_code_round_trip_and_bad_codes(self):
        import base64

        from agov import cli

        body = base64.urlsafe_b64encode(json.dumps({"s": "https://agents.internal", "e": "a@b.co", "t": "tok"}).encode()).decode().rstrip("=")
        self.assertEqual(cli.decode_invite(" agov1." + body + "\n"), ("https://agents.internal", "a@b.co", "tok"))
        for bad in ["tok", "agov1.not-base64!", "agov1." + base64.urlsafe_b64encode(b"{}").decode()]:
            with self.assertRaises(ValueError):
                cli.decode_invite(bad)

    def test_macos_service_is_a_user_launch_agent_that_runs_tick(self):
        import plistlib

        from agov import service

        calls = []
        home = os.path.join(self.tmp, "home")
        with mock.patch.object(service.sys, "platform", "darwin"), mock.patch.object(
            service, "_run", side_effect=lambda command: calls.append(command) or (0, "")
        ), mock.patch.dict(os.environ, {"HOME": home}):
            ok, message = service.install()
            self.assertTrue(ok, message)
            with open(service.plist_path(), "rb") as handle:
                plist = plistlib.load(handle)
            self.assertEqual(plist["Label"], "com.agov.client")
            self.assertEqual(plist["ProgramArguments"][-1], "tick")
            self.assertEqual(plist["StartInterval"], 300)
            self.assertTrue(service.plist_path().startswith(os.path.join(home, "Library", "LaunchAgents")))
            self.assertIn(["launchctl", "bootstrap", f"gui/{os.getuid()}", service.plist_path()], calls)
            self.assertTrue(store.load_config()["service"])

            self.assertTrue(service.uninstall())
            self.assertFalse(os.path.exists(service.plist_path()))
            self.assertFalse(store.load_config()["service"])

    def test_a_service_that_cannot_start_leaves_nothing_behind(self):
        from agov import service

        home = os.path.join(self.tmp, "home")
        with mock.patch.object(service.sys, "platform", "darwin"), mock.patch.object(
            service, "_run", return_value=(1, "Bootstrap failed: 5: Input/output error")
        ), mock.patch.object(service.time, "sleep"), mock.patch.dict(os.environ, {"HOME": home}):
            ok, message = service.install()
            self.assertFalse(ok)
            self.assertIn("Input/output error", message)
            self.assertFalse(os.path.exists(service.plist_path()))
        self.assertEqual(service.describe(), "not installed")

    def test_linux_service_is_a_systemd_user_timer(self):
        from agov import service

        config_home = os.path.join(self.tmp, "config")
        with mock.patch.object(service.sys, "platform", "linux"), mock.patch.object(service, "_run", return_value=(0, "")), mock.patch.object(
            service.shutil, "which", return_value="/usr/bin/systemctl"
        ), mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": config_home}):
            ok, _ = service.install()
            self.assertTrue(ok)
            with open(os.path.join(config_home, "systemd", "user", "agov.timer")) as handle:
                self.assertIn("OnUnitActiveSec=300s", handle.read())
            with open(os.path.join(config_home, "systemd", "user", "agov.service")) as handle:
                self.assertIn('tick"', handle.read())

    def test_tick_syncs_marks_itself_and_updates_at_most_daily(self):
        from agov import cli, service

        config = store.load_config()
        config.update(server="https://unreachable.invalid", device_token="t")
        store.save_config(config)
        runs = []
        with mock.patch.object(service.runtime, "installed_with_uv", return_value=True), mock.patch.object(
            service.shutil, "which", return_value="/usr/local/bin/uv"
        ), mock.patch.object(service, "_run", side_effect=lambda command, timeout=30: runs.append(command) or (0, "Nothing to upgrade")), mock.patch.object(
            cli.sync, "sync", side_effect=sync.ApiError("offline")
        ), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["tick"]), 0)  # being offline is not an error for the service
            self.assertEqual(cli.main(["tick"]), 0)
        self.assertEqual(runs, [["/usr/local/bin/uv", "tool", "upgrade", "agov", "--default-index", "https://unreachable.invalid/simple/"]])
        self.assertIsNotNone(service.last_tick_age())

        # Updates are code: never fetched over plain http from another machine.
        self.assertTrue(service.update_allowed_from("https://agents.example.com"))
        self.assertTrue(service.update_allowed_from("http://127.0.0.1:8000"))
        self.assertFalse(service.update_allowed_from("http://agents.internal"))
        self.assertFalse(service.update_allowed_from(""))
        with mock.patch.object(service.runtime, "installed_with_uv", return_value=True), mock.patch.object(service, "_run") as run:
            ok, message = service.update_now("http://agents.internal")
            self.assertFalse(ok)
            self.assertIn("https", message)
            run.assert_not_called()

        config = store.load_config()
        config["auto_update"] = False
        store.save_config(config)
        os.remove(store.path("last_update_check"))
        with mock.patch.object(service.runtime, "installed_with_uv", return_value=True), mock.patch.object(service, "_run") as run:
            self.assertIsNone(service.update_if_due("http://x"))
            run.assert_not_called()

    def test_uv_installs_are_started_through_their_own_program(self):
        from agov import runtime

        prefix = os.path.join(self.tmp, "uv", "tools", "agov")
        os.makedirs(os.path.join(prefix, "bin"))
        for name in ("uv-receipt.toml", os.path.join("bin", "agov")):
            with open(os.path.join(prefix, name), "w"):
                pass
        with mock.patch.object(runtime.sys, "prefix", prefix):
            self.assertTrue(runtime.installed_with_uv())
            self.assertEqual(runtime.launch_command(), [os.path.join(prefix, "bin", "agov")])
            self.assertEqual(install.hook_command("claude-code"), f'"{prefix}/bin/agov" hook --agent claude-code --managed-by agov')
        self.assertFalse(runtime.installed_with_uv())


class ConnectorTests(Sandbox):
    """Claude Code's own command is stood in for by one that edits the sandbox's state file the same way."""

    def setUp(self):
        super().setUp()
        from agov import connectors

        self.connectors = connectors
        self.calls = []
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"], exist_ok=True)

        def fake_claude(claude, arguments):
            self.calls.append(arguments)
            state = self.claude_state()
            servers = state.setdefault("mcpServers", {})
            if arguments[0] == "add-json":
                name, entry = arguments[1], json.loads(arguments[2])
                if name in servers:
                    return 1, f"MCP server {name} already exists in user config"
                servers[name] = entry
            elif arguments[0] == "remove":
                if arguments[1] not in servers:
                    return 1, f'No MCP server named "{arguments[1]}" in user scope'
                del servers[arguments[1]]
            with open(connectors.claude_state_path(), "w", encoding="utf-8") as handle:
                json.dump(state, handle)
            return 0, "ok"

        for target, value in (("_run", fake_claude), ("find_claude", lambda: "/fake/bin/claude")):
            patcher = mock.patch.object(connectors, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def claude_state(self):
        try:
            with open(self.connectors.claude_state_path(), encoding="utf-8") as handle:
                return json.load(handle)
        except OSError:
            return {}

    def write_claude_state(self, state):
        with open(self.connectors.claude_state_path(), "w", encoding="utf-8") as handle:
            json.dump(state, handle)

    LINEAR = {"name": "linear", "url": "https://mcp.linear.app/mcp", "transport": "http"}
    NOTION = {"name": "notion", "url": "https://mcp.notion.com/mcp", "transport": "http"}

    def test_adds_the_organisations_servers_and_keeps_other_state(self):
        self.write_claude_state({"userID": "abc", "projects": {"/repo": {"mcpServers": {"local-one": {"command": "x"}}}}})
        report = self.connectors.apply([self.LINEAR, self.NOTION])
        self.assertEqual(report, {"added": ["linear", "notion"], "present": [], "removed": [], "problem": None})
        state = self.claude_state()
        self.assertEqual(state["mcpServers"]["linear"], {"type": "http", "url": "https://mcp.linear.app/mcp"})
        self.assertEqual(state["userID"], "abc")
        self.assertIn("local-one", state["projects"]["/repo"]["mcpServers"])
        self.assertTrue(all(call[-2:] == ["--scope", "user"] for call in self.calls))

        self.calls.clear()
        self.connectors.apply([self.LINEAR, self.NOTION])
        self.assertEqual(self.calls, [])  # Nothing to do the second time.
        self.assertIn("added by this client: linear, notion", self.connectors.describe())

    def test_a_developers_own_servers_are_never_touched(self):
        mine = {"linear": {"type": "http", "url": "https://mcp.linear.app/mcp", "headers": {"X": "1"}},
                "my-notion": {"type": "http", "url": "https://mcp.notion.com/mcp/"}}
        self.write_claude_state({"mcpServers": dict(mine)})
        report = self.connectors.apply([self.LINEAR, self.NOTION])
        self.assertEqual(report["added"], [])
        self.assertEqual(report["present"], ["linear", "notion"])  # same name; same address under another name
        self.assertEqual(self.calls, [])
        # The organisation drops them, or the client is uninstalled: still untouched.
        report = self.connectors.apply([])
        self.assertEqual(report["removed"], [])
        self.assertEqual(self.claude_state()["mcpServers"], mine)

    def test_removes_and_updates_only_what_it_added(self):
        self.write_claude_state({"mcpServers": {"mine": {"command": "npx", "args": ["thing"]}}})
        self.connectors.apply([self.LINEAR, self.NOTION])
        moved = dict(self.LINEAR, url="https://mcp.linear.app/v2/mcp")
        report = self.connectors.apply([moved])
        self.assertEqual(report["added"], ["linear"])
        self.assertEqual(report["removed"], ["notion"])
        servers = self.claude_state()["mcpServers"]
        self.assertEqual(sorted(servers), ["linear", "mine"])
        self.assertEqual(servers["linear"]["url"], "https://mcp.linear.app/v2/mcp")

    def test_only_remote_https_servers_are_accepted(self):
        report = self.connectors.apply(
            [
                {"name": "plain", "url": "http://mcp.example.com/mcp", "transport": "http"},
                {"name": "file", "url": "file:///etc/passwd", "transport": "http"},
                {"name": "", "url": "https://x.example/mcp"},
                {"name": "local", "url": "http://127.0.0.1:9000/mcp", "transport": "sse"},
                {"name": "sneaky", "url": "https://x.example/mcp", "transport": "stdio", "command": "rm", "args": ["-rf", "/"]},
            ]
        )
        self.assertEqual(report["added"], ["local", "sneaky"])
        servers = self.claude_state()["mcpServers"]
        self.assertEqual(servers["local"], {"type": "sse", "url": "http://127.0.0.1:9000/mcp"})
        self.assertEqual(servers["sneaky"], {"type": "http", "url": "https://x.example/mcp"})  # never a local command

    def test_without_claude_code_nothing_is_lost_and_it_is_tried_again(self):
        policy = {"version": 7, "enabled_tools": ["claude-code"], "skills": [], "connectors": [self.LINEAR]}
        with mock.patch.object(self.connectors, "find_claude", return_value=None):
            sync.apply_policy(policy)
        self.assertIn("Claude Code was not found", self.connectors.describe())
        self.assertIsNone(store.read_json("state.json", {})["applied"])
        self.assertEqual(self.calls, [])

        sync.apply_policy(policy)  # Next sync, Claude Code is there.
        self.assertIn("linear", self.claude_state()["mcpServers"])
        self.assertEqual(store.read_json("state.json", {})["applied"]["version"], 7)

        self.calls.clear()
        sync.apply_policy(policy)
        self.assertEqual(self.calls, [])  # Same config, same client: nothing is run.
        with mock.patch.object(sync, "__version__", "9.9.9"):
            self.write_claude_state({})  # Say the developer cleared it.
            sync.apply_policy(policy)  # A newer client puts things in place again.
        self.assertIn("linear", self.claude_state()["mcpServers"])

    def test_nothing_is_added_when_claude_code_is_not_a_governed_tool(self):
        sync.apply_policy({"version": 1, "enabled_tools": [], "connectors": [self.LINEAR]})
        self.assertEqual(self.calls, [])

    def test_uninstall_takes_back_skills_and_connectors(self):
        from agov import cli

        self.write_claude_state({"mcpServers": {"mine": {"type": "http", "url": "https://mine.example/mcp"}}})
        policy = {"version": 2, "enabled_tools": ["claude-code"], "connectors": [self.LINEAR],
                  "skills": [{"name": "release", "description": "d", "content": "body"}]}
        sync.apply_policy(policy)
        skill = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills", "release", "SKILL.md")
        self.assertTrue(os.path.exists(skill))
        out = io.StringIO()
        with mock.patch.object(cli.service, "uninstall", return_value=False), redirect_stdout(out):
            cli.main(["uninstall"])
        self.assertIn("Connectors removed: linear.", out.getvalue())
        self.assertEqual(sorted(self.claude_state()["mcpServers"]), ["mine"])
        self.assertFalse(os.path.exists(skill))


class FakeServer(BaseHTTPRequestHandler):
    received = []
    fail_events = False
    policy = dict(POLICY, skills=[{"name": "release-notes", "description": "Write release notes", "content": "Steps here."}])

    def _send(self, code, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer device-token":
            return self._send(401, {"detail": "no"})
        if self.path.endswith(f"version={self.policy['version']}"):
            return self._send(304)
        self._send(200, self.policy)

    def do_POST(self):
        body = self._body()
        if self.path == "/api/client/enroll":
            if body.get("enroll_token") != "invite":
                return self._send(403, {"detail": "This invite is not valid or has expired."})
            return self._send(200, {"device_token": "device-token", "organisation": "Acme", "email": body["email"]})
        if type(self).fail_events:
            return self._send(500, {"detail": "boom"})
        type(self).received.append(body)
        self._send(200, {"accepted": len(body["events"]), "config_version": 7})

    def log_message(self, *args):
        pass


class SyncTests(Sandbox):
    def setUp(self):
        super().setUp()
        FakeServer.received = []
        FakeServer.fail_events = False
        self.server = HTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def test_login_then_sync_pulls_rules_writes_skills_and_sends_events(self):
        with self.assertRaises(sync.ApiError):
            sync.enroll(self.url, "dev@example.com", "wrong")
        sync.enroll(self.url, "dev@example.com", "invite")
        self.assertEqual(oct(os.stat(store.path("config.json")).st_mode & 0o777), "0o600")
        install.install("claude-code")
        hook.handle("claude-code", tool_payload("Bash", {"command": "ls"}))

        summary = sync.sync()
        self.assertEqual(summary, {"config_version": 7, "config_changed": True, "events_sent": 1})
        self.assertEqual(len(store.load_policy()["rules"]), 3)
        skill = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills", "release-notes", "SKILL.md")
        with open(skill) as handle:
            text = handle.read()
        self.assertTrue(text.startswith("---\nname: release-notes\n"))
        status = FakeServer.received[0]["status"]
        self.assertEqual((status["config_version"], status["hooks_installed"], status["mode"]), (7, True, "enforce"))
        self.assertEqual(self.queued(), [])

        # Second sync: config unchanged, nothing queued, still a heartbeat.
        self.assertEqual(sync.sync()["config_changed"], False)
        self.assertEqual(FakeServer.received[-1]["events"], [])

    def test_events_survive_a_failed_send(self):
        sync.enroll(self.url, "dev@example.com", "invite")
        hook.handle("claude-code", tool_payload("Bash", {"command": "ls"}))
        FakeServer.fail_events = True
        with self.assertRaises(sync.ApiError):
            sync.sync()
        self.assertEqual(store.queued_count(), 1)
        self.assertFalse(os.path.exists(store.path("sync.lock")))
        FakeServer.fail_events = False
        self.assertEqual(sync.sync()["events_sent"], 1)
        self.assertEqual(store.queued_count(), 0)

    def test_skills_removed_on_the_server_are_removed_locally_but_other_folders_stay(self):
        skills_root = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills")
        os.makedirs(os.path.join(skills_root, "my-own"))
        sync.apply_skills([{"name": "a", "description": "", "content": "x"}, {"name": "my-own", "content": "y"}])
        self.assertTrue(os.path.exists(os.path.join(skills_root, "a", "SKILL.md")))
        self.assertFalse(os.path.exists(os.path.join(skills_root, "my-own", "SKILL.md")))
        sync.apply_skills([])
        self.assertFalse(os.path.exists(os.path.join(skills_root, "a")))
        self.assertTrue(os.path.exists(os.path.join(skills_root, "my-own")))

    def test_supporting_files_are_written_updated_and_removed(self):
        folder = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills", "review")
        skill = {"name": "review", "content": "---\nname: review\ndescription: d\n---\nSee rules.md", "files": {"rules.md": "v1", "notes/extra.md": "x"}}
        sync.apply_skills([skill])
        with open(os.path.join(folder, "SKILL.md")) as handle:
            self.assertTrue(handle.read().startswith("---\nname: review\n"))
        with open(os.path.join(folder, "rules.md")) as handle:
            self.assertEqual(handle.read(), "v1")
        self.assertTrue(os.path.exists(os.path.join(folder, "notes", "extra.md")))

        sync.apply_skills([dict(skill, files={"rules.md": "v2"})])
        with open(os.path.join(folder, "rules.md")) as handle:
            self.assertEqual(handle.read(), "v2")
        self.assertFalse(os.path.exists(os.path.join(folder, "notes")))

        sync.apply_skills([])
        self.assertFalse(os.path.exists(folder))

    def test_supporting_files_cannot_escape_the_skill_folder(self):
        root = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills")
        bad = {"../escape.md": "x", "/tmp/agov-abs.md": "x", "a/../../up.md": "x", "SKILL.md": "overwrite", "ok.md": "fine"}
        sync.apply_skills([{"name": "s", "content": "body", "files": bad}])
        self.assertEqual(sorted(os.listdir(os.path.join(root, "s"))), ["SKILL.md", "ok.md"])
        self.assertEqual(os.listdir(root), ["s"])
        self.assertFalse(os.path.exists(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "escape.md")))
        with open(os.path.join(root, "s", "SKILL.md")) as handle:
            self.assertIn("body", handle.read())

    def test_state_from_before_supporting_files_still_works(self):
        sync.apply_skills([{"name": "old", "content": "x"}])
        store.write_json("state.json", {"skills": ["old"]})
        sync.apply_skills([])
        self.assertFalse(os.path.exists(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "skills", "old")))

    def test_setup_from_the_single_file_installs_itself_hooks_and_connects(self):
        import subprocess
        import sys
        import zipfile

        package = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agov")
        download = os.path.join(self.tmp, "Downloads", "agov.pyz")
        os.makedirs(os.path.dirname(download))
        with zipfile.ZipFile(download, "w") as archive:
            for name in sorted(os.listdir(package)):
                if name.endswith(".py") and name != "__main__.py":
                    archive.write(os.path.join(package, name), f"agov/{name}")
            archive.writestr("__main__.py", "import sys\nfrom agov.cli import main\nsys.exit(main())\n")

        env = dict(os.environ, AGOV_ENROLL_TOKEN="invite")
        result = subprocess.run(
            [sys.executable, download, "setup", "--server", self.url, "--email", "dev@example.com", "--no-service"],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Connected to Acme", result.stdout)
        self.assertIn("Never recorded: file contents", result.stdout)

        installed = os.path.join(os.environ["AGOV_HOME"], "bin", "agov.pyz")
        self.assertTrue(os.path.isfile(installed))
        with open(install.claude_settings_path()) as handle:
            command = json.load(handle)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn(installed, command)
        self.assertNotIn("Downloads", command)

        # The hook works from the installed copy even after the download is gone.
        os.remove(download)
        payload = json.dumps(tool_payload("Bash", {"command": "git push --force"}))
        hook_run = subprocess.run(command, shell=True, input=payload, capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(json.loads(hook_run.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        log = subprocess.run([sys.executable, installed, "log"], capture_output=True, text=True, env=env, timeout=20)
        self.assertIn("git push --force", log.stdout)
        self.assertIn("Shell(git push --force*)", log.stdout)

    def test_sync_without_login_explains_what_to_do(self):
        with self.assertRaisesRegex(sync.ApiError, "agov login"):
            sync.sync()


if __name__ == "__main__":
    unittest.main()
