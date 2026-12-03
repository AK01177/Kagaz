# Repository instructions

## Change documentation

The user requires a document of changes whenever changes are made to this project.

- Update `docs/change-log.md` in the same task as any code, configuration, test, or documentation changes. Group related edits into one dated entry per task; do not create an entry for every individual edit.
- Record the reason, affected files, resulting behavior, verification actually performed, and any remaining limitations or required follow-up. Explicitly distinguish earlier test results from checks run for the current task.
- Preserve earlier entries and put new entries first. Keep enough detail to review the work without repeating the authorization matrix or endpoint inventory in `docs/authorization-audit.md`.
- Include documentation changes in the task's entry; updating the log itself does not require a separate recursive entry.
- Never include secrets, tokens, environment variable values, or private document contents in the log.
- Link the updated change document in the final response. Read-only tasks do not require a change entry.
