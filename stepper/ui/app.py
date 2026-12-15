"""The Stepper UI app factory. Starlette and Jinja2 are imported only in this package."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

HERE = Path(__file__).parent

_MESSAGES = {404: "That page does not exist.", 500: "Something went wrong."}


def create_app(*, port: int, token: str, queue=None, stepper_root=None, on_quit=None,
               codes=None):
    try:
        from starlette.applications import Starlette
        from starlette.middleware import Middleware
        from starlette.responses import JSONResponse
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

    async def health(request):
        from stepper.bootstrap.project import find_project

        project = find_project()
        return JSONResponse({"ok": True, "pid": os.getpid(),
                             "project": str(project) if project else None})

    async def open_code(request):
        code = request.app.state.codes.mint()
        return JSONResponse({"url": f"http://127.0.0.1:{request.app.state.port}/?code={code}"})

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
