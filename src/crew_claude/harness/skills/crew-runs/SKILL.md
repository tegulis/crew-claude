---
name: crew-runs
description: List the run directories, worktrees and crew-tmp branches that earlier crew runs left behind, and remove the ones the user names. Use when the user asks what is left over or asks to clean up.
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
(`git -C <worktree> status --short`), and the last commit of its branch. A research run holds `answer.md` files
and no worktree.

## Remove

Remove only what the user confirmed, one run at a time:

```bash
git worktree remove <run>/<n>
git branch -D crew-tmp/<run id>/<n>
rmdir <run>
git worktree prune
```

- `git worktree remove` refuses a worktree with uncommitted or untracked files. Show the files and ask before
  `--force`.
- `git branch -D` deletes commits that no other branch holds. Name them before deleting.
- A research run directory is removed with `rm -r <run>` after the user confirmed it.
- Report what was removed and what stayed.
