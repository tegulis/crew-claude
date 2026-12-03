import hashlib
from pathlib import Path

from crew_claude.paths import MAINTAIN_CONFIG, Home, slug_for


def test_home_defaults_to_dot_crew_claude(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert Home.from_env({}).root == tmp_path / ".crew-claude"


def test_home_follows_the_override(tmp_path):
    assert Home.from_env({"CREW_CLAUDE_HOME": str(tmp_path / "other")}).root == tmp_path / "other"


def test_layout(tmp_path):
    home = Home(tmp_path)
    assert home.context_file("company") == tmp_path / "contexts/company.json"
    assert home.project_file("api-12345678") == tmp_path / "projects/api-12345678"
    assert home.etc("company") == tmp_path / "build/company/etc"
    assert home.config("company", "api-12345678") == tmp_path / "config/company/api-12345678"
    assert home.config("company", MAINTAIN_CONFIG) == tmp_path / "config/company/maintain"
    assert home.memory("company") == tmp_path / "memory/company"
    assert home.jail_home("api-12345678") == tmp_path / "homes/api-12345678"
    assert home.worktrees("api-12345678") == tmp_path / "wt/api-12345678"


def test_slug_is_name_and_path_digest():
    path = Path("/srv/code/api")
    assert slug_for(path) == "api-" + hashlib.sha256(b"/srv/code/api").hexdigest()[:8]


def test_slug_differs_for_equal_names():
    assert slug_for(Path("/a/api")) != slug_for(Path("/b/api"))


def test_slug_replaces_characters_docker_rejects():
    assert slug_for(Path("/srv/my project (v2)")).startswith("my-project--v2--")
