# Rules of a workflow

A workflow file is an object:

```json
{
  "name": "what it proves, in words",
  "description": "how to run it, what it needs",
  "variables": { "query": "Dune" },
  "steps": [ … ]
}
```

`variables` are defaults; `--vars` on the command line overrides them. A
string `"{{name}}"` anywhere in a step reads a variable, or a value an earlier
step stored in the run's context. A pure `"{{n}}"` keeps the value's type.

## A step

| key | needed | meaning |
|---|---|---|
| `action` | always | the block name |
| `description` | always | what the step does, in words — logs, reports and the healer read it |
| `domain` | optional | the block's domain; `make_step` and `save_flow` write it, validate checks it |
| `extra` | when the block has params | the block's params, and only those |
| `url`, `element`, `input_value`, `wait_for` | only on blocks that list them as fields | |
| `when` | optional | a condition; the step is skipped when it is false |
| `retry`, `retry_delay_ms`, `continue_on_failure` | optional | |

## Phone size and layout checks

A run opens its browser at 1280x800. `run <flow> --viewport 390x844@mobile` (or
`STEPPER_VIEWPORT=390x844@mobile`) opens it as a phone instead: touch events,
and `(max-width: 767px)` rules apply. Put `web_screenshot` (a named PNG kept
with the run) and `assert_layout` (measures the page in the browser and lists
every violation) after the step that brings the page to the state you care
about. See `recipe/web_layout_check`. Four of its rules (`row-heights`,
`covered-control`, `cut-off-control`, `controls-overlap`) run only when `checks`
names them; `checks` replaces the usual list.

`run <flow> --viewports phone,tablet,desktop` runs the flow once per size and
ends with a result per size. Each run has a `screen_size` variable, so give
`visual_compare` a baseline per size: `"snapshot_name": "home-{{screen_size}}"`.
The flow really runs each time: one that places an order places three.

## Accessibility checks

`assert_accessible` runs axe-core in the page and fails on every WCAG 2.2 A or
AA violation it finds: contrast, missing labels and alt text, bad ARIA, page
language. It needs no network and no API key. Put it after the step that opens
the state you care about (a dialog, a menu), once per state. For an app with
many old failures, start with `checks` (only these rules) or `skip` (all but
these) and tighten later. A pass means no automatic failure: what axe cannot
decide is in the step's output as `needs_review`, and keyboard use still needs
a person. See `recipe/web_accessibility_check`.

## Style checks

`assert_style` holds a page to the project's own rules: fonts, text sizes,
smallest text, spacing step and side margin. They live in `style_rules.json` in
the project folder, and any value may be given per screen size:

```json
{"fonts": ["Inter"], "text_sizes": [14, 16, 20, 32],
 "min_text_size": {"phone": 14, "desktop": 12}, "spacing_step": 4,
 "min_side_margin": {"phone": 16, "desktop": 32}}
```

With no file yet, run the step once with `"suggest": true`: it drafts
`style_rules.suggested.json` from the page and checks nothing. Each page and
screen size adds to the draft, so `--viewports phone,tablet,desktop` fills all
three. A person decides which of those values are rules; then rename the file and
take `suggest` out. See `recipe/web_style_check`.

## Does it look AI-made

`check_ai_look` scores a page from 0 to 100 on the signs people read as generic
AI output: a coloured line on one side of a rounded box, purple gradients,
gradient text, emoji as icons, rows of icon cards, stock phrases, placeholder
text. It lists each sign with its points and where it is. It passes whatever the
score, unless you set `max_score`. The score is about looks, not proof of who
made the page, so report the reasons and let a person decide. See
`recipe/web_ai_look_check`.

## Search and AI readiness

`assert_seo` fails when something keeps Google from finding a public page: an
error, a `noindex`, `robots.txt`, no title, a missing or wrong canonical link, or
links with no address. `assert_ai_ready` fails when `robots.txt` blocks an AI
search crawler, or the main text is not in the page's HTML before JavaScript
runs. Both ask the server for the page again with no cookies, as a crawler does,
so use them on public pages only. What they find beyond that is in the step's
output as `advice` and never fails it.

Set `site` on `assert_seo` to the public address, so a canonical link on another
host is caught. On a test site hidden from Google on purpose, `skip`
`hidden-from-search`. A pass means nothing blocks the page: never report it as a
promise about ranking, or that an AI will quote the page. See
`recipe/web_search_ready_check`.

## Domains

A run opens one session per domain its steps use. The **first** step that acts
on a domain decides which session opens first. There is no top-level `domain`
key any more: it named one domain for a whole flow, and went stale the moment
a flow's work moved to another. `validate` warns if it finds one.

The per-step `domain` is a label, not a router: the block decides where it
runs. It is there so a person reading the flow sees it, and validate fails
when it disagrees with the block.

## The three layers

Flow (this JSON) → glue (site blocks) → POM (selectors). A flow never holds a
selector for a site block: `css`, `xpath`, `selector`, `selectors` and
`locator` in a site block's `extra` are refused, and so is an `element`.
Engine blocks are the exception — `click`, `fill`, `assert_visible` and the
rest take an element cfg `{role, name, label, placeholder, text, id, css,
xpath}`, semantic keys first.

## What counts as a pass

A step that did not act fails. An assertion with no expectation fails as a
configuration error rather than passing vacuously. A misspelled param is a
validation error, never a silent default.
