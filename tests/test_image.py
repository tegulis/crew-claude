import os

import pytest

from crew_claude import CrewError, __version__, image

USER = f"{os.getuid()}:{os.getgid()}"


def test_an_image_of_this_user_is_used_as_it_is(docker):
    assert image.ensure() == f"crew-claude:{__version__}"
    assert [call[0] for call in docker.calls] == ["image"]


@pytest.mark.parametrize("context", ["default", "rootless"])
def test_the_daemon_builds_whichever_builder_is_selected(docker, context):
    """A selected builder with the docker-container driver would keep the image in its cache."""
    docker.set(image_user=None, context=context, selected_builder="pedantic_tharp")
    assert image.ensure() == f"crew-claude:{__version__}"
    build = next(call for call in docker.calls if call[0] == "build")
    assert "--load" not in build and "--builder" not in build


@pytest.mark.parametrize("image_user", [None, "4242:4242"])
def test_a_missing_image_or_one_of_another_user_is_built(docker, image_user):
    docker.set(image_user=image_user)
    image.ensure()
    build = next(call for call in docker.calls if call[0] == "build")
    assert build[build.index("--tag") + 1] == f"crew-claude:{__version__}"
    assert f"crew-claude.user={USER}" in build
    uid, gid = USER.split(":")
    assert f"UID={uid}" in build and f"GID={gid}" in build
    assert build[-1] == str(image.CONTEXT)


def test_a_build_that_leaves_no_image_is_reported(docker, monkeypatch):
    docker.set(image_user=None)
    real_run = image.subprocess.run

    def build_without_result(argv, **options):
        if argv[:2] == ["docker", "build"]:
            return image.subprocess.CompletedProcess(argv, 0)
        return real_run(argv, **options)

    monkeypatch.setattr(image.subprocess, "run", build_without_result)
    with pytest.raises(CrewError, match="image store does not hold it"):
        image.ensure()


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
    for tool in ("CLAUDE_CODE", "TOKENSAVE", "GO", "TEMURIN", "PLAYWRIGHT", "PLAYWRIGHT_PYTHON"):
        assert f"ARG {tool}_VERSION=" in dockerfile
    for tool in ("TOKENSAVE", "GO", "TEMURIN", "CLAUDE_CODE"):
        assert f"ARG {tool}_SHA256_AMD64=" in dockerfile and f"ARG {tool}_SHA256_ARM64=" in dockerfile
    major, minor, patch = (int(part) for part in dockerfile.split("CLAUDE_CODE_VERSION=")[1].split()[0].split("."))
    assert (major, minor, patch) >= (2, 1, 354)
    assert ":latest" not in dockerfile
    # What `git push` over HTTPS and `gh pr create` need.
    installed = dockerfile.split("--no-install-recommends")[1].split("&&")[0].split()
    assert {"ca-certificates", "gh", "git"} <= set(installed)
    # The tools agents asked for. `xvfb-run` needs xauth, which xvfb only recommends.
    assert {"fd-find", "ffmpeg", "imagemagick", "python3-pil", "sqlite3", "xauth", "xvfb"} <= set(installed)
    assert "ln -s /usr/bin/fdfind /usr/local/bin/fd" in dockerfile
    assert "ENV JAVA_HOME=/opt/java/temurin-25" in dockerfile and ":$JAVA_HOME/bin:" in dockerfile
    # Chromium starts only with its libraries, and draws CJK and emoji only with these fonts.
    assert {"libnss3", "libgbm1", "libatk1.0-0t64", "fonts-noto-cjk", "fonts-noto-color-emoji"} <= set(installed)
    assert "playwright install --with-deps chromium chromium-headless-shell" in dockerfile
    assert '&& cmp "$(node -p' in dockerfile and "driver/package/browsers.json" in dockerfile
    assert 'sha256sum -c -' in dockerfile[dockerfile.index("ARG CLAUDE_CODE_VERSION="):]
    assert "https://github.com/tokensave-dev/tokensave-cli/releases/download/" in dockerfile
    assert "ENV PLAYWRIGHT_BROWSERS_PATH=" in dockerfile
    assert "USER crew" in dockerfile
    for script in ("crew-enter", "crew-login"):
        assert os.access(image.CONTEXT / script, os.X_OK)


LAYERS = (
    "apt-get install",
    "ARG TEMURIN_VERSION=",
    "ARG GO_VERSION=",
    "COPY --from=node",
    "ARG PLAYWRIGHT_VERSION=",
    "COPY --from=uv",
    "ARG TOKENSAVE_VERSION=",
    "ARG CLAUDE_CODE_VERSION=",
    "COPY --chmod=755 crew-enter",
    "ARG UID=",
)


def test_layers_go_from_the_least_to_the_most_often_changed():
    """A changed ARG rebuilds every later layer, so each pin is declared just before its own layer (SPEC §4)."""
    dockerfile = (image.CONTEXT / "Dockerfile").read_text()
    places = [dockerfile.index(marker) for marker in LAYERS]
    assert places == sorted(places)
    claude_code = dockerfile[dockerfile.index("ARG CLAUDE_CODE_VERSION=") :]
    assert claude_code.count("RUN ") == claude_code.split("ARG UID=")[1].count("RUN ") + 1
