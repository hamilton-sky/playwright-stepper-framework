# Learnings: stepper-ui-schedules

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(02) flock is per open file, so is_held works inside one process too; a new helper placed above `_tee_logs_to_run_file` must not take its `@contextmanager` decorator.
