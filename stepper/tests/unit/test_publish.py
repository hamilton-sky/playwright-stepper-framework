"""`stepper publish`: chosen runs, sent to the results repo. Against a bare git repo on disk."""
import json
import subprocess  # nosec B404 - the tests run git with argv lists

import pytest

from stepper import cli, publish
from stepper.bootstrap import pipeline, project
from stepper.engine.reporter import run_lock

ONE, TWO, THREE = (f"2026-12-20_10-00-0{n}_shop_001" for n in (1, 2, 3))


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args],  # nosec B603 B607
                          check=True, capture_output=True, text=True).stdout.strip()


def files(bare):
    return set(git(bare, "ls-tree", "-r", "--name-only", "main").splitlines())


@pytest.fixture
def bare(tmp_path, monkeypatch):
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "t")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "t@example.com")
    folder = tmp_path / "results.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(folder))
    return folder


@pytest.fixture
def reports(tmp_path, monkeypatch, bare):
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userhome"))
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    monkeypatch.setenv("STEPPER_RESULTS", bare.as_uri())
    folder = project.reports_dir()
    for run_id in (ONE, TWO):
        make_run(folder, run_id)
    return folder


def make_run(folder, run_id, **meta):
    (folder / run_id / "screenshots").mkdir(parents=True)
    (folder / run_id / "summary.json").write_text(json.dumps({"id": run_id}))
    (folder / run_id / "metadata.json").write_text(json.dumps(meta))
    (folder / run_id / "screenshots" / "cart.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00")
    for local in ("run.lock", "launch.json", "report.zip"):
        (folder / run_id / local).write_text("{}")


def seed(tmp_path, bare, name, text):
    """Someone else's push."""
    other = tmp_path / f"other-{name.strip('.')}"
    git(tmp_path, "clone", "-q", str(bare), str(other))
    git(other, "checkout", "-q", "-B", "main")
    (other / name).write_text(text)
    git(other, "add", "-f", name)
    git(other, "commit", "-qm", name)
    git(other, "push", "-q", "origin", "main")


def test_a_run_goes_to_an_empty_repo_without_the_local_files(reports, bare, capsys):
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    assert files(bare) == {f"reports/{ONE}/{f}" for f in
                           ("summary.json", "metadata.json", "screenshots/cart.png")}
    assert "published, commit" in capsys.readouterr().out


def test_other_files_stay_and_an_ignored_reports_folder_is_no_obstacle(reports, bare, tmp_path):
    seed(tmp_path, bare, ".gitignore", "reports/\n")
    assert cli.run_cli(pipeline, ["publish", ONE, TWO, "--yes"]) == 0
    assert cli.run_cli(pipeline, ["publish", TWO, "--yes"]) == 0
    found = files(bare)
    assert ".gitignore" in found and {f.split("/")[1] for f in found if "/" in f} == {ONE, TWO}


def test_publishing_twice_makes_one_commit(reports, bare, capsys):
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    assert "already published" in capsys.readouterr().out
    assert git(bare, "rev-list", "--count", "main") == "1"


def test_another_run_with_the_same_id_is_never_written_over(reports, bare, capsys):
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    before = git(bare, "rev-parse", "main")
    (reports / ONE / "summary.json").write_text('{"id": "another computer"}')
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 1
    assert "already has" in capsys.readouterr().err
    assert git(bare, "rev-parse", "main") == before


def test_a_push_that_lost_the_race_is_tried_again(reports, bare, tmp_path, monkeypatch):
    seed(tmp_path, bare, "first.txt", "1")
    real, raced = publish._git, []

    def git_with_a_rival(*args, cwd=None):
        if args[0] == "push" and not raced:
            raced.append(1)
            seed(tmp_path, bare, "rival.txt", "2")
        return real(*args, cwd=cwd)

    monkeypatch.setattr(publish, "_git", git_with_a_rival)
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    assert raced and {"first.txt", "rival.txt", f"reports/{ONE}/summary.json"} <= files(bare)


def test_one_size_of_a_viewports_run_brings_the_others(reports, bare):
    make_run(reports, THREE, size_run={"group": "g", "size": "phone", "row": 1})
    (reports / TWO / "metadata.json").write_text(
        json.dumps({"size_run": {"group": "g", "size": "desktop", "row": 1}}))
    assert cli.run_cli(pipeline, ["publish", THREE, "--yes"]) == 0
    assert {f.split("/")[1] for f in files(bare)} == {TWO, THREE}


def test_without_yes_nothing_is_sent(reports, bare, capsys, monkeypatch):
    assert cli.run_cli(pipeline, ["publish", ONE]) == 1
    assert "--yes" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert cli.run_cli(pipeline, ["publish", ONE]) == 0
    assert "Nothing published" in capsys.readouterr().out
    assert git(bare, "for-each-ref") == ""


def test_a_running_or_unknown_run_is_refused(reports, bare, capsys):
    held = run_lock.hold(reports / ONE / "run.lock")
    try:
        assert cli.run_cli(pipeline, ["publish", TWO, ONE, "--yes"]) == 1
    finally:
        held.close()
    assert "still running" in capsys.readouterr().err
    assert cli.run_cli(pipeline, ["publish", THREE, "--yes"]) == 1
    assert "no run" in capsys.readouterr().err
    assert git(bare, "for-each-ref") == ""


def test_a_link_out_of_the_run_is_not_followed(reports, bare, tmp_path):
    (tmp_path / "private.txt").write_text("private")
    (reports / ONE / "link.txt").symlink_to(tmp_path / "private.txt")
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 0
    assert f"reports/{ONE}/link.txt" not in files(bare)


def test_a_project_without_a_results_repo_says_what_to_set(reports, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("STEPPER_RESULTS")
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 1
    assert "no results repo" in capsys.readouterr().err
    monkeypatch.setenv("STEPPER_RESULTS", str(tmp_path))
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 1
    assert "to be a git URL" in capsys.readouterr().err


def test_a_repo_that_cannot_be_reached_is_an_error_with_gits_words(reports, tmp_path, monkeypatch, capsys):
    folder = project.reports_dir()
    monkeypatch.setenv("STEPPER_RESULTS", (tmp_path / "nowhere.git").as_uri())
    make_run(project.reports_dir(), ONE)
    assert folder != project.reports_dir()
    assert cli.run_cli(pipeline, ["publish", ONE, "--yes"]) == 1
    assert "could not open" in capsys.readouterr().err
