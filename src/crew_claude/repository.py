"""The parts of a project's Git data that its jail cannot change (SPEC §3, D18).

Git on the host runs commands that the repository names: hooks, and configuration such as `core.fsmonitor`. The
jail gets read-only the files of `.git` that hold them and that exist, and everything else in `.git` writable,
which crew-claude's worktrees, commits, branches and tags need. SPEC §8 lists what this leaves open.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import CrewError

FILES = ("config", "commondir", "config.worktree")
"""Mounted read-only when they exist. crew-claude creates none of them: a file in `.git` changes how Git and other
tools read the repository."""
DIRECTORIES = ("hooks", "worktrees")
"""Git's own directories, which `prepare` creates when they are missing, so that they can be mounted."""


def mounts(project: Path, crew_worktrees: Path) -> list[tuple[Path, bool]]:
    """The same-path mounts inside the project, as (path, read-only), each parent before what lies in it.

    `.git` is mounted onto itself so that the jail cannot rename it and put another one in its place, and so is
    `.git/worktrees`. A record in `.git/worktrees` whose worktree lies outside `crew_worktrees` is the user's.
    """
    git = project / ".git"
    if git.is_symlink():
        raise CrewError(
            f"{git} is a symbolic link, and crew-claude cannot keep the jail from replacing it. "
            "Replace the link by what it points to."
        )
    if git.is_file():
        return [(git, True)]
    if not git.is_dir():
        return []
    _check(git)

    found = [(git, False)]
    found += [(git / name, True) for name in FILES if (git / name).is_file()]
    found += [(git / "hooks", True), (git / "worktrees", False)]
    found += [(record, True) for record in _user_worktrees(git / "worktrees", crew_worktrees)]
    if (git / "modules").is_dir():
        found.append((git / "modules", True))
    return found


def prepare(project: Path) -> None:
    """Create the directories of `DIRECTORIES` that the repository lacks. They stay, as Git would leave them."""
    git = project / ".git"
    if git.is_symlink() or not git.is_dir():
        return
    _check(git)
    for name in DIRECTORIES:
        if not (git / name).exists():
            (git / name).mkdir()


def _check(git: Path) -> None:
    for name in (*FILES, *DIRECTORIES, "modules"):
        if (git / name).is_symlink():
            raise CrewError(
                f"{git / name} is a symbolic link, and crew-claude cannot keep the jail from replacing it. "
                "Replace the link by what it points to."
            )


def _user_worktrees(records: Path, crew_worktrees: Path) -> list[Path]:
    if not records.is_dir():
        return []
    found = []
    for record in sorted(records.iterdir()):
        if record.is_symlink() or not record.is_dir():
            continue
        try:
            worktree = Path(os.path.normpath((record / "gitdir").read_text().strip()))
        except OSError:
            worktree = None
        if worktree is None or crew_worktrees not in worktree.parents:
            found.append(record)
    return found
