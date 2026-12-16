import importlib.metadata
import sys

import pytest

from conftest import REPO, stepper_subprocess


# `stepper --version` prints `stepper <version>` (the installed distribution's version) and
# exits 0, with no project folder and no network.
def test_version_prints_the_installed_distribution_version(clean_env, monkeypatch, capsys):
    from conftest import run_cli_in_process
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.8.7")
    with pytest.raises(SystemExit) as exc:
        run_cli_in_process(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "stepper 9.8.7"


# In a checkout that is not installed as a package, it prints `stepper` followed by
# `unknown (not installed)` and still exits 0.
def test_version_in_an_uninstalled_checkout_says_unknown(tmp_path):
    try:
        importlib.metadata.version("playwright-stepper-framework")
        pytest.skip("the package is installed on this host")
    except importlib.metadata.PackageNotFoundError:
        pass
    p = stepper_subprocess(["--version"], cwd=tmp_path)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "stepper unknown (not installed)"
