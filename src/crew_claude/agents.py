"""The agents of the team and their frontmatter (SPEC §5.2).

An agent file is the prompt of its role under the frontmatter for its role and tier. Frontmatter values are
written as JSON, which YAML reads as it stands.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from . import CrewError
from .contexts import Context
from .mcp import tool_name

TOKENSAVE = "mcp__tokensave__*"
"""Every Tokensave tool that the managed settings leave. The guard hook checks its edits (SPEC §5.2)."""
TOKENSAVE_EDITS = tuple(
    f"mcp__tokensave__tokensave_{name}"
    for name in ("str_replace", "multi_str_replace", "insert_at", "replace_lines", "ast_grep_rewrite")
)
"""Tokensave's edits by `path`, which a worker makes in its worktree."""
TOKENSAVE_CHECKOUT_EDITS = tuple(
    f"mcp__tokensave__tokensave_{name}"
    for name in ("create_file", "rename", "replace_symbol", "delete_symbol", "insert_at_symbol")
)
"""Tokensave's edits that change the main checkout whatever worktree they name. Only `crew-lead` has them."""
TOKENSAVE_SERVER = {"tokensave": {"type": "stdio", "command": "tokensave", "args": ["serve"]}}
"""Rendered into the `managed-mcp.json` of a project jail, beside the servers of the context's MCP file (SPEC §5.3)."""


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

    def frontmatter(self, context: Context, servers: dict | None = None) -> dict:
        """`servers` are the external MCP servers of the context: the lead's tools name each of them, and every other
        role denies them with the Tokensave edits that the guard hook refuses to its role."""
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
        }
        # An allowlist names an MCP server only as `mcp__<server>__*`: `mcp__*` matches no tool.
        external = [f"mcp__{tool_name(name)}__*" for name in (servers or {})]
        if self.role == "lead":
            fields["tools"] = ", ".join([self.tools, *external])
        else:
            edits = TOKENSAVE_CHECKOUT_EDITS if self.role == "worker" else TOKENSAVE_EDITS + TOKENSAVE_CHECKOUT_EDITS
            fields["disallowedTools"] = ", ".join(filter(None, [self.disallowed, *edits, *external]))
        return {key: value for key, value in fields.items() if value is not None}

    def render(self, context: Context, prompt: str, servers: dict | None = None) -> str:
        lines = [
            f"{key}: {json.dumps(value, ensure_ascii=False)}"
            for key, value in self.frontmatter(context, servers).items()
        ]
        return "---\n" + "\n".join(lines) + "\n---\n\n" + prompt.strip() + "\n"


def _worker(tier: str, does: str) -> Agent:
    return Agent(f"crew-worker-{tier}", "worker", tier, f"Worker of the {tier} tier: {does}.", disallowed="Agent")


def _judge(tier: str, judges: str) -> Agent:
    return Agent(
        f"crew-judge-{tier}",
        "judge",
        tier,
        f"Judge of the {tier} tier: picks one of two approved plans or answers of {judges} workers or rejects both.",
        tools=f"Read, Grep, Glob, Bash, Monitor, ToolSearch, {TOKENSAVE}",
    )


def _reviewer(tier: str) -> Agent:
    return Agent(
        f"crew-reviewer-{tier}",
        "reviewer",
        tier,
        f"Reviewer of the {tier} tier: reviews one plan or attempt of a {tier} worker and returns approve or fix.",
        tools=f"Read, Grep, Glob, Bash, WebFetch, WebSearch, Monitor, ToolSearch, {TOKENSAVE}",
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
    "Lead of the team: chooses the tier and the second opinion of a request, starts workers, reviewers and the judge, "
    "and reports.",
    tools=f"Agent({', '.join(agent.name for agent in SUBAGENTS)}), "
    f"Bash, Read, Grep, Glob, Edit, Write, SendMessage, Skill, AskUserQuestion, Monitor, "
    f"TodoWrite, TaskCreate, TaskGet, TaskList, TaskUpdate, TaskStop, ToolSearch, {TOKENSAVE}",
)

MAINTAIN = Agent(
    "crew-maintain",
    "maintain",
    "standard",
    "Maintenance of crew-claude: tidies memory and changes context files with the user.",
)

AGENTS = (LEAD, MAINTAIN, *SUBAGENTS)
