# Learnings: stepper-ui

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

(01) pyrepnix check --write-baseline wrote 63 findings here, not 147; ruff cache (.ruff_cache) is untracked and not git-ignored.
(02) Bandit reports a multi-line call at its first line, so `# nosec B603` goes on the `subprocess.run(` line itself; pyrepnix then prints 0 new, 3 resolved.
