"""Files the client keeps under ~/.agov (override with AGOV_HOME).

config.json   server URL, device token, local mode. Mode 0600.
rules.json    the last config pulled from the server.
queue.jsonl   events waiting to be sent, one JSON object per line.
history.jsonl the most recent events, kept so the developer can see exactly
              what was recorded about them (`agov log`).
errors.log    anything that went wrong inside a hook.
"""
import json
import os
import time
import uuid

QUEUE_LIMIT_BYTES = 20 * 1024 * 1024
HISTORY_LIMIT_BYTES = 1024 * 1024


def home() -> str:
    return os.environ.get("AGOV_HOME") or os.path.join(os.path.expanduser("~"), ".agov")


def path(name: str) -> str:
    return os.path.join(home(), name)


def ensure_home():
    os.makedirs(home(), mode=0o700, exist_ok=True)


def read_json(name, default):
    try:
        with open(path(name), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(name, data, private=False):
    ensure_home()
    target = path(name)
    temporary = f"{target}.{os.getpid()}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    with os.fdopen(os.open(temporary, flags, 0o600 if private else 0o644), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    os.replace(temporary, target)


def load_config():
    config = read_json("config.json", {})
    if not isinstance(config, dict):
        config = {}
    if not config.get("device_id"):
        config["device_id"] = uuid.uuid4().hex
        write_json("config.json", config, private=True)
    return config


def save_config(config):
    write_json("config.json", config, private=True)


def load_policy():
    policy = read_json("rules.json", {})
    return policy if isinstance(policy, dict) else {}


def effective_mode(config, policy) -> str:
    """enforce or monitor, after applying the organisation's setting."""
    enforcement = policy.get("enforcement")
    if enforcement in ("enforce", "monitor"):
        return enforcement
    return config.get("mode") if config.get("mode") in ("enforce", "monitor") else "monitor"


def enqueue(event: dict):
    ensure_home()
    target = path("queue.jsonl")
    try:
        if os.path.getsize(target) > QUEUE_LIMIT_BYTES:
            return  # Offline for a very long time: stop growing the file.
    except OSError:
        pass
    line = json.dumps(event, separators=(",", ":")) + "\n"
    # One short append is atomic enough for concurrent hooks.
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as handle:
        handle.write(line)
    _remember(line)


def _remember(line: str):
    """Keep a rolling local copy of what was recorded."""
    target = path("history.jsonl")
    try:
        if os.path.getsize(target) > HISTORY_LIMIT_BYTES:
            with open(target, encoding="utf-8") as handle:
                lines = handle.readlines()
            with open(f"{target}.tmp", "w", encoding="utf-8") as handle:
                handle.writelines(lines[len(lines) // 2 :])
            os.replace(f"{target}.tmp", target)
    except OSError:
        pass
    try:
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass


def recent(limit: int):
    try:
        with open(path("history.jsonl"), encoding="utf-8") as handle:
            lines = handle.readlines()[-limit:]
    except OSError:
        return []
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events


def queued_count() -> int:
    total = 0
    for name in pending_files():
        try:
            with open(name, encoding="utf-8") as handle:
                total += sum(1 for _ in handle)
        except OSError:
            pass
    return total


def pending_files():
    try:
        names = sorted(os.listdir(home()))
    except OSError:
        return []
    return [path(n) for n in names if n == "queue.jsonl" or n.startswith("queue.sending-")]


def claim_queue():
    """Move the live queue aside so hooks can keep appending while we send."""
    live = path("queue.jsonl")
    if os.path.exists(live):
        os.replace(live, path(f"queue.sending-{int(time.time() * 1000)}-{os.getpid()}.jsonl"))
    return [p for p in pending_files() if not p.endswith("queue.jsonl")]


def log_error(message: str):
    try:
        ensure_home()
        with open(path("errors.log"), "a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {message}\n")
    except OSError:
        pass
