"""Rule matching. Runs on the developer machine on every tool call, so it has
no dependencies and does no I/O.

A rule is ``{"id", "tool", "pattern", "decision", "group", "note"}``.
An action is ``{"tool", "target", "cwd"}`` as produced by an agent adapter.

When several rules match, the strictest decision wins: deny, then ask, then allow.
"""
import os
import re
import shlex

RANK = {"allow": 0, "ask": 1, "deny": 2}

SHELL = "Shell"
FILE_READ = "FileRead"
FILE_WRITE = "FileWrite"
MCP = "MCP"
WEB_FETCH = "WebFetch"

_SPLIT = re.compile(r"\s*(?:&&|\|\||;|\||\n)\s*")
_ENV_PREFIX = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+")
_WRAPPERS = re.compile(r"^(?:sudo(?:\s+-\S+)*|nohup|time|command|exec)\s+")
_SHELL_C = re.compile(r"^(?:ba|z|da)?sh\s+(?:-\S+\s+)*-c\s+(.+)$", re.S)


def _loose_glob(pattern: str, flags=0):
    """``*`` matches anything, ``?`` one character. Used for commands and URLs."""
    parts = []
    for char in pattern:
        if char == "*":
            parts.append(".*")
        elif char == "?":
            parts.append(".")
        else:
            parts.append(re.escape(char))
    return re.compile("".join(parts), flags | re.S)


def _path_glob(pattern: str, home: str):
    """``**`` crosses folders, ``*`` and ``?`` stay inside one path segment."""
    if pattern == "~" or pattern.startswith("~/"):
        pattern = home + pattern[1:]
    elif not pattern.startswith("/") and not pattern.startswith("**"):
        pattern = "**/" + pattern
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    # macOS file systems ignore case by default, so path rules do too.
    return re.compile("".join(out), re.I)


def normalise_path(path: str, cwd: str, home: str) -> str:
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    if not os.path.isabs(path):
        path = os.path.join(cwd or "/", path)
    return os.path.normpath(path)


def _unwrap(segment: str) -> str:
    """Drop ``VAR=x``, ``sudo`` and similar prefixes so the real command is first."""
    previous = None
    while previous != segment:
        previous = segment
        segment = _ENV_PREFIX.sub("", segment)
        segment = _WRAPPERS.sub("", segment)
    return segment


def command_candidates(command: str):
    """The strings a Shell pattern is tried against: the whole command, each
    chained part, and the inside of ``sh -c '...'``."""
    whole = " ".join(command.split())
    seen, ordered = set(), []

    def add(text):
        text = text.strip()
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)

    def expand(text, depth=0):
        add(text)
        for part in _SPLIT.split(text):
            part = _unwrap(part.strip())
            add(part)
            inner = _SHELL_C.match(part)
            if inner and depth < 3:
                body = inner.group(1).strip()
                if len(body) >= 2 and body[0] == body[-1] and body[0] in "'\"":
                    body = body[1:-1]
                expand(body, depth + 1)

    expand(whole)
    return ordered


def command_paths(command: str, cwd: str, home: str):
    """Arguments in a command that look like file paths."""
    paths = []
    for part in _SPLIT.split(command):
        try:
            tokens = shlex.split(part)
        except ValueError:
            tokens = part.split()
        for token in tokens[1:]:
            if token.startswith("-") or "://" in token:
                continue
            if "/" in token or token.startswith((".", "~")):
                paths.append(normalise_path(token, cwd, home))
    return paths


class RuleSet:
    def __init__(self, rules, home=None):
        self.home = home or os.path.expanduser("~")
        self._compiled = []
        for rule in rules:
            tool = rule.get("tool")
            pattern = rule.get("pattern", "")
            if rule.get("decision") not in RANK or not pattern:
                continue
            try:
                if tool in (FILE_READ, FILE_WRITE):
                    regex = _path_glob(pattern, self.home)
                elif tool == SHELL:
                    regex = _loose_glob(pattern)
                elif tool in (WEB_FETCH, MCP):
                    regex = _loose_glob(pattern, re.I)
                else:
                    continue
            except re.error:
                continue
            self._compiled.append((tool, regex, rule))

    def __len__(self):
        return len(self._compiled)

    def _matches(self, tool, values):
        for rule_tool, regex, rule in self._compiled:
            if rule_tool != tool:
                continue
            if any(regex.fullmatch(value) for value in values):
                yield rule

    def evaluate(self, action):
        """Return ``(decision, rule)``. ``rule`` is None when nothing matched."""
        tool = action.get("tool")
        target = action.get("target") or ""
        cwd = action.get("cwd") or ""
        matched = []

        if tool == SHELL:
            matched.extend(self._matches(SHELL, command_candidates(target)))
            # A command that names a protected file is treated as a read of it.
            paths = command_paths(target, cwd, self.home)
            if paths:
                matched.extend(r for r in self._matches(FILE_READ, paths) if r["decision"] != "allow")
        elif tool in (FILE_READ, FILE_WRITE):
            matched.extend(self._matches(tool, [normalise_path(target, cwd, self.home)]))
        elif tool in (WEB_FETCH, MCP):
            matched.extend(self._matches(tool, [target]))

        if not matched:
            return "allow", None
        strictest = max(matched, key=lambda r: RANK[r["decision"]])
        return strictest["decision"], strictest


def rule_label(rule) -> str:
    return f"{rule['tool']}({rule['pattern']})"
