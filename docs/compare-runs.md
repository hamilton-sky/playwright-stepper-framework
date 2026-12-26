# Compare two runs: what did my change do to the page?

`assert_layout`, `assert_accessible`, `assert_style`, `assert_seo` and `assert_ai_ready` list
every problem a page has, old ones included. `stepper compare` subtracts one run from another, so you see only
what your change did.

## How to use it

Write a flow that opens each page and checks it. Give each check `continue_on_failure`,
so an old problem on the first page does not stop the others from being checked:

```json
{"name": "my_pages", "steps": [
  {"action": "navigate", "domain": "web", "description": "the cart", "url": "{{base}}/cart"},
  {"action": "assert_layout", "domain": "web", "description": "the cart", "continue_on_failure": true},
  {"action": "assert_accessible", "domain": "web", "description": "the cart", "continue_on_failure": true}
]}
```

Run it on the old version and on the new one, at three sizes:

```bash
stepper run my_pages --viewports phone,tablet,desktop --vars '{"base": "https://my-app.example"}'
stepper run my_pages --viewports phone,tablet,desktop --vars '{"base": "http://localhost:3000"}'
```

Both commands may exit 1, because the pages have problems. Then compare any run of the
first with any run of the second. `stepper runs --flow my_pages` lists the ids:

```bash
stepper compare 2026-12-26_21-37-56_my_pages_001 2026-12-26_21-38-34_my_pages_001
```

- One id of a `--viewports` command brings its other sizes, and each size is compared
  with the same size.
- The old run stays in `reports/`. Compare with it again until the old version changes.
- Runs from before Stepper marked its sizes need every id: `compare A1,A2,A3 B1,B2,B3`.
- For a desktop-only app, `--viewports 1280x720,1440x900,1920x1080` says more than a phone.
- `--json` gives everything, the problems that are still there included.

In `stepper ui`, choose "Phone, tablet and desktop" under Viewport in **Run settings** instead, and
give the address under Variables.

The flow really runs once per size and version, so use one that only looks at pages.

## See it: the Compare page

`stepper ui`, then **Reports**, then **Compare two runs**. It shows the same answer with each
page's pictures side by side, at each size. New problems are boxed in red on the new picture
and fixed ones in green on the old one. Click a pair to swap the two pictures in one place.

**Save as one file** gives a single HTML file you can send or attach. It holds the pictures of
the pages that changed only.

The automatic picture shows what fits the screen. For the whole page, add a `web_screenshot`
step right after a page's checks; the Compare page then uses that one:

```json
{"action": "web_screenshot", "domain": "web", "description": "the cart", "extra": {"name": "cart"}}
```

A page whose picture changed while the checks found nothing is shown too, so you can look at it.
A clock or other changing data on the page is enough to cause that. Only `assert_layout` says
where a problem is, so problems from the other checks are listed and not boxed.
The advice of `assert_seo` and `assert_ai_ready` is not compared.

## What the answer means

| Exit code | Means |
|---|---|
| 0 | nothing new, and everything was compared |
| 1 | the new run has a problem the old one does not |
| 2 | nothing new, but something was not compared; or the runs cannot be compared |

**Not compared** is never "fine". It lists a check or a size only one run has, a run that
did not finish, a check that could not measure the page, any other step that failed (the
page behind it may be the wrong one), a check inside another step, and checks that ran with
different rules or settings.

**The same problem** is the same rule on the same element, by its selector and its text, not
its place on the page. An element that moved in a list, or whose text changed, is still the
same one. One more of a known problem is new. When one row's problem is fixed and an
identical one appears in another row, the two read as one that is still there.

An element whose selector changed, because it got a new id or class, reads as one problem
fixed and one new. The text output shows problems alike as one line with a count.

## What it does not prove

- That a page looks good or is accessible. It only knows the checks' rules.
- Anything about a page, a menu or a dialog the flow did not open.
- That both versions had the same data. Use the same data, or a longer name can look like a
  problem of your change. To see how steady your pages are, run the old version twice and
  compare those two runs: nothing should be new.
