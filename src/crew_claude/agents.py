"""The agents of the team and their frontmatter (SPEC §5.2).

An agent file is the prompt of its role under the frontmatter for its role and tier. Frontmatter values are
written as JSON, which YAML reads as it stands.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from . import CrewError
from .contexts import Context

TOKENSAVE = "mcp__tokensave__*"
# Tokensave's own edit tools, and the tool that lists further ones. Agents without Edit and Write do not get them,
# and neither does the lead, whose edits the guard hook confines.
TOKENSAVE_WRITES = ", ".join(
    f"mcp__tokensave__tokensave_{tool}" for tool in ("str_replace", "multi_str_replace", "more")
)
# Declared by the agents that run as the main thread. Subagents inherit the main thread's MCP tools.
TOKENSAVE_SERVER = [{"tokensave": {"type": "stdio", "command": "tokensave", "args": ["serve"]}}]


@dataclass(frozen=True)
class Agent:
    name: str
    role: str
    """Names the prompt file and the effort setting."""
    tier: str
    description: str
    tools: str | None = None
    """The `tools` allowlist. None inherits every tool a subagent can have."""
    disallowed: str | None = None
    declares_tokensave: bool = False

    def frontmatter(self, context: Context) -> dict:
        if self.tier not in context.models:
            raise CrewError(
                f"Context '{context.name}' gives no model to the tier '{self.tier}', which {self.name} uses. "
                f"Add \"{self.tier}\" under \"models\" in its context file."
            )
        fields = {
            "name": self.name,
            "description": self.description,
            "model": context.models[self.tier],
            "effort": context.effort[self.role],
            "tools": self.tools,
            "disallowedTools": self.disallowed,
            "mcpServers": TOKENSAVE_SERVER if self.declares_tokensave else None,
        }
        return {key: value for key, value in fields.items() if value is not None}

    def render(self, context: Context, prompt: str) -> str:
        lines = [f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in self.frontmatter(context).items()]
        return "---\n" + "\n".join(lines) + "\n---\n\n" + prompt.strip() + "\n"


def _worker(tier: str, does: str) -> Agent:
    return Agent(f"crew-worker-{tier}", "worker", tier, f"Worker of the {tier} tier: {does}.", disallowed="Agent")


def _reviewer(tier: str, reviews: str) -> Agent:
    return Agent(
        f"crew-reviewer-{tier}",
        "reviewer",
        tier,
        f"Reviewer of the {tier} tier: reviews one attempt of a {reviews} worker and returns approve or fix.",
        tools=f"Read, Grep, Glob, Bash, WebFetch, WebSearch, {TOKENSAVE}",
        disallowed=TOKENSAVE_WRITES,
    )


SUBAGENTS = (
    _worker("fast", "answers questions and does research, never coding"),
    _worker("standard", "carries out a coding task in its worktree, or a research task"),
    _worker("frontier", "carries out a coding task in its worktree, or a research task"),
    _worker("top", "carries out a coding task in its worktree, or a research task, at level 5 only"),
    _reviewer("standard", "fast"),
    _reviewer("frontier", "standard or top"),
    _reviewer("top", "frontier"),
    Agent(
        "crew-judge-top",
        "judge",
        "top",
        "Judge: picks one of two approved attempts or rejects both.",
        tools=f"Read, Grep, Glob, Bash, {TOKENSAVE}",
        disallowed=TOKENSAVE_WRITES,
    ),
)

LEAD = Agent(
    "crew-lead",
    "lead",
    "standard",
    "Lead of the crew: chooses the level of a request, starts workers, reviewers and the judge, and reports.",
    tools=f"Agent({', '.join(agent.name for agent in SUBAGENTS)}), "
    f"Bash, Read, Grep, Glob, Edit, Write, SendMessage, Skill, {TOKENSAVE}",
    disallowed=TOKENSAVE_WRITES,
    declares_tokensave=True,
)

MAINTAIN = Agent(
    "crew-maintain",
    "maintain",
    "standard",
    "Maintenance of crew-claude: tidies memory and changes context files with the user.",
)

AGENTS = (LEAD, MAINTAIN, *SUBAGENTS)
