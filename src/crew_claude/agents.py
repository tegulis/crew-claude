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
"""Every Tokensave tool that the harness's managed settings leave: they deny the tools that write to all agents."""
# Declared by `crew-lead`, the main thread of a project jail. Its subagents inherit the main thread's MCP tools.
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


def _judge(tier: str, judges: str) -> Agent:
    return Agent(
        f"crew-judge-{tier}",
        "judge",
        tier,
        f"Judge of the {tier} tier: picks one of two approved plans or answers of {judges} workers or rejects both.",
        tools=f"Read, Grep, Glob, Bash, Monitor, {TOKENSAVE}",
    )


def _reviewer(tier: str) -> Agent:
    return Agent(
        f"crew-reviewer-{tier}",
        "reviewer",
        tier,
        f"Reviewer of the {tier} tier: reviews one plan or attempt of a {tier} worker and returns approve or fix.",
        tools=f"Read, Grep, Glob, Bash, WebFetch, WebSearch, Monitor, {TOKENSAVE}",
    )


SUBAGENTS = (
    _worker("fast", "answers simple questions that need the web, never research or coding"),
    _worker("standard", "plans a coding task or carries it out in its worktree, or carries out a research task"),
    _worker("frontier", "plans a coding task or carries it out in its worktree, or carries out a research task"),
    _worker(
        "top",
        "plans a coding task or carries it out in its worktree, or carries out a research task, at levels 6 and 7 only",
    ),
    _reviewer("standard"),
    _reviewer("frontier"),
    _reviewer("top"),
    _judge("standard", "standard"),
    _judge("frontier", "frontier or top"),
)

LEAD = Agent(
    "crew-lead",
    "lead",
    "frontier",
    "Lead of the crew: chooses the tier and the second opinion of a request, starts workers, reviewers and the judge, "
    "and reports.",
    tools=f"Agent({', '.join(agent.name for agent in SUBAGENTS)}), "
    f"Bash, Read, Grep, Glob, Edit, Write, SendMessage, Skill, "
    f"AskUserQuestion, Monitor, TodoWrite, TaskCreate, TaskGet, TaskList, TaskUpdate, TaskStop, {TOKENSAVE}",
    declares_tokensave=True,
)

MAINTAIN = Agent(
    "crew-maintain",
    "maintain",
    "standard",
    "Maintenance of crew-claude: tidies memory and changes context files with the user.",
)

AGENTS = (LEAD, MAINTAIN, *SUBAGENTS)
