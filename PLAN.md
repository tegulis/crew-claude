# PLAN: planned work, not in force

SPEC.md holds the design in force. This file holds what is built next. Nothing here applies until SPEC.md says so.

## Code with a second opinion

Two plans, a judge, then one implementation. The two planners work on the same tier, and each writes its plan to
`<run>/plan-<n>.md`. The planner's reviewer, on the same tier, checks each plan before the judge picks one. One worker
implements the chosen plan, and its reviewer checks it as today. Two implementations of one plan come out nearly the
same and double the cost.

## Research with a second opinion

Two independent answers. Where they disagree, a further round researches only the disputed claims, until the answers
agree. At most two further rounds run. Each round goes to the same workers through a message, and the same reviewers
check the changed claims. A round is no fix round: each attempt keeps its one fix round. The report then lists the
points that stay open.

## Open

- Planning on `frontier` with an implementation on `standard`, as a later option. It waits for runs that record the
  fields of SPEC §6.2, step 8, the version, the wall-clock time and how far two attempts differ among them.
