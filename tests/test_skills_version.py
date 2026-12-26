"""The Claude Code plugin in `skills-version/` (SPEC §10)."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "skills-version"
SKILL = PLUGIN / "skills" / "crew"
MODELS = {"standard": "claude-sonnet-5-6", "frontier": "claude-opus-5-6"}
EFFORT = {"worker": "medium", "reviewer": "high", "judge": "high"}
AGENTS = [f"crew-{role}-{tier}" for role in EFFORT for tier in MODELS]
# The frontmatter keys that a claude.ai skill upload accepts; any other is refused.
UPLOAD_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
# Keys that Claude Code ignores in a plugin's agents.
PLUGIN_IGNORED = {"hooks", "mcpServers", "permissionMode", "initialPrompt"}
READ_ONLY_DENIED = {"Edit", "Write", "NotebookEdit", "Agent"}
JAIL_TERMS = ["~/.crew-claude", "CREW_", "guard hook", "Tokensave", "jail", "runs.jsonl", "{{"]


def frontmatter(path: Path) -> dict[str, str]:
    lines = path.read_text().splitlines()
    assert lines[0] == "---", f"{path} has no frontmatter"
    end = lines.index("---", 1)
    return dict(line.split(": ", 1) for line in lines[1:end])


def names(value: str) -> set[str]:
    return {item.strip() for item in value.split(",")}


def text_files():
    return [path for path in PLUGIN.rglob("*") if path.is_file()]


def test_plugin_manifest():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "crew"
    assert manifest["license"] == "MIT"
    assert "version" not in manifest, "a version would hold users of the marketplace on it"


def test_marketplace_lists_the_plugin():
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert marketplace["name"] == "tegulis"
    assert marketplace["owner"]["name"]
    assert [(entry["name"], entry["source"]) for entry in marketplace["plugins"]] == [("crew", "./skills-version")]


def test_skill_frontmatter_is_accepted_by_a_claude_ai_upload():
    fields = frontmatter(SKILL / "SKILL.md")
    assert set(fields) <= UPLOAD_KEYS
    assert fields["name"] == "crew"
    assert len(fields["description"]) <= 1536


def test_lead_fits_into_what_a_compaction_keeps():
    assert len((SKILL / "SKILL.md").read_text()) <= 16000


def test_lead_names_its_team_and_rules():
    lead = (SKILL / "SKILL.md").read_text()
    terms = [
        *AGENTS,
        "Crew report:",
        "general-purpose",
        "AskUserQuestion",
        "Never start a fork",
        "rules.md",
        "research.md",
        "# Several tasks in one request",
        "# Objective",
    ]
    for term in terms:
        assert term in lead, term


@pytest.mark.parametrize("name", AGENTS)
def test_agent(name):
    fields = frontmatter(PLUGIN / "agents" / f"{name}.md")
    role, tier = name.removeprefix("crew-").split("-")
    assert fields["name"] == name
    assert "Only the crew skill's lead starts it" in fields["description"]
    assert fields["model"] == MODELS[tier]
    assert fields["effort"] == EFFORT[role]
    assert not set(fields) & PLUGIN_IGNORED
    if role == "worker":
        assert "tools" not in fields
        assert "Agent" in names(fields["disallowedTools"])
    else:
        assert not names(fields["tools"]) & READ_ONLY_DENIED


def test_named_files_exist():
    pattern = re.compile(r"`((?:roles|checklists)/[\w-]+\.md|coding\.md|research\.md|rules\.md)`")
    for path in SKILL.rglob("*.md"):
        for name in pattern.findall(path.read_text()):
            assert (SKILL / name).is_file(), f"{path.name} names {name}"


@pytest.mark.parametrize("term", JAIL_TERMS)
def test_no_part_of_the_jail_is_left(term):
    assert [path for path in text_files() if term in path.read_text()] == []


@pytest.mark.skipif(shutil.which("claude") is None, reason="needs Claude Code")
@pytest.mark.parametrize("directory", [PLUGIN, ROOT], ids=["plugin", "marketplace"])
def test_claude_validates(directory, tmp_path):
    result = subprocess.run(
        ["claude", "plugin", "validate", str(directory)],
        capture_output=True,
        text=True,
        env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
    )
    assert result.returncode == 0, result.stdout + result.stderr
