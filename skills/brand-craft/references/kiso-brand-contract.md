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
| `png/` | Transparent `1024 px` PNG exports matching every SVG, plus app icons (`32 / 180 / 192 / 512 px`). |
| `png/banner-light.png`, `png/banner-dark.png` | Optional panoramic README hero illustrations (`1600×600` to `1600×660`, pixel-aligned light/dark pair) for product repositories. |
| `png/og.png` | `1200×630` editorial split social card (or centered dark-card fallback when the repo has no README banner). |
| `usage.html` | Self-contained local spec preview (`16`, `24`, `32`, `64 px` + light/dark/mono). |
| `README.md` | Short Momoi-style guide: mark summary, color table, file list, font license, React integration note. |
| `DESIGN.md` | Optional [visual guide](design-md-guide.md) for identity, landing pages, docs and slides. |

In Ship, show the draft and ask once before writing. Confirm instruction
pointers separately. For app screens, `docs/kiso.md`, `tokens.css` and
installed Kiso contracts always take precedence over the guide.

## 5. README Hero Banners (`banner-light.png` & `banner-dark.png`)

Product repositories ship a pixel-aligned daylight/night panoramic hero pair (`docs/brand/png/banner-light.png` and `docs/brand/png/banner-dark.png`, matching `momoi-labs/makami`'s `assets/banner-{light,dark}.png` and `hatago`'s `docs/brand/png/banner-{light,dark}.png`):

- **Dimensions & art direction:** Panoramic wide illustration (`1600×600` to `1600×660`) inspired by the product's brand metaphor, palette, and Momoi Labs' editorial Japanese woodblock-ink / painterly aesthetic.
- **Pixel-aligned generation workflow:**
  1. Generate the daylight scene first (referencing `docs/brand/png/mark.png` whenever the mark appears diegetically in the scene). Keep **zero baked text, words, or kanji** in the artwork.
  2. Edit that exact daylight image into its pixel-aligned night/dark-mode counterpart: deep near-black sky at the top melting into GitHub Dark Mode (`#0d1117`), with warm glowing accents.
  3. Apply the **exact same panoramic crop** (`1600×600` to `1600×660`) to both images so light ↔ dark switching produces **zero layout shift**.
- **README mounting pattern:** Mount at the top of the repository `README.md` with `<picture>` (`prefers-color-scheme: dark` / `light`), followed by the centered horizontal product lockup `<picture>` (`width="280"`), a concise bold brand tagline (e.g. `A home for your apps.`), and a single concrete descriptive sentence below:

```html
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/png/banner-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/png/banner-light.png" />
    <img alt="<Product> hero illustration" src="docs/brand/png/banner-light.png" width="100%" />
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/lockup-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/lockup.svg" />
    <img alt="<Product>" src="docs/brand/lockup.svg" width="280" />
  </picture>
</p>

<p align="center"><strong>A home for your apps.</strong></p>

<p align="center">Single concrete sentence describing what the product does.</p>
```

## 6. Editorial Split Social Card (`docs/brand/png/og.png`, `1200×630`)

Use the editorial split layout when the product has an illustrated banner.

- **Right side:** Reuse the dark README hero illustration (`banner-dark` raw/wide art) softly faded leftward into a dark ground matching the brand's dark palette via a smooth horizontal linear gradient (`#111620` or surface-matched dark), framed inside a subtle rounded inner hairline border.
- **Left column (all elements flush-left on one crisp vertical axis, e.g. `x = 76`):**
  1. The product's horizontal dark lockup (`lockup-dark.svg`) with its geometry untouched.
  2. Short memorable tagline (`30–32 px`, semibold) + concise 1–2 line concrete product description (`19–20 px`, muted).
- **No-banner fallback:** Center the untouched product lockup and tagline on a dark card.
- **Parent or publisher endorsement is opt-in in either layout.** Only add it when the user explicitly requests co-branding or the organization that owns the repository explicitly requests an endorsement. Require the user to supply the asset path. Without both the request and the path, omit it. Keep the approved lockup intact at 26 to 28 px high, at bottom left in the split or separately below the centered product. Never invent attribution text.

## 7. Real-World Brand Application Mockups (Optional)

When users ask to see brand applications ("usage" / "brand in the wild") during Refine or Ship, in addition to `docs/brand/usage.html`, generate cohesive photorealistic application mockups (stationery/notebook/pin, developer desk/sticker/mug, apparel/tote, physical signage) referencing the baked `docs/brand/png/*.png` masters and present them in a clean HTML board. Keep exploratory mockup boards outside Git unless the user asks to commit them.

## 8. React Inline `<BrandMark />`, `<BrandLockup />` & `<BrandWordmark />` Contract

When the product mounts brand assets inline in React (e.g. `Shell.tsx` desktop navbar + hidden mobile header + `AuthPages.tsx`):
- Export `<BrandLockup />` (defaulting to navbar height, e.g. `height = 28`, deriving proportional `width` from the `viewBox` aspect ratio) and `<BrandWordmark />` (`fill="currentColor"`, e.g. `height = 18`) alongside `<BrandMark />` in `BrandMark.tsx` (or `<Product>Mark.tsx`).
- Render lettering inside `<BrandLockup />` and `<BrandWordmark />` as **pure baked `<path>` outlines** (extracted via `fontTools` with `0.00 px` `viewBox` drift — never `<text>` or a flex `<span>` webfont) paired with CSS `light-dark(lightHex, darkHex)` fills so product navbars and auth headers align identically on macOS, Linux, and Windows without `usWinAscent`/`hhea` CSS `line-height` drift or FOUT.
- Always wrap SVG `<clipPath>`, `<mask>`, `<linearGradient>`, and `<radialGradient>` IDs with `React.useId().replace(/:/g, "")` so a `display: none` mobile mount never collides with and blanks out a visible desktop mark in Chromium/WebKit.
- Forward `className`, accept `size` (for square `<BrandMark />`) or `height` (for proportional `<BrandLockup />` / `<BrandWordmark />`), and support optional `title` (`role="img" aria-label={title}` when named, `aria-hidden={true}` when adjacent to visible product text).

## 9. Validator profiles, banners/OG, and maskable icons

`validate_brand_kit.py` checks one of two file sets:

| Profile | Required |
| --- | --- |
| `separate-symbol` (default) | All core SVGs, `usage.html` and `README.md`, including `wordmark.svg` and stacked lockups. |
| `integrated-initial` | `mark.svg`, `mark-mono.svg`, `favicon.svg`, `lockup.svg`, `lockup-mono.svg`, `usage.html`, `README.md`, plus `mark-dark.svg` and `lockup-dark.svg` unless `mark.svg` is theme-adaptive. |

Both profiles allow absent or unmarked `DESIGN.md` guides. Put the marker
at the top because the validator looks for it only in the first 65,536 bytes.
For marked guides it checks the 65,536-byte limit, kit confinement, the v1
marker, seven headings and referenced kit files. It warns above 120 lines.
Contrast stays in `audit_brand.py --colors`.

Optional raster deliverables in `png/` are validated automatically when present (and never required when absent, preserving backward compatibility for utility repos):

- `png/banner-light.png` & `png/banner-dark.png`: must ship as a matched pair of valid PNGs with identical pixel dimensions (zero layout shift). Dimensions outside `1600×600`–`1600×660` warn by default and fail under `--strict-png`.
- `png/og.png`: must be a valid PNG; dimensions other than `1200×630` warn by default and fail under `--strict-png`.

Use `integrated-initial` when the initial is drawn as part of the name. The
standalone initial is the mark; the full horizontal name is the lockup. Never
place the initial again beside a name that already contains it. Detached
letters and stacked lockups are not required.

`--allow-viewbox-origin` accepts a finite nonzero `viewBox` origin, for
artwork whose optical center needs it. Width and height must stay positive,
and marks must stay square. Without the flag, the origin must be `0 0`.

Check padding visually in `usage.html` and in the showcase `sizes` view: the
dashed box shows the icon edge at every size.

`--maskable icon-192.png icon-512.png --maskable-background "#RRGGBB"` checks
icons declared `purpose: maskable` against the
[W3C safe zone](https://www.w3.org/TR/appmanifest/#icon-masks). Each file must
be an opaque 192 or 512 px square, 8-bit non-interlaced RGB or RGBA PNG.
Every pixel outside the centered circle of radius 40% of the size must match
the declared background within `--maskable-tolerance` (default 8 per
channel). Other PNG formats fail with a clear message. Do not apply this check
to icons that are not maskable.
