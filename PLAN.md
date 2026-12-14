# PLAN: planned work, not in force

SPEC.md holds the design in force. This file holds what is built next. Nothing here applies until SPEC.md says so.

## Two settings in place of the ladder

The ladder of six levels (SPEC §6.1) mixes two questions. A task gets two settings instead.

| Setting | Values | Question | Raise it when |
|---|---|---|---|
| **tier** | `standard`, `frontier`, `top` | How likely is the model to get it wrong? | mistakes would be subtle and tests would not catch them, or the change touches many parts |
| **second opinion** | no, yes | Could a competent agent reasonably do something else? | several reasonable designs exist, or the choice is expensive to undo |

Simple questions stay outside both settings: `crew-lead` or a `fast` worker answers them as at level 1.

- **Levels as shorthand.** The level numbers of SPEC §6.1 stay as names for the pairs of settings. `top` with a second
  opinion has none yet: the proposal is level 7, which, like level 6, runs only on the user's word.
- **`top` with a second opinion** is allowed. Its judge is on the `frontier` tier, so no `top` judge is added.
- **Raising.** A worker's `Harder than it looked:` stop raises the setting its finding names: the tier for a change
  whose mistakes would be subtle or that touches many parts, the second opinion for open design choices.

### Code with a second opinion

Two plans, a judge, then one implementation. The two planners work on the same tier, and each writes its plan to
`<run>/plan-<n>.md`. The planner's reviewer, on the same tier, checks each plan before the judge picks one. One worker
implements the chosen plan, and its reviewer checks it as today. Two implementations of one plan come out nearly the
same and double the cost.

### Research with a second opinion

Two independent answers. Where they disagree, a further round researches only the disputed claims, until the answers
agree. At most two further rounds run. Each round goes to the same workers through a message, and the same reviewers
check the changed claims. A round is no fix round: each attempt keeps its one fix round. The report then lists the
points that stay open.

## Open

- Planning on `frontier` with an implementation on `standard`, as a later option. It waits for runs that record the
  fields of SPEC §6.2, step 8, the version, the wall-clock time and how far two attempts differ among them.
- Both settings are decided against what `runs.jsonl` records (SPEC §6.2, step 8).
