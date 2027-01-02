# Momoi Labs Skills

Personal Agent Skills and workflow wrappers used across Codex and other
Agent Skills-compatible clients.

## Prerequisite

Some skills in this repository orchestrate or pair with upstream skills:

| Skill        | Upstream dependency                                                                                     | Repository / Source                                                                                                                                             |
| ------------ | ------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `setup-repo` | `setup-matt-pocock-skills`                                                                              | [`mattpocock/skills`](https://github.com/mattpocock/skills)                                                                                                     |
| `pickup`     | `handoff`                                                                                               | [`mattpocock/skills`](https://github.com/mattpocock/skills)                                                                                                     |
| `ui-craft`   | `impeccable`, `web-design-guidelines`, `modern-web-guidance`, `humanizer`, `diagram-design` *(diagrams optional)*, `frontend-design` *(greenfield optional)* | [`pbakaus/impeccable`](https://github.com/pbakaus/impeccable), [`vercel-labs/agent-skills`](https://github.com/vercel-labs/agent-skills), [`GoogleChrome/modern-web-guidance`](https://github.com/GoogleChrome/modern-web-guidance), [`blader/humanizer`](https://github.com/blader/humanizer), [`cathrynlavery/diagram-design`](https://github.com/cathrynlavery/diagram-design), [`anthropics/skills`](https://github.com/anthropics/skills) |

### Dependency graph

Solid arrows are core dependencies; dashed arrows are optional or mode-specific.

```mermaid
flowchart LR
  subgraph local["momoi-labs/skills"]
    ui-craft["ui-craft"]
    brand-craft["brand-craft"]
    setup-repo["setup-repo"]
    pickup["pickup"]
    codex-review["codex-review"]
    product-vision["product-vision"]
    my-commit["my-commit"]
  end

  subgraph upstream["Upstream skills"]
    impeccable["impeccable"]
    wdg["web-design-guidelines"]
    mwg["modern-web-guidance"]
    humanizer["humanizer"]
    diagram-design["diagram-design"]
    frontend-design["frontend-design"]
    setup-mp["setup-matt-pocock-skills"]
    handoff["handoff"]
  end

  ui-craft --> impeccable
  ui-craft --> wdg
  ui-craft --> mwg
  ui-craft --> humanizer
  ui-craft -.->|diagrams| diagram-design
  ui-craft -.->|greenfield| frontend-design

  brand-craft -.->|explore| product-vision
  setup-repo --> setup-mp
  setup-repo --> my-commit
  pickup --> handoff
  codex-review --> my-commit
  product-vision --> my-commit
```

The Agent Skills specification and the `skills` CLI do not currently resolve
transitive skill dependencies. Install the upstream skills before installing
this repository:

```bash
npx skills@latest add mattpocock/skills
npx skills@latest add pbakaus/impeccable --skill impeccable
npx skills@latest add vercel-labs/agent-skills --skill web-design-guidelines
npx skills@latest add GoogleChrome/modern-web-guidance --skill modern-web-guidance
npx skills@latest add blader/humanizer --skill humanizer
npx skills@latest add cathrynlavery/diagram-design --skill diagram-design
npx skills@latest add anthropics/skills --skill frontend-design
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
for repo_and_skill in \
  "mattpocock/skills:*" \
  "pbakaus/impeccable:impeccable" \
  "vercel-labs/agent-skills:web-design-guidelines" \
  "GoogleChrome/modern-web-guidance:modern-web-guidance" \
  "blader/humanizer:humanizer" \
  "cathrynlavery/diagram-design:diagram-design" \
  "anthropics/skills:frontend-design" \
  "momoi-labs/skills:*"
do
  npx skills@latest add "${repo_and_skill%%:*}" \
    --skill "${repo_and_skill#*:}" \
    --agent claude-code \
    --agent codex \
    --agent cursor \
    --agent opencode \
    --global \
    --yes
done
```

Drop `--global` to install into the current project instead. Confirm what landed
with `npx skills@latest list --global`.

### Install one group

The skills come in two groups, also published as plugins. Install only the
group you want:

| Plugin          | Skills                                                                                                 |
| --------------- | ------------------------------------------------------------------------------------------------------ |
| `workflow`      | `brand-craft`, `codex-review`, `create-image`, `my-commit`, `pg-researcher`, `pickup`, `product-vision`, `setup-repo`, `ui-craft` |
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

Run **`/setup-repo`** to bootstrap a repository. It orchestrates **`/setup-matt-pocock-skills`** (issue tracker, triage labels, domain docs), records **`my-commit`** as the default commit path, adds conventional-commits validation (PR title and commit messages), configures merge commits (PR title and body) as the merge strategy, prepares Changesets releases when the repository has `.changeset/`, and scaffolds `docs/PRINCIPLES.md` + ADRs. Idempotent — safe to re-run.

## Main Flow: Idea → Ship

The route most work travels.

1. **`/grill`** or **`/grill-with-docs`** — sharpen the idea through interview
2. **`/to-spec`** — turn the conversation into a spec and publish it as an epic issue
3. **`/to-tickets`** — break the epic into dependency-ordered tickets
4. **`/implement`** — implement each ticket (blockers first), with validation and PR publication

### Branching during the flow

- **Can every question be settled in conversation?** No → detour through **`/prototype`** (via **`/handoff`**):
  1. **`/handoff`** out (compact into a handoff document)
  2. Open a fresh session against that file
  3. **`/prototype`** to answer with throwaway code
  4. **`/handoff`** back (reference what you learned)
- **Multi-session build?** Use steps 1–4 above.
- **Single session?** Skip `/to-tickets` and run **`/implement`** directly.

## On-Ramps

Starting situations that generate work, then merge onto the main flow.

| Situation                                                    | Skill                                                                                    |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Bugs / requests piling up                                    | **`/triage`** — moves issues through triage roles, produces agent-ready issues           |
| Something's broken (hard bug, intermittent flake)            | **`/diagnosing-bugs`** — tight feedback loop, regression test, post-mortem               |
| Greenfield project or huge feature (too big for one session) | **`/wayfinder`** — charts a shared map of decision tickets, then hands off to `/to-spec` |

> **`/triage`** is only for issues you didn't create — bug reports, incoming feature requests. Issues produced by `/to-tickets` are already agent-ready.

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

## Workflow Skills

| Skill            | What it adds                                                                                                                                      |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `brand-craft`    | Brand identity exploration, offline showcase gallery, SVG CAD workbench, Kiso token alignment, and `docs/brand/` export                           |
| `codex-review`   | Codex reviews the plan, each slice, and the branch until it approves, with a review log in the PR                                                 |
| `create-image`   | Container image creation workflow                                                                                                                 |
| `my-commit`      | Stage related changes, create a coherent validated Git commit, and push                                                                           |
| `pickup`         | Receiving side of `handoff` — reconciles a handoff against repo state, builds the session task list                                               |
| `pg-researcher`  | PostgreSQL source code and mailing list researcher                                                                                                |
| `product-vision` | Golden Circle interview distilled into a falsifiable `STRATEGY.md` with trade-offs, anti-vision, operational profiles, and critical journeys      |
| `setup-repo`     | One-shot bootstrap: conventional-commits validation, `my-commit` as default commit, merge commits (PR title and body), `PRINCIPLES.md` + ADR scaffolding |
| `ui-craft`       | Routes UI review, redesign, prototyping, diagrams, copy cleanup, and web modernization across `impeccable`, `web-design-guidelines`, `modern-web-guidance`, `humanizer`, `diagram-design`, and greenfield-only `frontend-design` |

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
