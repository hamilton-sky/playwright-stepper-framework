"""The Stepper UI app factory. Starlette and Jinja2 are imported only in this package."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent

_MESSAGES = {404: "That page does not exist.", 500: "Something went wrong."}

_STATUSES = {
    "passed": ("Passed", "\u2713"), "failed": ("Failed", "\u2715"),
    "healed": ("Healed", "\u21bb"), "incomplete": ("Incomplete", "\u25d0"),
    "skipped": ("Skipped", "\u2192"),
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


def absolute(started_at):
    then = _parse(started_at)
    return then.strftime("%Y-%m-%d %H:%M:%S") if then else str(started_at or "")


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


def _page(request, name, active, **context):
    return request.app.state.templates.TemplateResponse(
        request, name, {"active": active, "port": request.app.state.port, **context})


def create_app(*, port: int, token: str, queue=None, stepper_root=None, on_quit=None,
               codes=None):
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

    codes = codes if codes is not None else CodeBook()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.filters.update(ago=ago, absolute=absolute, duration=duration)
    templates.env.globals["STATUSES"] = _STATUSES

    async def health(request):
        from stepper.bootstrap.project import find_project

        project = find_project()
        return JSONResponse({"ok": True, "pid": os.getpid(),
                             "project": str(project) if project else None})

    async def open_code(request):
        code = request.app.state.codes.mint()
        return JSONResponse({"url": f"http://127.0.0.1:{request.app.state.port}/?code={code}"})

    def to_flows(request):
        return RedirectResponse("/flows", status_code=303)

    def flows_page(request):
        from stepper import agent_api

        root = request.app.state.stepper_root
        no_project = "error" in agent_api.list_runs(limit=1, stepper_root=root)
        groups = [] if no_project else _flow_view(
            agent_api.list_flows(stepper_root=root))
        return _page(request, "flows.html", "flows", groups=groups, no_project=no_project,
                     total=sum(len(g["flows"]) for g in groups))

    def reports_page(request):
        from stepper import agent_api

        root = request.app.state.stepper_root
        flow = request.query_params.get("flow", "").strip()
        status = request.query_params.get("status", "").strip()
        got = agent_api.list_runs(flow=flow or None, status=status or None, limit=200,
                                  stepper_root=root)
        names = {r["flow"] for r in got["runs"]}
        if flow or status:
            names |= {r["flow"] for r in agent_api.list_runs(limit=200, stepper_root=root)["runs"]}
        if flow:
            names.add(flow)
        return _page(request, "reports.html", "reports", runs=got["runs"],
                     no_project="error" in got, flow=flow, status=status,
                     flow_names=sorted(names), filters=_FILTERS)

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
        return _page(request, "run.html", "reports", run=run, first=first, fail_shot=shot,
                     rate=rate)

    def screenshot_file(request):
        from stepper import agent_api

        got = agent_api.screenshot(request.path_params["run_id"], request.path_params["name"],
                                   stepper_root=request.app.state.stepper_root)
        if "error" in got:
            return error_page(request, 404)
        return FileResponse(got["path"], media_type="image/png")

    def error_page(request, status):
        return templates.TemplateResponse(
            request, "error.html", {"status": status, "message": _MESSAGES[status]},
            status_code=status, headers=SECURITY_HEADERS)

    async def not_found(request, exc):
        return error_page(request, 404)

    async def server_error(request, exc):
        # ServerErrorMiddleware sits outside LocalOnly, so this response adds the headers itself
        return error_page(request, 500)

    @asynccontextmanager
    async def lifespan(app):
        yield

    app = Starlette(
        routes=[
            Route("/", to_flows, methods=["GET"]),
            Route("/flows", flows_page, methods=["GET"]),
            Route("/reports", reports_page, methods=["GET"]),
            Route("/runs/{run_id}", run_page, methods=["GET"]),
            Route("/runs/{run_id}/screenshots/{name}", screenshot_file, methods=["GET"]),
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
    app.state.templates = templates
    return app
