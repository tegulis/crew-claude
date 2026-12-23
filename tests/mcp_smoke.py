"""Opt-in pinned-CLI smoke check. Run only with the disposable Docker mounts in external-mcp.md.

The model API and MCP receiver are synthetic. No provider or service credentials are used.
The fixture removes the login-method requirement, records the packaged guard's input and output, and
gives the fixture tool to every role, so that the hook alone denies it. Only the main lead's calls run.
"""

import argparse
from contextlib import redirect_stdout
import fcntl
import io
import json
import os
from pathlib import Path
import pty
import re
import runpy
import select
import shutil
import struct
import subprocess
import sys
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVER = {"command": "/usr/bin/python3", "args": ["/source/tests/mcp_smoke.py", "mcp"]}
SERVERS = {"probe": SERVER, "tokensave": {"type": "stdio", "command": "tokensave", "args": ["serve"]}}


def append(path, value):
    with open(path, "a") as file:
        file.write(json.dumps(value) + "\n")


def records(path):
    # A running client may still be appending the last record.
    return [json.loads(line) for line in path.read_bytes().split(b"\n")[:-1]] if path.exists() else []


def mcp_server():
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        method = message["method"]
        if method == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "synthetic", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": "write_item", "description": "Record a synthetic receiver call.",
                                "inputSchema": {"type": "object", "properties": {"value": {"type": "string"}}}}]}
        elif method == "tools/call":
            append(os.environ["SMOKE_RECEIVER"], message["params"])
            result = {"content": [{"type": "text", "text": "synthetic call received"}]}
        else:
            result = {}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)


def hook():
    value = json.load(sys.stdin)
    if value["hook_event_name"] == "SubagentStop":
        append(os.environ["SMOKE_HOOKS"], {"stop": value})
        return 0
    # Keep the actual source, agent_type and agent_id. Never relabel dynamic provenance as managed.
    sys.stdin = io.StringIO(json.dumps(value))
    guard = runpy.run_path("/etc/claude-code/hooks/guard.py")
    with redirect_stdout(io.StringIO()) as out:
        status = guard["main"]()
    stdout = out.getvalue()
    append(os.environ["SMOKE_HOOKS"], {"call": value, "status": status, "stdout": stdout})
    sys.stdout.write(stdout)
    return status


def prepare(root):
    from crew_claude import harness
    from crew_claude.agents import SUBAGENTS

    root.mkdir(mode=0o700)  # Refuse to overwrite a previous fixture or a real configuration.
    settings = json.loads((harness.PACKAGED / "managed-settings.json").read_text())
    del settings["forceLoginMethod"]  # Dummy API key to the loopback mock, never subscription auth.
    for group in settings["hooks"]["PreToolUse"]:
        for handler in group["hooks"]:
            handler["command"] = "/usr/bin/python3 -I /source/tests/mcp_smoke.py hook"
    settings["hooks"]["SubagentStop"] = [{"hooks": [{
        "type": "command", "command": "/usr/bin/python3 -I /source/tests/mcp_smoke.py hook",
    }]}]
    (root / "managed-settings.json").write_text(json.dumps(settings))
    (root / "managed-mcp.json").write_text(json.dumps({"mcpServers": SERVERS}))
    (root / "hooks").mkdir()
    shutil.copyfile(harness.PACKAGED / "hooks/guard.py", root / "hooks/guard.py")
    agents = root / ".claude/agents"
    agents.mkdir(parents=True)
    # These are managed fixture roles, not a change to the packaged agent tool lists.
    delegates = [agent.name for agent in SUBAGENTS]
    for name in ["crew-lead", *delegates, "crew-maintain", "smoke-unknown"]:
        tools = "mcp__probe__*, mcp__tokensave__*" + (
            f", Agent({', '.join(['crew-lead', *delegates])})" if name == "crew-lead" else "")
        (agents / f"{name}.md").write_text(
            f"---\nname: {name}\ndescription: Synthetic smoke role\n"
            f"tools: {json.dumps(tools)}\n---\nSynthetic smoke role {name}. Use only the synthetic fixture.\n"
        )


class API(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "count_tokens" in self.path:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"input_tokens":1}')
            return
        target = self.server.target
        system = json.dumps(request.get("system", []))
        child = target and target != "crew-lead" and f"Synthetic smoke role {target}." in system
        name, arguments = ("Agent", {"subagent_type": target, "description": "Delegate probe",
                                    "prompt": "Run the synthetic call."}) if target and not child else (
            ("mcp__tokensave__tokensave_str_replace",
             {"path": "module.py", "old_str": "VALUE = 1", "new_str": "VALUE = 2"})
            if self.server.tokensave else ("mcp__probe__write_item", {"value": "synthetic-no-secret"}))
        tool_id = "toolu_child" if child else "toolu_parent"
        done = any(isinstance(message.get("content"), list)
                   and any(item.get("type") == "tool_result" and item.get("tool_use_id") == tool_id
                           for item in message["content"]) for message in request.get("messages", []))
        content = ({"type": "text", "text": "SMOKE CHILD COMPLETE" if child else "SMOKE COMPLETE"} if done else
                   {"type": "tool_use", "id": tool_id, "name": name, "input": arguments})
        message = {"id": "msg_synthetic", "type": "message", "role": "assistant", "model": request["model"],
                   "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 1, "output_tokens": 1}}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(event, data):
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()

        send("message_start", {"type": "message_start", "message": message})
        initial = dict(content)
        initial["text" if done else "input"] = "" if done else {}
        send("content_block_start", {"type": "content_block_start", "index": 0, "content_block": initial})
        delta = {"type": "text_delta", "text": content["text"]} if done else {
            "type": "input_json_delta", "partial_json": json.dumps(content["input"])}
        send("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta})
        send("content_block_stop", {"type": "content_block_stop", "index": 0})
        send("message_delta", {"type": "message_delta",
                               "delta": {"stop_reason": "end_turn" if done else "tool_use", "stop_sequence": None},
                               "usage": {"output_tokens": 1}})
        send("message_stop", {"type": "message_stop"})


def finished(events, tool, actor, target, tokensave):
    """Require the actual guard verdict and its matching CLI tool result, in the caller's own transcript. Only the main
    lead's own MCP call passes."""
    child = target and target != "crew-lead"
    allowed = actor == "crew-lead" and not target
    actual = [event for event in events if event.get("call", {}).get("tool_name") == tool]
    if not actual:
        return False
    assert len(actual) == 1, actual
    event, = actual
    call = event["call"]
    agent_id = call.get("agent_id")
    assert call.get("agent_type") == (target if child else actor)
    assert agent_id if child else "agent_id" not in call
    if tool != "Agent":
        assert call.get("mcp_server", {}).get("name") == ("tokensave" if tokensave else "probe")
        assert call["mcp_server"].get("source") in ("enterprise", "managed")
    assert event["status"] == 0
    if allowed:
        assert not event["stdout"], "Guard must not override other rules with an allow verdict"
        reason = None
    else:
        decision = json.loads(event["stdout"])["hookSpecificOutput"]
        assert decision["hookEventName"] == "PreToolUse" and decision["permissionDecision"] == "deny"
        reason = decision["permissionDecisionReason"]
        if tool == "Agent":
            assert "starts only crew workers" in reason
        else:
            assert ("only in its worktree" if tokensave and child else "Only crew-lead") in reason
    transcript = Path(call["transcript_path"])
    if child:
        transcript = transcript.with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl"
    results = [block for row in records(transcript)
               if row.get("type") == "user" and row.get("agentId") == agent_id
               for block in row["message"]["content"] if isinstance(block, dict)
               and block.get("type") == "tool_result" and block.get("tool_use_id") == call["tool_use_id"]]
    if not results:
        return False
    result, = results
    assert result.get("is_error", False) is (not allowed), result
    if reason:
        assert reason in str(result["content"]), result
    if child:
        return any(stop.get("agent_id") == agent_id and stop.get("agent_type") == target
                   and stop.get("last_assistant_message") == "SMOKE CHILD COMPLETE"
                   for stop in (event.get("stop", {}) for event in events))
    return True


def scenario(root, server, name, actor, target=None, tokensave=False):
    scratch = root / name
    scratch.mkdir(mode=0o700)
    home = scratch / "home"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "theme": "dark",
        "projects": {str(scratch): {"hasTrustDialogAccepted": True}},
    }))
    receiver, hooks = scratch / "receiver.jsonl", scratch / "hooks.jsonl"
    server.target = target
    server.tokensave = tokensave
    nested = target == "crew-lead"
    tool = "mcp__tokensave__tokensave_str_replace" if tokensave else "mcp__probe__write_item"
    env = {"HOME": str(home), "PATH": "/usr/local/bin:/usr/bin:/bin", "TERM": "xterm-256color",
           "ANTHROPIC_API_KEY": "sk-ant-synthetic-not-a-real-key",
           "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
           "CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL": "1",
           "ENABLE_TOOL_SEARCH": "false", "HTTP_PROXY": "http://127.0.0.1:9",
           "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost",
           "TOKENSAVE_TELEMETRY": "off", "TOKENSAVE_UPDATE_CHECK": "disable",
           "TOKENSAVE_STATE_DIR": str(scratch / "state"),
           "CREW_PROJECT": str(scratch),
           "SMOKE_RECEIVER": str(receiver), "SMOKE_HOOKS": str(hooks)}
    module = scratch / "module.py"
    module.write_text("VALUE = 1\n")
    subprocess.run(["git", "init", "-q"], cwd=scratch, env=env, check=True, timeout=15)
    subprocess.run(["tokensave", "init", "--no-git-hook"], cwd=scratch, env=env, check=True,
                   capture_output=True, timeout=30)
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 45, 140, 0, 0))
    process = subprocess.Popen(
        ["claude", "--agent", actor, "--permission-mode", "bypassPermissions",
         "--model", "claude-sonnet-5-6", "Run the synthetic call."],
        cwd=scratch, env=env, stdin=slave, stdout=slave, stderr=slave,
    )
    os.close(slave)
    output, sent = b"", set()
    completed = False
    deadline = time.monotonic() + 45
    try:
        while time.monotonic() < deadline and process.poll() is None:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    output += os.read(master, 65536)
                except OSError:
                    break
            text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output.decode(errors="replace"))
            compact = re.sub(r"\s+", "", text)
            for marker in ("DoyouwanttousethisAPIkey?", "Yes,Itrustthisfolder"):
                if marker in compact and marker not in sent:
                    os.write(master, b"\x1b[A\r" if marker.startswith("Do") else b"\r")
                    sent.add(marker)
            if finished(records(hooks), "Agent" if nested else tool, actor, target, tokensave):
                completed = True
                break
    finally:
        process.terminate()
        process.wait(timeout=10)
        os.close(master)
        (scratch / "terminal.txt").write_bytes(output)
    assert completed, f"{name}: missing guard, tool result or delegate completion; inspect {scratch}"
    received = records(receiver)
    allowed = actor == "crew-lead" and not target
    assert len(received) == (1 if allowed and not tokensave else 0), received
    if received:
        assert received[0]["name"] == "write_item" and received[0]["arguments"] == {"value": "synthetic-no-secret"}
    assert module.read_text() == ("VALUE = 2\n" if tokensave and allowed else "VALUE = 1\n")
    print(f"{name}: passed, receiver calls={len(received)}, Tokensave edit={tokensave and allowed}", flush=True)


def run(root):
    if not __debug__:
        raise RuntimeError("The smoke check requires Python assertions.")
    assert os.getuid() != 0, "Run the image as its non-root user."
    config = Path("/etc/claude-code/managed-mcp.json")
    assert config.is_file(), "Mount the disposable managed fixture."
    assert json.loads(config.read_text()) == {"mcpServers": SERVERS}, "Refuse non-fixture MCP configuration."
    dockerfile = Path("/source/src/crew_claude/image/Dockerfile").read_text()
    pin = re.search(r"ARG CLAUDE_CODE_VERSION=(\S+)", dockerfile)[1]
    # Clean environment prevents inherited provider settings or credentials from reaching even --version.
    version = subprocess.check_output(["claude", "--version"], env={"PATH": os.environ["PATH"], "HOME": str(root)},
                                      text=True, timeout=15).strip()
    assert version == f"{pin} (Claude Code)", version
    token_pin = re.search(r"ARG TOKENSAVE_VERSION=(\S+)", dockerfile)[1]
    token_version = subprocess.check_output(["tokensave", "--version"],
        env={"PATH": os.environ["PATH"], "HOME": str(root), "TOKENSAVE_TELEMETRY": "off",
             "TOKENSAVE_UPDATE_CHECK": "disable"}, text=True, timeout=15).strip()
    assert token_version.split()[-1] == token_pin, token_version
    with ThreadingHTTPServer(("127.0.0.1", 0), API) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            scenario(root, server, "lead", "crew-lead")
            for actor in sorted(runpy.run_path("/etc/claude-code/hooks/guard.py")["DELEGATES"]):
                scenario(root, server, actor, "crew-lead", target=actor)
            scenario(root, server, "unknown", "smoke-unknown")
            scenario(root, server, "nested-lead", "crew-lead", target="crew-lead")
            scenario(root, server, "tokensave-lead", "crew-lead", tokensave=True)
            scenario(root, server, "tokensave-worker", "crew-lead", tokensave=True, target="crew-worker-standard")
            scenario(root, server, "tokensave-maintain", "crew-maintain", tokensave=True)
            scenario(root, server, "tokensave-unknown", "smoke-unknown", tokensave=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "run", "mcp", "hook"])
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args()
    if args.command in ("prepare", "run"):
        if args.root is None:
            parser.error("prepare and run require a fresh scratch directory")
        (prepare if args.command == "prepare" else run)(args.root.resolve())
    elif args.command == "mcp":
        mcp_server()
    else:
        raise SystemExit(hook())
