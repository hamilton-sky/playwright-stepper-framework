# Learnings: stepper-ui-schedules

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(02) flock is per open file, so is_held works inside one process too; a new helper placed above `_tee_logs_to_run_file` must not take its `@contextmanager` decorator.
(03) Threads in one process exclude each other through run_lock.hold_waiting (flock per open file), so a thread test of `edit` is a real lock test; `require_project()` returns None in a source checkout, so wrap it for NoProject.
(04) Fake crontab/launchctl/schtasks for tests are python scripts with a sys.executable shebang first on PATH, recording argv+stdin to FAKE_DIR; see test_schedule_os_jobs.py.
(05) A test of `stepper.cli.run_cli` can pass `SimpleNamespace(load_env=lambda: None)` as the pipeline; unit test files cannot import each other (no package), so copy fakes. Acceptance story 1 has 3 failures from its own regex/echo/quoting, not from the code.
(05) Cron line quoting is CronBackend._sq (always single quotes); shlex.quote only for the python path. Fake-tool echo in dash mangles \<digit> in ids.
(06) `_NAME`/`_RUN_ID` use `match` + `$`, so a trailing newline passes; use fullmatch for anything that deletes. A held run.lock can be tested in-process with run_lock.hold (no subprocess needed).
(07) Acceptance story 3's gate test also posts to /schedules/<id>/delete, so it fails until the Schedules routes exist; confirm.html takes heading/items/fields/back/action.
(08) Schedule answers carry no "code", so the UI maps refusals to 400 itself; agent_api pause/resume ignore stepper_root, so UI tests set STEPPER_HOME. Send only the fields a kind uses (days for weekly, every_hours for every) or the store refuses.
(11) delete_run/screenshot/flow take `dry_run=True` to run every check without deleting; build_session_set releases the run lock itself if a session constructor raises.
