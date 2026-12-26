"""The Stepper UI app factory. Starlette and Jinja2 are imported only in this package."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode

HERE = Path(__file__).parent
log = logging.getLogger("stepper.ui.app")

_MESSAGES = {
    400: "That request could not be used: name 1 to 20 flows.",
    403: "That is not allowed.",
    404: "That page does not exist.",
    409: "That cannot be done right now.",
    429: "Too many runs are waiting. Try again when some have started.",
    500: "Something went wrong.",
}

MAX_FLOWS = 20
MAX_FORM_BYTES = 64 * 1024
MAX_FLOW_BYTES = 1024 * 1024
MAX_DELETE_RUNS = 200
_SCHEDULE_ID = re.compile(r"[0-9a-f]{8}")
_RUN_FOLDER = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_[a-z0-9_.-]+_\d{3}")
_DAYS = (("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"), ("fri", "Fri"),
         ("sat", "Sat"), ("sun", "Sun"))
_EVERY_HOURS = (1, 2, 3, 4, 6, 8, 12)
_REFUSAL_STATUS = {"invalid": 400, "not_found": 404, "running": 409, "in_use": 409,
                   "shipped": 403}
TICK_S = 0.25
POLL_S = 0.5
PING_S = 15.0
_LIVE = ("queued", "running")
_STATE_LABELS = {
    "queued": ("Queued", "\u25cb"), "running": ("Running", "\u25cf"),
    "waiting": ("Waiting", "\u25cb"), "stopped": ("Stopped", "\u25a0"),
    "not_started": ("Not started", "\u2715"), "empty": ("Empty", "\u25cb"),
}

_STATUSES = {
    "passed": ("Passed", "\u2713"), "failed": ("Failed", "\u2715"),
    "healed": ("Healed", "\u21bb"), "incomplete": ("Incomplete", "\u25d0"),
    "skipped": ("Skipped", "\u2192"), "notrun": ("Not run", "\u2013"),
}
_FILTERS = ("passed", "failed", "healed", "incomplete")


def _parse(started_at):
    try:
        then = datetime.fromisoformat(str(started_at))
    except ValueError:
        return None
    # a hand-edited summary may carry a zone; the rows compare against local naive time
    return then.astimezone().replace(tzinfo=None) if then.tzinfo else then


def ago(started_at, now=None):
    """'12 min ago', 'yesterday', or the date: the relative time a row shows."""
    then = _parse(started_at)
    if then is None:
        return ""
    seconds = ((now or datetime.now()) - then).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    if seconds < 2 * 86400:
        return "yesterday"
    if seconds < 14 * 86400:
        return f"{int(seconds // 86400)} days ago"
    return then.strftime("%b %d %Y")


def until(when, now=None):
    """'in 5 min', 'in 9 h', 'in 2 days': the relative time of a future run; '' when not future."""
    then = _parse(when) if when else None
    if then is None:
        return ""
    seconds = (then - (now or datetime.now())).total_seconds()
    if seconds <= 0:
        return ""
    if seconds < 60:
        return "in under a minute"
    if seconds < 3600:
        return f"in {int(seconds // 60)} min"
    if seconds < 86400:
        return f"in {int(seconds // 3600)} h"
    days = int(seconds // 86400)
    return f"in {days} day{'' if days == 1 else 's'}"


def absolute(started_at):
    then = _parse(started_at)
    return then.strftime("%Y-%m-%d %H:%M:%S") if then else str(started_at or "")


def clock(started_at):
    """'14:32': the time of day a card shows."""
    then = _parse(started_at)
    return then.strftime("%H:%M") if then else ""


def day_label(day, today=None):
    """'Today', 'Yesterday' or 'Sat 12 Dec' for a YYYY-MM-DD date."""
    try:
        d = date.fromisoformat(day)
    except (TypeError, ValueError):
        return str(day or "")
    today = today or date.today()
    if d == today:
        return "Today"
    if d == today - timedelta(days=1):
        return "Yesterday"
    return f"{d:%a} {d.day} {d:%b}" + ("" if d.year == today.year else f" {d.year}")


def _by_day(runs, today=None):
    """Runs grouped under day headings, newest first: [{"label", "id", "runs"}]."""
    groups: list[dict] = []
    for r in runs:
        day = r["run_id"][:10]
        if not groups or groups[-1]["day"] != day:
            groups.append({"day": day, "id": f"d-{day}", "label": day_label(day, today), "runs": []})
        groups[-1]["runs"].append(r)
    return groups


REPORT_WINDOW_DAYS = 7
PER_PAGE = {"cards": 24, "list": 100}


def duration(ms):
    if isinstance(ms, bool) or not isinstance(ms, (int, float)):
        return "-"
    if ms < 60_000:
        return f"{ms / 1000:.1f} s"
    return f"{int(ms // 60_000)} min {int(ms % 60_000 // 1000)} s"


def _flow_view(answer):
    """Flows grouped by component, each with what a row needs to say about it."""
    reasons = answer.get("not_ready_here", {})
    groups: dict[str, list[dict]] = {}
    for f in answer["flows"]:
        domains = f.get("missing", [])
        if not f.get("valid"):
            n = f.get("issues")
            check = {"kind": "bad", "text": f"{n} issue{'s' if n != 1 else ''}" if n else "Invalid"}
            why = f.get("error") or "This flow has validation issues; fix them before running."
            disabled = why
        elif f.get("ready") is False:
            check = {"kind": "warn", "text": "Not ready \u00b7 " + ", ".join(domains)}
            why = "; ".join(f"{d}: {' '.join(reasons.get(d, []))}".strip() for d in domains)
            disabled = why or "A domain this flow uses is not ready on this machine."
        else:
            n = f.get("issues")
            check = {"kind": "ok", "text": "Valid" + (f" \u00b7 {n} warning{'s' if n != 1 else ''}" if n else "")}
            disabled = ""
        groups.setdefault(f["component"], []).append({**f, "check": check, "disabled": disabled})
    return [{"name": k, "flows": v} for k, v in sorted(groups.items())]


def _flow_summary(groups):
    """The numbers in the Flows banner, read off the rows `_flow_view` made."""
    rows = [f for g in groups for f in g["flows"]]
    bad = [f for f in rows if f["check"]["kind"] == "bad"]
    warn = [f for f in rows if f["check"]["kind"] == "warn"]
    ran = [f for f in rows if f.get("last_run")]
    passed = [f for f in ran if f["last_run"]["status"] in ("passed", "healed")]
    failing = [f for f in ran if f["last_run"]["status"] == "failed"]
    latest = max(ran, key=lambda f: f["last_run"]["started_at"] or "", default=None)
    attention = [(f["name"], "last run failed") for f in failing]
    attention += [(f["name"], "invalid") for f in bad]
    attention += [(f["name"], "not ready") for f in warn]
    return {"total": len(rows), "valid": len(rows) - len(bad), "ready": len(rows) - len(bad) - len(warn),
            "invalid": len(bad), "not_ready": len(warn), "ran": len(ran), "never": len(rows) - len(ran),
            "passed": len(passed), "failed": len(failing), "attention": attention,
            "pass_pct": round(100 * len(passed) / len(ran)) if ran else None,
            "last": {**latest["last_run"], "flow": latest["name"]} if latest else None}


def _flow_overrides(root) -> tuple[dict, str | None]:
    """Each flow's own run settings, for chips; and the error when the file is unusable."""
    from stepper import run_settings as rs
    from stepper.ui.settings_view import overrides
    try:
        return overrides(rs.load(root)), None
    except rs.RunSettingsError as exc:
        return {}, str(exc)


def _shown_path(path: str) -> str:
    """A flow's path as the page shows it: relative to the checkout or project when inside one."""
    from stepper.bootstrap.project import NoProject, find_project

    bases = [HERE.parent.parent]            # the checkout the shipped flows live in
    try:
        home = find_project()
        if home:
            bases.insert(0, Path(home))
    except (NoProject, OSError, TypeError):
        pass
    for base in bases:
        try:
            return str(Path(path).resolve().relative_to(Path(base).resolve()))
        except (ValueError, OSError, TypeError):
            continue
    return path


def _run_flow_view(run, root):
    """
    What the run page needs to tie steps, screenshots and the flow together:
    (flow, steps, flow_html, snapshot).

    `steps` is every recorded row with its `step_json` (the step as it ran) and
    `shots`, plus a "notrun" row for each step the run never reached. Row N is
    flow step N: the reporter records one row per top-level step. `flow` is the
    saved snapshot, or for an older run the flow file as it is now
    (`snapshot` False), or None.
    """
    from markupsafe import Markup

    from stepper import agent_api
    from stepper.ui.jsonview import code_html, json_lines

    flow, snapshot = run.get("flow_snapshot"), True
    if flow is None:
        snapshot = False
        got = agent_api.read_flow(run["flow"], stepper_root=root)
        flow = got.get("flow") if isinstance(got.get("flow"), dict) else None
    planned = flow.get("steps") if flow and isinstance(flow.get("steps"), list) else []
    shots = {}
    for x in run["screenshots"]:
        if x.get("step"):
            shots.setdefault(x["step"], []).append(x["name"])
    steps = []
    for s in run["steps"]:
        n = s.get("num")
        sj = planned[n - 1] if snapshot and isinstance(n, int) and 0 < n <= len(planned) else None
        steps.append({**s, "step_json": sj, "shots": shots.get(n, [])})
    if snapshot and run.get("status") in ("failed", "incomplete"):
        for n in range(len(run["steps"]) + 1, len(planned) + 1):
            sj = planned[n - 1] if isinstance(planned[n - 1], dict) else {}
            steps.append({"num": n, "status": "notrun", "action": sj.get("action", ""),
                          "description": sj.get("description", ""), "step_json": sj,
                          "shots": []})
    for s in steps:
        if s["step_json"] is not None:
            s["step_html"] = code_html(json_lines(s["step_json"]), small=True,
                                       label=f"Step {s['num']} as it ran")
        if s.get("output") not in (None, "", [], {}):
            s["output_html"] = code_html(json_lines(s["output"]), small=True,
                                         label=f"Output of step {s['num']}")
    if not flow:
        return None, steps, None, snapshot
    status = {s["num"]: s["status"] for s in steps}

    def tag(n):
        st = status.get(n, "notrun")
        word, mark = _STATUSES.get(st, ("Not run", "\u2013"))
        if not snapshot:
            return Markup('<span class="step-tag">step %d</span>') % n
        return (Markup('<a class="step-tag step-tag--%s" href="#step-%d" data-open-step="%d" '
                       'aria-label="Step %d, %s, open its row">step %d <span aria-hidden="true">'
                       '%s</span></a>') % (st, n, n, n, word, n, mark))

    lines = json_lines(flow, steps_at=True)
    html = code_html(lines, label=f"Flow JSON of {run['flow']}" + (" as it ran" if snapshot else ""),
                     anchor_prefix="flow-step-", tag=tag)
    return flow, steps, {"html": html, "lines": len(lines)}, snapshot


def _schedule_view(row):
    """One schedule row plus what the page says about it: its words, and the run to link."""
    from stepper.schedules import store

    last = row.get("last") if isinstance(row.get("last"), dict) else None
    runs = [r for r in (last or {}).get("runs") or [] if isinstance(r, dict)
            and isinstance(r.get("run_id"), str) and _RUN_FOLDER.fullmatch(r["run_id"])]
    pick = next((r for r in runs if r.get("status") != "passed"), runs[0] if runs else None)
    status = (last or {}).get("status")
    return {**row, "words": store.describe(row), "name": row.get("label") or row["id"],
            "last_status": status if status in _STATUSES else "failed",
            "last_run_id": pick["run_id"] if pick else None}


def _schedule_fields(fields):
    """What the Schedules form posted, as the form shows it again after a refusal."""
    one = {}
    for k, v in fields:
        one.setdefault(k, v)
    return {"label": one.get("label", "").strip(), "flows": [v for k, v in fields if k == "flow"],
            "kind": one.get("kind", "daily"), "at": one.get("at", "").strip(),
            "days": [v for k, v in fields if k == "day"],
            "every_hours": one.get("every_hours", "6").strip()}


def _schedule_args(form):
    """The agent_api arguments for a posted form: only what its kind uses."""
    args = {"label": form["label"] or None, "at": form["at"] or None}
    if form["kind"] == "weekly":
        args["days"] = form["days"] or None
    elif form["kind"] == "every":
        every = form["every_hours"]
        args["every_hours"] = int(every) if re.fullmatch(r"[0-9]{1,3}", every) else every
    return args


def _page(request, name, active, status_code=200, **context):
    queue = request.app.state.queue
    live = sum(1 for j in queue.snapshot() if j["state"] in _LIVE) if queue else 0
    return request.app.state.templates.TemplateResponse(
        request, name, {"active": active, "port": request.app.state.port, "live_count": live,
                        **context}, status_code=status_code)


# ── the live view of a job: read from the run folder, so call these off the event loop ──

def _flow_steps(flow, root, cache):
    """The top-level steps of a flow as {action, description}; [] when it cannot be read."""
    from stepper import agent_api

    if flow not in cache:
        got = agent_api.read_flow(flow, stepper_root=root)
        steps = [] if "error" in got else got.get("flow", {}).get("steps", [])
        cache[flow] = [{"action": str(s.get("action", "")), "description": str(s.get("description", ""))}
                       for s in steps if isinstance(s, dict)]
    return cache[flow]


def _read_job(row, root, flows):
    """One queue row plus what its run folder says: steps so far, newest screenshot, log tail."""
    from stepper import agent_api

    run = {}
    if row.get("run_id"):
        try:
            run = agent_api.read_run(row["run_id"], log_lines=50, stepper_root=root)
        except Exception:     # one unreadable run folder must not take the page or stream down
            log.warning("could not read run %s", row["run_id"], exc_info=True)
        if "error" in run:
            run = {}
    steps = [s for s in run.get("steps", []) if isinstance(s.get("num"), int)]
    shots = run.get("screenshots") or []
    return {**row, "total_steps": len(_flow_steps(row["flow"], root, flows)), "steps": steps,
            "latest_screenshot": shots[-1]["name"] if shots else None,
            "log": list(run.get("log_tail") or [])}


def _read_jobs(queue, root, flows, cache, only=None):
    """Every job Live shows (or just `only`), read now. A finished job is read again only if it changed."""
    views = []
    for row in queue.live_snapshot():
        if only and row["job_id"] != only:
            continue
        key = (row["state"], row.get("run_id"))
        hit = cache.get(row["job_id"])
        if hit and hit[0] == key and row["state"] not in _LIVE:
            views.append(hit[1])
            continue
        view = _read_job(row, root, flows)
        cache[row["job_id"]] = (key, view)
        views.append(view)
    return views


def _step_list(view, root, flows):
    """The rows a Live job shows: one per step of the flow, each with its state."""
    plan = _flow_steps(view["flow"], root, flows)
    rows = {s["num"]: s for s in view["steps"]}
    if not plan:
        plan = [{"action": s.get("action", ""), "description": s.get("description", "")}
                for _, s in sorted(rows.items())]
        nums = sorted(rows)
    else:
        nums = list(range(1, len(plan) + 1))
    out, next_running = [], view["state"] == "running"
    for num, step in zip(nums, plan):
        row = rows.get(num)
        if row:
            state = row.get("status") or "waiting"
        elif next_running:
            state, next_running = "running", False
        else:
            state = "waiting"
        out.append({"num": num, "state": state, "row": row, **step,
                    "description": (row or {}).get("description") or step["description"]})
    return out


def _sse(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def _new_lines(old, new):
    """What `new` (the log's last lines) adds to `old`: drop the longest overlap."""
    for k in range(min(len(old), len(new)), 0, -1):
        if old[-k:] == new[:k]:
            return new[k:]
    return new


def _head(view):
    return {k: view.get(k) for k in ("job_id", "flow", "size", "state", "run_id", "error", "total_steps",
                                     "latest_screenshot", "started_at", "ended_at", "queue_pos")}


def _card(view):
    """What a Live card says about a job: its link, progress and the step it is on."""
    plan = view["plan"]
    done = [s for s in plan if s["row"]]
    failed = [s for s in done if s["state"] == "failed"]
    current = next((s for s in plan if s["state"] == "running"), None)
    live = view["state"] in _LIVE
    if live or not view.get("run_id"):
        href = f"/live/{quote(view['job_id'])}"
    else:
        href = f"/runs/{quote(view['run_id'])}"
    duration_ms = sum((s["row"] or {}).get("duration_ms") or 0 for s in done)
    return {"href": href, "total": len(plan), "done": len(done), "failed": len(failed),
            "failed_at": failed[0]["num"] if failed else None,
            "current": current, "duration_ms": duration_ms,
            "plan_json": json.dumps([s["description"] for s in plan])}


async def _tick_loop(queue):
    while True:
        try:
            await asyncio.to_thread(queue.tick)
        except Exception:     # a failed tick must not end the loop: the queue stalls for good
            log.exception("the run queue's tick failed")
        await asyncio.sleep(TICK_S)


def create_app(*, port: int, token: str, queue=None, stepper_root=None, on_quit=None,
               codes=None, browser_install=None):
    try:
        from starlette.applications import Starlette
        from starlette.middleware import Middleware
        from starlette.responses import FileResponse, JSONResponse, RedirectResponse
        from starlette.routing import Mount, Route
        from starlette.staticfiles import StaticFiles
        from starlette.templating import Jinja2Templates
    except ImportError as e:
        raise SystemExit(
            f"The Stepper UI needs Starlette and Jinja2 ({e.name} is missing). "
            "Install them with: pip install -e '.[ui]'"
        ) from e

    from stepper.ui.security import SECURITY_HEADERS, CodeBook, LocalOnly

    if queue is None:
        from stepper.ui.runs import RunQueue

        queue = RunQueue(stepper_root=stepper_root)
    codes = codes if codes is not None else CodeBook()
    if browser_install is None:
        from stepper.ui.browser_install import BrowserInstall

        browser_install = BrowserInstall()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.filters.update(ago=ago, absolute=absolute, duration=duration,
                            until=until, clock=clock)
    templates.env.globals["STATUSES"] = _STATUSES
    templates.env.globals["STATES"] = {**_STATUSES, **_STATE_LABELS}
    from stepper.ui.settings_view import LAYER_LABELS
    templates.env.globals["LAYERS"] = LAYER_LABELS

    async def health(request):
        from stepper.bootstrap.project import find_project

        project = find_project()
        return JSONResponse({"ok": True, "pid": os.getpid(),
                             "project": str(project) if project else None,
                             "busy": request.app.state.queue.active()})

    async def open_code(request):
        code = request.app.state.codes.mint()
        return JSONResponse({"url": f"http://127.0.0.1:{request.app.state.port}/?code={code}"})

    def to_flows(request):
        return RedirectResponse("/flows", status_code=303)

    def flows_page(request):
        from stepper import agent_api
        from stepper.domains.web import launch

        browser_reasons = launch.browser_preflight()    # a sync handler: already off the loop
        # Installing a browser needs Playwright itself; without it the button could only fail.
        import importlib.util
        browser_installable = importlib.util.find_spec("playwright") is not None
        root = request.app.state.stepper_root
        no_project = "error" in agent_api.list_runs(limit=1, stepper_root=root)
        groups = [] if no_project else _flow_view(
            agent_api.list_flows(stepper_root=root))
        overrides, settings_error = _flow_overrides(root)
        view = "list" if request.query_params.get("view") == "list" else "cards"
        return _page(request, "flows.html", "flows", groups=groups, no_project=no_project,
                     total=sum(len(g["flows"]) for g in groups), overrides=overrides,
                     settings_error=settings_error, view=view,
                     summary=_flow_summary(groups) if groups else None,
                     cards_href="/flows", list_href="/flows?view=list",
                     browser_reasons=browser_reasons, browser_installable=browser_installable,
                     browser_install=request.app.state.browser_install.status())

    def reports_page(request):
        from stepper import agent_api

        root = request.app.state.stepper_root
        q = request.query_params
        flow = q.get("flow", "").strip()
        status = q.get("status", "").strip()
        view = "list" if q.get("view") == "list" else "cards"
        try:
            page = max(1, int(q.get("page", "1")))
        except ValueError:
            page = 1
        per = PER_PAGE[view]
        got = agent_api.list_runs(flow=flow or None, status=status or None, limit=per,
                                  offset=(page - 1) * per, stepper_root=root)
        names = {r["flow"] for r in agent_api.list_runs(limit=200, stepper_root=root)["runs"]}
        if flow:
            names.add(flow)
        since = date.today() - timedelta(days=REPORT_WINDOW_DAYS - 1)
        summary = None if "error" in got else agent_api.run_summary(
            since.isoformat(), flow=flow or None, stepper_root=root)
        total = got.get("total", len(got["runs"]))
        if not got["runs"] and total and page > 1:          # past the end: show the last page
            page = (total - 1) // per + 1
            got = agent_api.list_runs(flow=flow or None, status=status or None, limit=per,
                                      offset=(page - 1) * per, stepper_root=root)
        first = (page - 1) * per + 1 if got["runs"] else 0

        def link(**changes):
            params = {"status": status, "flow": flow, "view": view if view == "list" else "",
                      "page": "", **changes}
            query = urlencode({k: v for k, v in params.items() if v not in ("", None, 1)})
            return "/reports" + (f"?{query}" if query else "")

        return _page(request, "reports.html", "reports", runs=got["runs"], days=_by_day(got["runs"]),
                     no_project="error" in got, flow=flow, status=status, view=view,
                     flow_names=sorted(names), filters=_FILTERS, summary=summary,
                     since_label=day_label(since.isoformat()), total=total, first=first,
                     last=first + len(got["runs"]) - 1, page=page,
                     newer=link(page=page - 1) if page > 1 else None,
                     older=link(page=page + 1) if page * per < total else None,
                     cards_href=link(view=""), list_href=link(view="list"),
                     failed_href=link(status="failed"))

    def run_page(request):
        from stepper import agent_api

        run = agent_api.read_run(request.path_params["run_id"], log_lines=200,
                                 stepper_root=request.app.state.stepper_root)
        if "error" in run:
            return error_page(request, 404)
        listed = {x["name"] for x in run["screenshots"]}
        first = run["failures"][0] if run["failures"] else None
        shot = next((n for n in (first or {}).get("screenshots", []) if n in listed), None)
        done = run["passed"] + run["failed"]
        rate = round(100 * run["passed"] / done) if done else None
        flow, steps, flow_html, snapshot = _run_flow_view(run, request.app.state.stepper_root)
        from stepper.bootstrap.checked_repo import describe
        from stepper.ui.settings_view import options_line
        return _page(request, "run.html", "reports", run=run, first=first, fail_shot=shot,
                     rate=rate, steps=steps, flow=flow, flow_html=flow_html, snapshot=snapshot,
                     shot_count=sum(1 for x in run["screenshots"]),
                     options_line=options_line(run.get("run_options")),
                     checked=describe(run.get("checked_repo")))

    def flow_page(request):
        from markupsafe import Markup

        from stepper import agent_api
        from stepper.ui.jsonview import code_html, json_lines

        root = request.app.state.stepper_root
        name = request.path_params["name"]
        got = agent_api.read_flow(name, stepper_root=root)
        if "error" in got or not isinstance(got.get("flow"), dict):
            return error_page(request, 404)
        row = next((f for g in _flow_view(agent_api.list_flows(stepper_root=root))
                    for f in g["flows"] if f["name"] == name), {})
        flow = got["flow"]
        steps = flow.get("steps") if isinstance(flow.get("steps"), list) else []

        def tag(n):
            return Markup('<a class="step-tag" href="#flow-step-%d" aria-label="Link to step %d">'
                          'step %d</a>') % (n, n, n)

        lines = json_lines(flow, steps_at=True)
        return _page(request, "flow.html", "flows", flow_name=name, flow=flow, row=row,
                     overrides=_flow_overrides(root)[0].get(name, []), own=got["own"],
                     steps=[s if isinstance(s, dict) else {} for s in steps],
                     path=_shown_path(got.get("path", "")), line_count=len(lines),
                     recent=got.get("recent_runs") or [],
                     code=code_html(lines, label=f"{name}.json", anchor_prefix="flow-step-",
                                    tag=tag))

    def compare_page(request):
        from stepper.ui.compare_view import choices, compare_view

        root = request.app.state.stepper_root
        before, after = (request.query_params.get(k, "").strip() for k in ("before", "after"))
        flow, runs = choices(after, root)
        view = compare_view(before, after, root) if before and after else None
        error = (view or {}).get("error")
        return _page(request, "compare.html", "reports", view=None if error else view, error=error,
                     before=before, after=after, flow=flow, runs=runs,
                     status_code=400 if error else 200,
                     file_href=f"/compare/file?{urlencode({'before': before, 'after': after})}")

    def compare_file(request):
        """The same result as one HTML file that needs no server."""
        from starlette.responses import HTMLResponse

        from stepper.ui.compare_view import compare_view, inline_picture

        root = request.app.state.stepper_root
        view = compare_view(*(request.query_params.get(k, "").strip() for k in ("before", "after")),
                            root)
        if "error" in view:
            return error_page(request, 400, view["error"])
        html = templates.env.get_template("compare_file.html").render(
            view=view, picture=lambda shot: inline_picture(shot, root),
            css=(HERE / "static" / "app.css").read_text(encoding="utf-8"),
            js=(HERE / "static" / "compare.js").read_text(encoding="utf-8"))
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"compare_{view['flow']}.html")
        return HTMLResponse(html, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def screenshot_file(request):
        from stepper import agent_api

        got = agent_api.screenshot(request.path_params["run_id"], request.path_params["name"],
                                   stepper_root=request.app.state.stepper_root)
        if "error" in got:
            return error_page(request, 404)
        return FileResponse(got["path"], media_type="image/png")

    def error_page(request, status, message=None):
        return templates.TemplateResponse(
            request, "error.html", {"status": status, "message": message or _MESSAGES[status]},
            status_code=status, headers=SECURITY_HEADERS)

    async def not_found(request, exc):
        return error_page(request, 404)

    async def server_error(request, exc):
        # ServerErrorMiddleware sits outside LocalOnly, so this response adds the headers itself
        return error_page(request, 500)

    def _live_views(queue, root, only=None):
        flows = {}
        views = _read_jobs(queue, root, flows, {}, only=only)
        return [(lambda v: {**v, "card": _card(v)})({**v, "plan": _step_list(v, root, flows)})
                for v in views]

    def _live_context(views, queue):
        running = [v for v in views if v["state"] == "running"]
        return {
            "counts": {"running": len(running),
                       "queued": sum(1 for v in views if v["state"] == "queued"),
                       "finished": sum(1 for v in views if v["state"] not in _LIVE),
                       "failed": sum(1 for v in views if v["state"] in ("failed", "not_started", "stopped"))},
            "overall": {"done": sum(v["card"]["done"] for v in running),
                        "total": sum(v["card"]["total"] for v in running)},
            "max_parallel": getattr(queue, "max_parallel", None),
        }

    async def live_page(request):
        queue, root = request.app.state.queue, request.app.state.stepper_root
        views = await asyncio.to_thread(_live_views, queue, root)
        mode = "grid" if len(views) >= 2 else "full"
        return _page(request, "live.html", "live", jobs=views, mode=mode, stream="/live/stream",
                     **_live_context(views, queue))

    async def live_job_page(request):
        queue, root = request.app.state.queue, request.app.state.stepper_root
        job_id = request.path_params["job_id"]
        views = await asyncio.to_thread(_live_views, queue, root, job_id)
        if not views:
            row = next((j for j in queue.snapshot() if j["job_id"] == job_id), None)
            if row and row.get("run_id"):
                return RedirectResponse(f"/runs/{quote(row['run_id'])}", status_code=303)
            return error_page(request, 404, "This run is no longer on Live. Its report is on Reports.")
        others = sum(1 for _ in queue.live_snapshot())
        return _page(request, "live.html", "live", jobs=views, mode="detail", others=others,
                     stream=f"/live/stream?job={quote(job_id)}", **_live_context(views, queue))

    async def live_stream(request):
        from starlette.responses import StreamingResponse

        queue, root = request.app.state.queue, request.app.state.stepper_root
        only = request.query_params.get("job") or None

        async def events():
            flows, cache = {}, {}
            sent = {}                       # job_id -> (state, run_id)
            steps = {}                      # job_id -> {num: status}
            logs = {}                       # job_id -> the log tail last sent
            first, quiet_since = True, time.monotonic()
            while True:
                idle = not queue.active()
                views = await asyncio.to_thread(_read_jobs, queue, root, flows, cache, only)
                if first:
                    yield _sse("state", {"jobs": views})
                    first = False
                    for v in views:
                        sent[v["job_id"]] = (v["state"], v["run_id"])
                        steps[v["job_id"]] = {s["num"]: s.get("status") for s in v["steps"]}
                        logs[v["job_id"]] = v["log"]
                else:
                    for v in views:
                        jid = v["job_id"]
                        if sent.get(jid) != (v["state"], v["run_id"]):
                            sent[jid] = (v["state"], v["run_id"])
                            yield _sse("job", _head(v))
                        seen = steps.setdefault(jid, {})
                        for row in v["steps"]:
                            if seen.get(row["num"]) != row.get("status"):
                                seen[row["num"]] = row.get("status")
                                yield _sse("step", {"job_id": jid, "run_id": v["run_id"],
                                                    "step": row})
                        fresh = _new_lines(logs.get(jid, []), v["log"])
                        logs[jid] = v["log"]
                        if fresh:
                            yield _sse("log", {"job_id": jid, "lines": fresh})
                if idle and all(v["state"] not in _LIVE for v in views):
                    yield _sse("end", {})
                    return
                await asyncio.sleep(POLL_S)
                if time.monotonic() - quiet_since >= PING_S:
                    yield ": ping\n\n"
                    quiet_since = time.monotonic()

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    async def start_runs(request):
        from stepper import run_settings as rs
        from stepper.ui import settings_view as sv
        from stepper.ui.runs import QueueFull

        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400)
        names = list(dict.fromkeys(v for k, v in fields if k == "flow"))
        if not 1 <= len(names) <= MAX_FLOWS:
            return error_page(request, 400)
        action = next((v for k, v in fields if k == "action"), "run")
        root = request.app.state.stepper_root
        try:
            per_run = sv.parse(fields, "run")
            sizes = sv.SIZES if sv.every_size(fields) else ()
            if sizes and action == "save":
                raise sv.FormError("Viewport: three sizes are for one run. Choose one size to save")
            if sizes:
                await asyncio.to_thread(sv.check_opens_browser, names, root)
            doc = await asyncio.to_thread(rs.load, root)
            if action == "save":
                if len(names) != 1:
                    return error_page(request, 400, "Save one flow's settings at a time.")
                options, _ = rs.resolve(names[0], per_run, doc=doc)
                await asyncio.to_thread(rs.save_flow, names[0], options, stepper_root=root)
                return RedirectResponse(f"/run-settings?flow={quote(names[0])}&saved=1",
                                        status_code=303)
            options = {n: rs.run_kwargs(rs.resolve(n, per_run, doc=doc)[0]) for n in names}
        except sv.FormError as exc:
            return _run_settings_page(request, names, status_code=400, error=str(exc))
        except rs.RunSettingsError as exc:
            return error_page(request, 409, f"Run settings cannot be used: {exc}. "
                                            "Fix or reset them on the Settings page.")
        try:
            request.app.state.queue.submit(names, options, sizes)
        except ValueError:
            return error_page(request, 400)
        except QueueFull:
            return error_page(request, 429)
        return RedirectResponse("/live", status_code=303)

    def _run_settings_page(request, names, status_code=200, **context):
        from stepper import run_settings as rs
        from stepper.ui import settings_view as sv

        f, file_error = None, False
        try:
            f = sv.run_fields(names, rs.load(request.app.state.stepper_root))
            f["multi"] = len(names) > 1
        except rs.RunSettingsError as exc:
            context["error"], file_error = str(exc), True
        back = f"/flows/{quote(names[0])}" if len(names) == 1 else "/flows"
        return _page(request, "run_settings.html", "flows", status_code=status_code, f=f,
                     names=names, viewports=sv.VIEWPORTS, back=back, file_error=file_error,
                     own=True, **context)

    def run_settings_page(request):
        from stepper import agent_api

        names = list(dict.fromkeys(request.query_params.getlist("flow")))
        if not 1 <= len(names) <= MAX_FLOWS or \
                not all(agent_api._NAME.fullmatch(n) for n in names):
            return error_page(request, 400, "Choose 1 to 20 flows to set up a run.")
        return _run_settings_page(request, names,
                                  saved=request.query_params.get("saved") == "1")

    def _settings_page(request, status_code=200, **context):
        from stepper import agent_api
        from stepper import run_settings as rs
        from stepper.ui import settings_view as sv

        root = request.app.state.stepper_root
        f, overrides, orphans, file_error = None, {}, set(), False
        try:
            doc = rs.load(root)
            f = sv.global_fields(doc)
            overrides = sv.overrides(doc)
            known = {x["name"] for x in agent_api.list_flows(check_ready=False,
                                                              stepper_root=root).get("flows", [])}
            orphans = {n for n in overrides if n not in known}
        except rs.RunSettingsError as exc:
            context["error"], file_error = str(exc), True
        return _page(request, "settings.html", "settings", status_code=status_code, f=f,
                     overrides=overrides, orphans=orphans, file_error=file_error,
                     viewports=sv.VIEWPORTS, path=_shown_path(str(rs.settings_path(root))),
                     **context)

    def settings_page(request):
        saved = {"1": "Global defaults saved.", "reset": "Run settings reset to the defaults.",
                 "cleared": "That flow's own settings were cleared."}
        return _settings_page(request, saved=saved.get(request.query_params.get("saved", "")))

    async def save_settings(request):
        from stepper import run_settings as rs
        from stepper.ui import settings_view as sv

        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400)
        try:
            block = sv.parse(fields, "global")
            await asyncio.to_thread(rs.save_global, block,
                                    stepper_root=request.app.state.stepper_root)
        except (sv.FormError, rs.RunSettingsError) as exc:
            return _settings_page(request, status_code=400, error=str(exc))
        return RedirectResponse("/settings?saved=1", status_code=303)

    async def reset_settings(request):
        from stepper import run_settings as rs
        try:
            await asyncio.to_thread(rs.reset, stepper_root=request.app.state.stepper_root)
        except rs.RunSettingsError as exc:
            return error_page(request, 409, str(exc))
        return RedirectResponse("/settings?saved=reset", status_code=303)

    async def clear_flow_settings(request):
        from stepper import run_settings as rs
        try:
            await asyncio.to_thread(rs.clear_flow, request.path_params["name"],
                                    stepper_root=request.app.state.stepper_root)
        except rs.RunSettingsError as exc:
            return error_page(request, 409, str(exc))
        return RedirectResponse("/settings?saved=cleared", status_code=303)

    async def stop_job(request):
        done = await asyncio.to_thread(request.app.state.queue.stop, request.path_params["job_id"])
        if not done:
            return error_page(request, 404)
        return RedirectResponse("/live", status_code=303)

    async def _read_fields(request):
        """The form fields of a POST as (name, value) pairs, or None when unusable."""
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_FORM_BYTES:
                return None
        try:
            return parse_qsl(body.decode("utf-8"), keep_blank_values=True, max_num_fields=200)
        except ValueError:
            return None

    def _refusal(request, answer):
        status = _REFUSAL_STATUS.get(answer.get("code"), 400)
        return error_page(request, status, str(answer.get("error") or _MESSAGES[status]))

    def _confirm_page(request, heading, items, fields, back, active="reports"):
        return _page(request, "confirm.html", active, heading=heading, items=items,
                     fields=fields, back=back, action=request.url.path)

    async def delete_reports(request):
        from stepper import agent_api

        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400, "That request could not be used.")
        ids = list(dict.fromkeys(v for k, v in fields if k == "run"))
        if not 1 <= len(ids) <= MAX_DELETE_RUNS:
            return error_page(request, 400, f"Choose 1 to {MAX_DELETE_RUNS} runs to delete.")
        root = request.app.state.stepper_root
        if ("confirm", "yes") not in fields:
            checks = [await asyncio.to_thread(agent_api.delete_run, i, stepper_root=root,
                                              dry_run=True) for i in ids]
            if all(c.get("code") for c in checks):
                if len({c["code"] for c in checks}) == 1:
                    return _refusal(request, checks[0])
                return _page(request, "confirm.html", "reports", status_code=409,
                             heading="Some runs were not deleted", deleted=[],
                             refused=[(i, str(c.get("error"))) for i, c in zip(ids, checks)],
                             back="/reports")
            heading = f"Delete {len(ids)} run report{'' if len(ids) == 1 else 's'}?"
            return _confirm_page(request, heading, ids, [("run", i) for i in ids], "/reports")
        deleted, refused = [], []
        for run_id in ids:
            answer = await asyncio.to_thread(agent_api.delete_run, run_id, stepper_root=root)
            (deleted if answer.get("deleted") else refused).append(
                run_id if answer.get("deleted") else (run_id, answer))
        if not refused:
            return RedirectResponse("/reports", status_code=303)
        if not deleted and len({a.get("code") for _, a in refused}) == 1:
            return _refusal(request, refused[0][1])
        return _page(request, "confirm.html", "reports", status_code=409,
                     heading="Some runs were not deleted", deleted=deleted,
                     refused=[(i, str(a.get("error"))) for i, a in refused], back="/reports")

    async def delete_run_route(request):
        from stepper import agent_api

        run_id = request.path_params["run_id"]
        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400, "That request could not be used.")
        if ("confirm", "yes") not in fields:
            check = await asyncio.to_thread(agent_api.delete_run, run_id, dry_run=True,
                                            stepper_root=request.app.state.stepper_root)
            if check.get("code"):
                return _refusal(request, check)
            return _confirm_page(request, "Delete run report?", [run_id], [], f"/runs/{quote(run_id, safe='')}")
        answer = await asyncio.to_thread(agent_api.delete_run, run_id,
                                         stepper_root=request.app.state.stepper_root)
        if not answer.get("deleted"):
            return _refusal(request, answer)
        return RedirectResponse("/reports", status_code=303)

    async def delete_screenshot_route(request):
        from stepper import agent_api

        run_id, name = request.path_params["run_id"], request.path_params["name"]
        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400, "That request could not be used.")
        back = f"/runs/{quote(run_id, safe='')}"
        if ("confirm", "yes") not in fields:
            check = await asyncio.to_thread(agent_api.delete_screenshot, run_id, name,
                                            dry_run=True,
                                            stepper_root=request.app.state.stepper_root)
            if check.get("code"):
                return _refusal(request, check)
            return _confirm_page(request, f"Delete screenshot {name}?", [f"{name} (run {run_id})"],
                                 [], back)
        answer = await asyncio.to_thread(agent_api.delete_screenshot, run_id, name,
                                         stepper_root=request.app.state.stepper_root)
        if not answer.get("deleted"):
            return _refusal(request, answer)
        return RedirectResponse(back, status_code=303)

    def edit_flow_page(request):
        from stepper import agent_api
        from stepper.bootstrap import discovery
        from stepper.ui.flow_editor import draft_text, free_name, hide_secrets, panel_actions

        root = request.app.state.stepper_root
        name = request.path_params["name"]
        got = agent_api.read_flow(name, stepper_root=root)
        if "error" in got or not isinstance(got.get("flow"), dict):
            return error_page(request, 404)
        taken = {p.stem for p in discovery.workflow_files(Path(root or HERE.parent))}
        copy_name = free_name(name, taken)
        hidden, masks = hide_secrets(got["flow"])
        rows = agent_api.list_schedules(stepper_root=root).get("schedules", []) if got["own"] else []
        return _page(request, "flow_edit.html", "flows", flow_name=name, own=got["own"],
                     copy_name=copy_name,
                     schedules=[r.get("label") or r["id"] for r in rows if name in r.get("flows", [])],
                     data={"name": name, "own": got["own"], "version": got["version"],
                           "copy_name": copy_name, "text": draft_text(hidden), "masks": masks,
                           "actions": panel_actions(got["domains"])})

    async def _read_json(request):
        """The JSON object a POST holds, or None when unusable."""
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_FLOW_BYTES:
                return None
        try:
            got = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            return None
        return got if isinstance(got, dict) and isinstance(got.get("text"), str) else None

    _UNUSABLE = "That could not be read. A flow can be at most 1 MB."

    async def check_flow_route(request):
        from stepper.ui.flow_editor import check_text

        got = await _read_json(request)
        if got is None:
            return JSONResponse({"error": _UNUSABLE}, status_code=400)
        return JSONResponse(await asyncio.to_thread(check_text, got["text"]))

    async def change_flow_route(request):
        from stepper.ui.flow_editor import change_text

        got = await _read_json(request)
        if got is None or type(got.get("index")) is not int or not isinstance(got.get("op"), str):
            return JSONResponse({"applied": False, "error": _UNUSABLE, "issues": []}, status_code=400)
        return JSONResponse(await asyncio.to_thread(change_text, got["text"], got["op"],
                                                    got["index"], got.get("step")))

    async def save_flow_route(request):
        got = await _read_json(request)
        if got is None:
            return JSONResponse({"saved": False, "error": _UNUSABLE}, status_code=400)
        answer = await asyncio.to_thread(_save_flow, request.app.state.stepper_root,
                                         request.path_params["name"], got)
        if answer.get("saved"):
            return JSONResponse({"saved": True, "name": Path(answer["path"]).stem,
                                 "shown": _shown_path(answer["path"])})
        status = {"changed": 409, "exists": 409, "shipped": 403}.get(answer.get("code"), 400)
        return JSONResponse({"saved": False, "code": answer.get("code"),
                             "error": answer.get("error")}, status_code=status)

    def _save_flow(root, name, got):
        """Save the editor's text over the user's own flow, or as a new one (`save_as`)."""
        from stepper import agent_api

        source = agent_api.read_flow(name, stepper_root=root)
        try:
            if "save_as" in got:
                new = got["save_as"]
                answer = agent_api.save_flow(got["text"], new, component=source.get("component"),
                                             stepper_root=root)
                if answer.get("code") == "exists":
                    answer["error"] = f"A flow named {new} already exists. Pick another name."
                return answer
            if "error" in source:       # removed, or unreadable, since the editor opened it
                return {"saved": False, "code": "changed", "error": source["error"]}
            if not source["own"]:
                return {"saved": False, "code": "shipped",
                        "error": f"{name} ships with Stepper; save your changes as a copy."}
            if not isinstance(got.get("version"), str):
                return {"saved": False, "error": "The version you edited is missing."}
            return agent_api.save_flow(got["text"], name, component=source["component"],
                                       replace=True, expected_version=got["version"],
                                       stepper_root=root)
        except (OSError, UnicodeEncodeError) as exc:
            return {"saved": False, "error": f"The file could not be written: {exc}"}

    async def delete_flow_route(request):
        from stepper import agent_api

        name = request.path_params["name"]
        fields = await _read_fields(request)
        if fields is None:
            return error_page(request, 400, "That request could not be used.")
        if ("confirm", "yes") not in fields:
            check = await asyncio.to_thread(agent_api.delete_flow, name, dry_run=True,
                                            stepper_root=request.app.state.stepper_root)
            if check.get("code"):
                return _refusal(request, check)
            return _confirm_page(request, f"Delete flow {name}?", [name], [], "/flows", active="flows")
        answer = await asyncio.to_thread(agent_api.delete_flow, name,
                                         stepper_root=request.app.state.stepper_root)
        if not answer.get("deleted"):
            return _refusal(request, answer)
        return RedirectResponse("/flows", status_code=303)

    def _bad_form(request):
        return error_page(request, 400, "That request could not be used.")

    def _schedule_form_page(request, form, error=None, schedule_id=None, status_code=200):
        from stepper import agent_api

        known = [f["name"] for f in agent_api.list_flows(
            check_ready=False, stepper_root=request.app.state.stepper_root).get("flows", [])]
        names = known + [n for n in dict.fromkeys(form["flows"]) if n not in known]
        return _page(request, "schedule_form.html", "schedules", status_code=status_code,
                     form=form, error=error, flow_names=names, days=_DAYS,
                     every_hours=_EVERY_HOURS, schedule_id=schedule_id,
                     action=f"/schedules/{schedule_id}" if schedule_id else "/schedules")

    def _no_such_schedule(request, schedule_id):
        """None when `schedule_id` is a known schedule, else the 404 (or the file's error)."""
        from stepper import agent_api

        if not _SCHEDULE_ID.fullmatch(schedule_id):
            return error_page(request, 404)
        got = agent_api.list_schedules(stepper_root=request.app.state.stepper_root)
        if "error" in got:
            return error_page(request, 400, str(got["error"]))
        if not any(r["id"] == schedule_id for r in got["schedules"]):
            return error_page(request, 404)
        return None

    async def schedules_page(request):
        from stepper import agent_api

        root = request.app.state.stepper_root

        def read():
            if "error" in agent_api.list_runs(limit=1, stepper_root=root):
                return None, None
            got = agent_api.list_schedules(stepper_root=root)
            return got, [_schedule_view(r) for r in got["schedules"]]

        got, views = await asyncio.to_thread(read)
        return _page(request, "schedules.html", "schedules", no_project=got is None,
                     error=(got or {}).get("error"), schedules=views or [])

    async def new_schedule_page(request):
        from stepper import agent_api

        if "error" in await asyncio.to_thread(
                agent_api.list_runs, limit=1, stepper_root=request.app.state.stepper_root):
            return _page(request, "schedules.html", "schedules", no_project=True, error=None,
                         schedules=[])
        form = {"label": "", "flows": [], "kind": "daily", "at": "09:00", "days": [],
                "every_hours": "6"}
        return await asyncio.to_thread(_schedule_form_page, request, form)

    async def edit_schedule_page(request):
        from stepper import agent_api

        schedule_id = request.path_params["schedule_id"]
        missing = await asyncio.to_thread(_no_such_schedule, request, schedule_id)
        if missing:
            return missing
        row = next((r for r in (await asyncio.to_thread(
            agent_api.list_schedules, stepper_root=request.app.state.stepper_root))["schedules"]
            if r["id"] == schedule_id), None)
        if row is None:
            return error_page(request, 404)
        form = {"label": row.get("label") or "", "flows": list(row["flows"]), "kind": row["kind"],
                "at": row.get("at") or "", "days": list(row.get("days") or []),
                "every_hours": str(row.get("every_hours") or 6)}
        return await asyncio.to_thread(_schedule_form_page, request, form, None, schedule_id)

    async def save_schedule(request):
        from stepper import agent_api

        schedule_id = request.path_params.get("schedule_id")
        root = request.app.state.stepper_root
        if schedule_id is not None:
            missing = await asyncio.to_thread(_no_such_schedule, request, schedule_id)
            if missing:
                return missing
        fields = await _read_fields(request)
        if fields is None:
            return _bad_form(request)
        form = _schedule_fields(fields)
        args = _schedule_args(form)
        if schedule_id is None:
            answer = await asyncio.to_thread(agent_api.add_schedule, form["flows"], form["kind"],
                                             stepper_root=root, **args)
            done = answer.get("added")
        else:
            answer = await asyncio.to_thread(agent_api.update_schedule, schedule_id, form["flows"],
                                             form["kind"], stepper_root=root, **args)
            done = answer.get("updated")
        if not done:
            return await asyncio.to_thread(_schedule_form_page, request, form,
                                           str(answer.get("error") or "That could not be saved."),
                                           schedule_id, 400)
        return RedirectResponse("/schedules", status_code=303)

    async def _schedule_switch(request, call):
        schedule_id = request.path_params["schedule_id"]
        missing = await asyncio.to_thread(_no_such_schedule, request, schedule_id)
        if missing:
            return missing
        if await _read_fields(request) is None:
            return _bad_form(request)
        answer = await asyncio.to_thread(call, schedule_id,
                                         stepper_root=request.app.state.stepper_root)
        if answer.get("error"):
            return error_page(request, 400, str(answer["error"]))
        return RedirectResponse("/schedules", status_code=303)

    async def pause_schedule_route(request):
        from stepper import agent_api

        return await _schedule_switch(request, agent_api.pause_schedule)

    async def resume_schedule_route(request):
        from stepper import agent_api

        return await _schedule_switch(request, agent_api.resume_schedule)

    async def delete_schedule_route(request):
        from stepper import agent_api

        schedule_id = request.path_params["schedule_id"]
        missing = await asyncio.to_thread(_no_such_schedule, request, schedule_id)
        if missing:
            return missing
        fields = await _read_fields(request)
        if fields is None:
            return _bad_form(request)
        root = request.app.state.stepper_root
        if ("confirm", "yes") not in fields:
            row = next((r for r in (await asyncio.to_thread(
                agent_api.list_schedules, stepper_root=root))["schedules"]
                if r["id"] == schedule_id), None)
            if row is None:
                return error_page(request, 404)
            view = _schedule_view(row)
            return _confirm_page(request, f"Delete schedule {view['name']}?",
                                 [f"{view['name']}: {view['words']}, {', '.join(row['flows'])}"],
                                 [], "/schedules", active="schedules")
        answer = await asyncio.to_thread(agent_api.remove_schedule, schedule_id, stepper_root=root)
        if not answer.get("removed"):
            return error_page(request, 400, str(answer.get("error") or _MESSAGES[400]))
        return RedirectResponse("/schedules", status_code=303)

    async def install_browser_route(request):
        if not request.app.state.browser_install.start():
            return error_page(request, 409, "A browser install is already running.")
        return RedirectResponse("/flows", status_code=303)

    async def dismiss_browser_route(request):
        request.app.state.browser_install.dismiss()
        return RedirectResponse("/flows", status_code=303)

    async def quit_server(request):
        from starlette.background import BackgroundTask

        await asyncio.to_thread(request.app.state.queue.shutdown)
        on_quit = request.app.state.on_quit
        return templates.TemplateResponse(
            request, "stopped.html", {}, headers=SECURITY_HEADERS,
            background=BackgroundTask(on_quit) if on_quit else None)

    @asynccontextmanager
    async def lifespan(app):
        ticker = asyncio.create_task(_tick_loop(app.state.queue))
        try:
            yield
        finally:
            ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ticker
            await asyncio.to_thread(app.state.queue.shutdown)
            await asyncio.to_thread(app.state.browser_install.stop)

    app = Starlette(
        routes=[
            Route("/", to_flows, methods=["GET"]),
            Route("/flows", flows_page, methods=["GET"]),
            Route("/reports", reports_page, methods=["GET"]),
            Route("/compare", compare_page, methods=["GET"]),
            Route("/compare/file", compare_file, methods=["GET"]),
            Route("/schedules", schedules_page, methods=["GET"]),
            Route("/schedules", save_schedule, methods=["POST"]),
            Route("/schedules/new", new_schedule_page, methods=["GET"]),
            Route("/schedules/{schedule_id}/edit", edit_schedule_page, methods=["GET"]),
            Route("/schedules/{schedule_id}/pause", pause_schedule_route, methods=["POST"]),
            Route("/schedules/{schedule_id}/resume", resume_schedule_route, methods=["POST"]),
            Route("/schedules/{schedule_id}/delete", delete_schedule_route, methods=["POST"]),
            Route("/schedules/{schedule_id}", save_schedule, methods=["POST"]),
            Route("/live", live_page, methods=["GET"]),
            Route("/live/stream", live_stream, methods=["GET"]),
            Route("/live/{job_id}", live_job_page, methods=["GET"]),
            Route("/runs", start_runs, methods=["POST"]),
            Route("/run-settings", run_settings_page, methods=["GET"]),
            Route("/settings", settings_page, methods=["GET"]),
            Route("/settings", save_settings, methods=["POST"]),
            Route("/settings/reset", reset_settings, methods=["POST"]),
            Route("/settings/flows/{name}/delete", clear_flow_settings, methods=["POST"]),
            Route("/jobs/{job_id}/stop", stop_job, methods=["POST"]),
            Route("/reports/delete", delete_reports, methods=["POST"]),
            Route("/runs/{run_id}", run_page, methods=["GET"]),
            Route("/runs/{run_id}/delete", delete_run_route, methods=["POST"]),
            Route("/runs/{run_id}/screenshots/{name}/delete", delete_screenshot_route,
                  methods=["POST"]),
            Route("/flows/check", check_flow_route, methods=["POST"]),
            Route("/flows/change", change_flow_route, methods=["POST"]),
            Route("/flows/{name}/edit", edit_flow_page, methods=["GET"]),
            Route("/flows/{name}/save", save_flow_route, methods=["POST"]),
            Route("/flows/{name}/delete", delete_flow_route, methods=["POST"]),
            Route("/flows/{name}", flow_page, methods=["GET"]),
            Route("/runs/{run_id}/screenshots/{name}", screenshot_file, methods=["GET"]),
            Route("/browser/install", install_browser_route, methods=["POST"]),
            Route("/browser/dismiss", dismiss_browser_route, methods=["POST"]),
            Route("/quit", quit_server, methods=["POST"]),
            Route("/api/health", health, methods=["GET"]),
            Route("/api/open-code", open_code, methods=["POST"]),
            Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
        ],
        middleware=[Middleware(LocalOnly, port=port, token=token, codes=codes)],
        exception_handlers={404: not_found, 500: server_error},
        lifespan=lifespan,
    )
    app.state.port = port
    app.state.token = token
    app.state.queue = queue
    app.state.stepper_root = stepper_root
    app.state.on_quit = on_quit
    app.state.codes = codes
    app.state.browser_install = browser_install
    app.state.templates = templates
    return app
