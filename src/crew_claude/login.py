"""The login check before a start (SPEC §4). It warns and never blocks."""

from __future__ import annotations

import re
import subprocess
from datetime import date

from . import jail
from .paths import Home

WARN_DAYS = 7
TIMEOUT = 60


def status(home: Home, context: str, image: str, host: jail.Host) -> str | None:
    """Run `claude auth status --text` in a short-lived jail. Returns what the user should know, if anything."""
    check = jail.account_jail(home, context, image, host, ("claude", "auth", "status", "--text"), name=None)
    try:
        result = subprocess.run(
            check.argv(interactive=False), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return f"The login of the context '{context}' could not be checked within {TIMEOUT} seconds."
    return advice(context, result.returncode, result.stdout, date.today())


def advice(context: str, returncode: int, text: str, today: date) -> str | None:
    renew = f"`crew-claude --login --context {context}`"
    if returncode != 0:
        return f"The context '{context}' has no Claude login. Run {renew}, or run /login in the session."

    line = next((line.strip() for line in text.splitlines() if line.strip().startswith("Sign-in")), None)
    if line is None:
        return None
    # The line gives a range, and the login may end on its first day.
    days = [date.fromisoformat(day) for day in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", line) if _is_date(day)]
    ends_soon = bool(days) and (min(days) - today).days < WARN_DAYS
    if ends_soon or "any day now" in line or "may have ended" in line:
        return f"The Claude login of the context '{context}' ends soon ({line}). Renew it with {renew}."
    return None


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True
