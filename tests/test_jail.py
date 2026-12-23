import os
import subprocess
from pathlib import Path

import pytest

import crew_claude
from crew_claude import CrewError, jail, repository
from crew_claude.paths import MAINTAIN_CONFIG, Home, slug_for

HOST = jail.Host(cpus=16, memory=64 * 2**30, git_name="Greg", git_email="greg@example.com", terminal=(("TERM", "xterm"),))
IMAGE = "crew-claude:test"


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "state")


@pytest.fixture
def project(tmp_path):
    project = tmp_path / "code" / "api"
    (project / ".git/hooks").mkdir(parents=True)
    (project / ".git/config").write_text("[core]\n")
    return project


def build(home, project, host=HOST, context="company", command=("claude", "--agent", "crew-lead")):
    return jail.project_jail(home, context, project, slug_for(project), IMAGE, host, command)


def mounts(argv):
    """target -> (source, readonly)"""
    found = {}
    for index, arg in enumerate(argv):
        if arg == "--mount":
            fields = dict(field.split("=", 1) for field in argv[index + 1].split(",") if "=" in field)
            assert fields["type"] == "bind"
            found[fields["target"]] = (fields["source"], argv[index + 1].endswith(",readonly"))
    return found


def env(argv):
    return dict(argv[index + 1].split("=", 1) for index, arg in enumerate(argv) if arg == "--env")


def test_project_jail_has_the_mounts_of_the_design(home, project):
    slug = slug_for(project)
    git = f"{project}/.git"
    assert mounts(build(home, project).argv()) == {
        str(project): (str(project), False),
        git: (git, False),
        f"{git}/config": (f"{git}/config", True),
        f"{git}/hooks": (f"{git}/hooks", True),
        f"{git}/worktrees": (f"{git}/worktrees", False),
        str(home.worktrees(slug)): (str(home.worktrees(slug)), False),
        "/home/crew": (str(home.jail_home(slug)), False),
        "/home/crew/.claude": (str(home.config("company", slug)), False),
        "/etc/claude-code": (str(home.etc("company")), True),
        "/etc/claude-code/managed-mcp.json": (str(home.project_mcp("company")), True),
        "/home/crew/.crew-claude": (str(home.memory("company")), False),
        "/var/cache/crew-claude": (str(home.cache), False),
    }


def test_a_parent_is_mounted_before_what_lies_in_it(home, project):
    targets = list(mounts(build(home, project).argv()))
    for index, target in enumerate(targets):
        for later in targets[index + 1 :]:
            assert not target.startswith(later + "/")


def test_git_data_is_mounted_as_the_project_has_it(home, tmp_path):
    plain = tmp_path / "notes"
    plain.mkdir()
    assert not [target for target in mounts(build(home, plain).argv()) if "/.git" in target]

    worktree = tmp_path / "linked"
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: /elsewhere\n")
    found = {target: readonly for target, (_, readonly) in mounts(build(home, worktree).argv()).items()}
    assert [target for target in found if "/.git" in target] == [f"{worktree}/.git"]
    assert found[f"{worktree}/.git"] is True


def test_project_jail_environment(home, project):
    slug = slug_for(project)
    assert env(build(home, project).argv()) == {
        "CLAUDE_CONFIG_DIR": "/home/crew/.claude",
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CREW_CONTEXT": "company",
        "CREW_VERSION": crew_claude.__version__,
        "TOKENSAVE_TELEMETRY": "off",
        "TOKENSAVE_UPDATE_CHECK": "disable",
        "CREW_SLUG": slug,
        "CREW_PROJECT": str(project),
        "CREW_REPO": slug,
        "CREW_WT_DIR": str(home.worktrees(slug)),
        "TOKENSAVE_STATE_DIR": "/home/crew/.tokensave-state",
        "CREW_LOGIN_SUBJECT": f"the project {project} in the context 'company'",
        "CREW_LOGIN_RENEW": f"Log in with `crew-claude --login {project}` or with /login in the session.",
        "NPM_CONFIG_CACHE": "/var/cache/crew-claude/npm",
        "GIT_CONFIG_COUNT": "6",
        "GIT_CONFIG_KEY_0": "gc.auto",
        "GIT_CONFIG_VALUE_0": "0",
        "GIT_CONFIG_KEY_1": "maintenance.auto",
        "GIT_CONFIG_VALUE_1": "false",
        "GIT_CONFIG_KEY_2": "credential.https://github.com.helper",
        "GIT_CONFIG_VALUE_2": "",
        "GIT_CONFIG_KEY_3": "credential.https://github.com.helper",
        "GIT_CONFIG_VALUE_3": "!gh auth git-credential",
        "GIT_CONFIG_KEY_4": "url.https://github.com/.insteadOf",
        "GIT_CONFIG_VALUE_4": "git@github.com:",
        "GIT_CONFIG_KEY_5": "url.https://github.com/.insteadOf",
        "GIT_CONFIG_VALUE_5": "ssh://git@github.com/",
        "GIT_AUTHOR_NAME": "Greg",
        "GIT_AUTHOR_EMAIL": "greg@example.com",
        "GIT_COMMITTER_NAME": "Greg",
        "GIT_COMMITTER_EMAIL": "greg@example.com",
        "TERM": "xterm",
    }


@pytest.fixture
def jail_git(home, project, tmp_path):
    """Git on a repository of its own, with the variables of a project jail and a `gh` that holds a token."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        '#!/bin/sh\n[ "$*" = "auth git-credential get" ] && printf "username=tester\\npassword=from-gh\\n"\n'
    )
    (bin_dir / "gh").chmod(0o755)
    variables = {key: value for key, value in env(build(home, project).argv()).items() if key.startswith("GIT_CONFIG")}
    variables |= {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
    variables |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    repo = tmp_path / "repo"

    def git(*args, input=None):
        command = ["git", "-C", str(repo), *args]
        return subprocess.run(command, env=variables, input=input, capture_output=True, text=True)

    subprocess.run(["git", "init", "-q", str(repo)], env=variables, check=True)
    # A helper of the repository's configuration, which would answer before `gh`.
    git("config", "credential.helper", "!f() { echo username=host; echo password=from-repository; }; f")
    return git


def test_github_over_https_takes_the_token_of_gh(jail_git):
    filled = jail_git("credential", "fill", input="protocol=https\nhost=github.com\n\n").stdout.splitlines()
    assert "password=from-gh" in filled
    elsewhere = jail_git("credential", "fill", input="protocol=https\nhost=example.com\n\n").stdout.splitlines()
    assert "password=from-repository" in elsewhere


@pytest.mark.parametrize(
    "url, used",
    [
        ("git@github.com:acme/api.git", "https://github.com/acme/api.git"),
        ("ssh://git@github.com/acme/api.git", "https://github.com/acme/api.git"),
        ("https://github.com/acme/api.git", "https://github.com/acme/api.git"),
        ("git@example.com:acme/api.git", "git@example.com:acme/api.git"),
    ],
)
def test_a_github_remote_in_ssh_form_goes_over_https(jail_git, url, used):
    jail_git("remote", "add", "origin", url)
    assert jail_git("remote", "get-url", "origin").stdout.strip() == used
    assert jail_git("remote", "get-url", "--push", "origin").stdout.strip() == used


def test_a_project_on_github_is_known_by_its_owner_and_repository(home, project):
    host = jail.Host(cpus=4, memory=2**30, github="tegulis/crew-claude")
    assert env(build(home, project, host=host).argv())["CREW_REPO"] == "tegulis/crew-claude"


@pytest.mark.parametrize(
    "url, key",
    [
        ("https://github.com/Example/Widget.git", "example/widget"),
        ("https://token@github.com/example/widget/", "example/widget"),
        ("git@github.com:example/widget.git", "example/widget"),
        ("ssh://git@github.com:22/example/widget", "example/widget"),
        ("git://github.com/tegulis/.github.git", "tegulis/.github"),
        ("https://gitlab.com/example/widget.git", ""),
        ("https://github.com.evil.example/example/widget", ""),
        ("git@github.com:tegulis/..", ""),
        ("/srv/git/widget.git", ""),
        ("", ""),
    ],
)
def test_repo_key(url, key):
    assert jail.repo_key(url) == key


def test_without_a_git_identity_none_is_invented(home, project):
    variables = env(build(home, project, host=jail.Host(cpus=4, memory=2**30)).argv())
    assert not [name for name in variables if name.startswith(("GIT_AUTHOR", "GIT_COMMITTER"))]


def test_api_credentials_of_the_host_never_reach_a_jail(home, project, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "secret")
    host = jail.Host.probe(project)
    jails = [
        build(home, project, host=host),
        jail.maintain_jail(home, "company", IMAGE, host, ("claude",)),
        jail.account_jail(home, "company", slug_for(project), IMAGE, host, ("claude", "auth", "login"), None),
    ]
    for built in jails:
        argv = built.argv()
        assert not [arg for arg in argv if "ANTHROPIC" in arg or "OAUTH" in arg or "secret" in arg]
        assert "--env-file" not in argv


def test_a_jail_without_a_project_keeps_tokensave_local_too(home):
    for built in (
        jail.maintain_jail(home, "company", IMAGE, HOST, ("bash",)),
        jail.account_jail(home, "company", MAINTAIN_CONFIG, IMAGE, HOST, ("claude", "auth", "login"), None),
    ):
        variables = env(built.argv())
        assert variables["TOKENSAVE_TELEMETRY"] == "off"
        assert variables["TOKENSAVE_UPDATE_CHECK"] == "disable"


def test_jail_is_confined_and_limited(home, project):
    argv = build(home, project).argv()
    assert argv[:4] == ["docker", "run", "--rm", "--init"]
    assert argv[argv.index("--name") + 1] == f"crew-claude-{slug_for(project)}"
    for flag in ("--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=1024"):
        assert flag in argv
    assert "--cpus=6" in argv  # 3/8 of 16
    assert f"--memory={32 * 2**30}" in argv
    assert "--privileged" not in argv and "--user" not in argv
    assert not [arg for arg in argv if "docker.sock" in arg]


def test_every_jail_runs_without_selinux_labels(home, project):
    for built in (
        build(home, project),
        jail.maintain_jail(home, "company", IMAGE, HOST, ("bash",)),
        jail.account_jail(home, "company", MAINTAIN_CONFIG, IMAGE, HOST, ("claude", "auth", "login"), None),
    ):
        argv = built.argv()
        assert "--security-opt=label=disable" in argv[: argv.index(IMAGE)]


def test_cpu_share_of_a_small_host(home, project):
    assert "--cpus=0.75" in build(home, project, host=jail.Host(cpus=2, memory=2**30)).argv()


def test_session_runs_in_the_project_through_the_entry_script(home, project):
    argv = build(home, project).argv()
    assert argv[argv.index("--workdir") + 1] == str(project)
    assert argv[argv.index(IMAGE) :] == [IMAGE, "crew-enter", "claude", "--agent", "crew-lead"]


def test_terminal_flags(home, project):
    built = build(home, project)
    assert {"--interactive", "--tty"} <= set(built.argv())
    piped = built.argv(tty=False)
    assert "--interactive" in piped and "--tty" not in piped
    captured = built.argv(interactive=False)
    assert "--interactive" not in captured and "--tty" not in captured


def test_two_contexts_share_nothing(home, project):
    personal = mounts(build(home, project, context="personal").argv())
    company = mounts(build(home, project, context="company").argv())
    for target in ("/home/crew/.claude", "/home/crew/.crew-claude", "/etc/claude-code"):
        assert personal[target] != company[target]
    for source, _ in personal.values():
        assert "company" not in source


def test_two_projects_of_a_context_have_their_own_claude_config(home, project, tmp_path):
    other = tmp_path / "code" / "web"
    other.mkdir()
    first = mounts(build(home, project).argv())["/home/crew/.claude"][0]
    second = mounts(build(home, other).argv())["/home/crew/.claude"][0]
    assert first != second
    assert not first.startswith(second) and not second.startswith(first)


@pytest.mark.parametrize("where", ["state", "state/wt/x", "."])
def test_a_project_around_or_inside_the_state_directory_is_refused(home, tmp_path, where):
    project = (tmp_path / where).resolve()
    project.mkdir(parents=True, exist_ok=True)
    with pytest.raises(CrewError, match="state directory"):
        build(home, project)


def test_paths_the_jail_keeps_for_itself_are_refused(home):
    with pytest.raises(CrewError, match="keeps /home/crew for itself"):
        build(home, Path("/home/crew/code/api"))
    with pytest.raises(CrewError, match="keeps /home/crew for itself"):
        build(Home(Path("/home/crew/.crew-claude")), Path("/srv/api"))


def test_a_comma_in_a_path_is_reported(home, tmp_path):
    project = tmp_path / "a,b"
    project.mkdir()
    with pytest.raises(CrewError, match="comma"):
        build(home, project).argv()


def test_maintain_jail_mounts_state_and_no_project(home):
    built = jail.maintain_jail(home, "company", IMAGE, HOST, ("claude", "--agent", "crew-maintain"))
    argv = built.argv()
    assert mounts(argv) == {
        "/home/crew/.claude": (str(home.config("company", MAINTAIN_CONFIG)), False),
        "/etc/claude-code": (str(home.etc("company")), True),
        "/home/crew/.crew-claude/shared": (str(home.shared), False),
        "/home/crew/.crew-claude/memory": (str(home.memory_root), False),
        "/home/crew/.crew-claude/contexts": (str(home.contexts), False),
    }
    assert argv[argv.index("--workdir") + 1] == "/home/crew/.crew-claude"
    assert "CREW_WT_DIR" not in env(argv)
    assert argv[-4:] == ["crew-login", "claude", "--agent", "crew-maintain"]


def test_account_jail_holds_the_login_and_the_managed_scope_only(home):
    built = jail.account_jail(home, "company", "api-12345678", IMAGE, HOST, ("claude", "auth", "login"), "login")
    argv = built.argv()
    assert mounts(argv) == {
        "/home/crew/.claude": (str(home.config("company", "api-12345678")), False),
        "/etc/claude-code": (str(home.etc("company")), True),
    }
    assert argv[-3:] == ["claude", "auth", "login"]
    assert "--cap-drop=ALL" in argv


def test_prepare_creates_what_docker_would_create_as_root(home, project):
    slug = slug_for(project)
    jail.prepare(home, "company", slug)
    jail.prepare(home, "company", MAINTAIN_CONFIG)
    repository.prepare(project)
    rendered = str(home.etc("company"))  # The renderer makes this one.
    for source, _ in mounts(build(home, project).argv()).values():
        assert os.path.exists(source) or source in (rendered, str(home.project_mcp("company"))), source
    memory = home.memory("company")
    assert (memory / "preferences.md").read_text() == ""
    assert (memory / "runs.jsonl").is_file() and (memory / "notes").is_dir()
    assert (home.jail_home(slug) / ".claude").is_dir() and (home.jail_home(slug) / ".crew-claude").is_dir()
    assert (home.cache / "npm").is_dir()
    for name in (slug, MAINTAIN_CONFIG):
        assert home.config("company", name).stat().st_mode & 0o777 == 0o700
    assert not home.worktrees(MAINTAIN_CONFIG).exists() and not home.jail_home(MAINTAIN_CONFIG).exists()


def test_projects_of_every_context_share_the_cache(home, project, tmp_path):
    other = tmp_path / "code" / "web"
    other.mkdir()
    first = mounts(build(home, project, context="company").argv())["/var/cache/crew-claude"]
    second = mounts(build(home, other, context="personal").argv())["/var/cache/crew-claude"]
    assert first == second == (str(home.cache), False)


def test_prepare_keeps_existing_memory(home):
    jail.prepare(home, "company", MAINTAIN_CONFIG)
    (home.memory("company") / "preferences.md").write_text("- Ask before creating the branch.\n")
    jail.prepare(home, "company", MAINTAIN_CONFIG)
    assert (home.memory("company") / "preferences.md").read_text() == "- Ask before creating the branch.\n"


def test_host_probe_reads_the_effective_git_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("COLORTERM", raising=False)
    (tmp_path / ".gitconfig").write_text(
        "[user]\n\tname = Global Name\n\temail = global@example.com\n"
        '[url "git@github.com:"]\n\tinsteadOf = gh:\n'
    )
    repository = tmp_path / "repo"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.email", "repo@example.com"], check=True)
    subprocess.run(["git", "-C", str(repository), "remote", "add", "origin", "gh:Org/API.git"], check=True)

    host = jail.Host.probe(repository)
    assert (host.git_name, host.git_email) == ("Global Name", "repo@example.com")
    assert host.github == "org/api"
    assert host.terminal == (("TERM", "xterm-256color"),)
    assert host.cpus >= 1 and host.memory > 0
    assert jail.Host.probe().git_name == ""


def test_running_container_is_detected_and_a_stopped_leftover_removed(docker):
    assert jail.is_running("crew-claude-api-12345678") is False
    docker.set(containers={"crew-claude-api-12345678": True})
    assert jail.is_running("crew-claude-api-12345678") is True
    docker.set(containers={"crew-claude-api-12345678": False})
    assert jail.is_running("crew-claude-api-12345678") is False
    assert docker.calls[-1] == ["rm", "crew-claude-api-12345678"]
