"""Context files and the binding of a project to a context (SPEC §3 and §5).

A context is one Claude account, one context file and one memory directory. It exists when
`contexts/<name>.json` exists.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import CrewError
from .paths import Home

TIERS = ("fast", "standard", "frontier", "top")
ROLES = ("lead", "maintain", "worker", "reviewer", "judge")
EFFORTS = ("low", "medium", "high", "xhigh", "max")

DEFAULT_EFFORT = {"lead": "medium", "maintain": "medium", "worker": "medium", "reviewer": "high", "judge": "high"}

# Full model IDs, so that a tier keeps its model when an alias moves.
DEFAULT_CONTEXT = {
    "models": {
        "fast": "claude-haiku-5-5",
        "standard": "claude-sonnet-5-5",
        "frontier": "claude-opus-5-5",
        "top": "claude-fable-5-2",
    },
    "effort": DEFAULT_EFFORT,
    "settings": {},
}

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")


@dataclass(frozen=True)
class Context:
    name: str
    models: dict[str, str]
    """Model ID per tier. A tier may be missing; rendering fails when an agent needs it."""
    effort: dict[str, str]
    """Effort per role, with the defaults filled in."""
    settings: dict
    """Merged on top of the harness's managed settings."""


def names(home: Home) -> list[str]:
    return sorted(p.stem for p in home.contexts.glob("*.json") if _NAME.fullmatch(p.stem))


def ensure_default(home: Home) -> None:
    """Write the `default` context the package ships, unless a context exists already."""
    if names(home):
        return
    home.contexts.mkdir(parents=True, exist_ok=True)
    home.context_file("default").write_text(json.dumps(DEFAULT_CONTEXT, indent=2) + "\n")


def load(home: Home, name: str) -> Context:
    path = home.context_file(name)
    if not _NAME.fullmatch(name) or not path.is_file():
        known = ", ".join(names(home)) or "none"
        raise CrewError(f"No context '{name}' ({path} is missing). Contexts: {known}.")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise CrewError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise CrewError(f"{path} must hold a JSON object.")

    models = _section(data, "models", path)
    effort = _section(data, "effort", path)
    settings = _section(data, "settings", path)
    _check(models, TIERS, None, "models", path)
    _check(effort, ROLES, EFFORTS, "effort", path)
    return Context(name, models, {**DEFAULT_EFFORT, **effort}, settings)


def _section(data: dict, key: str, path) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise CrewError(f"{path}: '{key}' must be an object.")
    return value


def _check(section: dict, keys: tuple[str, ...], values: tuple[str, ...] | None, label: str, path) -> None:
    for key, value in section.items():
        if key not in keys:
            raise CrewError(f"{path}: unknown key '{key}' in '{label}'. Known: {', '.join(keys)}.")
        if not isinstance(value, str) or not value or (values and value not in values):
            allowed = f" Allowed: {', '.join(values)}." if values else ""
            raise CrewError(f"{path}: '{label}.{key}' has the invalid value {value!r}.{allowed}")


def bound(home: Home, slug: str) -> str | None:
    """The context a project is bound to, or None before its first launch."""
    file = home.project_file(slug)
    return file.read_text().strip() or None if file.is_file() else None


def bind(home: Home, slug: str, context: str) -> None:
    file = home.project_file(slug)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(context + "\n")
