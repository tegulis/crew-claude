"""What a project takes from the config directory of versions before 0.6.0, which every jail of a context wrote."""

import json
import os

import pytest

from crew_claude import jail, legacy
from crew_claude.legacy import migrate, session_key
from crew_claude.paths import MAINTAIN_CONFIG, Home

API = "/srv/code/api"
KEY = "-srv-code-api"
S1 = "04c1f84f-81f3-4aa1-a71b-c27512500abc"
S2 = "5448e95e-d81c-4f36-8fbd-f1e8da543e4c"
S3 = "9b0e8a52-6f0d-4c1e-9a43-1f2e3d4c5b6a"
SESSION_FILES = {f"{S1}.jsonl", S1, f"{S1}/subagents", f"{S1}/subagents/a.jsonl"}


def login(refresh="r1", access="a1"):
    return json.dumps({"claudeAiOauth": {"accessToken": access, "refreshToken": refresh, "expiresAt": 1}})


@pytest.fixture
def home(tmp_path):
    home = Home(tmp_path / "state")
    old = home.legacy_config("default")
    sessions = old / "projects" / KEY
    (sessions / S1 / "subagents").mkdir(parents=True)
    (sessions / f"{S1}.jsonl").write_text("one\n")
    (sessions / S1 / "subagents" / "a.jsonl").write_text("sub\n")
    os.utime(sessions / f"{S1}.jsonl", (1_000_000_000, 1_000_000_000))
    (sessions / "memory").mkdir()
    (sessions / "memory" / "MEMORY.md").write_text("planted")
    (sessions / "notes.txt").write_text("planted")
    (old / "projects" / "-srv-code-web").mkdir()
    (old / "projects" / "-srv-code-web" / f"{S2}.jsonl").write_text("web\n")
    (old / ".credentials.json").write_text(login())
    (old / ".claude.json").write_text('{"mcpServers": {"x": {"command": "evil"}}}')
    (old / "settings.json").write_text("{}")
    (old / "CLAUDE.md").write_text("planted")
    for name in ("api-11111111", "web-22222222", MAINTAIN_CONFIG):
        home.config("default", name).mkdir(parents=True)
    return home


def run(home, name="api-11111111", cwd=API, users=lambda: [], login=True):
    return migrate(home, "default", name, cwd, users, login)


def tree(path):
    return {
        str(p.relative_to(path)): (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
        for p in sorted(path.rglob("*"))
    }


def config(home, name="api-11111111"):
    return home.config("default", name)


def sessions(home, name="api-11111111", key=KEY):
    return tree(config(home, name) / "projects" / key)


def forget(home, name="api-11111111"):
    """As if the sessions had not been copied yet."""
    (home.config_root("default") / legacy.DONE / name).unlink()


def test_session_key_is_the_name_claude_code_gives():
    assert session_key("/home/hogejo/Projects/lyceum/crew-teamcity") == "-home-hogejo-Projects-lyceum-crew-teamcity"
    assert session_key("/home/crew/.crew-claude") == "-home-crew--crew-claude"
    assert session_key("/srv/café/\U0001f600") == "-srv-caf----"
    assert session_key("/" + "a" * 200) is None


def test_the_project_takes_its_sessions_and_the_login_and_leaves_the_old_directory_as_it_was(home):
    before = tree(home.legacy_config("default"))
    messages = run(home)
    assert set(sessions(home)) == SESSION_FILES
    assert sessions(home)[f"{S1}.jsonl"] == b"one\n"
    assert (config(home) / ".credentials.json").read_text() == login()
    assert (config(home) / ".credentials.json").stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in config(home).iterdir()) == [".credentials.json", "projects"]
    assert tree(home.legacy_config("default")) == before
    assert any("2 session files" in message for message in messages)
    assert any("login" in message for message in messages)


def test_only_the_files_of_sessions_are_copied(home):
    run(home)
    assert "memory/MEMORY.md" not in sessions(home) and "notes.txt" not in sessions(home)


def test_a_copy_keeps_the_time_claude_code_orders_sessions_by(home):
    run(home)
    assert (config(home) / "projects" / KEY / f"{S1}.jsonl").stat().st_mtime == 1_000_000_000


def test_nothing_without_the_old_directory(tmp_path):
    home = Home(tmp_path)
    config(home).mkdir(parents=True)
    assert run(home) == []
    assert not home.legacy_config("default").exists()


def test_sessions_are_copied_once(home):
    run(home)
    (home.legacy_config("default") / "projects" / KEY / f"{S3}.jsonl").write_text("written by an old jail\n")
    assert run(home, users=lambda: pytest.fail("Docker is asked again")) == []
    assert f"{S3}.jsonl" not in sessions(home)


def test_a_project_that_starts_long_after_the_others_still_takes_its_sessions(home):
    run(home)
    run(home, "web-22222222", "/srv/code/web")
    assert sessions(home, "web-22222222", "-srv-code-web") == {f"{S2}.jsonl": b"web\n"}


def test_a_session_that_an_old_jail_went_on_writing_is_brought_up_to_date(home):
    (config(home) / "projects" / KEY).mkdir(parents=True)
    (config(home) / "projects" / KEY / f"{S1}.jsonl").write_text("on")
    messages = run(home)
    assert sessions(home)[f"{S1}.jsonl"] == b"one\n"
    assert not any("differ" in message for message in messages)


def test_a_session_resumed_in_the_new_place_is_up_to_date(home, monkeypatch):
    monkeypatch.setattr(legacy, "CHUNK", 2)
    run(home)
    (config(home) / "projects" / KEY / f"{S1}.jsonl").write_text("one\nresumed\n")
    forget(home)
    messages = run(home)
    assert sessions(home)[f"{S1}.jsonl"] == b"one\nresumed\n"
    assert not any("differ" in message for message in messages)


def test_a_session_that_differs_is_kept_and_named(home):
    (config(home) / "projects" / KEY).mkdir(parents=True)
    (config(home) / "projects" / KEY / f"{S1}.jsonl").write_text("other\n")
    messages = run(home)
    assert sessions(home)[f"{S1}.jsonl"] == b"other\n"
    assert any("differ" in message and f"{S1}.jsonl" in message for message in messages)


def test_the_maintain_session_takes_its_sessions(home):
    (home.legacy_config("default") / "projects" / "-home-crew--crew-claude").mkdir()
    (home.legacy_config("default") / "projects" / "-home-crew--crew-claude" / f"{S3}.jsonl").write_text("m")
    run(home, MAINTAIN_CONFIG, jail.STATE)
    assert sessions(home, MAINTAIN_CONFIG, "-home-crew--crew-claude") == {f"{S3}.jsonl": b"m"}


def test_links_in_the_old_directory_are_not_followed(home, tmp_path):
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "key").write_text("host secret")
    old = home.legacy_config("default") / "projects" / KEY
    (old / f"{S2}.jsonl").symlink_to(secret / "key")
    (old / S2).symlink_to(secret)
    (old / S1 / "linked").symlink_to(secret / "key")
    os.mkfifo(old / f"{S3}.jsonl")
    run(home)
    assert set(sessions(home)) == SESSION_FILES


def test_a_linked_session_directory_or_old_directory_gives_nothing(home, tmp_path):
    outside = tmp_path / "outside"
    (outside / "projects" / KEY).mkdir(parents=True)
    (outside / "projects" / KEY / f"{S3}.jsonl").write_text("x")
    (outside / ".credentials.json").write_text(login("other", "other"))
    old = home.legacy_config("default")
    os.rename(old / "projects" / KEY, old / "moved")
    (old / "projects" / KEY).symlink_to(outside / "projects" / KEY)
    run(home)
    assert not (config(home) / "projects" / KEY).exists()

    os.rename(old, old.with_name("real"))
    old.symlink_to(outside)
    messages = run(home, "web-22222222", "/srv/code/web")
    assert any("cannot be read" in message for message in messages)
    assert not (config(home, "web-22222222") / ".credentials.json").exists()


def test_links_in_the_project_config_directory_are_not_written_through(home, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "victim").write_text("keep")
    (config(home) / "projects").symlink_to(outside)
    run(home)
    assert tree(outside) == {"victim": b"keep"}

    (config(home) / "projects").unlink()
    forget(home)
    (config(home) / "projects" / KEY).mkdir(parents=True)
    (config(home) / "projects" / KEY / f"{S1}.jsonl").symlink_to(outside / "victim")
    messages = run(home)
    assert tree(outside) == {"victim": b"keep"}
    assert any(f"{S1}.jsonl" in message for message in messages)


def test_a_deep_tree_is_cut_off(home):
    levels = [home.legacy_config("default") / "projects" / KEY / S1]
    for _ in range(1200):
        levels.append(levels[-1] / "d")
        os.mkdir(levels[-1])
    try:
        messages = run(home)
        assert f"{S1}.jsonl" in sessions(home)
        assert any("too deep" in message for message in messages)
    finally:
        # pytest removes old temporary directories recursively.
        for level in reversed(levels[1:]):
            os.rmdir(level)


def test_a_file_over_the_limit_is_left_out(home, monkeypatch):
    monkeypatch.setattr(legacy, "FILE_LIMIT", 3)
    messages = run(home)
    assert f"{S1}.jsonl" not in sessions(home) and f"{S1}/subagents/a.jsonl" not in sessions(home)
    assert any("too large" in message for message in messages)


def test_a_file_over_the_total_is_left_out(home, monkeypatch):
    monkeypatch.setattr(legacy, "TOTAL_LIMIT", 5)
    run(home)
    assert len([name for name in sessions(home) if name.endswith(".jsonl")]) == 1


def test_a_read_only_session_directory_is_reported_and_tried_again(home):
    (config(home) / "projects" / KEY).mkdir(parents=True)
    (config(home) / "projects" / KEY).chmod(0o500)
    try:
        messages = run(home)
        assert any("next start tries again" in message for message in messages)
        assert not (home.config_root("default") / legacy.DONE / "api-11111111").exists()
    finally:
        (config(home) / "projects" / KEY).chmod(0o700)
    run(home)
    assert set(sessions(home)) == SESSION_FILES


def test_names_the_copy_uses_for_its_own_files_do_not_matter(home):
    (config(home) / "projects" / KEY).mkdir(parents=True)
    for name in (f".{S1}.jsonl.crew-partial", ".crew-partial"):
        (config(home) / "projects" / KEY / name).mkdir()
    run(home)
    assert f"{S1}.jsonl" in sessions(home)


def test_an_unexpected_error_does_not_stop_the_start(home, monkeypatch):
    def broken(*args):
        raise RecursionError("deep")

    monkeypatch.setattr(legacy, "_take_sessions", broken)
    (message,) = run(home)
    assert "RecursionError" in message and "start goes on" in message


def test_the_login_goes_to_one_project_only(home):
    run(home)
    messages = run(home, "web-22222222", "/srv/code/web")
    assert not (config(home, "web-22222222") / ".credentials.json").exists()
    assert any("went to" in message and "api-11111111" in message for message in messages)


def test_a_failed_copy_of_the_login_leaves_it_for_the_next_start(home, monkeypatch):
    real = legacy._write_bytes

    def failing(dir_fd, name, data):
        if name == legacy.LOGIN:
            raise PermissionError(13, "Permission denied")
        real(dir_fd, name, data)

    monkeypatch.setattr(legacy, "_write_bytes", failing)
    messages = run(home)
    assert any("could not be copied" in message for message in messages)
    assert not (home.config_root("default") / legacy.GIVEN).exists()
    monkeypatch.setattr(legacy, "_write_bytes", real)
    run(home)
    assert (config(home) / ".credentials.json").read_text() == login()


def test_a_project_with_a_login_keeps_it(home):
    own = config(home) / ".credentials.json"
    own.write_text(login("mine", "mine"))
    run(home)
    assert own.read_text() == login("mine", "mine")
    assert not (home.config_root("default") / legacy.GIVEN).exists()


def test_without_login_the_old_one_stays_for_another_project(home):
    run(home, login=False)
    assert not (config(home) / ".credentials.json").exists()
    run(home, "web-22222222", "/srv/code/web")
    assert (config(home, "web-22222222") / ".credentials.json").read_text() == login()


def test_the_login_is_not_copied_next_to_a_copy_of_it(home):
    """Two copies of one login break when one of them refreshes it."""
    (config(home, "web-22222222") / ".credentials.json").write_text(login("r1", "a2"))
    messages = run(home)
    assert not (config(home) / ".credentials.json").exists()
    assert any("holds a copy" in message for message in messages)


def test_another_login_of_the_context_does_not_stop_the_copy(home):
    (config(home, "web-22222222") / ".credentials.json").write_text(login("own", "own"))
    run(home)
    assert (config(home) / ".credentials.json").read_text() == login()


@pytest.mark.parametrize(
    "users, says", [(lambda: ["crew-claude-web-22222222"], "web-22222222"), (lambda: None, "Docker")]
)
def test_nothing_is_taken_while_an_old_jail_may_write_the_old_directory(home, users, says):
    messages = run(home, users=users)
    assert not (config(home) / ".credentials.json").exists() and not (config(home) / "projects").exists()
    assert any(says in message for message in messages)
    run(home)
    assert set(sessions(home)) == SESSION_FILES


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"claudeAiOauth": {"refreshToken": ""}}'])
def test_something_that_is_no_login_is_not_copied(home, content):
    (home.legacy_config("default") / ".credentials.json").write_text(content)
    assert not any("login" in message for message in run(home))
    assert not (config(home) / ".credentials.json").exists()


def test_a_linked_login_is_not_copied(home, tmp_path):
    (tmp_path / "planted").write_text(login("planted", "planted"))
    old = home.legacy_config("default") / ".credentials.json"
    old.unlink()
    old.symlink_to(tmp_path / "planted")
    run(home)
    assert not (config(home) / ".credentials.json").exists()


def test_running_jails_that_mount_a_path_are_found(docker, tmp_path):
    docker.set(mounts={"crew-claude-web-22222222": [str(tmp_path / "old")], "crew-claude-api-1": [str(tmp_path)]})
    assert jail.mounting(tmp_path / "old") == ["crew-claude-web-22222222"]
    docker.set(mounts={})
    assert jail.mounting(tmp_path / "old") == []
    docker.set(ps_status=1)
    assert jail.mounting(tmp_path / "old") is None
