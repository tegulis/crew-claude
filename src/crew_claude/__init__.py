"""crew-claude: jailed Claude Code agent teams on a Max subscription. The design is in SPEC.md."""

from importlib.metadata import version

__version__ = version("crew-claude")


class CrewError(Exception):
    """A problem the user can fix. The command prints the message and exits with status 1."""
