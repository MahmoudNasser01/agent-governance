"""Run the client in the background.

The hooks only run while a coding agent is in use. The background service
fills the gaps: every few minutes it sends whatever is still queued, pulls
rule changes, reports that the machine is alive and, once a day, updates the
client itself when it was installed with uv.

macOS: a per-user LaunchAgent. Linux: a systemd user timer. Nothing runs as
root, nothing listens on a port, and nothing stays in memory between runs:
the system starts `agov tick`, it does its work in a second or two and exits.
"""
import os
import plistlib
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

from . import runtime, store

LABEL = "com.agov.client"
INTERVAL_SECONDS = 300
UPDATE_EVERY_SECONDS = 24 * 3600
LOG_LIMIT_BYTES = 512 * 1024


def _run(command, timeout=30):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def tick_command():
    return runtime.launch_command() + ["tick"]


# ---------- macOS ----------

def plist_path():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", f"{LABEL}.plist")


def plist_bytes():
    home = os.path.expanduser("~")
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": tick_command(),
            "StartInterval": INTERVAL_SECONDS,
            "RunAtLoad": True,
            "ProcessType": "Background",
            "LowPriorityIO": True,
            "StandardOutPath": store.path("service.log"),
            "StandardErrorPath": store.path("service.log"),
            "EnvironmentVariables": {
                # launchd starts jobs with a bare PATH; uv usually lives in one of these.
                "PATH": f"{home}/.local/bin:{home}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                **({"AGOV_HOME": os.environ["AGOV_HOME"]} if os.environ.get("AGOV_HOME") else {}),
            },
        }
    )


def _install_macos():
    target = plist_path()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    domain = f"gui/{os.getuid()}"
    _run(["launchctl", "bootout", f"{domain}/{LABEL}"])  # Replace an earlier copy; fine if there is none.
    with open(target, "wb") as handle:
        handle.write(plist_bytes())
    code, output = _run(["launchctl", "bootstrap", domain, target])
    if code != 0:
        time.sleep(1)  # An earlier copy can take a moment to go away.
        code, output = _run(["launchctl", "bootstrap", domain, target])
    if code != 0:
        code, output = _run(["launchctl", "load", "-w", target])  # Older macOS spelling.
    if code != 0:
        _uninstall_macos()
        reason = output.splitlines()[-1] if output else "no message"
        return False, f"No background service: launchctl could not start it ({reason}). The hooks still send events while an agent is in use."
    return True, f"Background service installed ({target}); it runs every {INTERVAL_SECONDS // 60} minutes."


def _uninstall_macos():
    target = plist_path()
    _run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"])
    if os.path.exists(target):
        os.remove(target)
        return True
    return False


# ---------- Linux ----------

def _unit_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "systemd", "user")


def unit_files():
    command = " ".join(f'"{part}"' for part in tick_command())
    service = f"[Unit]\nDescription=Agent governance client\n\n[Service]\nType=oneshot\nExecStart={command}\n"
    if os.environ.get("AGOV_HOME"):
        service += f'Environment="AGOV_HOME={os.environ["AGOV_HOME"]}"\n'
    timer = (
        "[Unit]\nDescription=Agent governance client, every few minutes\n\n"
        f"[Timer]\nOnBootSec=1min\nOnUnitActiveSec={INTERVAL_SECONDS}s\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n"
    )
    return {"agov.service": service, "agov.timer": timer}


def _install_linux():
    if not shutil.which("systemctl"):
        return False, "systemd was not found, so no background service was installed. The hooks still send events while an agent is in use."
    folder = _unit_dir()
    os.makedirs(folder, exist_ok=True)
    for name, text in unit_files().items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    _run(["systemctl", "--user", "daemon-reload"])
    code, output = _run(["systemctl", "--user", "enable", "--now", "agov.timer"])
    if code != 0:
        _uninstall_linux()  # Leave nothing half-installed behind.
        reason = output.splitlines()[-1] if output else "no message"
        return False, f"No background service: systemd could not start the timer ({reason}). The hooks still send events while an agent is in use."
    return True, f"Background service installed (systemd user timer); it runs every {INTERVAL_SECONDS // 60} minutes."


def _uninstall_linux():
    _run(["systemctl", "--user", "disable", "--now", "agov.timer"])
    removed = False
    for name in unit_files():
        target = os.path.join(_unit_dir(), name)
        if os.path.exists(target):
            os.remove(target)
            removed = True
    return removed


# ---------- common ----------

def install():
    """Install and start the background service. Returns (ok, message)."""
    if sys.platform == "darwin":
        ok, message = _install_macos()
    elif sys.platform.startswith("linux"):
        ok, message = _install_linux()
    else:
        ok, message = False, "No background service on this system. The hooks still send events while an agent is in use."
    config = store.load_config()
    config["service"] = bool(ok)
    store.save_config(config)
    return ok, message


def uninstall():
    removed = _uninstall_macos() if sys.platform == "darwin" else _uninstall_linux() if sys.platform.startswith("linux") else False
    config = store.load_config()
    config["service"] = False
    store.save_config(config)
    return removed


def last_tick_age():
    """Seconds since the service last ran, or None if it never has."""
    try:
        return time.time() - os.path.getmtime(store.path("last_tick"))
    except OSError:
        return None


def describe():
    config = store.load_config()
    if not config.get("service"):
        return "not installed"
    age = last_tick_age()
    if age is None:
        return "installed, has not run yet"
    if age > 4 * INTERVAL_SECONDS:
        return f"installed, but last ran {int(age // 60)} minutes ago"
    return f"running, last ran {int(age // 60)} min ago" if age >= 60 else "running, last ran just now"


def mark_tick():
    store.ensure_home()
    with open(store.path("last_tick"), "w", encoding="utf-8"):
        pass
    try:
        if os.path.getsize(store.path("service.log")) > LOG_LIMIT_BYTES:
            os.truncate(store.path("service.log"), 0)
    except OSError:
        pass


def update_allowed_from(server) -> bool:
    """Updates are code that runs on this machine, so they are only fetched
    over https, or from this same computer (a local trial)."""
    parts = urlsplit(server or "")
    return parts.scheme == "https" or parts.hostname in ("127.0.0.1", "localhost", "::1")


def update_now(server):
    """Ask uv for a newer client from the organisation's own index. Returns (ok, message)."""
    if not runtime.installed_with_uv():
        return False, "This client was not installed with uv, so it cannot update itself. Download it again to update."
    if not update_allowed_from(server):
        return False, f"Not updating from {server}: updates are only fetched over https."
    uv = shutil.which("uv")
    if not uv:
        return False, "uv was not found on PATH, so the client was not updated."
    # --default-index: only the organisation's server is asked, never the public index.
    code, output = _run([uv, "tool", "upgrade", "agov", "--default-index", f"{server}/simple/"], timeout=180)
    last_line = output.splitlines()[-1] if output else ""
    return code == 0, last_line or ("done" if code == 0 else "uv gave no message")


def update_if_due(server):
    """Once a day, let uv fetch a newer client from the organisation's own index.
    Returns a short description when an update was attempted, else None."""
    config = store.load_config()
    if not config.get("auto_update", True) or not runtime.installed_with_uv() or not server:
        return None
    marker = store.path("last_update_check")
    try:
        if time.time() - os.path.getmtime(marker) < UPDATE_EVERY_SECONDS:
            return None
    except OSError:
        pass
    with open(marker, "w", encoding="utf-8"):
        pass
    ok, message = update_now(server)
    return f"update check: {message}" if ok else f"update skipped: {message}"
