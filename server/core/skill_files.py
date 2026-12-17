"""Reading skills from folders on disk and checking what goes into one.

A skill is a folder holding SKILL.md and, optionally, supporting text files
that SKILL.md refers to (reference notes, checklists, small scripts).
"""
import re
from pathlib import Path

MAX_FILES = 30
MAX_FILE_CHARS = 200_000
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def parse_frontmatter(text: str) -> dict:
    """Top-level ``key: value`` pairs from a leading ``---`` block. Enough for
    the name and description; nested YAML is ignored."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    found = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return found
        if line[:1] in (" ", "\t", "#", "-") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        found[key.strip()] = value
    return {}  # No closing line: not frontmatter.


def safe_relative_path(path: str) -> bool:
    """True for paths like ``reference.md`` or ``notes/rules.md``: nothing that
    could land outside the skill's own folder."""
    if not path or path.startswith("/") or "\\" in path or path == "SKILL.md":
        return False
    parts = path.split("/")
    return all(_SEGMENT.match(part) and part not in (".", "..") for part in parts)


def valid_name(name: str) -> bool:
    return bool(_NAME.match(name))


def read_skill_folder(folder: Path):
    """Return ``(fields, warnings)`` for one skill folder, or ``(None, warnings)``."""
    warnings = []
    name = folder.name
    main = folder / "SKILL.md"
    if not main.is_file():
        return None, warnings
    if not valid_name(name):
        return None, [f"{name}: folder name is not a valid skill name"]
    try:
        content = main.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return None, [f"{name}: could not read SKILL.md ({error})"]

    files = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path == main or path.name.startswith("."):
            continue
        relative = path.relative_to(folder).as_posix()
        if not safe_relative_path(relative):
            warnings.append(f"{name}: skipped {relative} (unsupported path)")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            warnings.append(f"{name}: skipped {relative} (not a text file)")
            continue
        if len(text) > MAX_FILE_CHARS:
            warnings.append(f"{name}: skipped {relative} (larger than {MAX_FILE_CHARS} characters)")
            continue
        files[relative] = text
    if len(files) > MAX_FILES:
        warnings.append(f"{name}: kept the first {MAX_FILES} supporting files of {len(files)}")
        files = dict(list(files.items())[:MAX_FILES])

    description = parse_frontmatter(content).get("description", "")[:1024]
    return {"name": name, "description": description, "content": content, "files": files}, warnings
