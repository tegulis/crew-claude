---
name: crew-runs
description: List the run directories, worktrees and crew-tmp branches that earlier crew-claude runs left behind, and remove the ones the user names. Use when the user asks what is left over or asks to clean up.
---

# Leftover runs

A run that delivered nothing, crashed or hit the usage limit leaves its worktrees and branches in place. Nothing
removes them automatically.

## List

```bash
ls -la "$CREW_WT_DIR"
git worktree list
git branch --list 'crew-tmp/*' --format='%(refname:short) %(objectname:short) %(committerdate:short) %(subject)'
```

For each run directory, show the user the attempts in it, whether each worktree has uncommitted files
(`git -C <worktree> status --short`), and the last commit of its branch. A coding run with a second opinion holds
its plans, `plan-<n>.md`, and a worktree only for the plan that was implemented and for an attempt that stopped. Each
attempt of a coding run has a review worktree, `review-<n>`, which is detached and has no branch of its own. A
research run holds `answer.md` files and no worktree.

## Remove

Remove only what the user confirmed, one run at a time:

```bash
git worktree remove <run>/<n>
git worktree remove <run>/review-<n>
git branch --list 'crew-tmp/<run id>/*'
git branch -D crew-tmp/<run id>/<n>/main
rm <run>/plan-<n>.md
rmdir <run>
git worktree prune
```

- `git worktree remove` refuses a worktree with uncommitted or untracked files. Show the files and ask before
  `--force`.
- An attempt's branches are those under `crew-tmp/<run id>/<n>/`: `…/main` and any its agent added. Delete each one
  that the list shows, written out. `git branch -D` deletes commits that no other branch holds. Name them before
  deleting.
- `git worktree prune` reports an error for each of the user's own worktrees whose directory is outside the jail.
  Their records are read-only and stay; that is expected.
- `rm` is for the plans of a coding run with a second opinion.
- A research run directory is removed with `rm -r <run>` after the user confirmed it.
- Report what was removed and what stayed.
