---
name: AAKAVI Spinning Mills ERP
description: Cone Tips. Every module, unit, status and chart series carries its own bright cone-tip colour on a clean white floor.
colors:
  primary: "#127fa6"
  primary-hover: "#0e6c8e"
  primary-active: "#0a5873"
  link: "#0f6f93"
  cone-blue: "#1890b8"
  cone-green: "#22a06b"
  cone-orange: "#f08a24"
  cone-pink: "#e4407b"
  cone-violet: "#6c5ce7"
  cone-amber: "#e3a008"
  cone-indigo: "#3a5bd9"
  cone-cyan: "#0ea5c6"
  cone-teal: "#13a89e"
  cone-coral: "#ef6a4c"
  cone-slate: "#64748b"
  floor: "#f8fafc"
  surface: "#ffffff"
  surface-sunk: "#f6f9fb"
  hover-wash: "#f2f8fb"
  rule: "#e3e9ef"
  rule-soft: "#eef2f6"
  rule-strong: "#cfd8e1"
  ink: "#14202b"
  ink-soft: "#2a3b4e"
  muted: "#5c6b7a"
  ok: "#1b8a5a"
  ok-bg: "#e5f5ed"
  bad: "#c42b5f"
  bad-bg: "#fde9f0"
  warn: "#8a5f00"
  warn-bg: "#fdf3d8"
  info-bg: "#e4f3f9"
  dark-floor: "#0a2638"
  dark-surface: "#0f3349"
  dark-surface-sunk: "#133c55"
  dark-hover-wash: "#174763"
  dark-rule: "#1f4c66"
  dark-rule-soft: "#1a425a"
  dark-rule-strong: "#2b5f7d"
  dark-ink: "#eef6fb"
  dark-ink-soft: "#d2e4ef"
  dark-muted: "#a9c6d8"
  dark-link: "#7fd3f2"
  dark-primary: "#127fa6"
  dark-primary-hover: "#0e6c8e"
typography:
  headline:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.015em"
  figure:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "1.55rem"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: "-0.01em"
    fontFeature: "tnum"
  title:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "0.95rem"
    fontWeight: 800
  body:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "0.9rem"
    fontWeight: 400
    lineHeight: 1.45
  table:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "0.84rem"
    fontWeight: 400
  label:
    fontFamily: "Archivo, system-ui, Segoe UI, sans-serif"
    fontSize: "0.7rem"
    fontWeight: 700
    letterSpacing: "0.07em"
rounded:
  none: "0px"
  xs: "6px"
  sm: "8px"
  nav: "10px"
  md: "12px"
  lg: "16px"
  full: "50%"
spacing:
  page-x: "30px"
  page-x-mobile: "14px"
  page-top: "24px"
  panel-x: "1.1rem"
  panel-y: "1rem"
  cell-y: "0.7rem"
  cell-x: "0.6rem"
  grid-gap: "1rem"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.surface}"
    rounded: "{rounded.sm}"
    padding: "0.45rem 0.9rem"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0.45rem 0.9rem"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "40px"
  nav-item:
    textColor: "{colors.ink-soft}"
    rounded: "{rounded.nav}"
    padding: "0.55rem 0.7rem"
    height: "40px"
  kpi-tile:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "16px 18px"
  panel:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
  table-header:
    backgroundColor: "{colors.surface-sunk}"
    textColor: "{colors.muted}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
  cone-tip:
    backgroundColor: "{colors.cone-blue}"
    rounded: "{rounded.full}"
    size: "10px"
  login-card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.lg}"
    padding: "32px 30px 28px"
    width: "400px"
---

# Design System: AAKAVI Spinning Mills ERP

## Overview

**Creative North Star: "Cone Tips"**

The ERP is colour-coded the way finished yarn cones sit on a rack: every module, unit, status and chart series carries its own bright cone-tip colour, set on a clean near-white floor. Colour is the wayfinding. A supervisor finds Production by its blue tip, Accounts by its green, and reads a row's state from a tip plus a word. The system refuses the grey SaaS admin with one blue accent.

The working surfaces are dense and square: filter panels, table panels and report cards are cut square with 1px rules, because they hold up to a dozen columns of numbers and must print cleanly. The things a hand reaches for (KPI tiles, nav items, buttons, inputs) are lightly rounded. Type is a single family, Archivo, carrying everything from the 800-weight page title down to the uppercase column label; figures are bold and tabular so amounts line up.

Light mode is the default. Dark mode is a deep logo-blue (ocean) variant, not near-black, and exists only when a user picks it from the top-bar toggle; the choice is saved in localStorage under `erp-theme`, and printing always switches back to light.

**Key Characteristics:**
- Near-white floor (#f8fafc) with white surfaces; dark mode is an opt-in deep logo-blue ocean.
- Eleven cone-tip colours, each a role marker, never a decoration.
- Round haloed dots are the signature mark: nav, status, dashboard rows, report groups, login.
- Square panels and tables; lightly rounded tiles, nav, buttons and inputs.
- One family, Archivo, with bold tabular figures.

## Colors

A bright multi-hue cone set over cool, near-white neutrals, with logo blue as the single action colour.

### Primary
- **Mill Blue** (primary): every primary action (New, Sign in, Save), the avatar chip, checked checkboxes and the active pagination page. Darkens to the hover and active steps; white text on it holds AA.
- **Ledger Link Blue** (link): links, document numbers in the first table column, ghost-button text and the info alert.

### Secondary: the cone-tip set
- **Cone Blue** (cone-blue): the logo blue; default tip, Production, Dashboard, focus outline, chart line and area.
- **Cone Green** (cone-green): Accounts; Paid; Excel export icon.
- **Cone Orange** (cone-orange): Inventory; serious severity; print icon.
- **Cone Pink** (cone-pink): Conversion units, HR; Unpaid and critical; PDF export icon.
- **Cone Violet** (cone-violet): Doubling job-work, Masters.
- **Cone Amber** (cone-amber): Purchase; Cheque and warning; party-stock rows.
- **Cone Indigo** (cone-indigo): Sales.
- **Cone Cyan** (cone-cyan): Transfers; Approved (info) status.
- **Cone Teal** (cone-teal): Quality.
- **Cone Coral** (cone-coral): Maintenance; the Alerts nav item.
- **Cone Slate** (cone-slate): Administration; Draft and other neutral states.

Module colours are assigned server-side by the `group_color` filter (a fixed module-to-cone map); unmapped modules fall back to cone blue. Repeating lists (KPI tiles, dashboard rows, report groups, chart bars, the login cone row) cycle blue, green, pink, orange, violet, cyan (then amber, indigo for dashboard rows) by position.

### Neutral
- **Mill Floor** (floor): page background, top bar wash, login backdrop.
- **Card White** (surface): sidebar, panels, tiles, inputs, dropdowns.
- **Header Sunk** (surface-sunk): table header row and totals rows.
- **Hover Wash** (hover-wash): row, list and dropdown hover.
- **Rule / Soft Rule / Strong Rule** (rule, rule-soft, rule-strong): panel borders; row dividers inside tables; input and secondary-button strokes, total-row and group separators.
- **Ink / Soft Ink / Muted** (ink, ink-soft, muted): body text; nav text; labels, sublines, axis text.
- **Semantic pairs** (ok/ok-bg, bad/bad-bg, warn/warn-bg, info-bg): alert banners and negative numbers (bad) only.

### Dark mode: Deep Logo-Blue (ocean)
Dark mode is not near-black. Every neutral role is remapped into the logo's blue family, so the whole screen reads as deep ocean water rather than charcoal:
- **Ocean Floor** (dark-floor): page background. **Ocean Card** (dark-surface): sidebar, panels, tiles, inputs. **Ocean Header** (dark-surface-sunk): table head and totals. **Ocean Hover** (dark-hover-wash): row and menu hover.
- **Ocean Rules** (dark-rule, dark-rule-soft, dark-rule-strong): the same three-weight rule system in lifted blues.
- **Foam Ink / Soft Foam / Mist** (dark-ink, dark-ink-soft, dark-muted): pale blue-white text roles.
- **Sky Link** (dark-link): links and document numbers.
- **Logo Blue Action** (dark-primary, hovering to dark-primary-hover): the primary button switches to the logo blue itself.

Each cone colour also brightens one step in dark mode (for example cone blue to #3db1dc) so tips keep their contrast on the ocean.

### Named Rules
**The One Tip Per Thing Rule.** A module, unit, status or series owns exactly one cone colour, and that colour follows it everywhere it appears: nav dot, active tint, sub-menu rail, KPI icon, status dot.

**The Blue Acts Rule.** Mill Blue fills the everyday action. Only the semantic ok green (#1b8a5a) and bad pink (#c42b5f) fill a button besides it, for confirm and destroy. Cone colours mark and tint; they never fill a button.

## Typography

**Display Font:** Archivo (with system-ui, Segoe UI, sans-serif)
**Body Font:** Archivo
**Label Font:** Archivo, uppercase and tracked

**Character:** One sturdy grotesque does all the work; hierarchy comes from weight (400 to 800) and case, not from a second family.

### Hierarchy
- **Headline** (800, 1.75rem, 1.15, -0.015em): page title in the page head; drops to 1.4rem under 768px.
- **Figure** (800, 1.55rem, tabular): KPI tile values. Hero tiles go to 2.4rem.
- **Title** (800, 0.95rem): panel and card headers, with a muted 600-weight qualifier after a middle dot.
- **Body** (400, 0.9rem, 1.45): base text. Page sublines 14px muted.
- **Table** (0.84rem): table cells; numeric cells right-aligned, 700, tabular, no wrap.
- **Label** (700, 0.7rem, 0.07em, uppercase): table column heads, form labels, detail-grid keys. Sidebar section label and brand sub-line use 10px, 0.14em.

### Named Rules
**The Tabular Figures Rule.** Every amount, kg and count is set with tabular numerals and right-aligned so columns read down.

## Layout

A fixed 244px white sidebar (sticky, full height) sits left of the content column on screens from 992px; below that it becomes a 280px off-canvas drawer opened from the top bar. The top bar is sticky, a translucent floor wash with blur and a bottom rule, holding the date (desktop), theme toggle, alert bell and user menu.

Main content is capped at 1560px and centred, padded 24px 30px 48px (16px 14px 40px under 992px). Each page opens with a page head: title and subline left, actions (New, export group) right, wrapping on narrow screens. Grids use Bootstrap rows with 1rem gutters; the dashboard puts five KPI tiles in one row at xl, two per row at sm, stacked on phones, with an 8/4 chart and list split below.

A filter form and the table under it read as one square panel: the table panel drops its top border to join the filter row. Inside `.table-responsive`, body cells never wrap; wide tables scroll sideways instead of stacking dates and names. Cells holding form inputs are the exception and may wrap. Table heads stick to the top of a scrolling table.

## Elevation & Depth

Mostly flat with rules. Panels and tables carry no shadow at all; separation is 1px rules and the sunk header tone. Lift is reserved for things that float or invite a tap.

### Shadow Vocabulary
- **Tile lift** (`0 1px 2px rgba(20,32,43,.04), 0 6px 18px -12px rgba(20,32,43,.18)`): KPI tiles only; hover adds a 1px rise and a cone-tinted border.
- **Menu float** (`0 14px 34px -16px rgba(20,32,43,.35)`): dropdowns and the alert menu.
- **Dialog** (`0 24px 60px -20px rgba(20,32,43,.45)`): modals; the login card uses a softer -30px spread variant.

### Named Rules
**The Flat Ledger Rule.** Anything that holds rows of data is flat and square. Shadows belong to tiles, menus and dialogs.

## Shapes

Two shape families, split by job. Data containers are square (0 radius): cards, card headers, filter panels, table panels, list groups inside cards, status badges inside tables. Interactive and summary surfaces are lightly rounded: buttons and inputs 8px, nav items and top-bar buttons 10px, KPI tiles, modals and dropdown panels 10-12px, the login card 16px. Small chips inside menus and chart tooltips take 6px.

The only fully round marks are cone tips: 10px dots with a 3px outline halo at 20% of their own colour, and the 36px KPI icon disc with a 5px halo at 16%.

## Components

### Buttons
Compact and confident.
- **Shape:** gently rounded (8px); button groups square their inner joins.
- **Primary:** Mill Blue fill, white 700-weight text, 0.45rem by 0.9rem, 0.875rem type.
- **Hover / Focus:** darkens one step in light mode, lightens one step in dark mode; keyboard focus shows a 2px cone-blue outline offset 2px.
- **Secondary / Outline:** white fill, strong-rule stroke, ink text; hover turns the stroke cone blue and the text link blue. Outline success and danger fill green or pink only on hover.
- **Export group:** Excel, PDF, CSV and print joined in one group, each icon tinted green, pink, ink and orange.
- **In tables:** small and quiet (0.78rem, 600); row action icons are 32 by 30px squares.

### Cards / Containers
- **Corner Style:** square (0).
- **Background:** Card White, header same white with a bottom rule.
- **Shadow Strategy:** none (The Flat Ledger Rule).
- **Border:** 1px rule.
- **Internal Padding:** 0.85rem by 1.1rem header, 1rem by 1.1rem body.

### Inputs / Fields
- **Style:** white fill, strong-rule stroke, 8px radius, 40px minimum height (36px small, 46px on login).
- **Focus:** stroke turns cone blue with a 3px soft blue ring.
- **Labels:** uppercase tracked label above the field, muted.
- **Error:** list in bad pink, 0.78rem, 600.

### Navigation
- **Items:** 40px rows, 600 weight, 10px radius, each led by its cone tip.
- **Hover:** a 9% wash of the item's own cone colour.
- **Active / open group:** a 13% wash of its colour with text mixed 62% toward that colour; the open group's sub-items hang off a 1px rail in the same colour at 35%.
- **Sub-items:** 34px, 500 weight; active sub-item turns 700 with the same tint. Sub-headings are small uppercase muted labels.
- **Mobile:** off-canvas drawer, same styling.

### Data Tables
- **Shape:** square, inside a square panel.
- **Header:** sunk tone, muted uppercase label type, sticky.
- **Rows:** soft-rule dividers, hover wash, 0.7rem by 0.6rem cells, no wrapping inside a responsive wrapper.
- **First column:** document number as a bold link-blue link.
- **Numbers:** right-aligned, bold, tabular. Totals row sunk and 800 weight over a strong rule.

### Status (signature)
Status is a cone dot plus a word, never colour alone. In tables every status badge and every payment status renders as a 10px haloed dot followed by the label in ink (600, 0.84rem), with no pill fill: Posted and Paid green, Unpaid and critical pink, Cheque and warning amber, Approved cyan, Draft slate, Cancelled soft ink, serious orange.

### KPI Tiles
Rounded 12px white tiles with the tile lift shadow. Each opens with a 36px cone-coloured icon disc (white glyph, haloed), then a muted label, an 800-weight tabular figure and a muted subline. Tiles are links; hover rises 1px and tints the border toward the tile's colour.

### Dashboard Rows
Flat list rows in a square panel: cone dot, label (with optional muted second line), bold right-aligned figure, soft-rule dividers.

### Dashboard: Mill at a glance
Follows the sample the user supplied on 28-12-2026, and is the one page with its own look: a violet-to-blue gradient banner (title, downloads, periods and dates), filled alert cards, KPI tiles with a 4px top band, a tint of their colour, a square icon and a small graph, and 4px corners. Its colours are the `--g-*` tokens (blue, indigo, violet, amber, red, teal), with IBM Plex Mono for small secondary figures. Styles are scoped by `.glance*`, so pages that share `.kpi` and `.dash-head` keep the standard look. Every small graph shows real entries; a day without an entry is left out of the production graph, never drawn as zero.

### Login
A 400px white card, 16px radius, centred on the floor: logo, a row of seven cone tips, Sign in title, two fields and a full-width primary button.

## Do's and Don'ts

### Do:
- **Do** give every new module, unit, status or chart series one cone colour and use it for its dot, tint and rail.
- **Do** show status as a 10px haloed cone dot followed by its word.
- **Do** keep panels, filter rows and tables square (0 radius) with 1px rules, and join a filter row to its table.
- **Do** keep table body cells on one line inside a responsive wrapper and let the table scroll sideways.
- **Do** set every amount and count in bold tabular figures, right-aligned.
- **Do** design light first on the #f8fafc floor; check dark mode as the opt-in deep logo-blue ocean, and keep print light.

### Don't:
- **Don't** round a table, table panel or filter panel.
- **Don't** show a status as colour alone, or as a filled coloured pill inside a table.
- **Don't** fill a button with a cone colour; actions are Mill Blue, confirm and destroy use the ok and bad tones.
- **Don't** default to dark mode or follow the operating system's scheme; dark appears only by the user's toggle.
- **Don't** take dark mode to near-black or neutral grey; its neutrals stay in the logo-blue ocean family.
- **Don't** put shadows on panels or tables.
