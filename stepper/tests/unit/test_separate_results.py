"""Results kept apart from the checked repo: the settings, who reads them, and what a run records."""
import json
import subprocess  # nosec B404 - the tests run git with argv lists
import sys

import pytest

from stepper import agent_api, cli
from stepper.bootstrap import checked_repo, pipeline, project

RUN = "2026-12-20_10-00-00_shop_001"


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t",  # nosec B603 B607
                           *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for var in ("STEPPER_RESULTS", "STEPPER_CHECK_REPO"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "userhome"))


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "app" / "e2e")
    (tmp_path / "results").mkdir()
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    return folder


def configure(home, text):
    with (home / project.MARKER).open("a", encoding="utf-8") as fh:
        fh.write(text)


toml = pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib is new in Python 3.11")


# ── where results go ──────────────────────────────────────────────────────────

def test_without_the_settings_nothing_moves(home):
    assert project.reports_dir() == home / "reports"
    assert project.check_repo() is None
    assert checked_repo.checked_repo() is None


@toml
def test_a_relative_path_is_read_from_the_projects_folder(home, tmp_path, monkeypatch):
    configure(home, '[results]\nlocation = "../../results"\n[check]\nrepo = ".."\n')
    monkeypatch.chdir(tmp_path / "userhome" if (tmp_path / "userhome").exists() else tmp_path)
    assert project.reports_dir() == tmp_path / "results" / "reports"
    assert project.check_repo() == tmp_path / "app"


@toml
def test_only_the_results_move(home):
    configure(home, '[results]\nlocation = "../../results"\n')
    assert project.find_project() == home
    assert project.artifacts_dir("web", home) == home / "artifacts" / "web"
    assert project.data_root() == home
    assert project.flows_dir("domains", "web").is_relative_to(home)


@toml
def test_the_variables_win_over_the_file(home, tmp_path, monkeypatch):
    configure(home, '[results]\nlocation = "/from/the/file"\n[check]\nrepo = "/from/the/file"\n')
    monkeypatch.setenv("STEPPER_RESULTS", str(tmp_path / "results"))
    monkeypatch.setenv("STEPPER_CHECK_REPO", str(tmp_path))
    assert project.reports_dir() == tmp_path / "results" / "reports"
    assert project.check_repo() == tmp_path


@pytest.mark.parametrize("url", ["https://example.com/me/results.git", "git@example.com:me/results.git",
                                 "ssh://git@example.com/me/results"])
def test_a_url_keeps_runs_in_a_folder_of_its_own(home, tmp_path, monkeypatch, url):
    monkeypatch.setenv("STEPPER_RESULTS", url)
    first = project.reports_dir()
    assert first.is_relative_to(tmp_path / "userhome" / ".stepper" / "results")
    assert first.parent.name.startswith("results-")
    monkeypatch.setenv("STEPPER_RESULTS", url.replace("/me/", "/you/").replace(":me/", ":you/"))
    assert project.reports_dir() != first


@toml
def test_a_real_run_leaves_the_project_untouched(home, tmp_path):
    configure(home, '[results]\nlocation = "../../results"\n[check]\nrepo = ".."\n')
    flows = home / "domains" / "noop" / "workflows"
    flows.mkdir(parents=True)
    (flows / "my_own_flow.json").write_text(json.dumps({"name": "my_own_flow", "steps": [
        {"action": "noop_set", "domain": "noop", "description": "keep it", "extra": {"key": "n", "value": 1}}]}))
    git(tmp_path / "app", "init", "-q")
    git(tmp_path / "app", "add", "-A")
    git(tmp_path / "app", "commit", "-qm", "one")

    report = agent_api.run_flow("my_own_flow")

    assert report["status"] == "passed", report
    assert report["report_dir"].startswith(str(tmp_path / "results" / "reports"))
    assert git(tmp_path / "app", "status", "--porcelain", "--ignored=no") == ""
    assert list((home / "reports").iterdir()) == []
    assert report["checked_repo"]["commit"] == git(tmp_path / "app", "rev-parse", "HEAD")
    assert report["checked_repo"]["uncommitted"] is False
    assert [r["run_id"] for r in agent_api.list_runs()["runs"]] == [report["run_id"]]
    assert agent_api.delete_run(report["run_id"])["deleted"]


def test_heal_apply_reads_the_same_reports(home, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STEPPER_RESULTS", str(tmp_path / "results"))
    flow = tmp_path / "shop.json"
    flow.write_text(json.dumps({"steps": [{"action": "click", "description": "Buy", "element": {"css": "#a"}}]}))
    run = tmp_path / "results" / "reports" / RUN
    run.mkdir(parents=True)
    (run / "heal_suggestions.json").write_text(json.dumps(
        [{"description": "Buy", "original": {"css": "#a"}, "healed": {"css": "#b"}}]))
    assert pipeline.apply_heals(flow, auto_yes=True) == 0
    assert json.loads(flow.read_text())["steps"][0]["element"] == {"css": "#b"}


# ── wrong input ───────────────────────────────────────────────────────────────

@toml
@pytest.mark.parametrize("text, says", [
    ('[results]\npath = "x"\n', "takes one setting, location"),
    ('[check]\nlocation = "x"\n', "takes one setting, repo"),
    ('[results]\nlocation = ""\n', "must be a folder or a git URL"),
    ('[results]\nlocation = 5\n', "must be a folder or a git URL"),
    ('results = "x"\n', "takes one setting, location"),
    ('[results]\nlocation = x\n', "not valid TOML"),
])
def test_a_wrong_file_is_refused_with_the_reason(home, capsys, text, says):
    configure(home, text)
    assert cli.run_cli(pipeline, ["runs"]) == 1
    assert says in capsys.readouterr().err


def test_a_toml_nobody_asks_a_setting_of_is_left_alone(home):
    configure(home, "this is not toml\n")
    assert project.reports_dir() == home / "reports"


@pytest.mark.parametrize("value, says", [
    ("https://s3cret@example.com/r.git", "holds a login"),
    ("https://me:s3cret@example.com/r.git", "holds a login"),
    ("ssh://me:s3cret@example.com/r.git", "holds a login"),
    ("ftp://example.com/r.git", "not a git address"),
    ("ext::sh -c touch", "must be a full path"),
    ("../results", "must be a full path"),
])
def test_a_wrong_value_is_refused_and_a_login_is_not_repeated(home, monkeypatch, capsys, value, says):
    monkeypatch.setenv("STEPPER_RESULTS", value)
    assert cli.run_cli(pipeline, ["runs"]) == 1
    err = capsys.readouterr().err
    assert says in err and "s3cret" not in err


@pytest.mark.parametrize("var", ["STEPPER_RESULTS", "STEPPER_CHECK_REPO"])
def test_a_folder_that_is_not_there_stops_the_run_and_is_not_made(home, tmp_path, monkeypatch, var):
    monkeypatch.setenv(var, str(tmp_path / "typo"))
    with pytest.raises(project.BadProjectSetting, match="does not exist"):
        project.require_settings()
    answer = agent_api.run_flow("noop_smoke", request_id="abcdefgh1")
    assert not answer["ran"] and "does not exist" in answer["error"]
    assert agent_api.run_flow("noop_smoke")["exit_code"] == 1
    assert not (tmp_path / "typo").exists()


def test_a_request_id_cannot_be_combined_with_another_results_folder(home):
    answer = agent_api.run_flow("noop_smoke", request_id="abcdefgh1", env={"STEPPER_RESULTS": "/x"})
    assert answer["code"] == "bad_request" and "STEPPER_RESULTS" in answer["error"]


# ── what a report says about the checked repo ─────────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    folder = tmp_path / "shop-app"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    (folder / "a.txt").write_text("1")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "one")
    monkeypatch.setenv("STEPPER_CHECK_REPO", str(folder))
    return folder


def test_the_commit_branch_and_uncommitted_changes_are_recorded(app):
    commit = git(app, "rev-parse", "HEAD")
    found = checked_repo.checked_repo()
    assert found == {"name": "shop-app", "url": None, "commit": commit, "branch": "main",
                     "uncommitted": False}
    (app / "a.txt").write_text("2")
    found = checked_repo.checked_repo()
    assert found["uncommitted"] is True
    assert checked_repo.describe(found) == f"shop-app {commit[:7]} (main), with uncommitted changes"


def test_no_login_and_no_local_path_is_recorded(app, tmp_path):
    git(app, "remote", "add", "origin", "https://me:s3cret@example.com/me/shop.git")
    found = checked_repo.checked_repo()
    assert (found["name"], found["url"]) == ("shop", "https://example.com/me/shop.git")
    git(app, "remote", "set-url", "origin", str(tmp_path / "bare.git"))
    assert str(tmp_path) not in json.dumps(checked_repo.checked_repo())


def test_a_folder_without_git_gives_its_name_only(tmp_path, monkeypatch):
    (tmp_path / "plain").mkdir()
    monkeypatch.setenv("STEPPER_CHECK_REPO", str(tmp_path / "plain"))
    found = checked_repo.checked_repo()
    assert found == {"name": "plain", "url": None, "commit": None, "branch": None, "uncommitted": None}
    assert checked_repo.describe(found) == "plain"


def test_a_url_is_written_down_without_a_commit(monkeypatch):
    monkeypatch.setenv("STEPPER_CHECK_REPO", "https://example.com/me/shop.git")
    assert checked_repo.describe(checked_repo.checked_repo()) == "shop"


def test_a_run_shows_the_checked_repo_on_the_command_line_and_in_the_ui(home, capsys):
    pytest.importorskip("starlette")
    from starlette.testclient import TestClient

    from stepper.ui.app import create_app
    run = home / "reports" / RUN
    run.mkdir(parents=True)
    (run / "metadata.json").write_text(json.dumps({"checked_repo": {
        "name": "<shop>", "commit": "a1b2c3d4e5", "branch": "main", "uncommitted": True}}))
    line = "a1b2c3d (main), with uncommitted changes"
    assert cli.run_cli(pipeline, ["runs", RUN]) == 0
    assert f"checked: <shop> {line}" in capsys.readouterr().out
    client = TestClient(create_app(port=8765, token="t" * 43), base_url="http://127.0.0.1:8765")
    client.cookies.set("stepper_ui", "t" * 43)
    page = client.get(f"/runs/{RUN}").text
    assert f"&lt;shop&gt; {line}" in page
