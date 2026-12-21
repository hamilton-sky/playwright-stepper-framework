## Where a new site goes

A user's app is **theirs**, so its POMs, glue and flows go in **their** project
folder, never inside Stepper. The framework's own `poms/<site>/` and
`stepper/sites/<site>/` hold only the demo sites that ship with Stepper.

Decide before writing the first file:

| Situation | Write the site to |
|---|---|
| A project folder is in effect: `STEPPER_HOME` is set, or a `stepper.toml` is at or above the working directory | `<project>/sites/<site>/` |
| Stepper is pip-installed (no `pyproject.toml` beside the `stepper` package) and there is no project | Nowhere yet. Ask for one: `stepper init <folder>`, then work from inside it |
| Working in this repository with no project, and the user is adding a **demo site to Stepper itself** | `poms/<site>/` + `stepper/sites/<site>/` (the in-repo layout) |
| Working in this repository with no project, and it is the user's own app | Ask where their testing repo is, and `stepper init` there (it is safe on an existing folder: it never overwrites) |

Find the project the same way the engine does:

```bash
python -c "from stepper.bootstrap.project import find_project; print(find_project())"
```

### The project layout

One self-contained folder per site (`docs/adding-your-app.md`, "In a project folder"):

```
<project>/sites/<site>/
├── __init__.py
├── config.py          # load_settings(); reads <SITE>_* from <project>/.env
├── poms/              # page objects: subclass poms.shared.base_page.BasePage
│   ├── __init__.py
│   ├── base_page.py
│   └── <page>_page.py
├── pages/             # glue: PageModule + GlueAction
│   ├── __init__.py
│   └── <group>_action.py
├── register.py
└── workflows/<flow>.json
```

What changes from the in-repo layout:

- **Imports inside the site are relative.** The folder loads as
  `stepper_project.sites.<site>`: `register.py` says
  `from .pages.login_action import ...`, glue says
  `from ..poms.login_page import LoginPage` and `from ..config import load_settings`.
  `stepper.*` and `poms.shared.*` (base page, `Locator`, config loader) import as usual.
  Never write `from poms.<site>...` or `from stepper.sites.<site>...` for a project site.
- **The site name must not be a shipped one** (`saucedemo`, `openlibrary`,
  `phptravels`, `ti`, `pathly`): a project `register.py` under a shipped name is
  skipped with a warning.
- **Credentials go in `<project>/.env`**, never in the files.
- **Discovery traces** (`/discover-site`) go in `<project>/.stepper/`.

Every other rule — the Locator rule, `_build_pom(page=, resolver=, behaviour=)`,
declared `params`, failing a step that did not act — is the same in both layouts.

### Check it landed

From the project folder (or with `STEPPER_HOME` set):

```bash
stepper list                 # the site appears under its own name
stepper validate <flow>      # valid
git -C <stepper checkout> status --short   # nothing new inside Stepper
```
