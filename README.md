# Momoi Labs Skills

Personal Agent Skills and workflow wrappers used across Codex and other
Agent Skills-compatible clients.

## Prerequisite

Some skills in this repository wrap workflows maintained in
[`mattpocock/skills`](https://github.com/mattpocock/skills):

| Skill           | Upstream dependency                   |
| --------------- | ------------------------------------- |
| `my-handoff`    | `handoff`                             |
| `my-implement`  | `implement` and its upstream workflow |
| `my-to-tickets` | `to-tickets`                          |

The Agent Skills specification and the `skills` CLI do not currently resolve
transitive skill dependencies. Install Matt Pocock's skills before installing
this repository:

```bash
npx skills@latest add mattpocock/skills
npx skills@latest add momoi-labs/skills
```

The interactive form above prompts for which agents to install to. To choose
them explicitly, pass `--agent`. These skills are used across Claude Code,
Codex, Cursor, and OpenCode:

| Agent       | `--agent`     |
| ----------- | ------------- |
| Claude Code | `claude-code` |
| Codex       | `codex`       |
| Cursor      | `cursor`      |
| OpenCode    | `opencode`    |

For a non-interactive global installation into all four:

```bash
npx skills@latest add mattpocock/skills \
  --skill '*' \
  --agent claude-code \
  --agent codex \
  --agent cursor \
  --agent opencode \
  --global \
  --yes

npx skills@latest add momoi-labs/skills \
  --skill '*' \
  --agent claude-code \
  --agent codex \
  --agent cursor \
  --agent opencode \
  --global \
  --yes
```

Drop `--global` to install into the current project instead. Confirm what landed
with `npx skills@latest list --global`.

### Install one group

The skills come in two groups, also published as plugins. Install only the
group you want:

| Plugin          | Skills                                                                                                 |
| --------------- | ------------------------------------------------------------------------------------------------------ |
| `workflow`      | `brand-craft`, `codex-review`, `create-image`, `my-commit`, `my-handoff`, `my-implement`, `my-to-tickets`, `pg-researcher`, `pickup`, `product-vision`, `setup-repo` |
| `adhd-friendly` | `focus-buddy`, `video-study`                                                                           |

With the skills CLI, list the group's skills:

```bash
npx skills@latest add momoi-labs/skills --skill focus-buddy video-study
```

In Claude Code:

```bash
/plugin install workflow --marketplace momoi-labs/skills
/plugin install adhd-friendly --marketplace momoi-labs/skills
```

Plugin skills carry the plugin name as a prefix, such as `/workflow:my-commit`.

In Cursor, add `momoi-labs/skills` as a plugin marketplace and pick the
plugins there. The Cursor manifest has not been tested yet.

## Setup

Run **`/setup-repo`** to bootstrap a repository. It orchestrates **`/setup-matt-pocock-skills`** (issue tracker, triage labels, domain docs), records **`my-commit`** as the default commit path, adds conventional-commits validation (PR title and commit messages), sets rebase-and-merge as the merge strategy, prepares Changesets releases when the repository has `.changeset/`, and scaffolds `docs/PRINCIPLES.md` + ADRs. Idempotent — safe to re-run.

## Main Flow: Idea → Ship

The route most work travels.

1. **`/grill`** or **`/grill-with-docs`** — sharpen the idea through interview
2. **`/to-spec`** — turn the conversation into a spec and publish it as an epic issue
3. **`/my-to-tickets`** — break the epic into dependency-ordered sub-issues with native blocking relationships
4. **`/my-implement`** — implement each sub-issue (blockers first), with local validation and PR publication

### Branching during the flow

- **Can every question be settled in conversation?** No → detour through **`/prototype`** (via **`/my-handoff`**):
  1. **`/my-handoff`** out (compact into a dated document)
  2. Open a fresh session against that file
  3. **`/prototype`** to answer with throwaway code
  4. **`/my-handoff`** back (reference what you learned)
- **Multi-session build?** Use steps 1–4 above.
- **Single session?** Skip `/my-to-tickets` and run **`/my-implement`** directly.

## On-Ramps

Starting situations that generate work, then merge onto the main flow.

| Situation                                                    | Skill                                                                                    |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Bugs / requests piling up                                    | **`/triage`** — moves issues through triage roles, produces agent-ready issues           |
| Something's broken (hard bug, intermittent flake)            | **`/diagnosing-bugs`** — tight feedback loop, regression test, post-mortem               |
| Greenfield project or huge feature (too big for one session) | **`/wayfinder`** — charts a shared map of decision tickets, then hands off to `/to-spec` |

> **`/triage`** is only for issues you didn't create — bug reports, incoming feature requests. Issues produced by `/my-to-tickets` are already agent-ready.

## Codebase Health

Not feature work — upkeep.

- **`/improve-codebase-architecture`** — surfaces deepening opportunities; picking one generates an idea you can take into the main flow at `/grill-with-docs`

## Vocabulary Layers

Skills that run beneath the others, providing shared terminology.

- **`/domain-modeling`** — sharpen the project's domain language (challenge fuzzy terms, resolve overloaded words, record ADRs)
- **`/codebase-design`** — deep-module vocabulary (module, interface, depth, seam, adapter, leverage) for designing a module's shape

## ADHD-Friendly Tools

Self-contained HTML pages that put the answer first and keep the rest one click away.

- **`/focus-buddy`**: summary of the session or work, with a living TODO list and source details on demand
- **`/video-study`**: study guide from a video transcript, focused on what you want to learn, with slide screenshots, a timestamp link on every idea, a links list, and opt-in deep engineering mode or Markdown output

## Personal Wrappers

These wrap Matt Pocock's original skills with personal conventions (path naming, branch prefixes, validation loops, git workflows).

| Personal           | Original     | What it adds                                                                                   |
| ------------------ | ------------ | ---------------------------------------------------------------------------------------------- |
| `my-handoff`       | `handoff`    | Dated docs, OS temp path, slug naming, paste-ready prompt                                      |
| `my-to-tickets`    | `to-tickets` | GitHub native `--parent` / `--blocked-by`, reconciliation, shared handoff, unlock waves        |
| `my-implement`     | `implement`  | Native or T3 Code worktree, local validation loop, `my-commit`, PR publication                    |
| `brand-craft`      | (none)       | Brand identity exploration, offline showcase gallery, SVG CAD workbench, Kiso token alignment, and `docs/brand/` export |
| `codex-review`     | (none)       | Codex reviews the plan, each slice, and the branch until it approves, with a review log in the PR |
| `my-commit`        | (none)       | Personal commit gate — inspect, stage explicitly, validate                                     |
| `pickup`          | (none)       | Receiving side of `my-handoff` — reconciles a handoff against repo state, builds the session task list |
| `pg-researcher`    | (none)       | PostgreSQL source code and mailing list researcher                                             |
| `product-vision`   | (none)       | Golden Circle interview distilled into a falsifiable `STRATEGY.md` with trade-offs, anti-vision, operational profiles, and critical journeys |
| `setup-repo`        | (none)       | One-shot bootstrap: conventional-commits validation, `my-commit` as default commit, rebase-and-merge, `PRINCIPLES.md` + ADR scaffolding |

## Repository layout

Each skill follows the open
[Agent Skills specification](https://agentskills.io/specification):

```text
skills/
└── skill-name/
    ├── SKILL.md
    ├── agents/       # optional client metadata
    ├── references/   # optional supporting documentation
    └── scripts/      # optional executable helpers
```
