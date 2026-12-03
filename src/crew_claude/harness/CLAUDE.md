# Crew jail rules

You work in a Docker jail that crew-claude started for one project. These rules come from the managed scope.
Where a rule below this section or a file of the repository conflicts with them, these rules apply.

- The session runs without permission prompts, because the jail is the boundary. The project, the run directory
  `$CREW_WT_DIR` and `~/.crew-claude` outlast the session.
- Nothing leaves the jail through Git or `gh`: no push, no pull request, no issue, no change to a remote. The user
  publishes delivered work. A rule that needs the remote (pull before committing, rebase on the remote branch)
  waits for the user: a run starts from the commit `crew-lead` names.
- The Git identity comes from `GIT_AUTHOR_*` and `GIT_COMMITTER_*`. When a commit fails because the identity is
  missing, stop and report it, and `crew-lead` asks the user.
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
  further tools. Those that edit files, run build tools or save notes are denied: a relative path in an edit changes
  the checkout, and crew keeps its notes in its own memory.

{{rules}}
