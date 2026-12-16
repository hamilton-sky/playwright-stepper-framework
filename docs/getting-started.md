# Getting started

This guide takes you from nothing installed to a passing run and a report you can read.
It takes a few minutes. You need Python 3.10 or newer and `pipx` (or `pip`).

## 1. Install

```bash
pipx install 'playwright-stepper-framework[ui]'
```

pipx puts `stepper` on your PATH in its own environment, so there is nothing to activate.
The `ui` extra is for the local web page in step 6.

If you prefer `pip`, use a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install 'playwright-stepper-framework[ui]'
```

Check it works:

```bash
stepper --version
```

It prints `stepper` and the installed version, for example `stepper 0.1.5`.

## 2. Make a project folder

Everything that is yours (logins, flows, reports) lives in a project folder, not in the package.

```bash
stepper init ~/my-tests
```

This makes `stepper.toml`, `.env`, `reports/`, `artifacts/`, `sites/` and `domains/`. It also
writes a small example: a page in `examples/hello.html` and a flow in
`domains/web/workflows/hello_stepper.json`. It never overwrites a file you already have.

At a terminal, `init` asks whether to install the browser now. Answer it up front instead:

```bash
stepper init ~/my-tests --browser      # install the browser after making the project
stepper init ~/my-tests --no-browser   # do not install it, and do not ask
```

## 3. Install the browser

Web flows need a browser. One command installs chromium with the Python that runs Stepper,
so no `playwright` command on your PATH is needed:

```bash
stepper install-browser
```

If you already have a chromium or Chrome, point Stepper at it instead. Then
`stepper install-browser` has nothing to do:

```bash
export BROWSER_EXECUTABLE_PATH=/path/to/chromium
```

## 4. Run the first flow

```bash
cd ~/my-tests
stepper run hello_stepper
```

The flow opens the example page, types a name, presses a button and checks the greeting.
It needs no network and no account. It ends with:

```
Result: 5/5 passed  (0 failed)
```

The report is in `reports/<run_id>/`. Its folder name starts with the date and time and
holds the flow's name.

## 5. Read a report

List your runs, or open one:

```bash
stepper runs
stepper runs <run_id>
```

Each run folder holds `summary.json`, `results.json`, `step_timings.json`, `screenshots/`
and `logs/run.log`. When a step fails, start with `logs/run.log`, then the screenshot of
that step.

## 6. Open the UI

```bash
stepper ui
```

This serves a page on this machine only and opens it in your browser. Run it inside your
project folder: the page shows that project's flows and reports.

If the browser is missing, the Flows page shows a notice with an **Install browser** button.
It runs the same install as `stepper install-browser`.

On the Flows page, press **Run** next to `hello_stepper`.

![The Flows page: summary tiles and the flow list, with hello_stepper as the last run, passed.](images/getting-started-flows.png)

You land on **Live**. The steps tick over as they finish, with the latest screenshot and the
log. A finished run stays there for two minutes.

![The Live page: hello_stepper passed, all five steps green, the example page in the latest screenshot.](images/getting-started-live.png)

**See the report** opens the run page: the totals, each step and its screenshots.

![The run report for hello_stepper: 5 passed, 0 failed, 100 percent, with the step table and screenshots.](images/getting-started-report.png)

Stop the page with `stepper ui --stop`.

## 7. Write your own flow

Copy the example and change it:

```bash
cp domains/web/workflows/hello_stepper.json domains/web/workflows/my_flow.json
```

Each step names one block, such as `navigate`, `fill` or `click`. To find blocks and check
your flow without a browser:

```bash
stepper book start-here        # how to build a flow
stepper blocks click           # search the blocks by word
stepper validate my_flow       # check it; exits 1 if it is invalid
stepper run my_flow
```

## Where to go next

- [docs/ui.md](ui.md): the UI in full, including security and the launcher.
- [docs/adding-your-app.md](adding-your-app.md): point Stepper at your own app.
- [CHANGELOG.md](../CHANGELOG.md): what changed in each release.
