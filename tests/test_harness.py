import json

import pytest

from crew_claude import harness
from crew_claude.paths import Home


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)


def test_packaged_harness_is_complete():
    files = harness.packaged_files()
    expected = {
        "AGENTS.md",
        "CLAUDE.md",
        "managed-settings.json",
        "hooks/guard.py",
        "skills/crew-runs/SKILL.md",
        "skills/crew-notes/SKILL.md",
        *(f"prompts/{role}.md" for role in ("lead", "maintain", "worker", "reviewer", "judge")),
    }
    assert expected <= set(files)


def test_managed_settings_hold_the_boundaries():
    settings = json.loads(harness.packaged_files()["managed-settings.json"])
    assert settings["forceLoginMethod"] == "claudeai"
    assert settings["permissions"]["defaultMode"] == "bypassPermissions"
    assert set(settings["permissions"]["deny"]) == {
        "Agent(general-purpose)",
        "Agent(Explore)",
        "Agent(Plan)",
        "Agent(fork)",
        "EnterWorktree",
        *(
            f"mcp__tokensave__tokensave_{tool}"
            for tool in (
                "str_replace",
                "multi_str_replace",
                "create_file",
                "delete_symbol",
                "insert_at",
                "insert_at_symbol",
                "rename",
                "replace_lines",
                "replace_symbol",
                "ast_grep_rewrite",
                "diagnostics",
                "run_affected_tests",
                "record_decision",
                "record_code_area",
                "session_start",
                "session_end",
                "vuln_reachability",
            )
        ),
    }
    assert settings["allowManagedPermissionRulesOnly"] is True
    assert settings["allowManagedHooksOnly"] is True
    assert settings["strictPluginOnlyCustomization"] == ["agents", "hooks", "skills"]


def test_judge_prompt_names_no_agent_and_no_model():
    prompt = harness.packaged_files()["prompts/judge.md"].decode().lower()
    for word in ("crew-worker", "crew-reviewer", "haiku", "sonnet", "opus", "fable", "claude-"):
        assert word not in prompt


def test_install_writes_the_harness_and_its_stamp(home):
    assert harness.install(home) is True
    files = harness.packaged_files()
    for name, content in files.items():
        assert (home.shared / name).read_bytes() == content
    assert (home.shared / harness.STAMP).read_text() == harness.stamp_of(files)


def test_install_keeps_a_copy_with_the_current_stamp(home):
    harness.install(home)
    edited = home.shared / "prompts/lead.md"
    edited.write_text("edited in a maintain session")
    assert harness.install(home) is False
    assert edited.read_text() == "edited in a maintain session"


def test_install_replaces_the_whole_copy_when_the_stamp_differs(home):
    harness.install(home)
    (home.shared / "prompts/lead.md").write_text("edited")
    (home.shared / "prompts/extra.md").write_text("added")
    (home.shared / harness.STAMP).write_text("0.0.1 0000\n")
    assert harness.install(home) is True
    assert (home.shared / "prompts/lead.md").read_bytes() == harness.packaged_files()["prompts/lead.md"]
    assert not (home.shared / "prompts/extra.md").exists()


def test_stamp_changes_with_content_and_with_names():
    base = harness.stamp_of({"a": b"1", "b": b"2"})
    assert harness.stamp_of({"a": b"1", "b": b"3"}) != base
    assert harness.stamp_of({"a": b"1", "c": b"2"}) != base
    assert harness.stamp_of({"b": b"2", "a": b"1"}) == base
