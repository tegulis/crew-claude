# crew-claude

A team of Claude Code agents that works on your projects, one Docker jail per project, on a Claude Max login.
`crew-lead` decides how much a request needs, workers make the change in Git worktrees outside your checkout, a
reviewer of the worker's tier checks each attempt, and you get a branch, or a pull request when you ask for one.

`SPEC.md` holds the design and its decisions. `AGENTS.md` holds the rules every agent follows, in this repository
and in every jail.

## Requirements

Linux, Docker, Git, Python 3.11 or later, and a Claude Max subscription. Claude Code is not needed on the host.

## Install

```
uv tool install .
```

## Use

```
crew-claude --login ~/code/api   # once per project: prints a URL, takes the code
crew-claude ~/code/api           # start the crew for a project; without a directory, the current one
```

The first start builds the image `crew-claude:<version>`, which takes a few minutes.

| Command | Starts |
|---|---|
| `crew-claude [dir]` | `crew-lead` in the jail of the project |
| `crew-claude --shell [dir]` | `bash` in the same jail |
| `crew-claude --context <name> [dir]` | the project on another Claude account, from now on |
| `crew-claude --no-fable [dir]` | a session that uses no Fable model; Opus takes its places (SPEC §4) |
| `crew-claude --login [--context <name>] [dir]` | the login of the project, for the first time or to renew it |
| `crew-claude --maintain [--context <name>]` | `crew-maintain`, which tidies memory and changes settings with you |
| `crew-claude --maintain --shell [--context <name>]` | `bash` in the jail of the maintain session |

SPEC §4 describes each command, and SPEC §6 describes how the crew handles a request.

## Contexts

A context is one Claude account with its own settings and memory. `default` exists after the first start. For a
second account, copy `~/.crew-claude/contexts/default.json` to `company.json` and run
`crew-claude --login --context company <dir>`. Each project has its own login, so that no project's jail can change
what another project's Claude Code loads (SPEC §3). The maintain session of a context has a login of its own too:
log it in with `/login` in that session.

A context file maps the tiers to models, sets the effort per role, and adds managed settings:

```json
{
  "models": {"fast": "claude-haiku-5-5", "standard": "claude-sonnet-5-5", "frontier": "claude-opus-5-5", "top": "claude-fable-5-2"},
  "effort": {"lead": "medium", "maintain": "medium", "worker": "medium", "reviewer": "high", "judge": "high"},
  "settings": {}
}
```

## Switching away from Fable

In the `default` context Fable is the `top` tier: the judge of level 3, and the worker and reviewer of level 5.
`crew-lead` runs on Sonnet. Telling it to "switch to Opus" changes no model: `/model` and settings do that, and a
hook denies `crew-lead` a model of its choosing for the agents it starts.

- **For a session:** leave with `/exit`, start `crew-claude --no-fable [dir]`, and take up the conversation with
  `/resume`. A start without the flag has Fable again.
- **Mid-session, `crew-lead` alone:** `/model opus`. The agents keep the model of their tier, and the next start
  puts `crew-lead` back on the context's model.
- **Mid-session, every agent:** on the host, add these keys to
  `~/.crew-claude/config/<context>/<slug>/settings.json`, keeping what the file holds:

  ```json
  {"availableModels": ["opus", "sonnet", "haiku"], "env": {"CLAUDE_CODE_SUBAGENT_MODEL": "claude-opus-5-5"}}
  ```

  The running session applies them: Fable leaves `/model`, a `crew-lead` that was on Fable moves to the account's
  default model, and `top` agents that start or resume afterwards run on the variable's model. Remove both keys to
  have Fable again; until then they hold for every session of the project in that context. `crew-lead` still lists
  Fable for `top`, also in what it records. A `modelOverrides` entry that maps a model to a Fable ID, in your
  settings or the repository's, gets around these keys, and so does a repository's `availableModels` list that names
  Fable, which adds to yours. `--no-fable` holds against both.

**At Fable's limit** Claude Code can ask `crew-lead`'s session, when it runs on Fable, whether to switch to the
account's default model or to continue on usage credits
([model configuration](https://code.claude.com/docs/en/model-config#fable-and-usage-credits)). Choose in that
prompt; after the switch, `top` agents run on the default model too. An agent gets no prompt. Against a simulated
limit, the first `top` agent to meet it failed, or ran on usage credits when they paid, and those started later in
that session ran on the default model (Opus on Max) without a word. A new session asked for Fable again, and
`/tasks` names the model of a running agent. How the real service signals the limit is not verified.

## Pull requests

`crew-lead` pushes a delivery branch, opens its pull request and posts comments on pull requests, replies in review
threads included, when you ask for it or approve it, or a line of the context's `preferences.md` says so (SPEC §6.2
and §6.5). It merges, closes and reopens no pull request, approves none, requests no changes, submits no review of
its own, resolves no thread and edits or deletes no comment. GitHub records a comment on the diff or a reply as a
`COMMENTED` review. This works for repositories on github.com, and each project needs a login of its own:

1. On GitHub, create a fine-grained personal access token for the one repository, with read and write access to
   Contents and Pull requests, and to Workflows when a branch changes `.github/workflows/`.
2. Run `crew-claude --shell <dir>`, or `docker exec -it crew-claude-<slug> bash` while the project's jail runs, and
   in it `gh auth login --with-token`. Paste the token, press Enter and Ctrl-D. `gh auth status` confirms it.
3. Protect the default branch with a ruleset on GitHub. Without one, the token can push to it, force-push and merge
   (SPEC §8).

`gh` keeps the token unencrypted in `~/.crew-claude/homes/<slug>/.config/gh/`. `gh auth logout` in the jail removes
it, and deleting it on GitHub revokes it. In the jail, remotes written as `git@github.com:` or
`ssh://git@github.com/` go over HTTPS. A remote that uses an SSH host alias, or another host, is not set up.

## State

Everything is under `~/.crew-claude`, or under the directory `CREW_CLAUDE_HOME` names: logins, context files,
memory, the worktrees of runs, and the private home of each jail. SPEC §3 has the layout.

## Risks

The Claude login, and the GitHub token you give a project, are readable inside its jail, so use crew-claude on
repositories you trust. The parts of `.git` that make your Git run commands are read-only in the jail, with gaps
that SPEC §8 lists along with the other risks of running crew-claude.

## Develop

```
uv sync
uv run pytest
```

The tests run the command against a recording `docker`, so they need no Docker daemon. The test of the denied
Tokensave tools runs where the version the image pins is installed, and is skipped elsewhere.

| Module | Holds |
|---|---|
| `paths`, `contexts` | the state layout, slugs, context files, project bindings |
| `harness`, `harness/` | the prompts, managed settings, hook and skills, and their installation to `shared/` |
| `agents`, `render` | the agent table, and the rendering of `build/<context>/etc/` |
| `image`, `image/` | the Dockerfile, the entry script `crew-enter` and the build |
| `jail`, `login` | the `docker run` command of each jail, and the login check |
| `repository` | the parts of a project's `.git` that its jail gets read-only |
| `cli` | the command |
