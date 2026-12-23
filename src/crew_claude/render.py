"""Render `build/<context>/etc/`, the directory a jail mounts at `/etc/claude-code` (SPEC §4).

Running jails have the directory mounted, so a render replaces files one by one and never the directory.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from . import CrewError, contexts, harness, mcp
from .agents import AGENTS, LEAD, TOKENSAVE_SERVER
from .contexts import Context
from .harness import RULES
from .paths import Home


def render(home: Home, context: Context) -> None:
    shared = home.shared
    files: dict[str, bytes] = {}
    if shared.is_symlink() or any(path.is_symlink() for path in shared.rglob("*")):
        raise CrewError(f"{shared} holds a link. Remove {shared}/.stamp to reinstall the harness.")

    settings = json.loads(_read(shared / "managed-settings.json"))
    servers = mcp.load(home, context.name)
    baseline = json.loads((harness.PACKAGED / "managed-settings.json").read_bytes())
    mcp.check_settings(settings, context.settings, baseline, external=bool(servers))
    guard = (harness.PACKAGED / "hooks/guard.py").read_bytes()
    if (shared / "hooks/guard.py").read_bytes() != guard:
        raise CrewError(f"{shared}/hooks/guard.py differs from the package's. Remove {shared}/.stamp to restore it.")
    # A repository's settings may name another model. The managed value ranks above it.
    settings["model"] = LEAD.frontmatter(context)["model"]
    settings = merge(settings, context.settings)
    settings.setdefault("env", {})[mcp.CODE_MODE] = "0"
    permissions = settings.setdefault("permissions", {})
    permissions["deny"] = list(dict.fromkeys(
        baseline["permissions"]["deny"] + permissions.get("deny", [])
    ))
    files["managed-settings.json"] = (json.dumps(settings, indent=2) + "\n").encode()
    # The login and maintain jails have no MCP server. A project jail mounts its own file over this one.
    files["managed-mcp.json"] = (json.dumps({"mcpServers": {}}, indent=2) + "\n").encode()
    project_mcp = (json.dumps({"mcpServers": TOKENSAVE_SERVER | servers}, indent=2) + "\n").encode()

    rules = _read(shared / RULES).strip()
    files["CLAUDE.md"] = _read(shared / "CLAUDE.md").replace("{{rules}}", rules).encode()

    for agent in AGENTS:
        prompt = _read(shared / "prompts" / f"{agent.role}.md").replace("{{models}}", _model_table(context))
        prompt = _insert_checklists(prompt, shared / "prompts" / "checklists")
        files[f".claude/agents/{agent.name}.md"] = agent.render(context, prompt, servers).encode()

    for source, target in (("hooks", "hooks"), ("skills", ".claude/skills")):
        for path in sorted((shared / source).rglob("*")):
            if path.is_file():
                files[f"{target}/{path.relative_to(shared / source).as_posix()}"] = path.read_bytes()

    files["hooks/guard.py"] = guard
    files["external-mcp.md"] = (harness.PACKAGED / "external-mcp.md").read_bytes()
    root = home.etc(context.name)
    for directory in (root.parent.parent, root.parent, root):
        _directory(directory)
    # Another launch can render this context at the same time, and its `_sync` would remove our temporary files.
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _sync(root, files)
        _install(home.project_mcp(context.name), project_mcp)
    finally:
        os.close(fd)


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


def _directory(path: Path) -> None:
    if path.resolve() != path:
        raise CrewError(f"{path} is a link. Remove it and start again.")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_uid != os.getuid():
        raise CrewError(f"{path} is not yours. Remove it and start again.")
    if path.stat().st_mode & 0o077:
        path.chmod(0o700)


def _install(target: Path, content: bytes) -> None:
    """Write `content` to `target` as a file that only you can read, through a new temporary file, unless it holds
    `content` already. An existing file is never opened for writing, so a link in its place leads nowhere."""
    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    if (info and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600 and target.read_bytes() == content):
        return
    fd, partial = tempfile.mkstemp(dir=target.parent, prefix=".render-")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content)
        os.replace(partial, target)
    finally:
        Path(partial).unlink(missing_ok=True)


def _sync(root: Path, files: dict[str, bytes]) -> None:
    """Make `root` hold exactly `files`."""
    # Running jails have the directory mounted: the guard comes first, then the settings and servers it checks.
    order = {"hooks/guard.py": 0, "managed-settings.json": 2, "managed-mcp.json": 3}
    for name in sorted(files, key=lambda name: (order.get(name, 2), name)):
        content = files[name]
        target = root / name
        _directory(target.parent)
        _install(target, content)

    for path in sorted(root.rglob("*"), reverse=True):
        if not path.is_symlink() and path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif path.relative_to(root).as_posix() not in files:
            path.unlink()
