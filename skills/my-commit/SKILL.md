---
name: my-commit
description: Stage related changes, create a coherent validated Git commit, and push it when the user asks to commit. Also use to prepare a commit message, apply repository commit conventions, or split work into logical commits.
---

# My Commit

Treat an explicit request to commit as authorization to stage the related
changes, create the commit, and push the resulting branch. Do not merge branches
unless the user asks.

## Workflow

1. Read repository instructions, commit configuration, validation workflows,
   and recent commit history.
2. Inspect `git status --short`, `git diff`, and `git diff --cached`.
3. Identify the files that belong to the requested change. Never stage unrelated
   work or files that may contain secrets.
4. Stage the related files. Stop when there are no relevant changes.
5. Confirm that the staged changes serve one coherent purpose. If unrelated
   work is mixed together, unstage it and propose how to split it.
6. Apply conventions in this order: explicit repository instructions,
   repository configuration and validators, then the defaults below.
7. Write a concise message that describes the problem and the solution. Do not
   narrate implementation details already visible in the diff. Apply the
   `unslop` skill to the body before committing.
8. Run the repository's validation and commit-message validator when they exist.
9. Commit with `git commit -s` unless the repository explicitly requires a
   different sign-off policy.
10. Inspect `git log -1 --format=fuller --stat`.
11. Push the current branch. If the user also requested a merge, complete that
    integration and push its target branch.

## Defaults

- Use `<type>[optional scope][!]: <subject>`.
- Use one of `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`,
  `build`, `ci`, `chore`, or `revert`.
- Use a scope only when it adds useful context. Use `!` for a breaking change.
- Keep the subject lowercase, without a trailing period, and at most 50
  characters long.
- Wrap body lines at 80 columns when a body is needed.
- Keep related code and documentation together. Split changes with different
  purposes into separate commits.
- Treat history as a narrative and let adjacent commits provide wider context.
- Never add AI assistants as co-authors or include `Generated with`,
  `Assisted-by`, or similar attribution lines.
