from datetime import UTC, datetime, timedelta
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


def sign_in(web, name="SI Das"):
    return web.post("/api/officer", json={"name": name}).status_code


def live(web, code="right-code"):
    sign_in(web)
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
    web.post("/api/findings/F1/decision", json={"decision": "accepted", "note": ""})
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


# --- recordings -------------------------------------------------------------

LINES = "[00:00] The chair is empty.\n[00:20] A person lifts the shutter."


def read_it(web, data=b"film", name="gate.mp4", code="right-code"):
    return web.post("/api/recording/read", files={"file": (name, data)}, data={"code": code})


def lock(web, lines=LINES, name="gate.mp4", person="SI Das", code="right-code", data=b"film", **more):
    return web.post("/api/evidence", files={"file": (name, data)}, data={"kind": "document", "name": "Gate camera", "lines": lines, "person": person, "code": code, **more})


@pytest.fixture
def reader(monkeypatch):
    monkeypatch.setattr(api.readers, "read", lambda ai, name, data: LINES)


def test_the_ai_only_drafts_the_lines_and_nothing_is_locked_yet(web, reader):
    r = read_it(web)
    assert r.status_code == 200 and r.json()["lines"] == LINES
    assert len(web.get("/api/case").json()["evidence"]) == 6


def test_a_recording_is_locked_with_the_lines_a_named_person_checked(web, reader):
    read_it(web)
    assert lock(web).status_code == 200
    item = web.get("/api/case").json()["evidence"][-1]
    assert item["kind"] == "video" and item["media"] and [s["start"] for s in item["segments"]] == [0, 20]
    assert item["read_by"].endswith("then checked by SI Das.") and "AI" in item["read_by"] and item["clock_checked"] is False
    entry = next(e for e in web.get("/api/log").json()["entries"] if e["event"] == "lines checked")
    assert entry["by"] == "SI Das" and entry["drafted_by_ai"] is True and entry["changed"] is False


def test_the_log_says_when_the_person_changed_the_lines_or_wrote_them_alone(web, reader):
    lock(web, data=b"other film")
    read_it(web)
    lock(web, LINES + "\n[00:30] The person leaves.", clock="yes")
    alone, changed = [e for e in web.get("/api/log").json()["entries"] if e["event"] == "lines checked"]
    assert (alone["drafted_by_ai"], changed["drafted_by_ai"], changed["changed"]) == (False, True, True)
    items = web.get("/api/case").json()["evidence"]
    assert "AI" not in items[-2]["read_by"] and items[-1]["clock_checked"] is True


@pytest.mark.parametrize("change, status", [({"lines": "no times here"}, 400), ({"lines": ""}, 400), ({"person": " "}, 400), ({"code": "wrong"}, 403), ({"name": "gate.exe"}, 400)])
def test_a_recording_is_refused_without_lines_a_name_or_the_code(web, reader, change, status):
    assert lock(web, **change).status_code == status and len(web.get("/api/case").json()["evidence"]) == 6


def test_reading_needs_the_code_counts_as_a_live_run_and_has_a_size_limit(web, reader, monkeypatch):
    assert read_it(web, code="wrong").status_code == 403 and read_it(web, name="a.txt").status_code == 400
    monkeypatch.setattr(api, "MOST_MEDIA", 3)
    assert read_it(web).status_code == 400 and lock(web).status_code == 400
    monkeypatch.setattr(api, "MOST_LIVE_RUNS", 1)
    assert read_it(web, b"abc").status_code == 200 and read_it(web, b"abc").status_code == 429


def test_a_reading_that_fails_says_why_and_the_next_one_still_works(web, monkeypatch):
    def fail(problem):
        def read(*a):
            raise problem
        monkeypatch.setattr(api.readers, "read", read)
    fail(ValueError("The recording is too long."))
    assert read_it(web).status_code == 400 and "too long" in read_it(web).json()["detail"]
    fail(StepFailed("video: the AI service answered 503"))
    assert read_it(web).status_code == 502
    monkeypatch.setattr(api.readers, "read", lambda *a: LINES)
    assert read_it(web).status_code == 200


def test_a_recording_can_be_played_from_any_second_and_only_from_the_own_case(web, reader, app):
    lock(web, data=b"0123456789")
    r = web.get("/api/evidence/E7/media", headers={"Range": "bytes=2-4"})
    assert r.status_code == 206 and r.content == b"234" and r.headers["content-type"] == "video/mp4" and r.headers["x-content-type-options"] == "nosniff"
    assert web.get("/api/evidence/E1/media").status_code == 404 and invented(app).get("/api/evidence/E7/media").status_code == 404


def test_a_picture_needs_a_name_but_no_times(web, reader):
    assert lock(web, "The lock is broken.\n\nA tool lies on the floor.", name="door.png", person=" ").status_code == 400
    assert lock(web, " ", name="door.png").status_code == 400
    assert lock(web, "The lock is broken.\n\nA tool lies on the floor.", name="door.png").status_code == 200
    item = web.get("/api/case").json()["evidence"][-1]
    assert item["kind"] == "photo" and item["media"] and len(item["segments"]) == 2 and item["clock_checked"] is True
    assert web.get("/api/evidence/E7/media").headers["content-type"] == "image/png"


def test_the_invented_case_ships_with_its_two_recordings(web):
    assert [e["id"] for e in web.get("/api/case").json()["evidence"] if e["media"]] == ["E4", "E5"]
    assert all(web.get(f"/api/evidence/{e}/media").status_code == 200 for e in ("E4", "E5"))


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
    sign_in(web)
    assert web.post("/api/run", json={"mode": "saved"}).status_code == 200
    assert web.get("/api/case").json()["result"]["mode"] == "saved"


def test_a_saved_run_is_only_offered_for_exactly_the_same_evidence(web):
    _save(web)
    web.post("/api/evidence/letter")
    assert web.get("/api/case").json()["saved"] is False
    sign_in(web)
    assert web.post("/api/run", json={"mode": "saved"}).status_code == 404


def test_new_evidence_marks_the_result_as_out_of_date(web):
    live(web)
    finish(web)
    web.post("/api/evidence/letter")
    case = web.get("/api/case").json()
    assert case["stale"] is True and case["result"]


# --- the officer -----------------------------------------------------------

def test_a_case_is_only_opened_under_a_name(web, app):
    _save(web)
    run = lambda: web.post("/api/run", json={"mode": "saved"}).status_code
    assert run() == 400 and web.post("/api/run", json={"mode": "live", "code": "right-code"}).status_code == 400
    assert sign_in(web, "  ") == 400 and sign_in(web, "x" * 81) == 422 and run() == 400
    assert sign_in(web, " SI Das ") == 200 and run() == 200
    api.open_cases.clear()  # as after a restart of the server
    assert web.get("/api/case").json()["officer"] == "SI Das" and invented(app).get("/api/case").json()["officer"] == ""


def test_a_change_of_officer_is_logged_and_earlier_decisions_keep_their_name(web):
    live(web), finish(web)
    web.post("/api/findings/F1/decision", json={"decision": "accepted"})
    sign_in(web, "SI Roy"), sign_in(web, "SI Roy")
    log = [e for e in web.get("/api/log").json()["entries"] if e["event"] == "officer signed in"]
    assert [(e["officer"], e["before"]) for e in log] == [("SI Das", ""), ("SI Roy", "SI Das")]
    case = web.get("/api/case").json()
    assert case["officer"] == "SI Roy" and case["decisions"]["F1"]["officer"] == "SI Das"
    web.post("/api/restart")
    assert web.get("/api/case").json()["officer"] == ""


def test_the_officer_decides_and_it_is_logged_with_the_name(web):
    live(web)
    finish(web)
    put = lambda f, **d: web.post(f"/api/findings/{f}/decision", json={"note": "", **d}).status_code
    assert put("F1", decision="rejected", note="Only one camera") == 200
    assert put("F9", decision="accepted") == 404 and put("F1", decision="maybe") == 422
    assert web.get("/api/case").json()["decisions"]["F1"]["note"] == "Only one camera"
    assert any(e["event"] == "officer decided" and e["officer"] == "SI Das" for e in web.get("/api/log").json()["entries"])


def test_a_new_result_starts_without_old_decisions(web):
    live(web)
    finish(web)
    web.post("/api/findings/F1/decision", json={"decision": "accepted", "note": ""})
    live(web)
    finish(web)
    assert web.get("/api/case").json()["decisions"] == {}


# --- the officer's own words about the case --------------------------------

def describe(web, **change):
    return web.post("/api/about", json={"title": " Shutter theft, Malda ", "notice": "Reported on 13 December.", **change})


def test_the_officer_writes_the_title_and_the_description(web, app):
    assert describe(web).status_code == 400  # nobody has signed in yet
    sign_in(web)
    assert describe(web).status_code == 200
    api.open_cases.clear()  # as after a restart of the server
    case = web.get("/api/case").json()
    assert (case["title"], case["notice"], case["written_by"]) == ("Shutter theft, Malda", "Reported on 13 December.", "SI Das")
    entry = next(e for e in web.get("/api/log").json()["entries"] if e["event"] == "case described")
    assert entry["title"] == "Shutter theft, Malda" and entry["officer"] == "SI Das"
    assert invented(app).get("/api/case").json()["written_by"] == ""


@pytest.mark.parametrize("change", [{"title": " "}, {"title": "x" * 121}, {"notice": "x" * 601}])
def test_a_description_needs_a_title_and_stays_short(web, change):
    sign_in(web)
    assert describe(web, **change).status_code in (400, 422) and web.get("/api/case").json()["written_by"] == ""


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
    assert web.get("/api/evidence/check").json() == {"ok": True, "checked": 8, "changed": []}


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
        sign_in(web)
        assert web.post("/api/run", json={"mode": "saved"}).status_code == 200
        case = web.get("/api/case").json()
        assert len(case["result"]["findings"]) >= findings_at_least and not case["stale"]
        segments = {s["id"]: s["text"] for e in case["evidence"] for s in e["segments"]}
        quotes = [q for f in case["result"]["findings"] for q in f["supports"] + f["questioned"]]
        assert quotes and all(segments[q["segment_id"]][q["begin"]:q["end"]] == q["quote"] for q in quotes)
        web.post("/api/evidence/letter")


# --- looking ahead ----------------------------------------------------------

AHEAD = {"missing": {"items": [{"id": "M1", "what": "The call record"}], "dropped": 0}, "scenarios": {"items": [], "dropped": 0}}


def test_doubting_a_document_needs_no_ai_and_leaves_the_result_alone(web):
    assert web.get("/api/without?doubted=E4").status_code == 404  # nothing analysed yet
    live(web), finish(web)
    before = web.get("/api/case").json()["result"]
    answer = web.get("/api/without?doubted=E4,E99").json()
    assert set(answer) == {"claims", "findings"} and "F1" in answer["findings"]
    assert [s["after"] for s in web.get("/api/history").json()["story"]] == [e["id"] for e in web.get("/api/case").json()["evidence"]]
    assert web.get("/api/case").json()["result"] == before


def test_a_failed_look_ahead_does_not_cost_the_result(app, monkeypatch, tmp_path):
    monkeypatch.undo()
    monkeypatch.setattr(api.engine, "run", lambda *a: dict(RESULT))
    def broken(*a):
        raise StepFailed("missing: no answer")
    monkeypatch.setattr(api.ahead, "look", broken)
    result = api.investigate(None, api.Audit(tmp_path / "l.jsonl"), lambda step: None)
    assert result["findings"] and result["ahead"] == {"problem": "missing: no answer"}


def test_the_officers_own_what_if_needs_the_code_and_is_kept(web, monkeypatch):
    monkeypatch.setattr(api, "investigate", lambda *a: {**RESULT, "ahead": AHEAD})
    monkeypatch.setattr(api.ahead, "scenarios", lambda vault, result, ai, asked: {"items": [{"id": "S1", "title": "x", "asked": asked}], "dropped": 0})
    ask = lambda code, text="What if the clock was slow?": web.post("/api/whatif", json={"code": code, "text": text})
    assert ask("right-code").status_code == 404
    live(web), finish(web)
    assert ask("wrong").status_code == 403 and ask("right-code", "  ").status_code == 400
    assert ask("right-code").json()["added"] == 1 and ask("right-code").json()["added"] == 1
    kept = web.get("/api/case").json()["result"]["ahead"]["scenarios"]["items"]
    assert [s["id"] for s in kept] == ["S2", "S1"] and not api.live["busy"].locked()


def test_an_officer_can_note_what_became_of_missing_evidence(web, monkeypatch):
    monkeypatch.setattr(api, "investigate", lambda *a: {**RESULT, "ahead": AHEAD})
    live(web), finish(web)
    say = lambda which, state: web.post(f"/api/missing/{which}", json={"state": state}).status_code
    assert say("M1", "asked for") == 200 and say("M9", "found") == 404 and say("M1", "guilty") == 422
    assert web.get("/api/case").json()["decisions"]["M1"] == {"state": "asked for", "officer": "SI Das"}
    assert any(e["event"] == "missing evidence noted" for e in web.get("/api/log").json()["entries"])


def test_the_home_page_and_the_case_room_have_their_own_addresses(tmp_path):
    for name in ("index", "case"):
        (tmp_path / f"{name}.html").write_text(name)
    assert [api.page(p, tmp_path).name for p in ("", "case", "case/", "anything", "../secret")] == ["index.html", "case.html", "case.html", "index.html", "index.html"]


@pytest.mark.skipif(not api.SITE.exists(), reason="the website has not been built")
def test_a_browser_always_asks_for_the_newest_page(app):
    assert TestClient(app).get("/case").headers["cache-control"] == "no-cache"


def google_account():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(65537, 2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return json.dumps({"type": "service_account", "client_email": "a@b.example", "private_key": key, "private_key_id": "1", "token_uri": "https://oauth2.example/token"})


def google_answers(status, *tokens):
    calls = []

    def request(url, **_):
        calls.append(url)
        body = {"access_token": tokens[len(calls) - 1], "expires_in": 3600} if status == 200 else {"error": "invalid_grant"}
        return type("Answer", (), {"status": status, "headers": {}, "data": json.dumps(body).encode()})()
    return request, calls


def test_a_hosted_app_renews_its_google_login_before_the_hour_is_over(monkeypatch):
    monkeypatch.setattr(api, "google_login", None)
    env = {"GOOGLE_LOGIN": google_account()}
    request, calls = google_answers(200, "first", "second")
    api.renew_login(env, request)
    api.renew_login(env, request)
    assert (env["VERTEX_TOKEN"], len(calls)) == ("first", 1)
    api.google_login.expiry -= api.timedelta(minutes=51)
    api.renew_login(env, request)
    assert (env["VERTEX_TOKEN"], len(calls)) == ("second", 2)


def test_a_failed_login_keeps_the_app_alive_and_never_logs_the_key(monkeypatch, caplog):
    monkeypatch.setattr(api, "google_login", None)
    for account in (google_account(), "not json at all, secret-words"):
        env = {"GOOGLE_LOGIN": account, "VERTEX_TOKEN": "old"}
        api.renew_login(env, google_answers(400)[0])
        assert env["VERTEX_TOKEN"] == "old"
    assert "Google login" in caplog.text and "PRIVATE" not in caplog.text and "secret-words" not in caplog.text


def test_on_google_cloud_the_server_uses_its_own_login_without_a_key(monkeypatch):
    class Own:
        expiry = token = None
        def refresh(self, ask): self.token, self.expiry = "own", datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
    asked = []
    monkeypatch.setattr(api, "google_login", None)
    monkeypatch.setattr(api.google.auth, "default", lambda scopes: asked.append(scopes) or (Own(), "a-project"))
    env = {"K_SERVICE": "reveal"}
    api.renew_login(env)
    api.renew_login(env)
    assert env["VERTEX_TOKEN"] == "own" and len(asked) == 1


def test_without_a_google_account_the_given_token_is_used():
    env = {"VERTEX_TOKEN": "mine"}
    api.renew_login(env)
    assert env == {"VERTEX_TOKEN": "mine"}


def test_every_live_turn_starts_with_a_fresh_login(web, monkeypatch):
    sign_in(web)
    done = []
    monkeypatch.setattr(api, "renew_login", lambda: done.append(1))
    web.post("/api/run", json={"mode": "live", "code": "right-code"})
    finish(web)
    assert done == [1]
