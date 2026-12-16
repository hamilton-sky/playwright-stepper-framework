import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
VERSIONS = ["0.1.5", "0.1.4", "0.1.3", "0.1.2", "0.1.1", "0.1.0"]


def changelog():
    path = REPO / "CHANGELOG.md"
    assert path.is_file(), "CHANGELOG.md is missing"
    return path.read_text(encoding="utf-8")


# CHANGELOG.md at the repo root follows Keep a Changelog 1.1.0: `## [Unreleased]` first, then
# 0.1.5, 0.1.4, 0.1.3, 0.1.2, 0.1.1, 0.1.0, newest first.
def test_changelog_lists_unreleased_then_each_release_newest_first():
    heads = re.findall(r"(?m)^## \[([^\]]+)\]", changelog())
    assert heads[:7] == ["Unreleased", *VERSIONS]


# ... each with Added / Changed / Fixed style sections.
def test_each_release_has_a_keep_a_changelog_section():
    text = changelog()
    for v in VERSIONS:
        block = re.search(rf"(?ms)^## \[{re.escape(v)}\].*?(?=^## \[|\Z)", text)
        assert block, v
        assert re.search(r"(?m)^### (Added|Changed|Fixed|Removed|Deprecated|Security)", block.group(0)), v


# pyproject's version becomes 0.1.5.
def test_pyproject_version_is_0_1_5():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^version\s*=\s*"0\.1\.5"', text)


# A unit test fails when the version in pyproject.toml has no `## [<version>]` heading.
def test_the_changelog_unit_test_exists():
    path = REPO / "stepper" / "tests" / "unit" / "test_changelog.py"
    assert path.is_file()
    assert "CHANGELOG" in path.read_text(encoding="utf-8")
