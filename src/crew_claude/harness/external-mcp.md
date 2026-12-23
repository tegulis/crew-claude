# External MCP servers

`crew-lead` calls the MCP servers that you install for a context, and no other agent does. The guard hook
(`/etc/claude-code/hooks/guard.py`) holds the rules below. SPEC §5.3 gives the design.

## Install

On the host, write the servers to `~/.crew-claude/mcp/<context>.json` (under `$CREW_CLAUDE_HOME` when it is set), in
the format of a project's `.mcp.json`:

```json
{
  "mcpServers": {
    "linear": {"type": "http", "url": "https://mcp.linear.app/mcp"},
    "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/"}
  }
}
```

- The file is a regular file of yours with mode `0600`, and others cannot write `~/.crew-claude` or its `mcp/`
  directory. A launch refuses a file that breaks this, and a missing file installs no server.
- `tokensave` is taken. Two names may not be the same after Claude Code replaces each character but letters, digits,
  `_` and `-` with `_`, as it does in a tool's name `mcp__<server>__<tool>` [names].
- crew-claude copies each server as it stands, variables, headers and helpers included. Claude Code expands them in
  the jail, so a command or helper must exist there.
- A launch renders the file with Tokensave into `build/<context>/managed-mcp.json`, which a project jail mounts at
  `/etc/claude-code/managed-mcp.json`. That file has exclusive control: a repository's `.mcp.json`, your
  `~/.claude.json`, plugins and `--mcp-config` add no server [managed-mcp]. A running jail keeps the servers it
  started with. The login and maintain jails have no MCP server.
- While the file names a server, a context's `settings` may add only permission rules (`ask` and `deny`),
  `CLAUDE_CODE_SUBAGENT_MODEL`, `model`, `availableModels` and `cleanupPeriodDays`: `crew-claude --maintain` can
  write the context's file, and the servers run with the lead's tools.

## Sign in

In the project's session, open `/mcp`, pick the server and authenticate [oauth]. Where the browser's redirect cannot
reach the jail, paste the full callback URL into the prompt that Claude Code shows. Each project's config directory
keeps its own sign-in, and removing a server from the file does not revoke it.

## Calls

- Only the main thread of `claude --agent crew-lead` calls an external server. The guard hook refuses a call whose
  hook input carries an `agent_id` (a subagent's) or another `agent_type`, and every role but the lead denies the
  servers in its frontmatter. The hook also refuses a call whose `mcp_server` is not a server of the managed file.
- The lead calls every tool of an installed server without a prompt, reads and writes alike.
- GitHub's MCP server is the exception: the hook checks each of its calls against the modes in
  `~/.crew-claude/git/<owner>/<repo>.json` (SPEC §6.6). It knows it by its URL, `https://api.githubcopilot.com/mcp`
  with an optional `/x/<toolset>`, `/readonly` and `/insiders` [github], whatever name you give it. A read passes. A
  write that the hook knows maps to the actions of every repository it names: `deny` in one of them refuses it,
  `ask` asks you, and `auto` in all lets it run. The hook refuses a tool or an argument it does not know, the
  review methods `resolve_thread` and `unresolve_thread`, which name no repository, a repository that no remote of the
  project names, a merge by another method than `merge-method`, and a write through `/readonly` or GitHub Enterprise
  (`copilot-api.<tenant>.ghe.com`, reads only). Another URL on these hosts is refused.
- A server that reaches GitHub another way, such as a proxy or a stdio command, has no modes in the hook. The lead
  checks them itself.
- `ListMcpResourcesTool` and `ReadMcpResourceTool` are the lead's only: their hook input names no server that the hook
  could check. Code Mode is off, and the hook refuses its `REPL` tool.

The hook checks Claude Code's tool calls. The agents share one Unix user, Bash and the sign-ins of the session, so a
script can use a server's credentials past the hook. Give each server an account with the least access that serves.
An organization's managed settings that rank above crew-claude's can replace the hook [managed].

## Host smoke check

The jail cannot check the managed file, which `/etc/claude-code` holds read-only. On a host with Docker and uv, this
check builds the image, mounts a test `managed-mcp.json` with a synthetic server and Tokensave, and runs the pinned
Claude Code against a mock API with no network:

```sh
repo=$(pwd -P)
scratch=$(mktemp -d)
uv run python tests/mcp_smoke.py prepare "$scratch/managed"
mkdir "$scratch/results"
docker build --build-arg UID="$(id -u)" --build-arg GID="$(id -g)" \
  --tag crew-claude:mcp-smoke src/crew_claude/image
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,mode=1777 --user "$(id -u):$(id -g)" --workdir /results \
  --mount "type=bind,src=$repo,dst=/source,readonly" \
  --mount "type=bind,src=$scratch/managed,dst=/etc/claude-code,readonly" \
  --mount "type=bind,src=$scratch/results,dst=/results" \
  crew-claude:mcp-smoke python3 /source/tests/mcp_smoke.py run /results
```

`tests/mcp_smoke.py` checks that the managed servers' calls carry an `mcp_server.source` that the hook accepts, that
the lead's own call reaches the server and its Tokensave edit changes the file, and that the hook refuses the same
call to each worker, reviewer and judge, to an unknown role and to a lead that a lead starts. It records each hook
input and verdict in `$scratch/results/<scenario>/hooks.jsonl`. Remove `$scratch` and the image afterwards.

[names]: https://code.claude.com/docs/en/permissions#mcp-tools
[managed-mcp]: https://code.claude.com/docs/en/managed-mcp
[managed]: https://code.claude.com/docs/en/managed-settings
[oauth]: https://code.claude.com/docs/en/mcp#authenticate-with-remote-mcp-servers
[github]: https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md
