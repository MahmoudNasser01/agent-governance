"""Where this client is running from, so hooks and background syncs can start it again.

The client runs three ways: from its source folder (``python3 client/agov``),
as an installed package, or as the single file ``agov.pyz`` that the server
offers for download. Whatever ``entry_point()`` returns is what gets passed
to the Python interpreter.
"""
import os
import shutil
import sys

from . import store

_override = None


def _package_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def archive_path():
    """The .pyz file this code was loaded from, or None when running from a folder."""
    parent = os.path.dirname(_package_dir())
    return parent if os.path.isfile(parent) else None


def entry_point() -> str:
    return _override or archive_path() or _package_dir()


def installed_archive() -> str:
    return store.path(os.path.join("bin", "agov.pyz"))


def install_self() -> str:
    """Copy the single-file client to ~/.agov/bin so hooks point at a stable
    place, not at a download that may be deleted. A no-op when running from a
    folder or already from the installed copy."""
    global _override
    source = archive_path()
    target = installed_archive()
    if source is None or os.path.realpath(source) == os.path.realpath(target):
        return entry_point()
    os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
    shutil.copyfile(source, f"{target}.tmp")
    os.replace(f"{target}.tmp", target)
    _override = target
    return target


def command_prefix() -> str:
    """What a developer types to run this client from a file or folder, for messages."""
    target = entry_point()
    home = os.path.expanduser("~")
    shown = "~" + target[len(home):] if target.startswith(home + os.sep) else target
    return f"python3 {shown}"


def installed_with_uv() -> bool:
    """True when this client lives in a `uv tool install` environment, which uv can upgrade in place."""
    return os.path.isfile(os.path.join(sys.prefix, "uv-receipt.toml"))


def command_name() -> str:
    """How a developer starts the client: `agov` when it is on PATH, else the full command."""
    return "agov" if installed_with_uv() else command_prefix()


def launch_command():
    """The command, as a list, that starts this client again: for hooks, the
    background service and background syncs. For a uv tool install this is the
    `agov` program inside the tool's own environment, a path that stays the
    same when uv upgrades the client or its Python."""
    if installed_with_uv() and _override is None:
        program = os.path.join(sys.prefix, "bin", "agov")
        if os.path.isfile(program):
            return [program]
    return [sys.executable, entry_point()]
