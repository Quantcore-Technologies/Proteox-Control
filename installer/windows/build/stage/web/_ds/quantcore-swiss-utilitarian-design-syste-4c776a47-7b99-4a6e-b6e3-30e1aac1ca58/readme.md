# Quantcore — Swiss Utilitarian Design System

**Tactical Industrial UI** (a.k.a. Swiss-utilitarian / cyber-utilitarian telemetry bento) for every Quantcore technical application — resonator fitting, sweeps, cryostat / dilution-fridge telemetry, jobs — on web and mobile. Neo-Brutalist structure + cockpit / avionics / Braun-and-Teenage-Engineering instrumentation, flattened to clean vectors. Every card is an **isolated hardware module**. A **Soft layer** (gradient + pastel interactive cards, sentence-case soft buttons, numbered section heads) sits on top for overview pages, inspired by Swiss-utilitarian mobile UI.

Quantcore is a quantum-hardware / measurement-software company: users are experimental physicists and engineers characterising superconducting resonators and qubits (f₀, Qᵢ, Q꜀, T₁, T₂*), running sweeps on a VNA, and watching cryostat stages (50 K → 4 K → still → MXC at ~12 mK).

## Sources
- **Attached codebase `Quantcore tactical industrial UI/`** (local folder, read-only) — this project is a **faithful port** of it: `tokens/`, `components/**` (jsx + d.ts + prompt.md + cards), `guidelines/` cards, `ui_kits/`, `_dev/loader.js`, `_dev/sample-data.js`, `assets/geo/london-central.json`. Its own lineage (recorded in its readme):
  - Claude design project `66b5bcc7-e091-4de5-87cb-3aeb23134af1` — "Quantcore App Design System" (https://claude.ai/design/p/66b5bcc7-e091-4de5-87cb-3aeb23134af1): component inventory, Quantcore palette, wordmark, voice, synthetic data ranges.
  - Bound DS `_ds/quantcore-app-design-system-1f618755…` (Plain + Neo flavours; this system merges them into one).
  - 16 inspiration boards (`uploads/pasted-*.png` in the codebase): tactical HUD, Braun radio tuner, soft bento metrics, editorial story stats, light hardware modules.
  - `https://claude.ai/artifact/4etSSUigb8WFn9yMVzJuCx` ("Technical resonator UI design system") — not readable upstream.
- **Uploads** `uploads/logo-quantcore-black.png`, `uploads/logo-quantcore-white.png` → `assets/` (user-edited versions used).
- Reference screenshots from the codebase: `guidelines/reference/console-v2-overview.jpg`, `guidelines/reference/fridge-review.jpg`.

No shipped product code was provided; UI kits are **showcases** composed from the components, not recreations of a production app. Logo: Quantcore wordmark PNGs only — **no monogram exists; none was invented.**

---

## Content fundamentals
Lab-notebook plain speech: precise, unhedged, short.
- **Numbers are the copy.** Tag → figure → caption: `SPEED` · `6.82` · `km/h`. Figure first, words as caption ("17 out of 20 · resonators converged on the first pass").
- **Person.** Second person for instructions ("Widen the window"). First-person plural only for system commitments. No "I". No exclamation marks. **No emoji.**
- **Casing.** Tags, keys and display headings UPPERCASE; body and captions sentence case; Soft-layer buttons sentence case. **Units keep their case** (mK ≠ MK, GHz, dBm, µs).
- **Length.** Keys 1–3 words · alert titles ≤ 6 words · body ≤ 3 sentences · captions one line.
- **Errors state the fact, then the consequence:** "Fit window is 1.3 linewidths wide. Q꜀ may be biased high by ~2%." Banners likewise: "Still pressure rose 0.4 mbar at 14:03. Sweeps continue; check the pulse tube."
- **Empty states** name what is missing and the one action that fixes it.
- **Fixed status words:** Queued · Running · Converged · Done · Check · Failed · Cancelled. Hardware states: ON / OFF; modes like ECO / NORMAL / TURBO.
- **Symbols:** f₀, Qᵢ, Q꜀, Qₗ, T₁, T₂*, χ²ᵣ, ⟨n⟩, ×10⁶, ±, − (true minus), `·` separators, `–` ranges, thin-space thousands (1 201), `~` in headings (W~270°).
- **Archival lines** carry real run metadata, never lorem: `0000008012 R0F9U2GSES · DCM · 1201 PTS`, `v2.4 · build 8012`, `CHIP-A2 · Fridge B`.

## Visual foundations
- **Canvas.** Night (default): pure black `#000`. Day (`data-theme="light"`): concrete `#DDE5EA`. No background imagery, textures or blur. The only patterned surface is `HazardStripe` (hard 45° stripes). Gradients exist **only** as Soft-layer card tones.
- **Modules (cards).** `Module` = 20px squircle, 20px padding (16 mobile), 3px ink stroke, `4px 4px 0` hard shadow, zero blur. On Night the stroke/shadow dissolve into the black canvas (pure HUD); on Day they read as Braun-style plates. Tones: `card` #11161D, `raised` #232E39 (inactive / OFF), `ink` (black + 1.5px hairline rim), `light` #DDE5EA, `paper` #F2F5F7, `signal` (full accent fill), `alert`, `outline`. A tone re-declares `--m-*` so every child adapts. No coloured left-border cards.
- **Colour.** One **signal** per product via `data-ti-signal`: lime `#C5F843` (default), cyan `#23FDFC`, safety orange `#FA6800`, yellow `#E3C800`. Signal is reserved for active state, live path, critical metric and the fit line. `--m-accent` = signal as fill; `--m-accent-ink` = signal as text/line (auto-darkened on light). Status never swaps: alert `#E51400`, ok `#60A917`, warn `#E3C800`, info `#0050EF`, live `#23FDFC`. Carbon neutrals `#05070A → #F2F5F7`.
- **Hierarchy by colour blocks.** One filled hero (signal module) per region; light modules carry instruments; raised = inactive.
- **Type.** Readouts: Inter Display (Inter opsz) 500, −0.045em, 0.88 leading, tabular — 160 / 96 / 72 / 48 / 32. Display headings: Inter 800 UPPERCASE, −0.035em (56 / 40 / 28 / 20). Tags, eyebrows, captions, barcode lines, card meta: **Instrument Serif** 14px UPPERCASE +0.03em (switch with `data-ti-meta="serif|sans|mono"`). Numbers in tables, axes, chips: Inter 600–700 tabular. **Fira Code** only for LEDReadout, LogPanel, CodeBlock. Body Inter 15/1.5; UI 14; labels 12; ticks 11. Keys Inter 800 UPPERCASE +0.04em. Dimmed leading digits (`094.4`) via `Figure dim`.
- **Spacing.** 4px base: 4 · 8 · 12 · 16 · 20 · 24 · 32 · 48 · 64. Bento gap 12 (16 desktop sparse). Controls 32 / 44 / 56 / 72; touch ≥ 44. Content max 1440 (kits cap main at 1240).
- **Radii.** Only two: 20px (modules, textarea, transport keys) and pill (buttons, toggles, chips, inputs, tab bar). 0 for plots, checkbox latches, hazard edges.
- **Strokes / borders.** 3px containers · 2px inner (inputs, chips, keys on light) · 1.5px hairline rims · 2.5px plot spines · 1px hairline between shell regions.
- **Shadows.** Hard offset only: 4/4/0 modules, 2/2/0 keys. No soft shadows, no inner shadows, no glow (except a pulse ring on live dots). Soft tones drop stroke + shadow.
- **Hover / press.** Press = `translate(2px,2px)` + shadow collapse (80ms). Soft buttons press = scale .97. Hover on rows/menus = raised surface; no opacity fades, no colour lightening. TiltCard (6°) on web hover only.
- **Motion.** `cubic-bezier(.2,0,0,1)`; 80 press · 160 toggle · 240 panel · 360 expand / sheet · 480 flip · 600 needle sweep / odometer roll · 60ms stagger. No bounce. Loops only for live pulse, scan/radar, loaders. `prefers-reduced-motion` → 0.
- **Transparency & blur.** None, except a 60% black scrim behind dialogs/drawers/sheets.
- **Imagery.** None by default — instruments and figures are the imagery. If photography is ever needed: monochrome, high contrast, no grain.
- **Charts (academic / SciencePlots).** Four 2.5px spines, inward major (7px) + minor (4px) ticks on all sides (`tickDir` in / out / inout), mono 11px bold tick labels, **no grid**. Data neutral grey points edged in the module colour, fit = signal 2.5px, benchmarks dashed. Quantized 5-step ramps (signal · heat · diverging); framed stepped colorbars; bordered legend badges. Bento charts (BarChart, Donut) drop the frame.
- **Instruments.** Real cockpit controls flattened to vectors: needle tachometer, arc meter, pressure dial, thermometer, compass, knob, radio tuner, battery cells, VU, ruler, LED — no bevels or highlights.
- **Layout.** Desktop: TopBar + SideNav flat on the canvas, bento main. Under 900px `AppShell` → compact top bar + floating `BottomTabBar`. Detail = `Sheet` (side on web, bottom on mobile).

## Soft layer (interactive cards)
Leans Day theme; Night keeps hard cards.
- **Surfaces.** Gradient tones (radial glow from one corner, `tokens/soft.css`): `ink-orange`, `ink-teal`, `ink-lime`, `paper-orange`, `paper-teal`, `orange-magenta`. Pastel tones: `white`, `lilac`, `butter`, `sky`, `mint`, `sage`, `peach`, `stone`. All are `Module` tones; same 20px radius.
- **Controls.** `SoftButton` by default (no stroke, scale press, sentence case, round arrow action). Hardware keys (`Button`, `HoldButton`) only for critical actions (Run, Halt, Warm up).
- **Sections.** Overview pages: numbered `SectionHeader` (01. + big headline ↘ + 2px rule). Detail pages / sheets: `TabStrip` with sliding indicator.
- **Loading.** `DiamondLoader` (6 variants) and `SectionLoader` (skeleton → content rises in).

## Iconography
- **Lucide** (`lucide-static@0.544.0`, CDN) via the `Icon` component — inline SVG, 2px stroke (2.5 on keys/badges), `currentColor`. This is a substitution: no Quantcore icon set exists. Common glyphs: `activity`, `gauge`, `thermometer`, `snowflake`, `radio-tower`, `cpu`, `play`, `octagon-x`, `layout-grid`, `list-checks`, `chart-scatter`, `bell`, `settings`.
- Sizes 14 dense · 16 default · 18 nav · 20–30 rows/tiles. Always beside a word, except inside `IconButton` / `IconTile` (label required).
- No emoji, no hand-drawn SVG illustrations, no icon font, no PNG icons. Unicode only for arrows in copy (↘ ↱ → ±) and scientific symbols. The wordmark is never an icon.

## Brand assets
- `assets/logo-quantcore-white.png` (on dark) · `assets/logo-quantcore-black.png` (on light) — 4256×636 wordmark with a lime→cyan gradient bar ending in a diamond through the "o". Use via `Wordmark`. No monogram.
- `assets/geo/london-central.json` — street GeoJSON for `CityMap`.

## Fonts
Google Fonts via `@import` in `tokens/fonts.css`: **Inter** (variable, opsz 14–32 → Display cut at large sizes), **Instrument Serif**, **Fira Code**. No licensed binaries were provided, so there are no local `@font-face` files; Inter Display stands in for Monument Grotesk / Inter Display.

---

## Components (`components/`)
Namespace `window.QuantcoreSwissUtilitarianDesignSystem_4c776a` (cards load it via `_dev/loader.js` → `tiLoadDS(root)`, which uses `_ds_bundle.js` or falls back to transpiling the `.jsx`).
- **core/** Icon, Button, IconButton, Wordmark, ThemeToggle · `tones.jsx` helper (tone vars; TAG / UNIT / READOUT / DISPLAY styles)
- **forms/** Field, Input, NumberField, Select, Textarea, Checkbox, Radio, Switch, Slider, RangeSlider, SegmentedControl, SearchBar, SwatchButton
- **display/** Module, Readout, FlipCard, ExpandCard, Badge, Chip, Tag, StatusDot, StatusChip, Kbd, Quantity, Table, ParamTable, KeyValue, ProgressBar, Divider, EmptyState, DotMatrix, IndexList, DataMatrix, MetaChip, BracketLabel, Legend, Note
- **metrics/** Figure, Delta, Stat, StatRow, StatGroup, StatStack, ListRow, RankedList, DateTile, DateStrip, StatusPill, CalloutCard, TaskCard
- **instruments/** Speedometer, ArcGauge, PressureGauge, Thermometer, Compass, Knob, Tuner, StageStack, BatteryMeter, VUMeter, Ruler, LEDReadout, Waveform, RingProgress, CircularSlider, WatchDial, TacticalClockDial, TimerDial, MiniDial, LoaderDial, SpinnerDial, SegmentLoader · `dial.jsx` helper
- **dials/** Dial, CometDial, ChronoDial, DigitalClockDial, ProgressClockDial, PressureDial, DualDial, PolarDial, TrendDial · loaders PulseRings, OrbitLoader, HelixLoader, BlochLoader, VectorLoader, Loader, DiamondLoader
- **charts/** LinePlot, Histogram, BarChart, Heatmap, IQPlot, BoxPlot, Donut, Sparkline, SparkBars, Colorbar, Ridgeline · `plot.jsx` (scales, ticks, `Axes` SciencePlots frame) — dependency-free
- **viz/** FieldMap, Pie, Histogram3D, BlochSphere, Map, CityMap, Tree, ForceGraph, RadialBars, Candlestick, PolarClock · `vizutil.jsx`
- **surfaces/** ActionPill, IconTile, PillTabs, Toolbar, Avatar, AvatarGroup, Menu, Drawer, Accordion, Banner, FileDrop, CodeBlock, Timeline, CommandPalette
- **feedback/** Alert, Toast, ToastStack, Dialog, Tooltip, Skeleton, Spinner, JobStatus
- **navigation/** TopBar, SideNav, Tabs, Breadcrumb, Pagination, BottomTabBar, Stepper
- **archival/** Barcode, TicketCard, HazardStripe, LogPanel, Stamp
- **soft/** SoftButton, StepPill, SectionHeader, TabStrip, SpecSheet, SectionLoader, AppShell
- **motion/** CountUp, Odometer, Stagger, TiltCard, HoldButton, Sheet, CollapsingHeader
- **cards/** TileCard, FeatureCard, CardStack, SwipeCards, CountdownTile, BentoGrid, InboxTile, PlanTabs, WaveBanner, StatPairs, WireGlobe, DayBars

**Intentional additions (from upstream):** `Compass` (heading disc from reference boards), `Readout` (hero telemetry module). **Port change:** `instruments/dial.jsx` exports `useDialWidth` (was `useWidth`, collided with `charts/plot.jsx`); instrument files import it `as useWidth`.

## UI kits (`ui_kits/`) — showcases, not product layouts
- `telemetry-console/` — desktop console: Overview bento, Fit workspace, Jobs queue, Analysis, Instruments; signal swatches, theme toggle (screens: `V1Overview.jsx`, `V1FitScreen.jsx`, `V1JobsScreen.jsx`, `V1AnalysisScreen.jsx`, `V1InstrumentsScreen.jsx`).
- `telemetry-console-v2/` — same console blended with the Soft card system: numbered section heads, editorial tiles, card stack, countdown, detail Sheet, staggered entrance.
- `fridge-dashboard/` — Soft-layer app in a 1240 web frame + 390 phone: Overview, Fridges, Profiles + detail Sheet.
- `fridge-control/` — dilution-fridge control panel.
- `field-mobile/` — four 390px phones: telemetry stack, story stat, editorial stat stack, frequency tuner.

## Index
- `styles.css` — entry (`@import`s only) → `tokens/` fonts, colors, typography, spacing, shape, motion, theme, soft, base
- `thumbnail.html` — homepage tile
- `assets/` — wordmark PNGs, `geo/`
- `guidelines/` — 18 foundation cards (Brand ×2, Colors ×7, Type ×4, Spacing/Shape/Motion ×5) + `reference/` screenshots
- `components/` — 15 groups, one `*.card.html` each
- `ui_kits/` — 5 kits
- `_dev/loader.js`, `_dev/sample-data.js` — namespace loader + synthetic data (f₀ 5.9–7.1 GHz, Qᵢ ≈ 1 ×10⁶, Q꜀ ≈ 1.1 ×10⁵, T₁ 38 µs)
- `SKILL.md` — Agent Skill entry

## Caveats
- Fonts are Google Fonts (no local files); supply licensed Monument Grotesk / Inter Display files to pin.
- Lucide icons and world-atlas land data (jsDelivr) are CDN substitutions.
- No production codebase was provided; kits are compositions, not recreations.
