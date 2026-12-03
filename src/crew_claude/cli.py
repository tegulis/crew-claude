"""The command `crew-claude` (SPEC §4)."""

from __future__ import annotations

import subprocess
import sys
from functools import partial
from pathlib import Path

import click

from . import CrewError, __version__, contexts, harness, image, jail, legacy, login, repository
from .paths import MAINTAIN_CONFIG, Home, slug_for
from .render import render, render_all

LEAD = ("claude", "--agent", "crew-lead")
MAINTAIN = ("claude", "--agent", "crew-maintain")
SHELL = ("bash",)


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("directory", required=False, type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--context", "requested", metavar="NAME", help="Bind the project to this context, or pick the account.")
@click.option("--login", "do_login", is_flag=True, help="Log the project in to Claude, for the first time or again.")
@click.option("--maintain", is_flag=True, help="Tidy memory and context files in a jail without a project.")
@click.option("--shell", is_flag=True, help="Start bash in the jail in place of Claude Code.")
@click.version_option(__version__, prog_name="crew-claude")
def main(directory: Path | None, requested: str | None, do_login: bool, maintain: bool, shell: bool) -> None:
    """Start the crew for the project in DIRECTORY (default: the current directory) inside its Docker jail."""
    try:
        if do_login + maintain > 1 or (do_login and shell):
            raise CrewError("Use one of --login and --maintain. --shell goes with a project or with --maintain.")
        if directory and maintain:
            raise CrewError("--maintain takes no directory: it starts a jail without a project.")

        home = Home.from_env()
        harness.install(home)
        contexts.ensure_default(home)

        project = (directory or Path.cwd()).resolve()
        if do_login:
            status = _login(home, project, requested)
        elif maintain:
            status = _maintain(home, requested, shell)
        else:
            status = _project(home, project, requested, shell)
    except CrewError as error:
        raise click.ClickException(str(error)) from error
    sys.exit(status)


def _bind(home: Home, project: Path, requested: str | None) -> tuple[str, str]:
    """The slug of the project and its context, rendered and bound."""
    slug = slug_for(project)
    name = requested or contexts.bound(home, slug) or _choose(home, f"the project {project}")
    render(home, contexts.load(home, name))
    contexts.bind(home, slug, name)
    return slug, name


def _project(home: Home, project: Path, requested: str | None, shell: bool) -> int:
    slug, name = _bind(home, project, requested)
    tag = image.ensure()
    container = jail.container_name(slug)
    if jail.is_running(container):
        raise CrewError(
            f"The jail of {project} is running already (container {container}). "
            f"`docker exec -it {container} bash` opens a shell in it."
        )
    jail.prepare(home, name, slug)
    _take_legacy(home, name, slug, str(project))
    host = jail.Host.probe(project)
    renew = f"Log in with `crew-claude --login {project}` or with /login in the session."
    _warn(login.status(home, name, slug, tag, host, f"the project {project} in the context '{name}'", renew))
    if not host.git_name or not host.git_email:
        _warn(f"Git has no user.name or user.email for {project}, so commits in the jail will fail until you set them.")
    built = jail.project_jail(home, name, project, slug, tag, host, SHELL if shell else LEAD)
    repository.prepare(project)
    return _run(built)


def _maintain(home: Home, requested: str | None, shell: bool) -> int:
    name = requested or _choose(home, "the maintain session")
    render(home, contexts.load(home, name))
    tag = image.ensure()
    if jail.is_running("crew-claude-maintain"):
        raise CrewError("A maintain session is running already (container crew-claude-maintain).")
    jail.prepare(home, name, MAINTAIN_CONFIG)
    _take_legacy(home, name, MAINTAIN_CONFIG, jail.STATE)
    host = jail.Host.probe()
    subject = f"the maintain session of the context '{name}'"
    _warn(login.status(home, name, MAINTAIN_CONFIG, tag, host, subject, "Log in with /login in the session."))
    status = _run(jail.maintain_jail(home, name, tag, host, SHELL if shell else MAINTAIN))

    # The session may have changed any context file or the harness.
    for broken, error in render_all(home).items():
        _warn(f"The context '{broken}' was not rendered: {error}")
    return status


def _login(home: Home, project: Path, requested: str | None) -> int:
    slug, name = _bind(home, project, requested)
    tag = image.ensure()
    jail.prepare(home, name, slug)
    # The project is logged in anew, so the old login stays for another project.
    _take_legacy(home, name, slug, str(project), take_login=False)
    command = ("claude", "auth", "login")
    return _run(jail.account_jail(home, name, slug, tag, jail.Host.probe(), command, f"crew-claude-login-{slug}"))


def _take_legacy(home: Home, context: str, name: str, cwd: str, take_login: bool = True) -> None:
    """The sessions, and maybe the login, that a version before 0.6.0 kept for this config directory."""
    users = partial(jail.mounting, home.legacy_config(context))
    for message in legacy.migrate(home, context, name, cwd, users, take_login):
        _warn(message)


def _choose(home: Home, purpose: str) -> str:
    """The only context, or the one the user picks."""
    names = contexts.names(home)
    if len(names) == 1:
        return names[0]
    return click.prompt(f"Context for {purpose}", type=click.Choice(names))


def _run(built: jail.Jail) -> int:
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    return subprocess.run(built.argv(tty=tty)).returncode


def _warn(message: str | None) -> None:
    if message:
        click.echo(f"crew-claude: {message}", err=True)
