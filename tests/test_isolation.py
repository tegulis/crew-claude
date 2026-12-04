"""The suite writes to no repository that its environment names. A Git hook and `git rebase --exec` set `GIT_DIR`, so
a run started there would otherwise commit into, and reconfigure, the repository it was started from."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
INNER = ("tests/test_repository.py", "tests/test_cli.py")
"""The modules that run Git."""


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_inherited_git_variables_reach_no_test(tmp_path):
    # Everything the variables name lies under `tmp_path`, so a run without the protection harms nothing else.
    clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    clean |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    named = tmp_path / "named"
    subprocess.run(["git", "init", "-q", str(named)], env=clean, check=True)
    for file in ("config-file", "global-config", "system-config"):
        (named / file).write_text("[core]\n\tbare = true\n")
    before = snapshot(named)

    inherited = clean | {
        "GIT_DIR": str(named / ".git"),
        "GIT_WORK_TREE": str(named),
        "GIT_COMMON_DIR": str(named / ".git"),
        "GIT_INDEX_FILE": str(named / "index"),
        "GIT_OBJECT_DIRECTORY": str(named / ".git" / "objects"),
        "GIT_CONFIG": str(named / "config-file"),
        "GIT_CONFIG_NOSYSTEM": "0",
        "GIT_CONFIG_SYSTEM": str(named / "system-config"),
        "GIT_CONFIG_GLOBAL": str(named / "global-config"),
        "GIT_CONFIG_PARAMETERS": "'core.bare'='true'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.bare",
        "GIT_CONFIG_VALUE_0": "true",
    }
    inner = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={tmp_path / 'inner'}", *INNER]
    run = subprocess.run(inner, cwd=ROOT, env=inherited, capture_output=True, text=True)

    assert snapshot(named) == before
    assert run.returncode == 0, run.stdout[-3000:]
