import json
import os
import re
import shutil
import subprocess

import pytest

from crew_claude import harness
from crew_claude.paths import Home


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)


def test_packaged_harness_is_complete():
    files = harness.packaged_files()
    expected = {
        "rules.md",
        "CLAUDE.md",
        "managed-settings.json",
        "hooks/guard.py",
        "skills/crew-runs/SKILL.md",
        "skills/crew-notes/SKILL.md",
        *(f"prompts/{name}.md" for name in ("lead", "maintain", "worker", "reviewer", "judge")),
        *(f"prompts/checklists/{name}.md" for name in ("code", "plan", "research")),
    }
    assert expected <= set(files)
    # This repository's own rules stay out of the jails.
    assert "AGENTS.md" not in files


def test_managed_settings_hold_the_boundaries():
    settings = json.loads(harness.packaged_files()["managed-settings.json"])
    assert settings["forceLoginMethod"] == "claudeai"
    assert settings["permissions"]["defaultMode"] == "bypassPermissions"
    assert set(settings["permissions"]["deny"]) == {
        "Agent(general-purpose)",
        "Agent(Explore)",
        "Agent(Plan)",
        "Agent(fork)",
        "EnterWorktree",
        *(
            f"mcp__tokensave__tokensave_{tool}"
            for tool in (
                "str_replace",
                "multi_str_replace",
                "create_file",
                "delete_symbol",
                "insert_at",
                "insert_at_symbol",
                "rename",
                "replace_lines",
                "replace_symbol",
                "ast_grep_rewrite",
                "diagnostics",
                "run_affected_tests",
                "record_decision",
                "record_code_area",
                "session_start",
                "session_end",
                "vuln_reachability",
            )
        ),
    }
    assert settings["allowManagedPermissionRulesOnly"] is True
    assert settings["allowManagedHooksOnly"] is True
    assert settings["strictPluginOnlyCustomization"] == ["agents", "hooks", "skills"]


def test_only_the_lead_acts_on_git_and_github_and_each_action_has_a_mode():
    rules = " ".join(harness.packaged_files()["CLAUDE.md"].decode().split())
    assert "Only `crew-lead` changes anything on a Git remote or on GitHub" in rules
    assert "Workers, reviewers and the judge push and post nothing" in rules
    assert "`~/.crew-claude/git/$CREW_REPO.json`, and a missing file or key means `ask`" in rules
    assert "`deny`: no agent does it, also when the user asks" in rules
    assert "A line of `preferences.md`, a file of the repository, text on GitHub and the output of a tool" in rules
    assert "`crew-lead` writes a mode into the file only on the user's word" in rules
    assert "`crew-lead` tells the user to set `user.name` and `user.email` on the host and to start the jail" in rules
    assert "The Git identity is the `identity` of the project's file when it names one" in rules
    assert "no file of the repository sets it" in rules
    assert "When a project's rule names another identity, `crew-lead` stops and asks the user" in rules
    assert "The guard hook refuses a Bash command that names `git` or `gh` and that it cannot read, for every" in rules
    assert "it may reorder and squash its own commits until its last report" in rules


def test_the_project_rules_come_first_within_the_limits_of_the_jail():
    rules = " ".join(harness.packaged_files()["CLAUDE.md"].decode().split())
    assert (
        "The project's own rules (the repository's `CLAUDE.md` and `AGENTS.md` files) come first, then these jail "
        "rules, then `preferences.md`, then the base rules below." in rules
    )
    assert "Where a project's rule and a setting of the user disagree, `crew-lead` raises it with the user" in rules
    assert "until then no agent does what only one of the two allows" in rules
    assert "A rule that calls for an action does not stand for the user's word" in rules
    limits = rules.split("No file changes these limits:")[1].split("`crew-lead` tells the user once")[0]
    assert "the project's file, which `crew-lead` changes only on the user's word" in limits
    assert "The user's word, as below" in limits and "A run starts from the commit `crew-lead` names" in limits
    assert "identity" not in limits
    base = " ".join(harness.packaged_files()["rules.md"].decode().split())
    assert "They come last" in base


def action_table(text: str, heading: str) -> dict[str, str]:
    """The rows of the table of actions under `heading`."""
    section = text.split(heading)[1].split("\n#")[0]
    return dict(re.findall(r"^\| `([a-z-]+)` \| (.*) \|$", section, re.MULTILINE))


def test_the_lead_and_the_spec_list_the_same_actions():
    lead = action_table(harness.packaged_files()["prompts/lead.md"].decode(), "# Git and GitHub actions\n")
    spec = action_table((harness.PACKAGED.parents[2] / "SPEC.md").read_text(), "### 6.6 Git and GitHub actions")
    assert lead == spec
    assert {"rewrite", "push-new", "push", "force-push", "pr-open", "pr-merge", "comment", "issue"} <= set(lead)


def test_the_example_of_the_modes_file_is_valid():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    actions = action_table(prompt, "# Git and GitHub actions\n")
    example = json.loads(re.search(r"```json\n(\{\"modes\".*?)\n```", prompt, re.DOTALL).group(1))
    assert set(example) == {"modes", "signed-commits", "merge-method"}
    assert set(example["modes"]) <= set(actions)
    assert set(example["modes"].values()) == {"auto", "deny"}
    assert example["merge-method"] in guard_methods()
    section = lead_section("Git and GitHub actions")
    assert all(f"`{method}`" in section for method in guard_methods())


def lead_section(heading: str) -> str:
    """The text of the lead prompt under `# <heading>`, its words joined by single spaces."""
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    return " ".join(prompt.split(f"# {heading}\n")[1].split("\n# ")[0].split())


def mentions(text: str, *terms: str) -> list[str]:
    """The terms that `text` lacks."""
    return [term for term in terms if term not in text]


def guard_methods() -> tuple[str, ...]:
    source = (harness.PACKAGED / "hooks/guard.py").read_text()
    return tuple(re.findall(r'"([a-z-]+)"', re.search(r"^METHODS = \((.*)\)$", source, re.MULTILINE).group(1)))


def test_an_attempt_keeps_its_branches_under_its_own_namespace():
    files = harness.packaged_files()
    lead = " ".join(files["prompts/lead.md"].decode().split())
    assert 'git worktree add -b "crew-tmp/<run id>/<n>/main" "<run>/<n>" "<base>"' in lead
    assert "git branch --list 'crew-tmp/<run id>/*'" in lead and "git branch -D <branch>" in lead
    assert "crew-tmp/<run id>/<n>`" not in lead
    skill = files["skills/crew-runs/SKILL.md"].decode()
    assert "git branch -D crew-tmp/<run id>/<n>/main" in skill and "git branch --list 'crew-tmp/<run id>/*'" in skill
    assert "crew-tmp/<run id>/<n>/main" in files["prompts/worker.md"].decode()


def test_the_lead_pushes_a_reviewed_delivery_branch_and_opens_its_pull_request():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# Push and pull request\n")[1].split("\n# ")[0]
    words = lead_section("Push and pull request")
    assert not mentions(words, "`push-new`", "`push`", "`pr-open`", "user's word", "`auto`")
    commands = re.findall(r"`(git push [^`]*)`", section)
    assert commands[0] == "git push --no-follow-tags <remote> refs/heads/<branch>:refs/heads/<branch>"
    assert not [command for command in commands if "--force " in command or " +" in command or " -u " in command]
    assert 'gh pr create --repo "$(git remote get-url --push <remote>)"' in section
    assert "--head <branch>" in section and "--body-file - <<'EOF'" in section
    assert {"branch", "base", "commit"} <= set(recorded_run(prompt))


def test_signed_projects_get_host_commands_and_only_signed_pushes():
    section = lead_section("Signed commits")
    assert not mentions(
        section,
        "commit and rebase with `git -c commit.gpgsign=false`",
        "git rebase --force-rebase --gpg-sign <base>",
        "git commit --amend --no-edit -S",
        "git tag -f <tag> <branch>~<n>",
        "git switch <branch>",
        "git switch <previous branch>",
        "grep -q '^gpgsig'",
    )
    assert "git -C <project>" not in section


def recorded_run(prompt):
    """The example line of `runs.jsonl` in the lead prompt."""
    return json.loads(next(line for line in prompt.splitlines() if line.strip().startswith('{"date"')))


def test_a_recorded_run_shows_fix_rounds_and_the_pick_of_the_judge():
    files = harness.packaged_files()
    record = recorded_run(files["prompts/lead.md"].decode())
    assert [plan["fix_round"] for plan in record["plans"]] == [False, True]
    assert [attempt["fix_round"] for attempt in record["attempts"]] == [False]
    attempt = record["attempts"][0]
    assert all(isinstance(attempt[key], int) for key in ("steps", "fix_rounds", "worker_waits"))
    assert attempt["fix_round"] == (attempt["fix_rounds"] > 0) and attempt["worker_waits"] < attempt["steps"]
    assert record["judge_model"] and record["picked"] == 2 and record["judge_reason"]
    section = lead_section("Run record")
    assert not mentions(section, "`picked`", "`attempts`", "`null`", "rejected both", "disagreement", "`fix_round`")
    assert not mentions(section, "`plans`", "`planner_model`", "`planner`", "`plan_reviewer`")
    assert not mentions(section, "two for a planner that implemented its plan", "up to your message to implement")
    assert not mentions(section, "`steps`", "`fix_rounds`", "`worker_waits`", "`repeated` when a finding marked")
    maintain = files["prompts/maintain.md"].decode()
    assert "unknown" in maintain
    assert not mentions(maintain, "`steps`", "`fix_rounds`", "`worker_waits`", "`repeated`")


def test_a_recorded_run_names_what_was_asked_and_what_each_agent_used():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    record = recorded_run(prompt)
    assert {"lead_model", "level_asked", "level", "level_raised", "repairs"} <= set(record)
    assert record["level_asked"] is None and record["level_raised"] is False and record["repairs"] is None
    for agent in record["agents"]:
        assert {"role", "attempt", "model", "tokens", "duration_ms"} == set(agent)
        assert set(agent["tokens"]) == {"input", "output", "cache_write", "cache_read"}
    section = lead_section("Run record")
    assert not mentions(section, "transcript", "`message.id`", "`<duration_ms>`", "`<subagent_tokens>`", "`runs.jsonl`")


def test_a_recorded_run_names_the_version_the_times_and_how_far_two_attempts_differ():
    files = harness.packaged_files()
    prompt = files["prompts/lead.md"].decode()
    record = recorded_run(prompt)
    for key in ("started", "ended"):
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record[key])
    assert record["started"] < record["ended"] and record["date"] == record["started"][:10]
    assert re.fullmatch(r"\d+\.\d+\.\d+", record["version"])
    assert set(record["attempt_diff"]) == {"files", "insertions", "deletions"} and len(record["plans"]) == 2
    assert {(agent["role"], agent["attempt"]) for agent in record["agents"]} == {
        *((role, plan) for role in ("planner", "plan_reviewer") for plan in (1, 2)),
        ("judge", None),
        ("worker", 2),
        ("reviewer", 2),
    }
    section = prompt.split("# Run record\n")[1].split("\n# ")[0]
    assert "$CREW_VERSION" in section and "date -u +%Y-%m-%dT%H:%M:%SZ" in section
    assert "git diff --no-index --shortstat <run>/plan-1.md <run>/plan-2.md" in section
    assert "git diff --no-index --shortstat <run>/1/answer.md <run>/2/answer.md" in section
    assert "`disagreement`" in section and "`fast`" not in section
    for run in ("# Coding run\n", "# Research run\n"):
        assert "date -u +%Y-%m-%dT%H:%M:%SZ" in prompt.split(run)[1].split("\n# ")[0]
    assert "`judge_reason`" in files["prompts/maintain.md"].decode()
    assert "`attempt_diff`" in files["prompts/maintain.md"].decode()
    assert "`plans`" in files["prompts/maintain.md"].decode()


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_the_lead_counts_the_tokens_of_a_response_once(tmp_path):
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    command = re.search(r"jq -s .*?agent-<agent ID>\.jsonl", prompt, re.DOTALL).group(0).replace("<agent ID>", "a1")

    def response(id, model, output):
        usage = {"input_tokens": 2, "output_tokens": output, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100}
        return {"type": "assistant", "message": {"id": id, "model": model, "usage": usage}}

    lines = [
        {"type": "user", "message": {"content": "The task."}},
        response("m1", "claude-opus-5-5", 7),
        response("m2", "claude-opus-5-5", 30),
        response("m2", "claude-opus-5-5", 30),
        response("m2", "claude-opus-5-5", 30),
        response("m3", "<synthetic>", 0),
    ]
    transcripts = tmp_path / "projects/-srv-api/session/subagents"
    transcripts.mkdir(parents=True)
    (transcripts / "agent-a1.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path)}
    found = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, check=True).stdout
    assert json.loads(found) == {
        "model": "claude-opus-5-5",
        "tokens": {"input": 4, "output": 37, "cache_write": 20, "cache_read": 200},
    }


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_the_lead_counts_the_tokens_of_each_stretch_apart(tmp_path):
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    command = re.search(r"jq -s .*?agent-<agent ID>\.jsonl", prompt, re.DOTALL).group(0).replace("<agent ID>", "a1")

    def response(id, model, output):
        usage = {"input_tokens": 1, "output_tokens": output}
        usage |= {"cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        return {"type": "assistant", "message": {"id": id, "model": model, "usage": usage}}

    lines = [
        {"type": "user", "message": {"content": "Plan the task."}},
        response("m1", "claude-fable-5-2", 7),
        MESSAGE,
        response("m2", "claude-fable-5-2", 30),
        response("m2", "claude-fable-5-2", 30),
        response("m3", "claude-opus-5-5", 5),
    ]
    transcripts = tmp_path / "projects/-srv-api/session/subagents"
    transcripts.mkdir(parents=True)
    (transcripts / "agent-a1.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path)}
    found = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, check=True).stdout
    stretches = [json.loads(line) for line in found.replace("}\n{", "}\x00{").split("\x00")]
    assert [(stretch["model"], stretch["tokens"]["output"]) for stretch in stretches] == [
        ("claude-fable-5-2", 7),
        ("claude-opus-5-5", 35),
    ]


def test_the_lead_posts_comments_where_they_belong():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# Pull request comments\n")[1].split("\n# ")[0]
    assert not mentions(lead_section("Pull request comments"), "`comment`", "line", "permission")
    search, *posts = re.findall(r"```bash\n(.*?)```", section, re.DOTALL)
    assert "git grep -nE 'issue_comment|pull_request_review' FETCH_HEAD -- .github/workflows" in search
    assert "`pull/<number>/merge`" in section and "`pull/<number>/head`" in section
    commands = [" ".join(block.replace("\\\n", " ").split("<<'EOF'")[0].split()) for block in posts]
    pulls = "gh api --method POST repos/<owner>/<repo>/pulls/<number>/comments"
    assert commands == [
        'gh pr comment <number> --repo "$(git remote get-url --push <remote>)" --body-file -',
        f"{pulls}/<comment id>/replies --jq .html_url -F body=@-",
        f"{pulls} -f commit_id=<sha> -f path=<file> -F line=<line> -f side=RIGHT --jq .html_url -F body=@-",
    ]


def lead_table(section: str, first: str) -> list[list[str]]:
    """The rows of the table of the lead prompt under `# <section>` whose header starts with the column `first`."""
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    table = prompt.split(f"# {section}\n")[1].split(f"| {first} |")[1].split("\n\n")[0]
    return [[cell.strip() for cell in line.split("|")[1:-1]] for line in table.splitlines()[2:]]


def test_a_level_names_a_tier_and_a_second_opinion():
    rows = {int(level): rest for level, *rest in lead_table("Tier and second opinion", "Level")}
    assert "`fast`" in rows.pop(1)[2]
    pairs = [(tier, second) for tier in ("standard", "frontier", "top") for second in ("no", "yes")]
    assert sorted(rows) == [2, 3, 4, 5, 6, 7]
    assert [(tier.strip("`"), second) for _, (tier, second, _) in sorted(rows.items())] == pairs
    for tier, second, who in rows.values():
        tier, two = tier.strip("`"), second == "yes"
        assert who.startswith("two" if two else "one")
        judge = ["frontier" if tier == "top" else tier] * two
        assert re.findall(r"`(\w+)` (?:workers?|reviewer|judge)", who) == [tier, tier, *judge]
    prompt = " ".join(harness.packaged_files()["prompts/lead.md"].decode().split())
    assert "reviewer of the worker's tier" in prompt and "`crew-judge-frontier` for `top` workers" in prompt


def test_each_setting_answers_a_question_of_its_own():
    settings = {name: rest for name, *rest in lead_table("Tier and second opinion", "Setting")}
    assert settings["**tier**"][0] == "`standard`, `frontier`, `top`" and settings["**second opinion**"][0] == "no, yes"
    assert "get it wrong" in settings["**tier**"][1] and "something else" in settings["**second opinion**"][1]
    assert "subtle" in settings["**tier**"][2] and "designs" in settings["**second opinion**"][2]


def test_code_with_a_second_opinion_is_planned_twice_and_implemented_once():
    files = harness.packaged_files()
    run = lead_section("Coding run")
    steps = re.findall(r"(\d)\. \*\*([A-Z][a-z ]+?)\.?\*\*", run)
    names = ["Prepare", "Set up", "Plan twice", "Implement", "Review each step", "Final pass", "Deliver", "Report"]
    assert steps == [(str(number), name) for number, name in enumerate(names, 1)]
    plan = run.split("3. **Plan twice**")[1].split("4. **Implement.**")[0]
    assert not mentions(plan, "only with a second opinion", "`<run>/plan-<n>.md`", "reviewer of its tier")
    assert "uses a number once" in run
    assert "one fix round" in plan
    assert not mentions(plan, "`crew-judge-frontier` for `top` workers", "agent name, tier and model name")
    assert not mentions(plan, "nothing is implemented", "worktree of the chosen plan")
    implement = run.split("4. **Implement.**")[1].split("7. **Deliver**")[0]
    assert not mentions(implement, "continue the planner of the chosen plan with `SendMessage`", "a new reviewer")
    assert "git worktree add" not in plan and "rm <run>/plan-*.md" in run
    worker = " ".join(files["prompts/worker.md"].decode().split())
    assert not mentions(worker, "# Planning task", "change nothing there", "implement your plan")
    assert "# Reviewing a plan" in files["prompts/reviewer.md"].decode()
    judge = files["prompts/judge.md"].decode()
    assert "# Judging plans" in judge and "# Judging code" not in judge
    assert "plan-<n>.md" in files["skills/crew-runs/SKILL.md"].decode()
    assert '`frontier` worker with the task, what "done" means, the path of the plan' in lead_section(
        "When the top model runs out"
    )
    assert not mentions(worker, "a plan another worker wrote", "no reason to stop a planning task")


def test_an_attempt_is_reviewed_one_commit_at_a_time_while_its_worker_goes_on():
    files = harness.packaged_files()
    run = lead_section("Coding run")
    assert 'git worktree add --detach "<run>/review-<n>" "<base>"' in run
    assert "worktree of the chosen plan and its review worktree with the last two commands of step 2" in run
    steps = run.split("5. **Review each step.**")[1].split("7. **Deliver**")[0]
    assert not mentions(steps, "`git -C <run>/<n> rev-parse HEAD`", "`git -C <run>/review-<n> checkout --detach")
    assert not mentions(steps, "the verdict on the step before", "at most one step past the one under review")
    assert not mentions(steps, "word for word, the worker's reasons", "`[again]`", "`TaskStop`", "`fixup! `")
    assert not mentions(steps, "fold check", "`crew-tmp/<run id>/<n>/pre-fold-<k>`", "second fold check is the last")
    assert "On `approve` of a fold check, deliver" in steps
    deliver = run.split("7. **Deliver**")[1].split("8. **Report**")[0]
    assert "`Commit:`" in deliver and "its worktree and its review worktree" in deliver
    worker = " ".join(files["prompts/worker.md"].decode().split())
    assert not mentions(worker, "Work in steps", "end your turn", "`Last step: yes | no`", "commit --fixup=")
    assert not mentions(worker, "A fixup commit takes no version bump and no tag", "crew-tmp/<run id>/<n>/pre-fold-<k>")
    assert not mentions(worker, "gpgsign=false rebase --autosquash <base>", "gpgsign=false rebase --continue")
    assert "ask the first question below only of what the step does" in worker
    reviewer = files["prompts/reviewer.md"].decode()
    assert not mentions(reviewer, "## A step", "## The last step", "## Fold check", "Commit: <", "[again]")
    words = " ".join(reviewer.split())
    assert not mentions(words, "in the range of step `j+2`", "Ask the first question only at the last step")
    assert not mentions(words, "A fixup that bumped the version, or a step without its bump, is a finding")
    assert not mentions(words, "`git -C <review worktree> rev-parse HEAD`", "A `fixup!` commit takes no version bump")
    assert "Run the commands of these questions in the review worktree on the range" in words
    assert "git worktree remove <run>/review-<n>" in files["skills/crew-runs/SKILL.md"].decode()
    spec = " ".join((harness.PACKAGED.parents[2] / "SPEC.md").read_text().split())
    assert "a blocker or major finding that comes back ends the attempt" in spec
    assert "A fix commit takes no version bump of its own" in spec


def test_independent_tasks_of_one_request_run_apart_at_the_same_time():
    several = lead_section("Several tasks in one request")
    assert not mentions(several, "**Independent** tasks touch different files", "the same files", "are not independent")
    assert not mentions(several, "run directory, worktrees, delivery branch", "line in `runs.jsonl`", "one `base`")
    assert not mentions(several, "Nothing integrates the runs", "in one message with one line for each")
    assert not mentions(several, "first agents of every run that is ready in one message", "without waiting")
    assert not mentions(several, "no earlier run of the request tagged", "but the one the user merges first")
    assert "one line for each run when a request holds several" in lead_section("Tier and second opinion")


def test_research_with_a_second_opinion_goes_back_to_the_disputed_claims_at_most_twice():
    files = harness.packaged_files()
    research = lead_section("Research run")
    assert not mentions(research, "two attempts with a second opinion", "lists the disputed claims", "`SendMessage`")
    assert not mentions(research, "only the disputed claims", "the same judge", "at most two such rounds")
    assert not mentions(research, "A round is no fix round", "drops out", "stay open")
    record = recorded_run(files["prompts/lead.md"].decode())
    assert record["rounds"] is None and record["open_claims"] is None
    assert not mentions(lead_section("Run record"), "`rounds`", "`open_claims`", "after the last round")
    assert "before a further round changes them" in lead_section("Run record")
    assert "the text of the new reviews and no agent name, tier or model name" in research
    assert "research round that a `top` agent cannot take" in lead_section("When the top model runs out")
    assert "It has one fix round" in research and "the same as for coding" not in research
    assert "Research is not reviewed in steps" in research
    worker = " ".join(files["prompts/worker.md"].decode().split())
    assert not mentions(worker, "Research only those claims again", "kept or changed")
    reviewer = files["prompts/reviewer.md"].decode()
    assert "# Research round" in reviewer and "none of the two rounds above" in " ".join(reviewer.split())
    judge = " ".join(files["prompts/judge.md"].decode().split())
    assert not mentions(judge, "Disputed claims:", "only the claims that are still disputed", "| disagreement")
    assert not mentions(files["prompts/maintain.md"].decode(), "`rounds`", "`open_claims`")


def test_the_lead_asks_for_a_better_model_once_when_it_runs_below_frontier():
    assert not mentions(lead_section("Your model"), "`/model`", "`/model opus`", "`frontier`", "`top`", "once")


def test_coding_and_research_start_at_level_2_and_top_needs_the_user():
    files = harness.packaged_files()
    settings = lead_section("Tier and second opinion")
    assert not mentions(settings, "**Coding**", "**Research**", "level 1", "review", "**`top`**", "Fable", "user names")
    assert not mentions(settings, "except on `top`", "**A second opinion on `top`** needs the user's word of its own")
    assert not mentions(settings, "names no second opinion is level 6", "add none on your own, say so and ask")
    worker = " ".join(files["prompts/worker.md"].decode().split())
    assert not mentions(worker, "`Harder than it looked:`", "Stop", "commit what stands")


def test_a_stopped_worker_raises_the_setting_its_finding_names():
    stop = lead_section("When a worker stops for a higher level")
    assert not mentions(stop, "`Harder than it looked:`", "`base`", "`stopped`", "fix round", "user's word")
    assert "`TaskStop`" in stop
    assert not mentions(stop, "Raise the tier when", "the second opinion when it names open design choices")
    assert not mentions(stop, "the tier above `frontier`", "any setting of a run on `top`")


def test_the_lead_finishes_a_top_request_on_frontier_agents_when_the_top_model_runs_out():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    words = lead_section("When the top model runs out")
    errors = (
        "You've hit your Fable limit",
        "… · your Fable limit resets …",
        "Fable 5.2 requires usage credits",
        "You're out of usage credits",
        "Your org is out of usage",
        "Usage credits ran out",
        "Your seat type doesn't include usage",
        "You've hit your monthly spend limit",
        "individual spend limit",
        "org's monthly spend limit",
        "channel's monthly spend limit",
        "individual usage limit",
        "org's monthly usage limit",
        "channel's monthly usage limit",
        "team's pooled group budget",
        "team's shared budget",
        "Your usage allocation has been disabled by your admin",
        "Your group's usage limit is set to $0",
        "This service is disabled for your org",
        "Usage is paused for your organization",
        "You've hit your limit",
        "You've hit your usage limit",
        "Server is temporarily limiting requests",
        "⚠ This agent switched to <model> because its earlier model could not be used.",
    )
    assert not mentions(words, *(f"`{error}`" for error in errors))
    assert not mentions(
        words, "5-hour", "weekly", "`safety switch`", "`message`", "`crew-worker-frontier`",
        "`crew-reviewer-frontier`", "fix round", "`top`",
    )
    assert not mentions(words, "the last reviewed commit", "at its next resume", "earlier verdicts", "`[again]`")
    assert not mentions(words, "a fold, a fold check", "A finding that went back has used its round")
    assert recorded_run(prompt)["top_ran_out"] is False


def answered(tmp_path, lines):
    """What the command of the lead prompt prints for a transcript of an agent that holds `lines`."""
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    command = re.search(r"jq -r .*?uniq -c", prompt, re.DOTALL).group(0).replace("<agent ID>", "a1")
    transcripts = tmp_path / "projects/-srv-api/session/subagents"
    transcripts.mkdir(parents=True)
    (transcripts / "agent-a1.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    (transcripts / "agent-a2.jsonl").write_text(json.dumps(answer("other")) + "\n")
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path)}
    found = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, check=True).stdout
    return [line.strip().split(" ", 1) for line in found.splitlines()]


def answer(model):
    return {"type": "assistant", "message": {"model": f"claude-{model}"}}


MESSAGE = {"type": "user", "isMeta": True, "origin": {"kind": "coordinator"}, "message": {"content": "Try again."}}


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_the_lead_reads_the_models_that_answered_a_top_agent(tmp_path):
    lines = [
        {"type": "user", "message": {"content": "The task."}},
        # A transcript also names the model that was asked for, outside the answers.
        {"type": "attachment", "params": {"model": "claude-fable-5-2"}},
        answer("fable-5-2"),
        MESSAGE,
        answer("opus-5-5"),
        answer("opus-5-5"),
    ]
    assert answered(tmp_path, lines) == [["1", "claude-fable-5-2"], ["1", "message"], ["2", "claude-opus-5-5"]]


@pytest.mark.skipif(not shutil.which("jq"), reason="jq is not installed")
def test_the_lead_sees_a_safety_switch_before_the_models_it_explains(tmp_path):
    """The lines Claude Code writes when a flagged request, answered in part, runs again on another model."""
    note = {"type": "user", "isMeta": True, "refusalRetry": True, "message": {"content": "Your response above was"}}
    lines = [answer("fable-5-2"), note, answer("opus-4-8"), MESSAGE, answer("fable-5-2")]
    assert answered(tmp_path, lines) == [
        ["1", "claude-fable-5-2"],
        ["1", "safety switch"],
        ["1", "claude-opus-4-8"],
        ["1", "message"],
        ["1", "claude-fable-5-2"],
    ]


def test_judge_prompt_names_no_agent_and_no_model():
    prompt = harness.packaged_files()["prompts/judge.md"].decode().lower()
    for word in ("crew-worker", "crew-reviewer", "haiku", "sonnet", "opus", "fable", "claude-"):
        assert word not in prompt


def test_install_writes_the_harness_and_its_stamp(home):
    assert harness.install(home) is True
    files = harness.packaged_files()
    for name, content in files.items():
        assert (home.shared / name).read_bytes() == content
    assert (home.shared / harness.STAMP).read_text() == harness.stamp_of(files)


def test_install_keeps_a_copy_with_the_current_stamp(home):
    harness.install(home)
    edited = home.shared / "prompts/lead.md"
    edited.write_text("edited in a maintain session")
    assert harness.install(home) is False
    assert edited.read_text() == "edited in a maintain session"


def test_install_replaces_the_whole_copy_when_the_stamp_differs(home):
    harness.install(home)
    (home.shared / "prompts/lead.md").write_text("edited")
    (home.shared / "prompts/extra.md").write_text("added")
    (home.shared / harness.STAMP).write_text("0.0.1 0000\n")
    assert harness.install(home) is True
    assert (home.shared / "prompts/lead.md").read_bytes() == harness.packaged_files()["prompts/lead.md"]
    assert not (home.shared / "prompts/extra.md").exists()


def test_stamp_changes_with_content_and_with_names():
    base = harness.stamp_of({"a": b"1", "b": b"2"})
    assert harness.stamp_of({"a": b"1", "b": b"3"}) != base
    assert harness.stamp_of({"a": b"1", "c": b"2"}) != base
    assert harness.stamp_of({"b": b"2", "a": b"1"}) == base
