# The Stepper UI

`stepper ui` serves a local web page where you can browse your flows, read run
reports (tiles, steps, screenshots, log) and start one run or several. Steps
stream onto the page as they finish. The page is for you alone: it listens on
this machine only and refuses anything that does not carry a one-time sign-in.

## Install

The UI needs three extra packages, grouped as the `ui` extra:

```bash
pipx install 'playwright-stepper-framework[ui]'    # from the package, `stepper` on your PATH
pip install 'playwright-stepper-framework[ui]'     # from the package, into a venv you manage
pip install -e '.[ui]'                             # from a checkout
```

With pipx, `stepper ui` and `stepper ui --install-launcher` work from any
terminal; run them in your project folder. After `pipx upgrade
playwright-stepper-framework`, run `stepper ui --stop` so the next start picks
up the new version.

Without them, `stepper ui` stops and prints that line.

## The browser notice

Web flows need a browser. When none is installed, the Flows page shows a notice
that says why, with an **Install browser** button. The button runs
`stepper install-browser` (the same command, with the Python that runs the UI),
and the page shows a progress bar until it ends. The installer's own output is
under **Installer log**, which is closed unless the install failed. **Dismiss**
removes the message once the browser is there. One install runs at a time; a
second press while one runs is refused. The button is a POST behind the same
one-time sign-in as every other action, and it takes no input: the command is
fixed. Quitting the server stops a running install.

## Start, open, stop

```bash
stepper ui                  # serve in this terminal and open the browser
stepper ui --no-browser     # serve, but do not open the browser
stepper ui --open           # open the running server; start one in the background if none runs
stepper ui --stop           # stop the running server
```

`python -m stepper ui ...` and `python stepper/main.py ui ...` do the same.

| Flag | Meaning |
|---|---|
| `--port N` | Port to listen on. Default: a free one. |
| `--max-parallel N` | Runs going at once, 1 to 8. Default 3. |
| `--no-browser` | Do not open the browser. |
| `--open` | Open the running server, or start one in the background. |
| `--foreground` | With `--open`: when none runs, serve in this process until it stops. |
| `--stop` | Stop the running server. |
| `--install-launcher` | Install a "Stepper" app that runs `stepper ui --open`. |
| `--uninstall-launcher` | Remove that app. |

`--open`, `--stop`, `--install-launcher` and `--uninstall-launcher` are
alternatives: use one at a time. The page also has a Quit button, which does
what `--stop` does.

Only one server runs per user. A second `stepper ui` prints
``stepper ui is already running; open it with `stepper ui --open` `` and exits 1.
`--open` is the command to bind to a key or a launcher: it is safe to run
whether or not a server is up. A server started this way writes its log to
`ui.log` beside the state file.

The server serves the project it was started in (see "Installed as a package:
your project folder" in the README): flows, `reports/` and `.env` come from
there.

So `stepper ui` and `--open`, run in a project folder (or with `STEPPER_HOME`
set), stop a running server that serves a different project, or none, and
start one for this project. A server that is running flows is left alone:
the command says so and exits 1, and you run it again once they finish or end
that server with `--stop`. Run outside any project, `--open` opens whatever
server runs. A server from another Stepper install (an older version, or one
`pipx upgrade` replaced) is always replaced.

## The state file

A running server records itself in `ui.json`, which `--open` and `--stop` read
to find it. It holds the process id, port, token, project and start time, and
is written readable by you alone (mode 0600). It is removed when the server
ends.

| Platform | Folder |
|---|---|
| macOS | `~/Library/Application Support/Stepper/` |
| Linux | `$XDG_CONFIG_HOME/stepper/`, or `~/.config/stepper/` when that is unset or not an absolute path |
| Windows | `%APPDATA%\Stepper\` |

## What the token protects

A run can execute code: a flow may start a browser, write files, call an
app's API, or (the mac domain) run AppleScript. So a page that starts runs
is a way to run code, and anything that could reach it could use it. Other
web pages in your browser can reach `127.0.0.1` too. Every request is checked:

- **Loopback only.** The server binds `127.0.0.1`. Other machines cannot
  connect.
- **Host check.** The `Host` header must be `127.0.0.1:<port>` or
  `localhost:<port>`; anything else is a 400. This stops DNS-rebinding, where a
  hostile site points its own name at your machine.
- **A one-time code in the URL.** `stepper ui` and `--open` open
  `http://127.0.0.1:<port>/?code=...`. The code works once and expires after
  two minutes. Redeeming it answers with a redirect to the same address
  without the code, and sets the session cookie. A used, expired or unknown
  code is a 403.
- **An HttpOnly, SameSite=Strict cookie.** The cookie (`stepper_ui`) holds the
  launch token. Page scripts cannot read it, and the browser does not send it
  on a request started by another site. A request without it is a 403.
- **An Origin check.** A `POST` (start a run, stop a run, check or save a
  flow, save, pause, resume or delete a schedule, delete a report, a screenshot or a flow, quit) must
  carry an `Origin` of the server's own address, or it is a 403.
- **Locked-down responses.** A Content-Security-Policy that allows only the
  page's own scripts and styles and forbids framing, `nosniff`, and no
  referrer.

The token is new every time the server starts. Closing the tab is safe: run
`stepper ui --open` for a new code. It is not a login for a shared machine:
anyone who can read `ui.json` as you can sign in as you.

## Runs, the queue and Stop

Pick flows on the Flows page and press Run. Each flow becomes a job. At most
`--max-parallel` jobs run at once; the rest wait their turn in the queue (up
to 50 waiting). The Live page shows queued and running jobs and their steps as they happen; a finished run stays two minutes, then its home is Reports.

Each job is a normal `stepper` run in its own process, so it writes the usual
`reports/<run_id>/` folder and shows on the Reports page like any other run.
Stop on a job ends that run and everything it started. Quitting the server
stops the runs it started.

Screenshots: a browser step saves one after it ends (`step_NN_<action>.png`).
On Live the panel beside the steps shows the newest; click a step to see its
own, and click it again or "Back to latest" to follow the run again. Click the
picture to open it full size. "Hide" folds the panel away, and the page
remembers that. A run report shows each step's screenshots when you open the step.

Two files in a run folder make this work:

- `progress.jsonl`: one line per step, appended the moment the step ends, in
  the same shape as a row of `results.json`. The page reads it while the run is
  going, and `read_run` falls back to it when a run was cut off before
  `results.json` was written.
- `launch.json`: written when a run opens its folder, with the tag the UI gave
  it (`STEPPER_RUN_TAG`). It is how the queue finds which folder belongs to
  which job.

## Run settings

How a flow runs from the UI is set in three layers; the later one wins, key
by key:

1. **Global** (the Settings page): defaults for every flow.
2. **This flow**: a flow's own settings, saved from its Run settings dialog
   with "Save as this flow's defaults". A flow with its own settings shows a
   chip on the Flows page; the Settings page lists them all, each with Clear.
3. **This run**: the Run settings dialog (the sliders button next to Run, or
   "Run selected with settings…"). Every field starts on "Keep: <value>" and
   says which layer that value comes from; only a field you change applies, to
   this run only. For several flows, a field where they differ says "Per flow"
   and each keeps its own unless you pick a value.

Plain Run uses Global and This flow. The settings are:

| Setting | Values | Built-in default |
|---|---|---|
| Browser | hidden (headless) / shown | hidden |
| Viewport | Desktop 1280×800, presets, or any `WxH[@mobile]`; for one run also "Phone, tablet and desktop" | 1280×800 |
| Healing | off, 1–3 attempts; use or ignore the heal cache | off, use cache |
| Screenshots | every step / failures only (failed or healed steps) | every step |
| Record video | off / on | off |
| Slow motion | 0–5000 ms between browser actions | the site's own |
| Variables | a JSON object of `{{name}}` values | none |

"Phone, tablet and desktop" starts three runs of the flow, one after another, at the sizes of
`run --viewports phone,tablet,desktop`. Live follows and stops each on its own, and the Compare
page takes them as one set. The flow really runs three times, so use one that only looks at
pages. It cannot be saved as a default, and a flow that opens no browser refuses it.

"Failures only" keeps a screenshot a step takes itself (`screenshot`,
`web_screenshot`) and the healer's annotated shots; only the automatic
after-every-step picture is skipped for a passed step. A green run then has
no picture on Live or on its Reports card.

They are saved in `run_settings.json` in the project folder (written only by
Stepper, under `run_settings.lock`). A file that cannot be read stops every UI
run with the reason and offers Reset on the Settings page; it never falls back
silently. The UI turns the merged settings into `stepper run` flags
(`--show`, `--viewport` or `--viewports`, `--heal`, `--no-heal-cache`, `--video`, `--slow-mo`,
`--screenshots`, `--vars`), so the child never reads the file, and the run's
`metadata.json` records what it ran with as `run_options` (shown on the Run
page). Schedules use Global and This flow too, always with the browser hidden.
`stepper run` and the MCP tools do not read the file: they take their own
options, so CI and agents stay reproducible.

Variables are plain text in the file, on the child's command line and in the
report: no passwords or tokens. Logins belong in the project's `.env`.

## Live and Reports views

**Live** shows queued and running runs; a finished run stays two minutes, then
Reports is its home. With one run it shows that run in full: steps, latest
screenshot and the log. With two or more it shows a banner (running, queued,
finished, failed, and steps done across the running runs) and one card per
run. A card opens `/live/<job_id>`, that run's own page, which follows only
that run; a finished card opens its report. A job id lives in the server's
memory, so after a restart `/live/<job_id>` is a 404 that points at Reports.

**Reports** opens with a banner for the last seven days (runs, pass rate over
finished runs, failed, the flows whose latest run failed, the last run) and a
grid of run cards grouped by day, 24 to a page. A failed run's card shows the
screenshot of the step that failed. `?view=list` is the older one-line list,
100 to a page, with a Delete button on each row. The banner follows the flow
filter, not the status one. `agent_api.list_runs` takes `offset` and `since`
and answers `total` and each run's `thumbnail`; `agent_api.run_summary` is the
banner.

**Compare** (`/compare`, linked from Reports and from each run) shows what a change
did: two runs of one flow, with new and fixed problems and the pictures side by
side. `/compare/file` is the same as one HTML file. See
[compare-runs.md](compare-runs.md).

## The launcher

`stepper ui --install-launcher` installs an app named Stepper, with the
Stepper icon, that runs `<this python> -m stepper ui --open` in the folder you
ran the install from. It uses the Python that ran the command, so install it
from the environment where Stepper is installed.

The macOS app runs `--open --foreground`: macOS ends every process an app
started once the app exits, so an app that started the server in the
background and left would leave a browser tab on a server that was already
gone. The app is the server instead. It stays in the Dock while the UI runs,
and quitting it stops the UI. If a UI is already running, it opens that one and
exits. After upgrading from 0.1.3 or earlier, run `stepper ui --install-launcher`
again so the app gets the new command.

`stepper ui` and `--open` stop a running UI that another Stepper started (another
version, or an environment `pipx upgrade` has replaced) and start their own: an
old server keeps answering after an upgrade, but its static files are gone and
the page comes up unstyled. A server started by hand on another port, before
0.1.4, is not in the state file and needs stopping by hand.

| Platform | What it makes | Where |
|---|---|---|
| macOS | `Stepper.app` | `~/Applications/` |
| Linux | `stepper.desktop`, plus its icon | `$XDG_DATA_HOME/applications/` (default `~/.local/share/applications/`), icon in `.../stepper/` |
| Windows | `Stepper.lnk` in the Start Menu, via PowerShell | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\` |

The macOS app is **unsigned**. The first time, Gatekeeper may refuse it:
right-click it in Finder, choose Open, and confirm. The icon is made with
`sips` and `iconutil`; without them the app installs without an icon.

`--uninstall-launcher` removes only what the installer made. If a file of
that name exists and is not ours, both commands leave it alone and say so.

## Schedules

The Schedules page lists each schedule with what it runs, when it runs next
and how its last run went (a link to that run's report). New schedule and Edit
open a form for the three kinds: daily, weekly on chosen days, or every N
hours. Pause removes the computer's job and keeps the schedule; Resume puts
it back. Delete asks first, then removes the job and the schedule. What a
schedule is and how the computer starts it: [schedules.md](schedules.md).

| Route | Method | What it does |
|---|---|---|
| `/schedules` | GET | the list |
| `/schedules` | POST | save a new schedule |
| `/schedules/new` | GET | the form |
| `/schedules/<id>/edit` | GET | the form for one schedule |
| `/schedules/<id>` | POST | save an edited schedule |
| `/schedules/<id>/pause` | POST | pause |
| `/schedules/<id>/resume` | POST | resume |
| `/schedules/<id>/delete` | POST | delete, after a confirmation |

An id that is not a schedule is a 404. A form the schedule store refuses
(a bad time, an unknown flow) is shown again with the reason, as a 400.

## Flow JSON and step detail

A flow's name on the Flows page opens `/flows/<name>`: the flow file as JSON,
with a step outline beside it, Fold steps and Copy. `#flow-step-N`
links to one step.

On a run's page each step row opens in place (`#step-N` links to it). An open
row shows the result, the error or the healed selector (was and now), the
output, the step's JSON as it ran and its screenshots; the same screenshots
glow in the rail beside the steps, and hovering either one points at the other.
The Flow JSON tab shows the whole flow as it ran, each step tagged with its
status. Steps a failed run never reached are listed as Not run.

The flow as it ran comes from `reports/<run>/flow.json`, which every run now
writes: `--vars` and `{{variables}}` filled in, `include` steps expanded, so
row N is step N. A run from before shows the flow file as it is now, with a
note. `results.json` rows also carry `healed_element` when a step healed.

**Secrets.** A string under a key like `password`, `token`, `api_key`,
`cookie` or `secret`, or an `input_value` on a step that mentions a password,
is masked (`stepper/engine/reporter/redact.py`). In `flow.json` it is masked on
disk, so a run's page has nothing to reveal. On the Flow page the file is
yours anyway: the value shows as dots with a Show button, and Copy keeps it
masked until shown. A bare `{{variable}}` is never masked. The mask is for
shared screens and screenshots, not access control.

## Editing a flow

**Edit** on a flow's page opens `/flows/<name>/edit`, where the JSON can be typed
in. The text is checked as you type: a broken line, or the step at fault, is
marked and named under the text, and Save stays off until the flow is valid.
Undo and Redo (Ctrl or Cmd+Z, with Shift to redo) cover every change, and Ctrl or
Cmd+S saves. Saving never runs the flow.

- **A flow that ships with Stepper opens as "Edit a copy"** and is saved under a
  new name in your project folder, because an update replaces the shipped file.
  Your own flows are saved in place.
- **A file that changed on disk is not overwritten.** The page keeps the version
  it opened (a hash of the file). If the file is different when you save, you
  can save yours as a new flow, load the version on disk, or keep editing.
- **The file is laid out again on save**: two-space JSON, with each step's
  `domain` written in.
- **Secrets** show as numbered masks until you press Show hidden values. Saving
  puts the real value back under the key it came from, and a flow that still
  holds a mask is refused.
- A flow that a schedule runs says so: its next run uses what you save.

### Adding a step from a form

The **Actions** panel on the right lists every action, the ones for this kind of
flow first. Search it, pick an action, fill in its fields and press **Add step**.

- **Where it goes**: click a line between two steps in the outline ("New step goes
  here"), or choose in **Where** above the button. A new step goes last until you do.
- **Changing a step**: click it in the outline and its form opens, with **Update
  step** and **Remove**. What the form has no field for, such as `when`, stays as it is.
- A step with an error is not added: the message is shown at the field it is about.
- "Values you can use here" names the flow's variables and what earlier steps store.
- The button at the panel's top collapses it to a strip; the browser remembers that.
- Steps nested inside another step are edited in the JSON.

The form only writes into the text beside it. Nothing reaches the file until you save.

## Deleting

Reports, screenshots, saved flows and schedules each have a Delete button.
Every one is a POST that first shows a page naming what will go ("This cannot
be undone"); the delete happens only when you confirm.

| Button | Where | Route (POST) | Deletes |
|---|---|---|---|
| Delete selected | Reports | `/reports/delete` | the chosen runs' folders, 1 to 200 |
| Delete | a run's page, or its row | `/runs/<run_id>/delete` | that run's whole folder |
| Delete | beside a screenshot | `/runs/<run_id>/screenshots/<name>/delete` | that one file |
| Delete | a flow's row | `/flows/<name>/delete` | a flow saved in your project folder |
| Delete | a schedule | `/schedules/<id>/delete` | the schedule and its OS job |

Only your project's `reports/` and flows can be reached. These are refused,
with the reason on the page:

| Refused | Status | Why |
|---|---|---|
| a run that is still running | 409 | its folder is being written |
| a flow a schedule uses | 409 | the schedule would fail; remove it from the schedule first |
| a flow that ships with Stepper, or a flow that is a symbolic link | 403 | only plain files in your project folder |
| a name or id that is not one, a run or screenshot reached through a symbolic link, or a path outside the project | 400 | nothing is touched |
| a run, screenshot, flow or schedule that is not there | 404 | |

Each refusal is shown as soon as Delete is pressed on the row: the confirmation
page only appears for an item that can be deleted.

Deleting several runs where some are refused deletes the rest and shows both
lists (409). `stepper delete run|screenshot|flow` does the same from the
command line, with `--yes` in place of the confirmation page.
