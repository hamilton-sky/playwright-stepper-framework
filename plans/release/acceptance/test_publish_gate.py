import json
import os
import re
import shlex
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[3]
SHA = "a" * 40
OTHER_SHA = "b" * 40
REPO = "example-owner/release-project"
REPOSITORY = {"id": 12, "full_name": REPO, "name": REPO.split("/")[1]}
JOB_NAMES = ("Unit Tests", "Integration Tests", "Clean Install", "Windows")


def evidence(case):
    run = {
        "id": 902, "workflow_id": 17, "run_number": 42, "run_attempt": 2,
        "name": "CI", "path": ".github/workflows/ci.yml", "head_sha": SHA,
        "event": "push", "head_branch": "main", "repository": REPOSITORY,
        "head_repository": REPOSITORY, "status": "completed", "conclusion": "success",
    }
    workflow = {"id": 17, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active"}
    old = dict(run, id=901, run_number=41, run_attempt=1)
    jobs = [
        {"id": 101 + index, "run_id": 902, "run_attempt": 2, "head_sha": SHA,
         "status": "completed", "conclusion": "success", "name": name}
        for index, name in enumerate(JOB_NAMES)
    ]
    jobs[0].pop("run_attempt")
    old_jobs = [dict(job, id=job["id"] + 10, run_attempt=1) for job in jobs]
    runs = [run, old]
    run_changes = {
        "wrong-sha": {"head_sha": OTHER_SHA},
        "wrong-workflow": {"workflow_id": 18},
        "wrong-repository": {"repository": {"id": 13, "full_name": "someone/else"}},
        "wrong-head-repository": {"head_repository": {"id": 13, "full_name": "someone/else"}},
        "pull-request": {"event": "pull_request"},
        "wrong-branch": {"head_branch": "topic"},
        "latest-pending": {"status": "in_progress", "conclusion": None},
        "latest-failed": {"conclusion": "failure"},
        "latest-cancelled": {"conclusion": "cancelled"},
    }
    if case in run_changes:
        run.update(run_changes[case])
        # Only selection-before-status keeps an older qualifying green run.
        if not case.startswith("latest-"):
            runs.pop()
    if case == "no-run":
        runs.clear()
    if case == "wrong-workflow-name":
        workflow["name"] = "Other workflow"
    if case == "wrong-workflow-path":
        workflow["path"] = ".github/workflows/other.yml"
    if case == "ambiguous-run":
        runs[1]["run_number"] = run["run_number"]
    if case == "duplicate-job":
        jobs.append(dict(jobs[0], id=115))
    if case in ("missing-job", "partial-rerun"):
        jobs.pop()
    if case in ("skipped-job", "cancelled-job", "failed-job"):
        jobs[0]["conclusion"] = {"skipped-job": "skipped", "cancelled-job": "cancelled",
                                 "failed-job": "failure"}[case]
    if case == "wrong-job-sha":
        jobs[0]["head_sha"] = OTHER_SHA
    if case == "wrong-job-run":
        jobs[0]["run_id"] = 901
    if case == "wrong-job-attempt":
        jobs[1]["run_attempt"] = 1
    if case == "job-identity-reused":
        jobs[1]["id"] = jobs[0]["id"]
    return {
        "case": case, "workflow": workflow, "runs": runs, "jobs": jobs,
        "old_jobs": old_jobs, "job_count": len(jobs) + (case == "job-count"),
    }


@pytest.fixture
def workflow():
    return yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())


def checkout_step(steps):
    return next((step for step in steps if step.get("uses", "").startswith("actions/checkout@")), {})


def run_step(tmp_path, step, case, head=SHA):
    if not step:
        return None
    fixture_file = tmp_path / "evidence.json"
    fixture_file.write_text(json.dumps(evidence(case)))
    event = tmp_path / "event.json"
    event.write_text(json.dumps({
        "action": "published", "repository": REPOSITORY, "release": {"tag_name": "v1.2.3"},
    }))
    gh = tmp_path / "gh"
    fixture_script = Path(__file__).with_name("gh_api_fixture.py")
    gh.write_text(f"#!/bin/bash\nexec {shlex.quote(sys.executable)} {shlex.quote(str(fixture_script))} \"$@\"\n")
    gh.chmod(0o700)
    git = tmp_path / "git"
    git.write_text(f"#!/bin/bash\n[[ \"$1\" == rev-parse ]] || exit 2\nprintf '%s\\n' {head}\n")
    git.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path),
        "GITHUB_SHA": SHA, "GITHUB_REPOSITORY": REPO, "GITHUB_REF_NAME": "v1.2.3",
        "GITHUB_EVENT_NAME": "release", "GITHUB_EVENT_PATH": str(event),
        "GITHUB_REF": "refs/tags/v1.2.3", "GH_TOKEN": "fixture-token",
        "GITHUB_WORKSPACE": str(tmp_path), "RUNNER_TEMP": str(tmp_path),
        "FIXTURE": str(fixture_file), "TRACE": str(tmp_path / "api-trace"),
    }
    contexts = {"github.repository": REPO, "github.sha": SHA,
                "github.ref_name": env["GITHUB_REF_NAME"]}
    script = step["run"]
    for expression, value in contexts.items():
        script = re.sub(r"\$\{\{\s*" + re.escape(expression) + r"\s*\}\}", value, script)
    with subprocess.Popen(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=tmp_path, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=70)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            pytest.fail("release step exceeded the outer harness bound")
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def named_step(steps, step_id):
    return next((step for step in steps if step.get("id") == step_id), {})


def assert_ci_gate_before_checkout(steps, gate):
    checkout = checkout_step(steps)
    assert gate and checkout and steps.index(gate) < steps.index(checkout), (
        "the build can reach checkout without a CI verification step"
    )
    assert not gate.get("continue-on-error") and not gate.get("if"), (
        "CI verification must run and fail the build on rejection"
    )


# **P1 — Authorize with current exact-commit proof.** A qualifying latest run and attempt with all three successful receipts permits the pinned release build.
# | Positive envelope | Repository-scoped ci.yml resolves to the expected stable identity. Newest same-repo main push at the event SHA has completed/success on its latest attempt. All three completed/success receipts appear across pages. The recheck selects the same run and attempt. |
def test_authorize_with_current_exact_commit_proof(workflow, tmp_path):
    steps = workflow["jobs"]["build"]["steps"]
    gate = named_step(steps, "verify_release_ci")
    assert_ci_gate_before_checkout(steps, gate)
    result = run_step(tmp_path, gate, "positive")
    assert result.returncode == 0, result.stderr + result.stdout
    requests = (tmp_path / "api-trace").read_text().splitlines()
    assert "workflows/ci.yml 1" in requests
    assert "runs/902/attempts/2/jobs 1" in requests, "the latest attempt's receipts were never requested"
    jobs_index = requests.index("runs/902/attempts/2/jobs 1")
    assert "workflows/17/runs 1" in requests[:jobs_index]
    assert "workflows/17/runs 1" in requests[jobs_index + 1:]
    assert re.fullmatch(r"\$\{\{\s*github\.sha\s*\}\}", checkout_step(steps)["with"]["ref"])
    checkout = named_step(steps, "verify_release_checkout")
    assert checkout, "the release build has no checkout guard"
    result = run_step(tmp_path, checkout, "positive")
    assert result.returncode == 0, result.stderr + result.stdout


# **P2 — Reject insufficient or unstable proof.** Every negative fixture below blocks build and publisher eligibility.
@pytest.mark.parametrize("case", [
    # Missing run | Empty listing.
    "no-run",
    # Commit identity | Different head SHA.
    "wrong-sha",
    # Workflow identity | Another workflow.
    "wrong-workflow", "wrong-workflow-name", "wrong-workflow-path",
    # Repository identity | Different repository, or different head repository.
    "wrong-repository", "wrong-head-repository",
    # Trigger | PR event, or wrong branch.
    "pull-request", "wrong-branch",
    # Selection before status | Newest of two otherwise matching runs pending, failed, or cancelled, with an older green run available in each case.
    "latest-pending", "latest-failed", "latest-cancelled",
    # Required receipts | Run succeeds but one required job is missing, duplicated, skipped, cancelled, or failed.
    "missing-job", "duplicate-job", "skipped-job", "cancelled-job", "failed-job",
    # Receipt identity | Wrong job SHA, contradictory run or job IDs, or mismatching explicit attempt when present. Reusing a receipt identity cannot satisfy two jobs.
    "wrong-job-sha", "wrong-job-run", "wrong-job-attempt", "job-identity-reused",
    # Malformed or incomplete proof | Invalid JSON, contradictory workflow/run IDs, truncated page, or mismatching job count.
    "invalid-json", "contradictory-run", "contradictory-workflow", "truncated-page",
    "job-count", "ambiguous-run",
    # Transport | CLI nonzero, bounded timeout, and failure partway through verification including a subsequent-page API failure.
    "cli-error", "timeout", "after-run-error", "page-error",
    # Recheck changes | Same run with increased attempt, newer qualifying run appears, or selected run stops qualifying during recheck.
    "recheck-attempt", "recheck-new-run", "recheck-ineligible", "recheck-failure",
    # Partial rerun | Latest attempt supplies only some required green jobs, with the remaining green receipts available solely from an older attempt.
    "partial-rerun",
])
def test_reject_insufficient_or_unstable_proof(workflow, tmp_path, case):
    steps = workflow["jobs"]["build"]["steps"]
    gate = named_step(steps, "verify_release_ci")
    assert_ci_gate_before_checkout(steps, gate)
    result = run_step(tmp_path, gate, case)
    assert result.returncode != 0, f"the verifier authorized checkout with {case} evidence"
    assert (tmp_path / "api-trace").exists(), "the verifier rejected the build without consulting CI"


# Checkout mismatch | verify_release_ci executes and exits zero on valid green proof. After checkout, verify_release_checkout exits nonzero when HEAD differs from the event SHA, before any package execution or publisher eligibility.
def test_checkout_mismatch_blocks_pinned_build(workflow, tmp_path):
    steps = workflow["jobs"]["build"]["steps"]
    gate = named_step(steps, "verify_release_ci")
    assert_ci_gate_before_checkout(steps, gate)
    result = run_step(tmp_path, gate, "positive")
    assert result.returncode == 0, result.stderr + result.stdout
    checkout = named_step(steps, "verify_release_checkout")
    assert checkout and steps.index(checkout) == steps.index(checkout_step(steps)) + 1
    assert not checkout.get("continue-on-error") and not checkout.get("if")
    result = run_step(tmp_path, checkout, "positive", head=OTHER_SHA)
    assert result.returncode != 0, "the checkout guard authorized a different commit"


# **P3 — Pin and preserve the promotion path.** Checkout uses github.sha; checkout HEAD must equal the captured event SHA before package execution. Existing tag/version, wheel/UI and artifact checks still lead to the separate PyPI OIDC job on build success.
def test_pin_and_preserve_the_promotion_path(workflow):
    build, publish = (workflow["jobs"][job] for job in ("build", "publish"))
    steps = build["steps"]
    gate = named_step(steps, "verify_release_ci")
    assert_ci_gate_before_checkout(steps, gate)
    assert build.get("permissions") == {"contents": "read", "actions": "read"}
    assert re.fullmatch(r"\$\{\{\s*github\.token\s*\}\}", gate.get("env", {}).get("GH_TOKEN", ""))
    assert all("GH_TOKEN" not in scope.get("env", {}) for scope in (workflow, build, publish))
    assert all("GH_TOKEN" not in step.get("env", {}) for step in steps if step is not gate)
    checkout = checkout_step(steps)
    assert re.fullmatch(r"\$\{\{\s*github\.sha\s*\}\}", checkout.get("with", {}).get("ref", ""))
    guard = named_step(steps, "verify_release_checkout")
    assert guard and steps.index(guard) == steps.index(checkout) + 1
    commands = "\n".join(step.get("run", "") for step in steps[steps.index(guard) + 1:])
    earlier_commands = "\n".join(step.get("run", "") for step in steps[:steps.index(guard)]
                                  if step is not gate)
    assert "python -m build" not in earlier_commands, "package execution precedes checkout verification"
    for check in ("python -m build", "twine check", "GITHUB_REF_NAME", "dist/*.whl", "db_smoke",
                  "[ui]", "stepper ui --help", "stepper.ui.app", "403"):
        assert check in commands, f"the release build dropped its {check} check"
    upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
    download = next(step for step in publish["steps"]
                    if step.get("uses", "").startswith("actions/download-artifact@"))
    assert upload["with"]["name"] == download["with"]["name"]
    assert upload["with"]["path"].rstrip("/") == download["with"]["path"].rstrip("/") == "dist"
    assert publish["needs"] in ("build", ["build"])
    assert publish.get("if", "${{ success() }}") in ("${{ success() }}", "success()")
    assert publish["environment"] == "pypi"
    assert publish["permissions"] == {"id-token": "write"}
    assert any(step.get("uses", "").startswith("pypa/gh-action-pypi-publish@") for step in publish["steps"])
