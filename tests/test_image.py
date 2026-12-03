import os

import pytest

from crew_claude import CrewError, __version__, image

USER = f"{os.getuid()}:{os.getgid()}"


def test_an_image_of_this_user_is_used_as_it_is(docker):
    assert image.ensure() == f"crew-claude:{__version__}"
    assert [call[0] for call in docker.calls] == ["image"]


@pytest.mark.parametrize("image_user", [None, "4242:4242"])
def test_a_missing_image_or_one_of_another_user_is_built(docker, image_user):
    docker.set(image_user=image_user)
    image.ensure()
    build = docker.calls[-1]
    assert build[0] == "build"
    assert build[build.index("--tag") + 1] == f"crew-claude:{__version__}"
    assert f"crew-claude.user={USER}" in build
    uid, gid = USER.split(":")
    assert f"UID={uid}" in build and f"GID={gid}" in build
    assert build[-1] == str(image.CONTEXT)


def test_a_failed_build_stops_the_launch(docker):
    docker.set(image_user=None, build_status=1)
    with pytest.raises(CrewError, match="could not be built"):
        image.ensure()


def test_docker_is_required(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(CrewError, match="needs Docker"):
        image.ensure()


def test_root_is_refused(docker, monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: 0)
    with pytest.raises(CrewError, match="does not run as root"):
        image.ensure()


def test_build_context_pins_every_tool():
    dockerfile = (image.CONTEXT / "Dockerfile").read_text()
    assert "FROM debian:trixie-slim" in dockerfile
    for pin in ("CLAUDE_CODE_VERSION=", "TOKENSAVE_VERSION=", "GO_VERSION=", "TOKENSAVE_SHA256_AMD64=", "GO_SHA256_ARM64="):
        assert f"ARG {pin}" in dockerfile
    major, minor, patch = (int(part) for part in dockerfile.split("CLAUDE_CODE_VERSION=")[1].split()[0].split("."))
    assert (major, minor, patch) >= (2, 1, 321)
    assert ":latest" not in dockerfile
    assert "USER crew" in dockerfile
    assert os.access(image.CONTEXT / "crew-enter", os.X_OK)
