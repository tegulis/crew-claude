#!/usr/bin/env python3
"""PreToolUse hook of the jail (SPEC §5.2). It reads the hook input on stdin and denies two things:

- an Edit, Write or NotebookEdit by `crew-lead` outside `~/.crew-claude`, so project changes go through a worker;
- an Agent call that sets `model` or `isolation`, so an agent runs on the model of its tier and in the worktree
  that `crew-lead` made.

A subagent's hook input carries the subagent's own `agent_type`, so the first rule binds the main thread only.
"""

import json
import os
import sys

LEAD = "crew-lead"
MEMORY = os.path.realpath(os.path.expanduser("~/.crew-claude"))


def reason_to_deny(call: dict) -> str | None:
    tool = call.get("tool_name")
    tool_input = call.get("tool_input") or {}

    if tool == "Agent":
        if tool_input.get("model"):
            return "A crew agent runs on the model of its tier. Start it again without `model`."
        if tool_input.get("isolation"):
            return "Crew makes its own worktrees under $CREW_WT_DIR. Start the agent without `isolation`."
        return None

    if call.get("agent_type") == LEAD:
        target = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not target or not inside(MEMORY, os.path.join(call.get("cwd") or os.getcwd(), target)):
            return "crew-lead edits files only under ~/.crew-claude. Give a change to the project to a worker."
    return None


def inside(root: str, path: str) -> bool:
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def main() -> int:
    try:
        reason = reason_to_deny(json.load(sys.stdin))
    except Exception as error:  # A guard that cannot read its input blocks the call.
        print(f"guard.py could not read the hook input: {error}", file=sys.stderr)
        return 2
    if reason:
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        json.dump({"hookSpecificOutput": decision}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
