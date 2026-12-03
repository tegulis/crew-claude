"""The command, end to end, against the recording `docker` of conftest.py."""

import json
import subprocess

import pytest
from click.testing import CliRunner

from crew_claude import __version__, contexts, jail
from crew_claude.cli import main
from crew_claude.paths import Home, slug_for


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CREW_CLAUDE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = Greg\n\temail = greg@example.com\n")
    return Home((tmp_path / "state").resolve())


@pytest.fixture
def project(tmp_path):
    project = tmp_path / "code" / "api"
    project.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    return project.resolve()


def crew(*args, input=None):
    return CliRunner().invoke(main, [str(arg) for arg in args], input=input)


def add_context(home, name):
    home.contexts.mkdir(parents=True, exist_ok=True)
    home.context_file(name).write_text(json.dumps(contexts.DEFAULT_CONTEXT))


def option(argv, flag):
    return argv[argv.index(flag) + 1]


def test_first_launch_sets_everything_up_and_starts_the_lead(home, project, docker):
    result = crew(project)
    assert result.exit_code == 0, result.output

    slug = slug_for(project)
    assert contexts.bound(home, slug) == "default"
    assert (home.shared / "prompts/lead.md").is_file()
    assert (home.etc("default") / ".claude/agents/crew-lead.md").is_file()
    assert (home.memory("default") / "preferences.md").is_file()

    (session,) = docker.sessions()
    assert option(session, "--name") == f"crew-claude-{slug}"
    assert option(session, "--workdir") == str(project)
    assert session[-5:] == [f"crew-claude:{__version__}", "crew-enter", "claude", "--agent", "crew-lead"]
    assert "GIT_AUTHOR_NAME=Greg" in session and "GIT_COMMITTER_EMAIL=greg@example.com" in session
    assert f"type=bind,source={home.etc('default')},target=/etc/claude-code,readonly" in session


def test_the_login_is_checked_before_the_session(home, project, docker):
    crew(project)
    runs = docker.runs()
    assert runs[0][-3:] == ["auth", "status", "--text"]
    assert "--interactive" not in runs[0] and "--name" not in runs[0]
    assert len(runs) == 2


def test_the_current_directory_is_the_default_project(home, project, docker, monkeypatch):
    monkeypatch.chdir(project)
    assert crew().exit_code == 0
    assert option(docker.sessions()[0], "--workdir") == str(project)


def test_a_missing_login_is_reported_and_does_not_block(home, project, docker):
    docker.set(auth_status=1, auth_text="Not logged in")
    result = crew(project)
    assert result.exit_code == 0
    assert "no Claude login for the project" in result.output and f"crew-claude --login {project}" in result.output
    assert len(docker.sessions()) == 1


def test_a_login_that_ends_soon_is_reported(home, project, docker):
    docker.set(auth_text="Sign-in ends: any day now")
    result = crew(project)
    assert result.exit_code == 0 and "ends soon" in result.output


def test_a_second_launch_for_a_running_jail_is_refused(home, project, docker):
    docker.set(containers={jail.container_name(slug_for(project)): True})
    result = crew(project)
    assert result.exit_code == 1
    assert "running already" in result.output
    assert docker.runs() == []


def test_two_projects_of_one_context_share_the_memory_and_not_the_login(home, project, tmp_path, docker):
    other = (tmp_path / "code" / "web").resolve()
    other.mkdir()
    crew(project)
    crew(other)
    first, second = docker.sessions()
    assert option(first, "--name") != option(second, "--name")
    memory = f"type=bind,source={home.memory('default')},target=/home/crew/.crew-claude"
    assert memory in first and memory in second
    for session, path in ((first, project), (second, other)):
        slug = slug_for(path)
        assert f"type=bind,source={home.jail_home(slug)},target=/home/crew" in session
        assert f"type=bind,source={home.config('default', slug)},target=/home/crew/.claude" in session
    checks = [run for run in docker.runs() if run[-3:] == ["auth", "status", "--text"]]
    assert f"type=bind,source={home.config('default', slug_for(other))},target=/home/crew/.claude" in checks[1]


def test_context_option_binds_the_project(home, project, docker):
    add_context(home, "default")
    add_context(home, "company")
    assert crew("--context", "company", project).exit_code == 0
    assert contexts.bound(home, slug_for(project)) == "company"
    assert crew(project).exit_code == 0  # The binding is remembered: no question.
    config = home.config("company", slug_for(project))
    for session in docker.sessions():
        assert f"type=bind,source={config},target=/home/crew/.claude" in session
        assert "CREW_CONTEXT=company" in session
        assert not [arg for arg in session if "/default" in arg]


def test_with_several_contexts_the_first_launch_asks(home, project, docker):
    add_context(home, "default")
    add_context(home, "company")
    result = crew(project, input="company\n")
    assert result.exit_code == 0, result.output
    assert "Context for the project" in result.output
    assert contexts.bound(home, slug_for(project)) == "company"


def test_an_unknown_context_is_refused(home, project, docker):
    result = crew("--context", "nowhere", project)
    assert result.exit_code == 1 and "No context 'nowhere'" in result.output
    assert docker.calls == []
    assert contexts.bound(home, slug_for(project)) is None


def test_a_context_without_a_tier_stops_the_launch(home, project, docker):
    home.contexts.mkdir(parents=True)
    home.context_file("default").write_text(json.dumps({"models": {"fast": "claude-haiku-5-5"}}))
    result = crew(project)
    assert result.exit_code == 1 and "no model to the tier" in result.output
    assert docker.runs() == []
    assert contexts.bound(home, slug_for(project)) is None


def test_shell_starts_bash_in_the_same_jail(home, project, docker):
    crew(project)
    crew("--shell", project)
    lead, shell = docker.sessions()
    assert shell[-2:] == ["crew-enter", "bash"]
    assert shell[: shell.index(f"crew-claude:{__version__}")] == lead[: lead.index(f"crew-claude:{__version__}")]


def test_login_logs_the_project_in_without_mounting_it(home, project, docker):
    result = crew("--login", project)
    assert result.exit_code == 0, result.output
    slug = slug_for(project)
    (session,) = docker.runs()
    assert session[-3:] == ["claude", "auth", "login"]
    assert option(session, "--name") == f"crew-claude-login-{slug}"
    mounted = [arg for arg in session if arg.startswith("type=bind")]
    assert mounted == [
        f"type=bind,source={home.config('default', slug)},target=/home/crew/.claude",
        f"type=bind,source={home.etc('default')},target=/etc/claude-code,readonly",
    ]
    assert json.loads((home.etc("default") / "managed-settings.json").read_text())["forceLoginMethod"] == "claudeai"


def test_login_takes_the_current_directory_and_binds_the_context(home, project, docker, monkeypatch):
    add_context(home, "default")
    add_context(home, "company")
    monkeypatch.chdir(project)
    assert crew("--login", "--context", "company").exit_code == 0
    assert contexts.bound(home, slug_for(project)) == "company"
    (session,) = docker.runs()
    assert f"type=bind,source={home.config('company', slug_for(project))},target=/home/crew/.claude" in session


def test_a_project_takes_its_sessions_and_the_login_of_a_version_before_0_6(home, project, docker):
    old = home.legacy_config("default")
    session = old / "projects" / project_key(project) / f"{SESSION}.jsonl"
    session.parent.mkdir(parents=True)
    session.write_text("{}\n")
    (old / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"refreshToken": "r", "accessToken": "a"}}))

    result = crew(project)
    assert result.exit_code == 0, result.output
    config = home.config("default", slug_for(project))
    assert (config / "projects" / project_key(project) / f"{SESSION}.jsonl").read_text() == "{}\n"
    assert (config / ".credentials.json").read_bytes() == (old / ".credentials.json").read_bytes()
    assert "session files" in result.output and "login" in result.output
    assert not [arg for arg in docker.sessions()[0] if str(old) in arg]


def test_login_and_maintain_take_their_sessions_too(home, project, docker):
    old = home.legacy_config("default")
    for key in (project_key(project), "-home-crew--crew-claude"):
        (old / "projects" / key).mkdir(parents=True)
        (old / "projects" / key / f"{SESSION}.jsonl").write_text("x")
    assert crew("--login", project).exit_code == 0
    assert crew("--maintain").exit_code == 0
    sessions = home.config("default", slug_for(project)) / "projects" / project_key(project)
    assert (sessions / f"{SESSION}.jsonl").is_file()
    assert (home.config("default", "maintain") / "projects/-home-crew--crew-claude" / f"{SESSION}.jsonl").is_file()


def test_login_leaves_the_old_login_for_another_project(home, project, docker):
    old = home.legacy_config("default")
    old.mkdir(parents=True)
    (old / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"refreshToken": "r"}}))
    assert crew("--login", project).exit_code == 0
    assert not (home.config("default", slug_for(project)) / ".credentials.json").exists()


def test_an_old_jail_that_still_runs_keeps_its_directory_until_it_stops(home, project, docker):
    old = home.legacy_config("default")
    (old / "projects" / project_key(project)).mkdir(parents=True)
    (old / "projects" / project_key(project) / f"{SESSION}.jsonl").write_text("x")
    (old / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"refreshToken": "r"}}))
    docker.set(mounts={"crew-claude-web-12345678": [str(old)]})
    result = crew(project)
    assert result.exit_code == 0 and len(docker.sessions()) == 1
    assert "crew-claude-web-12345678" in result.output
    config = home.config("default", slug_for(project))
    assert not (config / "projects").exists() and not (config / ".credentials.json").exists()

    docker.set(mounts={})
    assert crew(project).exit_code == 0
    assert (config / "projects" / project_key(project) / f"{SESSION}.jsonl").read_text() == "x"
    assert (config / ".credentials.json").is_file()


SESSION = "04c1f84f-81f3-4aa1-a71b-c27512500abc"


def project_key(project):
    return "".join(c if c.isascii() and c.isalnum() else "-" for c in str(project))


def test_maintain_mounts_the_state_and_renders_every_context_afterwards(home, docker):
    add_context(home, "default")
    add_context(home, "company")
    result = crew("--maintain", "--context", "default")
    assert result.exit_code == 0, result.output
    (session,) = docker.sessions()
    assert session[-3:] == ["claude", "--agent", "crew-maintain"]
    assert option(session, "--workdir") == "/home/crew/.crew-claude"
    for part in ("shared", "memory", "contexts"):
        assert f"type=bind,source={home.root / part},target=/home/crew/.crew-claude/{part}" in session
    assert f"type=bind,source={home.config('default', 'maintain')},target=/home/crew/.claude" in session
    assert (home.etc("company") / ".claude/agents/crew-lead.md").is_file()


def test_maintain_reports_a_context_it_cannot_render(home, docker):
    add_context(home, "default")
    home.context_file("broken").write_text("{")
    result = crew("--maintain", "--context", "default")
    assert result.exit_code == 0
    assert "The context 'broken' was not rendered" in result.output


def test_the_exit_status_of_the_session_is_passed_on(home, project, docker):
    docker.set(run_status=3)
    assert crew(project).exit_code == 3


@pytest.mark.parametrize(
    "args", [("--login", "--maintain"), ("--login", "--shell"), ("--maintain", ".")]
)
def test_modes_that_do_not_combine(home, docker, args):
    result = crew(*args)
    assert result.exit_code == 1
    assert docker.calls == []


def test_api_credentials_of_the_host_stay_out(home, project, docker, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    crew(project)
    for call in docker.runs():
        assert not [arg for arg in call if "ANTHROPIC_API_KEY" in arg or "sk-secret" in arg]


def test_the_project_gets_no_crew_files(home, project, docker):
    """Only Git's own empty directory `worktrees`, which a read-only mount needs."""
    before = sorted(path.relative_to(project).as_posix() for path in project.rglob("*"))
    crew(project)
    after = sorted(path.relative_to(project).as_posix() for path in project.rglob("*"))
    assert sorted(set(after) - set(before)) == [".git/worktrees"] and set(before) <= set(after)
    assert not any((project / ".git/worktrees").iterdir())


def test_git_data_is_protected_in_the_session(home, project, docker):
    crew(project)
    (session,) = docker.sessions()
    git = project / ".git"
    for path in ("config", "hooks"):
        assert f"type=bind,source={git / path},target={git / path},readonly" in session
    for path in (git, git / "worktrees"):
        assert f"type=bind,source={path},target={path}" in session
    assert not (git / "commondir").exists() and not (git / "config.worktree").exists()
