"""The external MCP servers of a context, from `~/.crew-claude/mcp/<context>.json`, and the managed settings that
must stay as packaged while they run (SPEC §5.3)."""

import json
import os
import re
import stat

from . import CrewError
from .paths import Home

LOCKED = (  # Settings that change which servers load, which hooks run or who may change either.
    "hooks", "disableAllHooks", "allowManagedHooksOnly", "allowManagedPermissionRulesOnly",
    "strictPluginOnlyCustomization", "disableClaudeAiConnectors", "allowedMcpServers",
    "allowManagedMcpServersOnly", "managedMcpServers", "allowAllClaudeAiMcps",
    "allowClaudeInChromeWithManagedMcp", "policyHelper", "managedSourcesBehavior", "disableDirectMcpSkills",
    "enabledPlugins", "prependPlugins", "appendPlugins",
)
CODE_MODE = "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE"


def tool_name(name: str) -> str:
    """The server's name as Claude Code writes it in `mcp__<server>__<tool>`."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


def load(home: Home, context: str) -> dict:
    """The servers of the context's file, `mcpServers` as Claude Code reads it, or none when the file is missing.
    Only you may be able to change the file: the servers run with the lead's tools."""
    path = home.root / "mcp" / f"{context}.json"
    if path.resolve() != path:
        raise CrewError(f"{path} is a link. Make it a file.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as file:
            info = os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                    or info.st_nlink != 1):
                raise CrewError(f"{path} is not a file of yours that only you can read and write (chmod 600).")
            if any(p.stat().st_uid != os.getuid() or p.stat().st_mode & 0o022 for p in (home.root, path.parent)):
                raise CrewError(f"Others can write {home.root} or {path.parent}. Make them yours alone (chmod go-w).")
            data = json.load(file)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise CrewError(f"{path} cannot be read as JSON.") from None
    if not isinstance(data, dict) or set(data) != {"mcpServers"} or not isinstance(data["mcpServers"], dict):
        raise CrewError(f"{path} holds an object with the key \"mcpServers\" alone, which maps names to servers.")
    names = {"tokensave"}
    for name, entry in data["mcpServers"].items():
        normalized = tool_name(name)
        if not name or normalized in names:
            raise CrewError(
                f"{path} names a server \"{name}\": a name is not empty, not \"tokensave\", and differs from the "
                "others after Claude Code replaces each character but letters, digits, `_` and `-` with `_`."
            )
        names.add(normalized)
        if not isinstance(entry, dict):
            raise CrewError(f"{path}: the server \"{name}\" is not an object.")
    # Claude Code reads the rest of each server. Rendering copies it as it stands, variables and helpers included.
    return data["mcpServers"]


def check_settings(shared: dict, extra: dict, baseline: dict, *, external: bool) -> None:
    """Refuse `shared` (the installed managed settings) and `extra` (the context's `settings`) when they change a
    LOCKED setting or turn Code Mode on. With external servers, `extra` may add only permission rules, the subagents'
    model, `model`, `availableModels` and `cleanupPeriodDays`: `crew-claude --maintain` can write the context file."""
    for source in (shared, extra):
        if not isinstance(source, dict):
            raise CrewError("Managed settings must be an object.")
        for key in LOCKED:
            if (
                source is shared and key in baseline and source.get(key) != baseline[key]
                or key in source and (key not in baseline or source[key] != baseline[key])
            ):
                raise CrewError(f"The managed setting \"{key}\" stays as packaged. Remove it from the settings.")
        env = source.get("env", {})
        if not isinstance(env, dict) or env.get(CODE_MODE, "0") != "0":
            raise CrewError(f"The managed setting env.{CODE_MODE} stays \"0\".")
        permissions = source.get("permissions", {})
        if not isinstance(permissions, dict):
            raise CrewError("The managed setting \"permissions\" is an object.")
        for key in ("allow", "ask", "deny"):
            rules = permissions.get(key, [])
            if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
                raise CrewError(f"The managed setting permissions.{key} is a list of rules.")
        if external:
            safe = {"permissions", "env", "model", "availableModels", "cleanupPeriodDays"}
            if any(key not in safe and (key not in baseline or source[key] != baseline[key]) for key in source):
                raise CrewError(
                    "With external MCP servers, a context's settings change no setting but permission rules, the "
                    "models and cleanupPeriodDays."
                )
            if set(env) - {CODE_MODE, "CLAUDE_CODE_SUBAGENT_MODEL"}:
                raise CrewError("With external MCP servers, a context's settings set no variable but "
                                "CLAUDE_CODE_SUBAGENT_MODEL.")
            if (set(permissions) - {"ask", "deny", "defaultMode"}
                    or permissions.get("defaultMode", "bypassPermissions") != "bypassPermissions"):
                raise CrewError("With external MCP servers, a context's settings add only ask and deny rules.")
