"""The jail image `crew-claude:<version>` (SPEC §4)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from . import CrewError, __version__

CONTEXT = Path(__file__).parent / "image"
TAG = f"crew-claude:{__version__}"
USER_LABEL = "crew-claude.user"


def host_user() -> str:
    return f"{os.getuid()}:{os.getgid()}"


def check_host() -> None:
    if not shutil.which("docker"):
        raise CrewError("crew-claude needs Docker, and `docker` is not on the PATH.")
    if os.getuid() == 0:
        raise CrewError("crew-claude does not run as root: Claude Code refuses to skip permission prompts as root.")


def ensure() -> str:
    """Build the image unless it exists for this user. Returns its tag.

    The image creates the jail user with the uid and gid of the host user. A label records them, so an image
    that another user built is built again.
    """
    check_host()
    user = host_user()
    if _stored_for() == user:
        return TAG

    uid, gid = user.split(":")
    print(f"Building the image {TAG}. The first build takes a few minutes.", flush=True)
    build = ["docker", "build", "--tag", TAG, "--label", f"{USER_LABEL}={user}"]
    build += ["--build-arg", f"UID={uid}", "--build-arg", f"GID={gid}", str(CONTEXT)]
    if subprocess.run(build, env=os.environ | {"BUILDX_BUILDER": _daemon_builder()}).returncode != 0:
        raise CrewError(f"The image {TAG} could not be built. The output of `docker build` is above.")
    if _stored_for() != user:
        raise CrewError(
            f"The image {TAG} was built, and Docker's image store does not hold it. "
            "`docker buildx ls` shows the builders: the one with the driver `docker` stores images."
        )
    return TAG


def _daemon_builder() -> str:
    """The builder that is the Docker daemon itself. It carries the name of the Docker context.

    The daemon writes a build result straight into its image store. A builder the user selected with
    `docker buildx use` may run in a container of its own, and its result would have to be exported and loaded.
    """
    shown = subprocess.run(["docker", "context", "show"], capture_output=True, text=True)
    return shown.stdout.strip() if shown.returncode == 0 and shown.stdout.strip() else "default"


def _stored_for() -> str | None:
    """The user the image in Docker's image store was built for, or None when the store has no such image."""
    template = '{{ index .Config.Labels "%s" }}' % USER_LABEL
    found = subprocess.run(["docker", "image", "inspect", "--format", template, TAG], capture_output=True, text=True)
    return found.stdout.strip() if found.returncode == 0 else None
