"""The denied and the guarded Tokensave tools (SPEC §5.2) and the variables that keep Tokensave local (SPEC §4),
against the pinned Tokensave itself on a scratch repository. Skipped where that version is not installed."""

import json
import os
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from crew_claude import contexts, harness, image, jail
from crew_claude.agents import TOKENSAVE_CHECKOUT_EDITS, TOKENSAVE_EDITS
from crew_claude.paths import Home
from crew_claude.render import render

PREFIX = "mcp__tokensave__"
PINNED = re.search(r"TOKENSAVE_VERSION=(\S+)", (image.CONTEXT / "Dockerfile").read_text())[1]


def installed() -> str:
    if not shutil.which("tokensave"):
        return ""
    return subprocess.run(["tokensave", "--version"], capture_output=True, text=True).stdout.split()[-1]


pytestmark = pytest.mark.skipif(installed() != PINNED, reason=f"needs tokensave {PINNED}")


@pytest.fixture
def scratch(tmp_path):
    """A repository with one module, and an environment for Tokensave whose requests reach no other machine."""
    bin_dir, home, project = (tmp_path / name for name in ("bin", "home", "project"))
    for directory in (bin_dir, home, project):
        directory.mkdir()
    # Tokensave lists its ast-grep tool only where it finds ast-grep.
    for name in ("ast-grep", "sg"):
        (bin_dir / name).write_text("#!/bin/sh\necho 'ast-grep 0.39.0'\n")
        (bin_dir / name).chmod(0o755)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(home),
        "TOKENSAVE_STATE_DIR": str(tmp_path / "state"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        # Nothing leaves the machine.
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "HTTP_PROXY": "http://127.0.0.1:9",
    }
    (project / "module.py").write_text("def f():\n    return 1\n")
    subprocess.run(["git", "init", "-q"], cwd=project, env=env, check=True)
    return env, project


def tokensave(env, project, *args):
    subprocess.run(["tokensave", *args], cwd=project, env=env, check=True, capture_output=True)


@contextmanager
def serving(env, project):
    """An MCP session with `tokensave serve`: `tools()` lists its tools by name, and `call(tool, arguments)` runs
    one."""
    process = subprocess.Popen(
        ["tokensave", "serve"], cwd=project, env=env, text=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )

    class Server:
        requests = 0

        def send(self, message):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            process.stdin.flush()

        def request(self, method, params):
            self.requests += 1
            self.send({"id": self.requests, "method": method, "params": params})
            while line := process.stdout.readline():
                reply = json.loads(line)
                if reply.get("id") == self.requests:
                    return reply["result"]
            raise AssertionError(f"tokensave closed its output during {method}")

        def tools(self):
            return {tool["name"]: tool for tool in self.request("tools/list", {})["tools"]}

        def call(self, tool, arguments):
            return self.request("tools/call", {"name": tool, "arguments": arguments})

    try:
        started = Server()
        client = {"name": "test", "version": "1"}
        started.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client})
        started.send({"method": "notifications/initialized"})
        yield started
        # The end of the input ends the session, with whatever it still sends.
        process.stdin.close()
        process.wait(timeout=30)
    finally:
        process.kill()
        process.wait()


@pytest.fixture
def server(scratch):
    tokensave(*scratch, "init", "--no-git-hook")
    with serving(*scratch) as started:
        yield started


@pytest.fixture
def proxy():
    """A proxy on this machine that records the host of each request and refuses it. Yields its URL and the hosts."""
    hosts = set()

    class Refuse(BaseHTTPRequestHandler):
        def do_CONNECT(self):
            hosts.add(self.path)
            self.send_error(502)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Refuse) as listening:
        thread = threading.Thread(target=listening.serve_forever)
        thread.start()
        yield f"http://127.0.0.1:{listening.server_port}", hosts
        listening.shutdown()
        thread.join()


@pytest.mark.parametrize(
    "in_a_jail, contacted",
    [(False, {"api.github.com:443", "tokensave-counter.enzinol.workers.dev:443"}), (True, set())],
    ids=["without", "in a jail"],
)
def test_the_variables_of_a_jail_keep_tokensave_local(scratch, proxy, tmp_path, in_a_jail, contacted):
    """What a session runs: the entry script's `init` and `sync`, `status`, and the MCP server. The run without
    the variables shows that the proxy sees what they stop."""
    env, project = scratch
    url, hosts = proxy
    env |= {"HTTPS_PROXY": url, "HTTP_PROXY": url}
    if in_a_jail:
        built = jail.maintain_jail(Home(tmp_path), "default", "image", jail.Host(cpus=1, memory=1), ("bash",))
        env |= {name: value for name, value in built.env.items() if name.startswith("TOKENSAVE_")}
    for command in (("init", "--no-git-hook"), ("sync",), ("status",)):
        tokensave(env, project, *command)
    with serving(env, project) as session:
        session.call("tokensave_status", {})
        session.call("tokensave_context", {"task": "f"})
    assert hosts == contacted


def writers(tools):
    return {name for name, tool in tools.items() if not tool.get("annotations", {}).get("readOnlyHint")}


def test_every_tool_that_is_not_read_only_is_denied_or_guarded(server):
    deny = json.loads(harness.packaged_files()["managed-settings.json"])["permissions"]["deny"]
    denied = {rule.removeprefix(PREFIX) for rule in deny if rule.startswith(PREFIX)}
    guarded = {tool.removeprefix(PREFIX) for tool in TOKENSAVE_EDITS + TOKENSAVE_CHECKOUT_EDITS}
    core = server.tools()
    server.call("tokensave_more", {"area": "all"})
    # Once all are listed, `tokensave_more` leaves the list.
    every = core | server.tools()
    assert len(every) > len(core)
    # The agents reach the read-only tools through `tokensave_more`.
    assert "tokensave_more" in core and "tokensave_more" not in denied
    assert not denied & guarded
    assert denied | guarded == writers(every)
    # The guard hook places a worker's edit by `path` and `project_root`.
    for tool in TOKENSAVE_EDITS:
        assert {"path", "project_root"} <= set(every[tool.removeprefix(PREFIX)]["inputSchema"]["properties"])


@pytest.fixture
def worktree(scratch):
    """The scratch repository with a commit, and a worktree of it whose module has two more lines."""
    env, project = scratch
    env = env | {name: "t" for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")}
    env |= {name: "t@example.com" for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")}
    for args in (("add", "."), ("commit", "-q", "-m", "first"), ("worktree", "add", "-q", "../worktree")):
        subprocess.run(["git", *args], cwd=project, env=env, check=True)
    worktree = project.parent / "worktree"
    (worktree / "module.py").write_text("# moved\n# down\ndef f():\n    return 1\n")
    return worktree


def test_a_relative_path_edits_the_checkout_unless_project_root_names_another(server, scratch, worktree):
    """What the guard hook relies on for a worker's edits."""
    _, project = scratch
    edit = {"path": "module.py", "old_str": "return 1", "new_str": "return 2"}
    server.call("tokensave_str_replace", edit | {"project_root": str(worktree)})
    assert "return 2" in (worktree / "module.py").read_text()
    assert "return 1" in (project / "module.py").read_text()
    server.call("tokensave_str_replace", edit)
    assert "return 2" in (project / "module.py").read_text()


def test_create_file_writes_into_the_checkout_whatever_worktree_it_names(server, scratch, worktree):
    """Why a worker has no `create_file`."""
    _, project = scratch
    server.call("tokensave_create_file", {"path": "new.py", "content": "x = 1\n", "project_root": str(worktree)})
    assert (project / "new.py").is_file()
    assert not (worktree / "new.py").exists()


def test_a_symbol_edit_in_a_worktree_takes_its_lines_from_the_checkout(server, worktree):
    """Why a worker has no symbol edit: in a worktree that moved the symbol, the edit lands on other lines."""
    server.call("tokensave_replace_symbol", {"symbol": "f", "new_source": "def f():\n    return 3\n",
                                             "project_root": str(worktree)})
    # The checkout's index puts `f` on lines 1 and 2, which hold the two comments in the worktree.
    assert (worktree / "module.py").read_text() == "def f():\n    return 3\ndef f():\n    return 1\n"
