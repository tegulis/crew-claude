"""The PreToolUse hook, run the way Claude Code runs it: JSON on stdin, a decision on stdout."""

import json
import subprocess
import sys

import pytest

from crew_claude import harness

GUARD = harness.PACKAGED / "hooks/guard.py"


@pytest.fixture
def run(tmp_path):
    home = tmp_path / "home"
    (home / ".crew-claude/notes").mkdir(parents=True)

    def run(call) -> str | None:
        """The reason of a denial, or None when the call may proceed."""
        stdin = call if isinstance(call, str) else json.dumps(call)
        result = subprocess.run(
            [sys.executable, str(GUARD)], input=stdin, capture_output=True, text=True, env={"HOME": str(home)}
        )
        if result.returncode == 2:
            return result.stderr
        assert result.returncode == 0, result.stderr
        if not result.stdout:
            return None
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        assert decision["hookEventName"] == "PreToolUse"
        assert decision["permissionDecision"] == "deny"
        return decision["permissionDecisionReason"]

    run.home = home
    return run


def edit(run, agent, path, tool="Edit", cwd="/srv/code/api"):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return run({"tool_name": tool, "tool_input": {key: path}, "agent_type": agent, "cwd": cwd})


@pytest.mark.parametrize("tool", ["Edit", "Write", "NotebookEdit"])
def test_lead_may_not_edit_the_project(run, tool):
    assert "only under ~/.crew-claude" in edit(run, "crew-lead", "/srv/code/api/main.py", tool)


def test_lead_may_edit_its_memory(run):
    assert edit(run, "crew-lead", str(run.home / ".crew-claude/preferences.md")) is None
    assert edit(run, "crew-lead", str(run.home / ".crew-claude/notes/2026-12-03-db.md"), "Write") is None


def test_lead_cannot_leave_its_memory_through_dots_or_links(run):
    memory = run.home / ".crew-claude"
    assert edit(run, "crew-lead", str(memory / "../.bashrc")) is not None
    (memory / "out").symlink_to("/srv")
    assert edit(run, "crew-lead", str(memory / "out/code/api/main.py")) is not None


def test_a_sibling_directory_with_the_same_prefix_is_outside(run):
    assert edit(run, "crew-lead", str(run.home / ".crew-claude-other/file")) is not None


def test_relative_paths_resolve_against_the_working_directory(run):
    assert edit(run, "crew-lead", "main.py") is not None
    assert edit(run, "crew-lead", "notes/a.md", cwd=str(run.home / ".crew-claude")) is None


def test_lead_edit_without_a_path_is_denied(run):
    assert run({"tool_name": "Edit", "tool_input": {}, "agent_type": "crew-lead"}) is not None


@pytest.mark.parametrize("agent", ["crew-worker-standard", "crew-maintain", None])
def test_other_agents_edit_freely(run, agent):
    assert edit(run, agent, "/srv/code/api/main.py") is None


def test_agent_calls_keep_the_tier_model_and_crew_worktrees(run):
    call = {"tool_name": "Agent", "agent_type": "crew-lead", "tool_input": {"subagent_type": "crew-worker-fast"}}
    assert run(call) is None
    call["tool_input"]["model"] = "opus"
    assert "model of its tier" in run(call)
    call["tool_input"] = {"subagent_type": "crew-worker-standard", "isolation": "worktree"}
    assert "isolation" in run(call)


def test_unreadable_input_blocks_the_call(run):
    assert "could not read the hook input" in run("not json")
