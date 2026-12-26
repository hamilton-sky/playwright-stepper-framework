"""
actions/_probes.py: the in-page scripts of assert_style, check_ai_look, assert_seo and assert_ai_ready.

Each is a JavaScript function of (options, helpers); probe_helpers.js holds the
helpers: what counts as shown, and how an element is named in a report.
"""

from __future__ import annotations

import json
from pathlib import Path

_FOLDER = Path(__file__).resolve().parent


async def run_probe(page, script: str, ignore: str | list[str] | None) -> dict:
    """What `script` reads from the page, leaving out everything inside `ignore`."""
    options = {"ignore": [ignore] if isinstance(ignore, str) else list(ignore or [])}
    probe, helpers = ((_FOLDER / name).read_text(encoding="utf-8") for name in (script, "probe_helpers.js"))
    return await page.evaluate(f"({probe})({json.dumps(options)}, ({helpers})())")


def reason(exc: BaseException) -> str:
    """The first line of an error, for a step's message."""
    text = str(exc)
    return text.splitlines()[0] if text else type(exc).__name__
