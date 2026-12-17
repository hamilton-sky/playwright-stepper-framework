"""Offline gh api transport for the release workflow acceptance fixtures."""

import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def reply(payload, jq=None):
    if jq:
        subprocess.run(["jq", "-c", jq], input=json.dumps(payload), text=True, check=True)
    else:
        print(json.dumps(payload))


def main(args):
    assert args.pop(0) == "api"
    endpoint = None
    options = {}
    parameters = {}
    while args:
        arg = args.pop(0)
        if arg in ("-f", "--raw-field", "-F", "--field"):
            key, value = args.pop(0).split("=", 1)
            parameters[key] = value
        elif arg in ("-H", "--header", "-q", "--jq", "-X", "--method"):
            options[{"-H": "--header", "-q": "--jq", "-X": "--method"}.get(arg, arg)] = args.pop(0)
        elif arg.startswith("--") and "=" in arg:
            key, value = arg.split("=", 1)
            options[key] = value
        elif arg.startswith("-"):
            options[arg] = True
        else:
            endpoint = arg
    assert options.get("--method", "GET") == "GET"
    uri = urlsplit(endpoint)
    prefix = "/repos/" + os.environ["GITHUB_REPOSITORY"] + "/actions/"
    path = "/" + uri.path.lstrip("/")
    assert path.startswith(prefix)
    resource = path[len(prefix):]
    parameters.update({k: values[-1] for k, values in parse_qs(uri.query).items()})
    page = int(parameters.get("page", 1))

    fixture = json.loads(Path(os.environ["FIXTURE"]).read_text())
    trace = Path(os.environ["TRACE"])
    history = trace.read_text().splitlines() if trace.exists() else []
    with trace.open("a") as stream:
        print(resource, page, file=stream)
    case = fixture["case"]
    if case == "cli-error":
        return 8
    if case == "timeout":
        time.sleep(100)
    if case == "invalid-json":
        print("{")
        return 0
    runs = fixture["runs"]
    after_jobs = any("/jobs " in line for line in history)
    if after_jobs:
        runs = copy.deepcopy(runs)
        if case == "recheck-attempt":
            runs[0]["run_attempt"] += 1
        if case == "recheck-new-run":
            runs.insert(0, dict(runs[0], id=903, run_number=43))
        if case == "recheck-ineligible":
            runs[0]["head_branch"] = "elsewhere"
        if case == "recheck-failure":
            runs[0]["conclusion"] = "failure"

    if resource == "workflows/ci.yml":
        reply(fixture["workflow"], options.get("--jq"))
        return 0
    if resource == "workflows/17/runs":
        rows, key = runs, "workflow_runs"
        reported = len(rows)
    elif resource.startswith("runs/"):
        parts = resource.split("/")
        run = next((row for row in runs if str(row["id"]) == parts[1]), None)
        if run is None:
            return 4
        if len(parts) == 2:
            if case == "contradictory-run":
                run = dict(run, id=999)
            elif case == "contradictory-workflow":
                run = dict(run, workflow_id=999)
            reply(run, options.get("--jq"))
            return 0
        if parts[2:5] == ["attempts", str(run["run_attempt"]), "jobs"]:
            key = "jobs"
            if run["id"] == 901:
                rows = [dict(job, run_id=901) for job in fixture["old_jobs"]]
                reported = len(rows)
            else:
                rows = fixture["jobs"]
                reported = fixture["job_count"]
        elif parts[2:] == ["attempts", str(run["run_attempt"])]:
            reply(run, options.get("--jq"))
            return 0
        elif parts[2:] in (["attempts", "1", "jobs"], ["jobs"]):
            rows, key = fixture["old_jobs"], "jobs"
            reported = len(rows)
        else:
            return 4
    else:
        return 4

    # One receipt per synthetic page keeps page handling observable in a small fixture.
    pages = [{key: [row], "total_count": reported} for row in rows]
    pages = pages or [{key: [], "total_count": reported}]
    if case == "truncated-page" and key == "jobs":
        pages = pages[:-1]
    if case == "page-error" and key == "jobs" and ("--paginate" in options or page > 1):
        if "--paginate" in options:
            reply(pages[0], options.get("--jq"))
        return 9
    if case == "after-run-error" and key == "jobs":
        return 8
    if "--paginate" in options:
        if "--slurp" in options:
            reply(pages, options.get("--jq"))
        else:
            for body in pages:
                reply(body, options.get("--jq"))
    else:
        if "-i" in options or "--include" in options:
            print("HTTP/2 200 OK")
            if page < len(pages):
                print(f"Link: <https://api.github.com{path}?page={page + 1}>; rel=\"next\"")
            print()
        reply(pages[page - 1] if page <= len(pages) else {key: [], "total_count": reported},
              options.get("--jq"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
