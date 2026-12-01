## Site-Specific Actions

Sites (web apps) live in `stepper/sites/`; the non-browser domains — db, http,
mac, noop — live in `stepper/domains/`, each with its actions in one `actions.py`.

Every action below is registered by the site's `register.py` at startup.
Verify against the running registry with:

Each action's params — names, types, defaults, aliases — are declared on the
class and rendered by `python stepper/main.py book site/<site>` (or
`book <action>`). The tables below say where each action lives; the book says
what it takes.

```bash
python stepper/main.py actions --site <site>    # descriptions from docstrings
grep -rn "action_name" stepper/sites/<site>/pages/
```

### OpenLibrary (`stepper/sites/openlibrary/pages/`)

| Action name | Glue file | POM(s) used |
|---|---|---|
| `ol_ensure_login` | `login_action.py` | `LoginPage` |
| `ol_collect_books` (alias: `collect_items`) | `book_search_action.py` | `BookSearchPage` |
| `ol_add_to_shelf` | `book_detail_action.py` | `BookDetailPage` |
| `ol_clear_reading_list` | `reading_list_action.py` | `ReadingListPage` + `BookDetailPage` |
| `ol_store_count` | `reading_list_action.py` | `ReadingListPage` |
| `ol_assert_count` | `reading_list_action.py` | `ReadingListPage` |
| `ol_ensure_count` | `reading_list_action.py` | `ReadingListPage` |

`ol_collect_books` is the registered `action_name`; `collect_items` is its
pre-convention name, kept as an alias bound to the same instance in
`OLBookSearchPage.register()`. Both work in workflow JSON — the shipped workflows
use `ol_collect_books`.

### SauceDemo (`stepper/sites/saucedemo/pages/`)

| Action name | Glue file | POM(s) used |
|---|---|---|
| `sd_login` | `login_action.py` | `LoginPage` |
| `sd_collect_products` | `inventory_action.py` | `InventoryPage` |
| `sd_add_to_cart` | `inventory_action.py` | `InventoryPage` |
| `sd_sort_products` | `inventory_action.py` | `InventoryPage` |
| `sd_view_cart` | `cart_action.py` | `CartPage` |
| `sd_checkout` | `checkout_action.py` | `CartPage` + `CheckoutInfoPage` + `CheckoutOverviewPage` + `CheckoutCompletePage` |

`SAUCEDEMO_BASE_URL` points the POMs elsewhere, and the workflows' `base_url`
variable points the engine-level steps (`navigate`, `measure_performance`) —
set both. `stepper/sites/saucedemo/fixtures/` holds a local stand-in, and CI
runs `sd_happy_path`, `sd_multi_product` and `sd_smoke_test` against it, plus
`sd_heal_test` and `sd_full_heal_flow` with `--heal 2 --no-heal-cache` and no AI
key; the live smoke run stays as the drift check:

```bash
python stepper/sites/saucedemo/fixtures/server.py --port 8097 &
SAUCEDEMO_BASE_URL=http://127.0.0.1:8097 \
    python stepper/main.py run sd_multi_product --vars '{"base_url": "http://127.0.0.1:8097"}'
```

The first run against it found `sd_sort_products` returning `passed` without
the list ever being sorted. It now reads the dropdown back and checks the
products are in that order (`test_saucedemo_sort_is_verified.py`).

### phpTravels (`stepper/sites/phptravels/pages/`)

| Action name | Glue file | POM(s) used |
|---|---|---|
| `pt_login` | `login_action.py` | `LoginPage` |
| `pt_search_hotels` | `hotel_search_action.py` | `HomePage` |
| `pt_select_hotel` | `hotel_results_action.py` | `HotelResultsPage` |
| `pt_book_hotel` | `hotel_detail_action.py` | `HotelDetailPage` |

`PHPTRAVELS_BASE_URL` points the site elsewhere, which is how `hotel_booking`
runs without reaching the network — `stepper/sites/phptravels/fixtures/` holds
a local stand-in and a server for it, and CI runs the flow against it:

```bash
python stepper/sites/phptravels/fixtures/server.py --port 8098 &
PHPTRAVELS_BASE_URL=http://127.0.0.1:8098 \
PHPTRAVELS_EMAIL=user@phptravels.com PHPTRAVELS_PASSWORD=demouser \
    python stepper/main.py run hotel_booking
```

Nothing had ever run this site before those fixtures existed, and the first two
attempts found two defects. `HotelDetailPage.__init__` omitted `behaviour`,
which `_build_pom` passes to every POM — so `pt_book_hotel` could not construct
its POM at all and the last step of the only workflow had never once run. And
the typeahead suggestion was a `Locator`: a typeahead offers several matches by
design, the cascade resolves one and refuses 2+, so the step failed on any
query but a uniquely-matching one. Both are fixed;
`stepper/tests/unit/test_phptravels_failure_propagation.py` and the repo-wide
`test_pom_behaviour_optional.py` hold the rules.

### Pathly Studio (`stepper/sites/pathly/pages/`) — an Electron app

The **web** domain reached a different way: start Pathly with
`--remote-debugging-port`, set `STEPPER_ELECTRON_CDP_PORT`, and the web session
attaches over CDP instead of launching a browser. Nothing here launches the app.

`run` refuses at plan time when `STEPPER_ELECTRON_CDP_PORT` is set and nothing is
listening on it. **With the variable unset there is nothing to check**: preflight
only looks for an installed browser, so the run launches an ordinary Chromium and
the first Pathly step fails against a page that was never Pathly. Set the variable.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `pathly_open_project` · `pathly_new_project` · `pathly_assert_projects` | `home_screen_action.py` | `HomeScreenPage` |
| `pathly_navigate_panel` · `pathly_toggle_chat` | `top_bar_action.py` | `TopBarPage` |
| `pathly_read_routing` · `pathly_set_routing` · `pathly_save_settings` | `settings_action.py` | `SettingsPage` |
| `pathly_open_wizard` · `pathly_wizard_select_template` · `pathly_wizard_set_name` · `pathly_wizard_next` · `pathly_wizard_save` | `wizard_action.py` | `WizardPage` |

Every locator is a `data-testid` that must exist in Pathly Studio's own source,
so adding an element is two changes in two repositories — see
`stepper/sites/pathly/README.md`. **Never run against a live Pathly**; treat the
first run as a bring-up.

### the-internet (`stepper/sites/ti/pages/`)

Generated by `/discover-site` + `/generate-poms` from a crawl of
the-internet.herokuapp.com, a public testing sandbox. Eight flows covering the
interactions the other sites do not exercise: dialogs, native selects, HTML5
drag-and-drop, hover-reveal and window switching.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `ti_login` | `login_action.py` | `LoginPage` |
| `ti_logout` | `logout_action.py` | `SecurePage` |
| `ti_view_secure` | `secure_action.py` | `SecurePage` |
| `ti_toggle_checkboxes` | `checkboxes_action.py` | `CheckboxesPage` |
| `ti_select_dropdown` | `dropdown_action.py` | `DropdownPage` |
| `ti_open_new_window` | `windows_action.py` | `WindowsPage` |
| `ti_handle_alerts` | `js_alerts_action.py` | `JsAlertsPage` |
| `ti_hover_user` | `hovers_action.py` | `HoversPage` |
| `ti_drag_and_drop` | `drag_and_drop_action.py` | `DragAndDropPage` |

`TI_BASE_URL` points the whole site elsewhere. That is how all eight run
without reaching the network — `stepper/sites/ti/fixtures/` holds a local
stand-in for the-internet and a server for it, and CI runs every flow against
it on loopback:

```bash
python stepper/sites/ti/fixtures/server.py --port 8099 &
TI_BASE_URL=http://127.0.0.1:8099 python stepper/main.py run <workflow>
```

Six of the eight had never been run before that existed, and running them found
`HoversPage`'s `.figure:nth-child(1) img` — 0 matches, because the-internet
puts an `<h3>` and a `<br>` ahead of the figures, so they are children 3, 4 and
5. The flow reported 1/1 passed anyway, which is the part that mattered: every
`ti` action returned `passed` unconditionally. Both are fixed, and
`stepper/tests/unit/test_ti_failure_propagation.py` holds the rule.

### db (`stepper/domains/db/actions.py`) — a domain, not a browser site

The second real domain, and the first non-browser one with something to open.
SQLite, from the standard library: no dependency, no credentials, no network.
Its actions subclass `ActionStrategy` directly for the same reason noop's do —
`GlueAction` exists to enforce resolver injection into POMs, and a database has
no selectors to put in one.

`page` here is the `sqlite3.Connection` the domain's session hands over.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `db_execute` | `actions.py` | none |
| `db_query` | `actions.py` | none |
| `db_assert_count` | `actions.py` | none |

**SQL values are bound, never interpolated.** `extra.params` goes to sqlite3 as
parameters. A `{{name}}` inside a param reads a value an earlier step stored in
the `ExecutionContext` — which is how a value a browser step scraped reaches a
db step — and an unresolved reference *fails the step* rather than being written
as a literal. See `stepper/domains/db/params.py` for why that differs from
sub-step substitution, which deliberately leaves unknown tokens alone.

The domain also registers one `when` condition, `db_row_exists`, tagged
`domain="db"`. A run's condition vocabulary is the merge of every domain the
plan uses (`main.plan_conditions`), not just the primary domain's.

Its settings come from `stepper/domains/db/config.py` — `STEPPER_DB_PATH`, and
`STEPPER_DB_TIMEOUT`. Deliberately not under `poms/`: a database has no pages.

### http (`stepper/domains/http/actions.py`) — a domain, not a browser site

A non-browser domain on the pattern of db: an app checked through its HTTP API,
with `urllib` from the standard library — no dependency, no credentials. Its
actions subclass `ActionStrategy` directly; an API has no selectors.

`page` here is the `HttpClient` the domain's session hands over. It sends to
`STEPPER_HTTP_BASE_URL` and keeps the last answer for the checks.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `http_request` | `actions.py` | none |
| `http_assert_status` | `actions.py` | none |
| `http_assert_json` | `actions.py` | none |
| `http_store` | `actions.py` | none |

**`http_request` passes when an answer arrived, whatever its status.** A 404 is
the checks' business. A request that could not be sent — no base URL, a path
without a leading `/`, an unreachable host — fails the step.

**A `json` body is the request body**, serialised with `json.dumps`; nothing from
it is pasted into the URL. `extra.headers` adds request headers (and may override
the defaults); a value may hold a `{{name}}`, so a token an earlier step stored can
go in `Authorization`. An unresolved `{{name}}` in `path`, `json` or `headers` fails
the step, for the reason `stepper/domains/db/params.py` gives.

Requests go through the shared transport, `stepper/engine/transport.py` — the one
BrightSky's client uses: loopback skips the proxy, redirects are not followed, and
a body over 4 MiB, or one cut short, fails the request.

**The checks fail on the absent fact**: no request yet, a body that is not JSON,
a path that is not in the body, a step that names no check.

Its settings come from `stepper/domains/http/config.py` — `STEPPER_HTTP_BASE_URL`
(no default) and `STEPPER_HTTP_TIMEOUT` (seconds, default 10). Preflight refuses
a run whose base URL is malformed or whose timeout is not a positive number; a
base URL that is not set at all fails the first `http_request`, naming the variable.
`stepper/domains/http/fixtures/server.py` is a stdlib todo API for `http_smoke`.

### mac (`stepper/domains/mac/actions.py`) — the logged-in user's Mac

The domain stepper-mailbox runs its jobs through. Like db and noop, its actions
subclass `ActionStrategy` directly: there are no selectors and no POMs. `page`
is the `MacHandle` the session hands over, and every OS call goes through it
(`run_script`, `run_click`, `run_drag`, `run_ax`, `run_screenshot`). Each runs
in a subprocess with a timeout and returns `(ok, output)`, never raising.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `mac_run_script` | `actions.py` | none |
| `mac_click` | `actions.py` | none |
| `mac_type` | `actions.py` | none |
| `mac_keypress` | `actions.py` | none |
| `mac_drag` | `actions.py` | none |
| `mac_screenshot` | `actions.py` | none |

**`mac_run_script` requires `extra.confirm: true`.** A workflow file is code
execution on the Mac, and only its author can confirm that. New actions stay on
the narrow side of that line: anything that runs caller-chosen code goes behind
`confirm`.

Clicks are real CoreGraphics events (`_MOUSE_PY` in `session.py`), never
System Events `click at`, which web content ignores while exiting 0. Window and
element aiming and `extra.expect` use the Accessibility child,
`stepper/domains/mac/_ax_child.py`. Reference: [docs/mac-domain.md](../../docs/mac-domain.md).

### noop (`stepper/domains/noop/actions.py`) — a test domain, not a real site

A domain with no browser, no resolver and no POMs. It exists to keep the engine
honest: `stepper/tests/unit/test_noop_domain.py` runs its workflow and asserts
Playwright never reaches `sys.modules`. Its actions subclass `ActionStrategy`
directly, not `GlueAction`, because there is no POM layer to protect — see
[docs/universal-runner-plan.md](../../docs/universal-runner-plan.md) §4.

| Action name | Glue file | POM(s) used |
|---|---|---|
| `noop_set` | `actions.py` | none |
| `noop_echo` | `actions.py` | none |

---

## Workflow Files

| Site | Workflow dir |
|---|---|
| OpenLibrary | `stepper/sites/openlibrary/workflows/` |
| SauceDemo | `stepper/sites/saucedemo/workflows/` |
| phpTravels | `stepper/sites/phptravels/workflows/` |
| the-internet | `stepper/sites/ti/workflows/` |
| Pathly Studio | `stepper/sites/pathly/workflows/` |
| db | `stepper/domains/db/workflows/` |
| http | `stepper/domains/http/workflows/` |
| noop | `stepper/domains/noop/workflows/` |

Run any workflow from the repo root:

```bash
python stepper/main.py run <workflow-name>
```
