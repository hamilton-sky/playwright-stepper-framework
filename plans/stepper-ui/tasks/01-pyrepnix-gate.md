# Configure pyrepnix with ruff and bandit and baseline the existing code

Type: task
Status: resolved
Blocked by: —
Test first: no
Level: 3
Floor: allow config
Touches: pyproject.toml, .pyrepnix-baseline.json

Level 3 because the baseline decides what the gate lets through (and
`.pyrepnix-baseline.json` is on commands.md's `Sensitive:` line). The brief (Decided) adds pyrepnix as a gate check, with ruff for lint and bandit for code
security, and a baseline written once for the existing code so only new findings fail.
commands.md's `Security:` line runs `pyrepnix check` after every ticket, so this lands
first and before any new code: a baseline written later would swallow the feature's own
findings.

In `pyproject.toml`:
- a `lint` extra: `lint = ["ruff>=0.6", "bandit>=1.8"]`, next to the other extras. pyrepnix
  counts a tool only when the project declares or uses it; ruff merely on PATH does not count.
- `[tool.ruff]` with `extend-exclude = ["plans"]`, and `[tool.ruff.lint]` with
  `select = ["E9", "F"]`. Why so narrow: spec.md § Decisions, "Lint rules" — pyrepnix
  fingerprints findings by line, so a wide rule set fails the gate on old findings that an
  edit merely moves.
- `[tool.bandit]` with `exclude_dirs = ["plans"]` and `skips = ["B101"]` (every pytest
  `assert` would otherwise be a finding: 2781 of the 2928 entries, and one more per new
  test assert). spec.md § Decisions, "Bandit skips B101".
- `[tool.pyrepnix]` with `severity-threshold = "info"` (every new finding fails the gate,
  bandit LOW included, so the exit code and the printed `N new` agree: spec.md
  § Decisions, "Every severity counts") and `[tool.pyrepnix.categories]`:
  `lint = "required"`, `"code-security" = "required"`, and every other category `"off"`
  (`types`, `format`, `tests`, `coverage`, `dead-code`, `duplication`, `security`,
  `property-testing`, `architecture`, `secrets`, `licenses`, `documentation`, `release`,
  `ci`, `package-health`). `tests` off matters: the gate already runs the suite, and
  pyrepnix would run it again; `package-health` would error on the missing `twine`.
- A comment above each section saying why, in the file's own style.

Then run `pyrepnix check --write-baseline` once and commit the new baseline file it writes,
`.pyrepnix-baseline.json` (147 entries, measured on a copy of this repo with exactly this
configuration). Never rewrite it in a later ticket.

## Not in this ticket

- Fixing any existing finding: the baseline records them. Ticket 02 deals with the ones in
  `stepper/agent_api.py` because its edit would move them.
- Adding ruff or bandit to CI: not asked for; the flow's gate runs it.

## Done when

- `pyrepnix audit` lists Linting as ruff and Source code security as bandit.
- `pyrepnix check` exits 0 and prints `0 new`.
- `python3 -c "import tomllib;c=tomllib.load(open('pyproject.toml','rb'));print(c['tool']['ruff']['lint']['select'], c['tool']['pyrepnix']['categories']['tests'], c['tool']['pyrepnix']['severity-threshold'])"` prints `['E9', 'F'] off info`.
- All existing tests still pass: `python3 -m pytest stepper/tests/unit/test_packaging.py -q`.

```check
$ pyrepnix --no-color audit
prints Bandit (required)
$ pyrepnix --no-color check
prints 0 new
$ python3 -c "import tomllib;c=tomllib.load(open('pyproject.toml','rb'));print(c['tool']['ruff']['lint']['select'], c['tool']['pyrepnix']['categories']['tests'], c['tool']['pyrepnix']['severity-threshold'])"
prints ['E9', 'F'] off info
$ python3 -m pytest stepper/tests/unit/test_packaging.py -q
prints passed
```

## Reference

- spec.md § Decisions ("Lint rules", "Bandit skips B101")
- map.md § Decisions so far (the pyrepnix facts and the measurement)
- the installed pyrepnix: /usr/local/lib/python3.13/site-packages/pyrepnix/config/settings.py (read-only)

## Answer

**Built**: `pyproject.toml` (new `lint` extra; `[tool.ruff]`, `[tool.ruff.lint]`, `[tool.bandit]`; the existing `[tool.pyrepnix]` table extended, not duplicated, with `severity-threshold = "info"` and all 17 categories: lint and code-security required, the rest off); `.pyrepnix-baseline.json` (new, written once by `pyrepnix check --write-baseline`).

**Proof**:
- `pyrepnix --no-color audit`: `Linting Ruff (required)`, `Source code security Bandit (required)`.
- `pyrepnix --no-color check`: exit 0, `Result: healthy — 63 findings (0 new, 63 in baseline, 0 resolved)`.
- tomllib one-liner printed `['E9', 'F'] off info`.
- `python3 -m pytest stepper/tests/unit/test_packaging.py -q`: `25 passed`.

**Decisions**: `lint` extra not added to `all` (ticket silent; it is a dev tool, not a runtime feature). Existing `[tool.pyrepnix]` extended in place (a second header would not parse).

**Shortcuts taken**: none.

**For later tickets**: the baseline holds 63 findings on this checkout, not the 147 the ticket measured on a copy (the copy likely had more files, e.g. other trees). The count is what pyrepnix wrote here, and `0 new` holds. Ticket 02's mention of baselined findings in `stepper/agent_api.py` is unverified against the 63; check with `pyrepnix check --details`.
