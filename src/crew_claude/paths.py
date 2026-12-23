"""The state directory on the host and the slug of a project (SPEC §3 and §4)."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ENV_HOME = "CREW_CLAUDE_HOME"
MAINTAIN_CONFIG = "maintain"
"""The config directory of the maintain session. A slug always ends in a digest, so no project takes this name."""


@dataclass(frozen=True)
class Home:
    """The directory that holds all crew-claude state, `~/.crew-claude` unless `CREW_CLAUDE_HOME` names another."""

    root: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Home:
        override = env.get(ENV_HOME)
        root = Path(override).expanduser() if override else Path.home() / ".crew-claude"
        return cls(root.resolve())

    @property
    def contexts(self) -> Path:
        return self.root / "contexts"

    def context_file(self, context: str) -> Path:
        return self.contexts / f"{context}.json"

    def project_file(self, slug: str) -> Path:
        """The file that stores the context a project is bound to."""
        return self.root / "projects" / slug

    @property
    def shared(self) -> Path:
        """The installed copy of the harness."""
        return self.root / "shared"

    def etc(self, context: str) -> Path:
        """The rendered directory that a jail mounts at `/etc/claude-code`."""
        return self.root / "build" / context / "etc"

    def project_mcp(self, context: str) -> Path:
        """The `managed-mcp.json` of the context's project jails, mounted over the one in `etc()`. A file mount keeps
        the file that the jail started with, so Claude Code and the guard hook read the same servers."""
        return self.etc(context).parent / "managed-mcp.json"

    def config(self, context: str, name: str) -> Path:
        """The Claude Code config directory of a project (`name` is its slug) or of the maintain session
        (`MAINTAIN_CONFIG`) in a context. It holds the login, `.claude.json` and the session history."""
        return self.root / "config" / context / name

    @property
    def memory_root(self) -> Path:
        return self.root / "memory"

    def memory(self, context: str) -> Path:
        return self.memory_root / context

    def jail_home(self, slug: str) -> Path:
        return self.root / "homes" / slug

    def worktrees(self, slug: str) -> Path:
        return self.root / "wt" / slug

    @property
    def cache(self) -> Path:
        """The caches that every project jail shares."""
        return self.root / "cache"


def slug_for(project: Path) -> str:
    """`<dir name>-<first 8 hex digits of the SHA-256 of the path>`, safe as part of a container name."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "-", project.name) or "root"
    digest = hashlib.sha256(str(project).encode()).hexdigest()[:8]
    return f"{name}-{digest}"
