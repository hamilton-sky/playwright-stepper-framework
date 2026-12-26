"""The Compare page's data: `compare_runs`, with each page's pictures side by side."""
from __future__ import annotations

import base64
import struct
from pathlib import Path

from stepper import agent_api
from stepper.run_compare import CHECKS, compare_runs, kinds

_PICTURE_STEPS = ("web_screenshot", "screenshot")
_MAX_CHOICES = 200


def choices(after: str, root: Path | None) -> tuple[str | None, list[dict]]:
    """
    The runs to pick from, newest first: one entry for all the sizes of a `--viewports`
    command. With `after` chosen, only that flow's runs. Answers (flow, runs).
    """
    from stepper.run_compare import _metadata, _size_run

    first = after.split(",")[0].strip()
    match = agent_api._RUN_ID.match(first)
    flow = match["label"] if match else None
    rows, groups = [], {}
    for row in agent_api.list_runs(flow=flow, limit=_MAX_CHOICES, stepper_root=root)["runs"]:
        run, err = agent_api._run_dir(row["run_id"], root or agent_api._STEPPER_ROOT)
        meta = {} if err else _metadata(run)
        group = _size_run(meta).get("group")
        if group in groups:
            entry = groups[group]
            entry["sizes"] += 1
            entry["ids"].append(row["run_id"])
            entry["status"] = max(entry["status"], row["status"], key=_worse)
            continue
        entry = {**row, "sizes": 1, "size": _size_text(meta), "ids": [row["run_id"]]}
        if group:
            groups[group] = entry
        rows.append(entry)
    return flow, rows


def _worse(status: str) -> int:
    """One size that failed must not hide behind another that passed."""
    order = ("passed", "healed", "incomplete", "failed")
    return order.index(status) if status in order else 0


def _size_text(meta: dict) -> str:
    """The screen size of one run, or "" for a run that saved none."""
    from stepper.ui.settings_view import describe

    options = meta.get("run_options")
    if not isinstance(options, dict) or "viewport" not in options:
        return ""
    return describe("viewport", options["viewport"])


def _screens(run_id: str, root: Path) -> dict[int, dict]:
    """
    {step number: the picture of the page that step looked at}.

    Checks and pictures that follow each other look at one page. A picture the flow
    asked for wins, because `web_screenshot` shows the whole page and the automatic
    one only what fits the screen.
    """
    run, _ = agent_api._run_dir(run_id, root)
    out: dict[int, dict] = {}
    visit: list[dict] = []

    def close() -> None:
        shot = next((s for wanted in (_PICTURE_STEPS, CHECKS) for s in visit
                     if s["action"] in wanted and s.get("screenshots")), None)
        if shot:
            picture = _picture(run, str(shot["screenshots"][0]))
            out.update({s["num"]: picture for s in visit if picture})
        visit.clear()

    for step in agent_api._evidence(run)["steps"]:
        if step.get("action") in (*CHECKS, *_PICTURE_STEPS):
            visit.append(step)
        else:
            close()
    close()
    return out


def _picture(run: Path, name: str) -> dict | None:
    """One saved screenshot with its size in CSS pixels, or None when it is gone."""
    from stepper.run_compare import _metadata

    path = run / "screenshots" / Path(name).name
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 24:
        return None
    width, height = struct.unpack(">II", data[16:24])
    options = _metadata(run).get("run_options")
    asked = str((options if isinstance(options, dict) else {}).get("viewport") or "").split("x")[0]
    scale = width / int(asked) if asked.isdigit() and int(asked) else 1
    if not width or not height or not scale:
        return None
    return {"run_id": run.name, "name": path.name, "digest": hash(data),
            "width": width / scale, "height": height / scale}


def inline_picture(shot: dict, root: Path | None) -> str:
    got = agent_api.screenshot(shot["run_id"], shot["name"], stepper_root=root)
    if "error" in got:
        return ""
    return "data:image/png;base64," + base64.b64encode(Path(got["path"]).read_bytes()).decode()


def _marks(problems: list[dict], shot: dict | None) -> tuple[list[dict], int]:
    """Boxes to draw on a picture, in percent of it, and how many problems lie outside it."""
    marks, outside = [], 0
    for p in problems:
        rect = p.get("rect") or {}
        try:
            x, y, w, h = (float(rect[k]) for k in ("x", "y", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        if not shot or y >= shot["height"] or x >= shot["width"] or y + h <= 0 or x + w <= 0:
            outside += bool(shot)
            continue
        left, top = max(x, 0), max(y, 0)
        marks.append({"left": 100 * left / shot["width"], "top": 100 * top / shot["height"],
                      "width": 100 * (min(x + w, shot["width"]) - left) / shot["width"],
                      "height": 100 * (min(y + h, shot["height"]) - top) / shot["height"],
                      "title": f"{p['rule']}: {p['detail']}"})
    return marks, outside


def _groups(problems: list[dict]) -> list[dict]:
    return [{**group[0], "more": len(group) - 1,
             "sizes": list(dict.fromkeys(p["size"] for p in group))} for group in kinds(problems)]


def compare_view(before: str, after: str, root: Path | None = None) -> dict:
    """What the page and the saved file show, or {"error"}."""
    root = root or agent_api._STEPPER_ROOT
    found = compare_runs(before, after, stepper_root=root)
    if "error" in found:
        return found
    runs = {s["size"]: s for s in found["sizes"]}
    pictures = {(s["size"], side): _screens(s[side], root)
                for s in found["sizes"] for side in ("before", "after") if s["before"] and s["after"]}

    pages: dict[str, dict] = {}
    for check in found["checks"]:
        page = pages.setdefault(check["page"], {"name": check["page"], "sizes": {}})
        size = page["sizes"].setdefault(check["size"], {"size": check["size"], "before": None, "after": None})
        for side, step in (("before", check["step_before"]), ("after", check["step"])):
            size[side] = size[side] or pictures[check["size"], side].get(step)

    changed, same = [], []
    for name, page in pages.items():
        new, fixed = ([p for p in found[k] if p["page"] == name] for k in ("new", "fixed"))
        sizes = []
        for label, size in page["sizes"].items():
            size["new"] = [p for p in new if p["size"] == label]
            size["fixed"] = [p for p in fixed if p["size"] == label]
            shots = size["before"], size["after"]
            size["picture_changed"] = all(shots) and shots[0]["digest"] != shots[1]["digest"]
            size["marks"], size["outside"] = _marks(size["new"], size["after"])
            size["marks_before"], outside = _marks(size["fixed"], size["before"])
            size["outside"] += outside
            if size["new"] or size["fixed"] or size["picture_changed"]:
                sizes.append(size)
        if sizes:
            changed.append({"name": name, "sizes": sizes, "new": _groups(new), "fixed": _groups(fixed)})
        else:
            same.append(name)
    changed.sort(key=lambda p: (not p["new"], not p["fixed"]))
    first = next(s for s in found["sizes"] if s["before"] and s["after"]) if found["checks"] else found["sizes"][0]
    return {**{k: found[k] for k in ("result", "flow", "not_compared", "checks_compared")},
            "counts": {k: len(found[k]) for k in ("new", "fixed", "still_there", "not_compared")},
            "kinds": len(kinds(found["new"])), "sizes": list(runs), "pages": changed, "same": same,
            "still_there": _groups(found["still_there"]),
            "before": first["before"], "after": first["after"]}
