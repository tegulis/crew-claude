from datetime import date

import pytest

from crew_claude import login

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
