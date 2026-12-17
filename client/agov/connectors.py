"""Register the organisation's connectors (remote MCP servers) in Claude Code.

Claude Code keeps the servers a person has added for all their projects
("user scope") in its own state file, next to a lot of other state, and
rewrites that file while it runs. So this module only ever reads that file.
Every change goes through Claude Code's own command, `claude mcp add-json`
and `claude mcp remove`, which takes care of locking and of the file's format.

Rules of the road:
- Only servers this client added are ever changed or removed.
- A server the developer already has, under the same name or at the same
  address, is left exactly as it is.
- Only remote servers are accepted, over https (http for this computer only).
  The organisation's list can never make Claude Code start a local program.
"""
import glob
import json
import os
import shutil
import subprocess
from urllib.parse import urlsplit

from . import store

TRANSPORTS = ("http", "sse")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def claude_state_path() -> str:
    """Where Claude Code keeps user-scope MCP servers."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~")
    return os.path.join(base, ".claude.json")


def existing_servers() -> dict:
    """The user-scope servers Claude Code has now. Read only."""
    try:
        with open(claude_state_path(), encoding="utf-8") as handle:
            servers = json.load(handle).get("mcpServers")
    except (OSError, ValueError, AttributeError):
        return {}
    return servers if isinstance(servers, dict) else {}


def find_claude():
    """The Claude Code program, or None. The background service starts with a
    short PATH, so the usual install locations are checked as well."""
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".local", "bin", "claude"),
        os.path.join(home, ".claude", "local", "claude"),
        "/opt/homebrew/bin/claude",
        "/usr/local/bin/claude",
        os.path.join(home, ".npm-global", "bin", "claude"),
        os.path.join(home, ".volta", "bin", "claude"),
        os.path.join(home, ".bun", "bin", "claude"),
    ]
    candidates += sorted(glob.glob(os.path.join(home, ".nvm", "versions", "node", "*", "bin", "claude")), reverse=True)
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _run(claude, arguments):
    # Claude Code installed with npm needs `node`, which sits next to it.
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(claude) + os.pathsep + env.get("PATH", "")
    try:
        done = subprocess.run(
            [claude, "mcp", *arguments],
            capture_output=True,
            text=True,
            timeout=45,
            env=env,
            cwd=os.path.expanduser("~"),
            stdin=subprocess.DEVNULL,
        )
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def _clean_name(name) -> str:
    return "".join(c for c in str(name or "") if c.isalnum() or c in "-_")[:64]


def acceptable_url(url) -> bool:
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return False
    if not parts.hostname:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)


def _same_address(a, b) -> bool:
    return str(a or "").rstrip("/").lower() == str(b or "").rstrip("/").lower()


def _wanted(connectors):
    wanted = {}
    for item in connectors or []:
        if not isinstance(item, dict):
            continue
        name = _clean_name(item.get("name"))
        url = str(item.get("url") or "")
        transport = item.get("transport") if item.get("transport") in TRANSPORTS else "http"
        if not name:
            continue
        if not acceptable_url(url):
            store.log_error(f"connector {name}: skipped, {url!r} is not an https address")
            continue
        wanted[name] = {"type": transport, "url": url}
    return wanted


def apply(connectors):
    """Make Claude Code's user-scope servers match the organisation's list, as
    far as this client is allowed to. Returns a report:

        added    names this client has registered (now or earlier)
        present  names the developer already had, left untouched
        removed  names taken out because the organisation dropped them
        problem  why something could not be done, or None

    The report is also kept in state.json for `agov status`."""
    state = store.read_json("state.json", {})
    managed = state.get("connectors") if isinstance(state.get("connectors"), dict) else {}
    wanted = _wanted(connectors)
    existing = existing_servers()

    to_remove, to_add, present = [], [], []
    for name in sorted(set(managed) - set(wanted)):
        to_remove.append(name)
    for name, entry in sorted(wanted.items()):
        current = existing.get(name)
        if name in managed:
            if isinstance(current, dict) and current.get("type") == entry["type"] and _same_address(current.get("url"), entry["url"]):
                continue  # Already as it should be.
            if current is not None:
                to_remove.append(name)  # Ours, but the address or transport changed.
            to_add.append(name)
        elif current is not None:
            present.append(name)  # The developer's own entry with this name.
        elif any(isinstance(other, dict) and _same_address(other.get("url"), entry["url"]) for other in existing.values()):
            present.append(name)  # Same server, under a name the developer chose.
        else:
            to_add.append(name)

    removed, problem = [], None
    if to_remove or to_add:
        claude = find_claude()
        if claude is None:
            problem = "Claude Code was not found, so connectors could not be added. They will be added at the next sync once it is installed."
        else:
            for name in to_remove:
                if name in existing:
                    code, output = _run(claude, ["remove", name, "--scope", "user"])
                    if code != 0 and name in existing_servers():
                        problem = f"could not remove {name}: {output.splitlines()[-1] if output else 'no message'}"
                        continue
                if name not in wanted:
                    managed.pop(name, None)
                    removed.append(name)
            for name in to_add:
                if name in existing_servers():
                    continue  # A removal above failed; leave it for the next sync.
                code, output = _run(claude, ["add-json", name, json.dumps(wanted[name]), "--scope", "user"])
                if code == 0:
                    managed[name] = wanted[name]
                else:
                    managed.pop(name, None)
                    problem = f"could not add {name}: {output.splitlines()[-1] if output else 'no message'}"
        if problem:
            store.log_error(f"connectors: {problem}")

    for name in list(managed):
        if name in wanted and name not in to_add:
            managed[name] = wanted[name]

    report = {
        "added": sorted(name for name in managed if name in wanted),
        "present": sorted(present),
        "removed": sorted(removed),
        "problem": problem,
    }
    state = store.read_json("state.json", {})
    state["connectors"] = managed
    state["connector_report"] = report
    store.write_json("state.json", state)
    return report


def describe() -> str:
    """One line for `agov status`."""
    report = store.read_json("state.json", {}).get("connector_report")
    if not isinstance(report, dict):
        return "none yet"
    parts = []
    if report.get("added"):
        parts.append(f"added by this client: {', '.join(report['added'])}")
    if report.get("present"):
        parts.append(f"already in Claude Code, left as they are: {', '.join(report['present'])}")
    if report.get("problem"):
        parts.append(f"problem: {report['problem']}")
    return "; ".join(parts) if parts else "none"
