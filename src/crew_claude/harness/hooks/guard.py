#!/usr/bin/env python3
"""PreToolUse hook of the jail (SPEC §5.2). It reads the hook input on stdin and denies:

- an Edit, Write or NotebookEdit by `crew-lead` outside `~/.crew-claude`, so project changes go through a worker;
- an Agent call that sets `model` or `isolation`, so an agent runs on the model of its tier and in the worktree
  that `crew-lead` made, and one that does not come from `crew-lead` or starts no crew worker, reviewer or judge;
- an MCP call to a server outside the managed `managed-mcp.json`, one to an external server that does not come from
  `crew-lead`, and a call of GitHub's MCP server whose action the project's modes deny or that the hook cannot tell;
  it asks the user for one whose mode is `ask` (SPEC §5.3);
- a Tokensave edit by a reviewer, judge or any agent but `crew-lead` and the workers, and a worker's edit outside
  `$CREW_WT_DIR` or one that changes the main checkout whatever its arguments (SPEC §5.2);
- a Bash command with a Git or GitHub action (SPEC §6.6) that the project's modes set to `deny`, every such action
  of a worker, reviewer or judge, and their changes to branches outside their own attempt, in the repositories of
  the project;
- a merge by another method than the project's `merge-method`, or by one the hook cannot tell;
- an action on a GitHub repository that no remote of the project names, or on one the hook cannot tell, each other
  repository of the project having modes of its own;
- a Bash command that names `git` or `gh` and that the hook cannot read, whoever runs it.

A subagent's hook input carries the subagent's own `agent_type` and an `agent_id`, so the rules of `crew-lead` bind
the main thread only.

The actions come from splitting the command as Bash does: `git` and `gh` wherever they stand, with `bash -c`, `eval`,
here-documents that a shell reads and substitutions read again. A command that runs Git or `gh` another way (a
script, an alias, a variable it does not set, another tool or interpreter) passes unseen. SPEC §6.6 lists what the
hook catches and what it cannot read.
"""

import json
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

LEAD = "crew-lead"
SUBAGENTS = ("crew-worker-", "crew-reviewer-", "crew-judge-")
DELEGATES = {
    *(f"crew-worker-{tier}" for tier in ("fast", "standard", "frontier", "top")),
    *(f"crew-reviewer-{tier}" for tier in ("standard", "frontier", "top")),
    *(f"crew-judge-{tier}" for tier in ("standard", "frontier")),
}
MCP_CONFIG = "/etc/claude-code/managed-mcp.json"
# The `mcp_server.source` of a server from `managed-mcp.json`.
MANAGED_SOURCES = ("enterprise", "managed")
RESOURCE_TOOLS = ("ListMcpResourcesTool", "ReadMcpResourceTool")
EXTERNAL = "Only crew-lead calls the external MCP servers. Report what you need from them."
TOKENSAVE = "mcp__tokensave__tokensave_"
# Tokensave's edits by `path`. Managed settings deny its other tools that are not read-only and that
# TOKENSAVE_CHECKOUT_EDITS does not name (SPEC §5.2).
TOKENSAVE_EDITS = ("str_replace", "multi_str_replace", "insert_at", "replace_lines", "ast_grep_rewrite")
# Its edits that change the main checkout whatever worktree the call names: only crew-lead makes them.
TOKENSAVE_CHECKOUT_EDITS = ("create_file", "rename", "replace_symbol", "delete_symbol", "insert_at_symbol")
MEMORY = os.path.realpath(os.path.expanduser("~/.crew-claude"))
MODES_DIR = os.path.join(MEMORY, "git")
SCRATCH = "crew-tmp/"
# A word of `findings` that names a scratch branch outside the attempt of the directory the command runs in. Only
# crew-lead changes such a branch.
OUTSIDE = "outside:"

ACTIONS = (
    "rewrite",
    "pull",
    "merge",
    "push-new",
    "push",
    "force-push",
    "push-tags",
    "delete-remote",
    "pr-open",
    "pr-edit",
    "pr-close",
    "pr-merge",
    "comment",
    "threads",
    "review",
    "issue",
    "other",
)
MODES = ("deny", "ask", "auto")
HELP = {"-h", "--help"}
METHODS = ("fast-forward", "merge", "squash", "rebase")
# The ways of merging that each `merge-method` accepts. A rebase merge ends in a fast-forward in a local checkout.
ACCEPTS = {
    "fast-forward": {"fast-forward"},
    "merge": {"merge"},
    "squash": {"squash"},
    "rebase": {"rebase", "fast-forward"},
}
HOW = {
    "fast-forward": "`git merge --ff-only`, or on GitHub a push of the head commit to the base "
    "branch",
    "merge": "`gh pr merge --merge`, `merge_method=merge`, `mergeMethod: MERGE` or `git merge --no-ff`",
    "squash": "`gh pr merge --squash`, `merge_method=squash`, `mergeMethod: SQUASH` or `git merge --squash`",
    "rebase": "`gh pr merge --rebase`, `merge_method=rebase`, `mergeMethod: REBASE`, or `git rebase` and "
    "`git merge --ff-only`",
}
# A word of `findings` that names how a command merges, `by:unknown` when the hook cannot tell.
BY = "by:"
GITHUB = frozenset(ACTIONS) - {"rewrite", "pull", "merge"}
OWNER_REPO = re.compile(r"[a-z0-9-]+/[a-z0-9._-]+")
KEY = re.compile(rf"{OWNER_REPO.pattern}|[A-Za-z0-9_.-]+-[0-9a-f]{{8}}")
GITHUB_REMOTE = re.compile(
    r"(?:(?:https?|git|ssh)://(?:[^@/]+@)?|[^@/:]+@)github\.com(?::\d+)?[:/]"
    r"([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?"
)
# Between an action or a merge way (`BY`) of `findings` and the repository on GitHub it acts on, when that is not
# the project's own: `push@owner/repo`. What follows it can also be a value that names no repository the hook can tell.
AT = "@"


def reason_to_deny(call: dict) -> str | None:
    tool = call.get("tool_name")
    tool_input = call.get("tool_input") or {}

    if tool == "Agent":
        if not main_lead(call) or tool_input.get("subagent_type") not in DELEGATES:
            return "Only crew-lead starts agents, and it starts only crew workers, reviewers and judges. Name one as " \
                "`subagent_type`."
        if tool_input.get("model"):
            return "A team agent runs on the model of its tier. Start it again without `model`."
        if tool_input.get("isolation"):
            return "crew-claude makes its own worktrees under $CREW_WT_DIR. Start the agent without `isolation`."
        return None

    if tool == "Bash":
        return git_reason(call.get("agent_type") or "", tool_input.get("command") or "", call.get("cwd") or os.getcwd())

    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if (call.get("agent_type") or "").startswith(SUBAGENTS) and target:
        if inside(MODES_DIR, os.path.join(call.get("cwd") or os.getcwd(), target)):
            return "Only crew-lead changes the modes of Git and GitHub actions, on the user's word."
    if call.get("agent_type") == LEAD:
        if not target or not inside(MEMORY, os.path.join(call.get("cwd") or os.getcwd(), target)):
            return "crew-lead edits files only under ~/.crew-claude. Give a change to the project to a worker."
    return None


def main_lead(call: dict) -> bool:
    """Whether the main thread of `claude --agent crew-lead` makes the call. A subagent's call carries an
    `agent_id`."""
    return call.get("agent_type") == LEAD and "agent_id" not in call


def mcp_decision(call: dict) -> tuple[str, str] | None:
    """The verdict on an MCP call (SPEC §5.3): a deny or an ask with its reason, None to let other rules decide.

    The call's `mcp_server` is the server that Claude Code registered it under. Only the servers of the managed
    `managed-mcp.json` count, so the tool name alone names no server.
    """
    tool = call.get("tool_name") or ""
    if tool == "REPL":
        return "deny", "Call MCP tools directly. Code Mode passes no MCP call that the guard hook could check."
    if tool in RESOURCE_TOOLS:
        # Their input names the server, and the hook input carries no `mcp_server` to check that name against.
        return None if main_lead(call) else ("deny", EXTERNAL)
    provenance = call.get("mcp_server")
    if not isinstance(provenance, dict) or provenance.get("source") not in MANAGED_SOURCES:
        return "deny", "Only the MCP servers of the managed managed-mcp.json are called in a jail."
    server = provenance.get("name")
    with open(MCP_CONFIG) as file:
        servers = json.load(file)["mcpServers"]
    if not isinstance(server, str) or not isinstance(servers.get(server), dict):
        return "deny", "The MCP server of this call is not in the managed managed-mcp.json."
    prefix = f"mcp__{re.sub(r'[^a-zA-Z0-9_-]', '_', server)}__"
    operation = tool.removeprefix(prefix)
    if not tool.startswith(prefix) or not operation:
        return "deny", "The MCP tool name does not belong to the server of the call."
    arguments = call.get("tool_input")
    if not isinstance(arguments, dict):
        return "deny", "The arguments of an MCP call are an object."
    if server == "tokensave":
        return tokensave_decision(call, tool.removeprefix(TOKENSAVE), arguments)
    if not main_lead(call):
        return "deny", EXTERNAL
    endpoint = github_endpoint(servers[server])
    if endpoint == "unclassified":
        return "deny", "Give the GitHub MCP server as an HTTPS endpoint with a documented path."
    if endpoint:
        return github_mcp_decision(operation, arguments, writes=endpoint == "github.com")
    return None


def tokensave_decision(call: dict, edit: str, arguments: dict) -> tuple[str, str] | None:
    """`edit` is the tool's name without TOKENSAVE. Tokensave serves the main checkout: its edits by `path` resolve a
    relative path against `project_root` (or its alias `cwd`) when the call gives one, and against the checkout
    otherwise."""
    if edit not in TOKENSAVE_EDITS + TOKENSAVE_CHECKOUT_EDITS or main_lead(call):
        return None
    agent = call.get("agent_type") or ""
    if not agent.startswith("crew-worker-"):
        return "deny", "Only crew-lead and the workers edit with Tokensave."
    if edit in TOKENSAVE_CHECKOUT_EDITS:
        return "deny", (
            "A worker edits with Tokensave only by `path` in its worktree: create_file writes into the main checkout, "
            "and the symbol edits take their lines from the checkout's index."
        )
    path = arguments.get("path")
    bases = {arguments.get(key) for key in ("project_root", "cwd")} - {None, ""}
    base = next(iter(bases), "")
    if (not isinstance(path, str) or not path or len(bases) > 1 or not isinstance(base, str)
            or (base and not os.path.isabs(base) and not os.path.isabs(path))):
        return "deny", "Give the file as an absolute `path`, or a relative `path` with `project_root` as an absolute " \
            "directory."
    target = os.path.join(base or os.environ.get("CREW_PROJECT") or os.getcwd(), path)
    worktrees = os.environ.get("CREW_WT_DIR") or ""
    if not worktrees or not within(os.path.realpath(worktrees), target):
        return "deny", (
            "A worker edits with Tokensave only in its worktree under $CREW_WT_DIR, and a relative `path` resolves "
            "against the main checkout. Give `project_root` as the worktree's absolute path, or an absolute `path`."
        )
    return None


def github_endpoint(entry: dict) -> str | None:
    """Classify the configured remote, never its alias, a tool or its arguments."""
    transport = entry.get("type")
    if transport == "streamable-http":
        transport = "http"
    url = entry.get("url")
    if not isinstance(url, str) or transport not in ("http", "sse", "ws"):
        return None
    address = urlsplit(url)
    host = (address.hostname or "").rstrip(".")
    enterprise = re.fullmatch(r"copilot-api\.[a-z0-9-]+\.ghe\.com", host)
    if host != "api.githubcopilot.com" and not enterprise:
        return None
    path = re.fullmatch(r"/mcp(?:/x/[a-zA-Z0-9_-]+)?(/readonly)?(?:/insiders)?/?", address.path)
    if (transport != "http" or address.scheme != "https" or not path
            or address.netloc.lower() not in (host, host + ":443") or address.query or address.fragment
            or any(ord(char) <= 32 or char == "\\" for char in url)):
        return "unclassified"
    # The project's repository keys name github.com only. A matching owner/repo is not an enterprise grant.
    return "read-only" if enterprise or path[1] else "github.com"


# The supported GitHub MCP operations are explicit. New names or multiplexed methods wait for a policy update.
# An unknown operation is never assumed to be a read, nor assigned a generic grant that could evade §6.6.
# The tools that the server marks read-only in its default toolsets (context, repos, issues, pull_requests, users),
# and the methods of its read tools that take one (github-mcp-server, pkg/github/).
GITHUB_MCP_READS = {
    "get_me", "get_teams", "get_team_members", "get_file_contents", "get_file_blame", "get_repository_tree",
    "get_commit", "get_tag", "get_release_by_tag", "get_latest_release", "list_branches", "list_commits", "list_tags",
    "list_releases", "list_repository_collaborators", "list_starred_repositories", "list_issues", "list_issue_types",
    "list_pull_requests", "search_code", "search_commits", "search_repositories", "search_issues",
    "search_pull_requests", "search_users", "search_orgs",
}
GITHUB_MCP_METHODS = {
    "issue_read": {"get", "get_comments", "get_sub_issues", "get_parent", "get_labels"},
    "pull_request_read": {
        "get", "get_diff", "get_status", "get_files", "get_commits", "get_review_comments", "get_reviews",
        "get_comments", "get_check_runs",
    },
}
GITHUB_MCP_WRITES = {
    "create_pull_request": {"pr-open"},
    "update_pull_request": {"pr-edit"},
    "merge_pull_request": {"pr-merge"},
    "create_issue": {"issue"},
    "update_issue": {"issue", "pr-edit"},
    "add_issue_comment": {"comment", "issue"},
    "add_comment_to_pending_review": {"review", "comment"},
    "pull_request_review_write": {"review"},
    "create_and_submit_pull_request_review": {"review"},
    "request_copilot_review": {"pr-edit"},
}
# New arguments on a known mutation can change the targets or add effects. Admit only fields we classified.
GITHUB_MCP_FIELDS = {
    "create_pull_request": "title body head base draft reviewers maintainer_can_modify",
    "update_pull_request": "pullNumber title body state base draft reviewers maintainer_can_modify",
    "merge_pull_request": "pullNumber merge_method commit_message commit_title expectedHeadSha",
    "create_issue": "title body assignees labels milestone",
    "update_issue": "issue_number title body assignees labels milestone state state_reason",
    "issue_write": "method issue_number title body assignees labels milestone state state_reason duplicate_of "
                   "issue_fields status type parent_owner parent_repo parent_issue_number",
    "add_issue_comment": "issue_number body",
    "add_comment_to_pending_review": "pullNumber body path line side startLine startSide subjectType",
    "pull_request_review_write": "pullNumber method event body commitID",
    "create_and_submit_pull_request_review": "pullNumber event body commitID",
    "request_copilot_review": "pullNumber",
}


def github_mcp_decision(operation: str, arguments: dict, *, writes: bool) -> tuple[str, str] | None:
    if operation in GITHUB_MCP_READS:
        return None
    if operation in GITHUB_MCP_METHODS:
        if arguments.get("method") in GITHUB_MCP_METHODS[operation]:
            return None
        return "deny", "Unknown GitHub MCP read method; no authorization inferred."
    if not writes:
        return "deny", "Only classified GitHub reads are permitted on this endpoint."
    if operation == "update_pull_request_branch":
        return "deny", "update_pull_request_branch pushes to a head repository that its arguments do not name."
    actions = set(GITHUB_MCP_WRITES.get(operation, ()))
    if operation == "issue_write":
        if arguments.get("method") not in ("create", "update"):
            return "deny", "Unknown GitHub issue_write method."
        actions = {"issue"} if arguments["method"] == "create" else {"issue", "pr-edit"}
    # `resolve_thread` and `unresolve_thread` name a thread and no repository, so no mode applies to them.
    if operation == "pull_request_review_write" and arguments.get("method") not in (
        "create", "submit_pending", "delete_pending",
    ):
        return "deny", "pull_request_review_write is checked only for create, submit_pending and delete_pending."
    if not actions:
        return "deny", "Unclassified GitHub MCP operation. No permission is inferred; update the policy first."
    if set(arguments) - {"owner", "repo", *GITHUB_MCP_FIELDS[operation].split()}:
        return "deny", "Unclassified GitHub MCP mutation arguments. No permission is inferred."
    if operation in ("create_pull_request", "update_pull_request") and "reviewers" in arguments:
        actions.add("pr-edit")
    if "state" in arguments and operation in ("update_pull_request", "update_issue", "issue_write"):
        # A combined state/metadata change needs both grants; closing alone must not grant an edit.
        state_fields = {"owner", "repo", "pullNumber", "issue_number", "method", "state", "state_reason"}
        if not (set(arguments) - state_fields):
            actions.discard("pr-edit")
        actions.add("pr-close")
    owner, repo = arguments.get("owner"), arguments.get("repo")
    if not isinstance(owner, str) or not isinstance(repo, str):
        return "deny", "GitHub management needs explicit owner and repo arguments."
    targets = {f"{owner}/{repo}".lower(): actions}
    if operation == "issue_write" and any(name in arguments for name in (
        "parent_issue_number", "parent_owner", "parent_repo",
    )):
        if arguments.get("method") != "create" or not arguments.get("parent_issue_number"):
            return "deny", "A parent issue needs a create operation and an explicit parent issue number."
        if ("parent_owner" in arguments) != ("parent_repo" in arguments):
            return "deny", "The parent owner and repository must be supplied together."
        parent_owner, parent_repo = arguments.get("parent_owner", owner), arguments.get("parent_repo", repo)
        if not isinstance(parent_owner, str) or not isinstance(parent_repo, str):
            return "deny", "The parent issue repository must be explicit."
        targets.setdefault(f"{parent_owner}/{parent_repo}".lower(), set()).add("issue")
    repositories = project_repositories()
    if any(not OWNER_REPO.fullmatch(key) or key not in repositories for key in targets):
        return "deny", "GitHub management is limited to repositories named by the project's remotes."
    merges = {arguments.get("merge_method", "merge")} if operation == "merge_pull_request" else set()
    if merges - {"merge", "squash", "rebase"}:
        return "deny", "Unknown GitHub MCP merge method."
    approvals = []
    for key, required in targets.items():
        data, path, error = load_modes(key)
        reason = modes_reason(data, path, error, required, merges)
        if reason:
            return "deny", reason
        if any(data.get("modes", {}).get(action, "ask") != "auto" for action in required):
            approvals.append(f"{', '.join(sorted(required))} on {key} ({path})")
    if approvals:
        return "ask", "The user's approval is required for " + "; ".join(approvals) + "."
    return None


def inside(root: str, path: str) -> bool:
    return os.path.commonpath([root, os.path.realpath(path)]) == root


# Modes


def git_reason(agent: str, command: str, cwd: str) -> str | None:
    found = findings(command, cwd)
    why = sorted(word.removeprefix(UNREADABLE) for word in found if word.startswith(UNREADABLE))
    if why:
        return (
            "The guard hook cannot read this command, which names `git` or `gh`, and refuses it for every agent and "
            "mode: " + "; ".join(WHY[key] for key in why) + ". Write the command again in a form it reads."
        )
    outside = sorted(word.removeprefix(OUTSIDE) for word in found if word.startswith(OUTSIDE))
    repositories: dict[str, tuple[set[str], set[str]]] = {}
    for word in found:
        merge = word.startswith(BY)
        name, _, key = word.removeprefix(BY).partition(AT) if merge else word.partition(AT)
        if merge or name in ACTIONS:
            repositories.setdefault(key, (set(), set()))[merge].add(name)
    if agent != LEAD and (repositories or outside):
        actions = set().union(*(done for done, _ in repositories.values()))
        return subagent_reason(", ".join(f"`{action}`" for action in sorted(actions)), outside)
    for key, (done, merges) in sorted(repositories.items()):
        reason = repository_reason(key, done, merges)
        if reason:
            return reason
    return None


def repository_reason(key: str, found: set[str], merges: set[str]) -> str | None:
    """Why the modes of the repository `key` refuse the actions `found` and the merges by `merges`. An empty `key` is
    the project's own repository."""
    named = ", ".join(f"`{action}`" for action in sorted(found))
    if key and not OWNER_REPO.fullmatch(key):
        return (
            f"The guard hook cannot tell which GitHub repository `{key}` names ({named}). Name it as `<owner>/<repo>`, "
            "as its URL, or as `$(git remote get-url --push <remote>)`."
        )
    if key and key not in project_repositories():
        return (
            f"This command acts on the GitHub repository `{key}` ({named}). crew-lead acts only on the repositories "
            "that a remote of the project's checkout, or of a Git repository in the project, names."
        )
    data, path, error = load_project() if not key else load_modes(key)
    return modes_reason(data, path, error, found, merges)


def modes_reason(data: dict, path: str, error: str | None, found: set[str], merges: set[str]) -> str | None:
    named = ", ".join(f"`{action}`" for action in sorted(found))
    modes = data.get("modes", {})
    if error:
        return f"{error} Until it is fixed or removed, every Git and GitHub action it covers is denied ({named})."
    denied = sorted(action for action in found if modes.get(action) == "deny")
    if denied:
        listed = ", ".join(f"`{action}`" for action in denied)
        return f"{path} sets {listed} to `deny` for this project. Tell the user; only the user's word changes it."
    method = data.get("merge-method")
    wrong = sorted(merges - ACCEPTS.get(method, set(merges)))
    if wrong:
        told = " or ".join(f"`{way}`" if way != "unknown" else "a method it cannot tell" for way in wrong)
        return (
            f"{path} sets `merge-method` to `{method}` for this project, and this command merges by {told}. "
            f"Merge with {HOW[method]}. A fast-forward of a branch to its own remote branch is `pull`, which takes no "
            "method: `git pull --ff-only` or `git merge --ff-only @{u}`. A `git pull` without `--ff-only` can make a "
            "merge commit, which is a merge. When the project's rules name another method, tell the user; only the "
            "user's word changes the file."
        )
    return None


def project_repositories() -> set[str]:
    """The repositories on GitHub that a remote of the project's checkout, or of a Git repository up to three
    directories below it, names."""
    project = os.environ.get("CREW_PROJECT", "")
    found = set()
    for top in nested(project) if project else []:
        for line in (git(top, "remote", "-v") or "").splitlines():
            found.add(repository_key(line.split()[1] if len(line.split()) > 1 else ""))
    return found - {""}


def nested(project: str, depth: int = 3) -> list[str]:
    """`project` and the Git repositories in it, up to `depth` directories below it."""
    found = [project]
    for root, directories, files in os.walk(project):
        if root != project and (".git" in directories or ".git" in files):
            found.append(root)
        below = os.path.relpath(root, project).count(os.sep) + (root != project)
        directories[:] = [name for name in directories if name not in (".git", "node_modules") and below < depth]
    return found


def repository_key(url: str) -> str:
    """The `owner/repo` of a github.com remote URL, in lower case as GitHub compares names, or empty. It names the
    project's Git and GitHub settings in memory (SPEC §6.6)."""
    found = GITHUB_REMOTE.fullmatch(url.strip())
    if not found or found.group(2) in (".", ".."):
        return ""
    return f"{found.group(1)}/{found.group(2)}".lower()


def named_repository(value: str, directory: str) -> str:
    """The `owner/repo` of a repository that a command names as `[github.com/]owner/repo`, as a URL, or as
    `$(git remote get-url [--push] <remote>)`. Another value stands for itself, `?` for an empty one."""
    remote = re.fullmatch(r"\$\(git remote get-url( --push)? ([A-Za-z0-9._/-]+)\)", value)
    if remote:
        value = git(directory, "remote", "get-url", *(["--push"] if remote.group(1) else []), remote.group(2)) or value
    short = re.fullmatch(r"(?:github\.com/)?([A-Za-z0-9-]+/[A-Za-z0-9._-]+)", value)
    key = repository_key(value) or (short.group(1).lower() if short else "")
    return key if key and key.split("/")[1] not in (".", "..") else value or "?"


def directory_repository(directory: str) -> str:
    """The `owner/repo` of the remote `origin` of the repository at `directory`, or empty."""
    return repository_key(git(directory, "remote", "get-url", "--push", "origin") or "")


def tagged(found: set[str], key: str) -> set[str]:
    """`found` with its actions and merge ways marked as those of the repository `key` when it is not the
    project's own. A maintain session has no project, and marks none."""
    project = os.environ.get("CREW_REPO", "")
    if not key or not project or key == project:
        return found
    return {word + AT + key if word in ACTIONS or word.startswith(BY) else word for word in found}


def subagent_reason(named: str, outside: list[str]) -> str:
    reason = f"Only crew-lead acts on Git remotes, GitHub and branches outside crew-tmp/ ({named})." if named else ""
    if outside:
        listed = ", ".join(f"`{name}`" for name in outside)
        reason += (
            " A worker, reviewer or judge changes only the branches of its own attempt, those under "
            "`crew-tmp/<run id>/<n>/`, in a worktree on one of them. It fetches only into them or into remote-tracking "
            "branches, as `git fetch <remote>` does, and adds and removes worktrees only below its attempt's "
            f"directory, `$CREW_WT_DIR/<run id>/<n>` ({listed})."
        )
    return (
        reason.strip() + " Write the path of the worktree, or of a repository the command creates, out in `git -C` or "
        "`cd` (`git init /tmp/probe && git -C /tmp/probe commit`): the hook reads no variable that the command sets. "
        "Name what only crew-lead may do in your report."
    )


def load_project() -> tuple[dict, str, str | None]:
    """The content of the project's file of modes, its path, and what is wrong with it."""
    key = os.environ.get("CREW_REPO", "")
    if not key:
        # A project jail always has one. Only the maintain session, which has no project, runs without it.
        project = os.environ.get("CREW_SLUG") or os.environ.get("CREW_WT_DIR")
        return {}, "", "CREW_REPO is empty in a project jail." if project else None
    if not KEY.fullmatch(key) or ".." in key.split("/") or "." in key.split("/"):
        return {}, "", f"CREW_REPO={key!r} names no project."
    return load_modes(key)


def load_modes(key: str) -> tuple[dict, str, str | None]:
    """The content of the file of modes of the repository `key`, its path, and what is wrong with it."""
    path = os.path.join(MODES_DIR, f"{key}.json")
    try:
        with open(path) as file:
            data = json.load(file)
    except FileNotFoundError:
        return {}, path, None
    except (OSError, ValueError) as error:
        return {}, path, f"{path} cannot be read: {error}."
    problem = invalid(data)
    return (data, path, None) if not problem else ({}, path, f"{path} is not valid: {problem}.")


def invalid(data) -> str | None:
    if not isinstance(data, dict):
        return "it holds no object"
    unknown = set(data) - {"modes", "signed-commits", "merge-method", "identity"}
    if unknown:
        return f"unknown keys {sorted(unknown)}"
    if not isinstance(data.get("signed-commits", False), bool):
        return "`signed-commits` is no boolean"
    if data.get("merge-method", METHODS[0]) not in METHODS:
        return f"`merge-method` is none of {METHODS}"
    identity = data.get("identity", {"name": "-", "email": "-"})
    if not isinstance(identity, dict) or set(identity) != {"name", "email"}:
        return "`identity` holds no object of `name` and `email`"
    if not all(isinstance(value, str) and value.strip() for value in identity.values()):
        return "`identity` has an empty `name` or `email`"
    modes = data.get("modes", {})
    if not isinstance(modes, dict):
        return "`modes` holds no object"
    unknown = set(modes) - set(ACTIONS)
    if unknown:
        return f"unknown actions {sorted(unknown)}"
    wrong = sorted(action for action, mode in modes.items() if mode not in MODES)
    if wrong:
        return f"no mode of {MODES} for {wrong}"
    return None


# Reading a command


CONTROL = {";", ";;", ";&", ";;&", "&", "&&", "|", "||", "|&", "(", ")", "\n"}
REDIRECTIONS = {">", ">>", ">|", ">&", "<", "<>", "<&", "&>", "&>>", "<<", "<<-", "<<<"}
OPERATORS = sorted(CONTROL | REDIRECTIONS, key=len, reverse=True)
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ash"}
# Programs whose `-c` value is a command for a shell.
SHELL_C = {"su", "runuser", "flock", "script"}
# Words before the program of a simple command, and the options of these words that take a value.
KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "time"}
WRAPPERS = {"env", "sudo", "doas", "command", "builtin", "exec", "nohup", "nice", "ionice", "timeout", "xargs",
            "setsid", "stdbuf", "chronic", "unbuffer"}
WRAPPER_VALUES = {"-u", "-g", "-n", "-s", "-k", "-I", "-P", "-L", "-d", "-a", "-E", "-C", "-c"}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=")
SUBSTITUTION = re.compile(r"\$\(.*\)|`.*`", re.DOTALL)
NAMES = re.compile(r"\b(git|gh)\b")
DEPTH = 4
PROGRAMS = {"git", "gh", "eval", "watch"} | SHELLS | SHELL_C
# A word of `findings` that names why the hook cannot read a command that names `git` or `gh`.
UNREADABLE = "unreadable:"
WHY = {
    "unclosed": "a quote, a backquote, `$(` or `${` is not closed. Close it, or pass text through a file "
    "(`git commit -F <file>`, `gh ... --body-file <file>`) or a quoted here-document (`<<'EOF'`)",
    "pipe": "it pipes commands into a shell. Run them directly, or with `bash -c '...'` or a quoted here-document "
    "(`bash <<'EOF'`)",
    "variable": "it keeps `git` or `gh` in a variable, or runs a program from a substitution. Write `git` or `gh` "
    "by name as the program",
    "deep": "it nests `bash -c`, `eval`, here-documents and substitutions too deep. Run the inner command directly",
}


class Unreadable(ValueError):
    """Text that Bash would read another way than the hook, or not at all. Its argument is a key of `WHY`."""


class Command:
    """A simple command: its words without quotes, and what its standard input reads."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.stdin: str | None = None  # the text of a here-document or a here-string
        self.piped = False  # the output of the command before it


class Lexer:
    """Splits shell text into simple commands as Bash does in the forms that run Git: quotes (`$'...'` too), escapes,
    comments, operators, redirections, here-documents, here-strings, and the substitutions `$(...)`, backquotes,
    `<(...)`, `${...}` and `$((...))`, whose commands it collects."""

    def __init__(self, text: str, start: int = 0) -> None:
        self.text, self.pos = text, start
        self.commands = [Command()]
        self.substituted: list[str] = []
        self.word: list[str] | None = None
        self.quoted = False
        self.redirection = ""
        self.heredocs: list[tuple[str, bool, bool, Command]] = []  # delimiter, `<<-`, expanded, command
        self.case = 0

    def read(self, closing: bool = False) -> int:
        """Reads to the end of the text, or with `closing` to the `)` that ends a `$(`. The position after it."""
        text, depth = self.text, 0
        while self.pos < len(text):
            char = text[self.pos]
            if char in " \t\r":
                self.end_word()
                self.pos += 1
            elif char == "\n":
                self.end_word()
                self.control("\n")
                self.pos += 1
                self.here_documents()
            elif char == "#" and self.word is None:
                end = text.find("\n", self.pos)
                self.pos = len(text) if end < 0 else end
            elif char == "\\":
                if not text.startswith("\\\n", self.pos):
                    self.add(text[self.pos + 1 : self.pos + 2], quoted=True)
                self.pos += 2
            elif char == "'":
                end = text.find("'", self.pos + 1)
                if end < 0:
                    raise Unreadable("unclosed")
                self.add(text[self.pos + 1 : end], quoted=True)
                self.pos = end + 1
            elif text.startswith("$$", self.pos):
                self.add("$$")  # the shell's process ID, never the start of `$'` or `${`
                self.pos += 2
            elif text.startswith("$'", self.pos):
                self.pos = self.ansi_c(self.pos + 2)
            elif char == '"' or text.startswith('$"', self.pos):
                self.pos = self.double(self.pos + (2 if char == "$" else 1))
            elif char in "`$" and self.substitution(self.pos):
                end = self.expansion(self.pos)
                self.add(text[self.pos : end])
                self.pos = end
            elif text.startswith(("<(", ">("), self.pos) and self.word is None:
                end = self.expansion(self.pos)
                self.add(text[self.pos : end])
                self.pos = end
            elif text.startswith("((", self.pos) and self.word is None and not self.commands[-1].words:
                end = self.arithmetic(self.pos + 2)
                self.add(text[self.pos : end])
                self.pos = end
            elif char in ";&|()<>":
                operator = next(op for op in OPERATORS if text.startswith(op, self.pos))
                if operator == ")":
                    self.end_word()  # An `esac` right before it ends its `case`.
                    if closing and not depth and not self.case:
                        return self.pos + 1
                self.pos += len(operator)
                if operator in REDIRECTIONS:
                    self.redirect(operator)
                else:
                    self.end_word()
                    depth = depth + 1 if operator == "(" else max(0, depth - 1) if operator == ")" else depth
                    self.control(operator)
            else:
                self.add(char)
                self.pos += 1
        if closing:
            raise Unreadable("unclosed")
        self.end_word()
        self.here_documents()
        return self.pos

    def substitution(self, pos: int) -> bool:
        return self.text[pos] == "`" or self.text.startswith(("$(", "${"), pos)

    def add(self, chars: str, quoted: bool = False) -> None:
        if self.word is None:
            self.word = []
        self.word.append(chars)
        self.quoted |= quoted

    def end_word(self) -> None:
        if self.word is None:
            return
        word, quoted = "".join(self.word), self.quoted
        self.word, self.quoted = None, False
        command = self.commands[-1]
        if self.redirection:
            operator, self.redirection = self.redirection, ""
            if operator in ("<<", "<<-"):
                self.heredocs.append((word, operator == "<<-", not quoted, command))
            elif operator == "<<<":
                command.stdin = word
            return
        if not command.words and word in ("case", "esac"):
            self.case = self.case + 1 if word == "case" else max(0, self.case - 1)
        command.words.append(word)

    def redirect(self, operator: str) -> None:
        if self.word is not None and not self.quoted and "".join(self.word).isdigit():
            self.word = None  # `2>&1`: the descriptor before the operator is no word of the command.
        else:
            self.end_word()
        self.redirection = operator

    def control(self, operator: str) -> None:
        self.redirection = ""
        if self.commands[-1].words or self.commands[-1].stdin is not None:
            self.commands.append(Command())
        self.commands[-1].piped = operator in ("|", "|&")

    def here_documents(self) -> None:
        """Reads the bodies of the here-documents of the line that ended before `pos`."""
        for delimiter, strip, expanded, command in self.heredocs:
            lines = []
            while self.pos < len(self.text):
                end = self.text.find("\n", self.pos)
                end = len(self.text) if end < 0 else end
                line, self.pos = self.text[self.pos : end], end + 1
                if (line.lstrip("\t") if strip else line) == delimiter:
                    break
                lines.append(line)
            command.stdin = "\n".join(lines)
            if expanded:
                self.substituted += Lexer(command.stdin).expansions()
        self.heredocs = []

    def double(self, pos: int) -> int:
        """Reads a double-quoted string from `pos`, after its opening quote. The position after its closing quote."""
        text = self.text
        self.add("", quoted=True)
        while pos < len(text):
            char = text[pos]
            if char == '"':
                return pos + 1
            if char == "\\":
                following = text[pos + 1 : pos + 2]
                if following != "\n":
                    self.add(following if following in '$`"\\' else "\\" + following)
                pos += 2
            elif text.startswith("$$", pos):
                self.add("$$")
                pos += 2
            elif char in "`$" and self.substitution(pos):
                end = self.expansion(pos)
                self.add(text[pos:end])
                pos = end
            else:
                self.add(char)
                pos += 1
        raise Unreadable("unclosed")

    def ansi_c(self, pos: int) -> int:
        """Reads a `$'...'` string from `pos`, after its opening quote, with its escapes. The position after it."""
        text, chars = self.text, []
        while pos < len(text):
            char = text[pos]
            if char == "'":
                self.add("".join(chars), quoted=True)
                return pos + 1
            if char != "\\":
                chars.append(char)
                pos += 1
                continue
            code = re.match(r"x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}", text[pos + 1 :])
            if code:
                value = code.group()
                number = int(value, 8) if value[0] in "01234567" else int(value[1:], 16)
                chars.append(chr(number) if number < 0x110000 else "")
                pos += 1 + len(value)
            else:
                following = text[pos + 1 : pos + 2]
                chars.append({"n": "\n", "t": "\t", "r": "\r", "e": "\x1b", "E": "\x1b"}.get(following, following))
                pos += 2
        raise Unreadable("unclosed")

    def expansion(self, pos: int) -> int:
        """Collects the commands of the substitution or expansion at `pos`. The position after it."""
        text = self.text
        if text.startswith("${", pos):
            end = self.brace(pos + 2)
        elif text.startswith("$((", pos):
            end = self.arithmetic(pos + 3)
        elif text[pos] == "`":
            end, inner = self.backquote(pos + 1)
            self.substituted.append(inner)
        else:  # `$(`, `<(` and `>(`
            end = Lexer(text, pos + 2).read(closing=True)
            self.substituted.append(text[pos + 2 : end - 1])
        return end

    def brace(self, pos: int) -> int:
        """The position after the `}` that ends a `${` whose content starts at `pos`."""
        text = self.text
        while pos < len(text):
            char = text[pos]
            if char == "}":
                return pos + 1
            if char == "\\" or text.startswith("$$", pos):
                pos += 2
            elif char in "`$" and self.substitution(pos):
                pos = self.expansion(pos)
            elif char in "'\"":
                end = text.find(char, pos + 1)
                if end < 0:
                    raise Unreadable("unclosed")
                pos = end + 1
            else:
                pos += 1
        raise Unreadable("unclosed")

    def arithmetic(self, pos: int) -> int:
        """The position after the `))` that ends an arithmetic expression whose content starts at `pos`."""
        text, depth = self.text, 0
        while pos < len(text):
            char = text[pos]
            if text.startswith("$$", pos):
                pos += 2
                continue
            if char in "`$" and self.substitution(pos):
                pos = self.expansion(pos)
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                if not depth:
                    return pos + 2 if text.startswith("))", pos) else pos + 1
                depth -= 1
            pos += 1
        raise Unreadable("unclosed")

    def backquote(self, pos: int) -> tuple[int, str]:
        """The position after the backquote that ends one opened before `pos`, and the command between them."""
        text, chars = self.text, []
        while pos < len(text):
            char = text[pos]
            if char == "`":
                return pos + 1, "".join(chars)
            if char == "\\" and pos + 1 < len(text):
                following = text[pos + 1]
                chars.append(following if following in "`$\\" else "\\" + following)
                pos += 2
            else:
                chars.append(char)
                pos += 1
        raise Unreadable("unclosed")

    def expansions(self) -> list[str]:
        """The commands of the substitutions in the text, read as a here-document body that Bash expands."""
        text = self.text
        while self.pos < len(text):
            if text[self.pos] == "\\" or text.startswith("$$", self.pos):
                self.pos += 2
            elif text[self.pos] in "`$" and self.substitution(self.pos):
                self.pos = self.expansion(self.pos)
            else:
                self.pos += 1
        return self.substituted


def parse(command: str) -> tuple[list[Command], list[str]]:
    """The simple commands of `command`, and the commands of its substitutions."""
    lexer = Lexer(command)
    lexer.read()
    return [simple for simple in lexer.commands if simple.words or simple.stdin is not None], lexer.substituted


def actions(command: str, cwd: str) -> set[str]:
    """The actions of SPEC §6.6 that a shell command takes, in any repository."""
    return {word.partition(AT)[0] for word in findings(command, cwd)} & set(ACTIONS)


def repositories(command: str, cwd: str) -> set[str]:
    """The repositories on GitHub other than the project's that a shell command acts on."""
    return {word.partition(AT)[2] for word in findings(command, cwd) if AT in word and not word.startswith(UNREADABLE)}


def merge_ways(command: str, cwd: str) -> set[str]:
    """How a shell command merges: the names of `METHODS` and `unknown`."""
    return {word.removeprefix(BY).partition(AT)[0] for word in findings(command, cwd) if word.startswith(BY)}


def unreadable(command: str, cwd: str) -> list[str]:
    """Why the hook cannot read a shell command that names `git` or `gh`: keys of `WHY`."""
    return sorted(word.removeprefix(UNREADABLE) for word in findings(command, cwd) if word.startswith(UNREADABLE))


class Reading:
    """What holds across a whole command: whether it names `git` or `gh`, which only such a command can hide, and the
    variables that hold one of them."""

    def __init__(self, command: str) -> None:
        self.names = bool(NAMES.search(command))
        self.hidden: set[str] = set()


def findings(command: str, cwd: str, depth: int = 0, reading: Reading | None = None) -> set[str]:
    """The actions that a shell command takes, how it merges (`BY`), and why the hook cannot read it (`UNREADABLE`)
    when it names `git` or `gh`."""
    if reading is None:
        PLANNED.clear()
        reading = Reading(command)
    if depth > DEPTH:
        return {UNREADABLE + "deep"} if NAMES.search(command) else set()
    try:
        commands, substituted = parse(command)
    except Unreadable as error:
        return {UNREADABLE + str(error)} if NAMES.search(command) else set()
    except RecursionError:
        return {UNREADABLE + "deep"} if NAMES.search(command) else set()

    found: set[str] = set()
    for inner in substituted:
        found |= findings(inner, cwd, depth + 1, reading)
    directory = cwd
    for simple in commands:
        words = simple.words
        start = program(words)
        if words[start : start + 1] in (["cd"], ["pushd"]):
            targets = [word for word in words[start + 1 :] if not word.startswith("-")]
            directory = path_in(directory, targets[0] if targets else "~")
        found |= simple_findings(simple, start, directory, depth, reading)
    return found


def program(words: list[str]) -> int:
    """The index of the program of a simple command, after its keywords, assignments and wrappers such as `env`."""
    index = 0
    while index < len(words):
        if words[index] in KEYWORDS or ASSIGNMENT.match(words[index]):
            index += 1
        elif os.path.basename(words[index]) in WRAPPERS:
            timeout = os.path.basename(words[index]) == "timeout"
            index += 1
            while index < len(words) and (words[index].startswith("-") or ASSIGNMENT.match(words[index])):
                index += 2 if words[index] in WRAPPER_VALUES else 1
            if timeout and index < len(words) and re.fullmatch(r"[0-9.]+[smhd]?", words[index]):
                index += 1
        else:
            break
    return index


def simple_findings(simple: Command, start: int, directory: str, depth: int, reading: Reading) -> set[str]:
    """What a simple command does, `start` being the index of its program. `git` and `gh` count wherever they
    stand."""
    words, found = simple.words, set()
    if reading.names:
        # `G="git -C x"; $G push`, `for g in git; do $g push; done` and `$(command -v git) push` hide the program.
        for word in words:
            name, equals, value = word.partition("=")
            if equals and ASSIGNMENT.match(word) and os.path.basename(value.split(" ")[0]) in ("git", "gh"):
                reading.hidden.add(name.partition("[")[0].removesuffix("+"))
        if words[:1] == ["for"] and words[2:3] == ["in"] and {"git", "gh"} & {os.path.basename(w) for w in words[3:]}:
            reading.hidden.add(words[1])
        variable = re.fullmatch(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", words[start]) if start < len(words) else None
        substituted = start < len(words) and SUBSTITUTION.fullmatch(words[start]) and NAMES.search(words[start])
        if substituted or (variable and variable.group(1) in reading.hidden):
            found.add(UNREADABLE + "variable")
    # Each program reads the words up to the next one, so a command costs time in proportion to its length.
    positions = [index for index, word in enumerate(words) if os.path.basename(word) in PROGRAMS]
    for number, index in enumerate(positions):
        name = os.path.basename(words[index])
        following = positions[number + 1 :]
        if name in ("git", "gh"):
            end = next((at for at in following if os.path.basename(words[at]) in ("git", "gh")), len(words))
            rest = words[index + 1 : end]
            if name == "git":
                found |= git_actions(rest, directory)
            else:
                done = gh_actions(rest, directory, simple.stdin)
                found |= tagged(done, gh_repository(rest, directory)) if done else done
        elif name in SHELLS:
            how, script = shell_input(words[index + 1 : following[0] if following else len(words)])
            if how == "c":
                found |= findings(script, directory, depth + 1, reading)
            elif how == "stdin" and index == start and simple.stdin is not None:
                found |= findings(simple.stdin, directory, depth + 1, reading)
            elif how == "stdin" and index == start and simple.piped and reading.names:
                found.add(UNREADABLE + "pipe")
        elif index == start:
            rest = words[index + 1 :]
            if name == "eval":
                found |= findings(" ".join(rest), directory, depth + 1, reading)
            elif name == "watch" or (name in SHELL_C and "-c" in rest):
                script = rest[rest.index("-c") + 1 :][:1] if name in SHELL_C else [w for w in rest if w[:1] != "-"]
                found |= findings(" ".join(script), directory, depth + 1, reading)
    return found


def shell_input(args: list[str]) -> tuple[str, str]:
    """How a shell started with `args` reads its commands: `c` with the string of `-c`, `stdin`, `file`, or `none`
    when `-n` only checks them."""
    command = stdin = check = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            index += 1
            break
        if arg in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            index += 2
        elif arg.startswith("--"):
            index += 1
        elif len(arg) > 1 and arg[0] in "-+":
            command |= "c" in arg[1:]
            stdin |= "s" in arg[1:]
            check |= arg[0] == "-" and "n" in arg[1:]
            index += 1
        else:
            break
    if check:
        return "none", ""
    if command:
        return "c", args[index] if index < len(args) else ""
    return ("stdin" if stdin or index >= len(args) else "file"), ""


def path_in(directory: str, path: str) -> str:
    """`path` as the shell would read it from `directory`, with the variables of the hook's environment."""
    return os.path.join(directory, os.path.expanduser(os.path.expandvars(path)))


def options(
    args: list[str], takes_value: set[str], command: str = ""
) -> tuple[set[str], list[str], dict[str, list[str]]]:
    """The flags, the other words, and the values of the options in `takes_value`, read as the Git `command` reads
    them when one is named."""
    flags, positional, values = set(), [], {}
    for flag, value in words(args, takes_value, command):
        if flag is None:
            positional.append(value)
            continue
        flags.add(flag)
        if value is not None:
            values.setdefault(flag, []).append(value)
    return flags, positional, values


def last(args: list[str], takes_value: set[str], names: set[str], command: str = "") -> tuple[str | None, str | None]:
    """The last of the flags `names` in `args` with its value, as Git takes the last of options that exclude each
    other: `(None, None)` without any."""
    found = (None, None)
    for flag, value in words(args, takes_value, command):
        if flag in names:
            found = (flag, value)
    return found


def words(args: list[str], takes_value: set[str], command: str = "") -> list[tuple[str | None, str | None]]:
    """The words of `args` in order: each flag with its value or `None`, each other word as `(None, word)`."""
    optional, longs = OPTIONAL_VALUES.get(command, set()), LONG_OPTIONS.get(command, "").split()
    found: list[tuple[str | None, str | None]] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            found += [(None, word) for word in args[index + 1 :]]
            break
        name, has_value, value = arg.partition("=")
        if name.startswith("--") and name[2:] not in longs:
            matches = [long for long in longs if long.startswith(name[2:])]
            if len(matches) == 1:
                name = "--" + matches[0]
                arg = name + has_value + value
        if arg.startswith("--") and has_value:
            found.append((name, value))
        elif arg in takes_value:
            found.append((arg, args[index + 1] if index + 1 < len(args) else ""))
            index += 1
        elif arg.startswith("--"):
            found.append((arg, None))
        elif arg.startswith("-") and len(arg) > 1:
            for position, letter in enumerate(arg[1:], 2):
                short, rest = "-" + letter, arg[position:]
                if short in takes_value:
                    if not rest and index + 1 < len(args):
                        index += 1
                        rest = args[index]
                    found.append((short, rest))
                    break
                if short in optional:
                    found.append((short, rest or None))
                    break
                found.append((short, None))
        else:
            found.append((None, arg))
        index += 1
    return found


# Git


GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"}
OPTIONAL_VALUES = {"merge": {"-S"}, "pull": {"-r", "-S"}, "rebase": {"-S"}, "commit": {"-S", "-u"},
                   "cherry-pick": {"-S"}, "revert": {"-S"}, "am": {"-S", "-C", "-p"}}
"""The short options of a Git command that take the rest of their word as a value when it has one."""
FALSE = {"", "false", "no", "off", "0"}
"""The values that Git reads as false, in any case."""
LONG_OPTIONS = {
    "merge": "abort allow-unrelated-histories autostash cleanup commit continue edit ff ff-only file gpg-sign "
             "into-name log message no-abort no-allow-unrelated-histories no-autostash no-cleanup no-commit "
             "no-continue no-edit no-ff no-gpg-sign no-into-name no-log no-message no-overwrite-ignore no-progress "
             "no-quiet no-quit no-rerere-autoupdate no-signoff no-squash no-stat no-strategy no-strategy-option "
             "no-summary no-verbose no-verify no-verify-signatures overwrite-ignore progress quiet quit "
             "rerere-autoupdate signoff squash stat strategy strategy-option summary verbose verify "
             "verify-signatures",
    "pull": "all allow-unrelated-histories append autostash cleanup commit deepen depth dry-run edit ff ff-only "
            "force gpg-sign ipv4 ipv6 jobs keep log negotiation-tip no-all no-allow-unrelated-histories no-append "
            "no-autostash no-cleanup no-commit no-deepen no-depth no-dry-run no-edit no-ff no-force no-gpg-sign "
            "no-ipv4 no-ipv6 no-jobs no-keep no-log no-negotiation-tip no-progress no-prune no-quiet no-rebase "
            "no-recurse-submodules no-server-option no-set-upstream no-shallow-exclude no-shallow-since "
            "no-show-forced-updates no-signoff no-squash no-stat no-strategy no-strategy-option no-summary no-tags "
            "no-update-shallow no-upload-pack no-verbose no-verify no-verify-signatures progress prune quiet "
            "rebase recurse-submodules refmap server-option set-upstream shallow-exclude shallow-since "
            "show-forced-updates signoff squash stat strategy strategy-option summary tags unshallow "
            "update-shallow upload-pack verbose verify verify-signatures",
    "push": "all atomic branches delete dry-run exec follow-tags force force-if-includes force-with-lease ipv4 "
            "ipv6 mirror no-all no-atomic no-branches no-delete no-dry-run no-exec no-follow-tags no-force "
            "no-force-if-includes no-force-with-lease no-mirror no-porcelain no-progress no-prune no-push-option "
            "no-quiet no-receive-pack no-recurse-submodules no-repo no-set-upstream no-signed no-tags no-thin "
            "no-verbose no-verify porcelain progress prune push-option quiet receive-pack recurse-submodules repo "
            "set-upstream signed tags thin verbose verify",
    "rebase": "abort allow-empty-message apply autosquash autostash committer-date-is-author-date continue "
              "edit-todo empty exec ff force-rebase fork-point gpg-sign ignore-date ignore-whitespace interactive "
              "keep-base keep-empty merge no-allow-empty-message no-autosquash no-autostash "
              "no-committer-date-is-author-date no-exec no-ff no-force-rebase no-fork-point no-gpg-sign "
              "no-ignore-date no-ignore-whitespace no-keep-base no-keep-empty no-onto no-preserve-merges no-quiet "
              "no-reapply-cherry-picks no-rebase-merges no-rerere-autoupdate no-reschedule-failed-exec "
              "no-reset-author-date no-root no-signoff no-stat no-strategy no-strategy-option no-update-refs "
              "no-verbose no-verify no-whitespace onto preserve-merges quiet quit reapply-cherry-picks "
              "rebase-merges rerere-autoupdate reschedule-failed-exec reset-author-date root show-current-patch "
              "signoff skip stat strategy strategy-option update-refs verbose verify whitespace",
    "branch": "abbrev all color column contains copy create-reflog delete edit-description force format "
              "ignore-case list merged move no-abbrev no-color no-column no-contains no-copy no-create-reflog "
              "no-delete no-edit-description no-force no-format no-ignore-case no-list no-merged no-move "
              "no-omit-empty no-points-at no-quiet no-recurse-submodules no-set-upstream no-set-upstream-to "
              "no-show-current no-sort no-track no-unset-upstream no-verbose omit-empty points-at quiet "
              "recurse-submodules remotes set-upstream set-upstream-to show-current sort track unset-upstream "
              "verbose with without",
    "tag": "annotate cleanup color column contains create-reflog delete edit file force format ignore-case list "
           "local-user merged message no-annotate no-cleanup no-color no-column no-contains no-create-reflog "
           "no-edit no-file no-force no-format no-ignore-case no-local-user no-merged no-omit-empty no-points-at "
           "no-sign no-sort omit-empty points-at sign sort trailer verify with without",
    "checkout": "conflict detach force guess ignore-other-worktrees ignore-skip-worktree-bits merge no-conflict "
                "no-detach no-force no-guess no-ignore-other-worktrees no-ignore-skip-worktree-bits no-merge "
                "no-orphan no-overlay no-overwrite-ignore no-patch no-pathspec-file-nul no-pathspec-from-file "
                "no-progress no-quiet no-recurse-submodules no-track orphan ours overlay overwrite-ignore patch "
                "pathspec-file-nul pathspec-from-file progress quiet recurse-submodules theirs track",
    "switch": "conflict create detach discard-changes force force-create guess ignore-other-worktrees merge "
              "no-conflict no-create no-detach no-discard-changes no-force no-force-create no-guess "
              "no-ignore-other-worktrees no-merge no-orphan no-overwrite-ignore no-progress no-quiet "
              "no-recurse-submodules no-track orphan overwrite-ignore progress quiet recurse-submodules track",
    "reset": "hard intent-to-add keep merge mixed no-intent-to-add no-patch no-pathspec-file-nul "
             "no-pathspec-from-file no-quiet no-recurse-submodules no-refresh patch pathspec-file-nul "
             "pathspec-from-file quiet recurse-submodules refresh soft",
    "update-ref": "create-reflog deref no-create-reflog no-deref no-stdin stdin",
    "commit": "ahead-behind all allow-empty allow-empty-message amend author branch cleanup date dry-run edit file "
              "fixup gpg-sign include interactive long message no-ahead-behind no-all no-allow-empty "
              "no-allow-empty-message no-amend no-author no-branch no-cleanup no-date no-dry-run no-edit no-file "
              "no-fixup no-gpg-sign no-include no-interactive no-long no-message no-null no-only no-patch "
              "no-pathspec-file-nul no-pathspec-from-file no-porcelain no-post-rewrite no-quiet no-reedit-message "
              "no-reset-author no-reuse-message no-short no-signoff no-squash no-status no-template "
              "no-untracked-files no-verbose no-verify null only patch pathspec-file-nul pathspec-from-file "
              "porcelain post-rewrite quiet reedit-message reset-author reuse-message short signoff squash status "
              "template trailer untracked-files verbose verify",
    "replace": "convert-graft-file delete edit force format graft list no-force no-format no-raw raw",
    "cherry-pick": "abort allow-empty allow-empty-message cleanup commit continue edit empty ff gpg-sign "
                   "keep-redundant-commits mainline no-allow-empty no-allow-empty-message no-cleanup no-commit "
                   "no-edit no-ff no-gpg-sign no-keep-redundant-commits no-mainline no-rerere-autoupdate no-signoff "
                   "no-strategy no-strategy-option quit rerere-autoupdate signoff skip strategy strategy-option",
    "revert": "abort cleanup commit continue edit gpg-sign mainline no-cleanup no-commit no-edit no-gpg-sign "
              "no-mainline no-reference no-rerere-autoupdate no-signoff no-strategy no-strategy-option quit "
              "reference rerere-autoupdate signoff skip strategy strategy-option",
    "fetch": "all append atomic auto-gc auto-maintenance deepen depth dry-run filter force ipv4 ipv6 jobs keep "
             "multiple negotiate-only negotiation-tip no-all no-append no-atomic no-auto-gc no-auto-maintenance "
             "no-deepen no-depth no-dry-run no-filter no-force no-jobs no-keep no-multiple no-negotiate-only "
             "no-negotiation-tip no-porcelain no-prefetch no-progress no-prune no-prune-tags no-quiet "
             "no-recurse-submodules no-recurse-submodules-default no-server-option no-set-upstream "
             "no-shallow-exclude no-shallow-since no-show-forced-updates no-stdin no-submodule-prefix no-tags "
             "no-update-head-ok no-update-shallow no-upload-pack no-verbose no-write-commit-graph "
             "no-write-fetch-head porcelain prefetch progress prune prune-tags quiet recurse-submodules "
             "recurse-submodules-default refetch refmap server-option set-upstream shallow-exclude shallow-since "
             "show-forced-updates stdin submodule-prefix tags unshallow update-head-ok update-shallow upload-pack "
             "verbose write-commit-graph write-fetch-head",
    "am": "3way abort allow-empty binary committer-date-is-author-date continue directory empty exclude gpg-sign "
          "ignore-date ignore-space-change ignore-whitespace include interactive keep keep-cr keep-non-patch "
          "message-id no-3way no-binary no-committer-date-is-author-date no-directory no-exclude no-gpg-sign "
          "no-ignore-date no-ignore-space-change no-ignore-whitespace no-include no-interactive no-keep no-keep-cr "
          "no-keep-non-patch no-message-id no-patch-format no-quiet no-rebasing no-reject no-rerere-autoupdate "
          "no-resolvemsg no-scissors no-signoff no-utf8 no-verify no-whitespace patch-format quiet quit quoted-cr "
          "rebasing reject rerere-autoupdate resolved resolvemsg retry scissors show-current-patch signoff skip utf8 "
          "verify whitespace",
}
"""The long options of the Git commands that the hook reads, without `--`, as Git 2.47 lists them with
`git <command> --git-completion-helper-all`. Git takes an unambiguous prefix of one for the option."""


def git_actions(args: list[str], directory: str) -> set[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        if args[index] in HELP:
            return set()
        if args[index] == "-C" and index + 1 < len(args):
            directory = path_in(directory, args[index + 1])
        index += 2 if args[index] in GIT_VALUES else 1
    if index >= len(args):
        return set()
    command = args[index]
    if command not in ("push", "merge", "pull", "fetch", "worktree", *REWRITE_VALUES, *COMMITS, "filter-branch",
                       "filter-repo", "replace"):
        return set()
    rest = args[index + 1 :]
    if rest[:1] in (["--help"], ["-h"]):
        # Git shows the help or the usage for either as the first word after the command, and only there.
        return set()
    if command == "push":
        found = push_actions(rest, directory)
        return tagged(found, push_repository(rest, directory)) if found else found
    if command in ("merge", "pull"):
        found = merge_actions(command, rest, directory)
    elif command == "fetch":
        found = fetch_actions(rest, directory)
    elif command == "worktree":
        found = worktree_actions(rest, directory)
    else:
        found = changed(rewritten(command, rest, directory), directory)
    if found and not of_project(directory):
        return set()
    return tagged(found, directory_repository(directory)) if found & set(ACTIONS) else found


def of_project(directory: str) -> bool:
    """Whether the repository at `directory` is the project's or one in it, by the Git directory that its worktrees
    share. Where Git cannot tell, as for a directory that the command creates, a directory outside the project and
    outside `$CREW_WT_DIR` holds none of the project's, and any other does. Without `CREW_PROJECT` every repository
    counts as the project's."""
    project = os.environ.get("CREW_PROJECT", "")
    if not project:
        return True
    common = git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        return inside(os.path.realpath(project), common)
    if "$" in directory or planned(directory) is not None:
        return True
    roots = (project, os.environ.get("CREW_WT_DIR", ""))
    return any(inside(os.path.realpath(root), directory) for root in roots if root)


def changed(targets: list[str], directory: str) -> set[str]:
    """`rewrite` when a branch or tag of `targets` is not a run's scratch, and `OUTSIDE` with each scratch branch
    outside the attempt of `directory`."""
    found, space = set(), None
    for target in targets:
        branch = target.removeprefix("refs/heads/")
        if not branch.startswith(SCRATCH):
            found.add("rewrite")
            continue
        space = namespace(directory) if space is None else space
        if not owns(space, branch):
            found.add(OUTSIDE + branch)
    return found


def namespace(directory: str) -> str:
    """The namespace of the attempt whose branch is checked out in `directory`, `crew-tmp/<run id>/<n>`, or empty. The
    attempt's branches lie under it, `crew-tmp/<run id>/<n>/main` among them."""
    parts = current_branch(directory).split("/")
    return "/".join(parts[:3]) if len(parts) >= 3 and parts[0] + "/" == SCRATCH and all(parts[1:3]) else ""


def owns(space: str, branch: str) -> bool:
    return bool(space) and (branch == space or branch.startswith(space + "/"))


MERGE_VALUES = {
    "merge": {"-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option", "--into-name"},
    "pull": {"-s", "--strategy", "-X", "--strategy-option", "--depth", "--deepen", "--shallow-since",
             "--shallow-exclude", "-j", "--jobs", "--upload-pack", "-o", "--server-option", "--negotiation-tip"},
}


def merge_actions(command: str, args: list[str], directory: str) -> set[str]:
    """`pull` for a fast-forward of the current branch to its own remote branch: `git pull --ff-only` without another
    branch, and `git merge --ff-only` of `@{u}` or `<remote>/<branch>`. `rewrite` for `git pull --rebase` without
    another branch, which replaces the branch's own commits. `merge` for any other merge into it, a `git pull` that
    can make a merge commit included, with how it merges (`BY`), read from its flags alone: Git's configuration can
    change what a merge without them does. A merge into a branch under crew-tmp/ is no action."""
    flags, positional, _ = options(args, MERGE_VALUES[command], command)
    if flags & {"--abort", "--quit", "--dry-run"}:
        return set()
    branch = current_branch(directory)
    if branch.startswith(SCRATCH):
        return set()
    if "--continue" in flags:
        return {"merge"}
    fast_forward = last(args, MERGE_VALUES[command], {"--ff", "--no-ff", "--ff-only"}, command)[0]
    squash = last(args, MERGE_VALUES[command], {"--squash", "--no-squash"}, command)[0] == "--squash"
    if command == "pull":
        sources = {spec.lstrip("+").partition(":")[0].removeprefix("refs/heads/") for spec in positional[1:]}
        flag, value = last(args, MERGE_VALUES[command], {"-r", "--rebase", "--no-rebase"}, command)
        rebase = flag in ("-r", "--rebase") and (value is None or value.lower() not in FALSE)
        if sources <= {branch} and rebase:
            return {"rewrite"}
        if sources <= {branch} and fast_forward == "--ff-only" and not squash:
            return {"pull"}
        if rebase:
            return {"merge", BY + ("squash" if squash else "rebase")}
    elif fast_forward == "--ff-only" and positional and all(upstream(directory, name, branch) for name in positional):
        return {"pull"}
    if squash:
        return {"merge", BY + "squash"}
    if fast_forward == "--ff-only":
        return {"merge", BY + "fast-forward"}
    return {"merge", BY + ("merge" if fast_forward == "--no-ff" else "unknown")}


def upstream(directory: str, name: str, branch: str) -> bool:
    """Whether `name` is the remote branch of `branch`: `@{u}`, `@{upstream}` or `<remote>/<branch>`."""
    if name.removeprefix(branch) in ("@{u}", "@{upstream}"):
        return True
    remote, slash, rest = name.removeprefix("refs/remotes/").partition("/")
    return bool(slash) and rest == branch and remote in remotes(directory)


FETCH_VALUES = {"--depth", "--deepen", "--shallow-since", "--shallow-exclude", "-j", "--jobs", "--upload-pack", "-o",
                "--server-option", "--negotiation-tip", "--refmap", "--submodule-prefix", "--filter"}


def fetch_actions(args: list[str], directory: str) -> set[str]:
    """`pull` for a fetch into a branch from the branch of that name on a remote of the checkout, without force.
    `rewrite` for another fetch that changes a branch or tag outside crew-tmp/, and `OUTSIDE` for one that writes
    any local branch or tag that the attempt of `directory` does not own. A fetch without a destination, or into
    remote-tracking branches, writes none."""
    flags, positional, _ = options(args, FETCH_VALUES, "fetch")
    if flags & {"--dry-run", "--negotiate-only"}:
        return set()
    force = bool(flags & {"-f", "--force"})
    found = set()
    if flags & {"-P", "--prune-tags"}:
        found.add("rewrite")
    if flags & {"-t", "--tags"}:
        found.add("rewrite" if force else OUTSIDE + "refs/tags/*")
    if "--stdin" in flags:
        found.add("rewrite")
    if flags & {"--all", "--multiple"} or not positional:
        return found
    remote, refspecs = positional[0], positional[1:]
    while refspecs:
        refspec, refspecs = refspecs[0], refspecs[1:]
        if refspec == "tag" and refspecs:
            refspec, refspecs = f"refs/tags/{refspecs[0]}:refs/tags/{refspecs[0]}", refspecs[1:]
        if refspec.startswith("^"):
            continue
        forced = force or refspec.startswith("+")
        source, _, destination = refspec.lstrip("+").partition(":")
        if not destination or destination.startswith("refs/remotes/"):
            continue
        if destination.startswith("refs/") and not destination.startswith(("refs/heads/", "refs/tags/")):
            continue
        if "*" in destination:
            found.add("rewrite")
            continue
        if destination.startswith("refs/tags/") or tag(directory, destination, destination):
            name = "refs/tags/" + destination.removeprefix("refs/tags/")
            found.add("rewrite" if exists(directory, name) else OUTSIDE + name)
            continue
        branch = destination.removeprefix("refs/heads/")
        if branch.startswith(SCRATCH):
            found |= changed([branch], directory)
        elif not exists(directory, f"refs/heads/{branch}"):
            found.add(OUTSIDE + branch)
        elif forced or source.removeprefix("refs/heads/") != branch or remote not in remotes(directory):
            found.add("rewrite")
        else:
            found.add("pull")
    return found


WORKTREE_VALUES = {"add": {"-b", "-B", "--reason"}, "lock": {"--reason"}, "prune": {"--expire"}}
LONG_OPTIONS["worktree add"] = ("checkout detach force guess-remote lock no-checkout no-detach no-force no-guess-remote "
                                "no-lock no-orphan no-quiet no-reason no-track orphan quiet reason track")
LONG_OPTIONS["worktree prune"] = "dry-run expire no-dry-run no-expire no-verbose verbose"


# The worktrees that `git worktree add` creates earlier in the command being read, by real path, with the branch each
# checks out (empty for a detached HEAD). A later command in such a worktree runs where nothing exists yet.
PLANNED: dict[str, str] = {}


def planned(directory: str) -> str | None:
    """The branch of a worktree that the command creates at `directory` or above it, or None."""
    path = os.path.realpath(directory)
    while path not in PLANNED and os.path.dirname(path) != path and not os.path.exists(path):
        path = os.path.dirname(path)
    return PLANNED.get(path) if not os.path.exists(path) else None


def worktree_actions(args: list[str], directory: str) -> set[str]:
    """`rewrite` for `git worktree add -B` of a branch outside crew-tmp/ that exists. `OUTSIDE` for what an attempt
    does not own: a worktree outside its directory, a branch outside its own, and a change other than adding or
    removing a worktree, `list` and `prune --dry-run` aside."""
    command, rest = (args[0], args[1:]) if args else ("", [])
    flags, positional, values = options(rest, WORKTREE_VALUES.get(command, set()), f"worktree {command}")
    if command in ("", "list") or command == "prune" and flags & {"-n", "--dry-run"}:
        return set()
    space = namespace(directory)
    if command not in ("add", "remove"):
        return {OUTSIDE + f"git worktree {command}"}
    found = set()
    path = positional[0] if positional else ""
    if not within(attempt_directory(space), path_in(directory, path)):
        found.add(OUTSIDE + path)
    if command == "remove":
        return found
    created = last(rest, WORKTREE_VALUES["add"], {"-b", "-B"}, "worktree add")
    if created[0]:
        branch = created[1] or ""
    elif flags & {"-d", "--detach"}:
        branch = ""
    elif len(positional) < 2:
        branch = os.path.basename(os.path.normpath(path))  # Git checks out or creates the branch of that name.
    elif exists(directory, f"refs/heads/{positional[1]}") or not exists(directory, f"{positional[1]}^{{commit}}"):
        branch = positional[1]  # A branch, or one that Git creates from the remote-tracking branch of that name.
    else:
        branch = ""
    PLANNED[os.path.realpath(path_in(directory, path))] = branch
    if created[0] == "-B" and exists(directory, f"refs/heads/{branch}"):
        return found | changed([branch], directory)
    return found if not branch or owns(space, branch) else found | {OUTSIDE + branch}


def attempt_directory(space: str) -> str:
    """The directory of the attempt of `space`, `$CREW_WT_DIR/<run id>/<n>`, or empty."""
    root = os.environ.get("CREW_WT_DIR", "")
    return os.path.realpath(os.path.join(root, *space.split("/")[1:])) if root and space else ""


def within(root: str, path: str) -> bool:
    """Whether `path` lies below `root`."""
    return bool(root) and os.path.realpath(path) != root and inside(root, path)


def remotes(directory: str) -> list[str]:
    return (git(directory, "remote") or "").split()


PUSH_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


def push_actions(args: list[str], directory: str) -> set[str]:
    flags, positional, _ = options(args, PUSH_VALUES, "push")
    if flags & {"-n", "--dry-run"}:
        return set()
    found = set()
    if flags & {"-f", "--force", "--force-with-lease", "--force-if-includes"}:
        found.add("force-push")
    if flags & {"--tags", "--follow-tags"}:
        found.add("push-tags")
    if flags & {"--prune"}:
        found.add("delete-remote")
    if "--mirror" in flags:
        return found | {"push", "push-new", "force-push", "push-tags", "delete-remote"}
    remote, refspecs = (positional[0], positional[1:]) if positional else ("", [])
    if flags & {"-d", "--delete"}:
        return found | {"delete-remote"}
    if flags & {"--all", "--branches"}:
        found |= {"push", "push-new"}
    elif not refspecs and "--tags" not in flags:
        refspecs = ["HEAD"]
    for refspec in refspecs:
        if refspec.startswith("^"):
            continue
        if refspec.startswith("+"):
            found.add("force-push")
            refspec = refspec[1:]
        source, colon, destination = refspec.partition(":")
        if colon and not source:
            found.add("delete-remote")
            continue
        if not colon:
            destination = current_branch(directory) if source == "HEAD" else source
        if not destination:
            found |= {"push", "push-new"}
        elif tag(directory, source, destination):
            found.add("push-tags")
        else:
            found |= remote_branch(directory, remote, destination.removeprefix("refs/heads/"))
    return found


def push_repository(args: list[str], directory: str) -> str:
    """The `owner/repo` of the repository on GitHub that `git push` pushes to, or empty."""
    _, positional, values = options(args, PUSH_VALUES, "push")
    remote = (values.get("--repo") or [""])[-1] or (positional[0] if positional else "") or "origin"
    if remote in remotes(directory):
        return repository_key(git(directory, "remote", "get-url", "--push", remote) or "")
    return repository_key(remote)


def tag(directory: str, source: str, destination: str) -> bool:
    if source.startswith("refs/tags/") or destination.startswith("refs/tags/"):
        return True
    if source.startswith("refs/") or destination.startswith("refs/"):
        return False
    return exists(directory, f"refs/tags/{source}") and not exists(directory, f"refs/heads/{source}")


def remote_branch(directory: str, remote: str, branch: str) -> set[str]:
    """`push` for a branch that the remote has, `push-new` for one it lacks, both when the hook cannot tell. It
    takes the remote-tracking branch of the last fetch as what the remote has."""
    remote = remote or "origin"
    if remote not in remotes(directory):
        return {"push", "push-new"}
    return {"push"} if exists(directory, f"refs/remotes/{remote}/{branch}") else {"push-new"}


# Commands that make commits on the current branch, with the options that take a value.
COMMITS = {
    "commit": {"-m", "--message", "-F", "--file", "-C", "--reuse-message", "-c", "--reedit-message", "--fixup",
               "--squash", "--author", "--date", "-t", "--template", "--cleanup", "--trailer", "--pathspec-from-file"},
    "cherry-pick": {"-m", "--mainline", "--strategy", "-X", "--strategy-option", "--cleanup"},
    "revert": {"-m", "--mainline", "--strategy", "-X", "--strategy-option", "--cleanup"},
    "am": {"--patch-format", "--directory", "--exclude", "--include", "--whitespace", "--resolvemsg", "--quoted-cr",
           "--empty"},
}
# The flags of a command of `COMMITS` with which it makes no commit and moves no branch.
NO_COMMIT = {"--dry-run", "-n", "--no-commit", "--quit", "--show-current-patch"}

REWRITE_VALUES = {
    "rebase": {"--onto", "-x", "--exec", "-s", "--strategy", "-X", "--strategy-option", "-C"},
    "branch": {"-u", "--set-upstream-to", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
               "--format", "--sort", "--column"},
    "tag": {"-m", "--message", "-F", "--file", "-u", "--local-user", "--format", "--sort", "--contains",
            "--no-contains", "--points-at", "--merged", "--no-merged", "--cleanup", "--column"},
    "checkout": {"-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"},
    "switch": {"-c", "--create", "-C", "--force-create", "--orphan", "--conflict"},
    "reset": {"--pathspec-from-file"},
    "update-ref": {"-m"},
}


def rewritten(command: str, args: list[str], directory: str) -> list[str]:
    """The branches and tags (as `refs/tags/...`) that a Git command changes other than by creating them. An empty
    name stands for one the hook cannot tell."""
    flags, positional, values = options(args, {**REWRITE_VALUES, **COMMITS}.get(command, set()), command)

    def current() -> str:
        return current_branch(directory)

    if command in COMMITS:
        # `-n` of `git commit` and `git am` is `--no-verify`, which still commits.
        if flags & (NO_COMMIT - ({"-n"} if command in ("commit", "am") else set())):
            return []
        # A commit on a detached HEAD moves no branch. A directory that Git cannot read names one the hook cannot tell.
        branch = current()
        if branch or planned(directory) == "":
            return [branch] if branch else []
        return [""] if git(directory, "rev-parse", "--verify", "--quiet", "HEAD") is None else []
    if command == "rebase":
        if flags & {"--abort", "--quit", "--show-current-patch"}:
            return []
        if flags & {"--continue", "--skip", "--edit-todo"}:
            return [rebasing_branch(directory)]
        return [positional[1]] if len(positional) > 1 else [current()]
    if command == "reset":
        # Paths after the commit, or after `--`, reset only the index.
        paths = args[args.index("--") + 1 :] if "--" in args else []
        if paths or len(positional) != 1 or flags & {"-p", "--patch", "--pathspec-from-file"}:
            return []
        target = git(directory, "rev-parse", "--verify", "--quiet", f"{positional[0]}^{{commit}}")
        return [current()] if target and target != git(directory, "rev-parse", "HEAD") else []
    if command == "branch":
        if flags & {"-r", "--remotes"}:
            return []
        if flags & {"-d", "-D", "--delete"}:
            return positional
        if flags & {"-m", "-M", "--move"}:
            renamed = [positional[0]] if len(positional) > 1 else [current()]
            return renamed + [name for name in positional[1:2] if exists(directory, f"refs/heads/{name}")]
        if flags & {"-c", "-C", "--copy"} or flags & {"-f", "--force"}:
            target = (positional[-1] if flags & {"-c", "-C", "--copy"} else positional[0]) if positional else ""
            return [target] if target and exists(directory, f"refs/heads/{target}") else []
        return []
    if command == "tag":
        if flags & {"-d", "--delete"}:
            return [f"refs/tags/{name}" for name in positional]
        if flags & {"-f", "--force"} and positional and exists(directory, f"refs/tags/{positional[0]}"):
            return [f"refs/tags/{positional[0]}"]
        return []
    if command in ("checkout", "switch"):
        created = values.get("-B", []) + values.get("-C", []) + values.get("--force-create", [])
        return [name for name in created if exists(directory, f"refs/heads/{name}")]
    if command == "update-ref":
        if "--stdin" in flags:
            return [""]
        ref = positional[0] if positional else ""
        if ref == "HEAD":
            return [current()]
        if flags & {"-d"} or exists(directory, ref):
            return [ref]
        return []
    if command in ("filter-branch", "filter-repo"):
        return [""]
    if command == "replace":
        return [] if flags & {"-l", "--list"} or not positional else [""]
    return []


def current_branch(directory: str) -> str:
    """The branch checked out in `directory`, the one being rebased, that of a worktree the command creates there,
    or empty."""
    branch = git(directory, "symbolic-ref", "--quiet", "--short", "HEAD") or rebasing_branch(directory)
    return branch.strip() or planned(directory) or ""


def rebasing_branch(directory: str) -> str:
    for state in ("rebase-merge", "rebase-apply"):
        path = git(directory, "rev-parse", "--path-format=absolute", "--git-path", f"{state}/head-name")
        if path:
            try:
                with open(path.strip()) as file:
                    return file.read().strip().removeprefix("refs/heads/")
            except OSError:
                continue
    return ""


def exists(directory: str, ref: str) -> bool:
    return bool(ref) and git(directory, "rev-parse", "--verify", "--quiet", ref) is not None


def git(directory: str, *args: str) -> str | None:
    """The output of a Git command that reads, or None when it fails."""
    try:
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", directory, *args],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


# GitHub CLI


PR = {
    "create": {"pr-open"},
    "new": {"pr-open"},
    "edit": {"pr-edit"},
    "ready": {"pr-edit"},
    "lock": {"pr-edit"},
    "unlock": {"pr-edit"},
    "close": {"pr-close"},
    "reopen": {"pr-close"},
    "merge": {"pr-merge"},
    "comment": {"comment"},
    "review": {"review"},
    "update-branch": {"push"},
}
ISSUE = {"create", "new", "edit", "close", "reopen", "comment", "delete", "transfer", "pin", "unpin", "lock", "unlock",
         "develop"}
OTHER = {
    "release": {"create", "edit", "delete", "upload", "delete-asset"},
    "label": {"create", "edit", "delete", "clone"},
    "repo": {"create", "edit", "delete", "archive", "unarchive", "rename", "fork", "deploy-key", "autolink"},
    "workflow": {"run", "enable", "disable"},
    "run": {"cancel", "rerun", "delete"},
    "secret": {"set", "delete", "remove"},
    "variable": {"set", "delete", "remove"},
    "cache": {"delete"},
    "gist": {"create", "new", "edit", "delete", "rename"},
    "project": {"create", "edit", "delete", "close", "copy", "link", "unlink", "mark-template", "item-add",
                "item-create", "item-edit", "item-delete", "item-archive", "field-create", "field-delete"},
}


PR_MERGE_VALUES = {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
                   "--match-head-commit"}
PR_MERGE_WAYS = {"-m": "merge", "--merge": "merge", "-s": "squash", "--squash": "squash", "-r": "rebase",
                 "--rebase": "rebase"}


def gh_actions(args: list[str], directory: str, stdin: str | None = None) -> set[str]:
    """The actions of a `gh` command with `args`. `stdin` is the here-document or here-string it reads."""
    while args and args[0].startswith("-"):
        if args[0] in HELP:
            return set()
        args = args[2:] if args[0] in ("-R", "--repo") else args[1:]
    if not args:
        return set()
    group, rest = args[0], args[1:]
    if rest[:1] and rest[0] in HELP:
        return set()
    if group == "api":
        return api_actions(rest, directory, stdin)
    flags, positional, _ = options(rest, {"-R", "--repo"})
    command = positional[0] if positional else ""
    if command and rest[rest.index(command) + 1 :][:1] in (["--help"], ["-h"]):
        # gh reads either as a flag, and as the value of an option before it: help counts right after the command.
        return set()
    if group == "pr" and command == "merge":
        flags, positional, _ = options(rest, PR_MERGE_VALUES)
    if group == "pr":
        found = set(PR.get(command, set()))
        if command == "merge" and "--disable-auto" not in flags:
            ways = {way for flag, way in PR_MERGE_WAYS.items() if flag in flags}
            found |= {BY + way for way in ways or {"unknown"}}
        if command in ("merge", "close") and flags & {"-d", "--delete-branch"}:
            found.add("delete-remote")
        if command == "comment" and flags & {"--edit-last", "--delete-last"}:
            found = {"threads"} | ({"comment"} if "--create-if-none" in flags else set())
        if command == "update-branch" and "--rebase" in flags:
            found.add("force-push")
        return found
    if group == "issue":
        return {"issue"} if command in ISSUE else set()
    if group == "repo" and command == "sync":
        return sync_actions(rest, directory)
    if command in OTHER.get(group, set()):
        return {"other"} | ({"push-tags"} if (group, command) == ("release", "create") else set())
    return set()


def sync_actions(args: list[str], directory: str) -> set[str]:
    """`gh repo sync` updates a branch on GitHub when it names a repository, and a local branch otherwise: by a
    fast-forward to its own remote branch, which is `pull`, or by a reset with `--force` or from another `--source`,
    which is `rewrite`."""
    flags, positional, values = options(args, {"-R", "--repo", "-b", "--branch", "-s", "--source"})
    force = "--force" in flags
    if positional[1:]:
        return {"push"} | ({"force-push"} if force else set())
    branch = (values.get("-b") or values.get("--branch") or [""])[-1]
    if branch.startswith(SCRATCH):
        return changed([branch], directory)
    return {"rewrite"} if force or flags & {"-s", "--source"} else {"pull"}


def gh_repository(args: list[str], directory: str) -> str:
    """The repository that a `gh` command acts on: the one `-R`, the path of `gh api` or the destination of
    `gh repo sync` names, otherwise that of the directory."""
    named = None
    while args and args[0].startswith("-"):
        if args[0] in ("-R", "--repo") and len(args) > 1:
            named = args[1]
        elif args[0].startswith("--repo="):
            named = args[0].partition("=")[2]
        args = args[2:] if args[0] in ("-R", "--repo") else args[1:]
    group, rest = (args[0], args[1:]) if args else ("", [])
    if group == "api":
        _, positional, _ = options(rest, API_VALUES)
        path = re.sub(r"^(https://api\.github\.com)?/+", "", positional[0] if positional else "")
        found = re.match(r"repos/([^/]+)/([^/]+)/", path)
        if not found or found.groups() == ("{owner}", "{repo}"):
            return directory_repository(directory)
        return named_repository(f"{found.group(1)}/{found.group(2)}", directory)
    takes_value = {"repo": {"-b", "--branch", "-s", "--source"}, "pr": PR_MERGE_VALUES, "issue": PR_MERGE_VALUES}
    _, positional, values = options(rest, {"-R", "--repo"} | takes_value.get(group, set()))
    named = (values.get("-R") or values.get("--repo") or [named])[-1]
    if group == "repo" and positional[:1] == ["sync"] and positional[1:]:
        named = positional[1]
    return directory_repository(directory) if named is None else named_repository(named, directory)


API_VALUES = {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q", "--jq",
              "-t", "--template", "--cache", "--hostname", "-p", "--preview"}
MUTATIONS = {
    "createPullRequest": {"pr-open"},
    "updatePullRequest": {"pr-edit"},
    "convertPullRequestToDraft": {"pr-edit"},
    "markPullRequestReadyForReview": {"pr-edit"},
    "requestReviews": {"pr-edit"},
    "addLabelsToLabelable": {"pr-edit", "issue"},
    "removeLabelsFromLabelable": {"pr-edit", "issue"},
    "addAssigneesToAssignable": {"pr-edit", "issue"},
    "removeAssigneesFromAssignable": {"pr-edit", "issue"},
    "lockLockable": {"pr-edit", "issue"},
    "unlockLockable": {"pr-edit", "issue"},
    "closePullRequest": {"pr-close"},
    "reopenPullRequest": {"pr-close"},
    "mergePullRequest": {"pr-merge"},
    "enablePullRequestAutoMerge": {"pr-merge"},
    "disablePullRequestAutoMerge": {"pr-merge"},
    "enqueuePullRequest": {"pr-merge"},
    "updatePullRequestBranch": {"push"},
    "addComment": {"comment", "issue"},
    "addPullRequestReviewComment": {"comment"},
    "addPullRequestReviewThread": {"comment"},
    "addPullRequestReviewThreadReply": {"comment"},
    "updateIssueComment": {"threads"},
    "deleteIssueComment": {"threads"},
    "updatePullRequestReviewComment": {"threads"},
    "deletePullRequestReviewComment": {"threads"},
    "minimizeComment": {"threads"},
    "unminimizeComment": {"threads"},
    "resolveReviewThread": {"threads"},
    "unresolveReviewThread": {"threads"},
    "addPullRequestReview": {"review"},
    "submitPullRequestReview": {"review"},
    "updatePullRequestReview": {"review"},
    "deletePullRequestReview": {"review"},
    "dismissPullRequestReview": {"review"},
    "createIssue": {"issue"},
    "updateIssue": {"issue"},
    "closeIssue": {"issue"},
    "reopenIssue": {"issue"},
    "deleteIssue": {"issue"},
    "transferIssue": {"issue"},
    "pinIssue": {"issue"},
    "unpinIssue": {"issue"},
    "createRef": {"push-new", "push-tags"},
    "updateRef": {"push", "force-push"},
    "updateRefs": {"push", "force-push"},
    "deleteRef": {"delete-remote"},
    "createCommitOnBranch": {"push"},
    "mergeBranch": {"push"},
}
# Paths under repos/<owner>/<repo>/, with the methods that change something and the actions they take.
ENDPOINTS = (
    (r"pulls", {"POST"}, {"pr-open"}),
    (r"pulls/[^/]+", {"PATCH"}, {"pr-edit"}),
    (r"pulls/[^/]+/merge", {"PUT"}, {"pr-merge"}),
    (r"pulls/[^/]+/update-branch", {"PUT"}, {"push"}),
    (r"pulls/[^/]+/requested_reviewers", {"POST", "DELETE"}, {"pr-edit"}),
    (r"pulls/[^/]+/comments(/[^/]+/replies)?", {"POST"}, {"comment"}),
    (r"pulls/comments/[^/]+", {"PATCH", "DELETE"}, {"threads"}),
    (r"pulls/[^/]+/reviews(/.*)?", {"POST", "PUT", "DELETE"}, {"review"}),
    (r"issues", {"POST"}, {"issue"}),
    (r"issues/[^/]+", {"PATCH"}, {"issue", "pr-edit"}),
    (r"issues/[^/]+/comments", {"POST"}, {"comment", "issue"}),
    (r"issues/comments/[^/]+", {"PATCH", "DELETE"}, {"threads"}),
    (r"issues/[^/]+/(labels|assignees|lock)(/.*)?", {"POST", "PUT", "PATCH", "DELETE"}, {"pr-edit", "issue"}),
    (r"git/refs", {"POST"}, {"push-new", "push-tags"}),
    (r"git/refs/.+", {"PATCH"}, {"push", "force-push"}),
    (r"git/refs/.+", {"DELETE"}, {"delete-remote"}),
    (r"git/tags", {"POST"}, {"push-tags"}),
    (r"merges", {"POST"}, {"push"}),
    (r"contents/.+", {"PUT", "DELETE"}, {"push"}),
)


def api_actions(args: list[str], directory: str, stdin: str | None) -> set[str]:
    flags, positional, values = options(args, API_VALUES)
    endpoint = positional[0] if positional else ""
    fields = dict(
        field.partition("=")[::2]
        for name in ("-f", "--raw-field", "-F", "--field")
        for field in values.get(name, [])
    )
    method = (values.get("-X") or values.get("--method") or [""])[-1].upper()
    method = method or ("POST" if fields or "--input" in flags else "GET")
    path = re.sub(r"^(https://api\.github\.com)?/+", "", endpoint).split("?")[0]

    if path == "graphql":
        query = fields.get("query")
        if query is None or query.startswith("@"):
            query = read_file(directory, (query or "@" + (values.get("--input") or ["-"])[-1])[1:], stdin)
        if query is None:
            return set(GITHUB) | {BY + "unknown"}
        if not re.search(r"\bmutation\b", query):
            return set()
        found = set().union(*(actions for name, actions in MUTATIONS.items() if re.search(rf"\b{name}\b", query)))
        return (found | {BY + way for way in graphql_merges(query, fields)}) or {"other"}

    if method in ("GET", "HEAD"):
        return set()
    repository = re.fullmatch(r"repos/[^/]+/[^/]+/(.+)", path)
    if repository:
        for pattern, methods, found in ENDPOINTS:
            if method in methods and re.fullmatch(pattern, repository.group(1)):
                if pattern == r"pulls/[^/]+" and "state" in fields:
                    return {"pr-close"}
                if pattern == r"issues/[^/]+" and "state" in fields:
                    return {"issue", "pr-close"}
                if pattern == r"git/refs/.+" and method == "PATCH":
                    return {"force-push"} if fields.get("force") == "true" else {"push"}
                if pattern == r"git/refs":
                    return {"push-tags"} if fields.get("ref", "").startswith("refs/tags/") else {"push-new"}
                if pattern == r"pulls/[^/]+/merge":
                    return {"pr-merge", BY + rest_merge(fields, values, directory, stdin)}
                if pattern == r"merges":
                    # GitHub merges `head` into `base` with a merge commit, as a local `git merge --no-ff`.
                    return {"push", BY + "merge"}
                return set(found)
    return {"other"}


def rest_merge(fields: dict, values: dict, directory: str, stdin: str | None) -> str:
    """The `merge_method` of a REST merge, `merge` when it names none as GitHub takes it."""
    if "--input" in values:
        try:
            fields = json.loads(read_file(directory, values["--input"][-1], stdin) or "")
        except ValueError:
            return "unknown"
        if not isinstance(fields, dict):
            return "unknown"
    way = fields.get("merge_method", "merge")
    return way if way in ("merge", "squash", "rebase") else "unknown"


def graphql_merges(query: str, fields: dict) -> set[str]:
    """The `mergeMethod` of each merge in a GraphQL mutation, `MERGE` when it names none as GitHub takes it. A merge
    queue merges by a method of its own, which the hook cannot tell."""
    ways = {"unknown"} if re.search(r"\benqueuePullRequest\b", query) else set()
    if not re.search(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b", query):
        return ways | ({"merge"} if re.search(r"\bmergeBranch\b", query) else set())
    named = re.findall(r"(?<![\w$])mergeMethod\s*:\s*(\$?\w+)", query)
    for name in named:
        value = (fields.get(name[1:], "") if name.startswith("$") else name).lower()
        ways.add(value if value in ("merge", "squash", "rebase") else "unknown")
    if not named:
        ways.add("unknown" if re.search(r"\binput\s*:\s*\$", query) else "merge")
    return ways | ({"merge"} if re.search(r"\bmergeBranch\b", query) else set())


def read_file(directory: str, name: str, stdin: str | None) -> str | None:
    """The content of a file that `gh` reads, `-` being its standard input."""
    if name == "-":
        return stdin
    if not name:
        return None
    try:
        with open(path_in(directory, name)) as file:
            return file.read()
    except OSError:
        return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
        tool = call.get("tool_name") or ""
    except Exception as error:  # A guard that cannot read its input blocks the call.
        print(f"guard.py could not read the hook input: {error}", file=sys.stderr)
        return 2
    if tool.startswith("mcp__") or tool in (*RESOURCE_TOOLS, "REPL"):
        try:
            decision = mcp_decision(call)
        except Exception:  # The error may hold an argument or a server's secrets, so it is not printed.
            print("guard.py could not read the hook input or the managed MCP servers.", file=sys.stderr)
            return 2
    else:
        try:
            reason = reason_to_deny(call)
        except Exception as error:
            print(f"guard.py could not read the hook input: {error}", file=sys.stderr)
            return 2
        decision = ("deny", reason) if reason else None
    if decision:
        verdict, reason = decision
        output = {"hookEventName": "PreToolUse", "permissionDecision": verdict, "permissionDecisionReason": reason}
        json.dump({"hookSpecificOutput": output}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
