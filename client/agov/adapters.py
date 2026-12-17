"""Translate each agent's hook payload into one common shape, and our decision
back into the agent's answer format.

Only Claude Code is supported so far. Codex and Cursor use the same idea with
different field names; add a module-level adapter class for each.
"""
import json

from . import rules as R

PROMPT = "prompt"
TOOL = "tool"


class ClaudeCode:
    name = "claude-code"
    prompt_event = "UserPromptSubmit"
    tool_event = "PreToolUse"

    _WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

    def parse(self, payload):
        """Return a dict describing the event, or None if it is not one we handle."""
        event = payload.get("hook_event_name")
        base = {
            "agent": self.name,
            "session_id": str(payload.get("session_id") or ""),
            "cwd": str(payload.get("cwd") or ""),
        }
        if event == self.prompt_event:
            return dict(base, kind=PROMPT, prompt=str(payload.get("prompt") or ""))
        if event != self.tool_event:
            return None

        name = str(payload.get("tool_name") or "")
        tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        tool, target = name, ""
        if name == "Bash":
            tool, target = R.SHELL, str(tool_input.get("command") or "")
        elif name == "Read":
            tool, target = R.FILE_READ, str(tool_input.get("file_path") or "")
        elif name in self._WRITE_TOOLS:
            tool = R.FILE_WRITE
            target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        elif name in ("Grep", "Glob"):
            tool, target = R.FILE_READ, str(tool_input.get("path") or base["cwd"])
        elif name == "WebFetch":
            tool, target = R.WEB_FETCH, str(tool_input.get("url") or "")
        elif name.startswith("mcp__"):
            server, _, mcp_tool = name[5:].partition("__")
            tool, target = R.MCP, f"{server}/{mcp_tool}"
        return dict(base, kind=TOOL, tool=tool, target=target)

    def respond(self, decision, reason):
        """What to print for a tool call. Empty string means "no opinion": the
        agent's own permission flow carries on, so an allow rule never skips a
        prompt the developer would otherwise have seen."""
        if decision not in ("deny", "ask"):
            return ""
        return json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": self.tool_event,
                    "permissionDecision": decision,
                    "permissionDecisionReason": reason,
                }
            }
        )

    def hook_config(self, command):
        """The entries to merge into the agent's settings file."""
        entry = {"type": "command", "command": command, "timeout": 10}
        return {
            self.prompt_event: [{"hooks": [entry]}],
            self.tool_event: [{"matcher": "*", "hooks": [entry]}],
        }


ADAPTERS = {ClaudeCode.name: ClaudeCode()}
