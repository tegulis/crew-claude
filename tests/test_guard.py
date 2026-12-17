"""The PreToolUse hook, run the way Claude Code runs it: JSON on stdin, a decision on stdout."""

import json
import os
import random
import re
import subprocess
import sys

import pytest

from crew_claude import harness

GUARD = harness.PACKAGED / "hooks/guard.py"
guard = harness.guard()


@pytest.fixture(autouse=True)
def no_jail_variables(monkeypatch):
    """The in-process calls of the hook read `CREW_*` from the environment, which a jail sets."""
    for name in [name for name in os.environ if name.startswith("CREW_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def run(tmp_path):
    home = tmp_path / "home"
    (home / ".crew-claude/notes").mkdir(parents=True)

    def run(call, repo="tegulis/api", **variables) -> str | None:
        """The reason of a denial, or None when the call may proceed."""
        stdin = call if isinstance(call, str) else json.dumps(call)
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "CREW_REPO": repo}
        env |= variables
        result = subprocess.run([sys.executable, str(GUARD)], input=stdin, capture_output=True, text=True, env=env)
        if result.returncode == 2:
            return result.stderr
        assert result.returncode == 0, result.stderr
        if not result.stdout:
            return None
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        assert decision["hookEventName"] == "PreToolUse"
        assert decision["permissionDecision"] == "deny"
        return decision["permissionDecisionReason"]

    run.home = home
    return run


def edit(run, agent, path, tool="Edit", cwd="/srv/code/api"):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return run({"tool_name": tool, "tool_input": {key: path}, "agent_type": agent, "cwd": cwd})


@pytest.mark.parametrize("tool", ["Edit", "Write", "NotebookEdit"])
def test_lead_may_not_edit_the_project(run, tool):
    assert "only under ~/.crew-claude" in edit(run, "crew-lead", "/srv/code/api/main.py", tool)


def test_lead_may_edit_its_memory(run):
    assert edit(run, "crew-lead", str(run.home / ".crew-claude/preferences.md")) is None
    assert edit(run, "crew-lead", str(run.home / ".crew-claude/notes/2026-12-03-db.md"), "Write") is None


def test_lead_cannot_leave_its_memory_through_dots_or_links(run):
    memory = run.home / ".crew-claude"
    assert edit(run, "crew-lead", str(memory / "../.bashrc")) is not None
    (memory / "out").symlink_to("/srv")
    assert edit(run, "crew-lead", str(memory / "out/code/api/main.py")) is not None


def test_a_sibling_directory_with_the_same_prefix_is_outside(run):
    assert edit(run, "crew-lead", str(run.home / ".crew-claude-other/file")) is not None


def test_relative_paths_resolve_against_the_working_directory(run):
    assert edit(run, "crew-lead", "main.py") is not None
    assert edit(run, "crew-lead", "notes/a.md", cwd=str(run.home / ".crew-claude")) is None


def test_lead_edit_without_a_path_is_denied(run):
    assert run({"tool_name": "Edit", "tool_input": {}, "agent_type": "crew-lead"}) is not None


@pytest.mark.parametrize("agent", ["crew-worker-standard", "crew-maintain", None])
def test_other_agents_edit_freely(run, agent):
    assert edit(run, agent, "/srv/code/api/main.py") is None


def test_agent_calls_keep_the_tier_model_and_crew_worktrees(run):
    call = {"tool_name": "Agent", "agent_type": "crew-lead", "tool_input": {"subagent_type": "crew-worker-fast"}}
    assert run(call) is None
    call["tool_input"]["model"] = "opus"
    assert "model of its tier" in run(call)
    call["tool_input"] = {"subagent_type": "crew-worker-standard", "isolation": "worktree"}
    assert "isolation" in run(call)


def test_unreadable_input_blocks_the_call(run):
    assert "could not read the hook input" in run("not json")


# Git and GitHub actions


@pytest.fixture
def repo(tmp_path):
    """A checkout on `main` with a tag, a scratch branch, a branch of the user's, and `origin` fetched."""
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    env |= {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}
    checkout, remote = tmp_path / "api", tmp_path / "remote.git"

    def git(*args, cwd=checkout):
        subprocess.run(["git", "-C", str(cwd), *args], env=env, check=True, capture_output=True)

    subprocess.run(["git", "init", "-q", "--bare", str(remote)], env=env, check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(checkout)], env=env, check=True)
    git("commit", "-q", "--allow-empty", "-m", "first")
    git("commit", "-q", "--allow-empty", "-m", "second")
    git("tag", "v1")
    git("branch", "feature")
    git("branch", "crew-tmp/run/1/main")
    git("remote", "add", "origin", str(remote))
    git("push", "-q", "origin", "main")
    git("fetch", "-q", "origin")
    git("worktree", "add", "-q", str(tmp_path / "wt"), "crew-tmp/run/1/main")
    return checkout


@pytest.mark.parametrize(
    "command, expected",
    [
        ("git status && git log --oneline -3", set()),
        ("git branch delivery HEAD && git tag v2 HEAD", set()),
        ("git push --no-follow-tags origin refs/heads/feature:refs/heads/feature", {"push-new"}),
        ("git push origin main", {"push"}),
        ("git push", {"push"}),
        ("git push --force-with-lease=main:abc origin main", {"force-push", "push"}),
        ("git push origin +feature", {"force-push", "push-new"}),
        ("git push origin v1", {"push-tags"}),
        ("git push --tags origin", {"push-tags"}),
        ("git push origin --delete feature", {"delete-remote"}),
        ("git push origin :feature", {"delete-remote"}),
        ("git push --mirror origin", {"push", "push-new", "force-push", "push-tags", "delete-remote"}),
        ("git push https://github.com/o/r feature", {"push", "push-new"}),
        ("git push --dry-run origin feature", set()),
        ("git commit --amend --no-edit", {"rewrite"}),
        ("git rebase origin/main", {"rewrite"}),
        ("git rebase --abort", set()),
        ("git rebase main crew-tmp/run/1/main", set()),
        ("git reset --hard HEAD~1", {"rewrite"}),
        ("git reset HEAD", set()),
        ("git reset README.md", set()),
        ("git reset HEAD~1 -- README.md && git reset HEAD~1 README.md && git reset -p HEAD~1", set()),
        ("git reset HEAD~1 --", {"rewrite"}),
        ("git commit -m x", {"rewrite"}),
        ("git commit -n -m x && git commit --no-verify -m x", {"rewrite"}),
        ("git commit --dry-run -m x && git commit --dry -m x", set()),
        ("git cherry-pick feature", {"rewrite"}),
        ("git revert HEAD && git revert --continue", {"rewrite"}),
        ("git am fix.patch && git am -n fix.patch", {"rewrite"}),
        ("git cherry-pick -n feature && git revert --no-commit HEAD && git cherry-pick --no-com feature", set()),
        ("git cherry-pick --quit && git am --show-current-patch", set()),
        ("git commit -qm x --amend && git commit -Sam --amend", {"rewrite"}),
        ("git commit --amen && git branch --del feature", {"rewrite"}),
        ("git push --force-w origin main", {"force-push", "push"}),
        ("git push origin --del feature", {"delete-remote"}),
        ("git merge --ab && git pull --dry origin feature", set()),
        ("git pull --ff-o", {"pull"}),
        ("git merge --ff-only feature", {"merge"}),
        ("git merge --no-ff feature && git merge --squash feature && git merge feature", {"merge"}),
        ("git merge --continue", {"merge"}),
        ("git merge --abort", set()),
        ("git merge --ff-only @{u} && git merge --ff-only @{upstream} && git merge --ff-only main@{u}", {"pull"}),
        ("git merge --ff-only origin/main && git merge --ff-only refs/remotes/origin/main", {"pull"}),
        ("git merge --ff-only origin/feature", {"merge"}),
        ("git merge --ff-only elsewhere/main", {"merge"}),
        ("git merge --no-ff origin/main", {"merge"}),
        ("git merge -m 'Take --ff-only' origin/main", {"merge"}),
        ("git pull --ff-only && git pull --ff-only origin main", {"pull"}),
        ("git pull", {"merge"}),
        ("git pull origin main && git pull --rebase=false", {"merge"}),
        ("git pull --rebase && git pull -r origin main", {"rewrite"}),
        ("git pull origin feature", {"merge"}),
        ("git pull --rebase origin feature", {"merge"}),
        ("git pull --no-ff && git pull --squash", {"merge"}),
        ("git pull --dry-run origin feature", set()),
        ("git pull --ff-only --no-ff && git pull --ff-only --squash", {"merge"}),
        ("git pull --no-ff --ff-only && git pull --squash --no-squash --ff-only", {"pull"}),
        ("git pull --rebase --no-rebase && git pull -r --rebase=no", {"merge"}),
        ("git pull --no-rebase -r && git pull --rebase=false --rebase", {"rewrite"}),
        ("git merge --ff-only --no-ff origin/main", {"merge"}),
        ("git merge --no-ff --ff-only origin/main", {"pull"}),
        ("git log --merges --oneline && git merge-base main feature", set()),
        ("git fetch && git fetch -q origin && git fetch --all --prune && git fetch --multiple origin other", set()),
        ("git fetch origin main && git fetch origin main:refs/remotes/origin/x && git fetch origin ^main", set()),
        ("git fetch origin main:refs/heads/new && git fetch origin main:crew-tmp/run/1/main && git fetch --tags", set()),
        ("git fetch https://example.com/r main && git fetch --dry-run origin +main:main", set()),
        ("git fetch origin main:main && git fetch origin refs/heads/main:refs/heads/main", {"pull"}),
        ("git fetch origin +main:main", {"rewrite"}),
        ("git fetch -f origin main:main && git fetch --for origin main:main", {"rewrite"}),
        ("git fetch origin feature:main && git fetch origin main:feature", {"rewrite"}),
        ("git fetch https://example.com/r main:main", {"rewrite"}),
        ("git fetch --prune-tags origin && git fetch -P origin", {"rewrite"}),
        ("git fetch --tags --force origin", {"rewrite"}),
        ("git fetch origin tag v1 && git fetch origin v1:v1 && git fetch origin v1:refs/tags/v1", {"rewrite"}),
        ("git fetch origin 'refs/heads/*:refs/heads/*'", {"rewrite"}),
        ("git fetch --stdin origin", {"rewrite"}),
        ("git branch -D feature", {"rewrite"}),
        ("git branch -D crew-tmp/run/1/main", set()),
        ("git branch -f feature HEAD~1", {"rewrite"}),
        ("git branch -m feature renamed", {"rewrite"}),
        ("git tag -d v1", {"rewrite"}),
        ("git tag -f v1 HEAD~1", {"rewrite"}),
        ("git checkout -B feature", {"rewrite"}),
        ("git update-ref refs/heads/feature HEAD~1", {"rewrite"}),
        ("git update-ref -d refs/heads/crew-tmp/run/1/main", set()),
        ("git filter-branch --all", {"rewrite"}),
        ("git worktree add -B feature /tmp/x HEAD", {"rewrite"}),
        ("git worktree add -B new /tmp/x && git worktree add -b crew-tmp/r/1/main /tmp/r/1 HEAD", set()),
        ("git worktree add -B crew-tmp/run/1/main /tmp/x && git worktree remove /tmp/x && git worktree prune", set()),
        ("gh pr view 3 && gh pr list", set()),
        ("gh pr create --title t --body-file - <<'EOF'\ngit push --force origin main\nEOF", {"pr-open"}),
        ("gh pr edit 3 --add-label x", {"pr-edit"}),
        ("gh pr ready 3", {"pr-edit"}),
        ("gh pr close 3 --delete-branch", {"pr-close", "delete-remote"}),
        ("gh pr reopen 3", {"pr-close"}),
        ("gh pr -R o/r merge 3 --squash", {"pr-merge"}),
        ("gh pr merge 3 --auto --merge", {"pr-merge"}),
        ("gh pr comment 3 --body-file -", {"comment"}),
        ("gh pr comment 3 --edit-last --body x", {"threads"}),
        ("gh pr review 3 --approve", {"review"}),
        ("gh pr update-branch 3 --rebase", {"push", "force-push"}),
        ("gh issue create --title t", {"issue"}),
        ("gh issue view 3", set()),
        ("gh release create v2", {"other", "push-tags"}),
        ("gh repo view", set()),
        ("gh repo sync && gh repo sync -b main", {"pull"}),
        ("gh repo sync --force && gh repo sync --source o/upstream", {"rewrite"}),
        ("gh repo sync -b crew-tmp/run/1/main", set()),
        ("gh repo sync o/fork && gh repo sync o/fork -b main --source o/r", {"push"}),
        ("gh repo sync o/fork --force", {"push", "force-push"}),
        ("gh api repos/o/r/pulls/3 --jq .head.sha", set()),
        ("gh api --method POST repos/o/r/pulls/3/comments/9/replies -F body=@-", {"comment"}),
        ("gh api repos/o/r/pulls/3/comments -f commit_id=a -f path=f -F line=1 -f body=x", {"comment"}),
        ("gh api -X PATCH repos/o/r/pulls/3 -f state=closed", {"pr-close"}),
        ("gh api -X PUT repos/o/r/pulls/3/merge", {"pr-merge"}),
        ("gh api -X DELETE repos/o/r/issues/comments/9", {"threads"}),
        ("gh api repos/o/r/issues/3/comments -f body=x", {"comment", "issue"}),
        ("gh api -X DELETE repos/o/r/git/refs/heads/feature", {"delete-remote"}),
        ("gh api -X POST user/repos -f name=x", {"other"}),
        ("gh api graphql -f query='query { viewer { login } }'", set()),
        ("gh api graphql -f query='mutation($id: ID!) { resolveReviewThread(input: {threadId: $id}) { x } }'", {"threads"}),
        ("gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", {"pr-merge"}),
        ("gh api graphql --input -", guard.GITHUB),
        ("bash -c 'git push origin main'", {"push"}),
        ("sh -lc \"gh pr merge 3\"", {"pr-merge"}),
        ("eval git push origin main", {"push"}),
        ('echo "$(gh pr merge 3)"', {"pr-merge"}),
        ("echo \"$(git log | grep ')')\"", set()),
        ("echo \"$(gh pr merge 3 | grep ')' | tr -d '(')\"", {"pr-merge"}),
        ('echo "$(echo "$(gh pr close 3)" ")")"', {"pr-close"}),
        ("echo $(echo `date` $((1 + 2)) \\)) && gh pr ready 3", {"pr-edit"}),
        ("cd /elsewhere; GIT_TRACE=1 /usr/bin/git push origin main", {"push", "push-new"}),
        ("git log --grep 'git push origin main'", set()),
        ("git commit -m 'unclosed", set()),
        ("git push origin main 2>&1 | tail -5", {"push"}),
        ("git push origin main >/tmp/log 2>/dev/null", {"push"}),
        ("git push &>/dev/null origin main", {"push"}),
        ("git status # what's left", set()),
        ("echo done; git log --oneline | head -3 # don't care", set()),
        ("# then git push\ngit status", set()),
        ("gh pr comment 3 --body 'see issue #4'", {"comment"}),
        ("git commit -m 'Deny `git push --force` in the hook'", {"rewrite"}),
        ('git commit -m "Run $(gh pr merge 3)"', {"pr-merge", "rewrite"}),
        ("diff <(git log) <(gh pr merge 3)", {"pr-merge"}),
        ("gh -R o/r pr merge 3", {"pr-merge"}),
        ("gh --repo o/r pr close 3", {"pr-close"}),
        ("git branch -c", set()),
        ("git push --help && git --help push && git -C /x merge -h && gh --help && gh pr --help", set()),
        ("gh pr merge --help && gh pr -R o/r close -h && gh api --help", set()),
        ("git push -o --help --force origin main", {"force-push", "push"}),
        ("git merge -m --help --no-ff feature", {"merge"}),
        ("git tag -d v1 -m --help", {"rewrite"}),
        ("git branch -D main --sort --help", {"rewrite"}),
        ("gh pr comment 3 --body --help", {"comment"}),
        ("gh pr close 3 -c --help", {"pr-close"}),
    ],
)
def test_the_actions_of_a_command(repo, command, expected):
    assert guard.actions(command, str(repo)) == expected


GRAPHQL = "gh api graphql -f query='mutation%s { %s(input: %s) { clientMutationId } }'"


@pytest.mark.parametrize(
    "command, expected",
    [
        ("git merge --ff-only feature", {"fast-forward"}),
        ("git merge --no-ff feature", {"merge"}),
        ("git merge --squash feature", {"squash"}),
        ("git merge feature", {"unknown"}),
        ("git merge -m 'Take --squash and --ff-only' feature", {"unknown"}),
        ("git merge --ff-only --no-ff feature", {"merge"}),
        ("git merge --no-ff --ff-only feature", {"fast-forward"}),
        ("git merge --no-ff --ff feature", {"unknown"}),
        ("git merge --ff-only --squash feature && git merge --squash --ff feature", {"squash"}),
        ("git merge --squash --no-squash feature", {"unknown"}),
        ("git pull --ff-only --no-ff", {"merge"}),
        ("git pull --rebase --no-rebase origin feature", {"unknown"}),
        ("git pull --no-rebase --rebase origin feature", {"rebase"}),
        ("git pull --rebase=False origin feature && git pull --rebase=NO origin feature", {"unknown"}),
        ("git pull --rebase=Off origin feature && git pull --rebase= origin feature", {"unknown"}),
        ("git pull -rfalse origin feature && git pull -vr0 origin feature", {"unknown"}),
        ("git pull -rmerges origin feature && git pull --rebase=True origin feature", {"rebase"}),
        ("git merge -qm --no-ff feature", {"unknown"}),
        ("git merge --ff-only --no-f feature && git merge --mess=x --no-f feature", {"merge"}),
        ("git merge --ff-o feature", {"fast-forward"}),
        ("git merge --sq feature", {"squash"}),
        ("git merge --squash --no-sq feature && git merge --s feature && git merge --mess --no-ff feature",
         {"unknown"}),
        ("git pull --rebase --no-reb origin feature", {"unknown"}),
        ("git merge --abort", set()),
        ("git merge --continue", set()),
        ("git merge -m --help --no-ff feature", {"merge"}),
        ("git pull --ff-only", set()),
        ("git pull --ff-only origin main", set()),
        ("git pull --ff-only origin feature", {"fast-forward"}),
        ("git pull", {"unknown"}),
        ("git pull --no-ff", {"merge"}),
        ("git pull --squash", {"squash"}),
        ("git pull origin feature", {"unknown"}),
        ("git pull --rebase", set()),
        ("git pull -r origin main", set()),
        ("git pull --rebase origin feature", {"rebase"}),
        ("git pull --rebase origin feature --squash", {"squash"}),
        ("git merge --ff-only origin/main", set()),
        ("git merge --ff-only refs/remotes/origin/main", set()),
        ("git merge --ff-only @{u} && git merge --ff-only @{upstream} && git merge --ff-only main@{u}", set()),
        ("git merge --ff-only origin/feature", {"fast-forward"}),
        ("git merge --ff-only elsewhere/main", {"fast-forward"}),
        ("git merge --no-ff origin/main", {"merge"}),
        ("git merge --help", set()),
        ("git pull --rebase=false origin feature", {"unknown"}),
        ("git pull --no-ff origin feature", {"merge"}),
        ("git log --merges --oneline && git merge-base main feature", set()),
        ("git commit -m 'git merge --no-ff feature'", set()),
        ("gh pr merge 3", {"unknown"}),
        ("gh pr merge 3 --squash", {"squash"}),
        ("gh pr merge 3 -sd", {"squash"}),
        ("gh pr merge 3 --auto --rebase --match-head-commit abc", {"rebase"}),
        ("gh pr merge 3 --merge -t '-s and -r'", {"merge"}),
        ("gh pr merge 3 --disable-auto", set()),
        ("gh pr merge --help && gh pr merge -h && gh api --help", set()),
        ("gh api -X POST repos/o/r/merges -f base=main -f head=feature", {"merge"}),
        (GRAPHQL % ("", "mergeBranch", "{repositoryId: 1, base: \"main\", head: \"feature\"}"), {"merge"}),
        ("gh pr view 3 --json mergeStateStatus,mergeable", set()),
        ("gh api -X PUT repos/o/r/pulls/3/merge", {"merge"}),
        ("gh api -X PUT repos/o/r/pulls/3/merge -f merge_method=squash -f sha=abc", {"squash"}),
        ("gh api -X PUT repos/o/r/pulls/3/merge -f merge_method=fast-forward", {"unknown"}),
        ("gh api -X PUT repos/o/r/pulls/3/merge --input -", {"unknown"}),
        ("gh api repos/o/r/pulls/3/merge", set()),
        (GRAPHQL % ("", "mergePullRequest", "{pullRequestId: 1}"), {"merge"}),
        (GRAPHQL % ("", "mergePullRequest", "{pullRequestId: 1, mergeMethod: SQUASH}"), {"squash"}),
        (GRAPHQL % ("($m: PullRequestMergeMethod)", "mergePullRequest", "{mergeMethod: $m}") + " -f m=REBASE",
         {"rebase"}),
        (GRAPHQL % ("($mergeMethod: PullRequestMergeMethod!)", "mergePullRequest", "{mergeMethod: $mergeMethod}")
         + " -f mergeMethod=SQUASH", {"squash"}),
        (GRAPHQL % ("($input: MergePullRequestInput!)", "mergePullRequest", "$input"), {"unknown"}),
        (GRAPHQL % ("", "enablePullRequestAutoMerge", "{pullRequestId: 1, mergeMethod: REBASE}"), {"rebase"}),
        (GRAPHQL % ("", "disablePullRequestAutoMerge", "{pullRequestId: 1}"), set()),
        (GRAPHQL % ("", "enqueuePullRequest", "{pullRequestId: 1}"), {"unknown"}),
        ("gh api graphql -f query='query { repository(owner: \"o\", name: \"r\") { mergeCommitAllowed } }'", set()),
        ("gh api graphql --input -", {"unknown"}),
        ("git push origin HEAD:refs/heads/main", set()),
    ],
)
def test_how_a_command_merges(repo, command, expected):
    assert guard.merge_ways(command, str(repo)) == expected


def test_every_merge_outside_a_scratch_branch_has_a_method(repo, tmp_path):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(tmp_path / "feature"), "feature"], env=env,
                   check=True)
    worktree, feature = tmp_path / "wt", tmp_path / "feature"
    assert guard.merge_ways(f"git -C {worktree} merge main", str(repo)) == set()
    assert guard.merge_ways(f"cd {worktree} && git pull --no-ff origin main", str(repo)) == set()
    subprocess.run(["git", "-C", str(repo), "remote", "set-head", "origin", "main"], env=env, check=True)
    assert guard.merge_ways(f"git -C {feature} merge --no-ff main", str(repo)) == {"merge"}
    assert guard.merge_ways("git merge --no-ff feature", str(repo)) == {"merge"}


@pytest.mark.parametrize(
    "command, expected",
    [
        ("bash <<'EOF'\ngit push origin main\nEOF", {"push"}),
        ("sudo -u root bash -e -c 'git push origin main'", {"push"}),
        ("bash -o pipefail -c \"gh pr close 3\" && sh -s <<< 'gh pr ready 3'", {"pr-close", "pr-edit"}),
        ('echo "a <<EOF"\ngit push origin main', {"push"}),
        ("cat <<EOF\n$(git push origin main)\nEOF", {"push"}),
        ("cat <<'EOF'\n$(git push origin main)\nEOF\ngit status", set()),
        ("cat <<-EOF >/tmp/x\n\tgit push origin main\n\tEOF\ngh pr ready 3", {"pr-edit"}),
        ("git commit -m \"$(cat <<'EOF'\nFix (it's) `x` and $y\n\nBody: git push --force\nEOF\n)\"", {"rewrite"}),
        ("$'\\x67it' push origin main", {"push"}),
        ("echo $((1 + $(gh pr close 3 | wc -l)))", {"pr-close"}),
        ("x=${y:-$(gh pr close 3)}", {"pr-close"}),
        ("(( n = 1 << 2 ))\ngit push origin main", {"push"}),
        ("echo \"$(case $x in a) gh pr close 3;; esac)\"", {"pr-close"}),
        ("watch -n 5 'gh pr ready 3' && su -c 'git push origin main'", {"pr-edit", "push"}),
        ("gh api graphql --input - <<'EOF'\n{\"query\": \"mutation { closePullRequest(input: {}) { x } }\"}\nEOF",
         {"pr-close"}),
        ("cat x | bash -n && git log --oneline | while read -r h s; do echo \"$h\"; done", set()),
        ("git log --format='%H %s' -- 'src/*.py' > /tmp/log 2>&1 && git diff | head", set()),
        ("echo 'git push' # git push origin main\ngit status", set()),
        ("git commit -m \"Log $$'s state, ${x:-$$} and $((1 + $$))\" && echo $${y $$'x'", {"rewrite"}),
        ("echo \"$${b}\" $${c && git push origin main", {"push"}),
        ("git commit -m \"$$(gh pr merge 3)\"", {"rewrite"}),
        ("cat <<EOF\n$${\nEOF\ngit status", set()),
    ],
)
def test_the_forms_the_hook_reads(repo, command, expected):
    assert guard.actions(command, str(repo)) == expected
    assert guard.unreadable(command, str(repo)) == []


def test_a_here_document_is_the_input_of_gh(repo):
    command = "gh api -X PUT repos/o/r/pulls/3/merge --input - <<'EOF'\n{\"merge_method\": \"squash\"}\nEOF"
    assert guard.merge_ways(command, str(repo)) == {"squash"}


@pytest.mark.parametrize(
    "command, why",
    [
        ("git commit -m 'unclosed", ["unclosed"]),
        ('gh pr create --body "unclosed', ["unclosed"]),
        ("echo `git push origin main", ["unclosed"]),
        ("echo $(git push origin main", ["unclosed"]),
        ("echo 'git push origin main' | bash", ["pipe"]),
        ("printf 'gh pr merge 3' | sudo sh -s", ["pipe"]),
        ('G="git -C /tmp/x"; $G push origin main', ["variable"]),
        ("for g in git gh; do ${g} --version; done", ["variable"]),
        ("$(command -v gh) pr merge 3", ["variable"]),
        ("bash -c 'bash -c \"eval git push origin main\"'", []),
        ("eval " * 6 + "git push origin main", ["deep"]),
        ("$(" * 2000 + "git push" + ")" * 2000, ["deep"]),
        ("echo 'unclosed", []),
        ("GH_CONFIG_DIR=/x/gh gh pr view 3 && env $(env | grep -o '^GIT_[A-Z]*' | sed 's/^/-u /') git status", []),
    ],
)
def test_what_the_hook_cannot_read(repo, command, why):
    assert guard.unreadable(command, str(repo)) == why


def test_scratch_work_in_a_worktree_is_no_action(repo, tmp_path):
    worktree = tmp_path / "wt"
    assert guard.actions(f"git -C {worktree} commit --amend --no-edit", str(repo)) == set()
    assert guard.actions(f"git -C {worktree} reset --hard HEAD~1", str(repo)) == set()
    assert guard.actions(f"cd {worktree} && git rebase -i HEAD~2", str(repo)) == set()
    assert guard.actions(f"git -C {worktree} push origin crew-tmp/run/1/main", str(repo)) == {"push-new"}
    assert guard.actions(f"git -C {worktree} rebase main 2>&1 | tail -5", str(repo)) == set()
    assert guard.actions(f"cd {worktree} && git rebase --onto main HEAD~1 2>/dev/null", str(repo)) == set()
    assert guard.actions(f"git -C {worktree} merge --no-ff feature", str(repo)) == set()
    assert guard.actions(f"git -C {worktree} pull origin feature", str(repo)) == set()


def test_a_commit_on_a_detached_head_moves_no_branch(repo, tmp_path):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(tmp_path / "d")], env=env,
                   check=True)
    assert guard.actions(f"git -C {tmp_path / 'd'} commit -m x && git -C {tmp_path / 'd'} cherry-pick v1",
                         str(repo)) == set()


@pytest.fixture
def attempt(repo, tmp_path):
    """A worktree on `crew-tmp/run/3/main`, whose attempt also has `crew-tmp/run/3/b`, next to `crew-tmp/run/2/main`."""
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    for args in (["branch", "crew-tmp/run/2/main"], ["branch", "crew-tmp/run/3/b"],
                 ["worktree", "add", "-q", "-b", "crew-tmp/run/3/main", str(tmp_path / "run/3")]):
        subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)
    return tmp_path / "run/3"


@pytest.mark.parametrize(
    "command",
    [
        "git -C {wt} commit -m x",
        "git -C {wt} commit --amend --no-edit && git -C {wt} reset --hard HEAD~1",
        "cd {wt} && git cherry-pick feature && git revert HEAD && git am x.patch",
        "git -C {wt} rebase main crew-tmp/run/3/b && git -C {wt} branch -f crew-tmp/run/3/b HEAD",
        "git -C {wt} branch -D crew-tmp/run/3/b && git -C {wt} update-ref -d refs/heads/crew-tmp/run/3/b",
        "git -C {wt} merge --no-ff crew-tmp/run/3/b && git -C {wt} checkout -B crew-tmp/run/3/b",
        "git -C {wt} commit --fixup=HEAD -m x && git -C {wt} branch crew-tmp/run/3/pre-fold-1 && "
        "git -C {wt} -c commit.gpgsign=false rebase --autosquash main",
    ],
)
def test_an_agent_changes_the_branches_of_its_own_attempt(run, repo, attempt, command):
    modes(run, {"modes": {action: "deny" for action in guard.ACTIONS}})
    for agent in ("crew-worker-standard", "crew-reviewer-standard", "crew-lead"):
        assert bash(run, command.format(wt=attempt), repo, agent) is None, agent


def test_a_worker_goes_on_with_a_fold_that_stopped_at_a_conflict(run, repo, attempt, tmp_path):
    """The fold of a fixup commit into a step that a later step changed again stops at a conflict."""
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    env |= {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}

    def git(*args, check=True):
        return subprocess.run(["git", "-C", str(attempt), *args], env=env, check=check, capture_output=True)

    base = git("rev-parse", "HEAD").stdout.decode().strip()
    for text, args in (("1", ["-m", "Step one"]), ("2", ["-m", "Step two"]), ("3", ["--fixup=HEAD~1"])):
        (attempt / "f").write_text(text + "\n")
        git("add", "f")
        git("commit", "-q", *args)
    assert git("rebase", "--autosquash", base, check=False).returncode != 0
    git("add", "f")
    modes(run, {"modes": {action: "deny" for action in guard.ACTIONS}})
    command = f"git -C {attempt} -c commit.gpgsign=false rebase --continue"
    assert bash(run, command, repo, "crew-worker-standard") is None


def test_the_lead_moves_the_review_worktree_of_an_attempt(run, repo, attempt, tmp_path):
    modes(run, {"modes": {action: "deny" for action in guard.ACTIONS}})
    review = tmp_path / "run/review-3"
    for command in (
        f"git worktree add --detach {review} crew-tmp/run/3/main",
        f"git -C {review} checkout -q --detach crew-tmp/run/3/main",
        f"git worktree remove {review}",
    ):
        assert bash(run, command, repo, "crew-lead", CREW_WT_DIR=str(tmp_path)) is None, command


@pytest.mark.parametrize(
    "command",
    [
        "git -C {wt} branch -D crew-tmp/run/2/main",
        "git -C {wt} rebase main crew-tmp/run/2/main",
        "git -C {wt} branch -f crew-tmp/run/2/main HEAD",
        "git branch -D crew-tmp/run/3/b",
    ],
)
def test_an_agent_leaves_the_branches_of_other_attempts_to_the_lead(run, repo, attempt, command):
    command = command.format(wt=attempt)
    reason = bash(run, command, repo, "crew-worker-frontier")
    assert "changes only the branches of its own attempt" in reason and "Write the path of the worktree" in reason
    assert bash(run, command, repo, "crew-lead") is None


@pytest.mark.parametrize(
    "command",
    [
        "git fetch origin && git fetch -q --prune origin main && git fetch --all",
        "git -C {wt} fetch origin main:crew-tmp/run/3/b && git -C {wt} fetch origin +main:refs/heads/crew-tmp/run/3/c",
        "git fetch origin main:refs/remotes/origin/main && git fetch https://example.com/r main",
    ],
)
def test_an_agent_fetches_into_remote_tracking_branches_and_its_own(run, repo, attempt, command):
    modes(run, {"modes": {action: "deny" for action in guard.ACTIONS}})
    assert bash(run, command.format(wt=attempt), repo, "crew-worker-standard") is None


@pytest.mark.parametrize(
    "command",
    [
        "git fetch origin main:new",
        "git fetch --tags origin",
        "git -C {wt} fetch origin main:crew-tmp/run/2/main",
        "git fetch origin tag v2",
    ],
)
def test_an_agent_leaves_other_fetches_to_the_lead(run, repo, attempt, command):
    command = command.format(wt=attempt)
    assert "fetches only into them or into remote-tracking branches" in bash(run, command, repo, "crew-judge-standard")
    assert bash(run, command, repo, "crew-lead") is None


@pytest.mark.parametrize(
    "command",
    [
        "git -C {wt} worktree add -b crew-tmp/run/3/c {wt}/c HEAD && git -C {wt} worktree add {wt}/d crew-tmp/run/3/b",
        "git -C {wt} worktree add --detach {wt}/e HEAD && git -C {wt} worktree add {wt}/f v1",
        "cd {wt} && git worktree add -B crew-tmp/run/3/b g && git worktree remove --force g",
        "git worktree list && git -C {wt} worktree prune --dry-run",
    ],
)
def test_an_agent_adds_and_removes_worktrees_in_its_own_directory(run, repo, attempt, tmp_path, command):
    modes(run, {"modes": {action: "deny" for action in guard.ACTIONS}})
    command = command.format(wt=attempt)
    assert bash(run, command, repo, "crew-reviewer-standard", CREW_WT_DIR=str(tmp_path)) is None


@pytest.mark.parametrize(
    "command",
    [
        "git -C {wt} worktree add -b crew-tmp/run/3/c {tmp}/x HEAD",
        "git -C {wt} worktree add -b other {wt}/c HEAD",
        "git -C {wt} worktree add {wt}/c feature",
        "git -C {wt} worktree add {wt}/c",
        "git -C {wt} worktree add -B crew-tmp/run/2/main {wt}/c",
        "git -C {wt} worktree add {wt}",
        "git -C {wt} worktree remove {tmp}/wt",
        "git -C {wt} worktree prune",
        "git -C {wt} worktree move {wt}/c {wt}/d && git -C {wt} worktree lock {wt}/c",
        "git worktree add -b crew-tmp/run/3/c {wt}/c HEAD",
    ],
)
def test_an_agent_leaves_other_worktrees_to_the_lead(run, repo, attempt, tmp_path, command):
    command = command.format(wt=attempt, tmp=tmp_path)
    reason = bash(run, command, repo, "crew-worker-standard", CREW_WT_DIR=str(tmp_path))
    assert "adds and removes worktrees only below its attempt's directory" in reason
    assert bash(run, command, repo, "crew-lead", CREW_WT_DIR=str(tmp_path)) is None


def test_an_agent_needs_the_run_directory_for_a_worktree(run, repo, attempt):
    command = f"git -C {attempt} worktree add -b crew-tmp/run/3/c {attempt}/c HEAD"
    assert "below its attempt's directory" in bash(run, command, repo, "crew-worker-standard")


def test_a_fetch_into_a_branch_of_the_user_is_refused_to_an_agent(run, repo):
    assert "Only crew-lead" in bash(run, "git fetch origin main:main", repo, "crew-worker-standard")
    modes(run, {"modes": {"pull": "deny", "rewrite": "auto"}})
    assert "sets `pull` to `deny`" in bash(run, "git fetch origin main:main", repo)
    assert bash(run, "git fetch origin +main:main", repo) is None


def test_an_agent_commits_on_no_branch_of_the_user(run, repo, attempt):
    W = str(attempt)
    for command in ("git commit -m x", f"W={W}; git -C $W commit -m x", "git cherry-pick feature", "git am x.patch"):
        reason = bash(run, command, repo, "crew-worker-standard")
        assert "Only crew-lead" in reason and "(`rewrite`)" in reason and "Write the path of the worktree" in reason
    modes(run, {"modes": {"rewrite": "deny"}})
    assert "sets `rewrite` to `deny`" in bash(run, "git revert HEAD", repo)


def test_a_repository_outside_the_project_is_the_agent_s_own(run, repo, attempt, tmp_path):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path / "probe")], env=env, check=True)
    variables = {"CREW_PROJECT": str(repo), "CREW_WT_DIR": str(tmp_path)}
    probe = f"cd {tmp_path / 'probe'} && git commit -m x && git reset --hard HEAD~1 && git branch -D main"
    assert bash(run, probe, repo, "crew-worker-standard", **variables) is None
    assert "Only crew-lead" in bash(run, "git commit -m x", repo, "crew-worker-standard", **variables)
    assert "own attempt" in bash(run, f"git -C {attempt} branch -D crew-tmp/run/2/main", repo, "crew-worker-standard",
                                 **variables)
    assert "Only crew-lead" in bash(run, "W=/x; git -C $W commit -m x", repo, "crew-worker-standard", **variables)


@pytest.mark.parametrize(
    "command",
    [
        "git -C {wt} worktree add {wt}/side -b crew-tmp/run/3/side && git -C {wt}/side commit -m x",
        "git -C {wt} worktree add -b crew-tmp/run/3/side {wt}/side HEAD && cd {wt}/side && git commit --amend -m x",
        "git -C {wt} worktree add --detach {wt}/d HEAD && git -C {wt}/d commit -m x && git -C {wt}/d/sub revert HEAD",
        "git init -q {probe}/new && git -C {probe}/new commit --allow-empty -m x && git -C {probe}/new branch -D main",
        "mkdir -p {probe}/two && cd {probe}/two && git init -q && git commit --allow-empty -m x",
    ],
)
def test_an_agent_works_in_what_the_command_creates(run, repo, attempt, tmp_path, tmp_path_factory, command):
    variables = {"CREW_PROJECT": str(repo), "CREW_WT_DIR": str(tmp_path)}
    command = command.format(wt=attempt, probe=tmp_path_factory.mktemp("probe"))
    assert bash(run, command, repo, "crew-worker-standard", **variables) is None


def test_what_the_command_creates_in_the_project_or_through_a_variable_stays_the_project_s(run, repo, attempt, tmp_path):
    variables = {"CREW_PROJECT": str(repo), "CREW_WT_DIR": str(tmp_path)}
    for command in (f"git -C {attempt} worktree add {attempt}/side -b other && git -C {attempt}/side commit -m x",
                    f"git init -q {repo}/new && git -C {repo}/new commit -m x",
                    f"git init -q {tmp_path}/new && git -C {tmp_path}/new commit -m x",
                    "d=$(mktemp -d) && git init -q $d && git -C $d commit -m x"):
        reason = bash(run, command, repo, "crew-worker-standard", **variables)
        assert reason and "git init /tmp/probe && git -C /tmp/probe commit" in reason, command


def test_variables_of_the_environment_name_the_directory(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("CREW_WT_DIR", str(tmp_path))
    assert guard.actions('git -C "$CREW_WT_DIR/wt" commit --amend --no-edit', str(repo)) == set()
    assert guard.actions('cd "$CREW_WT_DIR/wt" && git commit --amend', str(repo)) == set()
    assert guard.actions('cd "$CREW_WT_DIR" && git -C api commit --amend', str(repo)) == {"rewrite"}


def bash(run, command, cwd, agent="crew-lead", **kwargs):
    call = {"tool_name": "Bash", "tool_input": {"command": command}, "agent_type": agent, "cwd": str(cwd)}
    return run(call, **kwargs)


def modes(run, data, repo="tegulis/api"):
    path = run.home / ".crew-claude/git" / f"{repo}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))


def test_without_a_file_every_action_is_left_to_the_lead(run, repo):
    assert bash(run, "git push --force origin main && gh pr merge 3", repo) is None


def test_a_denied_action_is_refused_and_the_others_pass(run, repo):
    modes(run, {"modes": {"pr-merge": "deny", "push-new": "auto", "push": "ask"}})
    reason = bash(run, "gh pr merge 3 --squash", repo)
    assert "sets `pr-merge` to `deny`" in reason and "tegulis/api.json" in reason
    assert bash(run, "git push origin feature && gh pr create --fill", repo) is None
    assert "`pr-merge`" in bash(run, "git status; gh pr merge 3", repo)


def test_pull_and_merge_have_modes_of_their_own(run, repo):
    modes(run, {"modes": {"merge": "deny", "pull": "auto", "rewrite": "auto"}})
    assert bash(run, "git pull --ff-only && git merge --ff-only @{u}", repo) is None
    assert "sets `merge` to `deny`" in bash(run, "git merge --ff-only feature", repo)
    assert "sets `merge` to `deny`" in bash(run, "git pull origin feature", repo)
    modes(run, {"modes": {"pull": "deny"}})
    assert "sets `pull` to `deny`" in bash(run, "git pull --ff-only", repo)
    assert bash(run, "git merge --no-ff feature", repo) is None


def test_an_unknown_target_takes_the_strictest_mode(run, repo):
    modes(run, {"modes": {"push": "deny", "push-new": "auto"}})
    assert bash(run, "git push origin feature", repo) is None
    assert "`push`" in bash(run, "git push https://example.com/o/r feature", repo)


def test_the_modes_of_another_project_do_not_apply(run, repo):
    modes(run, {"modes": {"push": "deny"}}, repo="tegulis/other")
    assert bash(run, "git push origin main", repo) is None
    modes(run, {"modes": {"push": "deny"}}, repo="api-12345678")
    assert "`push`" in bash(run, "git push origin main", repo, repo="api-12345678")


@pytest.fixture
def project(tmp_path):
    """A checkout of tegulis/api that holds a repository of tegulis/lib, one too deep for the hook, and one without a
    remote on GitHub."""
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    checkout = tmp_path / "project"
    for path, url in (("", "https://github.com/tegulis/api.git"), ("libs/lib", "git@github.com:Tegulis/Lib.git"),
                      ("a/b/c/deep", "https://github.com/tegulis/deep"), ("tools", "https://example.com/tools.git")):
        subprocess.run(["git", "init", "-q", "-b", "main", str(checkout / path)], env=env, check=True)
        subprocess.run(["git", "-C", str(checkout / path), "remote", "add", "origin", url], env=env, check=True)
    subprocess.run(["git", "-C", str(checkout), "remote", "add", "upstream", "https://github.com/up/api"], env=env,
                   check=True)
    return checkout


def test_each_repository_of_the_project_has_its_own_modes(run, project):
    modes(run, {"modes": {"pr-merge": "deny"}}, repo="tegulis/lib")
    lead = {"repo": "tegulis/api", "CREW_PROJECT": str(project)}
    for command in ("gh pr merge 3 --squash -R tegulis/lib", "gh -R https://github.com/tegulis/lib pr merge 3 -s",
                    "gh api -X PUT repos/Tegulis/Lib/pulls/3/merge", f"cd {project}/libs/lib && gh pr merge 3 --merge",
                    'cd libs/lib && gh pr merge 3 --repo "$(git remote get-url --push origin)"'):
        assert "tegulis/lib.json sets `pr-merge` to `deny`" in bash(run, command, project, **lead), command
    for command in ("gh pr merge 3 -R tegulis/api", "gh pr merge 3", "gh pr merge 3 -R up/api",
                    'gh pr merge 3 --repo "$(git remote get-url --push origin)"', "gh api -X PUT repos/{owner}/{repo}/pulls/3/merge",
                    f"git -C {project}/libs/lib push origin main", f"git -C {project}/tools push origin main"):
        assert bash(run, command, project, **lead) is None, command
    modes(run, {"modes": {"push-new": "deny"}}, repo="tegulis/lib")
    assert "tegulis/lib.json sets `push-new`" in bash(run, f"git -C {project}/libs/lib push origin main", project, **lead)
    modes(run, {"modes": {"rewrite": "deny"}}, repo="tegulis/lib")
    assert "tegulis/lib.json sets `rewrite`" in bash(run, f"git -C {project}/libs/lib commit -m x", project, **lead)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 3 -R other/repo",
        "gh api -X POST repos/other/repo/issues -f title=x",
        "gh repo sync other/fork",
        "git push https://github.com/other/repo main",
        "gh pr close 3 -R tegulis/deep",
    ],
)
def test_the_lead_acts_on_no_repository_outside_the_project(run, project, command):
    lead = {"repo": "tegulis/api", "CREW_PROJECT": str(project)}
    assert "crew-lead acts only on the repositories that a remote" in bash(run, command, project, **lead)
    assert bash(run, "gh pr view 3 -R other/repo && gh api repos/other/repo/pulls", project, **lead) is None


def test_a_repository_the_hook_cannot_tell_is_refused(run, project):
    lead = {"repo": "tegulis/api", "CREW_PROJECT": str(project)}
    for command in ('gh pr merge 3 -R "$REPO"', "gh pr close 3 -R ghe.example.com/o/r", "gh issue close 3 -R ''"):
        assert "cannot tell which GitHub repository" in bash(run, command, project, **lead), command
    assert bash(run, 'gh pr view 3 -R "$REPO"', project, **lead) is None


def test_the_repositories_a_command_acts_on(repo, monkeypatch):
    monkeypatch.setenv("CREW_REPO", "tegulis/api")
    assert guard.repositories("gh pr merge 3 -R O/R && gh pr view -R x/y && gh -R a/b issue close 1", str(repo)) == {
        "o/r", "a/b"
    }


def test_a_file_with_an_identity_is_valid(run, repo):
    modes(run, {"identity": {"name": "Ada Lovelace", "email": "ada@example.com"}, "modes": {"push": "deny"}})
    assert "sets `push` to `deny`" in bash(run, "git push origin main", repo)


@pytest.mark.parametrize(
    "data", ["{", "[]", {"modes": {"fetch": "deny"}}, {"modes": {"push": "never"}}, {"mode": {}}, {"signed-commits": 1},
     {"merge-method": "ff"}, {"identity": "Greg"}, {"identity": {"name": "Greg"}},
     {"identity": {"name": "", "email": "g@x"}}],
)
def test_a_broken_file_denies_every_action(run, repo, data):
    modes(run, data)
    assert "Until it is fixed or removed" in bash(run, "git push origin feature", repo)
    assert bash(run, "git status", repo) is None


@pytest.mark.parametrize(
    "method, passes, refused",
    [
        ("fast-forward", ["git merge --ff-only feature", "git pull --ff-only", "git push origin HEAD:refs/heads/main"],
         ["gh pr merge 3 --rebase", "git merge --no-ff feature", "git pull --rebase origin feature",
          "git merge --ff-only --no-ff feature", "git pull --ff-only --no-ff",
          "git merge --ff-only --no-f feature"]),
        ("merge", ["gh pr merge 3 --merge", "gh api -X PUT repos/tegulis/api/pulls/3/merge", "git merge --no-ff feature"],
         ["gh pr merge 3 --squash", "git merge --ff-only feature", "git merge feature"]),
        ("squash", ["gh pr merge 3 --squash --auto", "git merge --squash feature", "gh pr merge 3 --disable-auto",
                    "git merge --ff-only origin/main", "git pull --rebase", "gh pr merge --help"],
         ["gh pr merge 3 --merge", "gh api -X PUT repos/tegulis/api/pulls/3/merge -f merge_method=rebase",
          "git merge --squash --no-sq feature"]),
        ("rebase", ["gh pr merge 3 --rebase", "git merge --ff-only feature", "git pull --rebase"],
         ["gh pr merge 3", "git merge --no-ff feature", "git pull --rebase=False origin feature",
          "git pull --rebase= origin feature", "git pull -r0 origin feature",
          "git pull --rebase --no-reb origin feature"]),
    ],
)
def test_the_merge_method_of_the_project_is_enforced(run, repo, method, passes, refused):
    modes(run, {"merge-method": method})
    for command in passes:
        assert bash(run, command, repo) is None, command
    for command in refused:
        assert f"sets `merge-method` to `{method}`" in bash(run, command, repo), command


def test_a_merge_the_hook_cannot_tell_is_named_so(run, repo):
    modes(run, {"merge-method": "squash"})
    assert "merges by a method it cannot tell. Merge with `gh pr merge --squash`" in bash(run, "gh pr merge 3", repo)
    assert "merges by `merge`." in bash(run, "gh pr merge 3 --merge", repo)
    assert "is `pull`, which takes no method: `git pull --ff-only` or `git merge --ff-only @{u}`" in bash(
        run, "git merge --ff-only feature", repo
    )


def test_without_a_merge_method_every_method_is_left_to_the_lead(run, repo):
    modes(run, {"modes": {"pr-merge": "auto"}})
    assert bash(run, "gh pr merge 3 && git merge feature && git pull", repo) is None


def test_a_denied_action_is_named_before_the_merge_method(run, repo):
    modes(run, {"modes": {"pr-merge": "deny"}, "merge-method": "squash"})
    assert "sets `pr-merge` to `deny`" in bash(run, "gh pr merge 3 --merge", repo)


def test_an_allowed_merge_takes_the_merge_method(run, repo):
    modes(run, {"modes": {"merge": "auto", "pull": "auto"}, "merge-method": "fast-forward"})
    assert bash(run, "git merge --ff-only feature && git pull --ff-only", repo) is None
    assert "this command merges by a method it cannot tell" in bash(run, "git pull", repo)
    assert "sets `merge-method` to `fast-forward`" in bash(run, "git merge --no-ff feature", repo)
    assert "sets `merge-method` to `fast-forward`" in bash(run, "git pull --rebase origin feature", repo)


def test_scratch_merges_of_subagents_pass_whatever_the_method(run, repo, tmp_path):
    modes(run, {"merge-method": "fast-forward"})
    assert bash(run, f"git -C {tmp_path / 'wt'} merge --no-ff main", repo, "crew-worker-standard") is None
    assert "Only crew-lead" in bash(run, "gh pr merge 3 --rebase", repo, "crew-worker-standard")


def test_a_project_jail_without_a_project_key_denies_every_action(run, repo, tmp_path):
    call = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "agent_type": "crew-lead"}
    call["cwd"] = str(repo)
    env = {"HOME": str(run.home), "PATH": os.environ["PATH"], "CREW_REPO": "", "CREW_SLUG": "api-12345678"}
    found = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), capture_output=True, text=True, env=env)
    assert "CREW_REPO is empty in a project jail" in found.stdout
    # The maintain session has no project.
    del env["CREW_SLUG"]
    found = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), capture_output=True, text=True, env=env)
    assert found.stdout == ""


@pytest.mark.parametrize("agent", ["crew-lead", "crew-worker-standard", "crew-maintain"])
def test_a_command_the_hook_cannot_read_is_refused_whatever_the_modes(run, repo, agent):
    modes(run, {"modes": {action: "auto" for action in guard.ACTIONS}})
    reason = bash(run, "echo 'git push origin main' | bash", repo, agent)
    assert "cannot read this command, which names `git` or `gh`" in reason
    assert "it pipes commands into a shell. Run them directly" in reason
    assert "Close it, or pass text through a file" in bash(run, "git commit -m 'unclosed", repo, agent)
    assert bash(run, "echo 'unclosed", repo, agent) is None


def test_the_maintain_session_refuses_a_command_it_cannot_read(run, repo):
    call = {"tool_name": "Bash", "tool_input": {"command": "gh pr merge 3 'x"}, "agent_type": "crew-maintain"}
    call["cwd"] = str(repo)
    env = {"HOME": str(run.home), "PATH": os.environ["PATH"]}
    found = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), capture_output=True, text=True, env=env)
    assert "cannot read this command" in found.stdout


# Commands the way agents write them, joined at random, and random text: every one is read, and none crashes.
FORMS = [
    "git status --short", "git log --oneline -3", "git -C /tmp/x diff HEAD~1 -- src", "git commit -qm \"Fix (a) it's\"",
    "git commit -F - <<'EOF'\nSubject 'quoted' and $(x)\n\nBody `code`\nEOF",
    "git commit -m \"$(cat <<'EOF'\nSubject (x)\n\nBody it's\nEOF\n)\"",
    "gh pr create --title 't' --body-file - <<'EOF'\nbody `code` $x #1\nEOF",
    "gh api repos/o/r/pulls/3 --jq '.head.sha'",
    "gh api graphql -f query='query { viewer { login } }'", "echo \"$(git rev-parse HEAD)\"",
    "for c in $(git rev-list HEAD~3..HEAD); do git show --stat \"$c\"; done",
    "if git diff --quiet; then echo clean; fi",
    "git log --format='%H %s' | head -5", "git diff > /tmp/d.patch 2>&1", "(cd /tmp && git status)",
    "x=$(git branch --show-current); echo \"$x\"", "echo $'a\\tb' | git hash-object --stdin",
    "bash -c 'git status && git log -1'", "[[ -n \"$(git status --porcelain)\" ]] && echo dirty",
    "git log --oneline | while read -r h s; do echo \"$h\"; done", "sed -n '1,5p' <(git show HEAD:README.md)",
    "echo $((1 + $(git rev-list --count HEAD)))", "GIT_PAGER=cat git log -1", "timeout 30 git fetch -q origin",
    "uv run pytest -q 2>&1 | tail -3 && git status --short", "git grep -n 'a|b' -- '*.md' || true",
    "case $x in a|b) git status;; *) echo no;; esac", "echo ${HOME:-/root} `date` && git stash list",
]


def test_the_commands_agents_write_are_read(repo, monkeypatch):
    monkeypatch.setattr(guard, "git", lambda directory, *args: None)
    rng = random.Random(1)
    for _ in range(500):
        forms = rng.sample(FORMS, rng.randint(1, 4))
        command = forms[0]
        for form in forms[1:]:
            # A here-document ends at its own line, so what follows it starts on a new one.
            joint = "\n" if command.endswith("EOF") else rng.choice(["; ", " && ", " || ", "\n", " | "])
            command += joint + form
        if rng.random() < 0.2:
            command = "bash -c '" + command.replace("'", "'\\''") + "'"
        assert guard.unreadable(command, str(repo)) == [], command


def test_random_text_never_crashes_the_hook(repo, monkeypatch):
    monkeypatch.setattr(guard, "git", lambda directory, *args: None)
    pieces = [*FORMS, "git", "gh", "push", "merge", "pr", "'", '"', "`", "$(", ")", "(", "${", "}", "$((", "<<", "<<-",
              "<<<", "'EOF'", "EOF", "\n", ";", "&&", "|", "&", ">", "2>&1", "<(", "#", "\\", "$'", "\\x67", "x=git",
              "$x", "for", "in", "do", "case", "esac", "eval", "bash -c", "--help", " ", " "]
    rng = random.Random(2)
    for _ in range(3000):
        if rng.random() < 0.5:
            command = "".join(rng.choice(pieces) + rng.choice(["", " "]) for _ in range(rng.randint(1, 30)))
        else:
            command = "".join(rng.choice("gith $()`'\"\\;&|<>{}#\n -=x") for _ in range(rng.randint(1, 60)))
        assert isinstance(guard.findings(command, str(repo)), set), command


@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_only_the_lead_changes_the_modes(run, tool):
    path = str(run.home / ".crew-claude/git/tegulis/api.json")
    assert "Only crew-lead changes the modes" in edit(run, "crew-worker-standard", path, tool)
    assert "Only crew-lead changes the modes" in edit(run, "crew-reviewer-standard", path, tool)
    assert edit(run, "crew-lead", path, tool) is None
    assert edit(run, "crew-worker-standard", str(run.home / ".crew-claude/notes/n.md"), tool) is None


def test_a_project_key_that_leaves_the_directory_is_refused(run, repo):
    assert "names no project" in bash(run, "git push origin main", repo, repo="../../etc/passwd")
    assert "names no project" in bash(run, "git push origin main", repo, repo="tegulis/..")


@pytest.mark.parametrize("agent", ["crew-worker-standard", "crew-reviewer-frontier", "crew-judge-standard"])
def test_subagents_take_no_action_whatever_the_modes(run, repo, tmp_path, agent):
    modes(run, {"modes": {action: "auto" for action in guard.ACTIONS}})
    assert "Only crew-lead" in bash(run, "git push origin crew-tmp/run/1/main", repo, agent)
    assert "Only crew-lead" in bash(run, "gh pr comment 3 --body x", repo, agent)
    assert "Only crew-lead" in bash(run, "git branch -D feature", repo, agent)
    assert "Only crew-lead" in bash(run, "git pull --ff-only", repo, agent)
    assert "Only crew-lead" in bash(run, "git push -o --help --force origin main", repo, agent)
    assert "Only crew-lead" in bash(run, "git merge --no-ff feature", repo, agent)
    assert bash(run, f"git -C {tmp_path / 'wt'} commit --amend --no-edit", repo, agent) is None
    assert bash(run, "git log && gh pr view 3", repo, agent) is None


def test_the_actions_match_the_lead_prompt():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# Git and GitHub actions\n")[1].split("\n# ")[0]
    assert re.findall(r"^\| `([a-z-]+)` \|", section, re.MULTILINE) == list(guard.ACTIONS)


def test_bash_calls_reach_the_guard():
    settings = json.loads(harness.packaged_files()["managed-settings.json"])
    assert "Bash" in settings["hooks"]["PreToolUse"][0]["matcher"].split("|")
