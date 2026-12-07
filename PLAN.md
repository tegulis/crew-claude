# PLAN: planned work, not in force

SPEC.md holds the design in force. This file holds what is built next. Nothing here applies until SPEC.md says so.

## Two settings in place of the ladder

The ladder of six levels (SPEC §6.1) mixes two questions. A task gets two settings instead.

| Setting | Values | Question | Raise it when |
|---|---|---|---|
| **tier** | `standard`, `frontier`, `top` | How likely is the model to get it wrong? | mistakes would be subtle and tests would not catch them, or the change touches many parts |
| **second opinion** | no, yes | Could a competent agent reasonably do something else? | several reasonable designs exist, or the choice is expensive to undo |

Simple questions stay outside both settings: `crew-lead` or a `fast` worker answers them as at level 1.

### Code with a second opinion

Two plans, a judge, then one implementation. The two planners work on the same tier and the judge picks one plan. One
worker implements the chosen plan, and its reviewer checks it as today. Two implementations of
one plan come out nearly the same and double the cost.

### Research with a second opinion

Two independent answers. Where they disagree, a further round researches only the disputed claims, until the answers
agree. At most two further rounds run. The report then lists the points that stay open.

## Open

- Whether levels keep their numbers as shorthand for a pair of settings.
- Planning on `frontier` with an implementation on `standard`, as a later option.
- Both settings are decided against what `runs.jsonl` records (SPEC §6.2, step 8): tokens and duration for each role
  and model, the asked and the chosen level, raises midway, and repairs after delivery.
