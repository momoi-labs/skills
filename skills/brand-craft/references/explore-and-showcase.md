# Explore and Showcase

Use this guide when the user wants new identity directions (Explore) or wants
to see directions in real contexts (Showcase). For a targeted fix, such as
"fix this favicon", skip it and go straight to Audit, Refine or Ship.

## Explore

### 1. Discover before drawing

Check for `STRATEGY.md` in the repository root before proposing shapes:

- If `STRATEGY.md` exists, read it first and ground every direction in its
  posture, trade-offs, anti-vision, operational profiles, and critical
  journeys.
- If `STRATEGY.md` is missing, ask the user whether they want to run
  `product-vision` first (Golden Circle interview -> `STRATEGY.md`) or proceed
  directly from the repo and conversation context. Only offer this in an
  interactive session; never silently generate `STRATEGY.md` without the user's
  go-ahead.

Then read the rest of the project before proposing shapes:

- strategy (`STRATEGY.md`, README, docs), audience and the words the product
  uses about itself;
- UI rhythm: density, type, radius, color tokens;
- assets in use on real surfaces: header, favicon, app icon, social card;
- user feedback in this conversation.

Record each asset as `active`, `retired` or `uncertain`. An explicit user
rejection ("that logo is not used anymore") overrides files on disk. Never use
a retired mark as inspiration, comparison or export. Ask before you label an
ambiguous mark as current. Never delete assets on your own.

### 2. Diverge

For a new identity, default to six original directions unless the user asks
for another number. Spread them across these concept types:

| Concept | Example silhouette |
| --- | --- |
| `type-only` | The name alone, with a custom detail |
| `integrated-initial` | The initial is part of the name, never repeated beside it |
| `character` | A face or figure tied to the audience |
| `abstract-symbol` | A shape that owns a silhouette |
| `product-metaphor` | An object or action from the product |

For each direction, record: stable ID, concept, silhouette, primary font family,
a reason grounded in the product, the trade-off, and font alternatives with
license and source. Use the user's original brand as information, then move
away from it. Propose fonts beyond the current one.

Reject a direction that differs from another only in color, size or weight.
That is a variant, not a concept.

For a broad study, `build_showcase.py --broad` prints one `DIRECTION` line per
proposal and fails unless it finds at least 4 concept types, 4 distinct font
families, no pair with the same concept, silhouette and font family, and no
pair with the same mark artwork once color values are ignored. Every font
needs a `family`. Font IDs with the same family or the same font file count
once. These checks read the study file only. The
blind visual review below is still required. Do not use `--broad` for a narrow
study the user directed.

### 3. Test cold, then caption

Build the gallery with `--blind` first. Show the uncaptioned overview, ask what
each mark looks like, and only then turn captions on. Keep a short preference
log with the IDs the user liked or rejected. Keep studies versioned and
outside the product repository. Refine only the chosen direction.

## Showcase

### Build the gallery

```bash
python3 -I <skill-dir>/scripts/build_showcase.py path/to/study/showcase.json \
  --out path/to/study/gallery [--views overview,photos,type,product,sizes,kit] \
  [--blind] [--broad] [--require-complete]
```

The output folder holds one offline `index.html` with every asset embedded,
plus `downloads/` for the approved entry. Open it from disk; it needs no
server and no network. Keep the study and the output outside Git.

The six views can be built together or alone with `--views`:

- `overview`: the current identity, when there is one, and every proposal with
  equal weight. Select an entry to see its detail.
- `photos`: the same scenes, crops and plane for every entry.
- `type`: the brand name rendered in every listed font, with load status. The
  outlined artwork never changes.
- `product`: each product screen, whole and at actual size (1:1).
- `sizes`: 128 to 16 px on light and dark, with a dashed box to check padding.
- `kit`: all views for the selected entry plus downloads.

Only the entry with `"approved": true` gets a download archive.
Other entries say "Preview only". Each build removes the archives that an
earlier build wrote, so a withdrawn approval leaves no old download. Other
files in `downloads/` stay. The archive keeps only file names, in `logo/`,
`kit/` and `photos/`. Two different files with the same name in one of these
folders stop the build, even when only the case differs. Rename one of them.
Names that are not valid on Windows (`<>:"\|?*`, control characters, a
trailing dot or space, `CON`, `NUL`, `COM1` and similar) also stop the build.
A photo goes in the archive only when its scene is `cleared` and has a
non-blank `credit` and `license`. The same photo in two scenes, by path or by
content, needs the same credit and license in both. The builder does not
write or delete through a symlink in the output folder. A build with only some views has an entry
selector under the tabs, and the media kit Back button goes to the first
view in the build.

The toolbar toggles captions, comparison with the current identity, color or
one color, and light or dark. State lives in the URL hash, so a link reopens
the same view, entry and options.

### Study file

Start from `examples/showcase/showcase.json`. Paths are relative to the study
file. Absolute paths, `..`, and symlinks that leave the folder are rejected.

- `entries[]`: `id`, `name`, `status` (`current`, `proposal`, `retired`),
  `approved`, `concept`, `silhouette`, `font`, `rationale`, `tradeoff`,
  `art` (`mark`, `mark_dark`, `mark_mono`, `lockup`, `lockup_dark`,
  `lockup_mono`), optional `captures` (real product screenshots per screen ID)
  and `kit` (extra files for the approved archive: `.svg`, `.png`, `.jpg`,
  `.webp`, `.txt` or `.md`). Retired entries are dropped from every view and
  download.
- `fonts[]`: `id`, `family`, `file`, `license`, `source`.
- `scenes[]`: `id`, `label`, `photo`, `size` in photo pixels, `quad` (four
  corners: top-left, top-right, bottom-right, bottom-left), `plane` aspect,
  `art` (`mark` or `lockup`), `blend`, optional `occlusion`, `credit`,
  `license`, `cleared`.
- `screens[]`: `id`, `label`, `image`, `size`, `placements[]` with `x`, `y`,
  `w`, `h` in screenshot pixels, `art`, `bg` to cover the old logo, `dark`.
- `labels`: optional UI text in the project's language.

`approved`, `cleared` and `dark` take JSON `true` or `false`. A string such as
`"false"` stops the build with the field name.

Take placement sizes from the real product: measure the header logo and
favicon boxes in the running app.

### Example

```bash
example=$(mktemp -d) || exit 1
cp -R "<skill-dir>/examples/showcase/." "$example/" || exit 1
python3 -I "$example/make_assets.py" &&
  python3 -I "<skill-dir>/scripts/build_showcase.py" "$example/showcase.json" \
    --out "$example/gallery" --broad
```

`make_assets.py` draws synthetic scenes and product screens (CC0). The example
lists four SIL OFL fonts but ships no font files. Download them from the
listed `source` into `fonts/` with the listed file names. Without them the
gallery still builds, marks each font as missing, and reports gaps.

### Photo compositing recipe

The gallery composites the exact vector, never a redrawn copy:

1. Pick blank, rights-cleared photos that fit the audience. Generated photos
   are fine for blank scenes. Never ask an image model to draw the logo.
2. Measure the four corners of the surface where the logo goes. Put them in
   `quad`, and set `plane` to that surface's aspect.
3. The gallery maps a flat plane onto the quad with a CSS `matrix3d`
   homography, fits the artwork inside it, and blends it with `multiply` so
   the photo texture shows through.
4. For an object in front of the surface, add an `occlusion` PNG of the same
   size with only that object opaque.
5. Every entry uses the same scenes, quads and plane, so the scale is equal.

To export one composite as PNG at the photo's native size, open the solo view
in headless Chromium. The example assumes a 960 by 640 px photo. Set
`--window-size` to the actual width and height of your source photo and use
a device scale factor of 1 for native pixels.

```bash
chromium --headless --force-device-scale-factor=1 --screenshot=wall-A.png --window-size=960,640 \
  "file:///path/to/gallery/index.html#solo=wall&id=A"
```

Composites are simulations. The gallery labels them, and labels whether the
photo is cleared. A real product capture (`captures`) is labeled as a capture.

### When sources are missing

- No suitable photos: use the synthetic generator or ask the user for blank
  photos with rights. Do not use photos with unknown rights in a download.
- No font files: list the font with `license` and `source` and leave `file`
  out or missing. The gallery shows "Missing" for that font, and the build
  reports a gap.
- No current identity: leave out the `current` entry. Comparison turns off
  and says so.
- A scene or screen asks for a lockup the entry lacks, or a built view
  (`photos`, `type`, `product`) has no scenes, fonts or screens: that is a gap.
  Leave the view out with `--views` when the study has no material for it.
- Any gap: the build prints `GAP:` lines and `INCOMPLETE`. Do not call the
  comparison finished. Use `--require-complete` to fail the build instead.

### Safety

The builder rejects SVG with scripts, event attributes, `foreignObject`,
embedded images, external `href` or `url()`, backslashes in styles or
attributes (CSS escapes), DOCTYPE, and processing
instructions, in the gallery and in the archive. It removes the XML
declaration. Raster files must match their extension. It rejects HTML and
other active file types in `kit`. All text goes in
through `textContent`. The page has a strict Content Security Policy and
loads nothing from the network. Do not put private data in study files you
share.
