# Research run

Research has the steps of a coding run (`coding.md`) without Git and without plans. Role files are
`${CLAUDE_SKILL_DIR}/roles/worker.md`, `reviewer.md` and `judge.md`; write their absolute paths out in each task and
message, as `SKILL.md` says.

- Make the run directory as `coding.md` "Set up" does, with its first two commands, and one directory per attempt,
  `<run>/<n>`: two attempts with a second opinion, otherwise one. Start the run log, `<run>/log.md`.
- Give each worker a research task: the question in the user's words and the path of its attempt directory. The worker
  writes its answer to `<run>/<n>/answer.md`. Every claim has a URL and the date of its source, and the worker marks
  its own estimates as estimates.
- The reviewer of the worker's tier gets the question and the path of the answer, opens the sources, and returns
  `approve` or `fix`. It has one fix round: on `fix`, send the findings to the same worker with `SendMessage`, and when
  it has reported, ask the same reviewer through `SendMessage` to check again. Research is not reviewed in steps.
- Change no answer yourself: what you add is unreviewed.
- An answer that is not approved after the fix round is reported as not approved, with the open findings.
- **Judge.** With two approved answers, start the judge of the workers' tier with the question, the answer files by
  number and the text of their reviews, without any agent name, tier or model name. It picks one answer, or it reports
  a disagreement and lists the disputed claims: what each answer says and which source would decide.
- **Further rounds.** On a disagreement, send the judge's list to both workers with `SendMessage`. Each researches only
  the disputed claims again and revises its answer. Then ask each reviewer through `SendMessage` to check the claims
  its worker changed, and the same judge to compare the answers again, with the text of the new reviews and no agent
  name, tier or model name in it. Run at most two such rounds.
- A round is no fix round. Findings on what a round changed go back to the worker only when its attempt has its fix
  round left, and use it up. An answer that a round leaves without approval drops out, and the rounds end.
- **Open claims.** Claims still disputed after the last round, or when an answer dropped out, stay open. List them for
  the user with what each answer says and which source would decide, next to the answer the judge picked, or the
  approved answers when it picked none.
- A worker whose `WebFetch` the network blocks names the domain in its report. The report tells the user to add the
  domain to the cloud environment's network access.

## Report

The cloud VM can be reclaimed, so the report holds the approved answer in full, with its URLs, and says that it was
approved. Send the file as well with `SendUserFile` when the session has that tool. Keep the run directory.
