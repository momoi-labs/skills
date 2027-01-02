---
name: ui-craft
description: >-
  Route UI review, redesign, prototyping, diagrams, copy cleanup, and
  web-platform modernization across upstream skills (impeccable,
  web-design-guidelines, modern-web-guidance, humanizer, optional
  diagram-design, and greenfield-only frontend-design) with automatic
  design-system detection and conflict precedence. Use when the user asks (in
  English or Portuguese) to review or audit an interface, fix UX or visual
  issues, redesign a screen, modernize HTML/CSS/JS, or build a UI prototype.
argument-hint: "Target screen, URL, screenshot, or brief, plus goal (review, redesign, polish, modernize, or greenfield)"
---

# UI Craft

Route UI work to the installed upstream skills in the right order without
copying or overriding them. Upstream updates stay intact, existing design
systems are protected, and conflicts follow a fixed precedence order.

## Upstream skills

| Skill | Source | Role |
| --- | --- | --- |
| `impeccable` | `pbakaus/impeccable` | Layout hierarchy, visual craft, form ergonomics, `detect` / `shot` checks |
| `web-design-guidelines` | `vercel-labs/agent-skills` | Accessibility, focus, form safety, interaction, and copy audit (`file:line`) |
| `modern-web-guidance` | `GoogleChrome/modern-web-guidance` | Baseline HTML, CSS, and JS primitives (`<dialog>`, `popover`, `:user-invalid`, `@container`, `@layer`) |
| `humanizer` | `blader/humanizer` | Strips AI writing tells from UI copy, empty states, error messages, and tour notes |
| `diagram-design` | `cathrynlavery/diagram-design` | Editorial SVG/HTML diagrams for screens or docs that need architecture, flow, sequence, or data visuals (optional) |
| `frontend-design` | `anthropics/skills` | Expressive editorial direction (**greenfield only**, never inside an existing design system) |

## 0. Preflight

### Check installed skills

Verify the upstream skills needed for the chosen mode before starting:

- Core (all modes): `impeccable`, `web-design-guidelines`, `modern-web-guidance`, `humanizer`
- On-demand (when diagrams are in scope): `diagram-design`
- Greenfield expressive only: `frontend-design`

If a required skill is missing, stop and give the user the install commands:

```bash
npx skills@latest add pbakaus/impeccable --skill impeccable --global
npx skills@latest add vercel-labs/agent-skills --skill web-design-guidelines --global
npx skills@latest add GoogleChrome/modern-web-guidance --skill modern-web-guidance --global
npx skills@latest add blader/humanizer --skill humanizer --global
npx skills@latest add cathrynlavery/diagram-design --skill diagram-design --global
npx skills@latest add anthropics/skills --skill frontend-design --global
```

Continue without a missing skill only if the user explicitly asks to, and state
which checks were skipped.

### Detect design-system mode

Inspect the workspace before making any visual decision:

- **System-bound:** the repository defines a design system (`docs/kiso.md`,
  `tokens.css`, `docs/brand/DESIGN.md`, `DESIGN.md`, Tailwind tokens, or a
  shared component library).
  - If the project uses Kiso, load `kiso-page` first.
  - Keep palette, typography, default light/dark theme, and component
    primitives tied to the project's system.
  - Never invoke `frontend-design` in System-bound mode.
- **Greenfield:** no design system exists yet, or the user explicitly asked for
  a new direction unrelated to the current system.
  - Apps, dashboards, and back-office tools: use `impeccable`.
  - Marketing pages, editorial concepts, or showcases: use `frontend-design`.

### Inspect rendered visuals on existing UIs

Review both the source code and a rendered view (user screenshot, live page, or
`impeccable shot`). Code alone hides dead whitespace, weak dark-mode surface
contrast, stacked chrome bars, and oversized short inputs.

When a screen nests two interfaces (such as a preview modal framing an app
screen), split findings into **Shell / Chrome** and **Screen / Content** so
edits stay scoped.

## 1. Precedence order

Apply these rules before delegating to any upstream skill:

1. Local design system and contracts (`kiso-page`, `docs/kiso.md`,
   `tokens.css`, `docs/brand/DESIGN.md`, `voice-and-tone.md`) override external
   palettes, fonts, copy rules, and style templates.
2. Accessibility, focus, and interaction safety (`web-design-guidelines`)
   override decorative styling.
3. Modern web platform primitives (`modern-web-guidance`) override legacy JS
   workarounds, while keeping the project's default light/dark theme intact
   (never flip a dark-mode app to OS-default light mode unless multi-theme
   support was requested).
4. Layout, hierarchy, and craft (`impeccable`, or `frontend-design` in
   Greenfield expressive mode) override flat single-column defaults.
5. UI copy hygiene (`humanizer`) strips AI writing tells from headings, empty
   states, helper texts, error messages, and prototype notes without overriding
   local voice-and-tone contracts.

## 2. Mode routing

Do not load all upstream skills at startup. Read each skill only when its phase
begins.

| User intent | Mode | Pipeline |
| --- | --- | --- |
| Review a screen and build a fixed prototype (default) | Redesign | `Diagnose` -> `Checkpoint 1` -> `Prototype` -> `Checkpoint 2` -> `Apply` -> `Verify` |
| Audit an existing UI without edits | Review | `Diagnose` only (read-only) |
| Fix visual clutter, hierarchy, contrast, or polish | Polish | `impeccable` (`polish` / `distill` / `layout` / `colorize` / `typeset`) -> `web-design-guidelines` verify |
| Replace legacy HTML, CSS, or JS with modern APIs | Modernize | `modern-web-guidance` (keep look and default theme) -> `web-design-guidelines` verify |
| Build or refine architecture, flow, or system diagrams in a UI or doc | Diagram | `diagram-design` (use local tokens or Kiso `<Diagram>` when present) -> `humanizer` -> `web-design-guidelines` verify |
| Create a new screen or landing page from scratch | Greenfield | `impeccable` (app/tool) or `frontend-design` (editorial/landing) -> `modern-web-guidance` -> `web-design-guidelines` |

## 3. Redesign pipeline

### Phase A: Diagnose (read-only)

1. Run `web-design-guidelines` on the target files for `file:line`
   accessibility, focus, form-safety, and copy issues.
2. Run `impeccable` (`critique` / `audit`, plus `impeccable detect` when
   available) for hierarchy, layout rhythm, contrast, and UX heuristics.
3. Run `modern-web-guidance` to flag legacy DOM, CSS, or JS patterns that
   Baseline features replace.
4. Combine findings into one deduplicated **P0-P3** list in plain language
   (split into **Shell / Chrome** and **Screen / Content** when nested),
   separating functional defects from layout upgrades.

Stop here if the user asked for Review only.

### Phase B: Checkpoint 1 (scope)

Present the prioritized diagnosis and confirm:

- which issues are in scope;
- the default next step: build a non-destructive prototype first so the user
  can compare Before vs. After before any production code changes.

**Prototype-first is the default.** Do not jump into editing production
screens, shared design-system packages, or opening PRs after a generic go-ahead
(such as "fix the suggested items" or "go ahead"). Skip the prototype only when
the user explicitly asks to edit production files directly.

### Phase C: Prototype (non-destructive)

1. Apply `impeccable` (or `frontend-design` in Greenfield expressive mode) for
   layout, grouping, visual hierarchy, states, and responsive behavior,
   following the precedence order.
2. Apply `modern-web-guidance` for semantic HTML, `<dialog>`, `popover`,
   Constraint Validation, `@container`, `@layer`, and logical properties,
   keeping the project's default theme intact.
3. Build a non-destructive prototype using the project's real tokens. Never
   commit throwaway prototypes. Structure it for fast human review:
   - **Curated tour first:** include only the 3-6 screens with visible layout
     or visual changes in `tour`. Put error states, edge cases, and non-visual
     ARIA states in `otherStates` instead of one flat dropdown.
   - **Short change notes per stop:** list 2-3 plain-language bullets in
     `whatChanged` plus `focusViewport` and `focusTheme` pointing at the view
     that matters most.
   - **1:1 flip comparison:** default to in-place `Before` / `After` flip at
     100% scale (`Space`), keeping side-by-side as a secondary option.
   - **Review server and collapsible agent panel:** run
     `scripts/review_server.py` in a **non-daemon background task** with
     `--wait` and a scratch `--out-dir`. Do not add a separate "Needs changes /
     Ajustar" toggle or inline comment textarea inside the prototype HTML; the
     bundled panel handles `Approve`, queued notes, `⌘V` pasted screenshots,
     and `Send` (`⌘⇧↵`).
     ```bash
     # Guided tour manifest mode (preferred for new prototypes)
     python3 -I <skill-dir>/scripts/review_server.py \
       --manifest /path/to/manifest.json \
       --out-dir /path/to/scratch/review \
       --agent-note "Short summary of what changed in this round." \
       --wait

     # Wrapper mode (for an existing HTML prototype or local dev URL)
     python3 -I <skill-dir>/scripts/review_server.py \
       --prototype /path/to/prototype/index.html \
       --out-dir /path/to/scratch/review \
       --title "Prototype review" \
       --agent-note "Short summary of what changed in this round." \
       --wait
     ```
     Share the printed localhost URL as a **clickable Markdown link** (never
     wrapped in inline code backticks), then end your turn so the harness wakes
     you when the user submits.

### Phase D: Checkpoint 2 (wait, iterate, or apply)

With the localhost link, list the 3-6 visual decisions that need the user's eye
in plain language (skip raw test counts and PNG inventories) and end your turn
while `review_server.py --wait` is running.

When `review_server.py --wait` exits with a submitted review, process it right
away without waiting for another user message:

1. Read `review.md` and inspect every saved screenshot (`REVIEW_ATTACHMENT=...`)
   with your file-reading tool.
2. If the user asked for changes (any note or screenshot requesting edits),
   update the prototype, re-launch `review_server.py --wait` on a free port
   reusing the **same `--out-dir`** with a new `--agent-note`, summarize what
   changed, and wait for the next round. Earlier rounds stay visible in the
   conversation thread while the new round starts clean.
3. If the user approved all screens with no open edits, apply the validated
   changes to production files (keeping shared design-system package edits in
   their own scoped change) and run Phase E.

### Phase E: Verify

1. Run `web-design-guidelines` on the prototype and on the final production UI.
2. Run `humanizer` on new or rewritten UI microcopy (headings, empty states,
   error messages, helper texts, and review tour bullets) to remove em-dash
   clutter and AI-sounding phrasing while keeping local voice-and-tone rules.
3. Check desktop and mobile renders (`impeccable detect` and `impeccable shot`
   or browser preview when available) for overflow, contrast, and spacing
   regressions.

## 4. Done

Summarize briefly:

- which mode ran (`System-bound` or `Greenfield`) and which upstream skills ran;
- key fixes grouped by Layout & Craft, Accessibility & Interaction, and Modern
  Web Platform;
- how to open or test the result (desktop and mobile) and anything left
  unverified.
