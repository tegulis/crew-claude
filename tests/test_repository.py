"""The read-only parts of a project's Git data, and crew-claude's Git work beside them."""

import os
import subprocess

import pytest

from crew_claude import CrewError, repository

IDENTITY = {"GIT_AUTHOR_NAME": "Greg", "GIT_AUTHOR_EMAIL": "greg@example.com"}
IDENTITY |= {"GIT_COMMITTER_NAME": "Greg", "GIT_COMMITTER_EMAIL": "greg@example.com"}


def git(*args, cwd, check=True):
    env = os.environ | IDENTITY | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "0"}
    env |= {"GIT_EDITOR": "true", "GIT_SEQUENCE_EDITOR": "true"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=check)


@pytest.fixture
def project(tmp_path):
    project = tmp_path / "api"
    project.mkdir()
    git("init", "-q", cwd=project)
    (project / "a.txt").write_text("a\n")
    git("add", ".", cwd=project)
    git("commit", "-qm", "a", cwd=project)
    return project


@pytest.fixture
def crew_worktrees(tmp_path):
    path = tmp_path / "state" / "wt" / "api-12345678"
    path.mkdir(parents=True)
    return path


def as_dict(found):
    return {str(path): readonly for path, readonly in found}


def test_the_git_directory_is_pinned_and_what_host_git_runs_is_read_only(project, crew_worktrees):
    git_dir = project / ".git"
    found = repository.mounts(project, crew_worktrees)
    assert found == [
        (git_dir, False),
        (git_dir / "config", True),
        (git_dir / "hooks", True),
        (git_dir / "worktrees", False),
    ]


def test_commondir_and_config_worktree_are_read_only_when_they_exist(project, crew_worktrees):
    (project / ".git" / "commondir").write_text(".")
    (project / ".git" / "config.worktree").write_text("[core]\n")
    found = as_dict(repository.mounts(project, crew_worktrees))
    assert found[str(project / ".git/commondir")] is True and found[str(project / ".git/config.worktree")] is True


def test_records_of_the_users_worktrees_are_read_only_and_crews_are_not(project, crew_worktrees, tmp_path):
    git("worktree", "add", "-q", str(tmp_path / "feature"), cwd=project)
    git("worktree", "add", "-q", "-b", "crew-tmp/run/1/main", str(crew_worktrees / "run" / "1"), cwd=project)
    found = as_dict(repository.mounts(project, crew_worktrees))
    records = project / ".git" / "worktrees"
    assert found[str(records / "feature")] is True
    assert str(records / "1") not in found
    assert found[str(records)] is False


def test_a_record_without_a_readable_gitdir_counts_as_the_users(project, crew_worktrees):
    (project / ".git" / "worktrees" / "odd").mkdir(parents=True)
    assert as_dict(repository.mounts(project, crew_worktrees))[str(project / ".git/worktrees/odd")] is True


def test_the_records_of_submodules_are_read_only(project, crew_worktrees):
    (project / ".git" / "modules" / "lib").mkdir(parents=True)
    assert as_dict(repository.mounts(project, crew_worktrees))[str(project / ".git/modules")] is True


def test_a_project_that_is_a_linked_worktree_gets_its_pointer_read_only(tmp_path, crew_worktrees):
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: /elsewhere\n")
    assert repository.mounts(linked, crew_worktrees) == [(linked / ".git", True)]
    repository.prepare(linked)
    assert [path.name for path in linked.iterdir()] == [".git"]


def test_a_project_without_git_gets_nothing(tmp_path, crew_worktrees):
    plain = tmp_path / "notes"
    plain.mkdir()
    assert repository.mounts(plain, crew_worktrees) == []
    repository.prepare(plain)
    assert list(plain.iterdir()) == []


@pytest.mark.parametrize("name", [".git", ".git/hooks", ".git/config"])
def test_a_link_where_a_read_only_mount_goes_stops_the_launch(project, crew_worktrees, tmp_path, name):
    target = tmp_path / "target"
    (project / name).rename(target)
    (project / name).symlink_to(target)
    with pytest.raises(CrewError, match="symbolic link"):
        repository.mounts(project, crew_worktrees)
    if name != ".git":
        with pytest.raises(CrewError, match="symbolic link"):
            repository.prepare(project)


def test_prepare_creates_gits_missing_directories_and_no_file(project, crew_worktrees):
    git_dir = project / ".git"
    (git_dir / "hooks").rename(project.parent / "hooks")
    files = sorted(path.name for path in git_dir.iterdir() if path.is_file())
    repository.prepare(project)
    assert (git_dir / "hooks").is_dir() and (git_dir / "worktrees").is_dir()
    assert sorted(path.name for path in git_dir.iterdir() if path.is_file()) == files
    for path, _ in repository.mounts(project, crew_worktrees):
        assert path.exists(), path
    repository.prepare(project)  # Again, on what the first call made.


def test_prepare_leaves_a_file_in_place_of_a_directory(project):
    (project / ".git" / "hooks").rename(project.parent / "hooks")
    (project / ".git" / "hooks").write_text("")
    repository.prepare(project)
    assert (project / ".git" / "hooks").is_file()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_crews_git_work_runs_beside_the_read_only_parts(project, crew_worktrees, tmp_path):
    """File modes stand in for the read-only mounts. The flow is the one of the lead and of the skill crew-runs."""
    git("worktree", "add", "-q", str(tmp_path / "feature"), cwd=project)
    repository.prepare(project)
    read_only = [path for path, readonly in repository.mounts(project, crew_worktrees) if readonly]
    for path in read_only:
        for item in [path, *path.rglob("*")] if path.is_dir() else [path]:
            item.chmod(item.stat().st_mode & ~0o222)
    try:
        base = git("rev-parse", "HEAD", cwd=project).stdout.strip()
        attempt = crew_worktrees / "run" / "1"
        git("worktree", "add", "-q", "-b", "crew-tmp/run/1/main", str(attempt), base, cwd=project)
        for name in ("b", "c"):
            (attempt / name).write_text(name)
            git("add", ".", cwd=attempt)
            git("commit", "-qm", name, cwd=attempt)
        rebase = git("rebase", "-q", "-i", base, cwd=attempt, check=False)
        assert rebase.returncode == 0, rebase.stderr
        git("branch", "feat/b", "crew-tmp/run/1/main", cwd=project)
        git("tag", "v1.0.0", "feat/b", cwd=project)
        git("worktree", "remove", str(attempt), cwd=project)
        git("branch", "-D", "crew-tmp/run/1/main", cwd=project)
        (tmp_path / "feature").rename(tmp_path / "feature.away")
        assert git("worktree", "prune", cwd=project, check=False).returncode == 0
        assert (project / ".git" / "worktrees" / "feature").is_dir()
        assert git("log", "--format=%s", "feat/b", cwd=project).stdout.split() == ["c", "b", "a"]
    finally:
        for path in read_only:
            for item in [path, *path.rglob("*")] if path.is_dir() else [path]:
                item.chmod(item.stat().st_mode | 0o200)
