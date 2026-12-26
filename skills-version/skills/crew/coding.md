# Coding run

Role files are `${CLAUDE_SKILL_DIR}/roles/worker.md`, `reviewer.md` and `judge.md`; write their absolute paths out in
each task and message, as `SKILL.md` says. Shell variables do not survive between Bash calls, so read the printed
values and write them out in later commands.

## 1. Set up

```bash
top=$(git rev-parse --show-toplevel) && mkdir -p "$top/.crew-runs" && run=$(mktemp -d "$top/.crew-runs/XXXXXX") && base=$(git -C "$top" rev-parse HEAD) && echo "$top $run $base" && git -C "$top" branch --show-current
exclude=$(git -C "<top>" rev-parse --path-format=absolute --git-path info/exclude) && mkdir -p "$(dirname "$exclude")" && { grep -qxF '.crew-runs/' "$exclude" || echo '.crew-runs/' >> "$exclude"; }
git -C "<top>" worktree add -b "crew-tmp/<run id>/<n>/main" "<run>/<n>" "<base>"
git -C "<top>" worktree add --detach "<run>/review-<n>" "<base>"
```

`<run id>` is the last part of the run path, and `<n>` is the number of the attempt. A run counts its plans and
attempts from 1 and uses a number once, so after a worker stopped the count goes on. `<run>/review-<n>` is the
attempt's review worktree, without a branch: its reviewer checks each step there while the worker goes on in
`<run>/<n>`. With a second opinion, leave the last two commands to step 2. The attempt's branches are those under
`crew-tmp/<run id>/<n>/`: its worker may add more there, and the result is on `…/main`. In an objective, `base` of a
later run is the commit the run before delivered, not `HEAD`. Start the run log, `<run>/log.md`. If a command fails
(no repository, no commit), tell the user why and stop.

## 2. Plan twice

Only with a second opinion. Two workers plan, a judge picks one plan, and the worker that wrote it implements it: two
implementations of one plan come out nearly the same and double the cost.

- Start two workers of the tier with a planning task. Give each the task, `base`, what "done" means and the path of
  its plan, `<run>/plan-<n>.md`, each with a number of its own.
- When a planner has reported, start the reviewer of its tier for its plan. Give it the task, `base` and the path of
  the plan, and not the planner's report. A plan has one fix round: on the verdict `fix`, send the findings to its
  planner with `SendMessage`, and when it has reported, ask the same reviewer through `SendMessage` to check again. A
  plan that is not approved after it is no candidate.
- With two approved plans, start the judge of the tier. Give it the task, `base`, the plans by number with their
  paths, and the text of their reviews. Remove every agent name, tier and model name from what you pass on. The judge
  picks one plan or rejects both. One approved plan needs no judge.
- With no approved plan, or after "reject both", nothing is implemented: go to step 7.
- Make the worktree of the chosen plan and its review worktree with the last two commands of step 1. `<n>` is the
  number of the plan.

## 3. Implement

Start one worker of the tier. Give it the task, its worktree path, `base` and what "done" means. With a second
opinion, continue the planner of the chosen plan with `SendMessage` instead: give it the worktree path and tell it to
implement its plan. Give the identity of the run, when Prepare set one, to the worker and the reviewer. The worker
commits its work in steps, reports each one and ends its turn.

## 4. Review each step

The reviewer checks a step while the worker makes the next. Do not pass on the worker's report or its view of its own
work, apart from its reasons against findings.

- When the worker reports a step, `git -C <run>/<n> rev-parse HEAD` prints the step's commit. Its range runs from the
  commit of the step reviewed before, `base` for the first step, to that commit.
- Give the reviewer a range when it holds none, and run `git -C <run>/review-<n> checkout --detach <commit>` first.
  The first range starts the reviewer of the worker's tier, with the task, the paths of both worktrees, `base` and the
  range. With a second opinion this is a new reviewer, which also gets the path of the plan. Later ranges go to the
  same reviewer through `SendMessage`, each with the verdict it answers and, word for word, the worker's reasons
  against the findings it did not fix. Tell the reviewer when a range holds the last step.
- Resume the worker through `SendMessage` when you have its report of a step and the verdict on the step before, after
  the first step at once: with the findings of that verdict, minor ones included, or with "go on". So the worker
  builds at most one step past the one under review, and waits while that verdict is out. A verdict that comes while
  the worker runs waits for its next report. After the last step the worker waits for step 5.
- Every finding goes back to the worker once. A blocker or major finding that the reviewer marks `[again]` ends the
  attempt: stop the worker with `TaskStop` if it runs. The attempt cannot be delivered.

## 5. Final pass

The review of the last step covers the whole change. When its verdict is in:

- When it and the verdict on the step before approve, and `git -C <run>/<n> log --format=%s <base>..HEAD` lists no
  subject that starts with `fixup! `, deliver.
- Otherwise resume the worker with the findings of both verdicts, if any, and tell it to fold. When it has reported,
  run `git -C <run>/review-<n> checkout --detach <commit>` with its new `HEAD`, and ask the reviewer through
  `SendMessage` for the fold check. Give it the name of the worker's backup branch,
  `crew-tmp/<run id>/<n>/pre-fold-<k>`, the last commit it reviewed, and the worker's reasons against the findings it
  did not fix.
- On `approve` of a fold check, deliver. The findings of a verdict `fix` go back once more, and the worker folds again
  with the next `<k>`. The second fold check is the last: on `fix` the attempt cannot be delivered.
- The fix round of a plan does not use up the rounds of its implementation.

## 6. Deliver

- `git -C <top> rev-parse crew-tmp/<run id>/<n>/main` prints the commit that the last verdict names in `Commit:`. When
  it prints another, the branch holds commits that no reviewer approved: deliver nothing, and report it.
- Run `git -C <top> branch <name> <commit>` with the name from Prepare and the last commit of the attempt, never with
  `-f`. If the name exists, ask the user for another one.
- In an objective, from its second run on, the branch exists and holds the commit the run before delivered, which is
  this run's `base`. Move it forward: when `git -C <top> merge-base --is-ancestor <branch's commit> <commit>` succeeds,
  run `git -C <top> branch -f <name> <commit>`. The old commit stays on the branch, so nothing is lost. When the check
  fails, deliver nothing and report it.
- Create the tags that the repository's rules ask for on the delivered commits, never with `-f`. They stay local: the
  session cannot push tags, so the report gives the user the commands to create them.
- Push (below).
- For each attempt run `git -C <top> worktree remove <path>` on its worktree and its review worktree, never with
  `--force`. Then list this run's branches with `git -C <top> branch --list 'crew-tmp/<run id>/*'` and delete each with
  `git -C <top> branch -D <branch>` written out. Keep the run directory with its plans and log. Whatever Git refuses to
  remove stays, and the report names it.
- With nothing to deliver, create no branch and remove nothing.

### Push

Push every delivered branch, unless the user said no in Prepare. A push to the default branch, by force, or onto a
branch that holds commits of others is never yours to do.

1. Find the remote's default branch: `git -C <top> ls-remote --symref origin HEAD` prints
   `ref: refs/heads/<default>`. When it prints none, use `gh api repos/<owner>/<repo> --jq .default_branch`. When the
   delivery branch has that name, push nothing and report it.
2. `git -C <top> fetch origin`, then `git -C <top> ls-remote --heads origin refs/heads/<name>` prints nothing. When it
   prints a commit, push nothing and ask the user for another name. Rename the delivered branch to it with
   `git -C <top> branch -m <name> <new name>`, which keeps its commit, and push under the new name. In an objective, the
   remote may print the commit you pushed for the run before: then push, and the remote takes it as a fast-forward.
3. `git -C <top> push --no-follow-tags origin <commit>:refs/heads/<name>`. When the push is rejected, report why.

### Pull request

Open one only on the user's word. `gh pr` does not work in a cloud session, so use the REST API. Title and body say
what changed and which checks ran, as the repository's rules want them written:

```bash
gh api --method POST repos/<owner>/<repo>/pulls -f title='<title>' -f head=<name> -f base=<base branch> \
  -F body=@- --jq .html_url <<'EOF'
<body>
EOF
```

The user can also open it from the session's diff view.

### Signed commits

When the repository's rules ask for signed commits, give the user the commands that sign the delivered commits on
their own machine and move their tags, with every value written out, `<n>` counted back from the branch's last commit.
They are plain `git` commands for the user's checkout, without a worktree and without `-C`. Sign one commit with
`git commit --amend --no-edit -S`, several with `git rebase --force-rebase --gpg-sign <base>`:

```bash
git fetch origin <branch>
git switch <branch>
git rebase --force-rebase --gpg-sign <base>
git tag -f <tag> <branch>~<n>
git push --force-with-lease origin <branch>
git switch <previous branch>
```

## 7. Report

Report as `SKILL.md` says. When nothing was delivered, give the open findings, the paths of the plans and the attempt,
and the setting to raise. A plan that was not chosen is not implemented in this run.
