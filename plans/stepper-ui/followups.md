# Follow-ups: stepper-ui

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 01-pyrepnix-gate (left for later)

- 1. minor .gitignore: `.ruff_cache/` is untracked in the repo root, and the ticket's `Touches` list does not cover `.gitignore`. Ruff normally puts its own `.gitignore` inside the cache directory, so the risk is low. A later ticket could add `.ruff_cache/` to `.gitignore`. (no rule) (pair review)
- 2. minor .pyrepnix-baseline.json: it holds 63 entries (24 ruff lint, 39 bandit code-security), not the 147 the ticket cites. I re-ran `pyrepnix check` and it reports "63 findings (0 new, 63 in baseline, 0 resolved)", so the file matches this checkout and is not a truncated or hand-edited copy. The gap is explained only in `learnings.md` and `map.md`, so ticket 02's author should expect 63. (no rule) (pair review)
- 3. minor pyproject.toml: the narrow `select = ["E9", "F"]`, `skips = ["B101"]` and the 15 categories set to `off` are not weakened checks. The ticket specifies each one and gives its reason in a comment. The 15 `off` categories each match the ticket's list, and `lint` and `code-security` are `required`. There is no unit test or CI step guarding the new config. The ticket forbids CI changes, so this is only a follow-up note. (no rule) (pair review)

## 02-progress-lines (left for later)

- 1. minor stepper/agent_api.py: the `subprocess.run(cmd, # nosec B603 ...` hunk leaves the next continuation lines (`cwd=...`) misaligned with the opening bracket, and the opening line is longer than the file's usual width - re-wrap so the arguments align. (no rule) (pair review)
- 2. minor stepper/agent_api.py: `_run_steps` reads the whole progress.jsonl into memory with read_text. This is fine for realistic runs, but a runaway flow makes the file grow without a limit, and list_runs reads it for every unfinished run - consider streaming the lines. (no rule) (pair review)
