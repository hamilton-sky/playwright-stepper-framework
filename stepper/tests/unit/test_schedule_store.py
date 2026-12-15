"""The schedules.json store: shape, validation, safe writes, next run times."""
import json
import sys
import threading
from datetime import datetime

import pytest

from stepper.bootstrap import project


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    yield folder
    for name in [m for m in sys.modules if m.startswith(project.PROJECT_PACKAGE)]:
        del sys.modules[name]


@pytest.fixture
def no_home(monkeypatch, tmp_path):
    monkeypatch.delenv(project.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)


def _entry(**over):
    base = {"id": "0badc0de", "kind": "daily", "at": "09:00",
            "flows": ["db_smoke"], "paused": False}
    base.update(over)
    return base


# ── paths ────────────────────────────────────────────────────────────────────

def test_paths_live_in_the_project(home):
    from stepper.schedules import store
    assert store.schedules_path() == home / "schedules.json"
    assert store.schedules_path(home) == home / "schedules.json"
    assert store.state_dir(home) == home / "schedules"


def test_no_project_is_an_error_even_in_a_source_checkout(no_home):
    from stepper.schedules import store
    with pytest.raises(project.NoProject):
        store.schedules_path()


# ── validate ─────────────────────────────────────────────────────────────────

def test_a_good_entry_is_valid():
    from stepper.schedules.store import validate
    assert validate(_entry()) is None
    assert validate(_entry(kind="weekly", days=["mon", "wed"], at="07:30")) is None
    assert validate(_entry(kind="every", every_hours=6)) is None
    assert validate(_entry(kind="every", every_hours=6, at="00:15", label="x" * 60)) is None


@pytest.mark.parametrize("bad, words", [
    (_entry(id="XYZ"), "id"),
    (_entry(id="0badc0d"), "id"),
    (_entry(id=12345678), "id"),
    (_entry(kind="monthly"), "kind"),
    (_entry(at="25:00"), "25:00 is not a time; use HH:MM, 00:00-23:59"),
    (_entry(at="9:00"), "9:00 is not a time"),
    (_entry(at="09:60"), "09:60 is not a time"),
    (_entry(at=None), "at"),
    (_entry(kind="weekly"), "days"),
    (_entry(kind="weekly", days=[]), "days"),
    (_entry(kind="weekly", days=["mon", "funday"]), "funday"),
    (_entry(kind="weekly", days=["mon", "mon"]), "days"),
    (_entry(kind="weekly", days=["wed", "mon"]), "week order"),
    (_entry(days=["mon"]), "days"),
    (_entry(kind="every"), "every_hours"),
    (_entry(kind="every", every_hours=5),
     "every_hours must be one of 1, 2, 3, 4, 6, 8, 12"),
    (_entry(kind="every", every_hours=True), "every_hours"),
    (_entry(every_hours=6), "every_hours"),
    (_entry(flows=[]), "flows"),
    (_entry(flows="db_smoke"), "flows"),
    (_entry(flows=["Bad Name"]), "Bad Name"),
    (_entry(flows=["f%02d_x" % i for i in range(21)]), "flows"),
    (_entry(label="x" * 61), "label"),
    (_entry(label="a\nb"), "label"),
    (_entry(label=5), "label"),
    (_entry(paused="no"), "paused"),
    ("not a dict", "entry"),
])
def test_each_rule_names_the_field(bad, words):
    from stepper.schedules.store import validate
    msg = validate(bad)
    assert msg is not None and words in msg


def test_every_defaults_at_to_midnight():
    from stepper.schedules.store import validate
    e = _entry(kind="every", every_hours=4)
    del e["at"]
    assert validate(e) is None


def test_twenty_flows_is_the_largest_allowed():
    from stepper.schedules.store import validate
    assert validate(_entry(flows=["flow_%02d" % i for i in range(20)])) is None


# ── load ─────────────────────────────────────────────────────────────────────

def test_load_of_a_missing_file_is_empty(home):
    from stepper.schedules import store
    assert store.load(home) == []
    assert not (home / "schedules.json").exists()


@pytest.mark.parametrize("text", [
    "{ not json", "[]", '{"version": 2, "schedules": []}',
    '{"version": 1}', '{"version": 1, "schedules": {}}',
    '{"version": 1, "schedules": [{"id": "zz"}]}', "",
])
def test_load_of_a_malformed_file_raises_and_leaves_it(home, text):
    from stepper.schedules import store
    path = home / "schedules.json"
    path.write_text(text)
    with pytest.raises(store.ScheduleFileError) as err:
        store.load(home)
    assert "schedules.json" in str(err.value)
    assert path.read_text() == text


# ── edit ─────────────────────────────────────────────────────────────────────

def test_edit_round_trips(home):
    from stepper.schedules import store
    store.edit(home, lambda entries: entries + [_entry()])
    assert store.load(home) == [_entry()]
    data = json.loads((home / "schedules.json").read_text())
    assert data["version"] == 1 and data["schedules"] == [_entry()]
    store.edit(home, lambda entries: [dict(e, paused=True) for e in entries])
    assert store.load(home)[0]["paused"] is True
    assert not list(home.glob("*.tmp")) and not list(home.glob("schedules.json.*"))


def test_edit_refuses_an_invalid_result_and_keeps_the_file(home):
    from stepper.schedules import store
    store.edit(home, lambda entries: [_entry()])
    before = (home / "schedules.json").read_bytes()
    with pytest.raises(store.ScheduleFileError):
        store.edit(home, lambda entries: entries + [_entry(id="nope")])
    assert (home / "schedules.json").read_bytes() == before


def test_edit_refuses_duplicate_ids(home):
    from stepper.schedules import store
    with pytest.raises(store.ScheduleFileError, match="0badc0de"):
        store.edit(home, lambda entries: [_entry(), _entry()])
    assert not (home / "schedules.json").exists()


def test_edit_writes_nothing_when_the_file_is_unreadable(home):
    from stepper.schedules import store
    path = home / "schedules.json"
    path.write_text("{ broken")
    called = []
    with pytest.raises(store.ScheduleFileError):
        store.edit(home, lambda entries: called.append(1) or entries)
    assert not called and path.read_text() == "{ broken"


def test_a_failing_change_writes_nothing(home):
    from stepper.schedules import store
    store.edit(home, lambda entries: [_entry()])
    before = (home / "schedules.json").read_bytes()

    def boom(entries):
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        store.edit(home, boom)
    assert (home / "schedules.json").read_bytes() == before


def test_two_threads_adding_entries_keep_both(home):
    from stepper.schedules import store
    ids = [f"{i:08x}" for i in range(1, 9)]
    errors = []

    def add(sid):
        try:
            store.edit(home, lambda entries: entries + [_entry(id=sid)])
        except Exception as exc:  # collected so the assertion below shows it
            errors.append(exc)
    threads = [threading.Thread(target=add, args=(sid,)) for sid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(e["id"] for e in store.load(home)) == ids


def test_edit_reports_a_lock_it_cannot_get(home, monkeypatch):
    from stepper.engine.reporter import run_lock
    from stepper.schedules import store

    def timeout(path, timeout_s, poll_s=0.05):
        raise TimeoutError("could not lock")
    monkeypatch.setattr(run_lock, "hold_waiting", timeout)
    with pytest.raises(store.ScheduleFileError, match="schedules.lock"):
        store.edit(home, lambda entries: entries)


def test_edit_releases_the_lock(home):
    from stepper.engine.reporter import run_lock
    from stepper.schedules import store
    store.edit(home, lambda entries: [_entry()])
    assert not run_lock.is_held(home / "schedules.lock")


# ── new_id ───────────────────────────────────────────────────────────────────

def test_new_id_is_eight_hex_and_avoids_a_clash(monkeypatch):
    from stepper.schedules import store
    got = store.new_id([])
    assert len(got) == 8 and int(got, 16) >= 0
    seq = iter(["aaaaaaaa", "aaaaaaaa", "bbbbbbbb"])
    monkeypatch.setattr(store.secrets, "token_hex", lambda n: next(seq))
    assert store.new_id([{"id": "aaaaaaaa"}]) == "bbbbbbbb"


# ── next_run ─────────────────────────────────────────────────────────────────

def test_next_run_daily():
    from stepper.schedules.store import next_run
    s = _entry()
    assert next_run(s, datetime(2026, 12, 15, 8, 0)) == datetime(2026, 12, 15, 9, 0)
    assert next_run(s, datetime(2026, 12, 15, 9, 0)) == datetime(2026, 12, 16, 9, 0)
    assert next_run(s, datetime(2026, 12, 31, 10, 0)) == datetime(2027, 1, 1, 9, 0)


def test_next_run_weekly_across_the_week_end():
    from stepper.schedules.store import next_run
    s = _entry(kind="weekly", at="07:30", days=["mon", "wed", "fri"])
    assert next_run(s, datetime(2026, 12, 15, 12, 0)) == datetime(2026, 12, 16, 7, 30)
    assert next_run(s, datetime(2026, 12, 18, 8, 0)) == datetime(2026, 12, 21, 7, 30)
    sun = _entry(kind="weekly", at="23:00", days=["sun"])
    assert next_run(sun, datetime(2026, 12, 20, 23, 0)) == datetime(2026, 12, 27, 23, 0)
    assert next_run(sun, datetime(2026, 12, 20, 22, 0)) == datetime(2026, 12, 20, 23, 0)


def test_next_run_every_n_hours_across_midnight():
    from stepper.schedules.store import next_run
    s = _entry(kind="every", at="00:15", every_hours=6)
    assert next_run(s, datetime(2026, 12, 15, 18, 16)) == datetime(2026, 12, 16, 0, 15)
    assert next_run(s, datetime(2026, 12, 15, 12, 14)) == datetime(2026, 12, 15, 12, 15)
    s2 = _entry(kind="every", at="03:00", every_hours=8)
    assert next_run(s2, datetime(2026, 12, 15, 19, 1)) == datetime(2026, 12, 16, 3, 0)
    wrap = _entry(kind="every", at="22:00", every_hours=4)   # 22, 02, 06, 10, 14, 18
    assert next_run(wrap, datetime(2026, 12, 15, 22, 30)) == datetime(2026, 12, 16, 2, 0)
    assert next_run(wrap, datetime(2026, 12, 15, 1, 0)) == datetime(2026, 12, 15, 2, 0)


def test_next_run_every_defaults_at_to_midnight():
    from stepper.schedules.store import next_run
    e = _entry(kind="every", every_hours=12)
    del e["at"]
    assert next_run(e, datetime(2026, 12, 15, 1, 0)) == datetime(2026, 12, 15, 12, 0)


def test_next_run_is_none_when_paused():
    from stepper.schedules.store import next_run
    assert next_run(_entry(paused=True), datetime(2026, 12, 15, 8, 0)) is None


# ── describe ─────────────────────────────────────────────────────────────────

def test_describe_each_kind():
    from stepper.schedules.store import describe
    assert describe(_entry()) == "Daily at 09:00"
    assert describe(_entry(kind="weekly", at="07:30", days=["mon", "wed"])) == "Mon, Wed at 07:30"
    assert describe(_entry(kind="every", at="00:15", every_hours=6)) == "Every 6 hours from 00:15"
    e = _entry(kind="every", every_hours=1)
    del e["at"]
    assert describe(e) == "Every 1 hours from 00:00"


# ── last result ──────────────────────────────────────────────────────────────

def test_last_result_round_trips(home):
    from stepper.schedules import store
    assert store.read_last(home, "0badc0de") is None
    result = {"at": "2026-12-15T09:00:04", "status": "passed", "runs": []}
    store.write_last(home, "0badc0de", result)
    assert store.read_last(home, "0badc0de") == result
    assert (home / "schedules" / "0badc0de.last.json").is_file()
    assert not list((home / "schedules").glob("*.tmp"))


def test_an_unreadable_last_file_reads_as_none(home):
    from stepper.schedules import store
    (home / "schedules").mkdir()
    (home / "schedules" / "0badc0de.last.json").write_text("{ nope")
    assert store.read_last(home, "0badc0de") is None
    (home / "schedules" / "0badc0de.last.json").write_text("[1]")
    assert store.read_last(home, "0badc0de") is None


def test_last_result_refuses_a_bad_id(home):
    from stepper.schedules import store
    with pytest.raises(ValueError, match="id"):
        store.write_last(home, "../evil", {})
    assert store.read_last(home, "../evil") is None


# ── review round 1 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("over", [
    {"id": "abcd1234\n"}, {"at": "09:00\n"}, {"flows": ["a_flow\n"]},
])
def test_a_trailing_newline_is_not_valid(over):
    from stepper.schedules import store
    assert store.validate(_entry(**over)) is not None
    assert store.validate(_entry(**over)) != ""


def test_a_float_every_hours_is_refused():
    from stepper.schedules import store
    entry = _entry(kind="every", every_hours=6.0)
    entry.pop("at")
    assert "every_hours must be one of" in store.validate(entry)


@pytest.mark.parametrize("char", ["\u0085", " ", " "])
def test_unicode_line_breaks_in_a_label_are_refused(char):
    from stepper.schedules import store
    assert "control" in store.validate(_entry(label=f"a{char}b"))


def test_edit_in_a_missing_project_folder_says_so(tmp_path):
    from stepper.schedules import store
    with pytest.raises(store.ScheduleFileError) as err:
        store.edit(tmp_path / "nowhere", lambda entries: entries)
    assert "does not exist" in str(err.value)


def test_a_deeply_nested_file_is_a_schedule_file_error(home):
    from stepper.schedules import store
    (home / "schedules.json").write_text("[" * 100000 + "]" * 100000)
    with pytest.raises(store.ScheduleFileError):
        store.load(home)
