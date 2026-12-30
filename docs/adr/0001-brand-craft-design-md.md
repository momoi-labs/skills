---
status: accepted
date: 2026-12-30
supersedes: []
superseded_by: null
tags: [brand-craft]
---

# Keep optional visual guidance with the brand kit

The asset inventory tells authors which files exist but leaves them guessing
how to apply the identity on a landing page or slide. Ship can offer
`docs/brand/DESIGN.md` beside the assets so links travel with the kit and
the repository root stays available for an architecture `DESIGN.md`.

> **Append-only:** never edit an accepted ADR. To change a decision, write a
> new ADR and link it to the old one via `supersedes` / `superseded_by`.

## Considered options

YAML frontmatter would require a parser or a custom subset for a single
version field. Plain Markdown with `<!-- brand-craft-design: 1 -->` and
seven headings keeps the guide readable and lets the standard-library
validator distinguish it from an author's unmarked file.

## Consequences

- Ship shows the draft and asks once before writing. Editing `AGENTS.md`
  or `CLAUDE.md` changes future sessions, so the exact pointer diff needs
  separate confirmation.
- The guide covers identity and non-app pages. For Kiso app screens,
  `docs/kiso.md`, `tokens.css` and installed component contracts take
  precedence. Other projects record only approved page decisions.
- Local links must stay inside the kit. Cite outside authorities by path
  or HTTPS to avoid duplicating palettes, licenses or component rules.
- We deferred external `DESIGN.md` imports in Explore and token-driven
  `usage.html` and workbenches to v2. Each needs rules for which inputs
  to trust and how to interpret them.
