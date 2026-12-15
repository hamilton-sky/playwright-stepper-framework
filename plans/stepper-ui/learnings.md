# Learnings: stepper-ui

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(01) pyrepnix check --write-baseline wrote 63 findings here, not 147; ruff cache (.ruff_cache) is untracked and not git-ignored.
(02) Bandit reports a multi-line call at its first line, so `# nosec B603` goes on the `subprocess.run(` line itself; pyrepnix then prints 0 new, 3 resolved.
(03) Unit tests that start real runs: set STEPPER_HOME to project.init_project(tmp_path) via monkeypatch; agent_api.start_run/find_run then read that project's reports/. Don't import subprocess in tests (B404 LOW).
(03) Two same-flow runs in one second used to share a run folder (exists() then mkdir); the claim is now an atomic mkdir, so tag lookups via launch.json are reliable.
(04) A TestClient keeps the cookie a 303 sets, so test a reused code with a fresh client; ServerErrorMiddleware is outside add_middleware, so the 500 handler must add security headers itself.
(05) A TestClient app with no STEPPER_HOME in a source checkout reads the checkout's own reports/ (gitignored); page tests set STEPPER_HOME to a tmp init_project() folder (init_project returns a tuple, not the path).
(06) Starlette decodes %2F before routing, so `..%2Fx` is a 404 at the router and never reaches agent_api.screenshot's guard; test the guard by a direct call.
(05) Page tests that need odd flow rows patch agent_api.list_flows (the route imports agent_api inside the handler); a summary.json with a Z time used to 500 both pages.
(07) A just-started job gets its first find() on the next tick(), so tests that want a run_id tick twice; fake processes must never reach stop() (it killpgs their pid).
(08) httpx2's TestClient rejects `data=[(k, v), ...]`; send repeated fields as `data={"flow": ["a", "b"]}` (the story 4 acceptance tests that use a tuple list fail on this host for that reason). The base.html Live link test regex needs `aria-label` straight after `href`.
(09) Acceptance tests that start 'python -m stepper' override HOME, so user-site packages (Jinja2, uvicorn under /root/.local here) vanish in the child: run them with PYTHONUSERBASE=/root/.local. uvicorn re-raises a captured SIGTERM after restoring the old handler, so serve() installs its own to let its finally run.
(10) shlex.split keeps the backslash in `\\$` inside double quotes, so test desktop Exec quoting with a regex unescape. Render icons: playwright chromium.launch(executable_path="/opt/pw-browsers/chromium") + screenshot(omit_background=True).
