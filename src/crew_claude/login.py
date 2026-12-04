"""The login check before a start (SPEC §4). It warns and never blocks."""

from __future__ import annotations

import re
import subprocess
from datetime import date

from . import jail
from .paths import Home

WARN_DAYS = 7
TIMEOUT = 60


def status(
    home: Home, context: str, name: str, image: str, host: jail.Host, subject: str, renew: str, no_fable: bool = False
) -> str | None:
    """Run `claude auth status --text` in a short-lived jail with the config directory of the project `name` (its
    slug) or of `MAINTAIN_CONFIG`. Returns what the user should know, if anything."""
    command = ("claude", "auth", "status", "--text")
    check = jail.account_jail(home, context, name, image, host, command, None, no_fable)
    try:
        result = subprocess.run(
            check.argv(interactive=False), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return f"The Claude login for {subject} could not be checked within {TIMEOUT} seconds."
    return advice(subject, renew, result.returncode, result.stdout, date.today())


def advice(subject: str, renew: str, returncode: int, text: str, today: date) -> str | None:
    """`subject` names what is logged in, and `renew` tells the user how to log it in."""
    if returncode != 0:
        return f"There is no Claude login for {subject}. {renew}"

    line = next((line.strip() for line in text.splitlines() if line.strip().startswith("Sign-in")), None)
    if line is None:
        return None
    # The line gives a range, and the login may end on its first day.
    days = [date.fromisoformat(day) for day in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", line) if _is_date(day)]
    ends_soon = bool(days) and (min(days) - today).days < WARN_DAYS
    if ends_soon or "any day now" in line or "may have ended" in line:
        return f"The Claude login for {subject} ends soon ({line}). {renew}"
    return None


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True
