"""The places of the state that outlasts a version: logins, session histories, bindings, memory, homes and runs.

The expected values are literals on purpose. A change that moves or renames any of them orphans the users' logins
and session histories, and fails here. Such a change must migrate the data (SPEC §3, "State that outlasts a
version") and then update these literals.
"""

import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from crew_claude import jail
from crew_claude.cli import main
from crew_claude.paths import MAINTAIN_CONFIG, Home, slug_for

ROOT = Path("/state")
HOST = jail.Host(cpus=8, memory=16 << 30)


def test_the_state_directory_is_dot_crew_claude(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert Home.from_env({}).root == tmp_path / ".crew-claude"
    assert Home.from_env({"CREW_CLAUDE_HOME": str(tmp_path / "x")}).root == tmp_path / "x"


def test_the_slug_of_a_path_never_changes():
    assert slug_for(Path("/home/hogejo/Projects/lyceum/crew-teamcity")) == "crew-teamcity-5715bcbd"
    assert slug_for(Path("/srv/my project (v2)")) == "my-project--v2--1f6a471a"


def test_the_places_of_lasting_state():
    home = Home(ROOT)
    assert str(home.config("default", "api-12345678")) == "/state/config/default/api-12345678"
    assert str(home.config("default", MAINTAIN_CONFIG)) == "/state/config/default/maintain"
    assert str(home.context_file("default")) == "/state/contexts/default.json"
    assert str(home.project_file("api-12345678")) == "/state/projects/api-12345678"
    assert str(home.memory("default")) == "/state/memory/default"
    assert str(home.jail_home("api-12345678")) == "/state/homes/api-12345678"
    assert str(home.worktrees("api-12345678")) == "/state/wt/api-12345678"


def _mounts(argv):
    specs = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--mount"]
    fields = [dict(part.split("=", 1) for part in spec.split(",") if "=" in part) for spec in specs]
    return {field["target"]: field["source"] for field in fields}


def _env(argv):
    return dict(argv[i + 1].split("=", 1) for i, arg in enumerate(argv) if arg == "--env")


@pytest.mark.parametrize(
    "built, workdir",
    [
        (jail.project_jail(Home(ROOT), "default", Path("/srv/api"), "api-12345678", "i", HOST, ("bash",)), "/srv/api"),
        (jail.account_jail(Home(ROOT), "default", "api-12345678", "i", HOST, ("bash",), None), "/home/crew"),
    ],
)
def test_claude_code_finds_the_project_config_where_it_left_it(built, workdir):
    """Claude Code keeps the login in `CLAUDE_CONFIG_DIR`, and the sessions under a name made from the working
    directory, so both stay fixed."""
    argv = built.argv()
    assert _mounts(argv)["/home/crew/.claude"] == "/state/config/default/api-12345678"
    assert _env(argv)["CLAUDE_CONFIG_DIR"] == "/home/crew/.claude"
    assert argv[argv.index("--workdir") + 1] == workdir


def test_the_project_key_of_the_git_settings_never_changes():
    """`CREW_REPO` names the project's file of Git and GitHub modes in memory (SPEC §6.6)."""
    assert jail.repo_key("git@github.com:Tegulis/Crew-Claude.git") == "tegulis/crew-claude"
    assert jail.repo_key("https://github.com/tegulis/crew-claude") == "tegulis/crew-claude"
    built = jail.project_jail(Home(ROOT), "default", Path("/srv/api"), "api-12345678", "i", HOST, ("bash",))
    assert _env(built.argv())["CREW_REPO"] == "api-12345678"


def test_the_maintain_session_finds_its_config_where_it_left_it():
    argv = jail.maintain_jail(Home(ROOT), "default", "i", HOST, ("bash",)).argv()
    assert _mounts(argv)["/home/crew/.claude"] == "/state/config/default/maintain"
    assert argv[argv.index("--workdir") + 1] == "/home/crew/.crew-claude"


def test_a_running_jail_of_any_version_keeps_its_name():
    """A new version refuses to start a project or a maintain session whose jail of an older version still runs."""
    assert jail.container_name("api-12345678") == "crew-claude-api-12345678"
    assert jail.maintain_jail(Home(ROOT), "default", "i", HOST, ("bash",)).name == "crew-claude-maintain"


def test_an_upgrade_keeps_every_file_of_a_project(tmp_path, monkeypatch, docker):
    monkeypatch.setenv("CREW_CLAUDE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    project = tmp_path / "api"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    home, slug = Home((tmp_path / "state").resolve()), slug_for(project.resolve())

    assert CliRunner().invoke(main, [str(project)]).exit_code == 0
    kept = {
        home.config("default", slug) / ".credentials.json": "login",
        home.config("default", slug) / ".claude.json": "{}",
        home.config("default", slug) / "projects/-x/s.jsonl": "session",
        home.jail_home(slug) / ".cache/c": "cache",
        home.memory("default") / "notes/n.md": "note",
        home.worktrees(slug) / "run/answer.md": "answer",
    }
    for path, content in kept.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    # Another version installed its harness.
    (home.shared / ".stamp").write_text("0.0.1 0\n")

    assert CliRunner().invoke(main, [str(project)]).exit_code == 0
    assert {path: path.read_text() for path in kept} == kept
    assert (home.project_file(slug)).read_text() == "default\n"
