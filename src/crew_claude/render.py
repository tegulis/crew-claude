"""Render `build/<context>/etc/`, the directory a jail mounts at `/etc/claude-code`, or its `--no-fable` variant
(SPEC §4).

Running jails have the directory mounted, so a render replaces files one by one and never the directory.
"""

from __future__ import annotations

import json
import os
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
    settings = merge(settings, context.settings)
    if context.no_fable:
        # On top of the context's settings, so that they cannot lift it. A subagent whose model is denied, such as
        # one resumed from a session that had Fable, runs on `CLAUDE_CODE_SUBAGENT_MODEL`. An agent file's model
        # ranks above the variable.
        opus = contexts.opus(context)
        settings = merge(settings, {"deniedModels": ["fable"], "env": {"CLAUDE_CODE_SUBAGENT_MODEL": opus}})
        if contexts.is_fable(str(settings["model"])):
            settings["model"] = opus
    files["managed-settings.json"] = (json.dumps(settings, indent=2) + "\n").encode()

    rules = _read(shared / RULES).strip()
    files["CLAUDE.md"] = _read(shared / "CLAUDE.md").replace("{{rules}}", rules).encode()

    for agent in AGENTS:
        prompt = _read(shared / "prompts" / f"{agent.role}.md").replace("{{models}}", _model_table(context))
        if context.no_fable and agent == LEAD:
            prompt = f"{prompt.strip()}\n\n{_read(shared / 'prompts' / 'no-fable.md')}"
        files[f".claude/agents/{agent.name}.md"] = agent.render(context, prompt).encode()

    for source, target in (("hooks", "hooks"), ("skills", ".claude/skills")):
        for path in sorted((shared / source).rglob("*")):
            if path.is_file():
                files[f"{target}/{path.relative_to(shared / source).as_posix()}"] = path.read_bytes()

    _sync(home.etc(context.name, context.no_fable), files)


def render_all(home: Home) -> dict[str, CrewError]:
    """Render every context, and again for `--no-fable` where a session has used that. Returns the contexts that
    could not be rendered, with the reason."""
    failed = {}
    for name in contexts.names(home):
        try:
            context = contexts.load(home, name)
            render(home, context)
            if home.etc(name, no_fable=True).is_dir():
                render(home, contexts.without_fable(context))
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
