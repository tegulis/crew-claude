"""The entry script of a project jail, run against a recording `tokensave`."""

import stat
import subprocess
from pathlib import Path

import pytest

import crew_claude

SCRIPT = Path(crew_claude.__file__).parent / "image" / "crew-enter"

FAKE_TOKENSAVE = """#!/bin/sh
echo "$*" >> "$TOKENSAVE_CALLS"
case "$1" in
    sync) printf '%s\\n' "$SYNC_OUTPUT"; exit "$SYNC_STATUS" ;;
    init) exit "$INIT_STATUS" ;;
esac
"""


@pytest.fixture
def enter(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "tokensave"
    fake.write_text(FAKE_TOKENSAVE)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    calls = tmp_path / "calls"

    def run(*command, sync_output="sync done", sync_status=0, init_status=0, path=f"{bin_dir}:/usr/bin:/bin"):
        env = {
            "PATH": path,
            "TOKENSAVE_CALLS": str(calls),
            "TOKENSAVE_STATE_DIR": str(tmp_path / "state"),
            "SYNC_OUTPUT": sync_output,
            "SYNC_STATUS": str(sync_status),
            "INIT_STATUS": str(init_status),
        }
        result = subprocess.run(["sh", str(SCRIPT), *command], env=env, capture_output=True, text=True)
        made = calls.read_text().splitlines() if calls.exists() else []
        calls.unlink(missing_ok=True)
        return result, made

    return run


def test_a_project_with_an_index_is_only_synced(enter):
    result, calls = enter("echo", "session")
    assert calls == ["sync"]
    assert result.stdout == "session\n" and result.stderr == ""


def test_a_project_without_an_index_is_indexed(enter):
    result, calls = enter("true", sync_output="error: no TokenSave index found at '/srv/api'.", sync_status=1)
    assert calls == ["sync", "init --no-git-hook"]
    assert "Tokensave indexes the project." in result.stderr
    assert result.returncode == 0


def test_a_failing_tokensave_does_not_stop_the_session(enter):
    result, _ = enter("sh", "-c", "exit 7", sync_output="no TokenSave index", sync_status=1, init_status=2)
    assert result.returncode == 7


def test_the_session_starts_without_tokensave(enter):
    result, calls = enter("echo", "session", path="/usr/bin:/bin")
    assert calls == [] and result.stdout == "session\n"

