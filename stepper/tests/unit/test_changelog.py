"""CHANGELOG.md keeps an entry for the version pyproject.toml declares."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def pyproject_version(text: str) -> str:
    # A regex, not tomllib: the suite also runs on Python 3.10, which has no tomllib.
    found = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    assert found, "pyproject.toml has no version = \"...\" line"
    return found.group(1)


def missing_entry(version: str, changelog: str) -> str | None:
    """Why the changelog does not cover this version, or None when it does."""
    if not re.search(rf"(?m)^## \[{re.escape(version)}\]", changelog):
        return (
            f"CHANGELOG.md has no '## [{version}]' heading, but pyproject.toml "
            f"says version {version}: add an entry for it"
        )
    return None


def unreleased_not_first(changelog: str) -> str | None:
    heads = re.findall(r"(?m)^## \[([^\]]+)\]", changelog)
    if "Unreleased" not in heads:
        return "CHANGELOG.md has no '## [Unreleased]' heading"
    if heads[0] != "Unreleased":
        return f"'## [Unreleased]' must come before '## [{heads[0]}]'"
    return None


def test_changelog_has_an_entry_for_the_pyproject_version():
    version = pyproject_version((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert missing_entry(version, changelog) is None, missing_entry(version, changelog)


def test_unreleased_comes_before_every_versioned_heading():
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert unreleased_not_first(changelog) is None, unreleased_not_first(changelog)


def test_an_unlisted_version_fails_naming_it():
    changelog = "## [Unreleased]\n\n## [0.1.0] - 2026-09-22\n"
    reason = missing_entry(pyproject_version('[project]\nversion = "9.9.9"\n'), changelog)
    assert reason is not None and "9.9.9" in reason


def test_a_listed_version_passes():
    assert missing_entry("0.1.0", "## [Unreleased]\n\n## [0.1.0] - 2026-09-22\n") is None


def test_a_version_heading_above_unreleased_fails():
    assert unreleased_not_first("## [0.1.0] - 2026-09-22\n\n## [Unreleased]\n") is not None
