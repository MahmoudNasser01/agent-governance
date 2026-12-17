"""Add and remove our hooks in an agent's settings file without disturbing
anything else in it."""
import json
import os
import shutil
import time

from . import runtime
from .adapters import ADAPTERS

# An ignored flag on the command line; this is how we recognise our own entries.
MARKER = "--managed-by agov"


def hook_command(agent: str) -> str:
    program = " ".join(f'"{part}"' for part in runtime.launch_command())
    return f"{program} hook --agent {agent} {MARKER}"


def claude_settings_path() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "settings.json")


def _settings_path(agent: str) -> str:
    if agent == "claude-code":
        return claude_settings_path()
    raise ValueError(f"No installer for {agent} yet.")


def _load(settings_path):
    if not os.path.exists(settings_path):
        return {}
    with open(settings_path, encoding="utf-8") as handle:
        text = handle.read()
    if not text.strip():
        return {}
    data = json.loads(text)  # A broken file is reported, never overwritten.
    if not isinstance(data, dict):
        raise ValueError(f"{settings_path} does not hold a JSON object.")
    return data


def _write(settings_path, data):
    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    temporary = f"{settings_path}.agov.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, settings_path)


def _is_ours(hook) -> bool:
    return isinstance(hook, dict) and MARKER in str(hook.get("command", ""))


def _strip_ours(hooks: dict) -> bool:
    """Remove our entries from a hooks mapping in place. True if anything changed."""
    changed = False
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list):
                kept_groups.append(group)
                continue
            kept = [h for h in inner if not _is_ours(h)]
            if len(kept) != len(inner):
                changed = True
            if kept:
                kept_groups.append(dict(group, hooks=kept))
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
            changed = True
    return changed


def is_installed(agent: str) -> bool:
    try:
        settings = _load(_settings_path(agent))
    except (OSError, ValueError):
        return False
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return False
    adapter = ADAPTERS[agent]
    for event in (adapter.prompt_event, adapter.tool_event):
        groups = hooks.get(event) if isinstance(hooks.get(event), list) else []
        if not any(_is_ours(h) for g in groups if isinstance(g, dict) for h in g.get("hooks", []) or []):
            return False
    return True


def install(agent: str) -> str:
    """Install or refresh our hooks. Returns the settings file path."""
    settings_path = _settings_path(agent)
    settings = _load(settings_path)
    if os.path.exists(settings_path) and not is_installed(agent):
        shutil.copy2(settings_path, f"{settings_path}.agov-backup-{time.strftime('%Y%m%d-%H%M%S')}")

    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    _strip_ours(hooks)
    for event, groups in ADAPTERS[agent].hook_config(hook_command(agent)).items():
        hooks.setdefault(event, [])
        hooks[event].extend(groups)
    settings["hooks"] = hooks
    _write(settings_path, settings)
    return settings_path


def uninstall(agent: str) -> bool:
    settings_path = _settings_path(agent)
    if not os.path.exists(settings_path):
        return False
    settings = _load(settings_path)
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict) or not _strip_ours(hooks):
        return False
    if hooks:
        settings["hooks"] = hooks
    else:
        settings.pop("hooks", None)
    _write(settings_path, settings)
    return True
