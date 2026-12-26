"""
cli.py — the command line interface.

bootstrap/pipeline.py owns the run pipeline (RunConfig → prepare_run →
build_pipeline → execute_pipeline); this module owns how a person drives it.

The pipeline module is *passed in* rather than imported, which keeps the
dependency explicit and lets tests hand in a stand-in.

Commands
    run         Run a workflow file or a natural-language task
    list        List available workflows, grouped by site
    actions     List every registered action and what it does
    validate    Check a workflow without launching a browser
    heal        Review and apply self-healing suggestions
    brightsky   Verify BrightSky workflows and report the runs back
    ui          Serve the local web UI on 127.0.0.1 (--open, --stop)

The pre-subcommand syntax (`main.py --workflow X`) still works — see
normalize_argv.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import logging
import os
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Any

from stepper import run_stop
from stepper.bootstrap import discovery
from stepper.engine.reporter.redact import RedactingFormatter, form_scope, redact_text

logger = logging.getLogger(__name__)

_COMMANDS = ("run", "list", "actions", "validate", "heal", "brightsky",
             "book", "blocks", "schema", "mcp", "runs", "compare", "init", "ui", "schedule", "delete",
             "install-browser")


class CommandError(Exception):
    """A user-facing failure: printed as a message, never as a traceback."""


# ── Output ────────────────────────────────────────────────────────────────────

def _out(text: str = "") -> None:
    """
    Print, surviving Windows consoles that cannot encode the framework's output.

    Same guard as ConsoleReporter._safe_print; duplicated rather than imported
    because that one is private to the reporter module.
    """
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", errors="replace").decode("ascii"))


# ── Workflow discovery ────────────────────────────────────────────────────────

def workflow_files(stepper_root: Path, site: str | None = None) -> dict[str, list[Path]]:
    """
    Every workflow JSON on disk, grouped by site directory name.

    `site` matches either the directory name ('sauce') or the action/workflow
    prefix ('sd'), so the same spelling works here and in `actions --site`.
    """
    found: dict[str, list[Path]] = {}
    for path in discovery.workflow_files(stepper_root):
        found.setdefault(path.parent.parent.name, []).append(path)

    if not site:
        return found

    term = site.lower()
    return {
        name: paths for name, paths in found.items()
        if name.startswith(term) or any(p.stem.startswith(f"{term}_") for p in paths)
    }


def describe_workflow(path: Path) -> tuple[str, int]:
    """(description, step count) for one workflow, tolerant of a malformed file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return f"<unreadable: {exc}>", 0

    if isinstance(data, list):
        return "", len(data)

    steps = data.get("steps", [])
    # "name" is the one-line label ("SauceDemo — happy path"); "description" is
    # usually a paragraph, so it is only the fallback. The site prefix is
    # dropped because the site is already the column header.
    text = data.get("name") or data.get("description", "")
    if "—" in text:
        text = text.split("—", 1)[1].strip()
    return text, len(steps) if isinstance(steps, list) else 0


def resolve_workflow(name: str, stepper_root: Path) -> Path:
    """
    Turn a bare workflow name into a path: 'sd_happy_path' → the file on disk.

    An existing path is used as given, so full paths keep working.
    """
    given = Path(name)
    if given.exists():
        return given

    stem = given.stem if given.suffix == ".json" else name
    matches = sorted(discovery.workflow_files(stepper_root, stem))

    if len(matches) == 1:
        return matches[0]

    if len(matches) > 1:
        listed = "\n".join(f"  {m}" for m in matches)
        raise CommandError(
            f"'{stem}' matches {len(matches)} workflows — name one by path:\n{listed}"
        )

    known = [p.stem for group in workflow_files(stepper_root).values() for p in group]
    close = difflib.get_close_matches(stem, known, n=3, cutoff=0.5)
    hint = f" — did you mean {', '.join(repr(c) for c in close)}?" if close else ""
    raise CommandError(
        f"No workflow named '{stem}'{hint}\nRun 'list' to see all {len(known)} workflows."
    )


# ── Action discovery ──────────────────────────────────────────────────────────

def actions_by_site(stepper_root: Path) -> tuple[dict[str, list[str]], dict[str, dict]]:
    """
    Registered action names grouped by owner, plus the schema of descriptions.

    Each site is registered into its own throwaway registry, so which actions
    belong to which site is read from the registration itself rather than
    guessed from name prefixes.
    """

    from stepper.bootstrap.infra import register_all_sites
    from stepper.engine.actions.factory import build_default_registry
    from stepper.engine.actions.strategies import RunWorkflowAction
    from stepper.engine.planner.schema_extractor import ActionSchemaExtractor

    def _engine_registry():
        # run_workflow is registered at pipeline-build time rather than in
        # build_default_registry, but workflows do name it — so it belongs here.
        return build_default_registry().register(RunWorkflowAction())

    engine_names = set(_engine_registry().names())
    grouped: dict[str, list[str]] = {"engine": sorted(engine_names)}

    for component in discovery.registered_components(stepper_root):
        registry = build_default_registry()
        discovery.import_register(component).register(registry, screenshots_dir=None)
        grouped[component.name] = sorted(set(registry.names()) - engine_names)

    full = _engine_registry()
    register_all_sites(full, stepper_root, screenshots_dir=None)
    return grouped, ActionSchemaExtractor.extract(full)


# ── Commands ──────────────────────────────────────────────────────────────────

def cmd_list(args, pipeline) -> int:
    root  = pipeline._stepper_root
    if getattr(args, "json", False):
        from stepper.agent_api import list_flows
        print(json.dumps(list_flows(args.site), indent=2))
        return 0
    found = workflow_files(root, args.site)

    if not found:
        known = ", ".join(sorted(workflow_files(root)))
        raise CommandError(
            f"No site matches '{args.site}'. Known sites: {known} "
            "(a prefix like 'sd' or 'sauce' works too)."
        )

    # One width across every site, so the table reads as one table.
    width = max(len(p.stem) for paths in found.values() for p in paths)
    total = 0

    for site, paths in found.items():
        count = f"{len(paths)} workflow{'s' if len(paths) != 1 else ''}"
        _out(f"\n{site}{count:>{max(1, width + 22 - len(site))}}")
        for path in paths:
            description, steps = describe_workflow(path)
            _out(f"  {path.stem:<{width}}  {steps:>2} steps   {description[:52]}")
        total += len(paths)

    _out(f"\n{total} workflow{'s' if total != 1 else ''}."
         f"  Run one with:  run <name>")
    return 0


def cmd_actions(args, pipeline) -> int:
    all_groups, schema = actions_by_site(pipeline._stepper_root)
    total = sum(len(names) for names in all_groups.values())
    grouped = all_groups

    if args.site:
        wanted = args.site.lower()
        grouped = {
            site: names for site, names in all_groups.items()
            if site.startswith(wanted) or any(n.startswith(f"{wanted}_") for n in names)
        }
        if not grouped:
            raise CommandError(
                f"No site matches '{args.site}'. Use one of: "
                + ", ".join(all_groups)
            )

    shown = 0
    for site, names in grouped.items():
        if not names:
            continue
        _out(f"\n{site}")
        width = max(len(n) for n in names)
        for name in names:
            description = schema.get(name, {}).get("description", "").rstrip(",")
            _out(f"  {name:<{width}}  {description}")
        shown += len(names)

    suffix = "" if shown == total else f" of {total}"
    _out(f"\n{shown}{suffix} actions. Descriptions come from each action's docstring.")
    return 0


def cmd_validate(args, pipeline) -> int:
    from stepper.engine.planner.validator import PlanValidationError

    if args.json:
        return _validate_json(args, pipeline)

    root = pipeline._stepper_root
    if args.workflows:
        targets = [resolve_workflow(w, root) for w in args.workflows]
    else:
        targets = [p for group in workflow_files(root).values() for p in group]
        _out(f"Validating all {len(targets)} workflows...\n")

    width  = max(len(p.stem) for p in targets)
    failed = 0

    # Load settings once: each load re-emits the provider-key warnings, and
    # only storage_state_path varies between workflows.
    base = pipeline.build_settings(pipeline.RunConfig(workflow_path=str(targets[0])))

    unready: dict[str, list[str]] = {}

    for path in targets:
        cfg = pipeline.RunConfig(workflow_path=str(path))
        try:
            report = pipeline.plan_report(
                cfg, base._replace(storage_state_path=cfg.storage_state_path)
            )
        except PlanValidationError as exc:
            failed += 1
            _out(f"  FAIL  {path.stem:<{width}}")
            for line in str(exc).split("Registered actions:")[0].strip().splitlines()[1:]:
                _out(f"          {line}")
        except Exception as exc:                      # unreadable JSON, bad variables
            failed += 1
            _out(f"  FAIL  {path.stem:<{width}}  {type(exc).__name__}: {exc}")
        else:
            domains = ", ".join(report.domains)
            mark    = "OK  " if report.ready else "OK ?"
            _out(f"  {mark}  {path.stem:<{width}}  "
                 f"{len(report.steps):>2} steps  [{domains}]")
            unready.update(report.missing)

    _out(f"\n{len(targets) - failed}/{len(targets)} valid.")
    if failed:
        _out("Run 'actions' to see every registered action name.")

    # A workflow is well-formed or it is not, and that does not depend on this
    # machine. Whether this machine has the browser or the credentials does —
    # so an unready domain is reported and does not change the exit code. `run`
    # is where it becomes a refusal.
    if unready:
        _out("\nMarked ? — valid, but a domain they use is not ready here:")
        for name, reasons in sorted(unready.items()):
            for reason in reasons:
                _out(f"  {name}: {reason}")

    return 1 if failed else 0


def _validate_json(args, pipeline) -> int:
    """
    Every issue, as JSON, read from the raw files — the form an agent or CI
    annotation reads. `-` reads one flow from stdin. Unlike the text form this
    also sees keys the planner would drop and the deprecated top-level domain.
    """
    from stepper.agent_api import validate_flow

    root = pipeline._stepper_root
    names = args.workflows or [str(p) for g in workflow_files(root).values() for p in g]
    report: dict[str, dict] = {}
    for name in names:
        if name == "-":
            report["-"] = validate_flow(sys.stdin.read())
            continue
        path = resolve_workflow(name, root)
        report[str(path)] = validate_flow(path.read_text(encoding="utf-8"))
    print(json.dumps(report if len(report) > 1 else next(iter(report.values())), indent=2))
    return 0 if all(r["ok"] for r in report.values()) else 1


def cmd_book(args, pipeline) -> int:
    from stepper.book import UnknownChapter, book
    try:
        _out(book(args.chapter))
    except UnknownChapter as exc:
        raise CommandError(str(exc)) from exc
    return 0


def cmd_blocks(args, pipeline) -> int:
    from stepper.agent_api import find_blocks
    found = find_blocks(" ".join(args.query), domain=args.domain,
                        component=args.component, limit=args.limit)
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if found.get("error"):
        raise CommandError(found["error"])
    for b in found["blocks"]:
        params = ", ".join(p["name"] + ("*" if p.get("required") else "") for p in b["params"])
        _out(f"  {b['name']:<30} {b['domain'] or 'any':<5} {b['summary']}")
        if params:
            _out(f"  {'':<30} {'':<5} extra: {params}")
    _out(f"\n{len(found['blocks'])} of {found['total']} shown. * = required. "
         "'book <block>' explains one.")
    return 0


def cmd_schema(args, pipeline) -> int:
    from stepper.engine import catalog
    if args.format == "prompt":
        _out(catalog.prompt_block())
    elif args.format == "json-schema":
        print(json.dumps(catalog.json_schema(), indent=2))
    else:
        print(json.dumps(catalog.build_catalog(), indent=2, default=str))
    return 0


def cmd_runs(args, pipeline) -> int:
    from stepper.agent_api import list_runs, read_run
    if args.run_id:
        run = read_run(args.run_id)
        if "error" in run:
            raise CommandError(run["error"])
        if args.json:
            print(json.dumps(run, indent=2))
            return 0
        _out(f"{run['flow']}  {run['status'].upper()}  {run['started_at']}  "
             f"{run['passed']} passed, {run['failed']} failed, {run['skipped']} skipped")
        for f in run["failures"]:
            _out(f"\n  step {f['num']} {f['action']}: {f['error']}")
        for step in run["steps"]:
            shots = ", ".join(step.get("screenshots") or [])
            _out(f"  {step['num']:>2}  {step['status']:<8} {step['action']:<24} {shots}")
        if run["log_tail"]:
            _out("\n" + "\n".join(run["log_tail"][-15:]))
        _out(f"\n{run['report_dir']}")
        return 0
    found = list_runs(args.flow, args.status, args.limit)
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    for r in found["runs"]:
        dur = f"{r['duration_ms'] / 1000:.1f}s" if r["duration_ms"] is not None else "-"
        _out(f"  {r['run_id']:<52} {r['status']:<10} {r['passed']}/{r['total_steps']} passed  {dur}")
    _out(f"\n{len(found['runs'])} runs. 'runs <run_id>' shows one.")
    return 0


def cmd_compare(args, pipeline) -> int:
    from stepper.run_compare import EXIT_CODES, compare_runs, format_comparison
    found = compare_runs(args.before, args.after)
    if "error" in found:
        # 2, not CommandError's 1: here 1 means "your change added a problem".
        print(f"error: {found['error']}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        _out(format_comparison(found))
    return EXIT_CODES[found["result"]]


def _offer_browser(install: bool | None) -> bool:
    """
    Offer the browser install once a project exists. `install` is the flag:
    True installs, False skips, None asks at a terminal and otherwise skips.
    Returns whether the browser was installed. A failed install says how to
    retry; it never fails the caller.
    """
    if install is None and sys.stdin.isatty() and sys.stdout.isatty():
        answer = input("Install the browser now? [Y/n] ").strip().lower()
        install = answer in ("", "y", "yes")
    if not install:
        return False
    from stepper.bootstrap import browser
    if browser.install_browser() != 0:
        print("error: the browser install failed; run `stepper install-browser` "
              "to try again.", file=sys.stderr)
        return False
    return True


def _ensure_project(project) -> bool:
    """
    An installed Stepper about to write needs a project folder. Offer to make
    one here, at a terminal; elsewhere (CI, an MCP client) say how instead.
    """
    try:
        project.require_project()
        return True
    except project.NoProject as exc:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(f"error: {exc}", file=sys.stderr)
            return False
    here = Path.cwd()
    print("Stepper keeps your logins, flows, reports and screenshots in a project "
          "folder, not inside the installed package.")
    answer = input(f"Make one here ({here})? [Y/n, or type another folder] ").strip()
    if answer.lower() in ("n", "no"):
        print(f"Nothing made. `stepper init <folder>` makes one; set "
              f"{project.ENV_VAR} to use it from anywhere.", file=sys.stderr)
        return False
    folder = Path(answer).expanduser() if answer and answer.lower() not in ("y", "yes") else here
    folder, made = project.init_project(folder)
    os.environ[project.ENV_VAR] = str(folder)
    _out(f"Project folder: {folder}  (made: {', '.join(made) or 'nothing new'})")
    _out(f"Put your logins in {folder / '.env'}.")
    _offer_browser(None)
    return True


def cmd_init(args, pipeline) -> int:
    from stepper.bootstrap import project
    folder, made = project.init_project(Path(args.folder or "."))
    _out(f"Stepper project: {folder}")
    for name in made:
        _out(f"  + {name}")
    if not made:
        _out("  (already a project; nothing changed)")
    installed = _offer_browser(True if args.browser else False if args.no_browser else None)
    steps = []
    if not installed:
        steps.append("stepper install-browser     (once per machine; web flows need it)")
    steps += [f"put your logins in {folder / '.env'}",
              f"cd {folder}",
              "stepper run hello_stepper",
              "stepper ui"]
    _out("\nNext:\n" + "\n".join(f"  {i}. {step}" for i, step in enumerate(steps, 1)))
    return 0


def cmd_install_browser(args, pipeline) -> int:
    from stepper.bootstrap import browser
    return browser.install_browser()


def cmd_mcp(args, pipeline) -> int:
    if args.approved is not None:
        if args.job or args.show or args.allow_domains is not None:
            raise CommandError("--job, --show and --allow-domains cannot be used with --approved")
        from stepper import protected
        from stepper.mcp_server import serve_approved
        try:
            approved = protected.start_server(args.approved)
        except protected.Refused as exc:
            raise CommandError(f"protected mode does not start: {exc}") from exc
        return serve_approved(approved)
    from stepper.mcp_server import main as serve
    allow = None
    if args.allow_domains is not None:
        allow = [d.strip() for d in args.allow_domains.split(",") if d.strip()]
    if allow is not None and not args.job:
        raise CommandError("--allow-domains only applies with --job")
    if args.show and not args.job:
        raise CommandError("--show only applies with --job")
    if allow:
        from stepper.agent_api import _catalog
        unknown = [d for d in allow if d not in _catalog()["domains"]]
        if unknown:
            raise CommandError(f"no domain {', '.join(map(repr, unknown))}; known: "
                               f"{', '.join(_catalog()['domains'])}")
    return serve(job=args.job, allow_domains=allow, show=args.show)


def cmd_ui(args, pipeline) -> int:
    if args.install_launcher or args.uninstall_launcher:
        from stepper.ui import launcher
        return launcher.install_launcher() if args.install_launcher \
            else launcher.uninstall_launcher()
    from stepper.ui import server
    if not args.stop:
        import importlib.util
        missing = [m for m in ("starlette", "jinja2", "uvicorn")
                   if importlib.util.find_spec(m) is None]
        if missing:
            raise CommandError(f"the UI needs {', '.join(missing)}: "
                               "pip install 'playwright-stepper-framework[ui]'")
    if args.stop:
        return server.stop_ui()
    if args.open:
        return server.open_ui(foreground=args.foreground)
    if args.foreground:
        raise CommandError("--foreground goes with --open")
    return server.serve(port=args.port, max_parallel=args.max_parallel,
                        open_browser=not args.no_browser)


def _parallel(text: str) -> int:
    low, high = 1, 8
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        raise argparse.ArgumentTypeError(f"must be a whole number from {low} to {high}")
    return value


def _slow_mo_ms(text: str) -> int:
    """`run --slow-mo`: the same 0..5000 the run settings allow."""
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or not 0 <= value <= 5000:
        raise argparse.ArgumentTypeError("must be a whole number of milliseconds from 0 to 5000")
    return value


def _confirmed_delete(what: str, yes: bool) -> int | None:
    """None to go on: --yes, or a typed y/yes at a terminal. Otherwise the exit code
    (1 with no terminal and no --yes, 0 for a declined prompt)."""
    if yes:
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        _err("pass --yes to delete without a prompt")
        return 1
    try:
        answer = input(f"Delete {what}? This cannot be undone. [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() in ("y", "yes"):
        return None
    _out("Nothing deleted.")
    return 0


def _delete_each(args, items: list[str], what: str, delete) -> int:
    """One line per item: `deleted <id>` or `error: <reason>`; 1 if any was refused."""
    stop = _confirmed_delete(what, args.yes)
    if stop is not None:
        return stop
    refused = 0
    for item in items:
        answer = delete(item)
        if answer.get("deleted"):
            _out(f"deleted {item}")
        else:
            refused += 1
            _err(answer["error"])
    return 1 if refused else 0


def cmd_delete_run(args, pipeline) -> int:
    from stepper import agent_api
    what = f"run {args.run_ids[0]}" if len(args.run_ids) == 1 else f"{len(args.run_ids)} runs"
    return _delete_each(args, args.run_ids, what, agent_api.delete_run)


def cmd_delete_screenshot(args, pipeline) -> int:
    from stepper import agent_api
    return _delete_each(args, [args.name], f"screenshot {args.name} of run {args.run_id}",
                        lambda name: agent_api.delete_screenshot(args.run_id, name))


def cmd_delete_flow(args, pipeline) -> int:
    from stepper import agent_api
    return _delete_each(args, [args.name], f"flow {args.name}", agent_api.delete_flow)


def cmd_heal_apply(args, pipeline) -> int:
    # 1 when there were no suggestions for this workflow to apply.
    return pipeline.apply_heals(
        resolve_workflow(args.workflow, pipeline._stepper_root), args.yes) or 0


def cmd_run(args, pipeline) -> int:
    if args.approved is not None:
        return _run_approved(args, pipeline)
    target = args.workflow or args.workflow_flag
    if bool(target) == bool(args.task):
        raise CommandError("Provide exactly one of a workflow or --task.")

    workflow_path = str(resolve_workflow(target, pipeline._stepper_root)) if target else None

    cli_vars: dict[str, Any] = {}
    if args.vars:
        try:
            cli_vars = json.loads(args.vars)
        except json.JSONDecodeError as exc:
            raise CommandError(f"--vars is not valid JSON: {exc}") from exc
        if not isinstance(cli_vars, dict):
            raise CommandError(
                '--vars must be a JSON object, e.g. \'{"query":"Dune"}\''
            )

    sizes = None
    if getattr(args, "viewports", None):
        from stepper.domains.web.viewport import parse_viewports
        if args.viewport:
            raise CommandError("Give --viewport or --viewports, not both.")
        if args.task:
            raise CommandError("--viewports needs a workflow: a --task would be planned "
                               "again for each size.")
        try:
            sizes = parse_viewports(args.viewports)
        except ValueError as exc:
            raise CommandError(f"--viewports: {exc}") from exc

    if getattr(args, "viewport", None):
        from stepper.domains.web.viewport import VIEWPORT_VAR, parse_viewport
        try:
            parse_viewport(args.viewport)
        except ValueError as exc:
            raise CommandError(str(exc).replace(f"{VIEWPORT_VAR}=", "--viewport=")) from exc
        # The session reads the environment, as it does for STEPPER_ELECTRON_CDP_PORT.
        os.environ[VIEWPORT_VAR] = args.viewport

    cfg = pipeline.RunConfig(
        workflow_path=workflow_path,
        task=args.task,
        headless=not args.show,
        allure_serve=args.allure_serve,
        record_video=args.video,
        variables=cli_vars or None,
        max_heal_attempts=args.heal,
        use_heal_cache=not getattr(args, "no_heal_cache", False),
        shadow=args.shadow,
        ci=args.ci,
        ci_output=args.ci_output,
        screenshots=getattr(args, "screenshots", None) or "every",
        slow_mo_ms=getattr(args, "slow_mo", None),
    )

    if args.data:
        data_path = Path(args.data)
        if not data_path.exists():
            raise CommandError(f"--data file not found: {data_path}")
        rows = json.loads(data_path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise CommandError("--data file must contain a JSON array of objects")
        if sizes:
            return _run_sizes(args, pipeline, cfg, sizes, rows, cli_vars)
        results = run_stop.run(pipeline.run_data_rows(cfg, rows, cli_vars))
        if args.allure_serve:
            pipeline.serve_allure(pipeline._stepper_root)
        # The same rule as a single run: any failed step in any row fails the
        # command. This returned 0 unconditionally, so a data-driven CI job
        # whose every row failed still went green.
        return _exit_code(results)

    if sizes:
        return _run_sizes(args, pipeline, cfg, sizes, None, cli_vars)

    results = run_stop.run(pipeline.run(**{
        "workflow_path":     cfg.workflow_path,
        "task":              cfg.task,
        "headless":          cfg.headless,
        "allure_serve":      cfg.allure_serve,
        "record_video":      cfg.record_video,
        "variables":         cfg.variables,
        "max_heal_attempts": cfg.max_heal_attempts,
        # Was missing: --no-heal-cache built a RunConfig that said so and then
        # dropped it here, so every "measurement" replayed heal_cache.json.
        "use_heal_cache":    cfg.use_heal_cache,
        "shadow":            cfg.shadow,
        "ci":                cfg.ci,
        "ci_output":         cfg.ci_output,
        "screenshots":       cfg.screenshots,
        "slow_mo_ms":        cfg.slow_mo_ms,
    }))
    # A failing workflow is a failing command — CI depends on the exit code.
    return _exit_code(results)


def _run_approved(args, pipeline) -> int:
    """`run NAME --approved FILE`: see stepper/protected.py."""
    from stepper import protected

    if not args.workflow:
        raise CommandError("--approved needs the name of a flow in that file.")
    # Compared with the parser's own defaults, so an option added later is refused too.
    plain = vars(build_parser().parse_args(["run", args.workflow]))
    given = [f"--{key.removesuffix('_flag').replace('_', '-')}" for key, value in vars(args).items()
             if key not in ("approved", "approved_sha256", "func") and value != plain[key]]
    if given:
        raise CommandError(f"{', '.join(given)} cannot be used with --approved")
    try:
        approved = protected.load(args.approved)
        if args.approved_sha256 not in (None, approved.digest):
            raise protected.Refused(protected.CHANGED)
        flow = approved.flow(args.workflow)
        with protected.only_run(approved):
            protected.settle(approved)
            protected.remove_old_runs(approved.keep_runs)
            return _exit_code(run_stop.run(pipeline.run(approved=flow)))
    except protected.Busy as exc:
        _err(f"protected mode refused this: {exc}")
        return protected.EXIT_BUSY
    except protected.Refused as exc:
        raise CommandError(f"protected mode refused this: {exc}") from exc


def _run_sizes(args, pipeline, cfg, sizes, rows, cli_vars) -> int:
    """Run at every size, then say per size how it went. 1 if any size failed."""
    runs = run_stop.run(pipeline.run_viewports(cfg, sizes, rows, cli_vars))
    lines = ["", "  Screen sizes"]
    for run in runs:
        state = f"FAIL  {run.failed} of {len(run.results)} steps failed" if run.failed \
            else f"PASS  {len(run.results)} steps"
        label = run.name if run.name == str(run.size) else f"{run.name} {run.size}"
        lines.append(f"  {label:<24} {state}")
        if run.report_dir:
            lines.append(f"  {'':<24} {run.report_dir}")
    # --ci's stdout ends with the JSON summary, which already has this per size.
    if args.ci:
        print("\n".join(lines), file=sys.stderr)
    else:
        _out("\n".join(lines))
    if args.allure_serve:
        pipeline.serve_allure(pipeline._stepper_root)
    return _exit_code([r for run in runs for r in run.results])


def _exit_code(results) -> int:
    """1 if any step failed, else 0. The one place a run becomes an exit code."""
    return 1 if any(r.status == "failed" for r in results or []) else 0


#: `brightsky verify`'s exit code for bad input or config (env, URL, slug,
#: usage, a 404 on the fetch, a rejected token). It returns this itself:
#: run_cli maps a CommandError to 1.
_BRIGHTSKY_BAD_INPUT = 3


def _err(text: str) -> None:
    print(f"error: {text}", file=sys.stderr)


def _outcome_line(outcome) -> str:
    """`<slug> v<N> <status>[: <reason>][ -> proposed v<M>]`."""
    line = outcome.slug if outcome.version is None else f"{outcome.slug} v{outcome.version}"
    line += f" {outcome.status}"
    if outcome.reason:
        line += f": {outcome.reason}"
    if outcome.proposed_version is not None:
        line += f" -> proposed v{outcome.proposed_version}"
    return line


def cmd_brightsky_verify(args, pipeline) -> int:
    """
    Verify one BrightSky workflow, or walk the verification queue.

    Returns 0 when every outcome passed (or the queue was empty), 1 when any
    failed or healed, 3 for bad input or config. Every message comes from an
    exception's text or an outcome's reason, never from the config or the env,
    so the bridge token is never printed.
    """
    import os

    from stepper.brightsky import verify
    from stepper.brightsky.client import BrightSkyHttpError
    from stepper.brightsky.config import BrightSkyConfigError, load_config
    from stepper.brightsky.models import SLUG_PATTERN, BrightSkyResponseError

    if bool(args.slug) == bool(args.all_unverified):
        _err("give exactly one of a workflow slug or --all-unverified")
        return _BRIGHTSKY_BAD_INPUT
    version: int | None = None
    if args.version is not None:
        if args.all_unverified:
            _err("--version needs a workflow slug, not --all-unverified")
            return _BRIGHTSKY_BAD_INPUT
        if not args.version.isascii() or not args.version.isdigit() \
                or int(args.version) < 1:
            _err("--version must be a positive integer")
            return _BRIGHTSKY_BAD_INPUT
        version = int(args.version)
    if args.slug and not SLUG_PATTERN.fullmatch(args.slug):
        _err(f"the slug must match {SLUG_PATTERN.pattern}")
        return _BRIGHTSKY_BAD_INPUT

    try:
        config = load_config(os.environ)
    except BrightSkyConfigError as exc:
        _err(str(exc))
        return _BRIGHTSKY_BAD_INPUT

    headless = not args.show
    try:
        client = verify.make_client(config)
        # The executor is built only when a run starts, after the token check
        # and the fetch have passed, so a bad token builds nothing.
        executor = _LazyExecutor(verify.make_executor)
        if args.all_unverified:
            outcomes = asyncio.run(verify.verify_all_unverified(
                client, executor, headless=headless)).outcomes
        else:
            outcomes = [asyncio.run(verify.verify_slug(
                client, executor, args.slug, version=version, headless=headless))]
    except BrightSkyHttpError as exc:
        if exc.status in (401, 403):
            _err(f"bridge token rejected (HTTP {exc.status}): {exc.message}")
            return _BRIGHTSKY_BAD_INPUT
        _err(str(exc))
        return _BRIGHTSKY_BAD_INPUT if exc.status == 404 else 1
    except BrightSkyResponseError as exc:
        _err(str(exc))
        return 1

    if not args.all_unverified and outcomes[0].status == "skipped":
        # Ticket 01: the backend serves only the current version's steps.
        _err(f"{args.slug} v{version} is {outcomes[0].reason}; "
             "the backend serves only the current version's steps")
        return _BRIGHTSKY_BAD_INPUT

    for outcome in outcomes:
        _out(_outcome_line(outcome))
    # A skipped queue entry leaves the exit code alone (ticket 01, option A).
    return 1 if any(o.status in ("failed", "healed") for o in outcomes) else 0


class _LazyExecutor:
    """A StepExecutor that builds the real one on its first execute, once."""

    def __init__(self, factory) -> None:
        self._factory = factory
        self._executor = None

    async def execute(self, mapped, *, headless: bool):
        if self._executor is None:
            self._executor = self._factory()
        return await self._executor.execute(mapped, headless=headless)


# ── schedule ──────────────────────────────────────────────────────────────────

def _next_text(row: dict) -> str:
    return row["next_run"].replace("T", " ")[:16] if row.get("next_run") else "-"


def _last_text(row: dict) -> str:
    last = row.get("last")
    if not last:
        return "not run yet"
    ids = ", ".join(r.get("run_id") or r["flow"] for r in last["runs"])
    return f"last {last['status']} ({ids})"


def _print_runs(answer: dict) -> int:
    for r in answer["runs"]:
        _out(f"{r['flow']} {r.get('run_id') or '-'} {r['status']}")
        if r.get("error"):
            _out(f"  {r['error']}")
    if answer.get("warning"):
        print(f"warning: {answer['warning']}", file=sys.stderr)
    return 0 if answer["status"] == "passed" else 1


def cmd_schedule_list(args, pipeline) -> int:
    from stepper.agent_api import list_schedules
    from stepper.schedules.store import describe
    found = list_schedules()
    if "error" in found:
        raise CommandError(found["error"])
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    for row in found["schedules"]:
        when = "paused" if row["paused"] else f"next {_next_text(row)}"
        _out(f"{row['id']}  {describe(row)}  {', '.join(row['flows'])}  {when}  {_last_text(row)}")
    if not found["schedules"]:
        _out("No schedules. `stepper schedule add --flow NAME --daily HH:MM` makes one.")
    return 0


def cmd_schedule_add(args, pipeline) -> int:
    from stepper.agent_api import add_schedule
    from stepper.schedules.store import EVERY_HOURS, describe
    at, days, every = args.at, None, None
    if args.daily is not None:
        if args.at is not None:
            raise CommandError("--at is not used with --daily; give the time as --daily HH:MM")
        kind, at = "daily", args.daily
    elif args.weekly is not None:
        if args.at is None:
            raise CommandError("--weekly needs --at HH:MM")
        kind, days = "weekly", [d.strip().lower() for d in args.weekly.split(",")]
    else:
        if args.every not in EVERY_HOURS:
            raise CommandError(f"--every must be one of {', '.join(map(str, EVERY_HOURS))}")
        kind, every, at = "every", args.every, args.at or "00:00"
    got = add_schedule(args.flow, kind, at=at, days=days, every_hours=every, label=args.label)
    if not got["added"]:
        raise CommandError(got["error"])
    row = got["schedule"]
    _out(f"{row['id']}  {describe(row)}  {', '.join(row['flows'])}  "
         f"next {_next_text(row)}  ({row['job']['backend']})")
    return 0


def _cmd_schedule_change(name: str, verb: str):
    def run(args, pipeline) -> int:
        from stepper import agent_api
        got = getattr(agent_api, f"{name}_schedule")(args.id)
        if "error" in got:
            raise CommandError(got["error"])
        _out(f"schedule {args.id} {verb}")
        return 0
    return run


def cmd_schedule_run_now(args, pipeline) -> int:
    from stepper.agent_api import run_schedule
    got = run_schedule(args.id)
    if "error" in got:
        raise CommandError(got["error"])
    return _print_runs(got)


def cmd_schedule_fire(args, pipeline) -> int:
    from stepper import agent_api
    from stepper.bootstrap import project
    from stepper.schedules import fire, os_jobs, store
    try:
        got = fire.run(fire.project_folder(), args.id, agent_api._STEPPER_ROOT, scheduled=True)
    except (store.ScheduleFileError, os_jobs.JobError, project.NoProject) as exc:
        raise CommandError(str(exc)) from exc
    if "error" in got:
        raise CommandError(got["error"])
    if got.get("paused"):
        _out(got["message"])
        return 0
    return _print_runs(got)


# ── Parser ────────────────────────────────────────────────────────────────────

_EPILOG = """\
Examples
  list                             show every workflow
  run hello_stepper --show         run one with a visible browser
  run hello_stepper --heal 2       let the healer fix broken selectors
  validate                         check every workflow, no browser
  actions --site sd                what SauceDemo can do
  heal apply sd_full_heal_flow     review and apply heal suggestions
  brightsky verify <slug>          verify one BrightSky workflow's current version
  brightsky verify --all-unverified  verify the whole BrightSky queue, oldest first
  schedule add --flow db_smoke --daily 09:00   run a flow every day, started by the OS
  schedule add --flow db_smoke --weekly mon,fri --at 07:30   or on chosen days

Workflows are named, not pathed: 'hello_stepper' resolves across all sites.
Full paths still work everywhere a name is accepted.
"""


def _version_text() -> str:
    from importlib import metadata
    try:
        return f"stepper {metadata.version('playwright-stepper-framework')}"
    except metadata.PackageNotFoundError:
        return "stepper unknown (not installed)"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stepper",
        description="Stepper — JSON-driven browser automation on Playwright.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=_version_text())
    sub = parser.add_subparsers(title="Commands", metavar="<command>", dest="command")

    # ── run ───────────────────────────────────────────────────────────────────
    run_p = sub.add_parser(
        "run", help="Run a workflow file or a natural-language task",
        description="Run a workflow, or plan one from a natural-language task.",
        epilog="Examples\n"
               "  run hello_stepper\n"
               "  run ol_search_and_add --vars '{\"query\":\"Dune\"}'\n"
               "  run ol_data_driven --data testdata.json\n"
               "  run --task 'log in and add Dune to my reading list'\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    run_p.add_argument("workflow", nargs="?", metavar="WORKFLOW",
                       help="Workflow name (hello_stepper) or path to a JSON file")
    run_p.add_argument("--workflow", dest="workflow_flag", help=argparse.SUPPRESS)
    run_p.add_argument("--task", metavar="TEXT",
                       help="Natural-language task for the AI planner instead of a workflow")

    run_p.add_argument("--approved", metavar="FILE",
                       help="Protected mode: run WORKFLOW from this file of approved, read-only "
                            "API flows, and refuse everything else (docs/protected-mode.md)")
    run_p.add_argument("--approved-sha256", help=argparse.SUPPRESS)     # from a server

    browser = run_p.add_argument_group("Browser")
    browser.add_argument("--show", action="store_true",
                         help="Show the browser window (default: headless)")
    browser.add_argument("--viewport", metavar="WxH[@mobile]",
                         help="Browser window size, e.g. 390x844@mobile for a phone "
                              "(default 1280x800). The same as STEPPER_VIEWPORT")
    browser.add_argument("--viewports", metavar="SIZES",
                         help="Run the workflow once per screen size and show the results "
                              "together: phone,tablet,desktop (390x844@mobile, 768x1024@mobile, "
                              "1440x900) or your own WxH[@mobile], separated by commas")
    browser.add_argument("--video", action="store_true",
                         help="Record video into the run's report directory")
    browser.add_argument("--slow-mo", type=_slow_mo_ms, default=None, metavar="MS",
                         help="Pause MS milliseconds between browser operations, 0 to 5000 "
                              "(default: the site's own setting, usually 0)")

    output_shots = run_p.add_argument_group("Screenshots")
    output_shots.add_argument("--screenshots", choices=("every", "failures"), default="every",
                              help="Keep a screenshot after every web step (default), or only "
                                   "after a step that failed or was healed. A screenshot step "
                                   "always keeps its own")

    data = run_p.add_argument_group("Data")
    data.add_argument("--vars", metavar="JSON",
                      help='Variable overrides, e.g. \'{"query":"Dune"}\'')
    data.add_argument("--data", metavar="FILE",
                      help="JSON array of variable objects; runs the workflow once per row")

    healing = run_p.add_argument_group("Healing")
    healing.add_argument("--heal", type=int, default=0, metavar="N",
                         help="Max heal attempts per failed step (default 0, capped at 3). "
                              "The embed-direct rung works with no API key; set "
                              "GROQ_API_KEY, GEMINI_API_KEY or ANTHROPIC_API_KEY for "
                              "the AI rungs too")
    healing.add_argument("--no-heal-cache", action="store_true",
                         help="Ignore heal_cache.json and resolve every heal through the "
                              "cascade. Use it to measure what the cascade can actually do, "
                              "rather than replaying answers it recorded earlier")

    output = run_p.add_argument_group("Output")
    output.add_argument("--ci", action="store_true",
                        help="Print a structured JSON run summary to stdout")
    output.add_argument("--ci-output", metavar="FILE",
                        help="Also write that summary to FILE")
    output.add_argument("--allure-serve", action="store_true",
                        help="Open the Allure report when the run finishes")

    diagnostics = run_p.add_argument_group("Diagnostics")
    diagnostics.add_argument("--shadow", action="store_true",
                             help="Run every resolver strategy in the background and log drift")
    run_p.set_defaults(func=cmd_run, quiet=False, needs_project=True)

    # ── init ──────────────────────────────────────────────────────────────────
    init_p = sub.add_parser(
        "init", help="Make a project folder for your logins, flows and reports",
        description="Make (or complete) a Stepper project folder: stepper.toml, a .env "
                    "for logins, sites/ and domains/ for your flows and apps, reports/ "
                    "and artifacts/. Never overwrites a file.",
    )
    init_p.add_argument("folder", nargs="?", help="Where (default: here)")
    browser_group = init_p.add_mutually_exclusive_group()
    browser_group.add_argument("--browser", action="store_true",
                               help="Install the browser (chromium) after making the project")
    browser_group.add_argument("--no-browser", action="store_true",
                               help="Do not install the browser, and do not ask")
    init_p.set_defaults(func=cmd_init, quiet=True)

    # ── install-browser ───────────────────────────────────────────────────────
    ib_p = sub.add_parser(
        "install-browser", help="Install the browser web flows run in (chromium)",
        description="Install chromium with the python that runs Stepper, so no "
                    "`playwright` command on PATH is needed. Does nothing when "
                    "BROWSER_EXECUTABLE_PATH names a browser you already have.",
    )
    ib_p.set_defaults(func=cmd_install_browser, quiet=True)

    # ── list ──────────────────────────────────────────────────────────────────
    list_p = sub.add_parser(
        "list", help="List available workflows, grouped by site",
        description="List every workflow on disk with its step count and description.",
    )
    list_p.add_argument("--site", metavar="SITE",
                        help="Only this site, by name (saucedemo) or prefix (sd)")
    list_p.add_argument("--json", action="store_true",
                        help="As JSON, with validity, readiness and last run (list_flows)")
    list_p.set_defaults(func=cmd_list, quiet=True)

    # ── runs ──────────────────────────────────────────────────────────────────
    runs_p = sub.add_parser(
        "runs", help="List past runs, or show one run's report",
        description="Past runs from reports/, newest first. Give a run id to see "
                    "that run: its failures, steps, screenshots and log tail.",
    )
    runs_p.add_argument("run_id", nargs="?", help="A run id from the list")
    runs_p.add_argument("--flow", metavar="NAME", help="Only runs of this workflow")
    runs_p.add_argument("--status", choices=("passed", "failed", "healed", "incomplete"),
                        help="Only runs with this status")
    runs_p.add_argument("--limit", type=int, default=20, help="How many (default 20)")
    runs_p.add_argument("--json", action="store_true", help="As JSON (list_runs / read_run)")
    runs_p.set_defaults(func=cmd_runs, quiet=True)

    # ── compare ───────────────────────────────────────────────────────────────
    compare_p = sub.add_parser(
        "compare", help="What a change did to a page: problems that are new, fixed or still there",
        description="Compare the page checks of two saved runs of one flow. Exits 0 with "
                    "nothing new, 1 with a new problem, 2 when something was not compared.",
    )
    side = "a run id, or several separated by commas; one id of a --viewports run brings all its sizes"
    compare_p.add_argument("before", help=f"The old version: {side}")
    compare_p.add_argument("after", help="The new version, named the same way")
    compare_p.add_argument("--json", action="store_true", help="As JSON")
    compare_p.set_defaults(func=cmd_compare, quiet=True)

    # ── schedule ──────────────────────────────────────────────────────────────
    schedule_p = sub.add_parser(
        "schedule", help="Run flows on a schedule, started by the computer's own scheduler",
        description="Flows that run on their own at set times: launchd on macOS, the user's "
                    "crontab on Linux, Task Scheduler on Windows. Needs a project folder.",
    )
    schedule_sub = schedule_p.add_subparsers(title="Schedule commands", metavar="<schedule-command>")

    s_list = schedule_sub.add_parser("list", help="List schedules, their next run and last result")
    s_list.add_argument("--json", action="store_true", help="As JSON (list_schedules)")
    s_list.set_defaults(func=cmd_schedule_list, quiet=True, needs_project=True)

    s_add = schedule_sub.add_parser(
        "add", help="Make a schedule and install its OS job",
        description="Exactly one of --daily, --weekly, --every. --at is required with "
                    "--weekly, optional with --every (default 00:00), refused with --daily.")
    s_add.add_argument("--flow", action="append", required=True, metavar="NAME",
                       help="A flow to run; repeat it to run several, in this order")
    kind = s_add.add_mutually_exclusive_group(required=True)
    kind.add_argument("--daily", metavar="HH:MM", help="Every day at this time")
    kind.add_argument("--weekly", metavar="DAYS", help="On these days: mon,tue,wed,thu,fri,sat,sun")
    kind.add_argument("--every", type=int, metavar="N",
                      help="Every N hours: 1, 2, 3, 4, 6, 8 or 12")
    s_add.add_argument("--at", metavar="HH:MM", help="The time (see above)")
    s_add.add_argument("--label", metavar="TEXT", help="A name for the schedule (up to 60 characters)")
    s_add.set_defaults(func=cmd_schedule_add, quiet=True, needs_project=True)

    for name, verb, text in (
            ("remove", "removed", "Remove the OS job and the schedule"),
            ("pause", "paused", "Remove the OS job; keep the schedule"),
            ("resume", "resumed", "Install the OS job again")):
        one = schedule_sub.add_parser(name, help=text)
        one.add_argument("id", help="A schedule id from `schedule list`")
        one.set_defaults(func=_cmd_schedule_change(name, verb), quiet=True, needs_project=True)
    run_now = schedule_sub.add_parser(
        "run-now", help="Run a schedule's flows now, in the foreground",
        description="Runs the flows in order, prints each run id and status, records the "
                    "last result. Works on a paused schedule. Exits 1 unless every run passed.")
    run_now.add_argument("id", help="A schedule id from `schedule list`")
    run_now.set_defaults(func=cmd_schedule_run_now, quiet=True, needs_project=True)
    fire_p = schedule_sub.add_parser(
        "fire", help="Run by the OS scheduler, not by hand",
        description="What the OS job runs. Like run-now, but a paused schedule runs nothing "
                    "and an unknown id is an error naming the OS job to remove.")
    fire_p.add_argument("id", help="A schedule id")
    fire_p.set_defaults(func=cmd_schedule_fire, quiet=True, needs_project=True)
    schedule_p.set_defaults(func=lambda a, p: (schedule_p.print_help(), 0)[1])

    # ── delete ────────────────────────────────────────────────────────────────
    delete_p = sub.add_parser(
        "delete", help="Delete a run report, one screenshot, or a flow you saved",
        description="Deletes from your project folder only. Refuses a run that is still "
                    "running, a flow that ships with Stepper, and a flow a schedule uses. "
                    "Asks first at a terminal; elsewhere it needs --yes.")
    delete_sub = delete_p.add_subparsers(title="Delete commands", metavar="<delete-command>")
    d_run = delete_sub.add_parser("run", help="Delete runs' report folders")
    d_run.add_argument("run_ids", nargs="+", metavar="RUN_ID", help="A run id from `runs`")
    d_run.set_defaults(func=cmd_delete_run, quiet=True, needs_project=True)
    d_shot = delete_sub.add_parser("screenshot", help="Delete one screenshot of a run")
    d_shot.add_argument("run_id", metavar="RUN_ID", help="A run id from `runs`")
    d_shot.add_argument("name", metavar="NAME", help="A screenshot file name, such as cart.png")
    d_shot.set_defaults(func=cmd_delete_screenshot, quiet=True, needs_project=True)
    d_flow = delete_sub.add_parser("flow", help="Delete a flow saved in your project folder")
    d_flow.add_argument("name", metavar="NAME", help="A flow name from `list`")
    d_flow.set_defaults(func=cmd_delete_flow, quiet=True, needs_project=True)
    for one in (d_run, d_shot, d_flow):
        one.add_argument("--yes", action="store_true", help="Do not ask first")
    delete_p.set_defaults(func=lambda a, p: (delete_p.print_help(), 0)[1])

    # ── actions ───────────────────────────────────────────────────────────────
    actions_p = sub.add_parser(
        "actions", help="List every registered action and what it does",
        description="List the actions a workflow's \"action\" field can name. "
                    "Descriptions come from each action class's docstring.",
    )
    actions_p.add_argument("--site", metavar="SITE",
                           help="Only this site's actions, by name (saucedemo) or prefix (sd)")
    actions_p.set_defaults(func=cmd_actions, quiet=True)

    # ── validate ──────────────────────────────────────────────────────────────
    validate_p = sub.add_parser(
        "validate", help="Check a workflow without launching a browser",
        description="Check that every step names a registered action and carries a "
                    "description. Launches nothing and writes nothing. Exits 1 if "
                    "any workflow is invalid, so it works as a CI gate.",
        epilog="Examples\n"
               "  validate                    every workflow\n"
               "  validate hello_stepper      just this one\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    validate_p.add_argument("workflows", nargs="*", metavar="WORKFLOW",
                            help="Workflow names or paths (default: all of them)")
    validate_p.add_argument("--json", action="store_true",
                            help="Print every issue as JSON (path, code, fix, did_you_mean). "
                                 "'-' as the workflow reads one from stdin.")
    validate_p.set_defaults(func=cmd_validate, quiet=True)

    # ── book / blocks / schema / mcp — building flows ─────────────────────────
    book_p = sub.add_parser(
        "book", help="Read the Stepper book: rules, blocks, domains, recipes",
        description="One entry point to everything an agent or a person needs to "
                    "build a flow. Block, domain and type chapters are generated "
                    "from the code.",
        epilog="Examples\n  book                 contents\n  book start-here\n"
               "  book sd_checkout     one block\n  book domain/db\n  book recipes\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    book_p.add_argument("chapter", nargs="?", default=None, metavar="CHAPTER")
    book_p.set_defaults(func=cmd_book, quiet=True)

    blocks_p = sub.add_parser(
        "blocks", help="Search the blocks a step can use",
        description="Find blocks (registered actions) by words, domain or component.",
    )
    blocks_p.add_argument("query", nargs="*", metavar="WORD")
    blocks_p.add_argument("--domain", metavar="DOMAIN")
    blocks_p.add_argument("--component", metavar="NAME")
    blocks_p.add_argument("--limit", type=int, default=20)
    blocks_p.add_argument("--json", action="store_true")
    blocks_p.set_defaults(func=cmd_blocks, quiet=True)

    schema_p = sub.add_parser(
        "schema", help="Print the block catalog, a JSON Schema, or the planner prompt",
        description="Everything here is generated from the action registry.",
    )
    schema_p.add_argument("--format", choices=("catalog", "json-schema", "prompt"),
                          default="catalog")
    schema_p.set_defaults(func=cmd_schema, quiet=True)

    mcp_p = sub.add_parser(
        "mcp", help="Serve the flow-building tools over MCP (stdio)",
        description="book, find_blocks, make_step, validate_flow, save_flow. "
                    "Needs the mcp extra.",
    )
    mcp_p.add_argument("--job", action="store_true",
                       help="Serve a job runner (a queue worker): a run that did not start "
                            "or timed out is a tool error, env from the caller is refused, "
                            "and the answer lists report.zip and screenshots as artifacts")
    mcp_p.add_argument("--allow-domains", metavar="LIST",
                       help="With --job: the domains a run may open, comma-separated "
                            "(default web,http,db,noop — every domain but mac)")
    mcp_p.add_argument("--show", action="store_true",
                       help="With --job: run the browser visibly on this machine's screen "
                            "(jobs cannot ask for it themselves)")
    mcp_p.add_argument("--approved", metavar="FILE",
                       help="Protected mode: only list, run and read the read-only API flows in "
                            "this file (docs/protected-mode.md)")
    mcp_p.set_defaults(func=cmd_mcp, quiet=True)

    ui_p = sub.add_parser(
        "ui", help="Serve the local web UI on 127.0.0.1",
        description="Browse flows, read run reports and start runs from a page that only "
                    "this machine can reach, behind a per-launch token. Needs the ui extra.",
    )
    ui_p.add_argument("--port", type=int, default=0,
                      help="Port to listen on (default: a free one)")
    ui_p.add_argument("--max-parallel", type=_parallel, default=3, metavar="N",
                      help="Runs going at once, 1 to 8 (default 3)")
    ui_p.add_argument("--no-browser", action="store_true",
                      help="Do not open the browser")
    ui_p.add_argument("--foreground", action="store_true",
                      help="With --open: when no server runs, serve in this process "
                           "(until it stops) instead of in the background")
    ui_mode = ui_p.add_mutually_exclusive_group()
    ui_mode.add_argument("--open", action="store_true",
                         help="Open the running server, starting one in the background if needed")
    ui_mode.add_argument("--stop", action="store_true", help="Stop the running server")
    ui_mode.add_argument("--install-launcher", action="store_true",
                         help="Install a Stepper app that runs `stepper ui --open`")
    ui_mode.add_argument("--uninstall-launcher", action="store_true",
                         help="Remove the launcher")
    ui_p.set_defaults(func=cmd_ui, quiet=True)

    # ── heal ──────────────────────────────────────────────────────────────────
    heal_p = sub.add_parser(
        "heal", help="Review and apply self-healing suggestions",
        description="Work with the heal suggestions a --heal run produced.",
    )
    heal_sub = heal_p.add_subparsers(title="Subcommands", metavar="<subcommand>",
                                     dest="heal_command")
    apply_p = heal_sub.add_parser(
        "apply", help="Apply heal_suggestions.json to a workflow",
        description="Show each suggested selector change and, once confirmed, "
                    "write it into the workflow JSON.",
    )
    apply_p.add_argument("workflow", metavar="WORKFLOW",
                         help="Workflow name or path to patch")
    apply_p.add_argument("--yes", action="store_true",
                         help="Skip the confirmation prompt")
    apply_p.set_defaults(func=cmd_heal_apply, quiet=True)
    heal_p.set_defaults(func=lambda a, p: (heal_p.print_help(), 0)[1])

    # ── brightsky ─────────────────────────────────────────────────────────────
    brightsky_p = sub.add_parser(
        "brightsky", help="Verify BrightSky workflows and report the runs back",
        description="Run BrightSky workflow versions headless and report each run "
                    "to the backend. Needs BRIGHTSKY_API_URL and "
                    "BRIGHTSKY_BRIDGE_TOKEN (from the environment or .env).",
    )
    brightsky_sub = brightsky_p.add_subparsers(title="Subcommands", metavar="<subcommand>",
                                               dest="brightsky_command")
    verify_p = brightsky_sub.add_parser(
        "verify", help="Verify one workflow, or every version in the queue",
        description="Fetch a workflow's current version, run it, and report the run. "
                    "A healed step is reported failed and proposed as a new version. "
                    "Exits 0 when every run passed, 1 when any failed or healed, "
                    "3 for bad input or config, or a rejected token.",
        epilog="Examples\n"
               "  brightsky verify openlibrary-find-author\n"
               "  brightsky verify openlibrary-find-author --version 2 --show\n"
               "  brightsky verify --all-unverified\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    verify_p.add_argument("slug", nargs="?", metavar="SLUG",
                          help="The workflow's slug, e.g. openlibrary-find-author")
    verify_p.add_argument("--all-unverified", action="store_true",
                          help="Verify every version in the verification queue, "
                               "oldest first, with no cap")
    verify_p.add_argument("--version", metavar="N",
                          help="Only verify if N is the workflow's current version "
                               "(the backend serves no other)")
    verify_p.add_argument("--show", action="store_true",
                          help="Show the browser window (default: headless)")
    verify_p.set_defaults(func=cmd_brightsky_verify, quiet=False)
    brightsky_p.set_defaults(func=lambda a, p: (brightsky_p.print_help(), 0)[1])

    return parser


# ── Backwards compatibility ───────────────────────────────────────────────────

def normalize_argv(argv: list[str]) -> tuple[list[str], str | None]:
    """
    Accept the flag-only syntax that predates these commands.

    `--workflow X` becomes `run X`, `--apply-heals X` becomes `heal apply X`.
    Returns the rewritten argv and a note to show once, or None when the caller
    already used a command.
    """
    if not argv or argv[0] in _COMMANDS or argv[0] in ("-h", "--help"):
        return argv, None

    if "--apply-heals" in argv:
        i = argv.index("--apply-heals")
        if i + 1 >= len(argv):
            return argv, None                      # let argparse report it
        rewritten = ["heal", "apply", argv[i + 1]]
        if "--yes" in argv:
            rewritten.append("--yes")
        return rewritten, "'--apply-heals X' is now 'heal apply X'"

    legacy_run = any(a in ("--workflow", "--task") or
                     a.startswith(("--workflow=", "--task=")) for a in argv)
    if legacy_run:
        return ["run", *argv], "'--workflow X' is now 'run X'"

    return argv, None


# ── Entry point ───────────────────────────────────────────────────────────────

_console_handlers_lock = Lock()
_console_handlers: dict[logging.Handler, tuple[logging.Formatter | None, int]] = {}


@contextmanager
def _redact_console_logs():
    # Each invocation has its own value scope, but root handlers are shared.
    with _console_handlers_lock:
        handlers = [
            handler for handler in logging.getLogger().handlers
            if isinstance(handler, logging.StreamHandler)
        ]
        for handler in handlers:
            formatter, count = _console_handlers.get(handler, (handler.formatter, 0))
            if count == 0:
                handler.setFormatter(RedactingFormatter(formatter))
            _console_handlers[handler] = (formatter, count + 1)
    try:
        yield
    finally:
        with _console_handlers_lock:
            for handler in handlers:
                formatter, count = _console_handlers[handler]
                if count == 1:
                    handler.setFormatter(formatter)
                    del _console_handlers[handler]
                else:
                    _console_handlers[handler] = (formatter, count - 1)


def run_cli(pipeline, argv: list[str] | None = None) -> int:
    """
    Parse argv and dispatch. `pipeline` is the main module holding the run API.

    Returns the process exit code: 0 for success, 1 for a failed run or an
    invalid workflow, 2 for a usage error (argparse's own convention).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, deprecation = normalize_argv(argv)

    parser = build_parser()
    args   = parser.parse_args(argv)

    if not getattr(args, "func", None):
        parser.print_help()
        return 0

    # Read-only commands print their own complete output, so the pipeline's
    # per-step INFO logging is noise there; a run wants to see it.
    logging.basicConfig(
        level=logging.WARNING if getattr(args, "quiet", False) else logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    # A protected run reads no .env and needs no project: its file says everything.
    protected_run = getattr(args, "approved", None) is not None
    if not protected_run:
        pipeline.load_env()

    if deprecation:
        print(f"note: {deprecation} — the old form still works.", file=sys.stderr)

    # Imported here rather than reached for through `pipeline`: an exception
    # class is not part of the injected pipeline's surface, and every test
    # double would otherwise have to carry one.
    from stepper.engine.domain import DomainNotReadyError
    from stepper.engine.planner.validator import PlanValidationError
    from stepper.bootstrap import project

    if getattr(args, "needs_project", False) and not protected_run and not _ensure_project(project):
        return 1

    with form_scope(set()), _redact_console_logs():
        try:
            return args.func(args, pipeline)
        except (CommandError, DomainNotReadyError, PlanValidationError, project.NoProject) as exc:
            # A workflow that fails validation is the user's input, not a crash:
            # the message names every bad step, so a traceback adds nothing.
            print(redact_text(f"error: {exc}"), file=sys.stderr)
            return 1
        except KeyboardInterrupt as exc:
            print(f"\n{str(exc) or 'interrupted'}", file=sys.stderr)
            return getattr(exc, "exit_code", 130)
        except Exception:
            if args.func is not cmd_run:
                raise
            print(redact_text(traceback.format_exc()), end="", file=sys.stderr)
            return 1
