import json
import re

import pytest

from crew_claude import CrewError, contexts, harness
from crew_claude.agents import AGENTS, SUBAGENTS, TOKENSAVE_CHECKOUT_EDITS, TOKENSAVE_EDITS
from crew_claude.paths import Home
from crew_claude.render import merge, render, render_all


@pytest.fixture
def home(tmp_path):
    home = Home(tmp_path)
    harness.install(home)
    contexts.ensure_default(home)
    return home


def write_context(home, name, **changes):
    data = json.loads(json.dumps(contexts.DEFAULT_CONTEXT))
    for key, value in changes.items():
        data[key] = value
    home.context_file(name).write_text(json.dumps(data))
    return contexts.load(home, name)


def agent_file(home, name, context="default"):
    """The frontmatter and the body of a rendered agent."""
    text = (home.etc(context) / ".claude/agents" / f"{name}.md").read_text()
    assert text.startswith("---\n")
    head, body = text[4:].split("\n---\n\n", 1)
    return {key: json.loads(value) for key, value in (line.split(": ", 1) for line in head.splitlines())}, body


def test_one_agent_file_for_each_role_and_tier(home):
    render(home, contexts.load(home, "default"))
    rendered = {path.stem for path in (home.etc("default") / ".claude/agents").iterdir()}
    assert rendered == {
        "crew-lead",
        "crew-maintain",
        "crew-worker-fast",
        "crew-worker-standard",
        "crew-worker-frontier",
        "crew-worker-top",
        "crew-reviewer-standard",
        "crew-reviewer-frontier",
        "crew-reviewer-top",
        "crew-judge-standard",
        "crew-judge-frontier",
    }


def test_agents_run_on_the_model_and_effort_of_their_tier_and_role(home):
    context = write_context(home, "company", effort={"reviewer": "max"})
    render(home, context)
    for agent in AGENTS:
        front, _ = agent_file(home, agent.name, "company")
        assert front["name"] == agent.name
        assert front["model"] == contexts.DEFAULT_CONTEXT["models"][agent.tier]
        assert front["effort"] == ("max" if agent.role == "reviewer" else contexts.DEFAULT_EFFORT[agent.role])
        assert front["description"]


def test_lead_starts_only_crew_subagents_and_has_no_web(home):
    render(home, contexts.load(home, "default"))
    tools = agent_file(home, "crew-lead")[0]["tools"]
    allowlist = tools[tools.index("Agent(") + len("Agent(") : tools.index(")")]
    assert allowlist.split(", ") == [agent.name for agent in SUBAGENTS]
    rest = tools[tools.index(")") + 3 :].split(", ")
    assert rest == [
        "Bash",
        "Read",
        "Grep",
        "Glob",
        "Edit",
        "Write",
        "SendMessage",
        "Skill",
        "AskUserQuestion",
        "Monitor",
        "TodoWrite",
        "TaskCreate",
        "TaskGet",
        "TaskList",
        "TaskUpdate",
        "TaskStop",
        "ToolSearch",
        "mcp__tokensave__*",
    ]


def test_a_project_jail_has_tokensave_from_managed_mcp_and_no_agent_declares_it(home):
    render(home, contexts.load(home, "default"))
    declaring = [agent.name for agent in AGENTS if "mcpServers" in agent_file(home, agent.name)[0]]
    assert declaring == []
    assert json.loads((home.etc("default") / "managed-mcp.json").read_text()) == {"mcpServers": {}}
    servers = json.loads(home.project_mcp("default").read_text())["mcpServers"]
    assert list(servers) == ["tokensave"]
    server = servers["tokensave"]
    assert (server["command"], server["args"]) == ("tokensave", ["serve"])


def test_workers_have_every_tool_but_agent_and_the_tokensave_edits_of_the_checkout(home):
    render(home, contexts.load(home, "default"))
    for tier in ("fast", "standard", "frontier", "top"):
        front, _ = agent_file(home, f"crew-worker-{tier}")
        assert "tools" not in front
        assert front["disallowedTools"].split(", ") == ["Agent", *TOKENSAVE_CHECKOUT_EDITS]


@pytest.mark.parametrize(
    "name, builtin",
    [
        ("crew-reviewer-standard", ["Read", "Grep", "Glob", "Bash", "WebFetch", "WebSearch", "Monitor"]),
        ("crew-reviewer-frontier", ["Read", "Grep", "Glob", "Bash", "WebFetch", "WebSearch", "Monitor"]),
        ("crew-reviewer-top", ["Read", "Grep", "Glob", "Bash", "WebFetch", "WebSearch", "Monitor"]),
        ("crew-judge-standard", ["Read", "Grep", "Glob", "Bash", "Monitor"]),
        ("crew-judge-frontier", ["Read", "Grep", "Glob", "Bash", "Monitor"]),
    ],
)
def test_reviewers_and_the_judge_cannot_edit_or_nest(home, name, builtin):
    render(home, contexts.load(home, "default"))
    front, _ = agent_file(home, name)
    assert front["tools"].split(", ") == [*builtin, "ToolSearch", "mcp__tokensave__*"]
    assert front["disallowedTools"].split(", ") == [*TOKENSAVE_EDITS, *TOKENSAVE_CHECKOUT_EDITS]


def test_every_worker_tier_that_codes_has_a_reviewer_on_the_same_model(home):
    render(home, contexts.load(home, "default"))
    for tier in ("standard", "frontier", "top"):
        worker, reviewer = (agent_file(home, f"crew-{role}-{tier}")[0] for role in ("worker", "reviewer"))
        assert reviewer["model"] == worker["model"]


def test_each_judge_runs_on_the_model_of_its_workers(home):
    render(home, contexts.load(home, "default"))
    for tier in ("standard", "frontier"):
        worker, judge = (agent_file(home, f"crew-{role}-{tier}")[0] for role in ("worker", "judge"))
        assert judge["model"] == worker["model"]


def test_the_frontier_judge_judges_top_work(home):
    render(home, contexts.load(home, "default"))
    assert not (home.etc("default") / ".claude/agents/crew-judge-top.md").exists()
    assert "frontier or top workers" in agent_file(home, "crew-judge-frontier")[0]["description"]
    assert "top" not in agent_file(home, "crew-judge-standard")[0]["description"]


def test_the_team_of_the_lead_prompt_is_the_rendered_one(home):
    render(home, contexts.load(home, "default"))
    team = agent_file(home, "crew-lead")[1].split("# Team\n")[1].split("The models of this context")[0]
    assert sorted(re.findall(r"^\| `(crew-[a-z-]+)` \|", team, re.MULTILINE)) == sorted(a.name for a in SUBAGENTS)


def test_roles_share_one_prompt(home):
    render(home, contexts.load(home, "default"))
    bodies = {agent_file(home, f"crew-worker-{tier}")[1] for tier in ("fast", "standard", "frontier", "top")}
    prompt = (home.shared / "prompts/worker.md").read_text()
    for name in ("code", "plan", "research"):
        questions = (home.shared / f"prompts/checklists/{name}.md").read_text().strip()
        prompt = prompt.replace(f"{{{{checklist:{name}}}}}", questions)
    assert bodies == {prompt.strip() + "\n"}


@pytest.mark.parametrize("name", ["code", "plan", "research"])
def test_workers_check_their_work_by_the_questions_of_their_reviewer(home, name):
    render(home, contexts.load(home, "default"))
    questions = (home.shared / f"prompts/checklists/{name}.md").read_text().strip()
    worker = agent_file(home, "crew-worker-standard")[1]
    reviewer = agent_file(home, "crew-reviewer-standard")[1]
    assert f"\n\n{questions}\n\n" in worker
    nested = "\n".join("   " + line if line else line for line in questions.splitlines())
    assert f":\n{nested}\n" in reviewer
    assert "{{" not in worker and "{{" not in reviewer
    # The reviewer stays independent: nothing tells it that the worker checked its own work.
    assert "Check before you report" not in reviewer


def test_a_missing_checklist_stops_the_render(home):
    (home.shared / "prompts/checklists/plan.md").unlink()
    with pytest.raises(CrewError, match="checklists/plan.md cannot be read"):
        render(home, contexts.load(home, "default"))


def test_lead_prompt_lists_the_models_of_the_context(home):
    context = write_context(home, "company", models={**contexts.DEFAULT_CONTEXT["models"], "top": "claude-next"})
    render(home, context)
    body = agent_file(home, "crew-lead", "company")[1]
    assert "| top | `claude-next` |" in body
    assert "{{" not in body


def test_judge_prompt_names_no_agent_and_no_model(home):
    render(home, contexts.load(home, "default"))
    body = agent_file(home, "crew-judge-standard")[1].lower()
    for word in ("crew-worker", "crew-reviewer", "haiku", "sonnet", "opus", "fable", "claude-"):
        assert word not in body


def test_a_tier_without_a_model_stops_the_render(home):
    models = {tier: model for tier, model in contexts.DEFAULT_CONTEXT["models"].items() if tier != "top"}
    context = write_context(home, "company", models=models)
    with pytest.raises(CrewError, match="no model to the tier 'top'"):
        render(home, context)


def test_managed_settings_take_the_context_settings_on_top(home):
    context = write_context(
        home,
        "company",
        settings={"permissions": {"deny": ["Bash(curl *)", "Agent(Plan)"]}, "cleanupPeriodDays": 7},
    )
    render(home, context)
    settings = json.loads((home.etc("company") / "managed-settings.json").read_text())
    assert settings["cleanupPeriodDays"] == 7
    assert settings["permissions"]["defaultMode"] == "bypassPermissions"
    packaged = json.loads((home.shared / "managed-settings.json").read_text())["permissions"]["deny"]
    assert settings["permissions"]["deny"] == [*packaged, "Bash(curl *)"]
    assert settings["forceLoginMethod"] == "claudeai"
    assert settings["model"] == "claude-opus-5-6"


def test_the_lead_runs_on_the_frontier_tier_by_default(home):
    render(home, contexts.load(home, "default"))
    assert agent_file(home, "crew-lead")[0]["model"] == contexts.DEFAULT_CONTEXT["models"]["frontier"]


def test_claude_md_holds_jail_rules_then_the_rules(home):
    render(home, contexts.load(home, "default"))
    text = (home.etc("default") / "CLAUDE.md").read_text()
    rules = harness.packaged_files()["rules.md"].decode().strip()
    assert text.index("# crew-claude jail rules") < text.index(rules)
    assert "{{rules}}" not in text
    # An import here would wait for the approval of external imports. `crew-enter` imports from user scope.
    assert "@~/" not in text


def test_hooks_and_skills_are_copied(home):
    render(home, contexts.load(home, "default"))
    etc = home.etc("default")
    assert (etc / "hooks/guard.py").read_bytes() == (home.shared / "hooks/guard.py").read_bytes()
    assert (etc / ".claude/skills/crew-runs/SKILL.md").is_file()
    assert (etc / ".claude/skills/crew-notes/SKILL.md").is_file()


def test_render_follows_the_installed_harness(home):
    (home.shared / "prompts/judge.md").write_text("Edited in a maintain session.\n")
    render(home, contexts.load(home, "default"))
    assert agent_file(home, "crew-judge-standard")[1] == "Edited in a maintain session.\n"


def test_a_second_render_keeps_the_directory_and_unchanged_files(home):
    context = contexts.load(home, "default")
    render(home, context)
    etc = home.etc("default")
    settings = etc / "managed-settings.json"
    before = (etc.stat().st_ino, settings.stat().st_ino, settings.stat().st_mtime_ns)
    stale = etc / ".claude/agents/crew-worker-retired.md"
    stale.write_text("old")
    (etc / "old-dir").mkdir()
    (etc / "old-dir/file").write_text("old")

    render(home, context)
    assert (etc.stat().st_ino, settings.stat().st_ino, settings.stat().st_mtime_ns) == before
    assert not stale.exists()
    assert not (etc / "old-dir").exists()
    assert not list(etc.rglob("*.partial"))


def test_a_changed_context_changes_only_what_depends_on_it(home):
    render(home, contexts.load(home, "default"))
    etc = home.etc("default")
    hook_inode = (etc / "hooks/guard.py").stat().st_ino
    write_context(home, "default", models={**contexts.DEFAULT_CONTEXT["models"], "fast": "claude-haiku-next"})
    render(home, contexts.load(home, "default"))
    assert agent_file(home, "crew-worker-fast")[0]["model"] == "claude-haiku-next"
    assert (etc / "hooks/guard.py").stat().st_ino == hook_inode


def test_render_all_reports_broken_contexts_and_renders_the_rest(home):
    home.context_file("broken").write_text("{")
    failed = render_all(home)
    assert list(failed) == ["broken"]
    assert (home.etc("default") / "managed-settings.json").is_file()


def test_merge():
    assert merge({"a": {"b": 1, "c": [1]}, "d": 1}, {"a": {"c": [1, 2], "e": 3}, "d": {"f": 1}}) == {
        "a": {"b": 1, "c": [1, 2], "e": 3},
        "d": {"f": 1},
    }
