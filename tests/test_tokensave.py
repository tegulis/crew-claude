"""The denied Tokensave tools (SPEC §5.2) against the pinned Tokensave itself, asked over MCP on a scratch
repository. Skipped where that version is not installed."""

import json
import os
import re
import shutil
import subprocess

import pytest

from crew_claude import harness, image

PREFIX = "mcp__tokensave__"
PINNED = re.search(r"TOKENSAVE_VERSION=(\S+)", (image.CONTEXT / "Dockerfile").read_text())[1]


def installed() -> str:
    if not shutil.which("tokensave"):
        return ""
    return subprocess.run(["tokensave", "--version"], capture_output=True, text=True).stdout.split()[-1]


pytestmark = pytest.mark.skipif(installed() != PINNED, reason=f"needs tokensave {PINNED}")


@pytest.fixture
def server(tmp_path):
    """`tools()` lists the server's tools by name, and `call(tool, arguments)` runs one."""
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
    subprocess.run(["tokensave", "init", "--no-git-hook"], cwd=project, env=env, check=True, capture_output=True)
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

    started = Server()
    client = {"name": "test", "version": "1"}
    started.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client})
    started.send({"method": "notifications/initialized"})
    yield started
    process.kill()
    process.wait()


def writers(tools):
    return {name for name, tool in tools.items() if not tool.get("annotations", {}).get("readOnlyHint")}


def test_every_tool_that_is_not_read_only_is_denied(server):
    deny = json.loads(harness.packaged_files()["managed-settings.json"])["permissions"]["deny"]
    denied = {rule.removeprefix(PREFIX) for rule in deny if rule.startswith(PREFIX)}
    core = server.tools()
    server.call("tokensave_more", {"area": "all"})
    # Once all are listed, `tokensave_more` leaves the list.
    every = core | server.tools()
    assert len(every) > len(core)
    # The agents reach the read-only tools through `tokensave_more`.
    assert "tokensave_more" in core and "tokensave_more" not in denied
    assert denied == writers(every)
