# crew-claude

A team of Claude Code agents that works on your projects, one Docker jail per project, on a Claude subscription.
`crew-lead` sets the tier and the second opinion of a task, workers make the change in Git worktrees outside your
checkout, a reviewer checks each of their commits while they make the next, and you get the results. With a second
opinion two workers each plan the change, a judge picks one plan, and its author implements it. Two answers to a
research question go back to their workers on the claims they dispute. A Claude Code plugin brings the same team to
Claude Code on the web, without the jail.

[SPEC.md](SPEC.md) holds the design and its decisions. [AGENTS.md](AGENTS.md) holds the rules for AI agents that
work on this repository. A jail gets the base rules of
[src/crew_claude/harness/rules.md](src/crew_claude/harness/rules.md) instead.

## Install

The host needs Linux, Docker, Git, [uv](https://docs.astral.sh/uv/), Python 3.11 or later and a Claude Max
subscription. It does not need Claude Code.

```sh
uv tool install --reinstall .
```

## Use

```sh
crew-claude --login ~/code/api   # once per project: prints a URL, takes the code
crew-claude ~/code/api           # start the team for a project; without a directory, the current one
```

The first run builds the jail image, which takes a few minutes. An approved change arrives as a branch in your
repository (SPEC §6).

| Option | Effect |
|---|---|
| `--shell` | `bash` in the jail in place of Claude Code |
| `--context <name>` | binds the project to that context, from now on |
| `--maintain` | takes no directory: starts `crew-maintain`, which tidies memory and changes settings with you |

SPEC §4 describes the options and how they combine.

## Claude Code on the web

`skills-version/` is a Claude Code plugin, `crew`, that brings the lead, its levels, the reviews of each step and the
judge to cloud sessions at claude.ai/code, without the jail. The lead runs on the session's model, Sonnet 5.6, and its
workers, reviewers and judges on Sonnet 5.6 or Opus 5.6. SPEC §10 says what it keeps and what it lacks.

Add it in one of these ways:

- **Marketplace:** at claude.ai/customize/plugins, choose Add > Add marketplace, enter `tegulis/crew-claude`, and add
  the plugin `crew`. The skill is `/crew:crew`. Which branch claude.ai reads is not documented; this assumes the
  default branch.
- **Plugin:** run `cd skills-version && zip -r /tmp/crew-plugin.zip .`, then upload the zip at
  claude.ai/customize/plugins with Add > Upload plugin. The skill is `/crew:crew`.
- **Repository:** copy `skills-version/skills/crew/` to the repository's `.claude/skills/crew/` and
  `skills-version/agents/*.md` to its `.claude/agents/`, and push. The skill is `/crew`.
- **Skill alone:** zip `skills-version/skills/crew/` and upload it as a skill on claude.ai. Without the agents the lead
  starts built-in agents on the same models.

Start a cloud session with Sonnet 5.6 (`/model claude-sonnet-5-6`) in Auto mode, and give the task as a goal, so that
Claude Code keeps the lead working until its report:

```text
/goal Use the crew skill on: <task>. Met when a message that starts with "Crew report:" covers every task, or while the lead waits for the user's answer to a question.
```

A request may hold several independent tasks, which run at the same time, or an objective such as "every test
passes", which the lead splits into runs that build on each other on one branch until it holds. `/crew:crew <task>`
without a goal works too. A question that the lead asks in plain text ends the goal. Answer it, then continue with:

```text
/goal Continue the crew run. Met when a message that starts with "Crew report:" covers every task.
```

The lead pushes each approved branch, never the default branch, unless the repository's rules want your word for a
push, which it then asks for. Set `"attribution": false` in the repository's `.claude/settings.json` when its rules
forbid co-author lines or session links in commits.

## Contexts

A context is one Claude account with its own settings and memory. The first start writes
`~/.crew-claude/contexts/default.json`, which sets a model per tier, an effort per role and extra managed settings.
For a second account, copy it to `company.json` and run `crew-claude --login --context company <dir>`. Each project
has its own login (SPEC §3). So does the maintain session of a context: log it in with `/login` in that session.

## MCP servers

`crew-lead` calls the MCP servers that you list for a context in `~/.crew-claude/mcp/<context>.json`, such as Linear's
or GitHub's, without asking first, and you sign in to them with `/mcp` in a project's session. No other agent calls
them, and a repository's `.mcp.json` loads no server. GitHub's MCP server follows the modes of Git and GitHub
(below). [external-mcp.md](src/crew_claude/harness/external-mcp.md) has the file's format and the rules, and SPEC
§5.3 the design. Every project jail also has Tokensave, whose edits `crew-lead` and the workers in their worktrees
make.

## Fable

In the `default` context Fable is the `top` tier, the workers and reviewers of levels 6 and 7, which run only when you
ask for them. When Fable runs out in such a run, Opus finishes it (SPEC §6.1). SPEC §4 covers what Claude Code does
at Fable's limit, usage credits included, and how to take a running session off Fable.

## Git and GitHub

Each Git and GitHub action outside a run's own scratch work, such as a push, a pull request, a comment or a change
to your branches, has a mode for the project: `deny`, `ask` (the default) or `auto`. The modes are in
`~/.crew-claude/memory/<context>/git/<owner>/<repo>.json`. Only `crew-lead` acts, and the guard hook refuses what a
mode denies. SPEC §6.6 has the actions, the file and what the hook reads. GitHub works for repositories on
github.com, and each project needs a `gh` login:

1. On GitHub, create a fine-grained personal access token for the one repository, with read and write access to
   Contents and Pull requests, to Issues when crew-claude may act on issues, and to Workflows when a branch changes
   `.github/workflows/`.
2. Run `crew-claude --shell <dir>`, or `docker exec -it crew-claude-<slug> bash` while the project's jail runs, and
   in it `gh auth login --with-token`. Paste the token, press Enter and Ctrl-D. `gh auth status` confirms it.
3. Protect the default branch with a ruleset on GitHub. Without one, the token can push to it, force-push and merge
   (SPEC §8).

`gh` keeps the token unencrypted in `~/.crew-claude/homes/<slug>/.config/gh/`. `gh auth logout` in the jail removes
it, and deleting it on GitHub revokes it. Remotes written as `git@github.com:` or `ssh://git@github.com/` go over
HTTPS in the jail. A remote that uses an SSH host alias is not set up.

## State

Logins, context files, memory, the worktrees of runs, the private home of each project and the npm cache that all
projects share are under `~/.crew-claude`, or under the directory `CREW_CLAUDE_HOME` names. SPEC §3 has the layout.

## Risks

The Claude login, and the GitHub token you give a project, are readable inside its jail, so use crew-claude on
repositories you trust. The parts of `.git` that make your Git run commands are read-only in the jail, with gaps
that SPEC §8 lists along with the other risks.

check out the alternative project [crew](https://github.com/tegulis/crew).

## Develop

```sh
uv sync
uv run pytest
```

The tests run the command against a recording `docker`, so they need no Docker daemon. The tests against Tokensave
itself run where the version the image pins is installed, and are skipped elsewhere. The check of the managed MCP
servers against the pinned Claude Code needs Docker: external-mcp.md has its commands.
