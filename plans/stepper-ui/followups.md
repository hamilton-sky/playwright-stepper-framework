# Follow-ups: stepper-ui

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 01-pyrepnix-gate (left for later)

- 1. minor .gitignore: `.ruff_cache/` is untracked in the repo root, and the ticket's `Touches` list does not cover `.gitignore`. Ruff normally puts its own `.gitignore` inside the cache directory, so the risk is low. A later ticket could add `.ruff_cache/` to `.gitignore`. (no rule) (pair review)
- 2. minor .pyrepnix-baseline.json: it holds 63 entries (24 ruff lint, 39 bandit code-security), not the 147 the ticket cites. I re-ran `pyrepnix check` and it reports "63 findings (0 new, 63 in baseline, 0 resolved)", so the file matches this checkout and is not a truncated or hand-edited copy. The gap is explained only in `learnings.md` and `map.md`, so ticket 02's author should expect 63. (no rule) (pair review)
- 3. minor pyproject.toml: the narrow `select = ["E9", "F"]`, `skips = ["B101"]` and the 15 categories set to `off` are not weakened checks. The ticket specifies each one and gives its reason in a comment. The 15 `off` categories each match the ticket's list, and `lint` and `code-security` are `required`. There is no unit test or CI step guarding the new config. The ticket forbids CI changes, so this is only a follow-up note. (no rule) (pair review)

## 02-progress-lines (left for later)

- 1. minor stepper/agent_api.py: the `subprocess.run(cmd, # nosec B603 ...` hunk leaves the next continuation lines (`cwd=...`) misaligned with the opening bracket, and the opening line is longer than the file's usual width - re-wrap so the arguments align. (no rule) (pair review)
- 2. minor stepper/agent_api.py: `_run_steps` reads the whole progress.jsonl into memory with read_text. This is fine for realistic runs, but a runaway flow makes the file grow without a limit, and list_runs reads it for every unfinished run - consider streaming the lines. (no rule) (pair review)

## 03-start-run (left for later)

- 1. minor stepper/agent_api.py (start_run): the returned Popen is never reaped by the function, and the caller must unlink output_path. The docstring says the caller removes the file, but nothing makes ticket 07 reap the child. Ticket 07 must call process.wait()/poll() and delete output_path on every path, including Stop. - Record this in the ticket 07 notes. (no rule) (pair review)
- 2. minor stepper/agent_api.py (find_run): it calls _load on every run folder of that flow on each poll, newest first, with no cap. With a large reports folder and a 0.2 s poll this grows linearly. - Stop after a bounded number of newest folders, or after the first folder older than the start time. (no rule) (pair review)
- 3. minor CLAUDE.md, README.md, docs/state-of-the-stepper.md: they list the agent_api functions (run_flow, list_runs, read_run) and the diff adds start_run and find_run without listing them there. The module docstring was updated. - Add the two names where the others are listed. test_doc_paths_exist does not catch this. (no rule) (pair review)
- 4. minor stepper/tests/unit/test_start_run.py: the wait helper allows 60 s, and the two-runs test unlinks output_path before asserting. If an assertion fails, the logs are already gone, which makes a failure hard to debug. - Unlink in a finally, after the asserts. (no rule) (pair review)

## 04-ui-app-and-security (left for later)

- 1. minor stepper/ui/security.py (the 303 branch): the redirect target is built from the decoded `scope["path"]` and encoded as latin-1, with no quoting. I probed it with a valid code. A non-latin-1 path would raise `UnicodeEncodeError`, which is a 500 that has already burned the code. A latin-1 non-ASCII path (`/%C3%A9?code=...`) put the raw byte 0xE9 in `Location` and crashed the test client's header decode. A request target of `//evil.example/x` would redirect to a protocol-relative URL. The attacker needs a live single-use code, so this is not exploitable today, and the shipped URLs always use `/`. Change it to `quote(path)` and collapse leading slashes to one (or redirect only to a path starting `/` and not `//`). (no rule) (pair review)
- 2. minor stepper/ui/security.py (`LocalOnly.__call__`): websocket scopes are closed with 1008 without a handshake. This is safe, but a later ticket that wants a websocket must change it. Ticket 08 should use SSE, as planned. (no rule) (pair review)
- 3. minor stepper/ui/security.py (`CodeBook.redeem`): `found` keeps the last match instead of breaking, and the full scan is deliberate for constant time. This is fine. `mint` has no cap on unexpired codes, but only an authenticated POST can reach it, so it needs no change. (no rule) (pair review)

## 06-run-report-page (left for later)

- 1. minor stepper/ui/static/lightbox.js: a screenshot linked twice (the failure callout and the gallery, same href) is deduplicated to the first link in the DOM, which is the callout one. Clicking the gallery thumbnail then sets `opener` to the callout link, so Escape/Close returns focus to the callout, not to the thumbnail that was clicked. The ticket asks for focus to return to the thumbnail. Keep the clicked element as `opener` and use the deduplicated list only for the arrow-key order. (no rule) (pair review)
- 2. minor stepper/ui/app.py (run_page): `round(100 * passed / done)` rounds half to even, so 199 passed and 1 failed (99.5) shows "100%" and the meter reads full beside a failed step. This can happen in a `--data` run with many rows. Show a failing run as at most 99%, for example floor it when `failed > 0`. (rule: docs/statuses-and-exit-codes.md: success_rate = passed / (passed + failed); a failed step must not read as a clean run) (pair review)
- 3. minor stepper/ui/static/app.css: `.badge--skipped` duplicates the base `.badge` colours (skipped-bg/fg), so it does nothing. Drop it or leave it as a documented hook. (no rule) (pair review)
