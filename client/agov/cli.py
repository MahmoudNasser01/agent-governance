"""Command line for the governance client.

  agov setup                install the hooks, connect this machine and start the background service
  agov status               show what is installed and what is queued
  agov log                  show what was recorded about you, newest last
  agov check Shell "..."    see what the rules would decide
  agov mode monitor|enforce choose a mode (when your organisation allows it)
  agov sync                 pull rules and send queued events now
  agov service status       is the background service running? (also: install, uninstall)
  agov update               update this client now (--auto off stops the daily update)
  agov uninstall            remove the hooks and the background service
  agov init / agov login    the two halves of setup, separately
"""
import argparse
import base64
import getpass
import json
import os
import sys
from datetime import datetime

from . import __version__, connectors, hook, install, runtime, service, store, sync
from .adapters import ADAPTERS
from .rules import RuleSet, rule_label

DEFAULT_AGENT = "claude-code"


def cmd_init(args):
    settings_path = install.install(args.agent)
    print(f"Hooks installed for {args.agent} in {settings_path}")
    config = store.load_config()
    if not config.get("device_token"):
        print(f"Not connected to a server yet. Events stay on this machine until you run: {runtime.command_prefix()} login")
    return 0


def cmd_uninstall(args):
    removed = install.uninstall(args.agent)
    print("Hooks removed." if removed else "No hooks from this client were found.")
    if service.uninstall():
        print("Background service removed.")
    # Take back what this client put into Claude Code; anything else there is left alone.
    had_skills = bool(store.read_json("state.json", {}).get("skills"))
    sync.apply_skills([])
    if had_skills:
        print("Organisation skills removed.")
    report = connectors.apply([])
    if report["removed"]:
        print(f"Connectors removed: {', '.join(report['removed'])}.")
    if report["problem"]:
        print(f"Connectors: {report['problem']}")
    if runtime.installed_with_uv():
        print("To remove the program itself: uv tool uninstall agov")
    return 0


def cmd_login(args):
    token = args.token or os.environ.get("AGOV_ENROLL_TOKEN") or getpass.getpass("Invite token: ")
    result = sync.enroll(args.server, args.email, token.strip())
    print(f"Connected to {result['organisation']} as {result['email']}.")
    summary = sync.sync()
    rules = len(store.load_policy().get("rules", []))
    print(f"Pulled config version {summary.get('config_version')} with {rules} rules.")
    return 0


RECORDED = """What is recorded on this machine and sent to {organisation}:
  - each prompt you send to the agent: its length{prompt_detail}
  - each tool call: the tool, the command or file path (secrets redacted), and what the rules decided
  - repository and branch names, session id, time
Never recorded: file contents, command output, diffs.
Rules are currently {mode}."""


INVITE_PREFIX = "agov1."


def decode_invite(code: str):
    """An invite code carries the server address, the email and the one-time token."""
    code = code.strip()
    if not code.startswith(INVITE_PREFIX):
        raise ValueError("That does not look like an invite code. Copy it again from the invite you were sent.")
    body = code[len(INVITE_PREFIX):]
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return str(data["s"]), str(data["e"]), str(data["t"])
    except (ValueError, KeyError, TypeError):
        raise ValueError("The invite code is damaged. Copy it again from the invite you were sent.") from None


def cmd_setup(args):
    if args.invite:
        server, email, token = decode_invite(args.invite)
    else:
        if not args.server or not args.email:
            raise ValueError("Give --invite CODE, or both --server and --email.")
        server, email = args.server, args.email
        token = args.token or os.environ.get("AGOV_ENROLL_TOKEN") or getpass.getpass("Invite token: ")

    target = runtime.install_self()
    for agent in sorted(ADAPTERS):
        settings_path = install.install(agent)
        print(f"Hooks installed for {agent} in {settings_path}")
    result = sync.enroll(server, email, token.strip())
    config = store.load_config()
    config["auto_update"] = not args.no_auto_update
    store.save_config(config)
    if args.no_service:
        print("Background service skipped; events are sent while an agent is in use.")
    else:
        _, message = service.install()
        print(message)
    summary = sync.sync()
    policy = store.load_policy()
    config = store.load_config()
    mode = store.effective_mode(config, policy)
    print(f"\nConnected to {result['organisation']} as {result['email']}.")
    print(f"Pulled {len(policy.get('rules', []))} rules (version {summary.get('config_version')}).")
    print(f"Skills added to Claude Code: {_skills_line()}")
    print(f"Connectors (MCP servers): {connectors.describe()}")
    if store.read_json("state.json", {}).get("connectors"):
        print("  Start a new Claude Code session and run /mcp to sign in to each one.")
    print()
    print(
        RECORDED.format(
            organisation=result["organisation"],
            prompt_detail=" and its text, with secrets redacted" if policy.get("capture_prompts") else " only, not its text",
            mode="enforced: a denied action is stopped" if mode == "enforce" else "recorded only: nothing is blocked",
        )
    )
    prefix = runtime.command_name()
    print(f"\nSee it for yourself:  {prefix} log")
    print(f"Check the state:      {prefix} status")
    print(f"Test a rule:          {prefix} check Shell \"git push --force\"")
    if target != runtime.archive_path() and runtime.archive_path():
        print(f"\nThe client was copied to {target}; the downloaded file can be deleted.")
    print("\nNothing else to do. Use Claude Code as usual.")
    return 0


def _local_time(stamp) -> str:
    """An event's UTC timestamp in this machine's own time zone."""
    try:
        return datetime.fromisoformat(str(stamp)).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(stamp)[:19].replace("T", " ")


def cmd_log(args):
    events = store.recent(args.count)
    if not events:
        print("Nothing has been recorded yet. Events appear here as you use your coding agent.")
        return 0
    for event in events:
        when = _local_time(event.get("occurred_at", ""))
        if event.get("kind") == "prompt":
            text = f"prompt, {event.get('prompt_chars', 0)} characters"
            if "prompt_text" in event:
                text += f": {event['prompt_text'][:80]}"
            print(f"{when}  prompt  {text}")
            continue
        verdict = event.get("decision", "allow")
        if verdict != "allow" and not event.get("enforced"):
            verdict += " (recorded only)"
        rule = f"  [{event['rule_label']}]" if event.get("rule_label") else ""
        print(f"{when}  {verdict:<22}  {event.get('tool', ''):<9} {event.get('target', '')}{rule}")
    print(f"\n{len(events)} most recent events. This is everything the server receives about them.")
    return 0


def cmd_tick(args):
    """One run of the background service."""
    service.mark_tick()
    config = store.load_config()
    try:
        summary = sync.sync()
        if summary.get("events_sent"):
            print(f"{datetime.now():%Y-%m-%d %H:%M:%S} sent {summary['events_sent']} events")
    except sync.ApiError as error:
        store.log_error(f"tick: {error}")
    note = service.update_if_due(config.get("server"))
    if note:
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {note}")
    return 0


def cmd_service(args):
    if args.action == "install":
        ok, message = service.install()
        print(message)
        return 0 if ok else 1
    if args.action == "uninstall":
        print("Background service removed." if service.uninstall() else "No background service was installed.")
        return 0
    print(f"Background service: {service.describe()}")
    return 0


def cmd_update(args):
    config = store.load_config()
    if args.auto:
        config["auto_update"] = args.auto == "on"
        store.save_config(config)
        print(f"Automatic updates are {args.auto}.")
        return 0
    ok, message = service.update_now(config.get("server"))
    print(message)
    return 0 if ok else 1


def cmd_sync(args):
    # Typed by a person: put skills and connectors in place again even if nothing changed.
    summary = sync.sync(reapply=not args.quiet)
    if not args.quiet:
        if "skipped" in summary:
            print(f"Skipped: {summary['skipped']}.")
        else:
            print(f"Config version {summary['config_version']}; {summary['events_sent']} events sent.")
            print(f"Skills: {_skills_line()}")
            print(f"Connectors: {connectors.describe()}")
    return 0


def _skills_line() -> str:
    names = sorted(store.read_json("state.json", {}).get("skills") or [])
    return ", ".join(names) if names else "none"


def cmd_status(args):
    config = store.load_config()
    policy = store.load_policy()
    agents = sync.installed_agents()
    print(f"agov {__version__}")
    print(f"Server:  {config.get('server') or 'not connected'}")
    print(f"Account: {config.get('email') or '-'}")
    print(f"Hooks:   {', '.join(agents) if agents else 'not installed'}")
    print(f"Mode:    {store.effective_mode(config, policy)} (organisation setting: {policy.get('enforcement', 'none')})")
    print(f"Rules:   {len(policy.get('rules', []))} (config version {policy.get('version', 0)})")
    print(f"Queued:  {store.queued_count()} events waiting to be sent")
    print(f"Skills:  {_skills_line()}")
    print(f"Connectors: {connectors.describe()}")
    print(f"Service: {service.describe()}")
    how = "uv tool" if runtime.installed_with_uv() else "single file" if runtime.archive_path() else "source folder"
    can_update = runtime.installed_with_uv() and service.update_allowed_from(config.get("server"))
    updates = "on" if config.get("auto_update", True) and can_update else "off"
    print(f"Install: {how}, automatic updates {updates}")
    return 0


def cmd_mode(args):
    policy = store.load_policy()
    if policy.get("enforcement") in ("enforce", "monitor"):
        print(f"Your organisation has set the mode to {policy['enforcement']}; it cannot be changed here.")
        return 1
    config = store.load_config()
    config["mode"] = args.mode
    store.save_config(config)
    print(f"Mode set to {args.mode}.")
    return 0


def cmd_check(args):
    policy = store.load_policy()
    decision, rule = RuleSet(policy.get("rules", [])).evaluate(
        {"tool": args.tool, "target": args.target, "cwd": os.getcwd()}
    )
    if rule is None:
        print("allow (no rule matched)")
    else:
        print(f"{decision}: {rule_label(rule)} in \"{rule.get('group', '')}\"")
    return 0


def cmd_hook(args):
    return hook.main(args.agent)


def build_parser():
    parser = argparse.ArgumentParser(prog="agov", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"agov {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def agent_option(sub):
        sub.add_argument("--agent", default=DEFAULT_AGENT, choices=sorted(ADAPTERS))

    sub = commands.add_parser("init", help="install the hooks")
    agent_option(sub)
    sub.set_defaults(run=cmd_init)

    sub = commands.add_parser("uninstall", help="remove the hooks")
    agent_option(sub)
    sub.set_defaults(run=cmd_uninstall)

    sub = commands.add_parser("login", help="connect this machine to your organisation")
    sub.add_argument("--server", required=True, help="for example https://agents.internal.example.com")
    sub.add_argument("--email", required=True)
    sub.add_argument("--token", help="invite token; leave out to be asked, so it stays out of shell history")
    sub.set_defaults(run=cmd_login)

    sub = commands.add_parser("setup", help="install the hooks and connect this machine")
    sub.add_argument("--invite", help="the invite code you were sent; replaces the three options below")
    sub.add_argument("--server", help="the address your admin gave you")
    sub.add_argument("--email", help="your work email")
    sub.add_argument("--token", help="invite token; leave out to be asked, so it stays out of shell history")
    sub.add_argument("--no-service", action="store_true", help="do not install the background service")
    sub.add_argument("--no-auto-update", action="store_true", help="do not let the background service update this client")
    sub.set_defaults(run=cmd_setup)

    sub = commands.add_parser("service", help="manage the background service")
    sub.add_argument("action", choices=["status", "install", "uninstall"], nargs="?", default="status")
    sub.set_defaults(run=cmd_service)

    sub = commands.add_parser("update", help="update this client now, or switch automatic updates on or off")
    sub.add_argument("--auto", choices=["on", "off"], help="switch the daily automatic update on or off")
    sub.set_defaults(run=cmd_update)

    sub = commands.add_parser("tick", help=argparse.SUPPRESS)
    sub.set_defaults(run=cmd_tick)

    sub = commands.add_parser("log", help="show what was recorded about you")
    sub.add_argument("-n", "--count", type=int, default=30)
    sub.set_defaults(run=cmd_log)

    sub = commands.add_parser("sync", help="pull rules and send queued events")
    sub.add_argument("--quiet", action="store_true")
    sub.set_defaults(run=cmd_sync)

    sub = commands.add_parser("status", help="show the current state")
    sub.set_defaults(run=cmd_status)

    sub = commands.add_parser("mode", help="switch between monitor and enforce")
    sub.add_argument("mode", choices=["monitor", "enforce"])
    sub.set_defaults(run=cmd_mode)

    sub = commands.add_parser("check", help="see what the rules decide for an action")
    sub.add_argument("tool", choices=["Shell", "FileRead", "FileWrite", "WebFetch", "MCP"])
    sub.add_argument("target")
    sub.set_defaults(run=cmd_check)

    sub = commands.add_parser("hook", help=argparse.SUPPRESS)
    sub.add_argument("--agent", required=True)
    sub.add_argument("--managed-by", help=argparse.SUPPRESS)
    sub.set_defaults(run=cmd_hook)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.run(args) or 0
    except sync.ApiError as error:
        if getattr(args, "quiet", False):
            store.log_error(f"sync: {error}")
            return 1
        print(f"agov: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"agov: {error}", file=sys.stderr)
        return 1
