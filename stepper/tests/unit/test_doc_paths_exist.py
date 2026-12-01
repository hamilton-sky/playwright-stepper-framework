"""
Every repository path the agent-facing docs name must exist.

CLAUDE.md and the files under .claude/ are what a coding agent reads first,
and they are the docs least likely to be reread by a person. A review found
about fifteen real paths missing from CLAUDE.md's tree and several that named
files long gone. This reads every `backticked` path in them that starts at a
top-level folder of the repo and checks it is there.

Globs and placeholders (`*`, `<site>`, `{...}`) are skipped: they describe a
shape, not a file.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

_DOCS = [ROOT / "CLAUDE.md", *sorted((ROOT / ".claude").rglob("*.md"))]
_TOP = ("stepper/", "poms/", "docs/", "examples/", "scripts/", ".claude/", ".github/")
_PATH = re.compile(r"`([^`\s]+)`")
_SHAPE = re.compile(r"[*<>{}$]|\.\.\.|…")


def _named_paths(doc: Path) -> list[str]:
    found = []
    for raw in _PATH.findall(doc.read_text(encoding="utf-8")):
        path = raw.split("::")[0].split(":")[0].rstrip(".,;)")
        if path.startswith(_TOP) and not _SHAPE.search(path):
            found.append(path)
    return sorted(set(found))


def test_there_are_docs_to_check():
    assert sum(len(_named_paths(d)) for d in _DOCS) > 30


@pytest.mark.parametrize("doc", _DOCS, ids=lambda d: str(d.relative_to(ROOT)))
def test_every_named_path_exists(doc):
    missing = [p for p in _named_paths(doc) if not (ROOT / p).exists()]
    assert not missing, f"{doc.relative_to(ROOT)} names paths that do not exist: {missing}"
