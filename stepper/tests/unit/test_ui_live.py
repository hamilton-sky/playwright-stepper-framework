"""The Live page, the live stream and the routes that start and stop runs."""
import json
import re
import secrets
import threading

import pytest

from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper import agent_api
from stepper.ui.app import create_app
from stepper.ui.runs import RunQueue

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
POST = {"headers": {"Origin": ORIGIN}}


class FakeQueue:
    """The methods create_app calls, answering what the test says and recording the rest."""

    def __init__(self, jobs=None, active=False):
        self.jobs = list(jobs or [])
        self._active = active
        self.submitted = []
        self.options = []
        self.stopped = []
        self.ticks = 0
        self.shutdowns = 0

    def submit(self, names, options=None, sizes=()):
        self.submitted.append(list(names))
        self.options.append(options)
        return []

    def live_snapshot(self):
        return self.snapshot()

    def stop(self, job_id):
        self.stopped.append(job_id)
        return True

    def tick(self):
        self.ticks += 1

    def snapshot(self):
        return [dict(j) for j in self.jobs]

    def active(self):
        return self._active

    def shutdown(self):
        self.shutdowns += 1


def _job(job_id="j1", flow="noop_smoke", state="running", run_id=None, error=None):
    return {"job_id": job_id, "flow": flow, "state": state, "run_id": run_id, "error": error}


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return folder


def _client(secret, queue=None, cookie=True, base_url=ORIGIN):
    app = create_app(port=PORT, token=secret, queue=queue)
    c = TestClient(app, base_url=base_url, follow_redirects=False)
    if cookie:
        c.cookies.set("stepper_ui", secret)
    return c


def _progress_run(home, lines, name="2026-12-14_15-28-03_noop_smoke_001"):
    run = home / "reports" / name
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    rows = [{"num": i, "action": "noop_set", "description": f"step {i}", "status": "passed",
             "duration_ms": 5, "screenshots": [], "error": ""} for i in range(1, lines + 1)]
    (run / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return run


def _sse(text):
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        name, data = None, []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if name:
            events.append((name, json.loads("\n".join(data)) if data else None))
    return events


def _read_stream(client, timeout=240):
    box = {}
    t = threading.Thread(target=lambda: box.update(r=client.get("/live/stream")), daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), "the stream did not end"
    return box["r"]


def _step_states(html):
    return dict(re.findall(r'<li[^>]*data-step="(\d+)"[^>]*data-state="(\w+)"', html))


def test_db_smoke_and_noop_smoke_stream_every_step_and_pass(home, secret):
    client = _client(secret)
    with client:
        r = client.post("/runs", data={"flow": ["db_smoke", "noop_smoke"]}, **POST)
        assert r.status_code == 303 and r.headers["location"].endswith("/live")
        stream = _read_stream(client)
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "no-cache" in stream.headers["cache-control"]
    events = _sse(stream.text)
    assert events[0][0] == "state" and events[-1] == ("end", {})
    jobs = {j["flow"]: j["job_id"] for j in events[0][1]["jobs"]}
    assert set(jobs) == {"db_smoke", "noop_smoke"}
    final = {}
    for name, data in events:
        if name in ("state", "job"):
            for j in data["jobs"] if name == "state" else [data]:
                final[j["job_id"]] = j
    for flow, job_id in jobs.items():
        sent = {s["num"] for s in final[job_id].get("steps", [])}
        sent |= {d["step"]["num"] for n, d in events if n == "step" and d["job_id"] == job_id}
        run_id = final[job_id]["run_id"]
        want = {s["num"] for s in agent_api.read_run(run_id)["steps"]}
        assert want and sent == want, flow
        assert final[job_id]["state"] == "passed", flow


def test_the_lifespan_ticks_the_queue_and_shuts_it_down(home, secret):
    q = FakeQueue()
    client = _client(secret, q)
    with client:
        threading.Event().wait(0.7)
    assert q.ticks >= 2
    assert q.shutdowns == 1


def test_create_app_builds_a_run_queue_when_none_is_given(home, secret):
    assert isinstance(_client(secret).app.state.queue, RunQueue)


def test_live_marks_a_running_jobs_steps_passed_running_waiting(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "running", run.name)], active=True)
    html = _client(secret, q).get("/live").text
    assert 'data-job="j1"' in html and 'data-state="running"' in html
    assert 'data-step="1" data-state="passed"' in html
    assert 'data-step="2" data-state="running"' in html
    assert 'data-step="3" data-state="waiting"' in html
    assert _step_states(html) == {"1": "passed", "2": "running", "3": "waiting"}
    assert 'action="/jobs/j1/stop"' in html
    assert f'href="/runs/{run.name}"' in html


def test_a_stopped_job_has_no_running_step_and_no_stop_form(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "stopped", run.name)])
    html = _client(secret, q).get("/live").text
    assert _step_states(html) == {"1": "passed", "2": "waiting", "3": "waiting"}
    assert "/jobs/j1/stop" not in html


def test_live_with_no_jobs_links_to_flows(home, secret):
    html = _client(secret, FakeQueue()).get("/live").text
    assert 'href="/flows"' in html and "data-job" not in html


def test_live_is_200_with_the_cookie_and_carries_the_shell(home, secret):
    r = _client(secret, FakeQueue()).get("/live")
    assert r.status_code == 200
    assert 'id="theme-toggle"' in r.text and 'id="sidebar-toggle"' in r.text
    assert "/static/live.js" in r.text


def test_post_runs_without_a_flow_is_400(home, secret):
    q = FakeQueue()
    assert _client(secret, q).post("/runs", data={}, **POST).status_code == 400
    assert q.submitted == []


def test_post_runs_with_a_malformed_name_is_400(home, secret):
    q = RunQueue(start=lambda *a, **k: {"started": False, "error": "unused"})
    r = _client(secret, q).post("/runs", data={"flow": "../x"}, **POST)
    assert r.status_code == 400
    assert q.snapshot() == []


def test_post_runs_with_21_flows_is_400(home, secret):
    q = FakeQueue()
    r = _client(secret, q).post("/runs", data={"flow": [f"f{i}" for i in range(21)]}, **POST)
    assert r.status_code == 400
    assert q.submitted == []


def test_post_runs_with_20_flows_is_303(home, secret):
    q = FakeQueue()
    r = _client(secret, q).post("/runs", data={"flow": [f"f{i}" for i in range(20)]}, **POST)
    assert r.status_code == 303 and len(q.submitted[0]) == 20


def test_post_runs_into_a_full_queue_is_429(home, secret):
    q = RunQueue(max_queued=1, start=lambda *a, **k: {"started": False, "error": "unused"})
    q.submit(["first"])
    r = _client(secret, q).post("/runs", data={"flow": "second"}, **POST)
    assert r.status_code == 429
    assert [j["flow"] for j in q.snapshot()] == ["first"]


def test_stop_redirects_to_live_and_an_unknown_job_is_404(home, secret):
    q = FakeQueue([_job("j1")])
    r = _client(secret, q).post("/jobs/j1/stop", **POST)
    assert r.status_code == 303 and r.headers["location"].endswith("/live")
    assert q.stopped == ["j1"]
    real = RunQueue(start=lambda *a, **k: {"started": False, "error": "unused"})
    assert _client(secret, real).post("/jobs/nope/stop", **POST).status_code == 404


def test_a_well_formed_name_with_no_workflow_is_queued_and_ends_not_started(home, secret):
    client = _client(secret)
    with client:
        r = client.post("/runs", data={"flow": "no_such_flow"}, **POST)
        assert r.status_code == 303
        stream = _read_stream(client, timeout=60)
    events = _sse(stream.text)
    assert events[-1] == ("end", {})
    states = [j["state"] for n, d in events if n == "state" for j in d["jobs"]]
    states += [d["state"] for n, d in events if n == "job"]
    assert states[-1] == "not_started"


def test_without_the_cookie_live_stream_and_runs_are_403(home, secret):
    q = FakeQueue()
    c = _client(secret, q, cookie=False)
    assert c.get("/live").status_code == 403
    assert c.get("/live/stream").status_code == 403
    assert c.post("/runs", data={"flow": "db_smoke"}, **POST).status_code == 403
    assert q.submitted == []


def test_a_foreign_origin_is_403_and_queues_nothing(home, secret):
    q = FakeQueue()
    r = _client(secret, q).post("/runs", data={"flow": "db_smoke"},
                                headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert q.submitted == []


def test_a_foreign_host_is_400(home, secret):
    q = FakeQueue()
    c = _client(secret, q)
    assert c.get("/live", headers={"Host": "evil.example:8765"}).status_code == 400
    assert c.post("/runs", data={"flow": "db_smoke"},
                  headers={"Origin": ORIGIN, "Host": "evil.example:8765"}).status_code == 400
    assert q.submitted == []


def test_each_live_step_is_a_button_carrying_its_own_screenshot(home, secret):
    run = _progress_run(home, 2)
    rows = [json.loads(x) for x in (run / "progress.jsonl").read_text().splitlines()]
    rows[0]["screenshots"] = ["step_01_noop_set.png"]
    (run / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (run / "screenshots" / "step_01_noop_set.png").write_bytes(b"\x89PNG fake")
    q = FakeQueue([_job("j1", "noop_smoke", "running", run.name)], active=True)
    html = _client(secret, q).get("/live").text
    assert 'data-step="1" data-state="passed" data-shot="step_01_noop_set.png"' in html
    assert 'data-step="2" data-state="passed">' in html          # no screenshot, no data-shot
    assert html.count('data-role="pick"') == 3 and 'aria-pressed="false"' in html
    # the panel: a link that opens full size, a hide toggle, a way back to the newest one
    shot = f"/runs/{run.name}/screenshots/step_01_noop_set.png"
    assert f'data-lightbox href="{shot}"' in html
    for role in ("shot-panel", "shot-toggle", "shot-latest", "shot-body"):
        assert f'data-role="{role}"' in html, role
    assert html.index("/static/lightbox.js") < html.index("/static/live.js")


def test_a_job_with_no_screenshot_hides_the_link_and_says_so(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "running", run.name)], active=True)
    html = _client(secret, q).get("/live").text
    assert 'data-role="shot-link" data-lightbox href="" hidden' in html
    assert "No screenshot yet." in html

# ── the grid (two or more runs) and one run's own page ───────────────────────

def test_two_runs_show_a_banner_and_one_card_each_linking_to_their_page(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "running", run.name),
                   {**_job("j2", "noop_smoke", "queued"), "queue_pos": 1}], active=True)
    html = _client(secret, q).get("/live").text
    assert 'id="live-banner"' in html
    assert 'data-card="j1"' in html and 'data-card="j2"' in html
    assert 'href="/live/j1"' in html and 'href="/live/j2"' in html
    assert "1st in line" in html and "Step 2 of 3" in html
    assert "data-job=" not in html                # the full view is for a single run


def test_a_finished_card_opens_its_report(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "failed", run.name), _job("j2", "noop_smoke", "running")])
    html = _client(secret, q).get("/live").text
    assert 'data-card="j1"' in html and f'data-role="link" href="/runs/{run.name}"' in html


def test_one_run_keeps_the_full_view(home, secret):
    run = _progress_run(home, 1)
    html = _client(secret, FakeQueue([_job("j1", "noop_smoke", "running", run.name)])).get("/live").text
    assert 'data-job="j1"' in html and "data-card" not in html


def test_a_runs_own_page_shows_only_it_and_follows_only_it(home, secret):
    run = _progress_run(home, 1)
    q = FakeQueue([_job("j1", "noop_smoke", "running", run.name), _job("j2", "noop_smoke", "queued")])
    html = _client(secret, q).get("/live/j1").text
    assert 'data-job="j1"' in html and 'data-job="j2"' not in html
    assert 'data-stream="/live/stream?job=j1"' in html and 'href="/live"' in html


def test_a_run_gone_from_live_redirects_to_its_report_or_is_404(home, secret):
    class Lingered(FakeQueue):
        def live_snapshot(self):
            return []
    q = Lingered([_job("j1", "noop_smoke", "passed", "2026-12-14_15-28-03_noop_smoke_001")])
    c = _client(secret, q)
    r = c.get("/live/j1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/runs/2026-12-14")
    assert c.get("/live/nope").status_code == 404
