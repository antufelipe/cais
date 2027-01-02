---
name: Cais
description: Onde seus agentes de IA atracam. A departures board for parallel AI coding agents.
colors:
  bg: "#0a0c10"
  sup-1: "#12161c"
  sup-2: "#161b22"
  sup-3: "#1c222b"
  sup-4: "#252c37"
  borda: "#262d38"
  borda-forte: "#353e4c"
  borda-controle: "#5f6a7a"
  texto: "#eef1f5"
  texto-2: "#a9b2bf"
  texto-3: "#8a94a3"
  alerta: "#ffb020"
  sobre-alerta: "#0a0c10"
  ok: "#3ec27a"
  perigo: "#ef5b5b"
  perigo-forte: "#e5484d"
  estado-ativo: "#6aa8ff"
  acento: "#6aa8ff"
  foco: "#dfe5ee"
  projeto-teal: "#5ee0c0"
  projeto-violeta: "#cf86ff"
  projeto-rosa: "#f37ab0"
  projeto-lima: "#a6d644"
  projeto-ciano: "#40c4e8"
  projeto-indigo: "#7c6cf0"
  projeto-terroso: "#b08a6c"
  projeto-oliva: "#a3ad52"
  projeto-magenta: "#e85fc8"
  projeto-areia: "#dcc6a0"
  bg-claro: "#f3f4f6"
  sup-1-claro: "#eaecf0"
  sup-2-claro: "#ffffff"
  borda-claro: "#d3d8df"
  texto-claro: "#12161c"
  texto-3-claro: "#56606d"
  alerta-claro: "#e09a00"
  alerta-texto-claro: "#8a5600"
  ok-claro: "#17794a"
  perigo-claro: "#c42b2b"
  estado-ativo-claro: "#2058c9"
  foco-claro: "#12161c"
  tunel: "#c6a6f5"
  tunel-claro: "#6a3fb4"
typography:
  headline:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.45
  body-reading:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.3
  meta:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 400
    lineHeight: 1.3
  field-label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: "0.05em"
  code-cell:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "0.03em"
  data-mono:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.2
    fontFeature: "tnum"
rounded:
  cell: "2px"
  xs: "4px"
  md: "6px"
  switch: "999px"
spacing:
  e-1: "4px"
  e-2: "8px"
  e-3: "12px"
  e-4: "16px"
  e-5: "20px"
  e-6: "24px"
  e-8: "32px"
  e-10: "40px"
  e-12: "48px"
components:
  button-primary:
    backgroundColor: "{colors.texto}"
    textColor: "{colors.bg}"
    rounded: "{rounded.xs}"
    height: "32px"
    padding: "0 12px"
  button-primary-hover:
    backgroundColor: "#ffffff"
  button-secondary:
    backgroundColor: "{colors.sup-2}"
    textColor: "{colors.texto}"
    rounded: "{rounded.xs}"
    height: "32px"
    padding: "0 12px"
  button-secondary-hover:
    backgroundColor: "{colors.sup-3}"
  button-icon:
    backgroundColor: "transparent"
    textColor: "{colors.texto-2}"
    rounded: "{rounded.xs}"
    size: "32px"
  button-icon-hover:
    backgroundColor: "{colors.sup-3}"
    textColor: "{colors.texto}"
  input:
    backgroundColor: "{colors.bg}"
    textColor: "{colors.texto}"
    rounded: "{rounded.xs}"
    height: "36px"
    padding: "0 12px"
  group-chip:
    backgroundColor: "transparent"
    textColor: "{colors.texto-2}"
    rounded: "6px 6px 0 0"
    height: "34px"
    padding: "8px 4px 8px 10px"
  group-chip-active:
    textColor: "{colors.texto}"
  new-tab-button:
    backgroundColor: "transparent"
    textColor: "{colors.texto-2}"
    rounded: "{rounded.xs}"
    size: "26px"
  code-cell:
    backgroundColor: "{colors.sup-4}"
    textColor: "{colors.texto-2}"
    typography: "{typography.code-cell}"
    rounded: "{rounded.cell}"
    width: "78px"
    height: "20px"
    padding: "0 6px"
  code-cell-lit:
    backgroundColor: "{colors.alerta}"
    textColor: "{colors.sobre-alerta}"
  departure-row:
    backgroundColor: "transparent"
    textColor: "{colors.texto}"
    height: "42px"
    padding: "5px 12px 5px 14px"
  departure-row-current:
    backgroundColor: "{colors.sup-2}"
  departure-row-lit:
    backgroundColor: "rgba(255, 176, 32, 0.12)"
  boarding-pass:
    backgroundColor: "{colors.sup-1}"
    textColor: "{colors.texto-2}"
    height: "40px"
  tab-active:
    backgroundColor: "{colors.sup-1}"
    textColor: "{colors.texto}"
    rounded: "6px 6px 0 0"
    height: "35px"
  palette-trigger:
    backgroundColor: "{colors.bg}"
    textColor: "{colors.texto-3}"
    rounded: "{rounded.xs}"
    height: "28px"
    width: "210px"
  folder-badge:
    backgroundColor: "transparent"
    textColor: "{colors.texto}"
    rounded: "{rounded.xs}"
    height: "22px"
    padding: "0 8px 0 7px"
  subagent-chip:
    backgroundColor: "transparent"
    textColor: "{colors.texto}"
    rounded: "{rounded.xs}"
    padding: "3px 6px 3px 4px"
  tunnel-badge:
    textColor: "{colors.texto}"
    rounded: "{rounded.xs}"
    height: "20px"
    padding: "0 5px 0 4px"
  tunnel-counter:
    textColor: "{colors.tunel}"
    rounded: "{rounded.xs}"
    height: "18px"
    padding: "0 5px 0 4px"
  tunnel-popover:
    backgroundColor: "{colors.sup-3}"
    textColor: "{colors.texto}"
    rounded: "{rounded.md}"
    width: "360px"
  dialog:
    backgroundColor: "{colors.sup-3}"
    textColor: "{colors.texto}"
    rounded: "{rounded.md}"
    width: "520px"
---

# Design System: Cais

## Overview

**Creative North Star: "The Departures Board"**

Cais reads like a gate board and a boarding pass, not a file tree. Every agent session from every project is one row on the Partidas board, ranked by urgency; when a row changes state it moves in place, keeping its identity. Only a row that needs the developer lights up, and it stays lit while it needs them. The terminal is the work, so the chrome is a thin printed frame around it: high-contrast neutral panels, hairline rules dividing segments, fixed mono columns for codes and figures, and one alert color.

The world is dark-first, made for a dim room and hours of use, with a light variant kept as a secondary theme. The terminal follows its own theme setting and stays dark in the light app theme by default. Density is high and calm: 13px UI text, 42px board rows, 32px controls, a type scale that stops at 20px. Depth is printed, not lifted. Surfaces are flat, overlays carry a short shadow, and nothing blurs.

The signature device is the lit state. Amber in reverse video (dark text on an amber cell) marks the one thing that needs the developer (AGUARDA, ERRO), and it stays lit while that state lasts, even after a visit. A finished turn not yet seen (PRONTO) is green, outlined, never amber. Everything else is ink on panel with small coded marks.

**Key Characteristics:**
- Ranked departures board as the primary navigation; live rerank with preserved row identity.
- Status codes (AGUARDA, ERRO, PRONTO, ATIVO, SUBAG, LIVRE, ABERTA, FIM) set in mono inside fixed-width cells, from one state table shared by every surface.
- Four attention levels: 1 needs you (AGUARDA, ERRO), 2 news (PRONTO), 3 in progress (ATIVO, SUBAG), 4 at rest (LIVRE, ABERTA, FIM).
- One alert color, amber, reserved for "needs you".
- Every state carries a shape; color only reinforces it.
- Boarding-pass header above each terminal: stacked field labels over values, perforation before the actions stub.
- Neutral chrome: agent vendors never color the frame.

## Colors

A near-black neutral board in cool blue-grey steps, ink-white text, and four small signal hues, of which only amber is allowed to shout.

### Primary
- **Gate Amber** (`alerta`): the only alert. Fills the lit code cell in reverse video, tints a lit board row and the lit pass status segment (at 12% alpha), colors the "aguardando" count in the brand line and the label of a tab that needs you. In the light theme it splits into `alerta-claro` for fills and `alerta-texto-claro` for text, which keeps amber text legible on pale panels.
- **Reverse Ink** (`sobre-alerta`): dark text and mark color on an amber cell.

### Secondary
- **Signal Green** (`ok`): PRONTO (finished, not yet seen: green code, check mark and a 1px green outline on the cell; the row title goes 600), the PRONTO count in the brand line and the group chip's check, new-file marks, diff additions.
- **Signal Red** (`perigo`): ERRO, destructive menu items, invalid fields. **Deep Red** (`perigo-forte`) fills the destructive button.
- **Working Blue** (`estado-ativo`): ATIVO and SUBAG (level 3, work in progress) only: their code text, the spinning arc and the two alternating squares.
- **Accent** (`acento`): selection tint, links and PR marks, informational banners, drop targets ("solte aqui"), the switch's on state. Same hue as Working Blue today, but a separate token with a separate job.
- **Focus Ink** (`foco`, `foco-claro`): the focus ring, input focus border with a 3px `foco-halo`, the caret, and the 2px frame of the focused grid pane. It is ink, not blue, so focus never reads as ATIVO or as a Project color.

### Project colors
Each Projeto has a color from a server palette of ten (`projeto-teal` … `projeto-areia`, each with a darker light-theme twin), picked in the Projeto dialog or assigned by id. The palette keeps clear of amber, the state colors, the accent blue and the agent colors (ΔE76 ≥ 20 dark, ≥ 15 light). A Project color is only ever a **border or a mark**: the 2px top rule of a tab or group chip, the 1px frame (2px on top) of a grid pane, the 8px square beside the project name on a Partidas row, and the avatar in the Projetos list. It never fills a surface and never carries state.

### Tunnel colors
The tunnel between tabs has its own hue, **Tunnel Lavender** (`tunel` #c6a6f5 dark, `tunel-claro` #6a3fb4 light, with a 13% / 9% soft fill and a 50% / 45% border), so amber stays "needs you" only. Each channel also gets a color from an eight-color channel palette (lavanda, uva, orquídea, rosa antigo, gelo, pervinca, ardósia, malva; each with a light-theme twin, defined in `co/tunel.py` and kept ΔE ≥ 17 dark / ≥ 15 light from amber, the state colors, the agent colors and the Project palette). A channel color, like a Project color, is only a mark, a border or a line: the 6px square on the channel badge, the badge border, the cable on the line overlay and the drawer's 10px mark. Text on tunnel surfaces stays ink.

### Neutral
- **Ground** (`bg`): app ground, tab bar, input wells, terminal ground in the dark theme.
- **Panel** (`sup-1`): rail, active tab, boarding pass, drawers, table surface, dialog footers.
- **Row** (`sup-2`): current board row, secondary buttons, the pass's actions stub.
- **Raised** (`sup-3`): hover on any row or control; dialogs, menus and toasts (the elevated surface).
- **Pressed** (`sup-4`): pressed and selected state; the resting fill of a code cell.
- **Hairline** (`borda`): every 1px rule between rows, segments, panes and sections.
- **Strong Rule** (`borda-forte`): button borders, overlay borders, dashed perforation and drop zones.
- **Control Edge** (`borda-controle`): input, select and switch outlines (at least 3:1 against the ground).
- **Ink** (`texto`), **Ink 2** (`texto-2`), **Ink 3** (`texto-3`): primary text; secondary text and resting icons; metadata, timestamps and field labels (at least 4.5:1 on panel and raised).

The light theme maps the same roles onto pale panels (`bg-claro`, `sup-1-claro`, `sup-2-claro`, `borda-claro`, `texto-claro`, `texto-3-claro`) and darker signals (`ok-claro`, `perigo-claro`, `estado-ativo-claro`, `foco-claro`). The full light set lives in `static/app.css` under `[data-tema="claro"]`.

### Named Rules
**The One Lamp Rule.** Amber means "needs you" and nothing else (AGUARDA, ERRO: level 1). A state change alone never lights anything. If a surface is amber, the developer has something to do there.

**The Stays-Lit Rule.** Level 1 (AGUARDA, ERRO) stays lit while the state lasts; visiting the tab does not put it out (ERRO can be dismissed by hand with "Dispensar"). PRONTO stays marked in green until the tab is seen. Nothing goes out on a timer and nothing blinks.

**The Asked-You Rule.** A turn that ended with a question keeps its own code (PRONTO or LIVRE) and never lights amber: the agent is not blocked. The row says "perguntou" in plain text next to the project, and the question itself goes under "Esperando você" in Início and Torre, with a reply field, until it is answered, dismissed or a day old.

**Motion.** Movement answers "what just changed?" and stops; nothing moves to decorate. Plain CSS and Web Animations, no library. Tokens: `--rapido` 120ms (hover, press), `--medio` 180ms (menus, dialogs, toasts), `--lento` 240ms with `--curva-suave` `cubic-bezier(.22, 1, .36, 1)` (things that arrive or change place). Helpers in app.js: `chegar` (fade from 6 to 16px), `deslizar` (rows glide from where they were), `realcarMudanca` (the state cell swaps in 180ms and the row gets one neutral 900ms highlight, never amber; when several rows change together there is no highlight, they are only opaque while they glide). This highlight is the one deliberate exception to "a state change alone never lights anything": it says where the row went, in ink, and leaves nothing lit. Used in: Partidas, the Tower's rows and cards, a row changing section in Início, Início to Project and back (10px, opposite directions), the Bordo's content (16px from its own side), the content of the Tower and OpenBot rooms (8px up over an opaque ground, so two texts never mix), live chat messages (8px up, only when the list is at the end), pressed buttons (scale .97). Never: the terminal, typing, Ctrl+K, clocks and counters, first paint (no cascades), exits (they are instant), the terminal's width (it changes once, in the same frame as the panel). Under reduced motion none of it runs.

**The Motion Means Work Rule.** Only level 3 moves continuously: the ATIVO arc spins (1s) and the SUBAG squares alternate (1.6s). Attention is never asked for with motion. Under reduced motion ATIVO becomes a solid blue disc and SUBAG keeps its two still squares.

**The Three Kinds of Mark Rule.** An amber-filled cell means needs you; a cell with a solid green outline means news; plain text on the cell fill is everything else (FIM stays hollow).

**The Neutral Chrome Rule.** Agent glyphs are monochrome (`texto-3`) on the board, tabs, pass, history table and palette. Vendor color appears only where an agent is being chosen: the Nova conversa glyph and the agent menu.

**The Project Border Rule.** Three channels, never mixed: state lives in the code cell and its shape, the agent in the monochrome glyph, the Projeto in a border. A Project color may draw a rule, a frame or an 8px mark; it may not fill a tab, a row or a cell. (This is an explicit user decision that overrides the generic "no colored side borders" craft rule for this one channel.)

**The Neutral Warning Rule.** Ordinary warning toasts (`aviso`) use an ink triangle. Only the "precisa de você" toast (`precisa`) is amber: amber icon and a 2px amber inset rule on its leading edge. The Tópico color stored as `ambar` now renders olive (`--g-oliva`).

## Typography

**Body Font:** Segoe UI Variable Text (with Segoe UI, system-ui)
**Label/Mono Font:** Cascadia Mono (with Consolas)

**Character:** Segoe carries words: titles, prose, labels. Cascadia Mono carries everything that should line up in a column: status codes, times, costs, durations, counts, model names, branch names, file names and session ids. The interface uses only these two system faces.

### Hierarchy
- **Headline** (600, 20px, 1.25): project title, dialog titles, large empty states. The scale stops here.
- **Title** (600, 16px, 1.3): section heads such as Conversas, reader title, palette query.
- **Body** (400, 13px, 1.45): base UI text: rows, tabs, menus, buttons, tables.
- **Body reading** (400, 14px, 1.6): conversation reader text and long empty-state prose.
- **Label** (600, 12px): field labels, rail section titles (Partidas, Projetos), sentence case.
- **Meta** (400, 11px): project under a row title, palette section heads, sub-lines.
- **Field label** (11px, uppercase, 0.05em; token `--fs-rotulo`): only over a value in the boarding pass (AGENTE, SUBAGENTE, PROJETO, MODELO, CUSTO, DURAÇÃO, ARQUIVOS), as table column heads (600 there) and as the column heads of the workspace folder list. Mono columns keep a Segoe header. It was 10px until the 11px floor for functional text; the tracking came down from 0.07em so the wider letters keep the same segment widths.
- **Code cell** (600, 12px mono, 0.03em): the status code inside its cell.
- **Data mono** (400, mono, tabular figures; 11px for board and palette times, 12px for table columns and file names, 13px for pass values): time-since-change, cost, duration, counts, file names.

### Named Rules
**The Eleven Floor Rule.** No functional text is set below 11px: labels, column heads, badges, chips and counters all start at 11px (`--fs-xs`, `--fs-rotulo`). The only smaller lettering is the agent monogram inside its 14–16px glyph (`--fs-glifo` 8px, 9px in the 16px glyph), which is a mark, not text.

**The Fixed Column Rule.** Any value that will be compared down a column is set in mono with tabular figures. Words stay in Segoe.

**The Twenty Ceiling Rule.** No text exceeds 20px. This is a printed board, not a storefront.

**The Label-Over-Value Rule.** Uppercase tracked text is allowed only as a field label sitting directly over its value or as a column head. Section titles are sentence case; no small uppercase line ever sits above a heading.

## Layout

A three-part shell on a CSS grid: a 336px rail (resizable, collapsible), a 0-width resize handle, and the main column. Below a 1100px window the rail becomes an overlay with a shadow. **Início** has two views: all Projects (`static/inicio.js`: Esperando você, Terminou, Trabalhando, Recentes as hairline rows, one labelled button each, empty sections hidden; amber only in the cell of a row that waits) and the page of the Project clicked in the rail, with a "← Início" button. The main column stacks a 40px strip (Início, then **groups and loose tabs**, a "+ ▾" new-conversation button, the "▾ N" groups-and-tabs menu, and the Ctrl+K palette trigger pinned right), then the work area: the active terminal, or the grid of the group on view (layouts `1`, `2` side by side, `3` columns, `2x2`, `2x3`) with panes separated by 1px hairline gaps, plus the optional **Bordo** on the right (320px, resizable 280 to 440px; an overlay below 1100px of work area).

A **detached window** (`?janela=<id>&grupo=<gid>` or `&aba=<tid>`) is the same page with the rail, resize handle, Início tab and reopen banner hidden: the strip shows only that group, the grid and every pane shortcut work the same, and toasts move to the top right. In the main window the detached group's grid is replaced by a centred notice ("is in a separate window") with "Ir para a janela" (primary) and "Trazer de volta".

The rail stacks the brand line (logo, name, one-line live summary in tabular figures), the full-width Nova conversa split button, the Partidas board (flex, scrolls, rows divided by hairlines), the compact collapsible Projetos list (max 36% of height), and an icon footer.

Each terminal pane opens with a 40px boarding pass. As the pane narrows (container queries at 980, 760, 600, 460px) it sheds content in order: segment padding tightens, model and duration drop, then the agent name, branch and field labels, then project and cost. The project page and history table use container queries the same way (1000, 760, 520px) and fold to a single column with inline metadata.

Spacing runs on a 4px base (`e-1` to `e-12`). Rows and controls use tight internal padding (5 to 12px); panels use 24 to 32px. The conversation reader takes `clamp(360px, 40cqw, 620px)` beside the table, and becomes a drawer over it below 980px of content width.

## Elevation & Depth

Flat at rest, printed rather than lifted. Panels separate by tone steps (`bg` to `sup-4`) and 1px hairlines, never by shadow. Shadows appear only on things that float over the work: menus, toasts and the drag ghost get a short shadow, dialogs, the selection bar and the overlay rail get a slightly deeper one. Backdrops dim without blur.

### Shadow Vocabulary
- **Floating** (`box-shadow: 0 4px 12px rgba(0, 0, 0, .4)`): menus, toasts, drag ghost.
- **Modal** (`box-shadow: 0 6px 14px rgba(0, 0, 0, .38)`): dialogs, selection action bar, overlay rail, reader drawer.
- **Reader edge** (`box-shadow: -18px 0 36px -26px rgba(0, 0, 0, .55)`): the docked reader's left edge only.

### Named Rules
**The Printed Pass Rule.** Resting surfaces get depth from tone and hairline only: no resting shadows, no backdrop blur, no glow. The one halo is the 3px input focus ring.

## Shapes

Small, square-shouldered corners on a three-step scale: `--raio-celula` 2px (code cells, the Partidas color square, the DOM indicator), `--raio-xs` 4px (every control: buttons, inputs, selects, segmented controls, counters, badges, tags, chips, color swatches, the table frame), `--raio` 6px (overlays: dialogs, menus, toasts, the reader). Tabs and group chips round only their top corners (6px). Full pill radius (`--raio-pilula`) survives only on the switch track and scrollbar thumbs; the legacy pill badges (archived, origin, role tags, "estado básico", menu counts) are now 4px. Rules use `--regua-forte` (2px) for the Project rule on tabs/chips and the focused pane's ink frame; the only lettering below 11px is the agent monogram (`--fs-glifo` 8px, 9px in the 16px glyph); field labels and column heads use `--fs-rotulo`, now 11px. Status marks are geometric: a diamond (AGUARDA), a triangle (ERRO), a check (PRONTO), a spinning 3/4 arc (ATIVO), two 3px squares side by side (SUBAG), a hollow ring (LIVRE), a 4px centre dot (ABERTA) and a dash (FIM). The boarding pass's perforation is a dashed vertical rule with two half-moon notches, cut from the ground above and the terminal below.

## Components

### Buttons
Quiet, bordered and square-shouldered.
- **Shape:** 4px corners, 32px tall (28px small), 12px horizontal padding, 500 weight, 13px.
- **Primary:** ink fill with ground-colored text, 600 weight. Used for the confirming action in dialogs and banners, never as an accent color.
- **Secondary (default):** row fill (`sup-2`) with a strong-rule border. Hover goes to raised, active to pressed with a 1px press-down.
- **Ghost and icon:** no fill and a transparent border; Ink 2 icon or text, raised fill on hover. Icon buttons are 32px (26px and 22px compact).
- **Danger:** deep red fill, 600 weight; brightens slightly on hover.
- **Split button (Nova conversa):** a bordered secondary pair in the rail, 38px tall, with the preferred agent's colored glyph, a two-line label (action over project) and a chevron segment.

### Status code cell (signature)
The board's lettering. 78 x 20px, 2px corners, pressed fill, 600 12px mono with a leading 8px shape mark. The text color follows the state: amber text for AGUARDA, red for ERRO, green for PRONTO (plus a 1px green outline), blue for ATIVO and SUBAG, Ink 2 for LIVRE, Ink 3 for ABERTA. FIM is hollow (a hairline inset, no fill, Ink 3). **Lit (level 1, AGUARDA and ERRO, bound to the state):** amber fill with reverse-ink text and mark. The same cell appears on the board, the pass, the palette and the project's history table.

### Departure row (signature)
A four-column grid (78px code, 16px agent glyph, title over project, time-since-change) at least 42px tall, flush to the rail edges, divided by hairlines, no radius. Hover raises the row, the current tab's row takes the row fill and a 600 title, and a lit row (level 1) takes the amber tint, a lit cell and amber 600 time text; a PRONTO row has no tint, only the outlined green cell and a 600 title. A stronger rule (`borda-forte`) separates levels 1–2 from the rest, with no section title. ATIVO and SUBAG share one rank and keep their place when a tab flips between them. A `⧉ n` counter (mono, Ink 3) after the Projeto marks commands running in the background. The board reranks with FLIP, preserving row identity (220ms, `cubic-bezier(.16, 1, .3, 1)`), and snaps without motion under reduced motion.

### Boarding pass (signature)
A 40px panel strip above each terminal. Hairline-divided segments: the status cell; for level 1 a context segment with what is being asked (cut short), plus a "Dispensar" button on ERRO; then agent, subagent (in any Claude tab while one runs; labelled AGUARDANDO in SUBAG), 2º PLANO (`⧉ n`, only with a live background command; it leaves before PROJETO as the pane narrows), project, model, branch, cost, duration and files, each an 11px uppercase field label over a 13px value (mono for figures), 2px apart: 11 + 2 + 14px sits inside the 40px strip with room to spare. A dashed perforation with notches separates the actions stub (row fill, 26px icon buttons, pressed state when a toggle is on). In a grid, the focused pane's pass is raised and the pane gets a 2px Focus Ink frame inside its Project frame; unfocused panes dim their values to Ink 2.

### Tabs and groups (the strip)
Sit on the ground. The strip shows **groups**; a loose tab is a group of one. Inactive tabs are Ink 2 text with 1x16px hairline dividers and a 2px top rule in their Project color (65% at rest, full on hover and when active). The active tab joins the pass below it: panel fill, hairline sides, full Project rule on top (ink when the tab has no Project color), 600 label. A tab that needs you (AGUARDA, ERRO) shows amber as text only, never as a fill; a PRONTO tab shows a green check and a 600 label in ink. LIVRE and ABERTA show the agent glyph in the state slot.

- **Group chip:** 34px, top-rounded 6px, 8px vertical inset, `[code] Name ×N ▾`. One aggregation rule (also used by the "▾ N" menu, the palette and the window title): the group's worst level, with a count. Level 1: the code (AGUARDA if any waits, else ERRO) with the number when above one, and the name in amber. No level 1 but some PRONTO: a green check and the number, no code text, name 600. Only level 3: the ATIVO arc. Only level 4: just the name. The open group's chip shows only the name (its tabs already say it). The 2px top rule is the Project color, or stepped segments (one per Project) for a mixed group. A detached group shows an external-window icon and a dashed underline on its name. The ▾ (and right-click) opens: Nova conversa neste grupo ▸, Renomear (F2, inline), Mudar layout ▸, Destacar em nova janela / Ir para a janela + Trazer de volta, Desagrupar, Fechar as abas do grupo.
- **Open group:** the group on view expands in place: chip plus its member tabs on a faint tray (`sup-1` 50% over the ground, inset top hairline). Other groups stay collapsed to their chip, so twenty tabs still read as a handful of items.
- **Creating and joining:** Ctrl+\ / Ctrl+Shift+\ turn a loose tab into a group (filled with the most urgent loose tabs; the same shortcut again ungroups). Dragging a tab onto the middle of another tab or onto a chip creates or joins a group (accent tint and inset ring as the drop cue); the outer quarters reorder. A chip drags its whole group.
- **Open group, compact:** each member tab counts only its own minimum (`contain: inline-size`, 76px minimum, 160px basis), so the open group shrinks to the sum of those minimums instead of the full width of its labels and the other groups' chips stay in view; at 1440px with the rail open, a 4-tab group open beside two more chips fits, and a loose tab beyond that goes to "▾ N". The tunnel queue counter and the subagent chip stay on member tabs; the chip is the first thing to shrink away when there is no room (the pane's pass still shows it). In a strip that has groups, the × of an inactive tab reserves no space: it appears over the end of the label on hover or keyboard focus, and the tab takes the hover fill.
- **Many tabs:** items shrink before overflowing (tabs to 96–100px, chips to 120px, labels ellipsize, glyph and code stay); a tab clips its own content (1px margin for the divider and the top rule), so a counter or × never spills into the neighbour; what still overflows fades with a 32px mask and goes to the "▾ N" menu, which lists every group (with its tabs as a submenu) and loose tab, tinted amber when a hidden one waits.
- **"+ ▾":** 26px icon buttons after the last item: + opens a conversation in the Project of the group on view (into a free pane, or the group grows up to 2×3), ▾ picks the agent (Ctrl+Shift+T, preferred agent first).

### Grid panes
Layouts `2`, `3`, `2x2`, `2x3` on 1px hairline gaps. Each pane carries a 1px frame in its Project color (2px on top); the focused pane adds a 2px Focus Ink frame inside it and raises its pass. An empty pane is a ground-colored well: "Painel N", a "Nova conversa aqui ▾" split button (4px, bordered) and a hint to drag a Partidas row or a tab into it.

### Inputs / Fields
- **Style:** ground-colored well, 1px control-edge border, 4px corners (the same as the buttons beside them), 36px tall, 12px padding. Paths use mono.
- **Focus:** border turns Focus Ink with a 3px soft ink halo (`foco-halo`).
- **Project color picker:** a radio row of 24px squares (4px corners) in the Projeto dialog: "Automática" (the id-based default, marked "A") plus the ten palette colors; the checked swatch gets a 2px Focus Ink ring, and the chosen name is echoed beside the legend. Only a color the user picks is sent (as the palette key).
- **Error:** red border with a 3px soft red halo.
- **Switch:** 30 x 18px pill track with a control-edge outline; the checked state fills blue.

### Navigation and palette
The rail is the navigation (see Layout). The palette trigger in the tab strip is a 28px ground well with a hairline border and a Ctrl+K kbd. The palette dialog (640px wide) has a borderless 16px query, sentence-case section heads, 34px options with the code cell or an icon leading, mono timestamps, and a pressed fill for the selected option.

### Bordo (right panel)
The back of the boarding pass: what is on board this conversation and what happened so far. One panel per window, closed by default, that follows the active tab or the focused grid pane (Ctrl+Shift+E; the pass's files button and the ARQUIVOS value open it; top button **Painel**; palette: "Painel: mostrar/ocultar", "Bordo: ir para Anexos", "Bordo: ir para Recap", "Bordo: conferir com o git"). It replaced the files-touched drawer and shares its container with two other views, **Torre** and **Túnel** (Ctrl+Shift+U), so opening and closing change the terminal width once (one fit, one PTY resize) and switching views changes nothing. Ctrl+Shift+E reopens the view you left.
- **View tabs** (`bo-abas`): a 32px strip on the ground color at the top of the panel, with icon and name ("Bordo", "Torre", "Túnel") and the close button at the right. The current one is Ink 600 with a 2px ink underline; the others Ink 3. Arrow keys move between them. "Torre" carries the amber count of what waits for you in this conversation, only while another view is showing (with the view open the cards say it).
- **Surface:** panel fill, hairline left edge, no shadow at rest (Printed Pass Rule); as an overlay (work area under 1100px) it takes the Modal shadow and leaves the terminal alone. Width 320px by default, dragged (or arrow keys) on the left edge between 280 and 440px, remembered per window.
- **Header = pass stub:** 40px, shared by Bordo and Torre; the state cell (never lit here), the agent glyph and the tab title. "desatualizado" in Ink 3 when the server is gone (the last content stays).
- **Sections**, top to bottom by urgency, each with a Label title (600, 12px, sentence case), a mono counter on the right, and collapse by click or Enter (remembered): **Agora** (state cell + time since; at AGUARDA/ERRO the full request on the 12% amber tint with "Ir para o terminal"; ATIVO: last recorded action in mono; PRONTO/LIVRE: the start of the last answer; then "você: …" clamped to two lines), **Grupo** (only when the tab is in a tab group with two or more live tabs: the group name as the section subtitle and one 24px chip per member, hairline border, 4px corners, the state glyph always in ink (never amber: the Bordo's only amber stays in Agora) and the tab title cut at 16ch; the current tab carries `aria-current` in 600 weight with the strong-rule border; a click goes to that tab), **Tripulação** (running subagent chips with description and elapsed time, "⧉" background commands, and the collapsed invocation history), **Recap** ("últimos turnos": Claude Code's own recap and the compaction summary in bordered boxes, then the last three turns as "n prompt → answer · files · commands"; local only, never a model), **Arquivos** (the old drawer rows: mono folder headers, 28px rows, green-outlined "novo", then in mono "+n −m" (only the + in Signal Green; a leading "~" when the count is an estimate: any Write not proven to have created the file, a replace_all, a notebook edit), "N×" and time; a click on the row expands that file's diff in the same bordered box as Conferir com o git, on demand only and only for files this agent edited; a small VS Code button at the right end of the row (aria-disabled, with the reason in its title, for files outside the Projeto folder); when another open tab of the same Projeto also edited the file, a two-overlapping-squares mark in Ink 2 on the row and a "também em:" line under it with the other tabs' titles as links; a "neste turno / na conversa" segmented filter; the note that Bash edits don't show), **Conferir com o git** (on demand only: a one-line explanation and a small "Conferir com o git" button; after the click, the branch in mono with "conferido às HH:MM" under it and "Conferir de novo" on the right, then up to four groups under uppercase label headers with a count: "O agente tocou e mudou", "Mudou fora dos Arquivos", "O agente tocou, o git não vê mudança", "Commits desde o início da conversa"; 28px rows with a mono status code (M, D, U, or a green "novo"), name, Ink 3 folder, "neste turno"/"antes da conversa" and mono "+n −m"; a row expands into the diff in a bordered ground-fill mono box, max 360px tall: additions in Signal Green, removals in Ink 3 (never red: red is ERRO), hunk headers in accent, the +/− prefix always kept in the text; the footer "Só leitura… Nunca roda sozinho."), **Anexos** (56px thumbnails with 4px corners, hairline and ground fill, no shadow; other files as icon rows; "colar de novo", "Abrir com o app padrão", "mostrar na pasta", "copiar caminho"; a larger view in a dialog. "Abrir com o app padrão" has three levels decided by the server from the real file name: common documents and images open at once; anything else (html, svg, archives, Office macros) asks first in a confirmation dialog; executables, scripts, shortcuts and installers are refused: the button keeps its short label, looks disabled (aria-disabled, still focusable), carries the reason in its title and description, and a click only shows the refusal toast pointing to "mostrar na pasta"), **Contexto e custo** (label-over-value: CONTEXTO with a 10-segment meter and "~78% de 200k", CUSTO, MODELO, COMPACTAÇÕES), **Túnel** (one row per channel with its 8px mark; click opens the Túnel view).
- **Empty sections:** Grupo, Tripulação, Anexos and Túnel disappear; the others keep a one-line empty state. Terminal tabs show only a note, Conferir com o git and Anexos; agents without a readable conversation show Agora, Conferir com o git (without the agent split), Anexos and Túnel plus "{agente} não grava a conversa onde o Cais lê."
- **One Lamp:** the only amber in the Bordo is the Agora cell at AGUARDA or ERRO (with its 12% tint). Context at 85% or more is not amber: the filled segments go from Ink 2 to Ink and an ink triangle says "Perto de compactar" (Neutral Warning). The meter never animates; only the ATIVO arc and the SUBAG squares move.
- **Keyboard:** Tab between section headers, Enter collapses, Esc returns focus to the terminal; the panel never takes focus by itself.

#### Torre in the right panel
The Tower cut down to the open conversation (`static/torre-painel.js`, classes `tl-*`; the `tp-*` prefix belongs to the tunnel popover). Same cards as the full screen, in one column, one surface step above the panel.
- **Order by urgency:** Esperando você, Assuntos, Na fila, Em segundo plano, Últimas 6 h; empty sections disappear, except Assuntos, which says how to start.
- **One card per topic, whole:** the question with its options sits inside the topic, not in a second card. A lit AGUARDA cell only on a topic with a question. Actions are words, no icons: "Mandar mensagem", "Renomear", "Encerrar".
- **Two different endings:** "Encerrar" inside a card closes the topic (toast with "Reabrir"); "Encerrar a aba" in the footer ends the agent and asks first.
- **Chat mode is where people read,** so it is the calm part of the app: one centred column (max 760px, `--conversa-w`) shared by the conversation, the status line and the message box; body in the UI font at 14px (13 or 16 by choice, `--chat-fs`), line height 1.65. The user's message sits on the right on `--sup-3` with a border tinted by the Project color; the agent has no bubble, only its glyph and name at the start of its turn, with everything it says and does aligned under the name. `--raio-conversa` 12px exists only here (your message, the message box, the welcome glyph) and is the one exception to the 2/4/6 scale. Tools between two messages collapse into one summary line. Text is selectable, chrome is not.
- **No second input:** the panel is beside the terminal or the Chat box, so it has no general message box; a box opens only inside a topic. With Chat on, permission and queue are not repeated here.
- **Answered, on its way** (`tw-enviada`): the card of a question keeps its place and swaps the field for "Resposta enviada: …" on a `sup-3` strip, the reason it waits and Tirar (the text goes back to the field). It leaves the "Esperando você" count, never passes through "Terminou", and goes away when the agent gets the message. If it doesn't, the question is back with the held message (`tw-retida`, the queue's own rows), where Editar and Tirar both bring the text back to the field, in front of whatever is already there. A card whose answer is still in the queue has no field and no options, only a note: answering again would queue a copy.

### Dialogs, menus, toasts
Raised surface, strong-rule border, 6px corners, modal or floating shadow. Dialogs have a 20px headline, 24px body padding and a panel-fill footer behind a hairline. When a dialog wraps its content in a `<form>`, the form carries the surface (raised fill, strong-rule border, 6px corners) and the `<dialog>` keeps only size and shadow, so the inset lives on the surface's own children; the look is the same as before. Segmented radios (Pasta | Workspace) put the padding on the label itself (6px 14px), which is the pill; the search scope buttons use 6px 10px padding at the same 26px height. Menu items are 32px with a 2px inset focus ring. Toasts sit over the rail's lower edge, or at top right when the rail is collapsed or overlaid (and always in a detached window). Toast kinds: `info` (accent icon), `ok` (green check), `erro` (red triangle), `aviso` (ink triangle, neutral), `precisa` (amber triangle plus a 2px amber leading rule, only for "precisa de você"). The level 1 toast is a single one for all level 1 tabs ("3 conversas aguardam você" with Próxima, Ctrl+Shift+A), shown only when the window has no focus or the tab is out of view; it stays until the tab is visited or the state changes and does not count toward the stack limit of four. PRONTO never makes a toast. A single hidden `aria-live="polite"` region announces only level 1 entries and PRONTO grouped over 10 s.

### Boarding pass additions
The actions stub now also holds the layout menu (icon of the group's layout), "Destacar em nova janela" (external icon; "Trazer de volta" inside a detached window) and a ⋯ with the full tab menu (right-click on the pass opens the same). When GPU rendering is on but unavailable for that terminal (no WebGL2 or context lost), a quiet dashed 2px-corner "DOM" tag (11px mono, Ink 3) sits at the head of the stub, with the explanation in its title.

- **What this tab holds for you** (`ps-fila`, `ps-dist`): right before the tools, secondary buttons (26px, 4px corners, icon and a name), there only while there is something to show. They live in the stub because it is the one part of the pass that is never cut, it is the same with Chat on or off, and it takes no terminal line. Both are neutral: nothing here stops the agent, so neither amber (One Lamp) nor lavender (the tunnel's `tun-n`).
  - `ps-fila`, "1 na fila": messages of yours waiting for the agent; it opens a raised popover (the tunnel popover's surface, positioning and keys) with the whole text (a very long one scrolls inside its row), the reason and Enviar já, Editar, Tirar. Here and above the box, Tirar drops the message and the toast shows up to two lines of its text and has Desfazer, which puts the same message back in its place. By keyboard, Ctrl+Z undoes from the popover; when the list is gone the focus goes to Desfazer, never through the terminal, and Esc takes it back. An Enter or Space still being repeated after the popover goes is dropped, until half a second without either or any other key or click. With Chat on it leaves: the list is already above the box. The Partidas row says the same as plain text (`pt-fila`) after the Projeto.
  - `ps-dist`, "Distribuir": the last answer has a list. Once it started, the summary follows a hairline ("1 entregue · 1 na fila · 2 faltam"), with the ink warning triangle (Neutral Warning) when a line failed or needs a check. At 980px, or sooner if it would take room from a field, the summary folds to "1/4" in mono, whole in the title.
  - **The status cell is always whole.** Measured, not guessed from the width: while it doesn't fit, the stub gives way one step at a time: the icons that are also in the ⋯ menu, the queue's name, Distribuir's name, the panel icon (also in the top bar), Chat's name and some padding, the tunnel port. At ERRO, "Dispensar" stays too while the icons and the two names are enough to make room. Every button keeps its icon, its figure, the title and the accessible name. A field that doesn't fit whole leaves; it is never cut in the middle.

- **"Para" list** (`cmp-destino`): a dialog, not a listbox, because it holds checkboxes. Focus goes in when it opens; arrows, Home and End move, Space or Enter checks, Tab swaps between the list and "Usar as abas marcadas", Esc closes from anywhere and returns to the button. The focused row wears the 2px focus ring, whole. Where the button loses its text (560px) it keeps the number of destinations.

### Nova conversa, everywhere
Rail split button (Ctrl+T); "+ ▾" at the end of the strip; "Nova conversa aqui ▾" in empty panes; "Nova conversa ▾" split button first in the Projeto header; a "+" that appears on hover beside the ⋯ of each Projeto in the rail list; "Nova conversa neste Projeto" in the Projeto and tab context menus; a button in the empty Partidas state; Ctrl+Shift+T (agent picker, preferred first).

### Workspaces
A Projeto can be a **workspace**: several folders under one name, each with an alias and a color from the Project palette (chosen per folder, same border-or-mark rule), one of them the principal folder where the conversation opens.
- **Projeto dialog:** a segmented "Pasta | Workspace" control under "Tipo". In Workspace mode, a folder list with column heads (PRINCIPAL, COR, ALIAS, PASTA): drag handle, principal radio, color swatch button, mono alias field, the path, and a remove ×; below it a path field with "Escolher…" and "Adicionar pasta", "Importar .code-workspace", and the reorder hint (Alt ↑ / Alt ↓ or drag).
- **Folder badge** (`ws-selo`, "■ alias"): 22px, 4px corners, a strong-rule border that takes the folder color at 70%, an 8px color mark and the alias in 600 12px mono. Small bordered tags (`ws-tag`, 18px, 11px) sit beside it: "principal", or a red "não encontrada" tag when the folder is gone.
- **Subagent chip** ("↳ alias · Nome", `sub-chip`): the subagent running right now. 11px mono alias in 600, a Segoe name in Ink 2, 4px corners, 3px vertical inset; with a folder color it takes a colored border and a 2px inset leading rule (the Project Border Rule applied to folders). It appears in the Partidas row after the Projeto (which shrinks first), after the title of a loose tab (the tab grows up to 360px for it and the chip is the first thing to shrink when the strip is full), and as the SUBAGENTE segment of the pass, where it clips inside its own segment; at 600px of pane width ARQUIVOS and PROJETO leave the pass before it, and at 460px it shows only "↳ alias" (the full text is in the title). When a subagent starts, the chip pulses once (900ms ring in the folder color; none under reduced motion).
- **Agents section** ("Agentes do workspace", on the Projeto page): a collapsible bordered panel with a count. One block per folder: the folder badge, "principal", the path, and the folder's skills and MCP count on the right; then one row per agent with its name (600), description (Ink 3), mono invocation (`Nome` for the principal folder, `alias:Nome` for the others), and a "+ Nova conversa" action. The Bordo's Tripulação section lists the tab's invocations with the chip and a description line.

### Tunnel between tabs
Agents in different tabs talk through **channels**. A group is a channel by itself; others are made by gesture or by "Conectar a…".
- **Connector** (`ps-porta`): a 10px ring at the head of every boarding pass, Ink 3, lavender on hover (scales 1.25), filled lavender when the tab is already in a channel. Dragging from it draws a line ("ligar com linha"); every pane the line crosses lights up (2px lavender outline and a tinted pass) and joins on release; Esc cancels.
- **Channel badge** (`tun-selo`): in the pass's actions stub, after a hairline, one per channel: 20px, 4px corners, a 9% channel-color fill, a 55% channel-color border, a 6px channel-color square, the channel icon and the member count in 600 11px mono. Paused: dashed border, no fill, a pause icon (never color alone). Hovering a badge draws that channel's lines.
- **Queue counter** (`tun-n`): pending messages for that tab, a balloon icon and a mono number on the lavender soft fill (18px; 16px on a tab). "Aguardar consulta" turns it quiet: dashed strong-rule border, Ink 3. It sits on the tab, at the bottom right of the Partidas row and in the pass stub; clicking it opens the popover.
- **Line overlay** (`tunel-camada`): a fixed SVG above the work area that never takes pointer events except during a drag. Cables are 2px round-capped curves in the channel color, drawn in 300ms (dashed when paused), with 2px ring nodes at each pass connector; a new node pulses once (520ms). Under reduced motion lines appear without drawing or pulse.
- **Pending popover** (`tun-pop`): 360px raised overlay, 6px corners, floating shadow. Header "Na fila do túnel" with the count and the recipient line, a bordered note explaining automatic delivery, then each message (sender, channel, mono time, text clamped to four lines, "Entregar agora"), and a panel-fill footer with "Aguardar consulta" and "Entregar todas agora" (primary).
- **Drawer** (`gaveta-tunel`, the Túnel view of the right panel, same width): the channel's 10px color mark, name and "N abas · grupo", pause toggle and ⋯; channel tabs when the tab is in several channels; the thread (sender with Project mark, → recipient in mono, mono time, the text, and a status line: pendente ring, entregue check, lida double check in lavender, per-recipient marks); and a panel-fill composer (Para select, textarea, "Enter envia · Shift Enter quebra a linha", Enviar).
- **"Conectar a…" dialog:** a bordered checklist of open tabs (glyph, title, Project mark, mono id; the current tab marked "esta aba" and fixed), an optional channel name and "Criar canal". The checkboxes use the lavender accent.

### OpenBot team
A room over the work area (not a tab; the terminal stays mounted underneath) for the agents of the OpenBot desktop app: Ctrl+Shift+O, palette, a bot button in the rail footer, Preferences › OpenBot; Esc, × or the shortcut close it. CSS lives in `static/openbot.css` (`ob-*`), faces in `static/openbot-avatar.js`.
- **The bot (signature of the room):** a plush silhouette (10 seeded shapes), two dark pill eyes with a white catchlight, cheeks only on happy/shy/proud faces, a flat floor shadow that is part of the drawing (not elevation), drawn as SVG from the agent id like OpenBot's default face. Sizes: 120px header, 96px card stage, 40px request card, 28px beside each answer, 20px in lists, palette and rail (compact: no floor, no rings). Faces have no mouth and no antenna, like OpenBot's.
- **Mood follows state:** working = attentive + two rings, waiting = curious, error = downcast (smaller, lower eyes looking down, a diagonal drooping lid in the body color and a small Ink 3 sweat drop; the body color never changes), answered = happy, OpenBot closed = sleepy with a small Ink 3 "z". Motion Means Work holds: only the working bot breathes (3%, 2.4s), blinks (~4s) and opens its rings (1.6s); idle, waiting and error are still; under reduced motion nothing moves and the rings stay drawn.
- **Header strip:** 40px panel strip, 20px bot, "Equipe OpenBot" Title, a connection chip (dot + "Conectado" in plain words; the mono `127.0.0.1:<port> · auto` lives in its tooltip), mono counters where "pendências" is amber text only above zero, then refresh, "Conexão" and close.
- **Card:** panel fill, hairline, 6px corners, no resting shadow; a 132px stage on the row fill with the 96px bot; name 16/600, mono meta (routines), the standard code cell plus a state line, a two-line preview, and the pending badge (amber fill, mono 11px) as the only amber on the card. Ranked like the board (AGUARDA, ERRO, PRONTO, ATIVO, LIVRE) with stable identity (`order`, not rebuilt).
- **Bot view:** 220px compact team list (code cell reduced to its shape mark), a 152px header with the 120px bot, name in Headline 20, chat column max 760px, user messages on the row fill to the right, answers on the panel fill with the 28px bot, a dashed "ghost" answer with the working bot while a delivery runs, errors with a 1px danger border and a triangle.
- **Request card:** row fill, strong-rule border, the bot's curious face at 40px, the title "{bot} quer executar um comando" and a lit AGUARDA cell; command in a mono box with horizontal scroll; Recusar (secondary) and Aceitar (primary) with A/R keys. Resolved requests shrink to one Ink 3 line with a check. No thick side bar.
- **The Bot Body Rule (proposal, pending the user's decision):** a bot's color fills only the body of the illustration; it never fills a card, row, cell or border and never says anything about state. This is an explicit exception to the One Lamp Rule for OpenBot's `ambre`, `orange` and `rouge` body colors, kept for fidelity to OpenBot's faces. The alternative, if the user prefers, is swapping those three for lime `#8ece34`, sky `#38bdf8` and pink `#f27ba5` (one table in `openbot-avatar.js`): set `CORES_FIEIS = false` there; names and order stay, so the seeded draw is unchanged.

### Som (sound) and alerts outside the app
The board is the permanent signal; anything that reaches out of the window exists only for "the state changed and you are not looking" (no Cais window in the foreground).
- **Who decides:** the window that hosts the tab reports the transition; the Python side (`co/avisos.py`) decides, because only it knows whether *any* Cais window has focus (`GetForegroundWindow` belongs to this process) and its timers are not throttled when the window is minimized.
- **Level 1 (AGUARDA, ERRO), app without focus:** the taskbar button of the hosting window flashes until the window gets focus (`FLASHW_TRAY | FLASHW_TIMERNOFG`), plus a Windows notification. Entries within 1.5 s join into one ("3 conversas aguardam você"). PRONTO never flashes.
- **PRONTO, app without focus:** one grouped notification after 10 s, at most one every 30 s; whatever arrives in between joins the next one.
- **Level 1 reminder, once:** a level 1 entry that nobody visits and nobody answers for 5 min, with the app still without focus, gets one second notification ("Ainda precisa de você: …", grouped like the first), a new flash and the "precisa de você" chime (subject to the sound preferences). Once per episode (tab + state since); it is cancelled by a visit, by the request being resolved (the tab leaves level 1), by closing the fixed level 1 toast by hand, or by closing the tab, and the window that reported checks the episode is still pending right before it goes out; if the app has focus when the 5 min end, the episode counts as reminded (the fixed toast and the lit row are in view). After that, silence: the badge and the title keep saying it.
- **Taskbar badge:** the taskbar button carries an overlay with the number of level 1 tabs of that window (the same n as its "(n)" title: the total in the main window, the group's own in a detached one): a Gate Amber disc with the number in Reverse Ink, drawn pixel by pixel (no font, no file), "99" at most; no overlay at zero. Native window only.
- **Windows notification:** WinRT toast called from the app itself (`co/toast.py`), AppUserModelID `Cais.App` (the same as the taskbar). Always silent: the sound is the Cais's own. Agent text travels as XML node text. Without toasts (notifications off in Windows): flash only. The AUMID is registered under `HKCU\Software\Classes\AppUserModelId\Cais.App` (DisplayName, IconUri) only when Windows accepts notifications and only at the first toast; no Start-menu shortcut. The desktop shortcut made by `cais.py --atalho` carries the same `System.AppUserModel.ID`, so a pinned shortcut and the open window are one button. Clicking the notification brings the Cais forward on the tab that raised it (a grouped one: its first tab): the toast carries `launch="cais://aba/<tid>"` with `activationType="protocol"`, the `cais://` scheme registered in HKCU by `cais.py --atalho` (removed by `--remover-protocolo`) runs `co/protocolo.py`, which focuses the window hosting the tab (restoring it if minimised) and the push makes that window activate it. The `launch` goes in only while the scheme points at this handler and this instance's data folder; otherwise the toast has no `launch` and the click only dismisses it. Any page or program can fire `cais://aba/<12 hex>` (a browser asks first); the worst it does is bring the Cais forward, because a tab that no longer exists still focuses the main window (clicking an old toast for a closed tab should land on the Cais, not do nothing). That trade-off is deliberate: nothing from the URL is executed or opened, and the handler only talks to localhost with a key that can do nothing but focus the window.
- **Native title:** pywebview does not mirror `document.title`, so the "(n)" / "•" title is sent to the native window (`set_title`) whenever it changes.
- **Browser mode:** the Notification API, only after the user grants it from Preferences (a gesture), same grouping.

**The sound identity: a harbor gate chime.** Synthesized with WebAudio at play time (no audio files), quiet, never looped. The shapes are constants in `static/app.js` (`SOM_PRECISA`, `SOM_TERMINOU`); each partial is `[frequency ratio, relative gain, fraction of the decay]`.
- **(a) "Precisa de você"** (`SOM_PRECISA`): two soft bell strikes rising a perfect fifth, E5 (659.25 Hz) then B5 (987.77 Hz) 150 ms later, like a boarding-gate chime heard across a dock. Partials 1, 2.756 and 5.404 (the free-bar/bell modes: lightly inharmonic, so it reads as metal without glare) at gains 1, 0.22 and 0.07; the upper partials die first (45% and 25% of the decay). Attack 8 ms, exponential decay 0.6 s, low-pass at 3.2 kHz, peak gain 0.30 × volume.
- **(b) "Terminou"** (`SOM_TERMINOU`): a single low, short wooden knock, E4 (329.63 Hz, an octave under the first chime note), like a marimba key. Partials 1, 3.932 (the tuned wooden bar mode) and 9.538 at gains 1, 0.28 and 0.05, the upper ones gone in ~40 ms. Attack 4 ms, decay 0.22 s, low-pass at 2.4 kHz, peak gain 0.34 × volume.
- **Preferences** (Preferências › Som e avisos): each sound is Desligado / Só com o app sem foco / Sempre, with an "Ouvir" preview; volume Baixo 0.35, Médio 0.6, Alto 0.9 (choosing one plays the chime). Defaults: (a) only without focus, (b) off. Persisted on the server (`GET/PUT /api/preferencias/som`), because the native window runs in private mode on a new port each launch; `localStorage` only mirrors them between the windows of one run.
- **Anti-spam:** at most one sound every 4 s across all windows (shared timestamp); what arrives inside the window plays once at its end, and "precisa de você" wins over "terminou". The AudioContext unlocks on the first click or key press; before that, sounds are skipped (never queued for the first click).

### Voz
Optional push-to-talk (off by default; Preferences › Voz). Everything it shows follows the One Lamp and Motion Means Work rules: no amber, nothing blinks.
- **Indicator** (`voz-ind`): a raised chip fixed at the bottom centre of the window (6px corners, strong rule, Floating shadow, never takes pointer events). While the key is held: a 22px accent square with a mic glyph, "Ouvindo…" (600), the elapsed time in mono and "solte F9 para enviar" in Ink 3 behind a hairline. After release: the Working Blue arc (the ATIVO arc, because transcribing is work in progress) and "Transcrevendo…"; under reduced motion the arc is a solid disc. Only the label is announced (`role="status"`); the timer is `aria-hidden`.
- **Install progress**: a fixed `info` toast with the step text ("Instalando a voz: 50% · onnxruntime", "Baixando o modelo de fala: 49 de 148 MB"), a 4px bar (`sup-4` track, accent fill, 2px corners), "Passo 1 de 2" and **Cancelar**. Dismissing it hides it; the install goes on and the Voz switch shows the percentage as its badge.
- **Preview** (`dlg-voz`, narrow dialog): headline (Enviar para outra aba / Fechar a aba? / Confirmar o comando), the heard sentence in italics as the sub line, an "Aba" select (the matched tab, or "Escolha…" when no tab matched; tied titles listed first), an editable "Mensagem" textarea for sends, a one-line note, and a footer with "Cancelar Esc" and the confirming button (primary; deep red **Fechar** for closing). Enter confirms, Esc cancels; the confirm stays disabled until there is a target and a text.
- **Toasts**: navigation by voice confirms with an `info` toast whose sub line quotes what was heard; a name that matched nothing is an `aviso` ("Não achei “Zebra”. Nada foi feito."); "Não entendi" offers "Colar como texto".

## Do's and Don'ts

### Do:
- **Do** rank every session on one board by urgency (AGUARDA, ERRO, PRONTO, ATIVO = SUBAG, LIVRE, ABERTA, FIM) and move rows in place with FLIP (220ms), snapping under `prefers-reduced-motion`.
- **Do** give every state a shape mark (diamond, triangle, check, spinning arc, two squares, hollow ring, dot, dash) plus a mono code; color only reinforces.
- **Do** set codes, times, costs, durations, counts, branches and file names in Cascadia Mono with tabular figures.
- **Do** divide segments with 1px `borda` hairlines and put a dashed perforation before a strip's actions.
- **Do** keep the primary button ink-on-ground; secondary buttons are bordered and neutral, ghost and icon buttons borderless, and only the destructive button carries a fill color (deep red).
- **Do** keep text at 20px or below, and corners at 2px (cells), 4px (controls and inputs) or 6px (overlays).
- **Do** show a Projeto's color only as a border or an 8px mark, and keep focus in ink so it never competes with state or Project colors.
- **Do** map indicators drawn with box-shadow to real outlines under `forced-colors: active`.
- **Do** keep every piece of functional text at 11px or above, and give every bordered or filled container at least 8px of inset on its own direct children (or 3px on an 11px chip).
- **Do** keep the tunnel lavender and the channel colors as marks, borders and lines; text on tunnel surfaces stays ink.

### Don't:
- **Don't** use amber for anything except "needs you" (a state change alone never lights), and don't let a lit state fade or blink on a timer.
- **Don't** convey state by color alone.
- **Don't** color the chrome with an agent vendor's brand color; glyphs stay monochrome outside agent pickers.
- **Don't** add resting shadows, backdrop blur, glows or gradients to panels.
- **Don't** set small uppercase text above a heading; tracked uppercase is only for field labels over values and for column heads.
- **Don't** fill a tab with amber; on tabs amber is text.
- **Don't** fill a surface with a Project color or use it to say anything about state; don't use amber for ordinary warnings.
