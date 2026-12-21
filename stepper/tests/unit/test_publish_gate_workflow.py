"""The release build must verify CI before checking out the captured commit,
and the automatic path must release only a tested push to main."""

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/publish.yml"


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def test_publish_build_requires_ci_before_pinned_checkout():
    build = _workflow()["jobs"]["build"]
    steps = build["steps"]
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    gate = next((step for step in steps if step.get("id") == "verify_release_ci"), None)

    assert gate is not None and steps.index(gate) < steps.index(checkout), (
        "release checkout can proceed without verified CI"
    )
    assert checkout.get("with", {}).get("ref") == "${{ env.RELEASE_SHA }}"
    assert steps[steps.index(checkout) + 1].get("id") == "verify_release_checkout"
    # Both ways in pin the commit: the tested CI head, or the release's own commit.
    assert build["env"]["RELEASE_SHA"] == (
        "${{ github.event_name == 'workflow_run' && github.event.workflow_run.head_sha || github.sha }}"
    )
    assert 'os.environ["RELEASE_SHA"]' in gate["run"]


def test_automatic_release_only_after_a_green_push_to_main():
    workflow = _workflow()
    triggers = workflow[True] if True in workflow else workflow["on"]  # YAML 1.1 reads `on` as True
    assert triggers["workflow_run"] == {
        "workflows": ["CI"], "types": ["completed"], "branches": ["main"],
    }
    condition = " ".join(workflow["jobs"]["release"]["if"].split())
    for clause in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_branch == 'main'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert clause in condition


def test_build_runs_only_for_a_release_this_run_created_or_a_manual_one():
    build = _workflow()["jobs"]["build"]
    condition = " ".join(build["if"].split())
    assert build["needs"] == "release"
    assert "github.event_name == 'release'" in condition
    assert "needs.release.outputs.created == 'true'" in condition
