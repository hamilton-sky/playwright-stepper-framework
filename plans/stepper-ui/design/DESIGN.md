# Stepper UI: design handoff

Static HTML + one stylesheet. Port each page into a Jinja template that extends a
`base.html` made of the shared shell (everything outside `<div class="content">`).
No JS framework, no fonts or CDNs fetched at runtime. Light by default, dark through
`prefers-color-scheme`, which only reassigns tokens.

| File | What it is |
|---|---|
| `styles.css` | All styling. Tokens at the top (section 1) |
| `flows.html` | Flows: grouped by component, filters, Run per row |
| `reports.html` | Runs, newest first, status and flow filters |
| `run.html` | One run report: tiles, failure callout, steps, gallery and lightbox, log |
| `live.html` | Live run. Its inline script fakes progress; add `#static` to freeze it |
| `empty.html` | No runs yet, no project folder, and the 404/500 error page (the `.design-note` labels are review-only, so drop them) |
| `shots/*.svg` | Stand-in screenshots. In the app use `/runs/<run_id>/screenshots/<name>.png` |
| `icon-a/b/c.svg`, `favicon.svg`, `icon-compare.png` | App icon options, and the favicon |
| `*.png` | Reference screenshots at 1440×900 @2x, plus `run-dark.png` and `flows-mobile.png` (390×844) |

## Tokens (`:root`)

- **Type:** `--font-sans` (system stack, then Inter), `--font-mono` (ui-monospace, SF Mono, Menlo, Consolas).
  Sizes: `--fs-xs` 11.5, `--fs-sm` 12.5, `--fs-md` 13.5 (body and tables), `--fs-lg` 15, `--fs-xl` 20 (page title), `--fs-2xl` 26 (tile numbers).
- **Space:** a 4px grid, `--sp-1`…`--sp-10`.
- **Shape:** `--radius-sm` 5, `--radius` 8 (controls), `--radius-lg` 12 (panels). `--control-h` 36px is the minimum touch target.
- **Surfaces:** `--bg`, `--bg-subtle` (sidebar, table heads), `--bg-hover`, `--bg-active`, `--surface` (panels), `--border`, `--border-strong`.
- **Text:** `--text`, `--text-2` (secondary, 7.6:1), `--text-3` (meta, 5.2:1). Every text token clears 4.5:1 on `--bg` and `--surface` in both modes.
- **Accent:** `--accent`, `--accent-hover`, `--accent-fg`, `--accent-soft`, `--accent-text` (links).
- **Status:** each of `passed`, `failed`, `healed`, `running`, `skipped` and `warn` has `-fg` (text and icons), `-bg` (pill or row tint) and `-solid` (bars and meters).
  `incomplete` maps to `warn`. `waiting` and `empty` map to `skipped`.
- **Log:** `--log-*`. The log panel stays dark in both modes.

## Components and class names

### Shell
- `.app` > `aside.sidebar` + `main.main#main` > `.content`
- Sidebar: `.brand`, then `nav.nav` (put `aria-current="page"` on the active link, with an optional `.count`), then `.sidebar-foot` holding `.server` (green `.dot`, `127.0.0.1:<port>`, "local only") and a `POST /quit` form with a `.btn--ghost.btn--block` Quit button.
- At 760px and below, the sidebar becomes a sticky top bar. Labels for the brand, server address and Quit are hidden, and Quit becomes an icon button (it keeps its `aria-label`).
- Keep `.skip-link` as the first focusable element.

### Page header
- `.breadcrumb` (use `aria-current` on the last item), then `header.page-head`. That holds `.title-row` (badge + `h1`; use `h1.mono` for flow names), `.lede` or `.meta` (icon + text spans), and `.actions` on the right.

### Buttons
- `.btn`: default, outlined. `.btn--primary`: the one main action per view. `.btn--danger`: Stop. `.btn--ghost`: low-emphasis. `.btn--sm`: 30px, or 36px on coarse pointers. `.icon-btn`: square. `.btn--block`: full width.
- Disabled: use `disabled`, or `aria-disabled="true"` plus a `title` giving the reason. The Flows page uses `aria-disabled` so the button keeps focus and the reason can still be read.
- Run and Stop and Quit are `<form method="post">` buttons, never links.

### Chips and status
- `.chip`: a mono domain tag (`web`, `db`, `http`, `noop`, `mac`). Wrap a group in `.chips`.
- `.badge.badge--{passed|failed|healed|running|waiting|skipped|incomplete|empty}`: always icon + word. `.badge--lg` is for page titles. Running uses the `loader` icon with `.spin`, which stops under reduced motion.
- `.state.state--{ok|warn|error|none}`: quieter inline status, used for the validity column ("Valid", "Not ready · web", "2 issues", "Never run").
- Icon per status: passed `check`, failed `x`, healed `heal`, running `loader`, waiting `circle`, skipped and empty `minus`, incomplete `alert-circle`.

### Icons
- An inline SVG sprite sits at the top of each page (`<symbol id="i-…">`). Use it as `<svg class="icon"><use href="#i-check"/></svg>`. Put the sprite in `base.html` once.
- Stroke 1.75, 24px viewBox. Sizes are `.icon` 16, `.icon--sm` 14 and `.icon--lg` 20. Decorative icons get `aria-hidden="true"`.

### Forms and filters
- `form.toolbar` holds:
  - `.field-search` (a `label` wrapping the icon, a visually-hidden text label and an `input`)
  - `fieldset.seg` (a segmented control made of radio + label pairs with `.n` counts; on phones it scrolls sideways)
  - `.select`
- All filters are plain GET forms. Submit on change with a one-line `onchange="this.form.submit()"` if wanted. The `<noscript>` Apply button covers no-JS.

### Tables
- Markup is `.table-wrap > table.table`. A `<caption class="visually-hidden">` is required.
- Group header rows: `<tr class="group"><th colspan scope="colgroup">component<span class="n">N</span></th></tr>`.
- Cells:
  - `.cell-name`: a mono link or `.name`, plus a `.sub` line.
  - `.cell-last`: badge + relative `<time>`, with the absolute time in `title`.
  - `.step-num`, and `.r` for right-aligned numbers.
- Failed step rows get `tr.is-failed` and show the error in `.step-error`. Skipped steps show `skip_reason` in the sub line.
- Responsive helpers: `.hide-md` hides at 1100px and below, `.hide-sm` at 760px and below, and `.only-sm` shows only on phones. Use `.only-sm` for the compact meta line on Flows and the badge on Reports.
- Reports rows use `.stepbar` (decorative, `aria-hidden`) next to `.counts`, whose text holds the real numbers with visually-hidden words.

### Tiles
- `.tiles > .tile.tile--{passed|failed|skipped}` with `.tile-label` (icon + word), `.tile-value` and `.tile-note`.
- Success-rate tile: `.meter > span[style=width:N%]` inside `role="img"` with an `aria-label`. The rate is passed ÷ (passed + failed), as in the report.

### Panels and notices
- `.panel` > `.panel-head` (an `h2` with `.n`, plus optional actions on the right) > `.panel-body` or a flush `.table-wrap`.
- `.notice` / `.notice--warn` is a full tinted border, with no left stripe. Use it for `not_ready_here` on Flows.
- `.callout` is the run report's failure box. It has two columns: the error in `.error` (mono, pre-wrap), a `.hint` and `.actions` on one side, and the failure screenshot on the other. Fill it from `failures[0]` and that step's screenshot.

### Screenshots
- `a.shot > img` + `.zoom` sit in a 16:10 frame cropped from the top-left. `figcaption.shot-cap` holds a `.name` and a `.sub` (`.sub.is-failed` for an error shot).
- `.gallery` is an auto-fill grid with a 200px minimum.
- The lightbox is CSS `:target`, with no JS: `<div class="lightbox" id="shot-N">`. Thumbnails link to `#shot-N`. Close, the backdrop and Escape (the small optional script) go back to `#screenshots`. Previous and Next are plain links.

### Log
- `pre.log` holds `.ln` lines: `.t` for the time, `.lvl-warn` / `.lvl-error` for the level, `.ln.is-error` to tint a whole line, and `.ok` for check marks.
- Render `log_tail` server-side and escape it. Keep `tabindex="0"` so the panel can be scrolled with the keyboard.

### Live run
- `.grid-live` has two columns: steps on one side, and the latest screenshot and live log on the other. Below 1100px it is one column.
- `.progress[role=progressbar] > span`. Add `.is-passed` or `.is-failed` when the run ends.
- `ol.steplist[aria-live=polite] > li[data-status=…]` is laid out as `.n`, `.ic`, `.body` (`.action`, `.desc`), `.right` (`.dur`, `.word`). Changing `data-status` restyles the row. The script only swaps the icon and the word.
- `.done-bar` (`role=status`) is hidden until `.is-shown`, and then offers "Open report". Hide the Stop form when the run ends.

### Empty and error states
- `.empty` holds `.empty-icon`, `h2`, `p`, `.actions` and `.cmd` (a terminal command with a `$` prefix).
- Error page: `.error-page > .error-card` with `.error-code`, `h1`, a muted explanation, a `pre` with the JSON error from `agent_api`, and a way back.

## Mapping agent_api fields to the UI

- **`list_flows` row:** `name` → `.cell-name a`. `title` → `.sub`. `domains` → `.chip`. `steps` → the Steps column.
  `valid` / `issues` / `ready` / `missing` → `.state`. `last_run.{status, started_at, run_id}` → `.cell-last`.
  The top-level `not_ready_here` → one `.notice--warn` naming each domain and its reason once.
- **`list_runs` row:** `status` → badge. `flow` and `run_id` → name and mono sub. `started_at` → relative `<time>`.
  `duration_ms` → seconds to 1 decimal place, or "—" when it is null (incomplete). `passed` / `failed` / `healed` / `skipped` / `total_steps` → `.stepbar` + `.counts`.
  `screenshot_count` → the Shots column.
- **`read_run`:**
  - The header and tiles come from the same row fields.
  - `failures[0]` → `.callout`.
  - `steps[]` → the steps table: `num`, `action`, `description`, `status`, `duration_ms`, `screenshots`, `error`, `skip_reason`. `output` can go into a `.sub` line when present.
  - `screenshots[]` → `.gallery`.
  - `log_tail` → `pre.log`.
  - `browser` → `.meta`.

## Recommended icon: C, "stepped check"

`icon-c.svg` (favicon: `favicon.svg`) is a single green check whose rising arm is a staircase. It keeps both halves of the brand: steps that progress, and a verified result.

- **Legibility.** It is one heavy stroke with no inner detail. In `icon-compare.png` at 16px it still reads as a check on light and dark backgrounds. B's separate check dot turns into a speck at 16px, and its stair line thins out.
- **Distinctness.** A reads as signal-strength bars or an analytics app. B is close to the current draft and to many "progress path" icons. C is the only one that reads as a mark of its own.
- **Colour.** One accent on a flat navy tile: no gradient, and the same green as `--passed-solid` in dark mode, so the icon and the status language agree.
- **Favicon.** `favicon.svg` is drawn on a 32px grid, full-bleed with no macOS margin, with a 3.6px stroke and two stair steps instead of three. Use it for `<link rel="icon">` and the sidebar brand.

Options A ("rising blocks") and B ("checkpoint path", a cleaned-up version of the current draft) stay in the folder for comparison.

## Porting notes

- Sample data is hard-coded. Each `<tr>`, `<li>` and gallery item is the unit to loop.
- Relative times ("12 min ago") are rendered server-side. Keep the absolute time in `datetime` and `title`.
- Escape everything that comes from flows, logs and errors: descriptions and errors can contain `<`, quotes and `→`.
- `color-mix()` is used for two tinted borders (notice and callout). It is supported in every current browser. Older ones just drop the tint and keep the default border.
- Live updates: replace the fake script with polling or SSE that calls the same `setStep(n, status, duration)`, `log(line)` and `shot(name, caption, src)` helpers, and keeps `aria-valuenow` in step.
- The SVG files on this mount came back with an embedded C2PA `<metadata>` block appended by the file store. Browsers ignore it, but strip it if you want minimal files.
