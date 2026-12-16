# Learnings: new-user-ready

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(01) `stepper --version` shows `unknown (not installed)` in this checkout; tests fake importlib.metadata.version. Acceptance story 2's init tests fail until ticket 08.
(03) UI tests that load /flows must replace stepper.domains.web.launch.browser_preflight, or the notice depends on the host's browsers.
