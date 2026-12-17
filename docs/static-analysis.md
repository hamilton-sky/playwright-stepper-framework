# Static analysis (PyRepnix / bandit)

`pyrepnix check` (0.4.0, with bandit 1.9.4 and ruff 0.17.8) runs ruff and bandit. Before 0.2.0 the full scan of `main` at
`72a625c` reported 126 bandit findings: 39 in `.pyrepnix-baseline.json` and 87
new. Every finding was severity *info* or *warning*; none was *high*. The
changed-file scan (`pyrepnix check --changed origin/main`) had none.

The baseline, the rule set and the scanner configuration were not changed.
Each new finding was either fixed or, after review, marked as a false positive
on its own line with `# nosec <rule> - <reason>`, the convention the code
already used (for example `stepper/schedules/os_jobs.py`). After this,
`pyrepnix check` reports 0 new findings and the 39 baseline ones.

## Fixed

| Finding | Where | Fix |
|---|---|---|
| B607 partial path, B603 | `stepper/bootstrap/reporting.py` `serve_allure` | resolves `allure` with `shutil.which`; a missing allure is a logged error, not a `FileNotFoundError` after the run |
| B607 partial path (2) | `stepper/domains/mac/session.py` | calls `/usr/bin/osascript` and `/usr/sbin/screencapture` by absolute path; preflight checks that path |
| B112 try/except/continue | `stepper/domains/web/anti_detection.py` CAPTCHA probe | logs the error at debug instead of swallowing it |
| B110 try/except/pass | `stepper/engine/resolvers/shadow_runner.py` `_elements_agree` | logs the error at debug |
| B603 (3), suppression not applied | `stepper/ui/launcher.py` | the existing `# nosec B603,B607` comments suppressed nothing: bandit needs `B603, B607` |
| B110 (5) | `stepper/tests/conftest.py` | catches only the `ValueError` pytest raises for an option another conftest added |
| B607, B603 | `stepper/tests/unit/test_packaging.py` | resolves `git`; skips when git is absent instead of passing on empty output |
| B108 | `stepper/tests/unit/test_run_wiring_fixes.py` | uses `tmp_path` instead of `/tmp` as the screenshots folder |

`stepper/tests/unit/test_static_analysis_fixes.py` holds the regressions; each
failed before its fix.

## False positives

Grouped by rule and reason. Every one is marked on its line.

| Rule | Reason | Locations |
|---|---|---|
| B105 | a similarity score keyed by a field label | `stepper/tests/unit/test_dom_snapshot_cascade.py:408`, `stepper/tests/unit/test_dom_snapshot_cascade.py:426`, `stepper/tests/unit/test_dom_snapshot_cascade.py:438`, `stepper/tests/unit/test_dom_snapshot_cascade.py:467`, `stepper/tests/unit/test_dom_snapshot_cascade.py:499`, `stepper/tests/unit/test_dom_snapshot_cascade.py:515`, `stepper/tests/unit/test_dom_snapshot_cascade.py:537`, `stepper/tests/unit/test_dom_snapshot_cascade.py:693`, `stepper/tests/unit/test_dom_snapshot_cascade.py:824`, `stepper/tests/unit/test_dom_snapshot_cascade.py:851`, `stepper/tests/unit/test_dom_snapshot_cascade.py:937` |
| B105 | public demo login checked only by the loopback fixture | `stepper/sites/phptravels/fixtures/server.py:54`, `stepper/sites/ti/fixtures/server.py:50` |
| B105 | synthetic test credential | `stepper/tests/unit/test_brightsky_cli.py:26`, `stepper/tests/unit/test_brightsky_client.py:38`, `stepper/tests/unit/test_brightsky_heal_loop.py:30`, `stepper/tests/unit/test_brightsky_models.py:30`, `stepper/tests/unit/test_brightsky_models.py:153`, `stepper/tests/unit/test_brightsky_verify.py:29`, `stepper/tests/unit/test_phptravels_failure_propagation.py:111`, `stepper/tests/unit/test_ti_failure_propagation.py:76` |
| B105 | the name of an environment variable, not its value | `stepper/brightsky/config.py:22` |
| B108 | a path string the test never creates | `stepper/tests/unit/test_run_config.py:59`, `stepper/tests/unit/test_run_report_reporter.py:203`, `stepper/tests/unit/test_run_report_reporter.py:211`, `stepper/tests/unit/test_run_tools.py:162`, `stepper/tests/unit/test_run_wiring_fixes.py:48`, `stepper/tests/unit/test_ui_launcher.py:144` |
| B112 | a module that cannot be imported has no helpers to inspect | `stepper/tests/unit/test_action_params_declared.py:76` |
| B311 | timing jitter, not a secret | `stepper/brightsky/client.py:146`, `stepper/engine/browser/human_behaviour.py:59` |
| B314 | parses XML the code under test wrote to tmp_path | `stepper/tests/unit/test_schedule_os_jobs.py:263`, `stepper/tests/unit/test_schedule_os_jobs.py:324` |
| B404 | argv lists only, no shell | `stepper/domains/mac/_ax_child.py:198`, `stepper/domains/mac/_ax_child.py:208`, `stepper/domains/mac/session.py:33` |
| B404 | the test starts child processes with argv lists | `stepper/tests/unit/test_archive_summary.py:6`, `stepper/tests/unit/test_brightsky_executors.py:481`, `stepper/tests/unit/test_db_domain.py:28`, `stepper/tests/unit/test_flow_building.py:11`, `stepper/tests/unit/test_http_domain.py:23`, `stepper/tests/unit/test_mac_domain.py:13`, `stepper/tests/unit/test_noop_domain.py:18`, `stepper/tests/unit/test_run_flow_attribution.py:7`, `stepper/tests/unit/test_run_lock.py:5` |
| B405 | builds Task Scheduler XML, never parses it | `stepper/schedules/os_jobs.py:18` |
| B405 | parses XML the code under test wrote to tmp_path | `stepper/tests/unit/test_schedule_os_jobs.py:7` |
| B603 | fixed tool by absolute path or sys.executable, argv list, no shell | `stepper/domains/mac/session.py:160`, `stepper/domains/mac/session.py:185`, `stepper/domains/mac/session.py:202`, `stepper/domains/mac/session.py:227` |
| B603 | macOS's own tool by absolute path, fixed argv | `stepper/domains/mac/_ax_child.py:199`, `stepper/domains/mac/_ax_child.py:200`, `stepper/domains/mac/_ax_child.py:209` |
| B603 | sys.executable or a fixed tool, fixed argv, no shell | `stepper/tests/unit/test_archive_summary.py:76`, `stepper/tests/unit/test_brightsky_executors.py:486`, `stepper/tests/unit/test_db_domain.py:132`, `stepper/tests/unit/test_db_domain.py:336`, `stepper/tests/unit/test_flow_building.py:84`, `stepper/tests/unit/test_http_domain.py:193`, `stepper/tests/unit/test_http_domain.py:621`, `stepper/tests/unit/test_http_domain.py:650`, `stepper/tests/unit/test_mac_domain.py:65`, `stepper/tests/unit/test_noop_domain.py:58`, `stepper/tests/unit/test_noop_domain.py:85`, `stepper/tests/unit/test_noop_domain.py:105`, `stepper/tests/unit/test_run_lock.py:19` |

Root causes, in short: bandit flags every `subprocess` import and call (B404,
B603) whatever the arguments, every string assigned to a name containing
`password` or `token` (B105, including float dicts keyed `"Password"`), every
`/tmp` literal (B108), `random` (B311) and every `xml.etree` use (B405, B314).
In each case above the input is fixed or produced by the code under test, the
value is not a secret, or the path is never touched.

## Running it

```bash
pip install -e '.[lint]' pyrepnix
pyrepnix check                       # full scan, 0 new findings expected
pyrepnix check --changed origin/main # what a PR adds
```
