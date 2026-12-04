# SVG CAD & Optical Engineering Playbook

Exact geometry, hybrid tracing, and typography outline rules derived from production brand systems across Momoi Labs repos.

## 1. Three-Category Vector Architecture Split

Auto-tracers (`potrace`, `vtracer`) emit noisy micro-segments, negative-Y matrix flips (`scale(0.1, -0.1)`), non-uniform X/Y stretching, and broken symmetry when misused on architectural geometry — yet hand-coding organic anatomy or brush bristles in Python produces lifeless pareidolia. Match the pipeline to the mark's category:

1. **Pure Analytical CAD (emblems, UI chrome, shields, architectural guards):**
   - Compute geometry analytically in code on an integer square grid (`viewBox="0 0 256 256"` for marks; `0 0 64 64` minimum for simple icons).
   - Replace traced contours with closed periodic splines ($C^2$ cubic Bezier interpolation over symmetric polar radii) or tangent circular arcs (`A rx ry 0 ...`) solved analytically ($G^1$ tangent points for auxiliary openings/lobes).
   - Normalize transforms cleanly (`translate(cx cy) scale(z) translate(-px -py) rotate(deg cx cy)`) or bake coordinates directly rather than stacking exporter transforms.
2. **Organic Mascots & Illustrations (animals, people, hands, botanical scenes):**
   - Never hand-write organic anatomy as Bezier paths; generate flat-fill rasters and vectorize with `potrace` + dilated back-tones (per `vector-art`), then normalize `viewBox="0 0 W H"` and strip exporter flips.
3. **Hybrid Marks: Parametric CAD Architecture + Calligraphic/Artisanal Gesture (*shodō*, *ensō*, dry-brush *kasure*, linocut stamps inside CAD frames):**
   - **Explore visual repertoire first:** Before coding cold procedural curves for a new metaphor, explore flat-vector concept boards to lock silhouette and avoid pareidolia (cells, tadpoles, fish).
   - **Isolate high-resolution strokes (`1536–2048 px`):** Render or isolate the calligraphic brushwork in crisp black-on-white at `1536–2048 px` so split brush tips and dry-brush *kasure* voids resolve cleanly.
   - **Controlled `potrace` curve optimization (`-O 0.75..0.85`):** Trace with `potrace -s -O 0.75..0.85` (retaining organic bristle tapers and *kasure* hollows via `fill-rule="evenodd"` without over-smoothing into rubbery tubes or dumping jagged pixel stairs).
   - **Canonical `[-50, +50]` normalization + CAD framing:** Strip `potrace`'s negative-Y flip, center and scale the stroke's bounding box to canonical `[-50, +50]` coordinates (`100`-unit nominal span), and bake or mount it at exact `(cx, cy, diameter, angle_deg)` inside an analytical CAD container (e.g. parametric slate, rim, and chalk tray). Audit with `audit_brand.py --allow-organic-paths` so intentional *kasure* micro-segments report as `[INFO]`.

## 2. Constant Normal Offsets for Inner Rims & Insets

Never create an inner border line or groove (*mimi*) by calling `scale(0.95)` around the center — scaling narrows lobes unevenly and pinches inward notches.

Instead, offset along the inward unit normal at dense samples:

$$\mathbf{P}_{\text{inner}}(t) = \mathbf{P}(t) + d \cdot \hat{\mathbf{n}}_{\text{in}}(t)$$

Fit smooth cubic Beziers through $\mathbf{P}_{\text{inner}}(t)$ to build both the inner groove path and the texture `clipPath` (`d_clip = d_rim + 0.5 * stroke_w + safety_gap`) so engraved lines never touch the rim.

## 3. Single-Path Engravings + Mask Halo (No Round-Cap Blobs)

Drawing overlapping patterns from separate stroked `<path>` elements with `stroke-linecap="round"` and `stroke-opacity < 1` creates bright double-alpha "dots" at every vertex.

Instead:
1. Concatenate all pattern linework into **one single `<path d="..." />`** with `stroke-opacity="1"`, `stroke-linecap="butt"`, `stroke-linejoin="bevel"`.
2. Control the radial fade and soft keep-out halos around hero elements via a `<mask maskUnits="userSpaceOnUse" maskContentUnits="userSpaceOnUse">`:
   - `userSpaceOnUse` `<radialGradient>` fades the pattern cleanly toward the shadow/far edge.
   - Normalized `objectBoundingBox` radial-gradient halos (`transform="translate(cx cy) scale(rx ry)"`) smoothly protect central emblems without hard scissors.

## 4. Layer Stacking Instead of `evenodd` Shared Boundaries

Touching shapes subtracted via `evenodd` along the exact same curve produce pale anti-aliasing hairline seams where the bright background leaks between dark shapes.

Keep overlapping silhouettes solid beneath upper layers, and tuck inner collars/rims with `0.5-0.8 px` intentional overlap behind the top highlight/slit.

## 5. Cross-Scale Continuity (`128 px -> 16 px`) & Margin Locking

When removing fine internal lines/textures below `32 px`:

- **Do NOT over-thicken outer/inner container borders on micro sizes** (`16 px`): widening an inner ring (e.g. from `4.5` to `10.4` on a `256` grid) or dropping an outer rim shifts negative space inside the squircle and makes one margin look squeezed compared to `24/32/64 px`.
- **Compensate texture loss with a subtle low-pass tonal gradient (`sheen`)**: place an atmospheric `<radialGradient>` (`opacity ~0.18-0.24`) under the exact same `clipPath` + `<mask>` as the fine linework. Above `32 px`, fine lines render crisply over the sheen; below `32 px`, sub-pixel lines naturally soften while the tonal gradient retains light direction and character without aliasing or changing outer margins.

## 6. Non-Inverted Dark Mode & Dark-Tab Survival

- **Dark Mode body:** Never blindly invert a moody dark emblem (`#2A2822`) into a glowing bright block in Dark Mode. Keep the hero plate dark — one notch deeper than `--color-sidebar` / `--color-background` (e.g. `#1F1E1A` on `#292824`, or `#0D0E1B` on `#161826`) — and adapt the recessed corners and outer squircle ring (`--color-border-strong`).
- **Dark tab separation:** A dark rounded container (e.g. `#161826` squircle) without an outer ring vanishes completely against dark browser chrome. Give framed marks a crisp `4.5-6%` border stroke (`#8F919F` / `--color-border-strong`) so the squircle silhouette holds against dark tabs.

## 7. True Carved Monochrome (`currentColor`)

A monochrome export (`mark-mono.svg`, `lockup-mono.svg`) should never flatten interior engraved lines into an opaque blob, nor layer `currentColor` at opacity over `currentColor` at `1.0` (invisible):

1. Paint the outer plate with `fill="currentColor"` and `fill-rule="evenodd"` for hard exterior cutouts (center slit, hero cutout, hollow rings).
2. Attach **one** luminance `<mask>` (`#FFFFFF` = keep ink, `#000000` / grayscale gradient = carve translucent/transparent groove) to carve inner rims and faded linework directly out of `currentColor`.
3. Never nest a `<mask>` inside another `<mask>`; replicate clip geometry (`clip-path`) + gradients inside the single `<mask>`.
4. Include zero chromatic hexes anywhere in `*-mono.svg` or `wordmark.svg`.

## 8. Cross-OS Vertical Font Metric Trap (`usWinAscent` vs. `hhea`) & Outlined Lockup Curves

Relying on CSS `display: inline-flex; align-items: center` with live `<text>` or `<span>` webfonts next to a symbol mark fails in two ways:

1. **Descenderless lowercase asymmetry:** Lowercase wordmarks without descenders (`g`, `j`, `p`, `q`, `y`) — such as `"keiko"` — carry tall ascenders (`k`) above the x-height and almost zero ink below the baseline. Because CSS inline boxes reserve empty space for descenders, `align-items: center` (`Y = 0`) floats the visible lettering `4–8 px` too high against the symbol's geometric center.
2. **Cross-OS vertical table divergence (`OS/2.usWinAscent` vs. `hhea.ascent`):** Many Google and editorial fonts ship mismatched vertical metric tables. For example, `Newsreader` (`2000 UPM`) sets `OS/2.usWinAscent = 2326` / `usWinDescent = 624` while `hhea.ascent = 1470` / `descent = -492` (`sTypoAscender = 1560`). Depending on OS rasterizer (macOS CoreText vs. Linux FreeType/Skia) and `line-height`, the baseline inside the CSS box shifts vertically by **`5–10 px`** across platforms.

### Calibrate in the web workbench, bake outlines in `fontTools`

1. **Measure true ink bounds live in HTML workbenches:** In `lockup-workbench-template.html`, measure the rendered word on an offscreen `<canvas>` via `CanvasRenderingContext2D.measureText(word)`:
   - Compare `actualBoundingBoxAscent - actualBoundingBoxDescent` (true glyph ink midpoint) against `fontBoundingBoxAscent - fontBoundingBoxDescent` (CSS inline box baseline offset) to expose instant **CSS Box (`0 px`)**, **Optical Ink**, and **True Ink Center** presets over shared horizontal CAD landmark guides (`outer top`, `inner top`, `center`, `inner floor`, `outer bottom`).
2. **Extract transform-free `<path>` curves directly from `.ttf`/`.otf` via `fontTools`:**
   - Instantiate variable axes (`fontTools.varLib.mutator.instantiateVariableFont` for exact `wght`, `opsz`, `SOFT`, etc.) so static outlines match variable CSS rendering.
   - Advance glyphs using `hmtx` advance widths + `GPOS` PairPos / `kern` kerning adjustments + `tracking_em * upm`.
   - Measure exact glyph ink bounds `(xmin, ymin, xmax, ymax)` with `BoundsPen` and record contours with `SVGPathPen` (flipping font Y-up to SVG Y-down `y_svg = -y_font`).
   - Map the wordmark's true ink center `(ymin + ymax) / 2` (plus any signed-off optical `yOff` from the workbench) directly into target SVG coordinates, baking every vertex into `d="..."` (`2` decimal places, **zero `<g transform>` wrappers**, and **`0.00 px` `viewBox` margin drift** so left/right and top/bottom clear-space margins are exact).
