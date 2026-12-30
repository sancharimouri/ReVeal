import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import api
from backend.llm import StepFailed

LETTER = (Path(__file__).parent.parent / "demo" / "case" / "E7_anonymous_letter.txt").read_bytes()
RESULT = {"claims": [], "timeline": {"passages": [], "conflicts": []}, "rivals": [], "cautions": [], "stats": {}, "models": {"main": "a", "skeptic": "b"},
          "ranking": {"tied": True, "depends_on": [], "doesnt_help": []},
          "findings": [{"id": "F1", "text": "t", "label": "Inferred", "why": "w", "supports": [], "questioned": []}]}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "CASES", tmp_path / "cases")
    monkeypatch.setattr(api, "SAVED", tmp_path / "saved.json")
    monkeypatch.setenv("ACCESS_CODE", "right-code")
    monkeypatch.setattr(api, "investigate", lambda vault, audit, progress: dict(RESULT))
    api.open_cases.clear()
    api.live["runs"] = 0
    return api.app


def invented(app):
    """A visitor who has opened the invented case."""
    web = TestClient(app)
    web.post("/api/open/shop")
    return web


@pytest.fixture
def web(app):
    return invented(app)


def finish(web):
    for _ in range(100):
        run = web.get("/api/run").json()
        if run["state"] != "running":
            return run
        time.sleep(0.02)
    raise AssertionError("the run never finished")


def live(web, code="right-code"):
    return web.post("/api/run", json={"mode": "live", "code": code})


def test_a_new_visitor_starts_with_the_real_case(app):
    case = TestClient(app).get("/api/case").json()
    assert case["title"] == "The stolen mailbox, 2013" and "real case" in case["notice"] and len(case["evidence"]) == 11
    assert case["letter"] is None and case["district"] is None
    assert [(c["id"], c["label"]) for c in case["cases"]] == [("mailbox", "Real case"), ("shop", "Invented case")] and case["open"] == "mailbox"
    assert TestClient(app).post("/api/evidence/letter").status_code == 404


def test_each_case_keeps_its_own_work_when_the_visitor_switches(web):
    web.post("/api/evidence/letter")
    web.post("/api/open/mailbox")
    assert len(web.get("/api/case").json()["evidence"]) == 11
    web.post("/api/open/shop")
    assert len(web.get("/api/case").json()["evidence"]) == 7
    assert web.post("/api/open/other").status_code == 404 and web.post("/api/open/..%2F..%2Fetc").status_code in (404, 405)


def test_starting_one_case_again_leaves_the_other_alone(web):
    web.post("/api/evidence/letter")
    web.post("/api/open/mailbox")
    live(web)
    finish(web)
    web.post("/api/restart")
    assert web.get("/api/case").json()["open"] == "mailbox" and web.get("/api/case").json()["result"] is None
    web.post("/api/open/shop")
    assert len(web.get("/api/case").json()["evidence"]) == 7


def test_the_invented_case_opens_with_everything_locked(web):
    case = web.get("/api/case").json()
    assert [e["id"] for e in case["evidence"]] == ["E1", "E2", "E3", "E4", "E5", "E6"]
    assert "Fictional" in case["notice"] and all(len(e["sha256"]) == 64 for e in case["evidence"])
    assert "path" not in case["evidence"][0]  # no folder names of the server


def test_visitors_do_not_share_a_case(app):
    one, two = invented(app), invented(app)
    one.get("/api/case")
    one.post("/api/evidence/letter")
    assert len(one.get("/api/case").json()["evidence"]) == 7 and len(two.get("/api/case").json()["evidence"]) == 6


def test_a_made_up_visitor_name_cannot_reach_another_folder(app, tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "cases").mkdir()
    web = TestClient(app, cookies={"case": "../outside"})
    assert web.get("/api/case").status_code == 200
    assert not list((tmp_path / "outside").iterdir()) and len(list((tmp_path / "cases").iterdir())) == 1


def test_the_case_is_still_there_after_a_restart(web):
    web.post("/api/evidence/letter")
    live(web)
    finish(web)
    web.post("/api/findings/F1/decision", json={"decision": "accepted", "officer": "SI Das", "note": ""})
    api.open_cases.clear()
    case = web.get("/api/case").json()
    assert len(case["evidence"]) == 7 and case["result"]["findings"][0]["id"] == "F1" and case["decisions"]["F1"]["officer"] == "SI Das"


def test_text_that_gives_orders_is_held_back_until_a_named_person_releases_it(web):
    web.post("/api/evidence/letter")
    held = [s for s in web.get("/api/case").json()["evidence"][6]["segments"] if s["held"]]
    assert len(held) == 1
    assert web.post(f"/api/segments/{held[0]['id']}/release", json={"person": " "}).status_code == 400
    assert web.post("/api/segments/E99.1/release", json={"person": "SI Das"}).status_code == 404
    assert web.post(f"/api/segments/{held[0]['id']}/release", json={"person": "SI Das"}).status_code == 200
    assert not any(s["held"] for s in web.get("/api/case").json()["evidence"][6]["segments"])


def upload(web, data, name="note.txt", kind="document"):
    return web.post("/api/evidence", files={"file": (name, data)}, data={"kind": kind, "name": name})


def test_a_text_file_can_be_added(web):
    assert upload(web, "नोट: one phone was found.".encode()).status_code == 200
    assert web.get("/api/case").json()["evidence"][-1]["name"] == "note.txt"


@pytest.mark.parametrize("data, name, kind", [
    (b"", "a.txt", "document"), (b"\xff\xfe\x00\x81", "a.txt", "document"), (b"x" * 300_000, "a.txt", "document"),
    (b"words", "a.txt", "nonsense"), (b"MZ words", "a.exe", "document")])
def test_a_file_we_cannot_use_is_refused_in_plain_words(web, data, name, kind):
    r = upload(web, data, name, kind)
    assert r.status_code == 400 and len(r.json()["detail"]) > 10
    assert len(web.get("/api/case").json()["evidence"]) == 6


# --- running ---------------------------------------------------------------

@pytest.mark.parametrize("code", ["", "wrong", "RIGHT-CODE", "अ"])
def test_a_live_run_needs_the_access_code(web, code):
    assert live(web, code).status_code == 403 and web.get("/api/case").json()["result"] is None


def test_without_a_code_on_the_server_nobody_can_run_it_live(web, monkeypatch):
    monkeypatch.setenv("ACCESS_CODE", "")
    assert live(web, "").status_code == 403 and web.get("/api/case").json()["live"] is False


def test_a_live_run_ends_with_a_result_that_says_it_was_live(web):
    assert live(web).status_code == 200
    assert finish(web)["state"] == "done"
    case = web.get("/api/case").json()
    assert case["result"]["mode"] == "live" and case["result"]["models"]["main"] and not case["stale"]


def test_a_failed_step_is_reported_and_keeps_the_old_result(web, monkeypatch):
    live(web)
    finish(web)

    def broken(vault, audit, progress):
        raise StepFailed("claims: the AI service answered 503")
    monkeypatch.setattr(api, "investigate", broken)
    live(web)
    run = finish(web)
    assert run["state"] == "failed" and "503" in run["problem"] and web.get("/api/case").json()["result"]


def test_an_unexpected_error_does_not_leave_the_run_hanging(web, monkeypatch):
    monkeypatch.setattr(api, "investigate", lambda *a: 1 / 0)
    live(web)
    assert finish(web)["state"] == "failed"
    monkeypatch.setattr(api, "investigate", lambda *a: dict(RESULT))
    assert live(web).status_code == 200


def test_only_one_live_run_at_a_time_and_not_more_than_the_limit(app, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(api, "investigate", lambda *a: gate.wait(5) and dict(RESULT))
    one, two = invented(app), invented(app)
    assert live(one).status_code == 200 and live(two).status_code == 409
    assert one.post("/api/evidence/letter").status_code == 409  # evidence must not change under a running analysis
    gate.set()
    finish(one)
    monkeypatch.setattr(api, "MOST_LIVE_RUNS", 1)
    assert live(two).status_code == 429


def _save(web, result=RESULT):
    api.SAVED.write_text(json.dumps([{"evidence": [e["sha256"] for e in web.get("/api/case").json()["evidence"]], "result": result}]))


def test_the_saved_run_needs_no_code_and_says_that_it_is_saved(web):
    _save(web)
    assert web.get("/api/case").json()["saved"] is True
    assert web.post("/api/run", json={"mode": "saved"}).status_code == 200
    assert web.get("/api/case").json()["result"]["mode"] == "saved"


def test_a_saved_run_is_only_offered_for_exactly_the_same_evidence(web):
    _save(web)
    web.post("/api/evidence/letter")
    assert web.get("/api/case").json()["saved"] is False
    assert web.post("/api/run", json={"mode": "saved"}).status_code == 404


def test_new_evidence_marks_the_result_as_out_of_date(web):
    live(web)
    finish(web)
    web.post("/api/evidence/letter")
    case = web.get("/api/case").json()
    assert case["stale"] is True and case["result"]


# --- the officer -----------------------------------------------------------

def test_the_officer_decides_and_it_is_logged_with_the_name(web):
    live(web)
    finish(web)
    put = lambda f, **d: web.post(f"/api/findings/{f}/decision", json={"officer": "SI Das", "note": "", **d}).status_code
    assert put("F1", decision="rejected", note="Only one camera") == 200
    assert put("F9", decision="accepted") == 404 and put("F1", decision="maybe") == 422 and put("F1", decision="accepted", officer=" ") == 400
    assert web.get("/api/case").json()["decisions"]["F1"]["note"] == "Only one camera"
    assert any(e["event"] == "officer decided" and e["officer"] == "SI Das" for e in web.get("/api/log").json()["entries"])


def test_a_new_result_starts_without_old_decisions(web):
    live(web)
    finish(web)
    web.post("/api/findings/F1/decision", json={"decision": "accepted", "officer": "SI Das", "note": ""})
    live(web)
    finish(web)
    assert web.get("/api/case").json()["decisions"] == {}


# --- next steps, log -------------------------------------------------------

def test_switching_the_district_changes_steps_and_nothing_else(web):
    live(web)
    finish(web)
    before = web.get("/api/case").content
    delhi, malda = (web.get(f"/api/steps?district={d}").json()["steps"] for d in ("delhi", "malda"))
    assert delhi != malda and all(s["source"]["link"].startswith("https://") for s in delhi + malda)
    assert web.get("/api/case").content == before
    assert "general" in web.get("/api/steps?district=delhi").json()["note"]  # the officer is told that no manual covers theft itself
    assert web.get("/api/steps?district=../delhi").status_code == 404


def test_the_tamper_test_breaks_a_copy_and_leaves_the_real_log_alone(web):
    web.get("/api/case")
    r = web.post("/api/log/tamper-test").json()
    assert r["real"]["ok"] and not r["copy"]["ok"] and f"entry {r['changed']['seq']} " in r["copy"]["problem"]
    assert web.get("/api/log").json()["check"]["ok"]


def test_the_originals_can_be_checked_again(web):
    web.get("/api/case")
    assert web.get("/api/evidence/check").json() == {"ok": True, "checked": 6, "changed": []}


def test_starting_again_gives_a_fresh_case(web):
    web.post("/api/evidence/letter")
    web.post("/api/restart")
    assert len(web.get("/api/case").json()["evidence"]) == 6


def test_old_cases_are_cleared_so_the_disk_cannot_fill_up(app, monkeypatch):
    monkeypatch.setattr(api, "MOST_CASES", 3)
    for _ in range(6):
        TestClient(app).get("/api/case")
    assert len(list(api.CASES.iterdir())) <= 3


def test_the_saved_runs_that_ship_fit_the_demo_case_with_and_without_the_letter(web, monkeypatch):
    monkeypatch.setattr(api, "SAVED", api.ROOT / "demo" / "saved_runs.json")
    for findings_at_least in (5, 5):
        assert web.post("/api/run", json={"mode": "saved"}).status_code == 200
        case = web.get("/api/case").json()
        assert len(case["result"]["findings"]) >= findings_at_least and not case["stale"]
        segments = {s["id"]: s["text"] for e in case["evidence"] for s in e["segments"]}
        quotes = [q for f in case["result"]["findings"] for q in f["supports"] + f["questioned"]]
        assert quotes and all(segments[q["segment_id"]][q["begin"]:q["end"]] == q["quote"] for q in quotes)
        web.post("/api/evidence/letter")
