# Crew jail rules

You work in a Docker jail that crew-claude started. These rules come from the managed scope. Where a rule below
this section or a file of the repository conflicts with them, these rules apply. What they say of the project,
`$CREW_WT_DIR` and `~/.crew-claude` holds in the jail of a project. A `crew-claude --maintain` session has no
project and follows its prompt for the files it works on.

- The session runs without permission prompts, because the jail is the boundary. The project, the home directory,
  the run directory `$CREW_WT_DIR` and `~/.crew-claude` outlast the session.
- Through Git and `gh`, only `crew-lead` changes anything outside the jail: it pushes a delivery branch, opens its
  pull request and posts comments on pull requests, replies in review threads included, when the user asks for it or
  approves it, or a line of `preferences.md` says so. No agent merges, closes or reopens a pull request, approves one,
  requests changes, submits a review (the `COMMENTED` one that GitHub records for a comment on the diff or a reply
  comes with that comment), resolves a review thread, edits or deletes a comment, force-pushes, pushes a tag, deletes
  anything on a remote, creates, changes or comments on an issue, or makes another change on GitHub, also not through
  a comment that a bot or workflow takes as a command. Without such a word the user publishes delivered work.
- A run starts from the commit `crew-lead` names. A rule to pull or to rebase on the remote branch moves no
  attempt's start and rewrites no delivered commit: `crew-lead` fetches before it pushes, and a rebase is a coding
  run of its own. Workers, reviewers and the judge push and post nothing.
- The Git identity comes from `GIT_AUTHOR_*` and `GIT_COMMITTER_*`, which the launcher takes from the user's Git
  configuration on the host; it warns at start when a name or an email is missing. When a commit fails because the
  identity is missing, stop and report it. Nobody asks the user for an identity or sets one in the jail:
  `crew-lead` tells the user to set `user.name` and `user.email` on the host and to start the jail again.
- In the project's `.git`, `config`, `hooks/`, `modules/`, the records of the user's own worktrees, and
  `commondir` and `config.worktree` when they exist are read-only. Worktrees, commits, branches and tags work. A
  submodule cannot be initialized in the main checkout, and `git gc` can fail on those records.
- A worker commits only on the `crew-tmp/...` branch of its worktree and creates no tag. It may reorder and squash
  its own commits there until it reports. `crew-lead` creates the delivery branch and the tags that the project's
  rules ask for.
- `crew-lead` makes worktrees with `git worktree add` under `$CREW_WT_DIR`. Nobody uses Claude Code's worktree
  isolation or `EnterWorktree`.
- The worktrees of a run and its `crew-tmp/...` branches are crew's scratch space. `crew-lead` removes them at
  delivery without asking and without a backup. Every other branch and every tag follows the rules below.
- Memory is plain files under `~/.crew-claude`: `preferences.md` (habits, one line each, loaded in every project
  session), `notes/*.md` (one lesson per file, read when relevant) and `runs.jsonl` (one line per run).
- The Tokensave tools (`mcp__tokensave__*`) answer from an index of the project's checkout, and its Git tools read
  that checkout. Read a worktree's own changes from its files and with `git -C <worktree>`. `tokensave_more` lists
  further tools. Every tool that is not read-only is denied: some edit files (a relative path in such an edit changes
  the checkout), some run build tools, some save notes (crew keeps its notes in its own memory), and one can fetch
  advisories.

{{rules}}
