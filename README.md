# crew-claude

A team of Claude Code agents that works on your projects, one Docker jail per project, on a Claude subscription.
`crew-lead` decides the effort, workers make the change in Git worktrees outside your checkout, a reviewer checks each
attempt, and you get the results.

[SPEC.md](SPEC.md) holds the design and its decisions. [AGENTS.md](AGENTS.md) holds the rules for AI agents that
work on this repository. A jail gets the base rules of
[src/crew_claude/harness/rules.md](src/crew_claude/harness/rules.md) instead.

## Install

The host needs Linux, Docker, Git, [uv](https://docs.astral.sh/uv/), Python 3.11 or later and a Claude Max
subscription. It does not need Claude Code.

```sh
uv tool install .
```

## Use

```sh
crew-claude --login ~/code/api   # once per project: prints a URL, takes the code
crew-claude ~/code/api           # start the crew for a project; without a directory, the current one
```

The first run builds the jail image, which takes a few minutes. An approved change arrives as a branch in your
repository (SPEC §6).

| Option | Effect |
|---|---|
| `--shell` | `bash` in the jail in place of Claude Code |
| `--context <name>` | binds the project to that context, from now on |
| `--maintain` | takes no directory: starts `crew-maintain`, which tidies memory and changes settings with you |

SPEC §4 describes the options and how they combine.

## Contexts

A context is one Claude account with its own settings and memory. The first start writes
`~/.crew-claude/contexts/default.json`, which sets a model per tier, an effort per role and extra managed settings.
For a second account, copy it to `company.json` and run `crew-claude --login --context company <dir>`. Each project
has its own login (SPEC §3). So does the maintain session of a context: log it in with `/login` in that session.

## Fable

In the `default` context Fable is the `top` tier, the worker and reviewer of level 6, which runs only when you ask for
it. When Fable runs out in such a run, Opus finishes it (SPEC §6.1). SPEC §4 covers what Claude Code does at Fable's
limit, usage credits included, and how to take a running session off Fable.

## Git and GitHub

Each Git and GitHub action outside a run's own scratch work, such as a push, opening or merging a pull request, a
comment, a pull, a merge or a rewrite of your branches, has a mode for the project: `deny`, `ask` (the default) or
`auto`. `crew-lead` does `ask` actions on your word and offers to save your approval as `auto`. The modes are in
`~/.crew-claude/memory/<context>/git/<owner>/<repo>.json`, shared by the checkouts of a GitHub repository:

```json
{"modes": {"push-new": "auto", "pr-open": "auto", "pr-merge": "deny"},
 "signed-commits": true, "merge-method": "fast-forward"}
```

`merge-method` (`fast-forward`, `merge`, `squash` or `rebase`) names how pull requests and local branches are merged,
and the guard hook refuses the other methods. It also refuses any command that names `git` or `gh` and that it cannot
read, such as one with an unclosed quote or one that pipes commands into a shell. `identity` (a `name` and an
`email`) is the author and committer of the project's commits, which agents set on each command.

A repository's own `AGENTS.md` or `CLAUDE.md` comes before crew's rules. Where it disagrees with your preferences or
this file, `crew-lead` asks you to settle it first; a repository's rule never stands for your word or changes the
file (SPEC §7). SPEC §6.6 lists the actions and the file's format. GitHub works for repositories on github.com, and
each project needs a `gh` login:

1. On GitHub, create a fine-grained personal access token for the one repository, with read and write access to
   Contents and Pull requests, to Issues when crew may act on issues, and to Workflows when a branch changes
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

## Alternative: Crew on OpenCode

[Crew](https://github.com/tegulis/crew) runs on OpenCode, with models from OpenRouter and an API key in place of the
subscription. For coding, workers from different labs compete, a model of another lab reviews each, and a judge from a
lab that took no part picks.

## Develop

```sh
uv sync
uv run pytest
```

The tests run the command against a recording `docker`, so they need no Docker daemon. The tests against Tokensave
itself run where the version the image pins is installed, and are skipped elsewhere.
