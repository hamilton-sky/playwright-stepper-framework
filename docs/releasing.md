# Releasing Stepper

A release is a pull request that bumps the version. Merge it, and CI publishes it.

1. On a branch, set `version` in `pyproject.toml` (Semantic Versioning) and add a
   `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md`.
2. Open the pull request and merge it once CI is green.
3. CI runs on the merge commit. When it passes, `.github/workflows/publish.yml` sees a version
   with no `v<version>` tag yet, creates that GitHub release on the commit CI tested, with this
   version's CHANGELOG section as its notes, then builds, smoke-tests and publishes to PyPI.

A merge that leaves the version alone releases nothing. A version with no CHANGELOG section
fails the release job, and nothing is published.

## The gate

Both ways into `publish.yml` go through the same build job. It verifies a successful CI
**push** run on `main` for the exact commit, with the jobs Unit Tests, Integration Tests,
Clean Install and Windows, before it checks that commit out. It then checks the tag matches
`pyproject.toml`, installs the wheel in a fresh venv and starts the UI. PyPI trusted
publishing needs no stored token.

The release the workflow creates does not start `publish.yml` a second time: GitHub starts no
workflow for an event made with `GITHUB_TOKEN`.

## By hand

Publishing a GitHub release with tag `v<version>` still triggers the same build, for a release
the automatic path did not make (a CI run that failed and was not re-run, for example):

```bash
gh release create v0.2.1 --target <sha> --notes-file notes.md
```

If CI on `main` failed for the bump commit, re-running it to green releases it too.
