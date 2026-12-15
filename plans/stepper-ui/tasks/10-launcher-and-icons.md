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

## Review findings (round 1, pair review)

Range reviewed: d0f24b2..84f9095 (END = HEAD, nothing later skipped). I did not read any ## Answer. Inputs probed as a hostile caller: workdir (cwd or find_project), python path (sys.executable), HOME, XDG_DATA_HOME, APPDATA, and the pre-existing target files. My probe left two temp dirs under /tmp; the repo was not touched.

QUALITY
1. major stepper/ui/launcher.py:93 (_ps) and the WorkingDirectory/python lines: PowerShell treats the curly single quotes U+2018, U+2019, U+201A and U+201B as quote characters, so doubling only ASCII `'` does not keep a string closed. I ran build_launcher("Windows", ..., workdir="C:\a’; calc; ‘b") and it wrote `$link.WorkingDirectory = 'C:\a’; calc; ‘b'`, which PowerShell reads as a closed string, then `calc`, then a new string. A folder named by the attacker (a cloned repo) runs code under -ExecutionPolicy Bypass when the user installs from it. The same applies to a plain folder like "John’s project", which just breaks the install. Also the .ps1 is written as BOM-less UTF-8, which Windows PowerShell 5.1 reads as ANSI, so any non-ASCII path is mangled. Double every one of the four quote characters in _ps, and write the script with a UTF-8 BOM (encoding="utf-8-sig"). Add a test with a curly quote in workdir. (rule: no rule - general correctness / the ticket's "single quotes doubled in every PowerShell string")
2. major stepper/ui/launcher.py:75-77 (Linux entry): workdir and python are written raw into `Path=` and `Icon=`, and a newline in a value is not escaped. Probe: workdir "/tmp/x\nExec=/bin/evil" produced a second `Exec=/bin/evil` line in stepper.desktop. A directory name with a newline can therefore add or override keys, including Exec. _exec_arg quotes a newline but does not escape it, so python is also affected. Escape values by the desktop-entry string rules (\\, \n, \t, \r) for Path and Icon, and for newline/CR inside Exec arguments, or refuse an install when a control character is present. Add a test. (no rule - general correctness / injection into a generated file)
3. minor stepper/ui/launcher.py:208-215 (Linux uninstall): when stepper.desktop is absent it still unlinks `$XDG_DATA_HOME/stepper/icon-1024.png` and rmdirs the folder. Install also overwrites that PNG without checking it, so a file the user keeps there is clobbered or deleted. The ticket says it must touch only what it made. Only remove the icon when the entry was ours (or the icon matches the shipped PNG), and do not overwrite an existing, different icon. (no rule - ticket's "touch only what it made")
4. minor stepper/ui/launcher.py:228-239 (Windows): the "ours" test is the existence of install-shortcut.ps1, and install writes that script before it checks that powershell exists. A failed install therefore leaves the marker, and a later uninstall deletes whatever `Stepper.lnk` is there, including a user's own. Look up powershell before building, and consider checking the .lnk target or the ps1 contents. (no rule - general correctness)
5. minor stepper/ui/launcher.py:149-152, 190-192 (macOS): shutil.rmtree(app, ignore_errors=True) hides a failed removal and goes on to write into the old bundle. If ~/Applications/Stepper.app is a symlink, install silently writes through it and uninstall raises a traceback from rmtree instead of exiting 1. Check is_symlink() and refuse, or report an rmtree error as exit 1. (rule: docs/statuses-and-exit-codes.md: a step that could not do its job reports failed, never a silent pass)
6. minor stepper/tests/unit/test_ui_launcher.py: only the Linux install/uninstall and refuse paths run. The macOS and Windows ownership checks (_mac_ours, the lnk check) and the Darwin/Windows refuse paths have no test, nor does a relative APPDATA (it would write relative to cwd; _windows_dirs should require an absolute path as _data_home does). Add refuse-path tests for both, using tmp_path and monkeypatching platform.system. (no rule)

Checked and fine: the subprocess import and each call carry their nosec line with a reason; the icons are covered by the existing package-data globs; the removed stub test is replaced by test_the_cli_flags_run_the_launcher; the Darwin script uses shlex.quote; a relative XDG_DATA_HOME is ignored; the plist is built with plistlib. The 7 unit tests pass.

STATUS: fail
EVIDENCE: python3 -m pytest stepper/tests/unit/test_ui_launcher.py -q printed "7 passed in 0.05s"; a python probe of build_launcher printed a stepper.desktop with a second `Exec=/bin/evil` line for a newline in workdir, and a .ps1 line `$link.WorkingDirectory = 'C:\a’; calc; ‘b'` for curly quotes in workdir.
REVIEW: FAIL

SPEC
- Done when 1 (Darwin: plist five keys, executable MacOS/Stepper naming python, `-m stepper ui --open`, workdir): MET - python3 -m pytest stepper/tests/unit/test_ui_launcher.py -q printed "7 passed"; test_darwin_bundle asserts all of it.
- Done when 2 (Linux .desktop keys, absolute Icon, quoted space and $; Windows .ps1 pythonw.exe, args, ico ,0, doubled '): MET - same run, 7 passed; test_linux_desktop_entry_quotes_a_space_and_a_dollar and test_windows_script cover it.
- Done when 3 (icon 1024 RGBA, ico 16/32/48/256, Linux install then uninstall leaves home as was, foreign stepper.desktop untouched): MET - same run; PIL printed (1024, 1024) RGBA corner (0, 0, 0, 0) and ico sizes {16, 32, 48, 256}; the install/uninstall and foreign-file tests pass.
- Done when 4 (pyrepnix check exits 0, 0 new, nosec on subprocess import and sips/iconutil/powershell calls): MET - `pyrepnix --no-color check` printed "healthy - 60 findings (0 new, 60 in baseline, 3 resolved)", exit=0; launcher.py carries `# nosec B404` on the import and `# nosec B603,B607 - <reason>` on all three subprocess.run lines.
- scope: OK - range d0f24b2..84f9095 (END = newest commit touching the ticket, which is HEAD) changes launcher.py, the two icons, test_ui_launcher.py, cli.py and test_ui_server.py, all named in Touches (test_ui_server.py is now listed there, so the round-2 footprint finding no longer applies); plus plans/stepper-ui/map.md and learnings.md, which are plan bookkeeping, not code. Nothing else changed. No later commits are excluded.
- test first: OK - a023d6b added test_ui_launcher.py alone, before the production code; its tests import stepper.ui.launcher, which did not exist, so they fail without the change.

Notes (no blocking finding):
- The removed test_the_launcher_flags_are_not_available_yet pinned the placeholder this ticket replaces; test_the_cli_flags_run_the_launcher replaces it with Linux patched and HOME/XDG_DATA_HOME in tmp_path, so it does not touch the real home. No test skips. (no rule)
- Windows ownership check is "install-shortcut.ps1 present in %APPDATA%\Stepper", which matches the ticket's "the .lnk name in its own folder" closely enough; macOS and Linux checks follow the ticket exactly. (no rule)
- The macOS and Windows install/uninstall paths, and the sips/iconutil/powershell calls, cannot run on this Linux host; only build_launcher output for them is tested, as the ticket specifies.
- The reviewer's prompt held no Answer text; the ticket was read at 271c9be with the Answer cut off. The ticket's own "Review findings" sections for rounds 1 and 2 were read; both are addressed in the code at HEAD.

LEVEL: 3

STATUS: done
EVIDENCE: python3 -m pytest stepper/tests/unit/test_ui_launcher.py -q printed "7 passed in 0.06s"; pyrepnix --no-color check printed "0 new, 60 in baseline" and exited 0.
REVIEW: PASS

## Answer (round 4, pair review fixes)

**Built**: `stepper/ui/launcher.py` and `stepper/tests/unit/test_ui_launcher.py` only (failing tests committed first as `test(stepper-ui): 10 failing test`).

**Proof**: `python3 -m pytest stepper/tests/unit/test_ui_launcher.py stepper/tests/unit/test_ui_server.py -q` printed `28 passed` (5 of the 8 new tests failed before the fix). `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0. Acceptance story 5: `14 passed`.

**Decisions**: n/a.

**Shortcuts taken**: macOS and Windows install paths still run only through `build_launcher` and the refuse paths; sips, iconutil and powershell are not run here. A python path with a line break is refused on Linux (exit 1) rather than escaped, since `Exec` has no escape for it.

**Review fixes**: (1) `_ps` doubles all four curly single quotes as well as `'`; the `.ps1` is written as UTF-8 with BOM; test added. (2) `Path=` and `Icon=` escape `\`, newline, CR and tab; a line break in the python path is refused; tests added. (3) Linux install refuses to overwrite an icon that differs from the shipped one unless the entry is ours; uninstall removes the icon only when the entry was ours or the icon equals the shipped PNG; test added. (4) Windows looks up powershell before writing any file, so a failed install leaves no marker; test added. (5) macOS install and uninstall refuse a symlinked `Stepper.app` and report an rmtree failure as exit 1. (6) Added refuse-path tests for macOS (foreign, symlink) and Windows (foreign lnk), a macOS ours-removal test, and a relative-APPDATA test; `_windows_dirs` now ignores a relative APPDATA.

**For later tickets**: none.
