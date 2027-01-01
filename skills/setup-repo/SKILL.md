---
name: setup-repo
description: Bootstrap a new or existing repository with Momoi Labs engineering conventions — create the repository on GitHub when the user asks, configure conventional-commits validation for PR titles and commit messages, my-commit as the default commit path, merge commits (PR title and body) as the merge strategy, and PRINCIPLES.md + ADR scaffolding. Idempotent; safe to re-run. Use when setting up a new repository or adopting an existing one.
disable-model-invocation: true
---

# Setup Repo

Bootstrap a repository with the Momoi Labs engineering conventions. This skill
is **idempotent**: re-running it never duplicates a section, never overwrites
user-owned content, and converges the skill-owned files on the current
convention. It works for a fresh repository and for adopting an existing one.

## What this produces

- A GitHub repository created on demand when the current directory is not yet
  a repository or has no GitHub remote.
- Issue tracker, triage labels, and domain-doc layout — via the
  `setup-matt-pocock-skills` skill (orchestrated, not reimplemented).
- A `### Commit convention` block recording that every commit goes through
  `my-commit`, and that merges use merge commits formatted from the PR title
  and body.
- `.github/workflows/conventional-commits.yml` validating PR titles and commit
  messages with the `momoi-labs/actions/conventional-commits` action.
- Merge strategy configured to merge commits only, formatted from the PR title
  and body (GitHub repositories only).
- For a repository with Changesets: the `no-changeset` label and permission
  for GitHub Actions to open pull requests (GitHub repositories only).
- `docs/PRINCIPLES.md` (seeded with five starting principles) and `docs/adr/_template.md` (format).

## Process

### 1. Explore

Look at the current directory; don't assume. Check:

- Is this a Git repository? Run `git rev-parse --git-dir`.
  - Distinguish an absent repository from a permissions, ownership or Git
    error. Stop on any unresolved error.
- Identify remote hosts and names locally. Redact embedded credentials
  before displaying any URL.
- `AGENTS.md` / `CLAUDE.md` — which exists? Is there a `## Agent skills` block?
- `.github/workflows/` — is there already a conventional-commits workflow?
- `docs/PRINCIPLES.md`, `docs/adr/`, `CONTEXT.md`, `CONTEXT-MAP.md` — present?
- `.changeset/` — does the repository release with Changesets?

### 2. Create the repository if the user asks

This step runs only when the current directory is not a Git repository or has
no GitHub remote. Do not create anything the user did not explicitly ask for.

#### 2a. Not a Git repository

Only after confirming the directory has no Git repository:

1. Ask the user: "This directory is not a Git repository yet. Do you want me to
   create one here?"
2. If yes, run `git init`.
3. If no, stop and tell the user to run the skill from inside a Git repository.

#### 2b. No GitHub remote

If `git remote -v` returns no GitHub remote (or no remotes at all):

1. Ask the user: "This repository does not have a GitHub remote. Do you want me
   to create a GitHub repository and wire it as `origin`?"
2. If yes:
   - If a non-GitHub `origin` exists, stop and agree on a separate remote
     name with the user before creation. Substitute it in the examples.
   - Pick visibility based on what the user wants (`--public`, `--private`, or
     `--internal` for organizations). Default to `--private` when unsure.
   - Run `gh repo create` from the current directory so the CLI can infer the
     repository name and create the remote automatically. Example:
     ```bash
     gh repo create --private --source=. --remote=origin
     ```
   - If the organization matters, use `OWNER/REPO` form:
     ```bash
     gh repo create momoi-labs/new-repo --private --source=. --remote=origin
     ```
   - Verify the remote identity. Never replace an existing `origin` without
     approval. Creation does not authorize publishing commits. If
     `git rev-parse --verify HEAD` fails, leave the remote empty until the
     first commit. Push separately only when the user asks.
3. If no, skip the GitHub-specific steps below (conventional-commits workflow
   and merge strategy) and rely on `my-commit` as the local gate. Say so.

### 3. Run setup-matt-pocock-skills

Check that `setup-matt-pocock-skills` is installed and readable. Stop if
missing. Invoke the skill and follow it completely. It
configures the issue tracker, triage labels, and domain-doc layout, and writes
the `## Agent skills` block. Do not reimplement it here.

### 4. Add the commit convention block

After `setup-matt-pocock-skills` has written (or updated) the `## Agent skills`
block, add or update this sub-block inside it, in place (never a duplicate):

```markdown
### Commit convention

Create commits with `my-commit` (conventional commits). PR titles and commit
messages are validated by the `conventional-commits` workflow; merges use merge
commits formatted from the PR title and body.
```

### 5. Conventional commits validation

If the repository has a GitHub remote, write
`.github/workflows/conventional-commits.yml` from
[assets/conventional-commits.yml](assets/conventional-commits.yml). Reference
the action by its tag: `momoi-labs/actions/conventional-commits@conventional-commits-v1`.

- If the workflow does not exist, write it.
- If it exists, compare it with the seed. Preserve local customizations and
  request approval for any conflicting edits. Update in place without adding
  a second job or workflow file.
- If there is no GitHub remote, skip this step and rely on `my-commit` as the
  local gate. Say so.

### 6. Merge strategy: merge commits (PR title and body)

Skip this step without a GitHub remote. Resolve the canonical `owner/repo`
as `$repo` and confirm it matches the selected checkout. Read current settings
with `gh api "repos/$repo"`. Skip if merge commits are already the only merge
method (`allow_merge_commit` is `true`, `allow_squash_merge` and
`allow_rebase_merge` are `false`) and `merge_commit_title` is `PR_TITLE` and
`merge_commit_message` is `PR_BODY`. Otherwise preview the repository, current
and proposed values for all five settings and the exact command. Explain that
squash and rebase merge options will be disabled and that merge commits will
be formatted from the PR title and body. Require explicit user confirmation
before running the PATCH. On refusal leave the settings unchanged.

```bash
gh api -X PATCH "repos/$repo" \
  -F allow_merge_commit=true \
  -F allow_squash_merge=false \
  -F allow_rebase_merge=false \
  -f merge_commit_title=PR_TITLE \
  -f merge_commit_message=PR_BODY
```

Read back the settings and report any mismatch.

### 7. Releases with Changesets

Run this step only when the repository has `.changeset/` and a GitHub remote.
The Changeset check skips a pull request with the `no-changeset` label.
Use the same verified `$repo`. Create the label only if missing. Always
inspect the current Actions permissions.

```bash
gh label create no-changeset --repo "$repo" --description "No user-visible change"
gh api "repos/$repo/actions/permissions/workflow"
```

Skip the PUT if `can_approve_pull_request_reviews` is already true. Otherwise
preview the repository, current settings, proposed diff and exact command.
Explain that this lets Actions create **and approve** pull requests, including
the Version workflow's release PR. Require separate explicit user confirmation
before the PUT. On refusal, skip it. Re-read before writing and stop if anything
changed. Preserve `default_workflow_permissions` and unrelated settings by
sending only the approved field.

```bash
gh api -X PUT "repos/$repo/actions/permissions/workflow" \
  -F can_approve_pull_request_reviews=true
```

Read back the permissions and verify only the requested field changed.
If organization policy blocks this setting, report that the Version
workflow cannot open its pull request and leave the policy alone.

### 8. Engineering principles and ADR scaffolding

Create these only if they are absent; never overwrite existing content:

- `docs/PRINCIPLES.md` — from [assets/principles.md](assets/principles.md). It
  ships the preamble, the tie-breaker rule, and five starting principles
  (smallest viable change, commit history tells a story, compatibility
  contract, no silent defaults, and append-only decisions). Offer to adapt
  them to this repo.
- `docs/adr/_template.md` — from [assets/adr-template.md](assets/adr-template.md).
  It documents the ADR format (YAML frontmatter: `status`, `date`, `supersedes`,
  `superseded_by`, `tags`). Real ADRs are written as decisions are made —
  record every decision, append-only (see the `Decisions are recorded,
  append-only` principle in `PRINCIPLES.md`) — by `/domain-modeling`, never by
  this skill.

If `docs/PRINCIPLES.md` already exists with real content, leave it untouched.

Optional: if the user wants, help adapt or add principles now using
`/grill-with-docs`. Do not write invented principles without the user.

### 9. Idempotency contract

| Files this skill owns | Rule |
| --------------------- | ---- |
| `.github/workflows/conventional-commits.yml` | update in place; never duplicate |
| `## Agent skills` block (incl. `### Commit convention`) | update in place; never duplicate |
| `no-changeset` label and Actions workflow permissions | reuse existing label, change permissions only after approval |

| Files the user owns | Rule |
| ------------------- | ---- |
| `CONTEXT.md` / `CONTEXT-MAP.md` | created only via `setup-matt-pocock-skills` / `domain-modeling`; never overwrite |
| `docs/adr/_template.md` | create only if absent, never overwrite |
| `docs/PRINCIPLES.md` (real principles) | create skeleton only if absent; never overwrite |
| `docs/adr/NNNN-*.md` (real ADRs) | never touch; `/domain-modeling` owns them |

## Done

Report what was created, what was left untouched, and that re-running is safe.
