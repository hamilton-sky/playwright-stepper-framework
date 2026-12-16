# Add CHANGELOG.md and a test that holds it to pyproject's version

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 1
Builder: docs
Acceptance: python3 -m pytest plans/new-user-ready/acceptance/test_story_5_a_changelog_kept_per_release.py -q
Touches: CHANGELOG.md, stepper/tests/unit/test_changelog.py, pyproject.toml

There is no CHANGELOG, so a user upgrading cannot tell what changed, and nothing makes a
release add an entry (spec.md § Story 5).

Write `CHANGELOG.md` at the repo root in Keep a Changelog 1.1.0 form (map.md § Decisions so
far has the source): a short header naming the format and Semantic Versioning, then
`## [Unreleased]`, `## [0.1.5]` (this feature), `## [0.1.4]` (PR 74: the macOS app serves in the foreground; a UI another Stepper started is stopped before serving or opening), `## [0.1.3]`, `## [0.1.2] - 2026-12-16`, `## [0.1.1] - 2026-12-14`,
`## [0.1.0] - <date>`, newest first, each with `### Added` / `### Changed` / `### Fixed`
(only the ones that apply), written for a user, not as a commit list. Sources: `git log`
(the repo has no tags; the version history is in map.md § Decisions so far: 0.1.0 from
2026-09-22, 0.1.1 is `a82aaae`, 0.1.2 is `84c8f1f`), the PR titles in merge commits, and
for 0.1.3 PR 73 ("Release 0.1.3: UI design pass; launcher waits for a cold start": the UI
design pass of #72 and `stepper ui --open` waiting 60 s instead of 15 s). Date 0.1.3 with PR
73's merge date if it has merged; otherwise leave it undated and say so in the Answer.
`[Unreleased]` lists this feature: the example flow from `stepper init`, `stepper
install-browser` and init's offer, the UI's Install browser button, `stepper --version`, the
getting-started guide, this changelog, the clean-install check. No compare links are needed
(there are no tags to compare).

Add `stepper/tests/unit/test_changelog.py` (new): read `version = "..."` from `pyproject.toml` with
a regular expression (the suite also runs on Python 3.10, which has no `tomllib`), and fail
with a message naming the version when `CHANGELOG.md` has no line starting with
`## [<version>]`. Also assert that `## [Unreleased]` comes before every versioned heading.

## Not in this ticket

- Releasing: out of scope. This ticket bumps pyproject's version to 0.1.5 (the user asked for a bump; 0.1.4 is already released).
- The getting-started guide and README links: ticket 06.

## Done when

- `python3 -m pytest stepper/tests/unit/test_changelog.py -q` passes (the new test).
- With `pyproject.toml`'s version changed to an unlisted one in a scratch copy (the test may
  take the path as a parameter, or a second test feeds it text), the check fails naming that
  version: covered by a test in the same file.
- `grep -c '^## \[' CHANGELOG.md` prints 5.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/test_changelog.py -q
prints passed
$ grep -c '^## \[' CHANGELOG.md
prints 5
```

## Reference

- spec.md § Story 5; map.md § Decisions so far (Keep a Changelog source, version history)
- `pyproject.toml` (`[project] version`), `git log --oneline`

## Answer
