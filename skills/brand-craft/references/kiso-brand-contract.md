# Momoi Labs & Kiso Brand Contract

Reference guide for aligning brand assets with Momoi Labs' product architecture (`momoi-labs/blueprint`, `momoi-labs/web`, and product consoles).

## 1. Product Personality & Visual Posture

From `kiso/docs/brand.md`:
- **Traits:** practical, technical, open, calm, precise, useful, curious, human, understated.
- **Avoid:** corporate gloss, growth-marketing gradients, gratuitous neon, or decorative chrome that fights product density.
- **Marketing vs. Product:** `momoi-labs.dev` uses a poetic dark terminal + editorial serif aesthetic (`Instrument Serif` + `JetBrains Mono` in `nocturne`). Kiso product apps stay dark-first (following OS), restrained, and WCAG AA-safe for normal text (`>= 4.5:1`).

## 2. Kiso Token Alignment

Read `tokens.css` (from the product repo or `momoi-labs/blueprint`) before picking hexes:
- Match `data-accent`: `violet` (`#5b3fc4` / `#a793f4`), `nocturne` (`#5348ab` / `#b4a9e6`, dark bg `#161826`, dark sidebar `#0d0e1b`, light bg `#f2f3f8`), `terracotta`, `teal`, `cobalt`.
- Match neutral scales (`slate` / `dark` `#211f1c` or `snes` warm cream `#e8e5db` / `#292824`).
- Sync `<meta name="theme-color" content="..." media="(prefers-color-scheme: ...)">` and `manifest.webmanifest` `theme_color` / `background_color` to `--color-background` for the product's active `data-accent`!
- Avoid bright uncalibrated accents (`#9184d9` is ~3.8:1 on `#161826` — acceptable as experimental display flourish on the marketing site, insufficient for product UI text where `#b4a9e6` hits `>= 7:1` AAA).

## 3. Typography Pairing Rules

- Default Kiso product stack: `Inter` (or `DM Sans`) via `data-typeface`, paired with `JetBrains Mono` (`data-technical-text="mono"`).
- **Editorial pairings** (e.g. `Newsreader` or `Instrument Serif` paired with `DM Sans` / `Inter` + `JetBrains Mono`):
  - Scope editorial serifs strictly to hero headings, presentation slides (`.slide`), prose articles (`.prose`), or display tiers (`.t-display`, `.t-h1`).
  - Keep dense UI controls, tables, buttons, and small `16 px` modal `.t-h3` headers in the clean sans-serif UI face so modals never read sluggish or ornamental.
- Brand SVG `wordmark.svg` and `lockup*.svg` must convert lettering to outlined `<path>`s (no `<text>` elements) and document the font license (e.g. SIL OFL 1.1) in `docs/brand/README.md`.

## 4. Standard `docs/brand/` Deliverable Layout

Every shipped brand folder uses these filenames:

| File | Purpose |
| --- | --- |
| `mark.svg`, `mark-dark.svg` | Standalone square mark (`0 0 W H`) for light and dark surfaces. |
| `mark-mono.svg` | Single-ink mark in `currentColor` (carved grooves via `<mask>` / `evenodd`). |
| `favicon.svg` | Adaptive square mark (`@media (prefers-color-scheme: dark)`), legible down to `16 px`. |
| `wordmark.svg` | Wordmark paths alone in `currentColor`. |
| `lockup.svg`, `lockup-dark.svg`, `lockup-mono.svg` | Horizontal mark + wordmark (`~1.12x` wordmark cap/body balance, consistent clear space). |
| `lockup-stacked.svg`, `lockup-stacked-dark.svg`, `lockup-stacked-mono.svg` | Centered vertical lockup. |
| `png/` | Transparent `1024 px` PNG exports (plus app icons `32 / 180 / 192 / 512 px` and `1200x630` `og.png` when publishing a web app). |
| `usage.html` | Self-contained local spec preview (`16`, `24`, `32`, `64 px` + light/dark/mono). |
| `README.md` | Short Momoi-style guide: mark summary, color table, file list, font license, React integration note. |

## 5. React Inline `<BrandMark />`, `<BrandLockup />` & `<BrandWordmark />` Contract

When the product mounts brand assets inline in React (e.g. `Shell.tsx` desktop navbar + hidden mobile header + `AuthPages.tsx`):
- Export `<BrandLockup />` (defaulting to navbar height, e.g. `height = 28`, deriving proportional `width` from the `viewBox` aspect ratio) and `<BrandWordmark />` (`fill="currentColor"`, e.g. `height = 18`) alongside `<BrandMark />` in `BrandMark.tsx` (or `<Product>Mark.tsx`).
- Render lettering inside `<BrandLockup />` and `<BrandWordmark />` as **pure baked `<path>` outlines** (extracted via `fontTools` with `0.00 px` `viewBox` drift — never `<text>` or a flex `<span>` webfont) paired with CSS `light-dark(lightHex, darkHex)` fills so product navbars and auth headers align identically on macOS, Linux, and Windows without `usWinAscent`/`hhea` CSS `line-height` drift or FOUT.
- Always wrap SVG `<clipPath>`, `<mask>`, `<linearGradient>`, and `<radialGradient>` IDs with `React.useId().replace(/:/g, "")` so a `display: none` mobile mount never collides with and blanks out a visible desktop mark in Chromium/WebKit.
- Forward `className`, accept `size` (for square `<BrandMark />`) or `height` (for proportional `<BrandLockup />` / `<BrandWordmark />`), and support optional `title` (`role="img" aria-label={title}` when named, `aria-hidden={true}` when adjacent to visible product text).
