"""A `docker` command for the tests. It records each call and answers the queries the launcher makes."""

import json
import os
import stat
import sys

import pytest

# Git takes its repository, index, work tree and configuration from `GIT_*` variables, which a hook or
# `git rebase --exec` sets. No test inherits one: it would write into the repository named there. They go when pytest
# loads this file, before any test module runs a command.
for name in [name for name in os.environ if name.startswith("GIT_")]:
    del os.environ[name]

FAKE_DOCKER = r'''#!{python}
import json, os, sys

state_file = os.environ["FAKE_DOCKER_STATE"]
state = json.load(open(state_file))
argv = sys.argv[1:]
state["calls"].append(argv)
json.dump(state, open(state_file, "w"))

if argv[:2] == ["image", "inspect"]:
    if state["image_user"] is None:
        sys.exit(1)
    print(state["image_user"])
elif argv[:2] == ["container", "inspect"]:
    running = state["containers"].get(argv[-1])
    if running is None:
        sys.exit(1)
    print("true" if running else "false")
elif argv[:2] == ["context", "show"]:
    print(state["context"])
elif argv[0] == "build":
    # The builder the user selected keeps its result in a cache. The daemon's own builder stores the image.
    builder = os.environ.get("BUILDX_BUILDER", state["selected_builder"])
    if state["build_status"] == 0 and builder == state["context"]:
        state["image_user"] = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("crew-claude.user="))
        json.dump(state, open(state_file, "w"))
    sys.exit(state["build_status"])
elif argv[0] == "run" and argv[-3:] == ["auth", "status", "--text"]:
    print(state["auth_text"])
    sys.exit(state["auth_status"])
elif argv[0] == "run":
    sys.exit(state["run_status"])
'''


class Docker:
    def __init__(self, state_file):
        self._file = state_file
        self.set(
            calls=[],
            image_user=f"{os.getuid()}:{os.getgid()}",
            containers={},
            build_status=0,
            context="default",
            selected_builder="default",
            auth_text="Logged in with a Claude account\nSign-in ends: between 2099-01-01 and 2099-01-04 (2099-01-04T00:00:00.000Z)",
            auth_status=0,
            run_status=0,
        )

    def set(self, **changes):
        state = json.loads(self._file.read_text()) if self._file.exists() else {}
        self._file.write_text(json.dumps(state | changes))

    @property
    def calls(self) -> list[list[str]]:
        return json.loads(self._file.read_text())["calls"]

    def runs(self) -> list[list[str]]:
        return [call for call in self.calls if call[0] == "run"]

    def sessions(self) -> list[list[str]]:
        """The `docker run` calls other than the login check."""
        return [call for call in self.runs() if call[-3:] != ["auth", "status", "--text"]]


@pytest.fixture
def docker(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    script = bin_dir / "docker"
    script.write_text(FAKE_DOCKER.replace("{python}", sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    state_file = tmp_path / "fake-docker.json"
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state_file))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return Docker(state_file)
