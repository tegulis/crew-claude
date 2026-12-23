"""The `docker run` command of each kind of jail (SPEC §3 and §4).

A jail gets exactly the mounts and the variables named here. Docker passes no host variable on its own, so an
`ANTHROPIC_API_KEY` of the host never reaches a jail.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import CrewError, __version__, harness, repository
from .paths import MAINTAIN_CONFIG, Home

JAIL_HOME = "/home/crew"
CONFIG = f"{JAIL_HOME}/.claude"
STATE = f"{JAIL_HOME}/.crew-claude"
"""The memory of the context in a project jail, and the user's state in a maintain jail."""
ETC = "/etc/claude-code"
TOKENSAVE_STATE = f"{JAIL_HOME}/.tokensave-state"
CACHE = "/var/cache/crew-claude"
SHARED_CACHES = {"NPM_CONFIG_CACHE": f"{CACHE}/npm"}
"""The tools that keep their cache in the shared one (SPEC §3). Gradle keeps its own in the project's home."""

GIT_SETTINGS = (
    # Housekeeping would fail on the read-only records of the user's worktrees. The host's Git does it.
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    # Git asks `gh` for the token that `gh auth login` stored in the jail's home. The empty value drops the helpers
    # that a configuration file names, which would be programs of the host.
    ("credential.https://github.com.helper", ""),
    ("credential.https://github.com.helper", "!gh auth git-credential"),
    # The jail has no SSH key of yours, so a remote in SSH form goes over HTTPS with that token.
    ("url.https://github.com/.insteadOf", "git@github.com:"),
    ("url.https://github.com/.insteadOf", "ssh://git@github.com/"),
)
"""The Git settings of a project jail (SPEC §3)."""

TOKENSAVE_LOCAL = {"TOKENSAVE_TELEMETRY": "off", "TOKENSAVE_UPDATE_CHECK": "disable"}
"""The variables of every jail that keep Tokensave from its worldwide counter and its release check (SPEC §4)."""

PIDS_LIMIT = 1024
PASSED_ON = ("TERM", "COLORTERM")
"""Host variables a jail inherits, so that Claude Code draws for the user's terminal."""


@dataclass(frozen=True)
class Mount:
    source: Path
    target: str
    readonly: bool = False

    def spec(self) -> str:
        if "," in f"{self.source}{self.target}":
            raise CrewError(f"Docker cannot mount a path that contains a comma: {self.source}")
        return f"type=bind,source={self.source},target={self.target}" + (",readonly" if self.readonly else "")


@dataclass(frozen=True)
class Host:
    """The facts of the host that shape a jail."""

    cpus: float
    memory: int
    git_name: str = ""
    git_email: str = ""
    terminal: tuple[tuple[str, str], ...] = ()
    github: str = ""
    """The `owner/repo` of the remote `origin` on github.com, in lower case, or empty."""

    @classmethod
    def probe(cls, repository: Path | None = None) -> Host:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        terminal = tuple((name, os.environ[name]) for name in PASSED_ON if os.environ.get(name))
        name = _git_config(repository, "user.name") if repository else ""
        email = _git_config(repository, "user.email") if repository else ""
        github = repo_key(_origin_url(repository)) if repository else ""
        return cls(os.cpu_count() or 1, memory, name, email, terminal, github)


def repo_key(url: str) -> str:
    """The `owner/repo` of a github.com remote URL, in lower case, or empty, as the guard hook reads it."""
    return harness.guard().repository_key(url)


def _origin_url(repository: Path) -> str:
    """The URL of the remote `origin` after the `url.<base>.insteadOf` rewrites of the user's configuration."""
    found = subprocess.run(["git", "-C", str(repository), "remote", "get-url", "origin"], capture_output=True, text=True)
    return found.stdout.strip() if found.returncode == 0 else ""


def _git_config(repository: Path, key: str) -> str:
    """The effective value for the repository: its own configuration, then the user's, then the system's."""
    found = subprocess.run(["git", "-C", str(repository), "config", "--get", key], capture_output=True, text=True)
    return found.stdout.strip() if found.returncode == 0 else ""


@dataclass(frozen=True)
class Jail:
    image: str
    mounts: tuple[Mount, ...]
    env: dict[str, str]
    workdir: str
    command: tuple[str, ...]
    host: Host
    name: str | None = None

    def argv(self, interactive: bool = True, tty: bool = True) -> list[str]:
        """A session is interactive, on a terminal when the launcher has one. A captured command is neither."""
        argv = ["docker", "run", "--rm", "--init"]
        argv += ["--interactive"] if interactive else []
        argv += ["--tty"] if interactive and tty else []
        argv += ["--name", self.name] if self.name else []
        argv += ["--cap-drop=ALL", "--security-opt=no-new-privileges", f"--pids-limit={PIDS_LIMIT}"]
        # With SELinux on, a bind mount that keeps its host label is unreadable in the jail (SPEC D27).
        argv += ["--security-opt=label=disable"]
        # 3/8 of the host's CPUs and half of its memory.
        argv += [f"--cpus={self.host.cpus * 3 / 8:g}", f"--memory={self.host.memory // 2}"]
        argv += ["--workdir", self.workdir]
        for mount in self.mounts:
            argv += ["--mount", mount.spec()]
        for key, value in self.env.items():
            argv += ["--env", f"{key}={value}"]
        return [*argv, self.image, *self.command]


def container_name(slug: str) -> str:
    return f"crew-claude-{slug}"


def _base_env(context: str, host: Host) -> dict[str, str]:
    return {
        "CLAUDE_CONFIG_DIR": CONFIG,
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CREW_CONTEXT": context,
        "CREW_VERSION": __version__,
        **TOKENSAVE_LOCAL,
        **dict(host.terminal),
    }


def _account_mounts(home: Home, context: str, name: str) -> tuple[Mount, ...]:
    """The Claude config directory of the project or the maintain session, and crew-claude's managed scope. Every jail
    has both. No jail sees another project's config directory, so nothing it writes there reaches another
    project."""
    return (Mount(home.config(context, name), CONFIG), Mount(home.etc(context), ETC, readonly=True))


def project_jail(
    home: Home, context: str, project: Path, slug: str, image: str, host: Host, command: tuple[str, ...]
) -> Jail:
    """`crew-enter` checks the login (SPEC §4) and syncs Tokensave's index before it runs `command`."""
    worktrees = home.worktrees(slug)
    _check_project(home, project, worktrees)

    mounts = [Mount(project, str(project))]
    mounts += [Mount(path, str(path), readonly) for path, readonly in repository.mounts(project, worktrees)]
    mounts += [
        Mount(worktrees, str(worktrees)),
        Mount(home.jail_home(slug), JAIL_HOME),
        *_account_mounts(home, context, slug),
        Mount(home.project_mcp(context), f"{ETC}/managed-mcp.json", readonly=True),
        Mount(home.memory(context), STATE),
        Mount(home.cache, CACHE),
    ]

    env = _base_env(context, host) | {
        "CREW_SLUG": slug,
        "CREW_PROJECT": str(project),
        "CREW_REPO": host.github or slug,
        "CREW_WT_DIR": str(worktrees),
        "TOKENSAVE_STATE_DIR": TOKENSAVE_STATE,
        **_login_env(
            f"the project {project} in the context '{context}'",
            f"Log in with `crew-claude --login {project}` or with /login in the session.",
        ),
        **SHARED_CACHES,
        **_git_settings(GIT_SETTINGS),
    }
    if host.git_name:
        env |= {"GIT_AUTHOR_NAME": host.git_name, "GIT_COMMITTER_NAME": host.git_name}
    if host.git_email:
        env |= {"GIT_AUTHOR_EMAIL": host.git_email, "GIT_COMMITTER_EMAIL": host.git_email}

    return Jail(image, tuple(mounts), env, str(project), ("crew-enter", *command), host, container_name(slug))


def _login_env(subject: str, renew: str) -> dict[str, str]:
    """What the login check `crew-login` of the image tells the user: what is logged in and how to log it in."""
    return {"CREW_LOGIN_SUBJECT": subject, "CREW_LOGIN_RENEW": renew}


def _git_settings(settings: tuple[tuple[str, str], ...]) -> dict[str, str]:
    """Git settings as the variables that Git reads after every configuration file. A key may repeat."""
    env = {"GIT_CONFIG_COUNT": str(len(settings))}
    for index, (key, value) in enumerate(settings):
        env |= {f"GIT_CONFIG_KEY_{index}": key, f"GIT_CONFIG_VALUE_{index}": value}
    return env


def _check_project(home: Home, project: Path, worktrees: Path) -> None:
    if project == home.root or home.root in project.parents or project in home.root.parents:
        raise CrewError(
            f"{project} holds or lies in crew-claude's state directory {home.root}, "
            "where the logins of every context are. Start crew-claude in a project outside it."
        )
    for path in (project, worktrees):
        for reserved in (JAIL_HOME, ETC):
            if str(path) == reserved or Path(reserved) in path.parents:
                raise CrewError(
                    f"{path} would be mounted at its own path, and the jail keeps {reserved} for itself. "
                    "Move the project, or set CREW_CLAUDE_HOME to a directory outside it."
                )


def maintain_jail(home: Home, context: str, image: str, host: Host, command: tuple[str, ...]) -> Jail:
    """No project. The harness, every context's memory and the context files are writable. `crew-login` checks the
    login before it runs `command`."""
    mounts = (
        *_account_mounts(home, context, MAINTAIN_CONFIG),
        Mount(home.shared, f"{STATE}/shared"),
        Mount(home.memory_root, f"{STATE}/memory"),
        Mount(home.contexts, f"{STATE}/contexts"),
    )
    env = _base_env(context, host) | _login_env(
        f"the maintain session of the context '{context}'", "Log in with /login in the session."
    )
    return Jail(image, mounts, env, STATE, ("crew-login", *command), host, "crew-claude-maintain")


def account_jail(
    home: Home, context: str, name: str, image: str, host: Host, command: tuple[str, ...], container: str | None
) -> Jail:
    """No project and no memory: for `claude auth login` of a project (`name` is its slug)."""
    mounts = _account_mounts(home, context, name)
    return Jail(image, mounts, _base_env(context, host), JAIL_HOME, command, host, container)


def prepare(home: Home, context: str, name: str) -> None:
    """Create the host directories a jail of the project `name` (its slug) or of `MAINTAIN_CONFIG` mounts. Docker would
    create a missing one as root."""
    home.config(context, name).mkdir(parents=True, exist_ok=True, mode=0o700)
    memory = home.memory(context)
    (memory / "notes").mkdir(parents=True, exist_ok=True)
    for file in ("preferences.md", "runs.jsonl"):
        (memory / file).touch()
    if name != MAINTAIN_CONFIG:
        home.worktrees(name).mkdir(parents=True, exist_ok=True)
        for cache in SHARED_CACHES.values():
            (home.cache / Path(cache).relative_to(CACHE)).mkdir(parents=True, exist_ok=True)
        jail_home = home.jail_home(name)
        for mount_point in (CONFIG, STATE):
            (jail_home / Path(mount_point).relative_to(JAIL_HOME)).mkdir(parents=True, exist_ok=True)


def is_running(name: str) -> bool:
    """Whether a container of this name runs. A stopped leftover of that name is removed."""
    found = subprocess.run(
        ["docker", "container", "inspect", "--format", "{{ .State.Running }}", name], capture_output=True, text=True
    )
    if found.returncode != 0:
        return False
    if found.stdout.strip() == "true":
        return True
    subprocess.run(["docker", "rm", name], capture_output=True)
    return False
