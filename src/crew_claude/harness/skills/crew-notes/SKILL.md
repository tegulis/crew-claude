---
name: crew-notes
description: The format of crew-claude memory, for writing a note after a run, adding a preference, or tidying notes. Use before writing to ~/.crew-claude/notes or ~/.crew-claude/preferences.md.
---

# crew-claude memory

Memory belongs to the context, so every project of the context reads it. Write what a later run in another
project could use.

## Preferences

`~/.crew-claude/preferences.md` is loaded into every project session. One habit per line, the whole file under 50 lines.
A habit that holds for one repository names it:

```markdown
- Branches are named `feat/<task>`.
- `/srv/code/api`: tests run only in CI. Do not run them locally.
- Ask before creating the delivery branch.
```

Add a line when the user states a habit or answers a question that will come up again. Change the existing line when a
habit changes. The modes of Git and GitHub actions, the merge method and the Git identity are no habits: they go into
`git/$CREW_REPO.json`, whose format `crew-lead`'s prompt gives.

## Notes

`~/.crew-claude/notes/<yyyy-mm-dd>-<topic>.md` holds one lesson. Read the file names first and open the notes that
match the task.

```markdown
---
date: 2026-12-03
repo: /srv/code/api
---

# The integration tests need the database container

`make test` passes without it and skips them. Run `make test-integration` after `docker compose up -d db`.
```

Write a note when a run met something a later run would otherwise learn again: a check that misleads, a build
step that is easy to miss, a cause that took long to find. Do not write what the repository's own files say.

## Tidying

In a `crew-claude --maintain` session: merge notes that say the same, delete notes the repository has outgrown,
and turn a lesson that keeps applying into one preference line.
