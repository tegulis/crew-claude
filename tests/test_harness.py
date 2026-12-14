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
    methods = re.findall(r"`([a-z-]+)`", prompt.split("`merge-method` names how")[1].split(". ")[0])
    assert example["merge-method"] in methods
    assert set(methods) == set(guard_methods())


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
    words = " ".join(section.split())
    assert "takes the mode of `push-new`, or of `push` when the remote has the branch" in words
    assert "say so, and push it only on the user's word, also with `auto`" in words
    commands = re.findall(r"`(git push [^`]*)`", section)
    assert commands[0] == "git push --no-follow-tags <remote> refs/heads/<branch>:refs/heads/<branch>"
    assert not [command for command in commands if "--force " in command or " +" in command or " -u " in command]
    assert 'gh pr create --repo "$(git remote get-url --push <remote>)"' in section
    assert "--head <branch>" in section and "--body-file - <<'EOF'" in section
    assert {"branch", "base", "commit"} <= set(recorded_run(prompt))


def test_signed_projects_get_host_commands_and_only_signed_pushes():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# Signed commits\n")[1].split("\n# ")[0]
    assert "commit with `git -c commit.gpgsign=false`" in section
    assert "git rebase --force-rebase --gpg-sign <base>" in section
    assert "git commit --amend --no-edit -S" in section
    assert "git tag -f <tag> <branch>~<n>" in section
    assert "git switch <branch>" in section and "git switch <previous branch>" in section
    assert "worktree" in section and "git -C <project>" not in section
    assert "grep -q '^gpgsig'" in section


def recorded_run(prompt):
    """The example line of `runs.jsonl` in the lead prompt."""
    return json.loads(next(line for line in prompt.splitlines() if line.strip().startswith('{"date"')))


def test_a_recorded_run_shows_fix_rounds_and_the_pick_of_the_judge():
    files = harness.packaged_files()
    prompt = files["prompts/lead.md"].decode()
    record = recorded_run(prompt)
    assert [attempt["fix_round"] for attempt in record["attempts"]] == [False, True]
    assert record["judge_model"] is None and record["picked"] is None
    lead = " ".join(prompt.split())
    assert "`picked` is the number of the attempt the judge picked, counted from 1 in the order of `attempts`" in lead
    assert "`null` when no judge ran, the judge rejected both or reported a disagreement" in lead
    maintain = " ".join(files["prompts/maintain.md"].decode().split())
    assert "A field that a line lacks is unknown" in maintain


def test_a_recorded_run_names_what_was_asked_and_what_each_agent_used():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    record = recorded_run(prompt)
    assert {"lead_model", "level_asked", "level", "level_raised", "repairs"} <= set(record)
    assert record["level_asked"] is None and record["level_raised"] is False and record["repairs"] is None
    for agent in record["agents"]:
        assert {"role", "attempt", "model", "tokens", "duration_ms"} == set(agent)
        assert set(agent["tokens"]) == {"input", "output", "cache_write", "cache_read"}
    section = " ".join(prompt.split("# Run record\n")[1].split("\n# ")[0].split())
    assert "Take `tokens` from the agent's transcript" in section
    assert "count each response once, by `message.id`" in section
    assert "add the `<duration_ms>` of each notification of the agent" in section
    assert "The block's `<subagent_tokens>` is one number that Claude Code does not break down" in section
    assert "When a transcript or a notification is missing, leave that field out" in section
    assert "taken from `runs.jsonl` or from the user" in section


def test_a_recorded_run_names_the_version_the_times_and_how_far_two_attempts_differ():
    files = harness.packaged_files()
    prompt = files["prompts/lead.md"].decode()
    record = recorded_run(prompt)
    for key in ("started", "ended"):
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record[key])
    assert record["started"] < record["ended"] and record["date"] == record["started"][:10]
    assert re.fullmatch(r"\d+\.\d+\.\d+", record["version"])
    assert set(record["attempt_diff"]) == {"files", "insertions", "deletions"} and len(record["attempts"]) == 2
    assert record["judge_reason"] is None and record["judge_model"] is None
    assert {(agent["role"], agent["attempt"]) for agent in record["agents"]} == {
        (role, attempt) for role in ("worker", "reviewer") for attempt in (1, 2)
    }
    section = prompt.split("# Run record\n")[1].split("\n# ")[0]
    assert "$CREW_VERSION" in section and "date -u +%Y-%m-%dT%H:%M:%SZ" in section
    assert "git diff --shortstat <last commit of 1> <last commit of 2>" in section
    assert "git diff --no-index --shortstat <run>/1/answer.md <run>/2/answer.md" in section
    assert "`disagreement`" in section and "`fast`" not in section
    for run in ("# Coding run\n", "# Research run\n"):
        assert "date -u +%Y-%m-%dT%H:%M:%SZ" in prompt.split(run)[1].split("\n# ")[0]
    assert "`judge_reason`" in files["prompts/maintain.md"].decode()
    assert "`attempt_diff`" in files["prompts/maintain.md"].decode()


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


def test_the_lead_posts_comments_where_they_belong():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# Pull request comments\n")[1].split("\n# ")[0]
    assert "takes the mode of `comment`" in " ".join(section.split())
    assert "put a comment on the line it is about, or where that makes the review easier" in " ".join(section.split())
    assert "gives no permission to post one" in " ".join(section.split())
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


def test_each_level_reviews_and_judges_on_the_tier_of_its_workers():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    table = prompt.split("# Levels\n")[1].split("\n- ")[0]
    rows = [line for line in table.splitlines() if re.match(r"\| [2-6] ", line)]
    assert len(rows) == 5
    assert rows[0] == "| 2 | one `standard` worker, `standard` reviewer | research and coding |"
    assert rows[1].endswith("| |")
    assert rows[3] == "| 5 | two `frontier` workers, a `frontier` reviewer each, `frontier` judge | |"
    assert rows[4] == "| 6 | one `top` worker, `top` reviewer | only when the user asks for it |"
    for row in rows:
        workers = re.search(r"`(\w+)` workers?", row).group(1)
        assert re.search(r"`(\w+)` reviewer", row).group(1) == workers
        judge = re.search(r"`(\w+)` judge", row)
        assert (judge.group(1) == workers) if row.split("|")[2].strip().startswith("two") else not judge
    assert "start the reviewer of the worker's tier" in " ".join(prompt.split())


def test_the_lead_asks_for_a_better_model_once_when_it_runs_below_frontier():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = " ".join(prompt.split("# Your model\n")[1].split("\n# ")[0].split())
    assert "You cannot change it: the user does, with `/model`" in section
    assert "neither the `frontier` nor the `top` model of the table above" in section
    assert "say so once in a line, and suggest `/model opus`" in section
    assert "do not repeat it" in section


def test_coding_and_research_start_at_level_2_and_the_lead_weighs_the_level():
    files = harness.packaged_files()
    prompt = " ".join(files["prompts/lead.md"].decode().split())
    assert "The level is the higher of what the user asked for and what the task needs" in prompt
    assert "Never go below a level the user named" in prompt
    assert "which you judge after a short look at the code" in prompt
    assert "It never runs at level 1, because code is never delivered without review" in prompt
    assert "Level 6** only when the user names it or asks for Fable" in prompt
    assert "which needs the user's word" in prompt
    assert "Record it with the verdict `stopped`" in prompt
    assert "It is no fix round" in prompt
    assert "never runs below level 3" not in prompt
    worker = " ".join(files["prompts/worker.md"].decode().split())
    assert "open your report with `Harder than it looked:`" in worker
    assert "Do not finish a task that you doubt you can do right" in worker


def test_the_lead_finishes_level_6_on_frontier_agents_when_the_top_model_runs_out():
    prompt = harness.packaged_files()["prompts/lead.md"].decode()
    section = prompt.split("# When the top model runs out\n")[1].split("\n# ")[0]
    words = " ".join(section.split())
    for error in (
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
    ):
        assert f"`{error}`" in words
    assert "An error that names the 5-hour (session) or weekly limit, behind a spend limit too" in words
    assert "When a `frontier` agent fails with one of the errors above too, report what stands" in words
    assert "fails with an API error that refuses it over a usage limit, usage credits, spending or an allowance" in words
    assert "A refusal, a throttle (`Server is temporarily limiting requests`), a limit on the size of the context" in words
    assert "any other error that is about no usage limit, credits, spending or allowance does not mean" in words
    assert "The models after `safety switch`, up to the next `message`, are the fallback's" in words
    assert "`⚠ This agent switched to <model> because its earlier model could not be used.`" in words
    assert "After either one the agent's work stands and the request stays with the `top` agents" in words
    assert "Compare the models, not the strings" in words
    assert "Once the model has run out, start no `top` agent for this request and send none a message" in words
    assert "with `crew-worker-frontier` and `crew-reviewer-frontier`" in words
    assert "It is still the one fix round" in words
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
