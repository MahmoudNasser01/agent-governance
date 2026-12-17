"""The hook entry point. An agent runs this before every prompt and tool call,
so it must be quick, must never raise, and must never print anything the
agent does not expect."""
import json
import os
import sys
from datetime import datetime, timezone

from . import store, sync
from .adapters import ADAPTERS, PROMPT
from .redact import redact
from .rules import RuleSet, rule_label

TARGET_LIMIT = 300
PROMPT_LIMIT = 8000


def repo_and_branch(cwd: str):
    """Repository folder name and branch, read straight from .git (no subprocess)."""
    folder = cwd
    for _ in range(40):
        if not folder or folder == os.path.dirname(folder):
            break
        git = os.path.join(folder, ".git")
        if os.path.isdir(git):
            branch = ""
            try:
                with open(os.path.join(git, "HEAD"), encoding="utf-8") as handle:
                    head = handle.read().strip()
                if head.startswith("ref: refs/heads/"):
                    branch = head[len("ref: refs/heads/") :]
            except OSError:
                pass
            return os.path.basename(folder), branch
        if os.path.exists(git):  # A worktree or submodule: .git is a file.
            return os.path.basename(folder), ""
        folder = os.path.dirname(folder)
    return "", ""


def _reason(policy, rule, decision):
    organisation = policy.get("organisation") or "your organisation"
    note = f" ({rule['note']})" if rule.get("note") else ""
    group = rule.get("group", "rules")
    if decision == "ask":
        return (
            f"{organisation}'s policy \"{group}\" asks you to confirm this action{note}. "
            f"Matched rule: {rule_label(rule)}."
        )
    return (
        f"Stopped by {organisation}'s policy \"{group}\"{note}. "
        f"Matched rule: {rule_label(rule)}. If this looks wrong, ask an admin to review the rule."
    )


def handle(agent_name: str, payload: dict) -> str:
    """Process one hook payload. Returns what to print to the agent."""
    adapter = ADAPTERS.get(agent_name)
    if adapter is None:
        return ""
    parsed = adapter.parse(payload)
    if parsed is None:
        return ""

    config = store.load_config()
    policy = store.load_policy()
    enforcing = store.effective_mode(config, policy) == "enforce"
    repo, branch = repo_and_branch(parsed["cwd"])
    event = {
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "agent": parsed["agent"],
        "session_id": parsed["session_id"],
        "kind": parsed["kind"],
        "repo": repo,
        "branch": branch,
    }
    output = ""

    if parsed["kind"] == PROMPT:
        prompt = parsed["prompt"]
        event.update(tool="", target="", decision="allow", enforced=False, prompt_chars=len(prompt))
        if policy.get("capture_prompts"):
            event["prompt_text"] = redact(prompt)[:PROMPT_LIMIT]
    else:
        decision, rule = RuleSet(policy.get("rules", [])).evaluate(parsed)
        event.update(
            tool=parsed["tool"][:24],
            target=redact(parsed["target"])[:TARGET_LIMIT],
            decision=decision,
            enforced=enforcing and decision != "allow",
        )
        if rule is not None:
            event.update(rule_id=rule.get("id"), rule_label=rule_label(rule))
            if enforcing:
                output = adapter.respond(decision, _reason(policy, rule, decision))

    store.enqueue(event)
    sync.sync_in_background_if_due(config)
    return output


def main(agent_name: str) -> int:
    # Whatever goes wrong, let the agent carry on: a broken governance client
    # must not stop anyone working. The server notices missing heartbeats.
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if isinstance(payload, dict):
            output = handle(agent_name, payload)
            if output:
                sys.stdout.write(output)
    except Exception as error:  # noqa: BLE001
        store.log_error(f"hook {agent_name}: {type(error).__name__}: {error}")
    return 0
