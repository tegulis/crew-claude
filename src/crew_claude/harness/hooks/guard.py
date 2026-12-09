#!/usr/bin/env python3
"""PreToolUse hook of the jail (SPEC §5.2). It reads the hook input on stdin and denies:

- an Edit, Write or NotebookEdit by `crew-lead` outside `~/.crew-claude`, so project changes go through a worker;
- an Agent call that sets `model` or `isolation`, so an agent runs on the model of its tier and in the worktree
  that `crew-lead` made;
- a Bash command with a Git or GitHub action (SPEC §6.6) that the project's modes set to `deny`, and every such
  action of a worker, reviewer or judge.

A subagent's hook input carries the subagent's own `agent_type`, so the first rule binds the main thread only.

The actions come from reading the command's words: `git` and `gh` wherever they stand, with `bash -c`, `eval` and
command substitution read again. A command that runs Git or `gh` another way (a script, an alias, a variable, another
tool or interpreter) passes unseen. SPEC §6.6 lists what the hook catches.
"""

import json
import os
import re
import shlex
import subprocess
import sys

LEAD = "crew-lead"
SUBAGENTS = ("crew-worker-", "crew-reviewer-", "crew-judge-")
MEMORY = os.path.realpath(os.path.expanduser("~/.crew-claude"))
MODES_DIR = os.path.join(MEMORY, "git")
SCRATCH = "crew-tmp/"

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
GITHUB = frozenset(ACTIONS) - {"rewrite", "pull", "merge"}
KEY = re.compile(r"[a-z0-9-]+/[a-z0-9._-]+|[A-Za-z0-9_.-]+-[0-9a-f]{8}")


def reason_to_deny(call: dict) -> str | None:
    tool = call.get("tool_name")
    tool_input = call.get("tool_input") or {}

    if tool == "Agent":
        if tool_input.get("model"):
            return "A crew agent runs on the model of its tier. Start it again without `model`."
        if tool_input.get("isolation"):
            return "Crew makes its own worktrees under $CREW_WT_DIR. Start the agent without `isolation`."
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


def inside(root: str, path: str) -> bool:
    return os.path.commonpath([root, os.path.realpath(path)]) == root


# Modes


def git_reason(agent: str, command: str, cwd: str) -> str | None:
    found = actions(command, cwd)
    if not found:
        return None
    named = ", ".join(f"`{action}`" for action in sorted(found))
    if agent.startswith(SUBAGENTS):
        return f"Only crew-lead acts on Git remotes, GitHub and branches outside crew-tmp/ ({named})."
    modes, path, error = load_modes()
    if error:
        return f"{error} Until it is fixed or removed, every Git and GitHub action it covers is denied ({named})."
    denied = sorted(action for action in found if modes.get(action) == "deny")
    if denied:
        listed = ", ".join(f"`{action}`" for action in denied)
        return f"{path} sets {listed} to `deny` for this project. Tell the user; only the user's word changes it."
    return None


def load_modes() -> tuple[dict, str, str | None]:
    """The modes of the project, the path of its file, and what is wrong with the file."""
    key = os.environ.get("CREW_REPO", "")
    if not key:
        # A project jail always has one. Only the maintain session, which has no project, runs without it.
        project = os.environ.get("CREW_SLUG") or os.environ.get("CREW_WT_DIR")
        return {}, "", "CREW_REPO is empty in a project jail." if project else None
    if not KEY.fullmatch(key) or ".." in key.split("/") or "." in key.split("/"):
        return {}, "", f"CREW_REPO={key!r} names no project."
    path = os.path.join(MODES_DIR, f"{key}.json")
    try:
        with open(path) as file:
            data = json.load(file)
    except FileNotFoundError:
        return {}, path, None
    except (OSError, ValueError) as error:
        return {}, path, f"{path} cannot be read: {error}."
    problem = invalid(data)
    return (data.get("modes", {}), path, None) if not problem else ({}, path, f"{path} is not valid: {problem}.")


def invalid(data) -> str | None:
    if not isinstance(data, dict):
        return "it holds no object"
    unknown = set(data) - {"modes", "signed-commits"}
    if unknown:
        return f"unknown keys {sorted(unknown)}"
    if not isinstance(data.get("signed-commits", False), bool):
        return "`signed-commits` is no boolean"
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


SEPARATORS = {";", "&", "&&", "|", "||", "|&", "(", ")", "\n", ";;"}
REDIRECTIONS = {">", ">>", ">|", ">&", "<", "<>", "<&", "&>", "&>>", "<<", "<<-", "<<<"}
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
WORD_START = " \t\n;&|()<>"


def actions(command: str, cwd: str, depth: int = 0) -> set[str]:
    """The actions of SPEC §6.6 that a shell command takes. A command that cannot be read and names `git` or `gh`
    counts as all of them."""
    try:
        words, substituted = split(command)
    except ValueError:
        return set(ACTIONS) if re.search(r"\b(git|gh)\b", command) else set()

    found: set[str] = set()
    if depth < 3:
        for inner in substituted:
            found |= actions(inner, cwd, depth + 1)
    directory = cwd
    for index, word in enumerate(words):
        if depth < 3:
            shell = index and os.path.basename(words[index - 1]) in ("sh", "bash", "zsh", "dash")
            if shell and re.fullmatch(r"-[a-z]*c[a-z]*", word):
                found |= actions(words[index + 1] if index + 1 < len(words) else "", directory, depth + 1)
            if word == "eval":
                found |= actions(" ".join(simple(words, index + 1)), directory, depth + 1)
        if word == "cd" and index + 1 < len(words) and words[index + 1] not in SEPARATORS:
            directory = path_in(directory, words[index + 1])
        program = os.path.basename(word)
        if program == "git":
            found |= git_actions(simple(words, index + 1), directory)
        elif program == "gh":
            found |= gh_actions(simple(words, index + 1), directory)
    return found


def path_in(directory: str, path: str) -> str:
    """`path` as the shell would read it from `directory`, with the variables of the hook's environment."""
    return os.path.join(directory, os.path.expanduser(os.path.expandvars(path)))


def split(command: str) -> tuple[list[str], list[str]]:
    """The words and operators of a command, and the commands of its `$(...)` and backquotes. Here-document bodies,
    comments and redirections are left out."""
    kept, ends = [], []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        kept.append(line)
        ends += [found.group(2) for found in HEREDOC.finditer(line)]
    text, substituted = scan("\n".join(kept).replace("\\\n", " "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    words: list[str] = []
    target = False
    for word in lexer:
        if target:
            target = False
        elif word in REDIRECTIONS:
            # `2>&1`: the descriptor before the operator and the target after it are no words of the command.
            if words and words[-1].isdigit():
                words.pop()
            target = True
        else:
            words.append(word)
    return words, substituted


def scan(text: str) -> tuple[str, list[str]]:
    """`text` without its comments, and the commands of its substitutions outside single quotes."""
    kept, substituted = [], []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":
            kept.append(text[index : index + 2])
            index += 2
            continue
        elif char in "'\"" and quote in ("", char):
            quote = "" if quote else char
        elif char == "#" and not quote and (index == 0 or text[index - 1] in WORD_START):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif text.startswith("$(", index) and not text.startswith("$((", index):
            end = closing(text, index + 2)
            substituted.append(text[index + 2 : end])
            kept.append(text[index : end + 1])
            index = end + 1
            continue
        elif char == "`":
            end = text.find("`", index + 1)
            end = len(text) if end < 0 else end
            substituted.append(text[index + 1 : end])
            kept.append(text[index : end + 1])
            index = end + 1
            continue
        kept.append(char)
        index += 1
    return "".join(kept), substituted


def closing(text: str, index: int) -> int:
    """The index of the `)` that ends the `$(...)` whose command starts at `index`, or the length of `text`. Quotes,
    escapes, backquotes and nested substitutions inside it are skipped."""
    depth, quote = 0, ""
    while index < len(text):
        char = text[index]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":
            index += 2
            continue
        elif text.startswith("$(", index):
            index = closing(text, index + 2) + 1
            continue
        elif char == "`":
            end = text.find("`", index + 1)
            index = len(text) if end < 0 else end + 1
            continue
        elif char == '"' or (char == "'" and not quote):
            quote = "" if quote else char
        elif char == "(" and not quote:
            depth += 1
        elif char == ")" and not quote:
            if not depth:
                return index
            depth -= 1
        index += 1
    return len(text)


def simple(words: list[str], start: int) -> list[str]:
    """The words from `start` up to the next operator."""
    end = start
    while end < len(words) and words[end] not in SEPARATORS and not set(words[end]) <= set(";&|()<>\n"):
        end += 1
    return words[start:end]


def options(args: list[str], takes_value: set[str]) -> tuple[set[str], list[str], dict[str, list[str]]]:
    """The flags, the other words, and the values of the options in `takes_value`."""
    flags, positional, values = set(), [], {}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            positional += args[index + 1 :]
            break
        name, has_value, value = arg.partition("=")
        if arg.startswith("--") and has_value:
            flags.add(name)
            values.setdefault(name, []).append(value)
        elif arg in takes_value:
            flags.add(arg)
            values.setdefault(arg, []).append(args[index + 1] if index + 1 < len(args) else "")
            index += 1
        elif arg.startswith("--"):
            flags.add(arg)
        elif arg.startswith("-") and len(arg) > 1:
            short = "-" + arg[1]
            if short in takes_value and len(arg) > 2:
                flags.add(short)
                values.setdefault(short, []).append(arg[2:])
            else:
                flags.update("-" + letter for letter in arg[1:])
        else:
            positional.append(arg)
        index += 1
    return flags, positional, values


# Git


GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"}


def git_actions(args: list[str], directory: str) -> set[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        if args[index] == "-C" and index + 1 < len(args):
            directory = path_in(directory, args[index + 1])
        index += 2 if args[index] in GIT_VALUES else 1
    if index >= len(args):
        return set()
    command, rest = args[index], args[index + 1 :]
    if command == "push":
        return push_actions(rest, directory)
    if command in ("merge", "pull"):
        return merge_actions(command, rest, directory)
    targets = rewritten(command, rest, directory)
    if any(not target.removeprefix("refs/heads/").startswith(SCRATCH) for target in targets):
        return {"rewrite"}
    return set()


MERGE_VALUES = {
    "merge": {"-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option", "--into-name"},
    "pull": {"-s", "--strategy", "-X", "--strategy-option", "--depth", "--deepen", "--shallow-since",
             "--shallow-exclude", "-j", "--jobs", "--upload-pack", "-o", "--server-option", "--negotiation-tip"},
}


def merge_actions(command: str, args: list[str], directory: str) -> set[str]:
    """`pull` for a fast-forward of the current branch to its own remote branch: `git pull --ff-only` without another
    branch, and `git merge --ff-only` of `@{u}` or `<remote>/<branch>`. `rewrite` for `git pull --rebase` without
    another branch, which replaces the branch's own commits. `merge` for any other merge into it, a `git pull` that
    can make a merge commit included. A merge into a branch under crew-tmp/ is no action."""
    flags, positional, values = options(args, MERGE_VALUES[command])
    if flags & {"--abort", "--quit", "--dry-run"}:
        return set()
    branch = current_branch(directory)
    if branch.startswith(SCRATCH):
        return set()
    if flags & {"--no-ff", "--squash", "--continue"}:
        return {"merge"}
    if command == "pull":
        sources = {spec.lstrip("+").partition(":")[0].removeprefix("refs/heads/") for spec in positional[1:]}
        rebase = "-r" in flags or ("--rebase" in flags and values.get("--rebase", ["true"])[-1] != "false")
        if sources <= {branch} and rebase:
            return {"rewrite"}
        return {"pull"} if sources <= {branch} and "--ff-only" in flags else {"merge"}
    own = "--ff-only" in flags and positional and all(upstream(directory, name, branch) for name in positional)
    return {"pull"} if own else {"merge"}


def upstream(directory: str, name: str, branch: str) -> bool:
    """Whether `name` is the remote branch of `branch`: `@{u}`, `@{upstream}` or `<remote>/<branch>`."""
    if name.removeprefix(branch) in ("@{u}", "@{upstream}"):
        return True
    remote, slash, rest = name.removeprefix("refs/remotes/").partition("/")
    return bool(slash) and rest == branch and remote in (git(directory, "remote") or "").split()


PUSH_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


def push_actions(args: list[str], directory: str) -> set[str]:
    flags, positional, _ = options(args, PUSH_VALUES)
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
    if remote not in (git(directory, "remote") or "").split():
        return {"push", "push-new"}
    return {"push"} if exists(directory, f"refs/remotes/{remote}/{branch}") else {"push-new"}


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
    flags, positional, values = options(args, REWRITE_VALUES.get(command, set()))

    def current() -> str:
        return current_branch(directory)

    if command == "commit":
        return [current()] if "--amend" in flags else []
    if command == "rebase":
        if flags & {"--abort", "--quit", "--show-current-patch"}:
            return []
        if flags & {"--continue", "--skip", "--edit-todo"}:
            return [rebasing_branch(directory)]
        return [positional[1]] if len(positional) > 1 else [current()]
    if command == "reset":
        if not positional:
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
    """The branch checked out in `directory`, the one being rebased, or empty."""
    return (git(directory, "symbolic-ref", "--quiet", "--short", "HEAD") or rebasing_branch(directory)).strip()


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


def gh_actions(args: list[str], directory: str) -> set[str]:
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in ("-R", "--repo") else args[1:]
    if not args:
        return set()
    group, rest = args[0], args[1:]
    if group == "api":
        return api_actions(rest, directory)
    flags, positional, _ = options(rest, {"-R", "--repo"})
    command = positional[0] if positional else ""
    if group == "pr":
        found = set(PR.get(command, set()))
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
        return {"push"} | ({"force-push"} if "--force" in flags else set())
    if command in OTHER.get(group, set()):
        return {"other"} | ({"push-tags"} if (group, command) == ("release", "create") else set())
    return set()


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


def api_actions(args: list[str], directory: str) -> set[str]:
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
            query = read_file(directory, (query or "@" + (values.get("--input") or ["-"])[-1])[1:])
        if query is None:
            return set(GITHUB)
        if not re.search(r"\bmutation\b", query):
            return set()
        found = set().union(*(actions for name, actions in MUTATIONS.items() if re.search(rf"\b{name}\b", query)))
        return found or {"other"}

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
                return set(found)
    return {"other"}


def read_file(directory: str, name: str) -> str | None:
    if name in ("", "-"):
        return None
    try:
        with open(path_in(directory, name)) as file:
            return file.read()
    except OSError:
        return None


def main() -> int:
    try:
        reason = reason_to_deny(json.load(sys.stdin))
    except Exception as error:  # A guard that cannot read its input blocks the call.
        print(f"guard.py could not read the hook input: {error}", file=sys.stderr)
        return 2
    if reason:
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        json.dump({"hookSpecificOutput": decision}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
