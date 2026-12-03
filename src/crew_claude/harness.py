"""The harness: the prompts, settings, hooks and skills that the package owns (SPEC §4).

The launcher installs a copy to `shared/` and renders every context from that copy. The copy carries a stamp, and
a copy whose stamp differs from the package's is replaced whole.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import __version__
from .paths import Home

PACKAGED = Path(__file__).parent / "harness"
RULES = "AGENTS.md"
STAMP = ".stamp"


def packaged_files() -> dict[str, bytes]:
    """The harness files by relative path, with the rules for AI agents among them."""
    files = {
        path.relative_to(PACKAGED).as_posix(): path.read_bytes()
        for path in sorted(PACKAGED.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    if RULES not in files:
        # A wheel carries a copy of the rules. A source checkout has them in the repository root only.
        files[RULES] = (PACKAGED.parents[2] / RULES).read_bytes()
    return files


def stamp_of(files: dict[str, bytes]) -> str:
    """The Crew version and a digest of the packaged files."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return f"{__version__} {digest.hexdigest()}\n"


def install(home: Home) -> bool:
    """Bring `shared/` up to the package's harness. Returns whether the copy was replaced."""
    files = packaged_files()
    stamp = stamp_of(files)
    stamp_file = home.shared / STAMP
    if stamp_file.is_file() and stamp_file.read_text() == stamp:
        return False

    # The directory itself stays, because a `--maintain` jail may have it mounted.
    home.shared.mkdir(parents=True, exist_ok=True)
    for path in sorted(home.shared.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
    for name, content in files.items():
        target = home.shared / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    stamp_file.write_text(stamp)
    return True
