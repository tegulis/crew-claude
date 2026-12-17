"""The login check `crew-login` of the image: its reading of `claude auth status --text`, and the script run
against a recording `claude`."""

import importlib.machinery
import importlib.util
import stat
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import crew_claude

SCRIPT = Path(crew_claude.__file__).parent / "image" / "crew-login"
_loader = importlib.machinery.SourceFileLoader("crew_login", str(SCRIPT))
login = importlib.util.module_from_spec(importlib.util.spec_from_loader("crew_login", _loader))
_loader.exec_module(login)

TODAY = date(2026, 12, 3)
RANGE = "Sign-in ends: between {} and {} ({}T17:04:11.000Z)"


RENEW = "Log in with `crew-claude --login /srv/api` or with /login in the session."


def advice(text, returncode=0):
    return login.advice("the project /srv/api", RENEW, returncode, text, TODAY)


def test_no_login_names_the_subject_and_how_to_log_in():
    assert advice("Not logged in", returncode=1) == f"There is no Claude login for the project /srv/api. {RENEW}"


def test_a_login_that_lasts_is_quiet():
    assert advice("Logged in\n" + RANGE.format("2026-12-10", "2026-12-13", "2026-12-13")) is None


def test_a_login_whose_first_end_date_is_under_seven_days_away_warns():
    message = advice("Logged in\n  " + RANGE.format("2026-12-09", "2026-12-12", "2026-12-12"))
    assert "ends soon" in message and "between 2026-12-09 and 2026-12-12" in message
    assert message.startswith("The Claude login for the project /srv/api") and message.endswith(RENEW)


@pytest.mark.parametrize("line", ["Sign-in ends: any day now", "Sign-in may have ended (2026-11-30T00:00:00.000Z)"])
def test_a_login_at_its_end_warns(line):
    assert "ends soon" in advice(line)


def test_output_without_the_line_is_quiet():
    assert advice("Logged in with an API key") is None


def test_a_line_without_a_readable_date_is_quiet():
    assert advice("Sign-in ends: between 2026-13-45 and later") is None


FAKE_CLAUDE = """#!/bin/sh
echo "$*" >> "$CLAUDE_CALLS"
[ -n "$AUTH_SLEEP" ] && sleep "$AUTH_SLEEP"
printf '%s\\n' "$AUTH_TEXT"
exit "$AUTH_STATUS"
"""


@pytest.fixture
def check(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    calls = tmp_path / "calls"

    def run(*command, text="Logged in", status=0, extra=None):
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "CLAUDE_CALLS": str(calls),
            "AUTH_TEXT": text,
            "AUTH_STATUS": str(status),
            "CREW_LOGIN_SUBJECT": "the project /srv/api",
            "CREW_LOGIN_RENEW": RENEW,
            **(extra or {}),
        }
        # The interpreter of the tests, which may be newer than the host's `/usr/bin/python3`.
        result = subprocess.run([sys.executable, str(SCRIPT), *command], env=env, capture_output=True, text=True)
        return result, calls.read_text().splitlines() if calls.exists() else []

    return run


def test_the_script_asks_claude_and_warns_on_stderr(check):
    result, calls = check(text="Not logged in", status=1)
    assert calls == ["auth status --text"]
    assert result.stderr == f"crew-claude: There is no Claude login for the project /srv/api. {RENEW}\n"
    assert result.returncode == 0 and result.stdout == ""


def test_a_lasting_login_prints_nothing(check):
    result, _ = check(text=RANGE.format("2099-01-01", "2099-01-04", "2099-01-04"))
    assert result.stderr == "" and result.returncode == 0


def test_with_a_command_the_script_says_what_it_does_and_runs_it(check):
    result, _ = check("sh", "-c", "echo session; exit 4", text="Sign-in ends: any day now")
    lines = result.stderr.splitlines()
    assert lines[0] == "crew-claude: Checking the Claude login."
    assert "ends soon" in lines[1]
    assert result.stdout == "session\n" and result.returncode == 4


def test_a_check_that_hangs_gives_up(check, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("CLAUDE_CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("AUTH_SLEEP", "5")
    monkeypatch.setenv("AUTH_STATUS", "0")
    monkeypatch.setattr(login, "TIMEOUT", 0.2)
    assert login.check("the project /srv/api", RENEW) == (
        "The Claude login for the project /srv/api could not be checked within 0.2 seconds."
    )


def test_without_claude_the_check_warns_and_the_command_runs(check, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result, calls = check(sys.executable, "-c", "print('session')", extra={"PATH": str(empty)})
    assert calls == []
    assert "could not be checked" in result.stderr
    assert result.stdout == "session\n" and result.returncode == 0
