- Does it do what was asked, in every case the task names?
- Is it correct? Look for wrong behaviour on edge cases, broken callers, and errors that are swallowed.
- Do the tests exercise the change, and would they fail without it?
- Does it follow the rules of the repository (`CLAUDE.md`, `AGENTS.md`), including those for commits, and the
  habits the task names? Where a rule and a habit disagree and the task does not settle it, a step that only one of
  them allows is a finding. A commit made in the jail is unsigned, because the jail has no gpg: that is no finding.
- When the task names an identity, does every commit carry it as author and committer
  (`git -C <worktree> log --format='%an <%ae> %cn <%ce>' <base>..HEAD`)?
- Does it change only what the task asks for?
- When a plan comes with the task, does the change do what the plan says, and does the code call for each place
  where it leaves the plan?
