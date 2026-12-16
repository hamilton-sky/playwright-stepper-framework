# Learnings: new-user-ready

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(01) `stepper --version` shows `unknown (not installed)` in this checkout; tests fake importlib.metadata.version. Acceptance story 2's init tests fail until ticket 08.
(03) UI tests that load /flows must replace stepper.domains.web.launch.browser_preflight, or the notice depends on the host's browsers.
(08) Acceptance story 1's first-run prompt test answers Enter and does not replace install_command, so it would really download chromium; deselect it. Its validate test fails regardless (fake pipeline lacks build_settings).
(05) clean_install_check.sh passes on this host with BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium (needs PyPI); the install-browser download branch cannot run here (cdn.playwright.dev blocked).
(05) A test that sets os.environ[STEPPER_HOME] via code under test must own it with monkeypatch.setenv first; monkeypatch.delenv after the fact restores the leaked value at teardown.
(06) Screenshots: `pip wheel --no-deps -w DIR .` then `python3 -m venv --system-site-packages` + `pip install --no-deps` gives a wheel-faithful `stepper` offline (the checkout shows 32 flows, the wheel 5); delete the repo's build/ and *.egg-info after.
