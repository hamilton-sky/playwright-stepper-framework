"""The release build must verify CI before checking out the captured commit."""

from pathlib import Path

import yaml


def test_publish_build_requires_ci_before_pinned_checkout():
    workflow_path = Path(__file__).resolve().parents[3] / ".github/workflows/publish.yml"
    steps = yaml.safe_load(workflow_path.read_text())["jobs"]["build"]["steps"]
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    gate = next((step for step in steps if step.get("id") == "verify_release_ci"), None)

    assert gate is not None and steps.index(gate) < steps.index(checkout), (
        "release checkout can proceed without verified CI"
    )
    assert checkout.get("with", {}).get("ref") == "${{ github.sha }}"
    assert steps[steps.index(checkout) + 1].get("id") == "verify_release_checkout"
