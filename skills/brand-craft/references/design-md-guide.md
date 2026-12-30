# Ship an optional brand guide

Use `docs/brand/DESIGN.md` to tell the next person how to apply the approved
identity to landing pages, marketing, docs and slides. Leave any repository-root
`DESIGN.md` alone.

## Scope and evidence

For Kiso product screens, `docs/kiso.md`, `tokens.css` and installed Kiso
component contracts always win. The guide cannot override those tokens or
contracts. Name the editorial headings where a serif belongs and keep it
out of app controls, tables and dialogs. Without Kiso, record only approved
page-level decisions supported by project evidence.

Point to the sources. Link to `README.md` in the kit for inventory and font
licenses. Cite `STRATEGY.md` for audience, `tokens.css` for palette values and
`docs/kiso.md` for app rules where present. Use repository-relative paths in
backticks under Sources and scope for files outside the kit, or link to their
HTTPS locations. Never copy palettes or component specifications.

## Ship approval

1. Resolve the repository root and every proposed target before reading or
   writing, including parent directories and include destinations. Refuse
   dangling symlinks and links that escape the repository. Stop on ambiguity.
   Keep the guide and its local asset targets inside the resolved kit.
2. Prepare a draft from approved evidence. Show the complete draft and any
   diff against an existing file. Ask once whether to ship it. Without
   explicit approval, leave the guide and instruction files untouched.
3. Recheck the destination and contents. If either changed, stop and show
   the revised draft for approval. Otherwise write only the approved guide,
   show the diff and run the kit validator. Never overwrite silently.

## V1 format

Write plain UTF-8 Markdown with the exact marker on its own line and each
of the seven level-two headings below exactly once. Aim for 40-120 lines.
Apply the competitor swap test to each rule. If replacing the product name
with a competitor's leaves the rule equally useful, give a visible example
or cut the rule.

Use kit-relative destinations for inline and reference-style local links.
In Brand assets, put literal asset paths in backticks. Reference only
files shipped for this profile. An integrated initial can use the horizontal
lockup without a separate wordmark or stack.

Adapt this example to the approved project. Remove unsupported examples
and replace the sample product and source references before approval.

```markdown
<!-- brand-craft-design: 1 -->
# Fieldbook

## Visual posture

Open each field report with one annotated specimen.
Keep the collection number visible beside the title.
Use a real notebook scan when the specimen is unavailable.

## Color and surfaces

Place scans on the paper surface so torn edges remain visible.
Reserve the accent for the pin marking the collection site.
Check that the pin survives both page themes.

## Typography

Use the editorial serif for report titles and slide openers.
Set coordinates in the technical face so columns line up.
Keep captions and navigation in the reading face.

## Layout and elevation

Align the specimen caption with the left edge of the scan.
On narrow pages move the map below the caption.
Use a thin rule between entries. Keep the scans flat.

## Brand assets

Use `lockup.svg` at the start of a report.
Use `mark.svg` beside the collection number on continuation slides.
Check the [size preview](usage.html) before shrinking the mark.

## Do and don't

Do crop the scan to show the collector's handwritten date.
Don't place a headline over the handwriting.

## Sources and scope

See [inventory and font licenses](README.md).
Use `STRATEGY.md` for the field researcher audience.
Read `tokens.css` for the paper and accent values.
For app screens, follow `docs/kiso.md`, `tokens.css` and installed Kiso contracts.
```

## Validation

Run `python3 -I <skill-dir>/scripts/validate_brand_kit.py docs/brand` with
the kit's profile. Put the marker at the top of the file. The validator
looks for it only in the first 65,536 bytes, ignoring fenced blocks and
inline code. It skips absent and unmarked guides. A marked guide must stay
inside the kit, fit within 65,536 bytes and contain exactly one supported
marker and all seven headings. More than 120 lines produces a warning.

Every local link (inline or reference-style) and every asset path in
backticks under Brand assets must name a file inside the kit. Avoid
absolute paths, parent traversal and links through symlinks that leave
the kit. HTTP, HTTPS, mailto and fragment links need no local file.
Run `audit_brand.py --colors` for contrast.

## Separate pointer approval

1. Repeat the path checks above before inspecting root `AGENTS.md` and
   `CLAUDE.md`. Follow includes and identify shared symlink targets. Edit
   shared instructions once. Skip existing pointers, including inherited
   ones. If neither file exists, propose a new `AGENTS.md`.
2. Show the exact proposed diff, including new files, adding this line to
   each independent target that needs it.

   > Read docs/brand/DESIGN.md before building landing pages, docs, slides, or other non-app surfaces.

3. Require separate, explicit confirmation for that diff. Guide approval
   alone grants no permission to edit instructions. On refusal leave them
   untouched. Recheck targets, includes and contents before applying. If
   anything changed, stop and show a fresh diff for approval.
