"""Render `build/<context>/etc/`, the directory a jail mounts at `/etc/claude-code` (SPEC §4).

Running jails have the directory mounted, so a render replaces files one by one and never the directory.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import CrewError, contexts
from .agents import AGENTS, LEAD
from .contexts import Context
from .harness import RULES
from .paths import Home


def render(home: Home, context: Context) -> None:
    shared = home.shared
    files: dict[str, bytes] = {}

    settings = json.loads(_read(shared / "managed-settings.json"))
    # A repository's settings may name another model. The managed value ranks above it.
    settings["model"] = LEAD.frontmatter(context)["model"]
    files["managed-settings.json"] = (json.dumps(merge(settings, context.settings), indent=2) + "\n").encode()

    rules = _read(shared / RULES).strip()
    files["CLAUDE.md"] = _read(shared / "CLAUDE.md").replace("{{rules}}", rules).encode()

    for agent in AGENTS:
        prompt = _read(shared / "prompts" / f"{agent.role}.md").replace("{{models}}", _model_table(context))
        prompt = _insert_checklists(prompt, shared / "prompts" / "checklists")
        files[f".claude/agents/{agent.name}.md"] = agent.render(context, prompt).encode()

    for source, target in (("hooks", "hooks"), ("skills", ".claude/skills")):
        for path in sorted((shared / source).rglob("*")):
            if path.is_file():
                files[f"{target}/{path.relative_to(shared / source).as_posix()}"] = path.read_bytes()

    _sync(home.etc(context.name), files)


def render_all(home: Home) -> dict[str, CrewError]:
    """Render every context. Returns the contexts that could not be rendered, with the reason."""
    failed = {}
    for name in contexts.names(home):
        try:
            render(home, contexts.load(home, name))
        except CrewError as error:
            failed[name] = error
    return failed


def merge(base: dict, extra: dict) -> dict:
    """`extra` on top of `base`: objects merge key by key, lists are joined without duplicates, other values replace."""
    merged = dict(base)
    for key, value in extra.items():
        old = merged.get(key)
        if isinstance(old, dict) and isinstance(value, dict):
            merged[key] = merge(old, value)
        elif isinstance(old, list) and isinstance(value, list):
            merged[key] = old + [item for item in value if item not in old]
        else:
            merged[key] = value
    return merged


def _model_table(context: Context) -> str:
    rows = [f"| {tier} | `{context.models[tier]}` |" for tier in contexts.TIERS if tier in context.models]
    return "\n".join(["| Tier | Model |", "|---|---|", *rows])


def _insert_checklists(prompt: str, directory: Path) -> str:
    """Replace each line `{{checklist:<name>}}` with `<directory>/<name>.md`, indented as the line is.

    A worker checks its work by the questions its reviewer asks, and each list is written once (SPEC §5.2).
    """

    def insert(match: re.Match) -> str:
        indent, name = match.groups()
        lines = _read(directory / f"{name}.md").strip().splitlines()
        return "\n".join(indent + line if line else line for line in lines)

    return re.sub(r"^( *)\{\{checklist:([a-z-]+)\}\}$", insert, prompt, flags=re.MULTILINE)


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError as error:
        raise CrewError(f"The harness file {path} cannot be read: {error.strerror}.") from error


def _sync(root: Path, files: dict[str, bytes]) -> None:
    """Make `root` hold exactly `files`. A file whose content is unchanged is left alone."""
    for name, content in files.items():
        target = root / name
        if target.is_file() and target.read_bytes() == content:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        partial.write_bytes(content)
        os.replace(partial, target)

    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif path.relative_to(root).as_posix() not in files:
            path.unlink()
