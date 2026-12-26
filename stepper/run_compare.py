"""
run_compare.py — what changed between two saved runs of one flow.

The page checks (assert_layout, assert_accessible, assert_style) list every
problem a page has. This subtracts the ones an earlier run already had, so a
change answers only for what it added. It reads report files and starts nothing.

Whatever cannot be compared is listed with the reason, never counted as fine.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from stepper import agent_api

#: The checks whose output lists `violations`.
CHECKS = ("assert_layout", "assert_accessible", "assert_style")

#: How `result` in the answer becomes the command's exit code.
EXIT_CODES = {"clean": 0, "new_problems": 1, "not_compared": 2}

_NTH = re.compile(r":nth-(?:child|of-type)\(\d+\)")


# ── finding the runs ──────────────────────────────────────────────────────────

def _metadata(run: Path) -> dict:
    return agent_api._report_file(run / "metadata.json")[0] or {}


def _size_run(meta: dict) -> dict:
    mark = meta.get("size_run")
    return mark if isinstance(mark, dict) and isinstance(mark.get("group"), str) else {}


def _side(ids: str, root: Path) -> tuple[list[Path], str | None]:
    """The runs one side names. A run made by `--viewports` brings its other sizes."""
    names = [i.strip() for i in str(ids).split(",") if i.strip()]
    if not names:
        return [], "no run id was given"
    runs: list[Path] = []
    for name in names:
        run, err = agent_api._run_dir(name, root)
        if err:
            return [], err["error"]
        runs.append(run)
    if len(runs) == 1:
        group = _size_run(_metadata(runs[0])).get("group")
        if group:
            flow = _flow(runs[0])
            runs = [r for r in agent_api._run_dirs(root)
                    if _flow(r) == flow and _size_run(_metadata(r)).get("group") == group]
            runs.sort(key=lambda r: r.name)
    return runs, None


def _flow(run: Path) -> str:
    return agent_api._RUN_ID.match(run.name)["label"]


def _by_size(runs: list[Path]) -> tuple[dict, str | None]:
    """{(viewport, data row): run}"""
    out: dict = {}
    for run in runs:
        meta = _metadata(run)
        options = meta.get("run_options")
        viewport = options.get("viewport") if isinstance(options, dict) else None
        key = (viewport or "", _size_run(meta).get("row") or 1)
        if key in out:
            return {}, (f"{out[key].name} and {run.name} are both runs at "
                        f"{_size_label(key, meta)}; name one run for each size")
        out[key] = run
    return out, None


def _size_label(key: tuple, meta: dict) -> str:
    viewport, row = key
    name = _size_run(meta).get("size")
    label = viewport or "the default size"
    if isinstance(name, str) and name != viewport:
        label = f"{name} {viewport}"
    return label + (f", data row {row}" if row != 1 else "")


# ── pairing the steps ─────────────────────────────────────────────────────────

def _planned(run: Path) -> list[dict]:
    flow = agent_api._report_file(run / "flow.json")[0] or {}
    steps = flow.get("steps")
    return [s if isinstance(s, dict) else {} for s in steps] if isinstance(steps, list) else []


def _nested_checks(value) -> set[str]:
    """Checks that sit inside a step: their problems are not in the run's list of steps."""
    if isinstance(value, dict):
        found = {value["action"]} if value.get("action") in CHECKS else set()
        return found.union(*map(_nested_checks, value.values()))
    if isinstance(value, list):
        return set().union(*map(_nested_checks, value))
    return set()


def _keys(steps: list[dict], by_position: bool) -> list[tuple]:
    """What makes a step the same step in the other run."""
    if by_position:
        return [(i, s.get("action")) for i, s in enumerate(steps)]
    seen: Counter = Counter()
    keys = []
    for s in steps:
        name = (s.get("action"), s.get("description") or s.get("action"))
        seen[name] += 1
        keys.append((*name, seen[name]))
    return keys


def _violations(step: dict) -> list[dict] | None:
    output = step.get("output")
    found = output.get("violations") if isinstance(output, dict) else None
    if isinstance(found, list) and all(isinstance(v, dict) and v.get("rule") for v in found):
        return found
    return None


def _why_no_result(step: dict | None, stopped: str | None) -> str | None:
    """Why this run's check has no answer, or None when it has one."""
    if step is None:
        return stopped or "the check is not in this run"
    if step["status"] == "skipped":
        return "the check was skipped"
    if _violations(step) is None:
        return _first_line(step.get("error")) or "the check left no result"
    return None


def _first_line(text) -> str:
    return text.splitlines()[0] if isinstance(text, str) and text.strip() else ""


def _settings(step: dict, planned: list[dict], position: int) -> tuple:
    """What the check was asked, so two different questions are not compared."""
    output = step["output"]
    asked = planned[position] if position < len(planned) else {}
    extra = asked.get("extra") if asked.get("action") == step["action"] else None
    return output.get("rules"), output.get("standard"), output.get("engine"), extra or {}


# ── pairing the problems ──────────────────────────────────────────────────────

def _style_key(v: dict) -> tuple:
    detail = str(v.get("detail", ""))
    if v["rule"] == "min_side_margin":
        return v["rule"], "left" if "the left edge" in detail else "right"
    # "margin 14px is not ..." and "gap 14px is not ..." are two decisions.
    kind = detail.split(" ")[0] if v["rule"] == "spacing_step" else ""
    return v["rule"], str(v.get("value")), kind


def _split_style(before: list[dict], after: list[dict]) -> tuple[list, list, list]:
    """assert_style reports one entry per value, with how many elements use it."""
    old = {_style_key(v): v for v in before}
    now = {_style_key(v): v for v in after}
    new, still = [], []
    for key, v in now.items():
        was = old.get(key)
        if was is None:
            new.append(v)
            continue
        still.append((was, v))
        more = (v.get("count") or 0) - (was.get("count") or 0)
        if more > 0:
            new.append({**v, "count": more,
                        "detail": f"{v.get('detail', '')} ({more} more than before)"})
    return new, [v for key, v in old.items() if key not in now], still


def _split(before: list[dict], after: list[dict]) -> tuple[list, list, list]:
    """
    New, fixed and still-there problems. Never matched on position on the page.

    The surest match goes first: the same element with the same text, then the
    same text in a neighbouring element (a row was added above it), then the same
    element with other text. Each old problem answers for one new one, so a
    second copy of a known problem is new.
    """
    def exact(v):
        return v["rule"], v.get("frame"), v.get("selector"), v.get("text")

    def moved(v):
        return v["rule"], v.get("frame"), _NTH.sub("", str(v.get("selector"))), str(v.get("text")).casefold()

    def same_place(v):
        return v["rule"], v.get("frame"), v.get("selector")

    old, new, still = list(before), list(after), []
    for key in (exact, moved, same_place):
        waiting: dict = {}
        for v in old:
            waiting.setdefault(key(v), []).append(v)
        left = []
        for v in new:
            match = waiting.get(key(v))
            if match:
                still.append((match.pop(0), v))
            else:
                left.append(v)
        old, new = [v for vs in waiting.values() for v in vs], left
    return new, old, still


def _problem(v: dict, size: str, step: dict) -> dict:
    examples = v.get("examples") if isinstance(v.get("examples"), list) else []
    first = examples[0] if examples and isinstance(examples[0], dict) else {}
    return {"size": size, "step": step["num"], "check": step["action"],
            "page": step.get("description") or step["action"], "rule": v["rule"],
            "selector": v.get("selector") or first.get("selector"),
            "text": v.get("text") or first.get("text") or "",
            "detail": v.get("detail") or "",
            **({"rect": v["rect"]} if isinstance(v.get("rect"), dict) else {}),
            **({"frame": v["frame"]} if v.get("frame") else {}),
            **({"count": v["count"]} if v.get("count") else {}),
            **({"help_url": v["help_url"]} if v.get("help_url") else {})}


# ── one size ──────────────────────────────────────────────────────────────────

def _compare_size(before: Path, after: Path, size: str, out: dict) -> int:
    """Add one pair of runs to `out`. Returns how many checks were compared."""
    runs = {"before": before, "after": after}
    evidence = {side: agent_api._evidence(run) for side, run in runs.items()}
    planned = {side: _planned(run) for side, run in runs.items()}
    steps = {side: e["steps"] for side, e in evidence.items()}

    def skip(why: str, step: dict | None = None) -> None:
        out["not_compared"].append({
            "size": size, "step": step.get("num") if step else None,
            "check": step.get("action") if step else None,
            "page": step.get("description") if step else None, "why": why})

    stopped, nested = {}, set()
    for side, rows in steps.items():
        if evidence[side]["status"] == "incomplete":
            skip(f"the {side} run did not finish: {evidence[side]['problem']}")
        for s in rows:
            # The page it left behind may not be the one the next check is named for.
            if s["status"] == "failed" and _violations(s) is None and s.get("action") not in CHECKS:
                skip(f"this step failed in the {side} run: {_first_line(s.get('error')) or 'no reason was saved'}", s)
        if evidence[side]["status"] == "failed" and len(rows) < len(planned[side]):
            stopped[side] = f"the {side} run stopped at step {rows[-1]['num']}" if rows else None
        for action in sorted(set().union(*(_nested_checks(p.get("extra")) for p in planned[side]))):
            if action not in nested:
                nested.add(action)
                skip(f"{action} sits inside another step, so its problems are not saved; "
                     f"make it a step of its own")

    actions = {side: [s.get("action") for s in planned[side]] for side in runs}
    by_position = actions["before"] == actions["after"]
    # A run that stopped early still says which checks it never reached.
    rows = {side: steps[side] + [{**p, "num": i} for i, p in enumerate(planned[side], 1)][len(steps[side]):]
            for side in runs}
    keyed = {side: dict(zip(_keys(rows[side], by_position), range(len(rows[side])))) for side in runs}

    compared = 0
    for key in dict.fromkeys([*keyed["after"], *keyed["before"]]):
        at = {side: keyed[side].get(key) for side in runs}
        shown = rows["after"][at["after"]] if at["after"] is not None else rows["before"][at["before"]]
        if shown.get("action") not in CHECKS:
            continue
        pair = {side: steps[side][i] if i is not None and i < len(steps[side]) else None
                for side, i in at.items()}
        why = {side: _why_no_result(pair[side], stopped.get(side) if at[side] is not None else None)
               for side in runs}
        if why["before"] == why["after"] == "the check was skipped":
            continue
        reasons = [f"{side}: {w}" for side, w in why.items() if w]
        if not reasons and (_settings(pair["before"], planned["before"], at["before"])
                            != _settings(pair["after"], planned["after"], at["after"])):
            reasons = ["the two runs checked with different rules or settings; run both again"]
        if reasons:
            skip("; ".join(reasons), shown)
            continue
        compared += 1
        out["checks"].append({"size": size, "page": shown.get("description") or shown["action"],
                              "check": shown["action"], "step_before": pair["before"]["num"],
                              "step": pair["after"]["num"]})
        split = _split_style if shown["action"] == "assert_style" else _split
        new, fixed, still = split(_violations(pair["before"]), _violations(pair["after"]))
        out["new"] += [_problem(v, size, pair["after"]) for v in new]
        out["fixed"] += [_problem(v, size, pair["before"]) for v in fixed]
        for was, v in still:
            entry = _problem(v, size, pair["after"])
            if was.get("detail") != v.get("detail"):
                entry["detail_before"] = was.get("detail") or ""
            out["still_there"].append(entry)
    return compared


# ── the answer ────────────────────────────────────────────────────────────────

def compare_runs(before: str, after: str, *, stepper_root: Path | None = None) -> dict:
    """
    What the page checks found in `after` that they did not find in `before`.

    Each side is a run id, or several separated by commas. One id of a
    `run --viewports` stands for all its sizes. Answers `result` (clean,
    new_problems, not_compared), the lists `new`, `fixed`, `still_there` and
    `not_compared`, the `checks` that were compared and the `sizes` that were
    paired; or `error`.
    """
    root = stepper_root or agent_api._STEPPER_ROOT
    sides = {}
    for name, ids in (("before", before), ("after", after)):
        runs, problem = _side(ids, root)
        if problem:
            return {"error": f"{name}: {problem}"}
        sides[name] = runs
    if set(sides["before"]) & set(sides["after"]):
        return {"error": "before and after are the same run; name a run of the old version "
                         "and one of the new"}
    flows = {_flow(r) for runs in sides.values() for r in runs}
    if len(flows) > 1:
        return {"error": f"these are runs of different flows: {', '.join(sorted(flows))}"}

    sized = {}
    for name, runs in sides.items():
        sized[name], problem = _by_size(runs)
        if problem:
            return {"error": f"{name}: {problem}"}

    out: dict = {"new": [], "fixed": [], "still_there": [], "not_compared": [], "checks": []}
    sizes, compared = [], 0
    for key in dict.fromkeys([*sized["before"], *sized["after"]]):
        pair = {side: sized[side].get(key) for side in sized}
        label = _size_label(key, _metadata(pair["after"] or pair["before"]))
        sizes.append({"size": label, **{side: run.name if run else None for side, run in pair.items()}})
        if None in pair.values():
            missing = "before" if pair["before"] is None else "after"
            out["not_compared"].append({"size": label, "step": None, "check": None, "page": None,
                                        "why": f"there is no {missing} run at this size"})
            continue
        compared += _compare_size(pair["before"], pair["after"], label, out)
    if not compared and not out["not_compared"]:
        return {"error": f"these runs have no page checks to compare; add {', '.join(CHECKS)} to the flow"}
    result = "new_problems" if out["new"] else "not_compared" if out["not_compared"] else "clean"
    return {"result": result, "flow": flows.pop(), "checks_compared": compared, "sizes": sizes, **out}


def _alike(p: dict) -> tuple:
    """The same rule on the same kind of element of one page: forty table rows are one line."""
    return p["check"], p["rule"], p["page"], p.get("frame"), re.sub(r"\d+", "#", _NTH.sub("", p["selector"] or ""))


def kinds(problems: list[dict]) -> list[list[dict]]:
    groups: dict = {}
    for p in problems:
        groups.setdefault(_alike(p), []).append(p)
    return list(groups.values())


def _lines(problems: list[dict]) -> list[str]:
    lines = []
    for group in kinds(problems):
        p, more = group[0], len(group) - 1
        text = f' "{p["text"]}"' if p["text"] else ""
        frame = f" (in frame {p['frame']})" if p.get("frame") else ""
        lines += [f"  [{p['rule']}] {p['selector'] or 'the page'}{text}{frame}"
                  + (f"  and {more} more like it" if more else ""),
                  f"      {p['detail']}",
                  f"      {p['page']} (step {p['step']}), {'; '.join(dict.fromkeys(q['size'] for q in group))}"]
    return lines


def format_comparison(found: dict) -> str:
    """The command's text: the answer first, then what to look at."""
    counts = {k: len(found[k]) for k in ("new", "fixed", "still_there", "not_compared")}
    sorts = len(kinds(found["new"]))
    head = {"clean": "Nothing new",
            "new_problems": f"{counts['new']} new problem{'s' if counts['new'] != 1 else ''}"
                            + (f" of {sorts} kind{'s' if sorts != 1 else ''}" if counts["new"] > sorts else ""),
            "not_compared": "Nothing new, but not everything was compared"}[found["result"]]
    lines = [f"{found['flow']}: {head}",
             f"  {counts['new']} new, {counts['fixed']} fixed, {counts['still_there']} still there, "
             f"{counts['not_compared']} not compared  ({found['checks_compared']} checks, "
             f"{len(found['sizes'])} screen size{'s' if len(found['sizes']) != 1 else ''})"]
    for title, key in (("New", "new"), ("Fixed", "fixed")):
        if found[key]:
            lines += ["", title, *_lines(found[key])]
    if found["not_compared"]:
        lines += ["", "Not compared"]
        for n in found["not_compared"]:
            where = f", step {n['step']}" if n["step"] else ""
            page = f" ({n['page']})" if n["page"] else ""
            lines.append(f"  {n['size']}{where}{page}: {n['why']}")
    return "\n".join(lines)
