"""The entry script of a project jail, run against a recording `tokensave` and `crew-login`."""

import stat
import subprocess
from pathlib import Path

import pytest

import crew_claude
from crew_claude import jail

SCRIPT = Path(crew_claude.__file__).parent / "image" / "crew-enter"

FAKE_TOKENSAVE = """#!/bin/sh
echo "$*" >> "$TOKENSAVE_CALLS"
case "$1" in
    sync) printf '%s\\n' "$SYNC_OUTPUT"; exit "$SYNC_STATUS" ;;
    init) exit "$INIT_STATUS" ;;
esac
"""

FAKE_LOGIN = """#!/bin/sh
sleep "${LOGIN_SLEEP:-0}"
echo "crew-login $*" >> "$TOKENSAVE_CALLS"
echo "crew-claude: $LOGIN_ADVICE" >&2
"""
PROGRESS = "crew-claude: Checking the Claude login and updating Tokensave's index of the project."


@pytest.fixture
def enter(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "tokensave"
    fake.write_text(FAKE_TOKENSAVE)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    login = bin_dir / "crew-login"
    login.write_text(FAKE_LOGIN)
    login.chmod(login.stat().st_mode | stat.S_IXUSR)
    calls = tmp_path / "calls"
    config = tmp_path / "config"
    config.mkdir()

    def run(
        *command,
        sync_output="sync done",
        sync_status=0,
        init_status=0,
        path=f"{bin_dir}:/usr/bin:/bin",
        advice="login advice",
        login_sleep="0",
    ):
        env = {
            "PATH": path,
            "CLAUDE_CONFIG_DIR": str(config),
            "TOKENSAVE_CALLS": str(calls),
            "TOKENSAVE_STATE_DIR": str(tmp_path / "state"),
            "SYNC_OUTPUT": sync_output,
            "SYNC_STATUS": str(sync_status),
            "INIT_STATUS": str(init_status),
            "LOGIN_ADVICE": advice,
            "LOGIN_SLEEP": login_sleep,
        }
        result = subprocess.run(["sh", str(SCRIPT), *command], env=env, capture_output=True, text=True)
        made = calls.read_text().splitlines() if calls.exists() else []
        calls.unlink(missing_ok=True)
        return result, made

    login_only = tmp_path / "login-only"
    login_only.mkdir()
    (login_only / "crew-login").symlink_to(login)
    run.login_only = login_only
    run.config = config
    run.rule = config / "rules/crew-preferences.md"
    return run


def test_a_project_with_an_index_is_only_synced_while_the_login_is_checked(enter):
    result, calls = enter("echo", "session")
    assert sorted(calls) == ["crew-login ", "sync"]
    assert result.stdout == "session\n"
    assert result.stderr.splitlines() == [PROGRESS, "crew-claude: login advice"]


def test_the_session_waits_for_the_login_check(enter):
    result, calls = enter("sh", "-c", 'echo session >> "$TOKENSAVE_CALLS"', login_sleep="0.5")
    assert calls == ["sync", "crew-login ", "session"]
    assert result.stderr.splitlines()[-1] == "crew-claude: login advice"


def test_a_project_without_an_index_is_indexed(enter):
    result, calls = enter("true", sync_output="error: no TokenSave index found at '/srv/api'.", sync_status=1)
    assert [call for call in calls if call != "crew-login "] == ["sync", "init --no-git-hook"]
    assert "crew-claude: Tokensave indexes the project." in result.stderr
    assert result.returncode == 0


def test_a_failing_tokensave_does_not_stop_the_session(enter):
    result, _ = enter("sh", "-c", "exit 7", sync_output="no TokenSave index", sync_status=1, init_status=2)
    assert result.returncode == 7


def test_the_session_starts_without_tokensave(enter):
    result, calls = enter("echo", "session", path=f"{enter.login_only}:/usr/bin:/bin")
    assert calls == ["crew-login "] and result.stdout == "session\n"



def test_a_user_scope_rule_imports_the_preferences_of_the_context(enter):
    result, _ = enter("cat", str(enter.rule))
    memory = jail.STATE.replace(jail.JAIL_HOME, "~", 1)
    assert result.stdout.splitlines()[-1] == f"@{memory}/preferences.md"
    assert "rule" not in result.stderr


def test_the_rule_is_written_anew_and_the_users_files_stay(enter):
    (enter.config / "CLAUDE.md").write_text("Mine.\n")
    (enter.config / "rules").mkdir()
    (enter.config / "rules/mine.md").write_text("Mine too.\n")
    enter.rule.write_text("stale")
    enter("true")
    assert "@~/" in enter.rule.read_text()
    assert (enter.config / "CLAUDE.md").read_text() == "Mine.\n"
    assert (enter.config / "rules/mine.md").read_text() == "Mine too.\n"


def test_a_link_in_place_of_the_rule_is_replaced(enter, tmp_path):
    other = tmp_path / "other"
    other.write_text("untouched")
    enter.rule.parent.mkdir()
    enter.rule.symlink_to(other)
    enter("true")
    assert not enter.rule.is_symlink() and "@~/" in enter.rule.read_text()
    assert other.read_text() == "untouched"


def test_a_rule_that_cannot_be_written_does_not_stop_the_session(enter):
    (enter.config / "rules").write_text("a file in the way")
    result, calls = enter("echo", "session")
    assert result.stdout == "session\n" and result.returncode == 0
    assert "preferences.md may not load" in result.stderr
    assert sorted(calls) == ["crew-login ", "sync"]
