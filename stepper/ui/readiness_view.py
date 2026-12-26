"""The run page's "Search and AI readiness" section: what assert_seo and assert_ai_ready found, page by page."""
from __future__ import annotations

#: What each step answers, in the reader's words.
_CHECKS = {"assert_seo": "Search engines", "assert_ai_ready": "AI assistants"}


def _entries(output, key: str, check: str) -> list[dict]:
    found = output.get(key) if isinstance(output, dict) else None
    return [{**p, "check": check} for p in found if isinstance(p, dict)] if isinstance(found, list) else []


def readiness(steps: list[dict]) -> list[dict]:
    """
    One entry per page: `problems` that fail, `advice`, and `unchecked`, the steps
    that gave no answer. Empty for a run that has neither step.
    """
    pages: dict[str, dict] = {}
    for step in steps:
        check = _CHECKS.get(step.get("action"))
        if not check or step.get("status") in ("skipped", "notrun"):
            continue
        output = step.get("output")
        output = output if isinstance(output, dict) else {}
        name = step.get("description") or step["action"]
        url = output.get("url") if isinstance(output.get("url"), str) else None
        page = pages.setdefault(url or name, {"name": url or name, "checked": [], "problems": [],
                                              "advice": [], "unchecked": []})
        if not isinstance(output.get("violations"), list):
            error = step.get("error")
            page["unchecked"].append({"num": step.get("num"), "check": check,
                                      "why": error.splitlines()[0] if isinstance(error, str) and error
                                      else "the check left no result"})
            continue
        page["checked"].append(check)
        page["problems"] += _entries(output, "violations", check)
        page["advice"] += _entries(output, "advice", check)
    return list(pages.values())
