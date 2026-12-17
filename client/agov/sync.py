"""Talk to the governance API: enrol, pull config, push queued events."""
import json
import os
import platform
import socket
import subprocess
import time
import urllib.error
import urllib.request

from . import __version__, connectors, install, runtime, store
from .adapters import ADAPTERS

TIMEOUT = 10
BATCH = 200
BACKGROUND_INTERVAL = 60
LOCK_STALE_AFTER = 120


class ApiError(Exception):
    pass


def _request(method, url, token=None, body=None):
    headers = {"Accept": "application/json", "User-Agent": f"agov/{__version__}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return 304, None
        try:
            detail = json.loads(error.read()).get("detail", "")
        except (ValueError, AttributeError):
            detail = ""
        raise ApiError(f"{error.code} from server. {detail}".strip()) from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise ApiError(f"Could not reach {url}: {getattr(error, 'reason', error)}") from None


def enroll(server, email, enroll_token):
    server = server.rstrip("/")
    config = store.load_config()
    _, body = _request(
        "POST",
        f"{server}/api/client/enroll",
        body={
            "email": email,
            "enroll_token": enroll_token,
            "device_id": config["device_id"],
            "hostname": socket.gethostname(),
            "platform": f"{platform.system()} {platform.machine()}".strip(),
            "client_version": __version__,
        },
    )
    config.update(server=server, email=body["email"], device_token=body["device_token"])
    store.save_config(config)
    return body


def installed_agents():
    return [name for name in ADAPTERS if install.is_installed(name)]


def _status(config, policy):
    agents = installed_agents()
    return {
        "config_version": policy.get("version", 0),
        "mode": store.effective_mode(config, policy),
        "hooks_installed": bool(agents),
        "agents": agents,
        "client_version": __version__,
    }


def _skills_dir():
    return os.path.join(os.path.dirname(install.claude_settings_path()), "skills")


def _safe_relative(path) -> bool:
    """True when a supporting file's path stays inside the skill's own folder."""
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or path == "SKILL.md":
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _remove_file(folder, relative):
    try:
        os.remove(os.path.join(folder, relative))
    except OSError:
        return
    # Tidy folders this file left empty, never above the skill folder itself.
    parent = os.path.dirname(os.path.join(folder, relative))
    while os.path.abspath(parent) != os.path.abspath(folder):
        try:
            os.rmdir(parent)
        except OSError:
            break
        parent = os.path.dirname(parent)


def apply_skills(skills):
    """Write the organisation's skills where Claude Code looks for them, and
    remove what we wrote earlier that is no longer in the config. Folders and
    files we did not create are never touched."""
    state = store.read_json("state.json", {})
    managed = state.get("skills", {})
    if isinstance(managed, list):  # Format used before skills could carry files.
        managed = {name: [] for name in managed}
    root = _skills_dir()
    wanted = {}
    for skill in skills:
        name = "".join(c for c in str(skill.get("name", "")) if c.isalnum() or c in "-_")
        if name:
            wanted[name] = skill

    for name, skill in wanted.items():
        folder = os.path.join(root, name)
        if os.path.exists(folder) and name not in managed:
            store.log_error(f"skill {name}: a folder with this name already exists, left alone")
            continue
        content = str(skill.get("content", ""))
        if not content.lstrip().startswith("---"):
            description = str(skill.get("description", "")).replace("\n", " ")
            content = f"---\nname: {name}\ndescription: {description}\n---\n\n{content}"
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8") as handle:
            handle.write(content if content.endswith("\n") else content + "\n")

        files = skill.get("files") if isinstance(skill.get("files"), dict) else {}
        written = []
        for relative, text in sorted(files.items()):
            target = os.path.join(folder, relative) if _safe_relative(relative) else None
            if target is None or not os.path.realpath(target).startswith(os.path.realpath(folder) + os.sep):
                store.log_error(f"skill {name}: skipped file with an unsafe path: {relative!r}")
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(str(text))
            written.append(relative)
        for stale in set(managed.get(name, [])) - set(written):
            _remove_file(folder, stale)
        managed[name] = written

    for name in sorted(set(managed) - set(wanted)):
        folder = os.path.join(root, name)
        for relative in managed[name] + ["SKILL.md"]:
            _remove_file(folder, relative)
        try:
            os.rmdir(folder)  # Only succeeds when nothing else is in it.
        except OSError:
            pass
        del managed[name]

    state["skills"] = managed
    store.write_json("state.json", state)


def apply_policy(policy, force=False):
    """Put the organisation's skills and connectors into Claude Code. Done when
    the config changes, and again when this client is newer than the one that
    last did it or the last attempt could not finish."""
    if "claude-code" not in policy.get("enabled_tools", []):
        return
    applied = store.read_json("state.json", {}).get("applied")
    mark = {"version": policy.get("version", 0), "client": __version__}
    if not force and applied == mark:
        return
    apply_skills(policy.get("skills", []))
    report = connectors.apply(policy.get("connectors", []))
    state = store.read_json("state.json", {})
    state["applied"] = None if report.get("problem") else mark
    store.write_json("state.json", state)


def pull_config(config, reapply=False):
    policy = store.load_policy()
    url = f"{config['server']}/api/client/config?version={policy.get('version', 0)}"
    status, body = _request("GET", url, token=config["device_token"])
    if status == 304 or not isinstance(body, dict):
        apply_policy(policy, force=reapply)
        return policy, False
    store.write_json("rules.json", body)
    apply_policy(body, force=True)
    return body, True


def push_events(config, policy):
    sent = 0
    status = _status(config, policy)
    files = store.claim_queue()
    for name in files:
        events = []
        with open(name, encoding="utf-8") as handle:
            for line in handle:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue  # A torn line from a crash; skip it.
        for start in range(0, len(events), BATCH):
            _request(
                "POST",
                f"{config['server']}/api/client/events",
                token=config["device_token"],
                body={"events": events[start : start + BATCH], "status": status},
            )
            sent += len(events[start : start + BATCH])
        os.remove(name)
    if not files:
        # Nothing queued: still report in so the dashboard sees the machine.
        _request(
            "POST",
            f"{config['server']}/api/client/events",
            token=config["device_token"],
            body={"events": [], "status": status},
        )
    return sent


def _take_lock():
    lock = store.path("sync.lock")
    store.ensure_home()
    try:
        if time.time() - os.path.getmtime(lock) > LOCK_STALE_AFTER:
            os.remove(lock)
    except OSError:
        pass
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return lock
    except FileExistsError:
        return None


def sync(reapply=False):
    """Pull config, then push events. Returns a short summary dict. With
    reapply, skills and connectors are put in place again even when the
    config has not changed."""
    config = store.load_config()
    if not config.get("server") or not config.get("device_token"):
        raise ApiError("Not connected to a server yet. Run: agov login")
    lock = _take_lock()
    if lock is None:
        return {"skipped": "another sync is running"}
    try:
        policy, changed = pull_config(config, reapply=reapply)
        sent = push_events(config, policy)
        return {"config_version": policy.get("version", 0), "config_changed": changed, "events_sent": sent}
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def sync_in_background_if_due(config):
    """Called from the hook: start a detached sync at most once a minute."""
    if not config.get("server") or not config.get("device_token"):
        return
    marker = store.path("last_sync")
    try:
        if time.time() - os.path.getmtime(marker) < BACKGROUND_INTERVAL:
            return
    except OSError:
        pass
    with open(marker, "w", encoding="utf-8"):
        pass
    _spawn(runtime.launch_command() + ["sync", "--quiet"])


def _spawn(command):
    """Start a process that outlives the hook and is not tied to its terminal."""
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
