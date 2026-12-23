"""The external MCP servers of a context, the files rendered from them and the guard hook's verdicts on MCP calls
(SPEC §5.3). No server runs here."""

import json
import os
import re
import subprocess
import sys
import stat
from pathlib import Path

import pytest

from crew_claude import CrewError, contexts, harness, jail, mcp
from crew_claude.agents import AGENTS, SUBAGENTS, TOKENSAVE_CHECKOUT_EDITS, TOKENSAVE_EDITS
from crew_claude.paths import Home
from crew_claude.render import render

guard = harness.guard()


@pytest.fixture(autouse=True)
def no_jail_variables(monkeypatch):
    for name in [name for name in os.environ if name.startswith("CREW_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def home(tmp_path):
    home = Home(tmp_path)
    harness.install(home)
    contexts.ensure_default(home)
    return home


def install_servers(home, servers=None):
    path = home.root / "mcp/default.json"
    path.parent.mkdir(exist_ok=True, mode=0o700)
    path.touch(mode=0o600)
    path.write_text(json.dumps({"mcpServers": servers if servers is not None else {
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp"},
        "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/"},
    }}))
    return path


def frontmatter(home, name):
    text = (home.etc("default") / f".claude/agents/{name}.md").read_text().split("---", 2)[1]
    return {key: json.loads(value) for key, value in (line.split(": ", 1) for line in text.strip().splitlines())}


@pytest.fixture
def policy(home, monkeypatch):
    """A project jail of the context with Linear and GitHub installed, as the guard hook sees it."""
    install_servers(home)
    render(home, contexts.load(home, "default"))
    monkeypatch.setattr(guard, "MCP_CONFIG", str(home.project_mcp("default")))
    monkeypatch.setattr(guard, "project_repositories", lambda: {"acme/repo", "acme/other"})
    monkeypatch.setattr(guard, "MODES_DIR", str(home.root / "modes"))
    project = home.root / "project"
    project.mkdir()
    monkeypatch.setenv("CREW_PROJECT", str(project))
    monkeypatch.setenv("CREW_WT_DIR", str(home.root / "wt"))
    return home.project_mcp("default")


def call(tool="mcp__linear__list_issues", actor="crew-lead", arguments=None, **extra):
    """A hook input as Claude Code 2.1.357 sends it for a server of `managed-mcp.json`."""
    provenance = {"name": tool.split("__")[1], "source": "enterprise"} if tool.startswith("mcp__") else None
    return {"tool_name": tool, "agent_type": actor, "tool_input": arguments or {},
            "permission_mode": "bypassPermissions", "mcp_server": provenance, **extra}


def modes(home, value, repo="acme/repo", **extra):
    path = home.root / f"modes/{repo}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"modes": value, **extra}))


def test_installed_servers_reach_the_lead_and_no_other_role(home, policy):
    settings = json.loads((home.etc("default") / "managed-settings.json").read_text())
    servers = json.loads(policy.read_text())["mcpServers"]
    assert servers["linear"] == {"type": "http", "url": "https://mcp.linear.app/mcp"}
    assert list(servers) == ["tokensave", "linear", "github"]
    assert "allowedMcpServers" not in settings
    assert settings["allowManagedMcpServersOnly"] is True
    assert settings["disableClaudeAiConnectors"] is True
    assert settings["allowAllClaudeAiMcps"] is False
    assert settings["env"][mcp.CODE_MODE] == "0"
    edits = {*TOKENSAVE_EDITS, *TOKENSAVE_CHECKOUT_EDITS}
    assert not edits & set(settings["permissions"]["deny"])
    for agent in AGENTS:
        front = frontmatter(home, agent.name)
        if agent.role == "lead":
            assert front["tools"].split(", ")[-4:] == ["ToolSearch", "mcp__tokensave__*", "mcp__linear__*",
                                                       "mcp__github__*"]
            assert "disallowedTools" not in front
            continue
        denied = set(front["disallowedTools"].split(", "))
        assert {"mcp__linear__*", "mcp__github__*"} <= denied
        assert "mcp__tokensave__*" not in denied
        assert denied & edits == (set(TOKENSAVE_CHECKOUT_EDITS) if agent.role == "worker" else edits)


def test_host_smoke_fixture_uses_packaged_guard_and_only_synthetic_external_transport(tmp_path):
    import runpy

    smoke = runpy.run_path(str(Path(__file__).with_name("mcp_smoke.py")))
    root = tmp_path / "managed"
    smoke["prepare"](root)
    assert (root / "hooks/guard.py").read_bytes() == (harness.PACKAGED / "hooks/guard.py").read_bytes()
    settings = json.loads((root / "managed-settings.json").read_text())
    assert "forceLoginMethod" not in settings
    assert settings["permissions"]["defaultMode"] == "bypassPermissions"
    packaged = json.loads((harness.PACKAGED / "managed-settings.json").read_text())
    assert settings["permissions"]["deny"] == packaged["permissions"]["deny"]
    assert json.loads((root / "managed-mcp.json").read_text())["mcpServers"] == smoke["SERVERS"]


def test_smoke_requires_the_delegates_denial_result_and_completed_response(tmp_path):
    import runpy

    smoke = runpy.run_path(str(Path(__file__).with_name("mcp_smoke.py")))
    transcript = tmp_path / "session.jsonl"
    actor, tool, tool_id = "crew-worker-standard", "mcp__probe__write_item", "child-tool"
    reason = guard.EXTERNAL
    call = {"agent_type": actor, "agent_id": "child", "tool_name": tool, "tool_use_id": tool_id,
            "mcp_server": {"name": "probe", "source": "enterprise"}, "transcript_path": str(transcript)}
    verdict = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
    event = {"call": call, "status": 0, "stdout": json.dumps({"hookSpecificOutput": verdict})}
    events = [event]

    def finished():
        return smoke["finished"](events, tool, "crew-lead", actor, False)

    result = {"type": "user", "message": {"content": [{
        "type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": reason,
    }]}}
    smoke["append"](transcript, result)  # Parent result alone cannot complete a delegate check.
    assert not finished()
    child = transcript.with_suffix("") / "subagents/agent-child.jsonl"
    child.parent.mkdir(parents=True)
    smoke["append"](child, result | {"agentId": "child"})
    assert not finished()
    stop = {"agent_id": "child", "agent_type": actor, "last_assistant_message": "SMOKE CHILD COMPLETE"}
    events.append({"stop": stop | {"agent_id": "other"}})
    assert not finished()
    events.append({"stop": stop})
    assert finished()
    for bad in [event | {"status": 2}, event | {"stdout": ""}, event | {"stdout": json.dumps({
        "hookSpecificOutput": verdict | {"permissionDecision": "ask"},
    })}, event | {"stdout": json.dumps({"hookSpecificOutput": verdict | {"permissionDecisionReason": "other"}})}]:
        events[0] = bad
        with pytest.raises((AssertionError, ValueError)):
            finished()


def matches(matcher, tool):
    """Claude Code reads a matcher of letters, digits, `_` and `|` as a list of names, and any other one as a regular
    expression that may match anywhere in the tool's name."""
    if re.fullmatch(r"[A-Za-z0-9_|]+", matcher):
        return tool in matcher.split("|")
    return bool(re.search(matcher, tool))


def test_hooks_cover_mcp_resource_and_monitor_command_paths(home, policy):
    settings = json.loads((home.etc("default") / "managed-settings.json").read_text())
    groups = settings["hooks"]["PreToolUse"]
    for tool in ("Bash", "Agent", "mcp__linear__save_issue", "mcp__tokensave__tokensave_str_replace",
                 "ReadMcpResourceTool", "ListMcpResourcesTool", "REPL"):
        matching = [group for group in groups if matches(group["matcher"], tool)]
        assert len(matching) == 1, tool
        assert all(hook["onFailure"] == "block" for hook in matching[0]["hooks"])
        assert all(hook["command"].startswith("/usr/bin/python3 -I ") for hook in matching[0]["hooks"])
    for tool in ("ToolSearch", "TodoWrite", "Read"):
        assert not any(matches(group["matcher"], tool) for group in groups), tool
    # The built-in tools keep a matcher of their own, which Claude Code reads as a list of names.
    assert any(group["matcher"] == "Edit|Write|NotebookEdit|Agent|Bash" for group in groups)


@pytest.mark.parametrize("name", ["tokensave", ""])
def test_invalid_or_reserved_server_names_are_rejected(home, name):
    install_servers(home, {name: {"type": "http", "url": "https://example.com/mcp"}})
    with pytest.raises(CrewError, match="names a server"):
        render(home, contexts.load(home, "default"))
    assert not home.etc("default").exists()


@pytest.mark.parametrize("entry", [
    {"type": "stdio", "command": "operator-server", "args": ["serve"], "env": {"MODE": "read"}},
    {"command": "operator-server", "args": []},
    {"type": "sse", "url": "https://example.com:8443/events?mode=read", "headers": {"X-Mode": "read"}},
    {"type": "ws", "url": "wss://example.com/socket"},
    {"type": "http", "url": "http://localhost:9000/mcp"},
    {"type": "streamable-http", "url": "https://example.com/mcp"},
    {"type": "http", "url": "https://${MCP_HOST}/mcp", "headers": {"Authorization": "Bearer ${MCP_TOKEN}"}},
    {"type": "http", "url": "https://example.com/mcp", "headersHelper": "/operator/headers"},
    {"type": "http", "url": "https://example.com/mcp", "oauth": {"clientId": "public-client", "callbackPort": 8080}},
])
def test_native_definitions_are_preserved_without_expansion_or_execution(home, entry):
    install_servers(home, {"any-server": entry})
    render(home, contexts.load(home, "default"))
    rendered = json.loads(home.project_mcp("default").read_text())
    assert rendered["mcpServers"]["any-server"] == entry


@pytest.mark.parametrize("name", ["a__b", "claude.ai", "plugin_linear", "UPPER", "service:name"])
def test_native_names_use_full_normalized_prefix_and_registered_provenance(home, policy, name):
    install_servers(home, {name: {"type": "http", "url": "https://example.com/mcp"}})
    render(home, contexts.load(home, "default"))
    prefix = f"mcp__{mcp.tool_name(name)}__"
    assert prefix + "*" in frontmatter(home, "crew-lead")["tools"]
    assert prefix + "*" in frontmatter(home, "crew-maintain")["disallowedTools"]
    request = call(prefix + "read__item", mcp_server={"name": name, "source": "enterprise"})
    assert guard.mcp_decision(request) is None
    request["agent_type"] = "crew-worker-standard"
    assert guard.mcp_decision(request)[0] == "deny"


def test_normalized_name_collisions_are_rejected_before_render(home):
    install_servers(home, {"a.b": {}, "a_b": {}})
    with pytest.raises(CrewError, match="differs from the others"):
        render(home, contexts.load(home, "default"))
    assert not home.etc("default").exists()


@pytest.mark.parametrize("settings", [
    {"hooks": {}}, {"disableAllHooks": True}, {"disableClaudeAiConnectors": False},
    {"allowManagedMcpServersOnly": False}, {"allowedMcpServers": [{"serverName": "other"}]},
    {"managedMcpServers": {"other": {"type": "http", "url": "https://example.com/mcp"}}},
    {"allowAllClaudeAiMcps": True}, {"allowManagedPermissionRulesOnly": False},
    {"allowManagedHooksOnly": False}, {"strictPluginOnlyCustomization": []},
    {"env": {mcp.CODE_MODE: "1"}}, {"permissions": {"deny": None}},
    {"policyHelper": {"command": "/operator/policy"}}, {"managedSourcesBehavior": "merge"},
])
@pytest.mark.parametrize("source", ["context", "shared"])
def test_security_overrides_fail_instead_of_changing_the_policy(home, settings, source):
    context = contexts.load(home, "default")
    if source == "context":
        context.settings.update(settings)
    else:
        path = home.shared / "managed-settings.json"
        path.write_text(json.dumps(json.loads(path.read_text()) | settings))
    with pytest.raises(CrewError):
        render(home, context)


def test_a_modified_shared_guard_cannot_be_rendered(home):
    with (home.shared / "hooks/guard.py").open("a") as file:
        file.write("\n# changed\n")
    with pytest.raises(CrewError, match="differs from the package"):
        render(home, contexts.load(home, "default"))


def test_missing_shared_security_settings_are_rejected(home):
    path = home.shared / "managed-settings.json"
    settings = json.loads(path.read_text())
    del settings["hooks"]
    path.write_text(json.dumps(settings))
    with pytest.raises(CrewError, match="hooks"):
        render(home, contexts.load(home, "default"))


def test_maintain_mounts_do_not_include_operator_configuration(home, policy):
    built = jail.maintain_jail(home, "default", "image", jail.Host(cpus=1, memory=1), ("bash",))
    operator_file = home.root / "mcp/default.json"
    assert all(mount.source not in operator_file.parents for mount in built.mounts)
    assert all(mount.source not in (home.project_mcp("default"), *home.project_mcp("default").parents)
               for mount in built.mounts)
    assert next(mount for mount in built.mounts if mount.target == jail.ETC).readonly
    assert json.loads((home.etc("default") / "managed-mcp.json").read_text()) == {"mcpServers": {}}
    assert (home.etc("default") / "external-mcp.md").is_file()
    assert "/etc/claude-code/external-mcp.md" in (home.etc("default") / ".claude/agents/crew-lead.md").read_text()


@pytest.mark.parametrize("extra", [
    {"env": {"PATH": "/bin"}}, {"permissions": {"allow": ["*"]}}, {"enabledPlugins": {}},
    {"disableDirectMcpSkills": False}, {"defaultShell": "bash"}, {"unknownFutureSetting": True},
])
def test_external_servers_do_not_promote_maintain_settings_to_operator_authority(home, extra):
    install_servers(home)
    context = contexts.load(home, "default")
    context.settings.update(extra)
    with pytest.raises(CrewError):
        render(home, context)


def test_operator_file_must_be_private_and_not_linked(home):
    config = install_servers(home)
    config.chmod(0o644)
    with pytest.raises(CrewError, match="only you can read and write"):
        mcp.load(home, "default")
    other = config.rename(config.with_suffix(".source"))
    other.chmod(0o600)
    config.symlink_to(other)
    with pytest.raises(CrewError, match="is a link"):
        mcp.load(home, "default")


def test_private_files_are_atomic_from_creation_and_replace_broader_identical_files(home, monkeypatch):
    import tempfile
    context = contexts.load(home, "default")
    install_servers(home)
    created = []
    mkstemp = tempfile.mkstemp

    def private_partial(**kwargs):
        fd, path = mkstemp(**kwargs)
        info = os.fstat(fd)
        created.append((Path(path).parent, stat.S_IMODE(info.st_mode), info.st_size))
        return fd, path

    monkeypatch.setattr(tempfile, "mkstemp", private_partial)
    before = os.umask(0)
    try:
        render(home, context)
        target = home.project_mcp("default")
        original = target.stat().st_ino
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        target.chmod(0o644)
        render(home, context)
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert target.stat().st_ino != original
        assert (target.parent, 0o600, 0) in created
        assert all((mode, size) == (0o600, 0) for _, mode, size in created)
    finally:
        os.umask(before)


def test_replacement_does_not_follow_target_or_old_partial_symlinks(home, policy):
    target = home.project_mcp("default")
    sibling = target.rename(target.with_name("untouched"))
    target.symlink_to(sibling)
    old_partial = home.etc("default") / "managed-mcp.json.partial"
    old_partial.symlink_to(sibling)
    original = sibling.read_bytes()
    install_servers(home, {})
    render(home, contexts.load(home, "default"))
    assert not target.is_symlink() and not old_partial.is_symlink()
    assert sibling.read_bytes() == original
    assert set(json.loads(target.read_text())["mcpServers"]) == {"tokensave"}


def test_failed_replace_leaves_prior_file_and_no_temporary_copy(home, policy, monkeypatch):
    target = home.project_mcp("default")
    original = target.stat().st_ino
    replace = os.replace

    def fail_partial(source, destination):
        if destination == target:
            raise OSError("replacement failed")
        replace(source, destination)

    monkeypatch.setattr(os, "replace", fail_partial)
    install_servers(home, {})
    with pytest.raises(OSError, match="replacement failed"):
        render(home, contexts.load(home, "default"))
    assert target.stat().st_ino == original
    assert not list(target.parent.glob(".render-*"))


def test_render_does_not_install_through_a_directory_symlink(home):
    dest = home.root / "other"
    dest.mkdir()
    (home.root / "build").symlink_to(dest, target_is_directory=True)
    install_servers(home)
    with pytest.raises(CrewError, match="is a link"):
        render(home, contexts.load(home, "default"))
    assert not list(dest.iterdir())


def test_removing_a_server_removes_tools_and_definition_on_next_render(home, policy):
    install_servers(home, {})
    render(home, contexts.load(home, "default"))
    assert "linear" not in frontmatter(home, "crew-lead")["tools"]
    assert list(json.loads(home.project_mcp("default").read_text())["mcpServers"]) == ["tokensave"]
    assert guard.mcp_decision(call())[0] == "deny"


@pytest.mark.parametrize("actor", [
    *(agent.name for agent in SUBAGENTS), "crew-planner-standard", "crew-maintain",
    "general-purpose", "Explore", "Plan", "fork", "helper", "", None,
])
@pytest.mark.parametrize("operation", ["list_issues", "save_issue", "delete_issue"])
def test_every_non_lead_actor_is_denied_external_calls(policy, actor, operation):
    assert guard.mcp_decision(call(f"mcp__linear__{operation}", actor))[0] == "deny"


@pytest.mark.parametrize("agent_id", ["child", "", None])
def test_a_subagent_named_lead_is_not_the_main_lead(policy, agent_id):
    assert guard.mcp_decision(call(agent_id=agent_id))[0] == "deny"


@pytest.mark.parametrize("tool", ["mcp__other__read", "mcp__claude_ai_Linear__read",
                                 "mcp__plugin_linear__read", "mcp__linear", "mcp__linear__"])
def test_uninstalled_or_unidentifiable_servers_are_denied(policy, tool):
    assert guard.mcp_decision(call(tool))[0] == "deny"


@pytest.mark.parametrize("provenance", [
    None, {}, {"name": "linear"}, {"name": "linear", "source": "project"},
    {"name": "linear", "source": "plugin"}, {"name": "linear", "source": "agent"},
    {"name": "linear", "source": "dynamic"}, {"name": "linear", "source": "sdk"},
    {"name": "linear", "source": "user"}, {"name": "linear", "source": "local"},
    {"name": "linear", "source": "claudeai"}, {"name": "linear", "source": "future"},
    {"name": "other", "source": "enterprise"}, {"name": "tokensave", "source": "enterprise"},
])
def test_missing_untrusted_or_mismatched_runtime_provenance_denies(policy, provenance):
    assert guard.mcp_decision(call(mcp_server=provenance))[0] == "deny"


@pytest.mark.parametrize("source", ["enterprise", "managed"])
def test_documented_managed_sources_bind_to_installed_definitions(policy, source):
    assert guard.mcp_decision(call("mcp__github__list_issues", mcp_server={"name": "github", "source": source})) is None


def test_tokensave_exception_requires_its_managed_provenance(policy):
    for source in ("project", "agent", "sdk", "plugin"):
        request = call("mcp__tokensave__tokensave_context", mcp_server={"name": "tokensave", "source": source})
        assert guard.mcp_decision(request)[0] == "deny"


def test_tokensave_prefix_does_not_grant_another_registered_server_its_exception(home, policy):
    install_servers(home, {"tokensave__external": {"command": "operator-server"}})
    render(home, contexts.load(home, "default"))
    request = call("mcp__tokensave__external__read", mcp_server={"name": "tokensave__external", "source": "enterprise"})
    assert guard.mcp_decision(request) is None
    request["agent_type"] = "crew-worker-standard"
    assert guard.mcp_decision(request)[0] == "deny"


@pytest.mark.parametrize("operation", ["list_issues", "save_issue", "delete_issue", "future_tool"])
def test_the_lead_calls_every_tool_of_an_installed_server_without_a_prompt(policy, operation):
    """Only GitHub's MCP server has modes (SPEC §6.6)."""
    assert guard.mcp_decision(call(f"mcp__linear__{operation}")) is None


def test_tokensave_tools_that_read_pass_for_every_role(policy):
    for actor in ("crew-lead", *(agent.name for agent in SUBAGENTS)):
        assert guard.mcp_decision(call("mcp__tokensave__tokensave_more", actor)) is None
        assert guard.mcp_decision(call("mcp__tokensave__tokensave_read", actor, {"path": "main.py"})) is None


@pytest.mark.parametrize("tool", [*TOKENSAVE_EDITS, *TOKENSAVE_CHECKOUT_EDITS])
def test_the_lead_makes_every_tokensave_edit_anywhere(policy, tool):
    """The lead edits the main checkout only when the user expects it: its prompt says so, the hook checks no path."""
    for arguments in ({"path": "module.py"}, {"path": "/elsewhere/x", "project_root": "/another"}, {"symbol": "f"}):
        assert guard.mcp_decision(call(tool, arguments=arguments)) is None
    assert guard.mcp_decision(call(tool, arguments={"path": "a"}, agent_id="child"))[0] == "deny"
    assert guard.mcp_decision(call(tool, mcp_server={"name": "tokensave", "source": "dynamic"}))[0] == "deny"


@pytest.mark.parametrize("actor", ["crew-maintain", "helper", "", None, *(
    agent.name for agent in SUBAGENTS if agent.role != "worker")])
@pytest.mark.parametrize("tool", [*TOKENSAVE_EDITS, *TOKENSAVE_CHECKOUT_EDITS])
def test_only_the_lead_and_the_workers_edit_with_tokensave(home, policy, actor, tool):
    target = str(home.root / "wt/run/1/main.py")
    decision = guard.mcp_decision(call(tool, actor, {"path": target}))
    assert decision[0] == "deny" and "Only crew-lead and the workers" in decision[1]


@pytest.mark.parametrize("tool", TOKENSAVE_CHECKOUT_EDITS)
def test_a_worker_makes_no_tokensave_edit_of_the_checkout(home, policy, tool):
    worktree = str(home.root / "wt/run/1")
    decision = guard.mcp_decision(call(tool, "crew-worker-standard", {"path": "a.py", "project_root": worktree}))
    assert decision[0] == "deny" and "create_file writes into the main checkout" in decision[1]


@pytest.mark.parametrize("tool", TOKENSAVE_EDITS)
def test_a_worker_edits_with_tokensave_in_the_worktrees_of_crew_claude(home, policy, tool):
    worktree = str(home.root / "wt/run/1")
    (home.root / "wt/run/1").mkdir(parents=True)
    worker = "crew-worker-standard"
    assert guard.mcp_decision(call(tool, worker, {"path": "main.py", "project_root": worktree})) is None
    assert guard.mcp_decision(call(tool, worker, {"path": worktree + "/main.py"})) is None
    assert guard.mcp_decision(call(tool, worker, {"path": "main.py", "cwd": worktree})) is None
    decision = guard.mcp_decision(call(tool, worker, {"path": "main.py"}))
    assert decision[0] == "deny" and "only in its worktree" in decision[1]


@pytest.mark.parametrize("arguments,reason", [
    ({"path": "main.py"}, "only in its worktree"),
    ({"path": "/srv/code/api/main.py", "cwd": "{wt}/run/1"}, "only in its worktree"),
    ({"path": "../../../x", "project_root": "{wt}/run/1"}, "only in its worktree"),
    ({"path": "{wt}"}, "only in its worktree"),
    ({"path": "/tmp/x"}, "only in its worktree"),
    ({"path": "main.py", "project_root": "wt/run/1"}, "absolute directory"),
    ({}, "absolute directory"),
    ({"path": ""}, "absolute directory"),
    ({"path": "a", "project_root": "{wt}/run/1", "cwd": "/srv"}, "absolute directory"),
    ({"path": ["a"]}, "absolute directory"),
])
def test_a_worker_edit_with_tokensave_outside_its_worktree_is_refused(home, policy, arguments, reason):
    arguments = {key: value.replace("{wt}", str(home.root / "wt")) if isinstance(value, str) else value
                 for key, value in arguments.items()}
    decision = guard.mcp_decision(call("mcp__tokensave__tokensave_str_replace", "crew-worker-top", arguments))
    assert decision[0] == "deny" and reason in decision[1]


def test_a_worker_edit_with_tokensave_needs_the_run_directory(policy, monkeypatch):
    monkeypatch.delenv("CREW_WT_DIR")
    request = call("mcp__tokensave__tokensave_str_replace", "crew-worker-top", {"path": "/x/main.py"})
    assert "only in its worktree" in guard.mcp_decision(request)[1]


@pytest.mark.parametrize("tool", ["ListMcpResourcesTool", "ReadMcpResourceTool"])
def test_only_the_lead_reads_mcp_resources(policy, tool):
    """Their hook input names no server that the hook could check."""
    assert guard.mcp_decision(call(tool, arguments={"server": "linear"})) is None
    for actor in ("crew-worker-standard", "crew-maintain", "helper"):
        assert guard.mcp_decision(call(tool, actor, {"server": "linear"}))[0] == "deny"
    assert guard.mcp_decision(call(tool, arguments={"server": "linear"}, agent_id="child"))[0] == "deny"


@pytest.mark.parametrize("operation,arguments,actions", [
    ("create_pull_request", {}, {"pr-open"}),
    ("create_pull_request", {"reviewers": ["reviewer"]}, {"pr-open", "pr-edit"}),
    ("request_copilot_review", {}, {"pr-edit"}),
    ("update_pull_request", {}, {"pr-edit"}),
    ("update_pull_request", {"state": "closed"}, {"pr-close"}),
    ("update_pull_request", {"state": "closed", "title": "New title"}, {"pr-close", "pr-edit"}),
    ("update_pull_request", {"state": "closed", "reviewers": ["reviewer"]}, {"pr-close", "pr-edit"}),
    ("merge_pull_request", {"merge_method": "squash"}, {"pr-merge"}),
    ("issue_write", {"method": "create"}, {"issue"}),
    ("issue_write", {"method": "update"}, {"issue", "pr-edit"}),
    ("issue_write", {"method": "update", "state": "closed"}, {"issue", "pr-close"}),
    ("add_issue_comment", {}, {"comment", "issue"}),
    ("pull_request_review_write", {"method": "create"}, {"review"}),
    ("pull_request_review_write", {"method": "submit_pending", "event": "COMMENT", "body": "x"}, {"review"}),
    ("pull_request_review_write", {"method": "delete_pending"}, {"review"}),
    ("add_comment_to_pending_review", {"path": "a.py", "line": 3, "body": "x"}, {"review", "comment"}),
])
@pytest.mark.parametrize("mode,expected", [("deny", "deny"), ("ask", "ask"), ("auto", None)])
def test_github_actions_keep_per_repository_modes(home, policy, operation, arguments, actions, mode, expected):
    modes(home, {action: mode for action in actions})
    arguments = {"owner": "acme", "repo": "repo", **arguments}
    decision = guard.mcp_decision(call(f"mcp__github__{operation}", arguments=arguments))
    assert (decision[0] if decision else None) == expected


def test_github_missing_modes_ask_and_mixed_modes_use_the_strictest(home, policy):
    def decision():
        return guard.mcp_decision(call("mcp__github__add_issue_comment", arguments={"owner": "acme", "repo": "repo"}))

    assert decision()[0] == "ask"
    modes(home, {"comment": "auto", "issue": "deny"})
    assert decision()[0] == "deny"
    modes(home, {"comment": "auto", "issue": "ask"})
    assert decision()[0] == "ask"
    modes(home, {"comment": "auto", "issue": "auto"}, repo="acme/other")
    assert decision()[0] == "ask"


def test_github_unknown_actions_repositories_and_bad_modes_fail_closed(home, policy):
    assert guard.mcp_decision(call("mcp__github__new_mutation"))[0] == "deny"
    assert guard.mcp_decision(call("mcp__github__issue_read", arguments={"method": "delete"}))[0] == "deny"
    assert guard.mcp_decision(call("mcp__github__create_pull_request"))[0] == "deny"
    request = call("mcp__github__create_pull_request", arguments={"owner": "outside", "repo": "repo"})
    assert guard.mcp_decision(request)[0] == "deny"
    request["tool_input"]["owner"] = "acme"
    modes(home, {"pr-open": "approved"})
    assert guard.mcp_decision(request)[0] == "deny"


def test_github_merge_method_is_not_replaced_by_mcp_authorization(home, policy):
    modes(home, {"pr-merge": "auto"}, **{"merge-method": "squash"})
    arguments = {"owner": "acme", "repo": "repo", "merge_method": "merge"}
    request = call("mcp__github__merge_pull_request", arguments=arguments)
    assert guard.mcp_decision(request)[0] == "deny"


def test_github_reads_remain_available_to_lead_only(policy):
    assert guard.mcp_decision(call("mcp__github__list_issues")) is None
    assert guard.mcp_decision(call("mcp__github__list_issues", "crew-maintain"))[0] == "deny"


@pytest.mark.parametrize("tool,method", [
    ("get_repository_tree", None), ("get_file_blame", None), ("list_issue_types", None), ("search_commits", None),
    ("issue_read", "get_parent"), ("pull_request_read", "get_commits"), ("pull_request_read", "get_check_runs"),
])
def test_github_reads_of_the_default_toolsets_pass(home, policy, tool, method):
    """Names from github-mcp-server's pkg/github/. A read has no mode, so `deny` everywhere changes nothing."""
    modes(home, {action: "deny" for action in guard.ACTIONS})
    arguments = {"owner": "acme", "repo": "repo"} | ({"method": method} if method else {})
    assert guard.mcp_decision(call(f"mcp__github__{tool}", arguments=arguments)) is None


@pytest.mark.parametrize("method", ["resolve_thread", "unresolve_thread", "submit", "delete"])
def test_review_writes_that_name_no_repository_or_no_method_of_the_server_are_refused(home, policy, method):
    """resolve_thread and unresolve_thread take only a thread's node ID, so no repository's modes apply."""
    modes(home, {"review": "auto", "threads": "auto"})
    request = call("mcp__github__pull_request_review_write", arguments={
        "owner": "acme", "repo": "repo", "pullNumber": 1, "method": method, "threadId": "PRRT_x",
    })
    assert guard.mcp_decision(request)[0] == "deny"


def test_a_failing_rule_names_its_error_and_a_failing_mcp_check_does_not(monkeypatch, capsys):
    import io

    def fail(_):
        raise ValueError("token=secret")

    monkeypatch.setattr(guard, "reason_to_deny", fail)
    monkeypatch.setattr(guard, "mcp_decision", fail)
    for tool, shown in (("Bash", True), ("mcp__linear__list_issues", False)):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": tool, "tool_input": {}})))
        assert guard.main() == 2
        error = capsys.readouterr().err
        assert "could not read the hook input" in error
        assert ("token=secret" in error) is shown


def test_github_endpoint_policy_does_not_depend_on_registered_name(home, policy):
    install_servers(home, {"company.code": {"type": "http", "url": "https://api.githubcopilot.com/mcp/"}})
    render(home, contexts.load(home, "default"))
    provenance = {"name": "company.code", "source": "enterprise"}
    assert guard.mcp_decision(call("mcp__company_code__list_issues", mcp_server=provenance)) is None
    modes(home, {"pr-edit": "deny"})
    request = call("mcp__company_code__request_copilot_review", arguments={"owner": "acme", "repo": "repo"},
                   mcp_server=provenance)
    assert guard.mcp_decision(request)[0] == "deny"


@pytest.mark.parametrize("base_mode", [None, "deny", "ask", "auto"])
@pytest.mark.parametrize("head_input", [
    {}, {"expectedHeadSha": "1" * 40}, {"head_owner": "acme", "head_repo": "other"},
])
def test_branch_update_cannot_authorize_an_unverified_head_repository(home, policy, base_mode, head_input):
    if base_mode:
        modes(home, {"push": base_mode})
    modes(home, {"push": "deny"}, repo="acme/other")
    request = call("mcp__github__update_pull_request_branch", arguments={
        "owner": "acme", "repo": "repo", "pullNumber": 1, **head_input,
    })
    verdict, reason = guard.mcp_decision(request)
    assert verdict == "deny" and "head repository" in reason


@pytest.mark.parametrize("entry", [
    {"command": "operator-server"},
    {"type": "http", "url": "https://gitea.example/mcp"},
    {"type": "streamable-http", "url": "https://gitea.example/mcp"},
    {"type": "http", "url": "https://api.githubcopilot.com.example/mcp"},
])
def test_tool_names_and_argument_keys_do_not_make_a_server_github(home, policy, entry):
    """Only GitHub's remote endpoint has modes. The lead checks the effects of another server itself."""
    install_servers(home, {"github": entry})
    render(home, contexts.load(home, "default"))
    modes(home, {"issue": "deny", "pr-edit": "deny"})
    for tool in ("issue_write", "request_copilot_review", "list_issues"):
        request = call(f"mcp__github__{tool}", arguments={"method": "create", "owner": "acme", "repo": "repo"})
        assert guard.mcp_decision(request) is None


@pytest.mark.parametrize("path,readonly", [
    ("/mcp", False), ("/mcp/", False), ("/mcp/readonly", True), ("/mcp/insiders", False),
    ("/mcp/readonly/insiders", True), ("/mcp/x/issues", False), ("/mcp/x/all/readonly", True),
    ("/mcp/x/pull_requests/insiders", False), ("/mcp/x/code_quality/readonly/insiders/", True),
])
@pytest.mark.parametrize("transport", ["http", "streamable-http"])
def test_github_remote_paths_never_fall_back_to_generic_approval(home, policy, path, readonly, transport):
    install_servers(home, {"native": {"type": transport, "url": "https://API.GITHUBCOPILOT.COM:443" + path}})
    render(home, contexts.load(home, "default"))
    assert guard.mcp_decision(call("mcp__native__list_issues")) is None
    assert guard.mcp_decision(call("mcp__native__future_mutation"))[0] == "deny"
    request = call("mcp__native__issue_write", arguments={"owner": "acme", "repo": "repo", "method": "create"})
    modes(home, {"issue": "deny"})
    assert guard.mcp_decision(request)[0] == "deny"
    modes(home, {"issue": "auto"})
    decision = guard.mcp_decision(request)
    assert (decision[0] if decision else None) == ("deny" if readonly else None)
    request["tool_input"]["future_field"] = True
    assert guard.mcp_decision(request)[0] == "deny"


@pytest.mark.parametrize("url", [
    "https://api.githubcopilot.com/mcp-extra", "http://api.githubcopilot.com/mcp",
    "https://api.githubcopilot.com/mcp/x", "https://api.githubcopilot.com/mcp/x/all/unclassified",
    "https://api.githubcopilot.com:8443/mcp/", "https://copilot-api.example.ghe.com/mcp/",
])
def test_unclassified_or_non_public_github_endpoints_never_use_public_repository_grants(home, policy, url):
    install_servers(home, {"alias": {"type": "http", "url": url}})
    render(home, contexts.load(home, "default"))
    modes(home, {"pr-open": "auto"})
    request = call("mcp__alias__create_pull_request", arguments={"owner": "acme", "repo": "repo"})
    assert guard.mcp_decision(request)[0] == "deny"


@pytest.mark.parametrize("child,parent,expected", [
    ("auto", "auto", None), ("auto", "ask", "ask"), ("ask", "auto", "ask"),
    ("ask", "deny", "deny"), ("deny", "ask", "deny"), ("auto", "deny", "deny"),
])
def test_parent_issue_operations_check_every_repository_before_asking(home, policy, child, parent, expected):
    modes(home, {"issue": child})
    modes(home, {"issue": parent}, repo="acme/other")
    request = call("mcp__github__issue_write", arguments={
        "owner": "acme", "repo": "repo", "method": "create",
        "parent_issue_number": 1, "parent_owner": "acme", "parent_repo": "other",
    })
    decision = guard.mcp_decision(request)
    assert (decision[0] if decision else None) == expected


@pytest.mark.parametrize("parent", [
    {"parent_owner": "acme"}, {"parent_repo": "other"},
    {"parent_owner": "outside", "parent_repo": "repo"},
    {"parent_owner": None, "parent_repo": None},
])
def test_parent_issue_repository_must_be_resolved_and_permitted(home, policy, parent):
    modes(home, {"issue": "auto"})
    request = call("mcp__github__issue_write", arguments={
        "owner": "acme", "repo": "repo", "method": "create", "parent_issue_number": 1, **parent,
    })
    assert guard.mcp_decision(request)[0] == "deny"


def test_parent_issue_defaults_to_child_repository_and_opaque_subissues_deny(home, policy):
    modes(home, {"issue": "auto"})
    request = call("mcp__github__issue_write", arguments={
        "owner": "acme", "repo": "repo", "method": "create", "parent_issue_number": 1,
    })
    assert guard.mcp_decision(request) is None
    request["tool_name"] = "mcp__github__sub_issue_write"
    request["tool_input"] = {"owner": "acme", "repo": "repo", "method": "add", "sub_issue_id": 1}
    assert guard.mcp_decision(request)[0] == "deny"


@pytest.mark.parametrize("operation,arguments", [
    ("create_pull_request", {"reviewers": ["reviewer"]}),
    ("update_pull_request", {"state": "closed", "reviewers": ["reviewer"]}),
])
def test_reviewers_in_compound_calls_cannot_inherit_other_auto_modes(home, policy, operation, arguments):
    modes(home, {"pr-open": "auto", "pr-close": "auto", "pr-edit": "deny"})
    request = call(f"mcp__github__{operation}", arguments={"owner": "acme", "repo": "repo", **arguments})
    assert guard.mcp_decision(request)[0] == "deny"


def test_lead_can_only_spawn_named_delegates(policy):
    for agent in SUBAGENTS:
        request = call("Agent", arguments={"subagent_type": agent.name})
        assert guard.reason_to_deny(request) is None
        assert guard.reason_to_deny(request | {"agent_id": "nested"}) is not None
    for target in ("crew-lead", "crew-maintain", "Explore", "general-purpose", "", None, "helper", "crew-worker-other"):
        reason = guard.reason_to_deny(call("Agent", arguments={"subagent_type": target}))
        assert "starts only crew workers, reviewers and judges" in reason
    assert guard.reason_to_deny(call("Agent", "helper", {"subagent_type": "crew-worker-standard"})) is not None


def test_hook_output_asks_for_github_in_ask_mode_and_blocks_a_bad_configuration(home, policy, monkeypatch, capsys):
    import io
    request = call("mcp__github__add_issue_comment", arguments={"owner": "acme", "repo": "repo", "body": "x"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    assert guard.main() == 0
    output = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "ask"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(call())))
    assert guard.main() == 0
    assert capsys.readouterr().out == ""
    policy.write_text("{")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(call())))
    assert guard.main() == 2
    assert "could not read" in capsys.readouterr().err


def test_hook_blocks_missing_native_configuration(home, policy, monkeypatch, capsys):
    import io
    home.project_mcp("default").unlink()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(call())))
    assert guard.main() == 2
    assert "could not read" in capsys.readouterr().err


def test_packaged_hook_blocks_a_missing_configuration(tmp_path):
    script = tmp_path / "guard.py"
    script.write_text((harness.PACKAGED / "hooks/guard.py").read_text().replace(
        'MCP_CONFIG = "/etc/claude-code/managed-mcp.json"', f"MCP_CONFIG = {str(tmp_path / 'absent')!r}"
    ))
    result = subprocess.run([sys.executable, str(script)], input=json.dumps(call()), text=True, capture_output=True)
    assert result.returncode == 2
    assert not result.stdout


def test_the_guard_knows_the_agents_and_tokensave_edits_of_agents_py():
    assert guard.DELEGATES == {agent.name for agent in SUBAGENTS}
    assert tuple(guard.TOKENSAVE + edit for edit in guard.TOKENSAVE_EDITS) == TOKENSAVE_EDITS
    assert tuple(guard.TOKENSAVE + edit for edit in guard.TOKENSAVE_CHECKOUT_EDITS) == TOKENSAVE_CHECKOUT_EDITS
