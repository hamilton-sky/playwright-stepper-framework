"""`stepper init` writes the hello_stepper example flow and its page, and never overwrites."""
import json
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import project, starter

PAGE = "examples/hello.html"
FLOW = "domains/web/workflows/hello_stepper.json"


def _flow(folder: Path) -> dict:
    return json.loads((folder / FLOW).read_text(encoding="utf-8"))


def test_both_files_are_written_and_listed_in_made(tmp_path):
    folder, made = project.init_project(tmp_path / "p")
    assert PAGE in made and FLOW in made
    assert (folder / PAGE).read_text(encoding="utf-8") == starter.HELLO_HTML
    assert (folder / FLOW).is_file()


def test_page_url_is_the_pages_file_uri(tmp_path):
    folder, _ = project.init_project(tmp_path / "p")
    assert _flow(folder)["variables"]["page_url"] == (folder / PAGE).as_uri()


def test_page_url_survives_a_folder_name_with_a_space(tmp_path):
    folder, _ = project.init_project(tmp_path / "my project")
    url = _flow(folder)["variables"]["page_url"]
    assert url == (folder / PAGE).as_uri()
    assert " " not in url


def test_the_flow_validates_with_no_issues(tmp_path):
    folder, _ = project.init_project(tmp_path / "p")
    result = agent_api.validate_flow(_flow(folder))
    assert result["errors"] == [] and result["warnings"] == []
    assert result["ok"] is True


def test_the_page_has_what_the_flow_names():
    html = starter.HELLO_HTML
    assert 'id="name"' in html and "Your name" in html
    assert 'id="greet"' in html and "Say hello" in html and 'type="button"' in html
    assert 'id="greeting"' in html and 'role="status"' in html
    assert "http://" not in html and "https://" not in html


def test_hello_flow_sets_page_url_and_steps():
    flow = starter.hello_flow("file:///x/hello.html")
    assert flow["variables"]["page_url"] == "file:///x/hello.html"
    assert [s["action"] for s in flow["steps"]] == [
        "navigate", "fill", "click", "assert_text", "web_screenshot"]


def test_a_second_init_makes_nothing(tmp_path):
    folder, _ = project.init_project(tmp_path / "p")
    _, again = project.init_project(folder)
    assert again == []


def test_edited_files_are_left_byte_for_byte(tmp_path):
    folder, _ = project.init_project(tmp_path / "p")
    (folder / FLOW).write_bytes(b'{"mine": true}\r\n')
    (folder / PAGE).write_bytes(b"<p>mine</p>\n")
    _, again = project.init_project(folder)
    assert again == []
    assert (folder / FLOW).read_bytes() == b'{"mine": true}\r\n'
    assert (folder / PAGE).read_bytes() == b"<p>mine</p>\n"


def test_an_older_project_gets_the_two_files_added(tmp_path):
    folder = tmp_path / "old"
    (folder / "domains").mkdir(parents=True)
    (folder / "sites").mkdir()
    (folder / project.MARKER).write_text("version = 1\n", encoding="utf-8")
    (folder / ".env").write_text("MINE=1\n", encoding="utf-8")
    _, made = project.init_project(folder)
    assert PAGE in made and FLOW in made
    assert (folder / ".env").read_text(encoding="utf-8") == "MINE=1\n"


def test_existing_example_folders_are_used_as_they_are(tmp_path):
    folder = tmp_path / "p"
    (folder / "examples").mkdir(parents=True)
    (folder / "examples" / "keep.txt").write_text("keep", encoding="utf-8")
    (folder / "domains" / "web" / "workflows").mkdir(parents=True)
    project.init_project(folder)
    assert (folder / "examples" / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (folder / PAGE).is_file() and (folder / FLOW).is_file()


def test_the_readme_names_the_example_and_the_installer(tmp_path):
    folder, _ = project.init_project(tmp_path / "p")
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "stepper run hello_stepper" in readme
    assert "stepper install-browser" in readme
    assert "examples/" in readme and "domains/web/workflows/" in readme
    assert "page_url" in readme
    assert "sd_happy_path" not in readme
    assert "playwright install" not in readme


@pytest.mark.parametrize("blocker", ["examples", "domains/web"])
def test_a_file_where_an_example_folder_belongs_is_left_alone(tmp_path, blocker):
    folder = tmp_path / "proj"
    (folder / blocker).parent.mkdir(parents=True, exist_ok=True)
    (folder / blocker).write_text("mine", encoding="utf-8")
    _, made = project.init_project(folder)  # must not raise
    assert (folder / blocker).read_text(encoding="utf-8") == "mine"
    assert "stepper.toml" in made
