# Install a "Stepper" app launcher with icon B on macOS, Linux and Windows

Type: task
Status: resolved
Blocked by: 09
Test first: yes
Level: 3
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_5_open_stepper_like_an_app.py -q
Touches: stepper/ui/launcher.py, stepper/ui/static/, stepper/cli.py, stepper/tests/unit/test_ui_launcher.py, stepper/tests/unit/test_ui_server.py

`stepper ui --install-launcher` installs an app that runs `stepper ui --open` with one
click; `--uninstall-launcher` removes it. Level 3: it writes into and deletes from the
user's home folder, so it must touch only what it made.

**Icons** (committed, built once)
- Render `stepper/ui/static/icon.svg` (icon B, from ticket 04) to the new
  `stepper/ui/static/icon-1024.png` (new), 1024×1024 RGBA with a transparent corner, once,
  by hand, with Playwright (already a dependency) and the prebuilt Chromium:
  `sync_playwright()`, `chromium.launch(executable_path=os.environ["BROWSER_EXECUTABLE_PATH"])`
  (`/opt/pw-browsers/chromium` here), a page with a 1024×1024 viewport whose body
  (margin 0, transparent) holds the SVG as a 1024×1024 `<img>` (a base64 `data:` URI), then
  `page.screenshot(path=..., omit_background=True)`. Run exactly so while planning: it
  wrote a 1024×1024 RGBA PNG with corner pixel `(0, 0, 0, 0)` (map.md § Decisions so far,
  with the Playwright source). No SVG renderer exists otherwise here. The one-off snippet is
  not committed; the PNG is.
- Write the new `stepper/ui/static/stepper.ico` (new) from that PNG with Pillow, sizes 16, 32,
  48 and 256.
- Neither is generated at runtime; package data from ticket 04 already ships `static/*.png`
  and `static/*.ico`.

**The new `stepper/ui/launcher.py` (new)**
- `build_launcher(system, dest, *, python, workdir) -> list[Path]` writes files into `dest`
  and runs nothing:
  - `Darwin` (all new files): `Stepper.app/Contents/Info.plist` (with `plistlib`: `CFBundleName` Stepper,
    `CFBundleIdentifier` `io.github.hamilton-sky.stepper`, `CFBundlePackageType` APPL,
    `CFBundleExecutable` Stepper, `CFBundleIconFile` Stepper), an executable
    `Contents/MacOS/Stepper` shell script that `cd`s to `workdir` and `exec`s
    `<python> -m stepper ui --open` (each value through `shlex.quote`), and
    `Contents/Resources/icon-1024.png`, all new.
  - `Linux`: `stepper.desktop` with `Type=Application`, `Name=Stepper`, `Exec=` the python
    and its arguments quoted by the desktop entry rules (map.md § Decisions so far),
    `Path=<workdir>`, `Icon=<absolute path of the installed png>`, `Terminal=false`,
    `Categories=Development;`.
  - `Windows`: `stepper.ico` and `install-shortcut.ps1`, a PowerShell script that creates
    the `.lnk` with `WScript.Shell`: `TargetPath` the `pythonw.exe` beside `python`
    (`python` itself when there is none), `Arguments` `-m stepper ui --open`,
    `WorkingDirectory` `workdir`, `IconLocation` `<ico>,0`. Single quotes doubled in every
    PowerShell string.
- `install_launcher() -> int` picks `platform.system()`, `python = sys.executable`,
  `workdir` = `project.find_project()` or the current folder. It builds into the real place:
  `~/Applications` (then `sips`/`iconutil` make `Stepper.icns` from the PNG into a temp
  `.iconset` with the ten file names in map.md, when both commands exist; otherwise it
  says the app has no icon); `$XDG_DATA_HOME/applications` (default
  `~/.local/share/applications`) with the PNG at `$XDG_DATA_HOME/stepper/icon-1024.png`;
  the Start Menu `Programs` folder under `%APPDATA%`, by running the `.ps1` with
  `powershell -NoProfile -ExecutionPolicy Bypass -File`. It prints what it installed.
- Before overwriting or deleting, it checks the target is ours: the `.app`'s
  `CFBundleIdentifier`, the `.desktop` file's `X-Stepper-Launcher=1` line, or the `.lnk`
  name in its own folder. Anything else it leaves alone, and the exit code is 1 with a
  message. `uninstall_launcher()` removes exactly what `install_launcher()` made.

**`stepper/cli.py`** — `--install-launcher` / `--uninstall-launcher` call these instead of
ticket 09's "not available yet".

**`stepper/tests/unit/test_ui_server.py`** — remove `test_the_launcher_flags_are_not_available_yet`:
it pins ticket 09's "not available yet" placeholder (exit 2) that this ticket replaces. The
flags' new behaviour is covered in `test_ui_launcher.py`.

Tests go in the new `stepper/tests/unit/test_ui_launcher.py` (new). They build each
platform into `tmp_path`, and run `install_launcher`/`uninstall_launcher` with `HOME` and
`XDG_DATA_HOME` pointed at `tmp_path` on Linux only.

## Not in this ticket

- Code signing or notarising the macOS app: not planned; an unsigned `.app` that runs a
  script opens after the user allows it once.
- Starting the server: ticket 09's `stepper ui --open` is what the launcher runs.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_launcher.py -q` passes, showing that for
  `Darwin` the plist parses with the five keys above, `Contents/MacOS/Stepper` is
  executable and names the python, `-m stepper ui --open` and the workdir.
- In the same file: for `Linux` the `.desktop` file has `Type`, `Name`, `Exec`, `Path`,
  `Icon` (absolute) and quotes a python path holding a space and a `$`; for `Windows` the
  `.ps1` names `pythonw.exe`, `-m stepper ui --open`, the `.ico` with `,0`, and a workdir
  holding a `'` is doubled.
- In the same file: `icon-1024.png` is 1024×1024 RGBA, and `stepper.ico` holds 16, 32, 48
  and 256; on Linux install then uninstall leaves the fake home as it was, and an unrelated
  `stepper.desktop` already there is neither overwritten nor removed.
- `pyrepnix check` exits 0 and prints `0 new`. Every severity counts (spec.md § Decisions):
  `import subprocess` and the `sips`, `iconutil` and `powershell` calls (B404, B603, B607)
  each carry `# nosec <id> - <reason>` on their line.

```check
$ python3 -m pytest stepper/tests/unit/test_ui_launcher.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 5; § Interfaces (`stepper/ui/launcher.py`, new here)
- map.md § Decisions so far (bundle keys, iconset names, desktop entry quoting, shortcut properties)

## Answer

**Built**: `stepper/ui/launcher.py` (new: `build_launcher`, `install_launcher`, `uninstall_launcher`), `stepper/ui/static/icon-1024.png` and `stepper.ico` (new; rendered once with Playwright + /opt/pw-browsers/chromium, 1024x1024 RGBA, corner `(0, 0, 0, 0)`; ico 16/32/48/256 via Pillow), `stepper/cli.py` (`cmd_ui` calls the launcher), `stepper/tests/unit/test_ui_launcher.py` (new, committed failing first).

**Proof**: `python3 -m pytest stepper/tests/unit/test_ui_launcher.py stepper/tests/unit/test_ui_server.py -q` printed `20 passed`. `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0. Acceptance story 5 file: `14 passed`.

**Decisions**: `build_launcher` takes an optional `icon=` (Linux `Icon=` path; default `<dest>/../stepper/icon-1024.png`). Windows files go to `%APPDATA%\Stepper`; the `.lnk` counts as ours only when `install-shortcut.ps1` is in that folder. The pythonw-or-python choice is made inside the `.ps1` (`Test-Path`), so it works for a path not present at build time. Linux uninstall removes `stepper/` only when empty and leaves `applications/`.

**Shortcuts taken**: macOS and Windows install paths are not run on this host (Linux only); they are covered through `build_launcher` only. `Exec` quoting escapes `\`, `"`, backtick and `$` once, as map.md says, without the second string-level backslash doubling, so a literal backslash in a python path is untested.

**For later tickets**: Extra file: stepper/tests/unit/test_ui_server.py - removed `test_the_launcher_flags_are_not_available_yet`, which pinned the old stub (exit 2).

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: stepper/tests/unit/test_ui_launcher.py: @pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
skip: stepper/tests/unit/test_ui_launcher.py: @pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
skip: stepper/tests/unit/test_ui_launcher.py: @pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
if a finding is intended, the ticket needs a line like: Floor: allow <category>

**Review fixes** (round 1): the floor guard flagged three `skipif(not LINUX)` marks in `test_ui_launcher.py`. Removed them and the `LINUX` constant; those three tests now `monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")` so they run on every host with HOME and XDG_DATA_HOME in `tmp_path`, and none is skipped. Dropped the then-unused `sys` and `pytest` imports. Proof: `pytest test_ui_launcher.py test_ui_server.py -q` printed `20 passed`; acceptance story 5 `14 passed`; `pyrepnix --no-color check` printed `0 new`.

## Review findings (round 2, footprint check)

the build changed paths outside the ticket's `Touches:` line (stepper/ui/launcher.py stepper/ui/static/ stepper/cli.py stepper/tests/unit/test_ui_launcher.py): stepper/tests/unit/test_ui_server.py. tickets run side by side because their Touches do not overlap, so change only what Touches names. if the ticket cannot be done inside it, say so in the Answer and stop: the plan has to change, not the footprint. one file the ticket truly needs (a test that pins the old behaviour, a generator) may be named in the Answer as `Extra file: <path> - <why>`, when it is the only one

## Answer (round 3, after the plan repair)

**Built**: no new files. The launcher, icons, CLI wiring and tests were already committed (rounds 1 and 2). This round only added B607 to the three `subprocess.run` nosec comments in `stepper/ui/launcher.py` (`# nosec B603,B607 - ...`), as the Done when names B404, B603 and B607.

**Proof**: `python3 -m pytest stepper/tests/unit/test_ui_launcher.py stepper/tests/unit/test_ui_server.py -q` printed `20 passed`. `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0. Acceptance story 5: `14 passed`. `grep nosec stepper/ui/launcher.py` shows B404 on the import and B603,B607 on the sips, iconutil and powershell calls.

**Decisions**: unchanged from the earlier answer (`icon=` keyword on `build_launcher`; Windows files in `%APPDATA%\Stepper`).

**Shortcuts taken**: unchanged: macOS and Windows install paths run only through `build_launcher`; a literal backslash in a python path is untested in `Exec`.

**Review fixes**: round 1 skipifs removed earlier. Round 2 (footprint): the stub test in `test_ui_server.py` had to go; the repaired plan now lists that file in `Touches:`, so it is no longer an extra file.

**For later tickets**: none.
