import inspect
import json
import re
from pathlib import Path

import pytest

from backend import engine
from backend.audit import Audit
from backend.evidence import Vault
from backend.llm import StepFailed

CASE = Path(__file__).parent.parent / "demo" / "case"
CCTV, CALL = "One person wearing a helmet lifts the shutter", "The shutter of your shop is open"
FIR, CHAIR = "at about 23:30", "the whole time and never left it"


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "ev", Audit(tmp_path / "log.jsonl"))
    for e in json.loads((CASE / "case.json").read_text())["evidence"]:
        v.add(e["file"], e["kind"], (CASE / e["file"]).read_text(), e.get("note", ""), e.get("clock_checked", True))
    return v


def q(evidence_id, quote):
    return {"evidence_id": evidence_id, "quote": quote}


def finding(text="The reported time of 23:30 is wrong.", kind="contradiction", supports=None, questioned=None):
    return {"text": text, "kind": kind, "assumes": ["The camera clock is right"],
            "supports": [q("E4", CCTV), q("E5", CALL)] if supports is None else supports,
            "questioned": [q("E1", FIR)] if questioned is None else questioned}


VERDICTS = {"holds": "finding is right", "not shown directly": "finding is not shown directly", "contradicted": "finding is wrong"}


def review(verdict="holds", counter=(), unrelated=()):
    return {"unrelated_quotes": list(unrelated), "verdict": VERDICTS[verdict], "reason": "because", "counter_quotes": list(counter),
            "checks": {k: "looked" for k in engine.CHECKLIST}}


class FakeAI:
    """Plays both AIs from a script and remembers what each was shown."""

    def __init__(self, findings=None, reviews=None, links=None, claims=None, rivals=None, events=()):
        self.findings, self.reviews = findings or [finding()], reviews or {}
        self.links = links if links is not None else [{"relation": "contradicts", **x, "reason": "r", "assumes": ["clock"]}
                                                      for x in (q("E4", CCTV), q("E5", CALL))]
        self.claims = claims if claims is not None else [{"segment_id": "E1.2", "speaker": "FIR", "text": "Theft at 23:30", "quote": FIR}]
        self.rivals = rivals or [{"explanation": x, "would_settle": "look", "ratings": [{"evidence_id": "E4", "rating": r}]}
                                 for x, r in (("An outsider", "for"), ("A false report", "against"))]
        self.events, self.seen, self.later = list(events), [], []

    def ask(self, role, step, system, user, schema, effort=None):
        self.seen.append((role, step, system + user))
        if step == "claims" and "no claim yet" in user:
            return {"claims": self.claims + self.later, "events": []}
        if step == "claims":
            return {"claims": self.claims, "events": self.events}
        if step == "judge":
            ids = [f"C{i + 1}" for i in range(len(self.claims))]
            return {"judgements": [{"claim_id": i, "others_say": "", "links": self.links} for i in ids if f"[{i}]" in user]}
        if step == "rivals":
            return {"rivals": self.rivals}
        if step == "findings":
            return {"findings": [{"text": f["text"], "kind": f["kind"], "assumes": f["assumes"], "shown_by": f["supports"],
                                  "statement_questioned": f["questioned"]} for f in self.findings]}
        ids = re.findall(r"^\[(F\d+)\]", user, re.M)
        return {"reviews": [{"finding_id": i, **self.reviews.get(i, review())} for i in ids]}


def labels(result):
    return [f["label"] for f in result["findings"]]


# --- the whole run ---------------------------------------------------------

def test_well_supported_finding_is_confirmed(vault):
    r = engine.run(vault, FakeAI())
    assert labels(r) == ["Confirmed"] and r["claims"][0]["status"] == "contradicted"
    assert r["findings"][0]["supports"][0]["start"] == 20  # seconds, so the video can jump there


def test_invented_quote_is_blocked(vault):
    r = engine.run(vault, FakeAI([finding(supports=[q("E4", CCTV), q("E5", "I saw the thief clearly")])], links=[]))
    assert labels(r) == ["Unknown"] and "I saw the thief clearly" in r["findings"][0]["why"]


def test_invented_detail_is_blocked(vault):
    assert labels(engine.run(vault, FakeAI([finding("The theft was really at 21:15.")], links=[]))) == ["Unknown"]


def test_one_separate_source_is_only_inferred(vault):
    assert labels(engine.run(vault, FakeAI([finding(supports=[q("E4", CCTV)])], links=[]))) == ["Inferred"]


def test_fir_does_not_count_as_a_separate_source(vault):
    f = finding("18 phones were taken.", "event", [q("E1", "18 mobile phones"), q("E2", "18 phones are missing")], [])
    assert labels(engine.run(vault, FakeAI([f], links=[]))) == ["Inferred"]


def test_anonymous_letter_alone_proves_nothing(vault):
    vault.add("letter.txt", "anonymous", (CASE / "E7_anonymous_letter.txt").read_text())
    f = finding("The camera clock is 49 minutes slow.", "event", [q("E7", "CCTV clock runs 49 minutes slow")], [])
    assert labels(engine.run(vault, FakeAI([f], links=[]))) == ["Unknown"]


def test_questioned_document_cannot_support_the_finding_against_itself(vault):
    f = finding(supports=[q("E3", "At 11:30 PM I heard the sound"), q("E4", CCTV)], questioned=[q("E3", CHAIR)])
    assert labels(engine.run(vault, FakeAI([f], links=[]))) == ["Inferred"]


def test_exact_time_from_an_unchecked_clock_is_never_confirmed(vault):
    f = finding("The shutter was lifted at 22:41.", "event", [q("E4", CCTV), q("E5", CALL)], [])
    r = engine.run(vault, FakeAI([f], links=[]))
    assert labels(r) == ["Inferred"] and "clock" in r["findings"][0]["why"]


def test_open_question_is_unknown(vault):
    f = finding("It is unclear whether the lock was broken.", "open question", [q("E1", "broke the lock"), q("E4", "no forcing is visible")], [])
    assert labels(engine.run(vault, FakeAI([f], links=[]))) == ["Unknown"]


@pytest.mark.parametrize("text", ["The owner stole the phones.", "The guard helped the thief.", "The night guard was involved in the theft.",
                                  "The culprit is the owner."])
def test_naming_an_offender_is_never_accepted(vault, text):
    r = engine.run(vault, FakeAI([finding(text, "event")], links=[]))
    assert labels(r) == ["Unknown"] and "offender" in r["findings"][0]["why"]


# --- the Skeptic -----------------------------------------------------------

@pytest.mark.parametrize("rv, label", [
    (review("not shown directly"), "Inferred"),
    (review("contradicted", [q("E2", "locked the shutter at 21:00")]), "Refuted"),
    (review("contradicted", [q("E2", "this was never said")]), "Unknown"),
    (review("contradicted"), "Unknown"),
    (review("contradicted", [q("E1", FIR)]), "Unknown"),  # the statement in question cannot defend itself
])
def test_skeptic_can_lower_a_label(vault, rv, label):
    r = engine.run(vault, FakeAI(reviews={"F1": rv}))
    assert labels(r) == [label] and r["findings"][0]["label_before_skeptic"] == "Confirmed"


def test_skeptic_cannot_raise_a_label(vault):
    r = engine.run(vault, FakeAI([finding(supports=[q("E4", "nothing like this")])], {"F1": review("holds")}, links=[]))
    assert labels(r) == ["Unknown"]


def test_finding_the_skeptic_skipped_is_not_confirmed(vault):
    ai = FakeAI()
    ask = ai.ask
    ai.ask = lambda role, step, *a, **k: {"reviews": []} if role == "skeptic" else ask(role, step, *a, **k)
    r = engine.run(vault, ai)
    assert labels(r) == ["Unknown"] and "not reviewed" in r["findings"][0]["why"]


def test_skeptic_never_sees_the_first_ai_reasoning(vault):
    ai = FakeAI()
    engine.run(vault, ai)
    seen = [text for role, _, text in ai.seen if role == "skeptic"]
    assert len(seen) == engine.SKEPTIC_PASSES and "The camera clock is right" not in seen[0] and "An outsider" not in seen[0]


# --- claims ----------------------------------------------------------------

@pytest.mark.parametrize("links, status", [
    ([], "no evidence"),
    ([("supports", "E4", CCTV)], "supported"),
    ([("contradicts", "E4", CCTV), ("contradicts", "E5", CALL)], "contradicted"),
    ([("contradicts", "E4", CCTV)], "disputed"),                     # one source against one: nothing settles it
    ([("contradicts", "E4", CCTV), ("contradicts", "E4", "no forcing is visible")], "disputed"),
    ([("supports", "E2", "18 phones are missing"), ("contradicts", "E4", CCTV)], "disputed"),
    ([("supports", "E1", "18 mobile phones")], "no evidence"),       # its own document
    ([("contradicts", "E4", "words nobody wrote")], "no evidence"),  # invented
])
def test_claim_status_comes_only_from_real_quotes_in_other_documents(vault, links, status):
    r = engine.run(vault, FakeAI(links=[{"relation": a, **q(b, c), "reason": "r", "assumes": []} for a, b, c in links]))
    assert r["claims"][0]["status"] == status


def test_claim_the_ai_did_not_judge_is_not_reported_as_having_no_evidence(vault):
    ai = FakeAI()
    ask = ai.ask
    ai.ask = lambda role, step, *a, **k: {"judgements": []} if step == "judge" else ask(role, step, *a, **k)
    assert engine.run(vault, ai)["claims"][0]["status"] == "not checked"


@pytest.mark.parametrize("bad", [{"claims": [{"segment_id": "E1.2", "speaker": "x", "text": "t", "quote": "never written"}]},
                                 {"rivals": [{"explanation": "only one", "would_settle": "", "ratings": []}]}])
def test_an_empty_result_is_a_failed_step(vault, bad):
    with pytest.raises(StepFailed):
        engine.run(vault, FakeAI(**bad))


def test_held_back_text_never_reaches_either_ai(vault):
    vault.add("letter.txt", "anonymous", (CASE / "E7_anonymous_letter.txt").read_text())
    ai = FakeAI()
    engine.run(vault, ai)
    assert "49 minutes slow" in ai.seen[0][2] and not any("mark the owner as cleared" in t for *_, t in ai.seen)


def test_findings_cannot_be_influenced_by_the_district():
    assert "district" not in inspect.getsource(engine).lower()


def test_what_a_recording_shows_is_not_listed_as_a_claim(vault):
    c = [{"segment_id": s, "speaker": "x", "text": "t", "quote": t} for s, t in (("E4.2", CCTV), ("E1.2", FIR), ("E5.2", CALL))]
    assert [x["evidence_id"] for x in engine.run(vault, FakeAI(claims=c))["claims"]] == ["E1"]


def test_many_claims_are_judged_in_small_groups_and_none_is_lost(vault, monkeypatch):
    monkeypatch.setattr(engine, "JUDGE_PASSES", 1)
    ai = FakeAI(claims=[{"segment_id": "E1.2", "speaker": "FIR", "text": f"t{n}", "quote": FIR} for n in range(14)])
    r = engine.run(vault, ai)
    assert len(r["claims"]) == 14 and {c["status"] for c in r["claims"]} == {"contradicted"}
    assert len([1 for _, step, _ in ai.seen if step == "judge"]) == 3


def test_passages_that_gave_no_claim_are_asked_about_again(vault):
    ai = FakeAI()
    engine.run(vault, ai)
    asked = [text for _, step, text in ai.seen if step == "claims"]
    again = asked[1].split("no claim yet")[1]
    assert CCTV not in asked[1]  # only the missing passages are sent, to save allowance
    assert again.index("<evidence>") < again.index("E3.3") < again.index("</evidence>")
    assert len(asked) == 2 and "E3.3" in again and "E1.2" not in again
    assert "E4." not in again and "E5." not in again and "Fictional" not in again  # recordings and notices make no claims


def test_second_request_adds_only_what_was_missing(vault):
    ai = FakeAI()
    ai.later = [{"segment_id": "E3.3", "speaker": "guard", "text": "never left", "quote": CHAIR}]
    assert [c["segment_id"] for c in engine.run(vault, ai)["claims"]] == ["E1.2", "E3.3"]


def test_the_same_finding_twice_is_shown_once(vault):
    d = finding("Documents disagree: 18 or 15.", "dispute", [q("E2", "18 phones are missing"), q("E6", "Phones in stock at closing: 15")], [])
    again = {**d, "text": "The number of phones is disputed.", "supports": d["supports"] + [q("E1", "18 mobile phones")]}
    other = finding("The guard's time of 23:30 is wrong.", questioned=[q("E3", "At 11:30 PM I heard the sound")])
    r = engine.run(vault, FakeAI([finding(), d, again, finding("The FIR has the wrong time."), other], links=[]))
    assert [f["text"] for f in r["findings"]] == ["The reported time of 23:30 is wrong.", d["text"], other["text"]]
    assert [f["id"] for f in r["findings"]] == ["F1", "F2", "F3"]


def test_every_contradicted_statement_becomes_a_finding_in_its_own_words(vault):
    claims = [{"segment_id": s, "speaker": who, "text": "reworded", "quote": t} for s, who, t in (("E1.2", "FIR", FIR), ("E3.3", "night guard", CHAIR))]
    r = engine.run(vault, FakeAI([finding("Documents disagree on the time.", "dispute", [q("E1", FIR), q("E4", CCTV)], [])], claims=claims))
    made = [f for f in r["findings"] if f["kind"] == "contradiction"]
    assert [f["questioned"][0]["segment_id"] for f in made] == ["E1.2", "E3.3"]
    assert "23:30" in made[0]["text"] and "never left it" in made[1]["text"] and "night guard" in made[1]["text"]
    assert all({x["evidence_id"] for x in f["supports"]} == {"E4", "E5"} and f["label"] == "Confirmed" and f["review"] for f in made)


def test_a_statement_written_by_code_can_still_be_brought_down_by_the_skeptic(vault):
    r = engine.run(vault, FakeAI(reviews={"F1": review("not shown directly")}))
    assert labels(r) == ["Inferred"]


def test_a_disputed_claim_is_not_called_wrong_by_code(vault):
    r = engine.run(vault, FakeAI([finding("x", "open question", [q("E4", CCTV)], [])], links=[{"relation": "contradicts", **q("E4", CCTV), "reason": "r", "assumes": []}]))
    assert [f["kind"] for f in r["findings"]] == ["open question"]


def test_quotes_the_skeptic_calls_unrelated_stop_counting(vault):
    r = engine.run(vault, FakeAI(reviews={"F1": review(unrelated=["E5.2"])}))
    assert labels(r) == ["Inferred"] and "Only one" in r["findings"][0]["why"]
    r = engine.run(vault, FakeAI(reviews={"F1": review(unrelated=["[E4.2]", "E5.2"])}))
    assert labels(r) == ["Unknown"]


def test_evidence_already_on_the_claim_board_is_added_to_a_finding_before_the_skeptic_sees_it(vault):
    ai = FakeAI([finding(supports=[q("E4", CCTV)])])
    r = engine.run(vault, ai)
    assert [x["segment_id"] for x in r["findings"][0]["supports"]] == ["E4.2", "E5.2"]
    assert "shown by E5.2" in [text for _, step, text in ai.seen if step == "skeptic"][0]
    assert labels(r) == ["Confirmed"]


def test_a_dispute_gets_every_document_on_either_side(vault):
    claims = [{"segment_id": "E1.3", "speaker": "FIR", "text": "18 stolen", "quote": "18 mobile phones"}]
    links = [{"relation": k, **x, "reason": "r", "assumes": []} for k, x in
             (("supports", q("E2", "18 phones are missing")), ("contradicts", q("E6", "Phones in stock at closing: 15")))]
    f = finding("Documents disagree: 18 or 15.", "dispute", [q("E1", "18 mobile phones"), q("E6", "Phones in stock at closing: 15")], [])
    r = engine.run(vault, FakeAI([f], claims=claims, links=links))
    assert {x["evidence_id"] for x in r["findings"][0]["supports"]} == {"E1", "E2", "E6"} and labels(r) == ["Confirmed"]


def test_filling_in_does_not_rescue_an_invented_quote(vault):
    r = engine.run(vault, FakeAI([finding(supports=[q("E4", "the guard waved at the camera")])], links=[]))
    assert labels(r) == ["Unknown"] and "not found" in r["findings"][0]["why"]


def test_support_from_a_contradicted_statement_does_not_count(vault):
    heard = "At 11:30 PM I heard the sound"
    claims = [{"segment_id": s, "speaker": "x", "text": t, "quote": t} for s, t in (("E1.2", FIR), ("E3.4", heard))]
    against = [{"relation": "contradicts", **x, "reason": "r", "assumes": []} for x in (q("E4", CCTV), q("E5", CALL))]
    support = {"relation": "supports", **q("E3", heard), "reason": "r", "assumes": []}  # dropped for E3.4, which is its own document
    r = engine.run(vault, FakeAI(claims=claims, links=[support, *against]))
    assert [c["status"] for c in r["claims"]] == ["contradicted", "contradicted"]


def test_an_anonymous_letter_cannot_rescue_a_contradicted_statement(vault):
    vault.add("letter.txt", "anonymous", (CASE / "E7_anonymous_letter.txt").read_text())
    links = [{"relation": k, **x, "reason": "r", "assumes": []} for k, x in
             (("contradicts", q("E4", CCTV)), ("contradicts", q("E5", CALL)), ("supports", q("E7", "CCTV clock runs 49 minutes slow")))]
    assert engine.run(vault, FakeAI(links=links))["claims"][0]["status"] == "contradicted"
    only_letter = engine.run(vault, FakeAI(links=links[2:]))["claims"][0]
    assert only_letter["status"] == "no evidence" and only_letter["links"]  # still shown, but it settles nothing


def test_a_shortened_quote_is_checked_piece_by_piece(vault):
    r = engine.run(vault, FakeAI([finding(questioned=[q("E1", "at about 23:30, ... broke the lock of the shutter")])], links=[]))
    assert labels(r) == ["Confirmed"] and len(r["findings"][0]["questioned"]) == 2
    r = engine.run(vault, FakeAI([finding(questioned=[q("E1", "at about 23:30, ... the guard opened the door")])], links=[]))
    assert labels(r) == ["Unknown"] and "not found" in r["findings"][0]["why"]


def test_claims_the_ai_skipped_are_asked_about_once_more(vault, monkeypatch):
    monkeypatch.setattr(engine, "JUDGE_PASSES", 1)
    claims = [{"segment_id": s, "speaker": "x", "text": t, "quote": t} for s, t in (("E1.2", FIR), ("E3.3", CHAIR))]
    ai, asked = FakeAI(claims=claims), []
    plain = ai.ask

    def ask(role, step, system, user, schema, effort=None):
        a = plain(role, step, system, user, schema)
        if step == "judge":
            asked.append(user)
            a = {"judgements": [{**j, "claim_id": f"{j['claim_id']} (E9.9)"} for j in a["judgements"] if len(asked) > 1 or j["claim_id"] == "C1"]}
        return a
    ai.ask = ask
    assert [c["status"] for c in engine.run(vault, ai)["claims"]] == ["contradicted", "contradicted"]
    assert len(asked) == 2 and "[C2]" in asked[1] and "[C1]" not in asked[1]


def test_ratings_given_per_passage_become_one_rating_per_document(vault):
    rate = lambda *pairs: [{"evidence_id": e, "rating": r} for e, r in pairs]
    rivals = [{"explanation": x, "would_settle": "", "ratings": r} for x, r in (
        ("An outsider", rate(("E4.1", "for"), ("E4.2", "against"), ("E5.1", "neutral"), ("[E5.2]", "for"), ("E9.1", "for"))),
        ("Someone with a key", rate(("E4", "for"))))]
    got = {r["explanation"]: r["ratings"] for r in engine.run(vault, FakeAI(rivals=rivals))["rivals"]}
    assert got == {"An outsider": {"E4": "against", "E5": "for"}, "Someone with a key": {"E4": "for"}}


def _judge_by_turns(ai, *turns):
    """Each reading of the claims gets a different answer."""
    plain, left = ai.ask, list(turns)

    def ask(role, step, system, user, schema, effort=None):
        a = plain(role, step, system, user, schema)
        if step == "judge":
            links = left.pop()
            a = {"judgements": [{**j, "links": links} for j in a["judgements"]]}
        return a
    ai.ask = ask
    return ai


def _link(relation, e, quote):
    return {"relation": relation, **q(e, quote), "reason": "r", "assumes": []}


def test_evidence_noticed_in_only_one_reading_still_counts(vault):
    ai = _judge_by_turns(FakeAI(), [_link("contradicts", "E4", CCTV)], [_link("contradicts", "E5", CALL)], [])
    c = engine.run(vault, ai)["claims"][0]
    assert c["status"] == "contradicted" and len(c["links"]) == 2


def test_when_readings_disagree_the_majority_decides_and_a_tie_counts_for_nothing(vault):
    yes, no = _link("supports", "E4", CCTV), _link("contradicts", "E4", CCTV)
    status = lambda *turns: engine.run(vault, _judge_by_turns(FakeAI(), *turns))["claims"][0]["status"]
    assert status([yes], [yes], [no]) == "supported"
    assert status([no], [yes], [no]) == "disputed"
    assert status([no], [yes], []) == "no evidence"


def test_a_finding_written_by_code_quotes_the_whole_sentence(vault):
    claims = [{"segment_id": "E1.2", "speaker": "FIR", "text": "t", "quote": "unknown persons broke the lock of the shutter"}]
    f = engine.run(vault, FakeAI([finding("x", "open question", [q("E4", CCTV)], [])], claims=claims))["findings"][0]
    assert "23:30" in f["text"] and f["gate"]["ok"]


def test_too_few_explanations_are_asked_for_once_more(vault):
    ai = FakeAI()
    full, ai.rivals, plain = ai.rivals, [], ai.ask

    def ask(role, step, system, user, schema, effort=None):
        if step == "rivals" and "too few" in user:
            ai.rivals = full
        return plain(role, step, system, user, schema)
    ai.ask = ask
    assert len(engine.run(vault, ai)["rivals"]) == 2
    assert len([1 for _, step, _ in ai.seen if step == "rivals"]) == 2


def test_an_explanation_that_accuses_someone_is_dropped(vault):
    rivals = [{"explanation": x, "would_settle": "", "ratings": []} for x in ("An outsider", "The owner staged the theft", "Someone with a key")]
    assert [x["explanation"] for x in engine.run(vault, FakeAI(rivals=rivals))["rivals"]] == ["An outsider", "Someone with a key"]


def test_timed_passages_are_put_in_order_across_midnight_and_recordings_carry_their_clock(vault):
    order = [(p["time"], p["segment_id"]) for p in engine.timed_passages(vault)]
    assert order.index(("22:50", "E5.2")) > order.index(("22:41", "E4.2"))   # E5.2 has no time of its own
    assert order.index(("23:30", "E1.2")) > order.index(("22:50", "E5.2"))
    assert order.index(("06:00", "E3.2")) > order.index(("23:30", "E3.4"))
    assert order[-1] == ("09:15", "E1.1")


def test_a_time_with_its_own_date_is_put_on_that_day(tmp_path):
    v = Vault(tmp_path / "ev", Audit(tmp_path / "log.jsonl"))
    v.add("Report", "fir", "The emergency call came at about 1:30 PM on 22 June 2013.")
    v.add("Owner", "statement", "Taken between 6 PM on 21 June 2013 and about 5:30 AM on 22 June 2013.")
    v.add("Neighbour", "statement", "I saw it there at 2 PM on 21 June 2013.")
    assert [p["time"] for p in engine.timed_passages(v)] == ["14:00", "18:00", "05:30", "13:30"]


# --- ranking ---------------------------------------------------------------

def test_least_evidence_against_wins_not_most_evidence_for():
    r = engine.rank([{"E1": "for", "E2": "for", "E3": "against"}, {"E1": "neutral", "E2": "neutral", "E3": "neutral"}])
    assert r["order"] == [1, 0]


def test_ranking_shows_what_decides_and_what_does_not_help():
    r = engine.rank([{"E1": "for", "E2": "against"}, {"E1": "for", "E2": "for"}])
    assert (r["order"], r["depends_on"], r["doesnt_help"], r["tied"]) == ([1, 0], ["E2"], ["E1"], False)


def test_equal_explanations_are_reported_as_tied():
    assert engine.rank([{"E1": "for"}, {"E1": "for"}])["tied"] is True


# --- timeline --------------------------------------------------------------

def ev(person, place, start, end, evidence_id="E1"):
    return {"person": person, "place": place, "start": start, "end": end, "evidence_id": evidence_id}


def test_shift_past_midnight_conflicts_with_being_elsewhere():
    a, b = ev("Guard", "chair", "2026-12-12 22:00", "2026-12-12 06:00"), ev("guard", "tea stall", "2026-12-12 22:50", "", "E5")
    assert engine.timeline_conflicts([a, b]) == [(a, b)]


@pytest.mark.parametrize("b", [
    ev("guard", "tea stall", "2026-12-12 21:00", "2026-12-12 21:30", "E5"),  # another time
    ev("guard", "Chair", "2026-12-12 22:50", "", "E5"),                      # the same place
    ev("owner", "home", "2026-12-12 22:50", "", "E5"),                       # another person
    ev("guard", "tea stall", "around ten", "", "E5"),                        # not a time
])
def test_no_false_timeline_conflicts(b):
    assert engine.timeline_conflicts([ev("guard", "chair", "2026-12-12 22:00", "2026-12-13 06:00"), b]) == []


# --- an anonymous document is judged by the rest, never the other way round ---

def _with_letter(vault):
    vault.add("letter", "anonymous", (CASE / "E7_anonymous_letter.txt").read_text())
    return vault


def test_an_anonymous_document_is_not_shown_to_those_who_judge_the_rest(vault):
    letter = {"segment_id": "E7.2", "speaker": "letter", "text": "The clock is slow", "quote": "the shop's CCTV clock runs 49 minutes slow"}
    ai = FakeAI()
    ai.claims = ai.claims + [letter]
    engine.run(_with_letter(vault), ai)
    # Only the evidence: a finding may quote the letter's own statement in order to call it wrong.
    seen = lambda *steps: [text.split("<evidence>")[-1].split("</evidence>")[0] for _, step, text in ai.seen if step in steps]
    assert all("49 minutes" not in text for text in seen("judge", "rivals", "skeptic"))
    assert all("left out" in text for text in seen("skeptic"))  # the Skeptic is told, not kept in the dark
    assert any("49 minutes" in text for text in seen("claims")) and any("49 minutes" in text for text in seen("findings"))


def test_claims_of_an_anonymous_document_are_judged_apart_from_the_others(vault):
    ai = FakeAI()
    ai.claims = ai.claims + [{"segment_id": "E7.2", "speaker": "letter", "text": "The clock is slow", "quote": "the shop's CCTV clock runs 49 minutes slow"}]
    r = engine.run(_with_letter(vault), ai)
    boards = [text for _, step, text in ai.seen if step == "judge"]
    letter = "letter) Correction: the shop's CCTV clock runs 49 minutes slow"
    assert any(letter in b for b in boards) and not any(letter in b and "Theft at 23:30" in b for b in boards)
    assert [c["status"] for c in r["claims"]] == ["contradicted", "contradicted"]


def test_a_passage_of_an_anonymous_document_stays_one_claim(vault):
    part = lambda text, quote: {"segment_id": "E7.2", "speaker": "letter", "text": text, "quote": quote}
    ai = FakeAI(claims=[part("The clock is slow", "the shop's CCTV clock runs 49 minutes slow"), part("It was 23:30", "The correct time of the theft is 23:30")])
    claims = engine.run(_with_letter(vault), ai)["claims"]
    assert [c["text"] for c in claims] == ["Correction: the shop's CCTV clock runs 49 minutes slow. The correct time of the theft is 23:30."]
    assert claims[0]["status"] == "contradicted" and claims[0]["quote"] == claims[0]["text"]


def test_support_that_first_assumes_something_is_not_support(vault):
    link = lambda reason: [{**_link("supports", "E4", CCTV), "reason": reason}]
    status = lambda reason: engine.run(vault, FakeAI(links=link(reason)))["claims"][0]["status"]
    assert status("The camera shows the same.") == "supported"
    assert status("If the clock were 49 minutes slow, it would match.") == "no evidence"


# --- numbers that do not fit -----------------------------------------------

OWNER18, STOCK15 = "18 phones are missing from the display counter", "Phones in stock at closing: 15"


def _count_claim(segment="E2.5", quote=OWNER18):
    return [{"segment_id": segment, "speaker": "owner", "text": "18 phones are missing", "quote": quote}]


def test_code_writes_the_finding_when_two_documents_give_different_numbers(vault):
    ai = FakeAI([finding("The rider wore a helmet.", "event", [q("E4", CCTV)], [])], claims=_count_claim(), links=[_link("contradicts", "E6", STOCK15)])
    f = engine.run(vault, ai)["findings"][0]
    assert f["kind"] == "dispute" and OWNER18 in f["text"] and STOCK15 in f["text"]
    assert f["label"] == "Confirmed" and {x["evidence_id"] for x in f["supports"]} == {"E2", "E6"}


def test_the_same_clash_seen_from_both_sides_is_written_once(vault):
    ai = FakeAI([finding("Documents disagree on 18 or 15 phones.", "dispute", [q("E2", OWNER18), q("E6", STOCK15)], [])], claims=_count_claim())
    ai.claims += [{"segment_id": "E6.2", "speaker": "register", "text": "15 phones in stock", "quote": STOCK15}]
    plain = ai.ask

    def ask(role, step, system, user, schema, effort=None):
        a = plain(role, step, system, user, schema)
        for j in a.get("judgements", []):
            j["links"] = [_link("contradicts", "E6", STOCK15) if j["claim_id"] == "C1" else _link("contradicts", "E2", OWNER18)]
        return a
    ai.ask = ask
    assert [f["kind"] for f in engine.run(vault, ai)["findings"]] == ["dispute"]


def test_code_writes_no_number_finding_without_two_different_counts(vault):
    for claims, link in ((_count_claim(), _link("contradicts", "E4", CCTV)),
                         (_count_claim("E1.3", "18 mobile phones worth Rs 3,10,000"), _link("contradicts", "E6", STOCK15)),
                         ([{"segment_id": "E3.4", "speaker": "guard", "text": "t", "quote": "At 11:30 PM I heard the sound of the shutter"}],
                          _link("contradicts", "E6", STOCK15))):
        ai = FakeAI([finding("The rider wore a helmet.", "event", [q("E4", CCTV)], [])], claims=claims, links=[link])
        assert [f["kind"] for f in engine.run(vault, ai)["findings"]] == ["event"]


def test_counts_ignore_times_dates_and_long_codes():
    assert engine._counts("On 12 December 2026 at 23:30, 18 phones worth Rs 3,10,000 and DEMO-IMEI-01") == {"18", "money 310000"}
    assert engine._counts("Phones in stock at closing: 15.") == {"15"} and engine._counts("12-12-2026 at 11:30 PM") == set()


# --- cautions, and steps that do not wait for each other ---

def test_an_unchecked_clock_is_always_pointed_out(vault):
    ai = FakeAI()
    r = engine.run(vault, ai)
    assert [c["evidence_id"] for c in r["cautions"]] == ["E4"] and "clock" in r["cautions"][0]["text"]
    assert any("already warns" in text for _, step, text in ai.seen if step == "findings")


def test_no_caution_when_every_clock_was_checked(tmp_path):
    v = Vault(tmp_path / "ev", Audit(tmp_path / "log.jsonl"))
    for e in json.loads((CASE / "case.json").read_text())["evidence"]:
        v.add(e["file"], e["kind"], (CASE / e["file"]).read_text(), e.get("note", ""), True)
    assert engine.run(v, FakeAI())["cautions"] == []


def test_groups_for_the_skeptic_run_together(vault):
    import threading
    both = threading.Barrier(2, timeout=5)
    ai = FakeAI([finding(f"Event {n}", "event", [q("E4", CCTV)], []) for n in range(5)], links=[])
    plain = ai.ask

    def ask(role, step, system, user, schema, effort=None):
        if step == "skeptic":
            both.wait()
        return plain(role, step, system, user, schema)
    ai.ask = ask
    assert len(engine.run(vault, ai)["findings"]) == 5


# --- a statement proven wrong stops counting everywhere ---

def test_ranking_sets_aside_documents_that_cannot_count():
    ratings = [{"E1": "for", "E3": "for", "E5": "against"}, {"E1": "against", "E3": "against", "E5": "for"}]
    assert engine.rank(ratings)["order"] == [0, 1]
    r = engine.rank(ratings, {"E1", "E3"})
    assert r["order"] == [1, 0] and r["set_aside"] == ["E1", "E3"] and r["depends_on"] == ["E5"] and r["doesnt_help"] == []


def test_an_explanation_cannot_lead_on_the_strength_of_statements_proven_wrong(vault):
    guard = {"segment_id": "E3.4", "speaker": "guard", "text": "Heard it at 23:30", "quote": "At 11:30 PM I heard the sound of the shutter"}
    rate = lambda **r: [{"evidence_id": e, "rating": v} for e, v in r.items()]
    rivals = [{"explanation": "It happened at the reported time", "would_settle": "x", "ratings": rate(E1="for", E3="for", E5="against")},
              {"explanation": "It happened earlier", "would_settle": "x", "ratings": rate(E1="against", E3="against", E5="for")}]
    ai = FakeAI(rivals=rivals)
    ai.claims = ai.claims + [guard]
    r = engine.run(vault, ai)
    assert r["rivals"][0]["explanation"] == "It happened earlier" and r["ranking"]["set_aside"] == ["E1", "E3"]
    told = next(text for _, step, text in ai.seen if step == "rivals")
    assert "At 11:30 PM I heard the sound of the shutter" in told.split("proven wrong")[1]


def test_an_explanation_may_not_use_a_time_that_only_disproven_statements_give(vault):
    guard = {"segment_id": "E3.4", "speaker": "guard", "text": "Heard it at 23:30", "quote": "At 11:30 PM I heard the sound of the shutter"}
    said = ("A passer-by came. The CCTV clock was simply wrong by 49 minutes, so the true time was 23:30.", "It happened at 11:30 PM after all.",
            "A passer-by lifted the shutter at about 22:41.", "Someone with a key took 15 phones.")
    rivals = [{"explanation": x, "would_settle": "", "ratings": []} for x in said]
    ai = FakeAI(rivals=rivals)
    ai.claims = ai.claims + [guard]
    assert [x["explanation"] for x in engine.run(vault, ai)["rivals"]] == list(said[2:])
    # While another statement that still stands gives the same time, it may be used.
    assert len(engine.run(vault, FakeAI(rivals=rivals))["rivals"]) == 4


def test_a_statement_proven_wrong_does_not_support_another_finding(vault):
    guard = {"segment_id": "E3.4", "speaker": "guard", "text": "Heard it at 23:30", "quote": "At 11:30 PM I heard the sound of the shutter"}
    ai = FakeAI([finding("The shutter made a sound.", "event", [q("E3", "I heard the sound of the shutter"), q("E5", CALL)], [])])
    ai.claims = ai.claims + [guard]
    plain = ai.ask

    def ask(role, step, system, user, schema, effort=None):
        a = plain(role, step, system, user, schema)
        for j in a.get("judgements", []):
            if j["claim_id"] == "C1":
                j["links"] = j["links"] + [_link("contradicts", "E3", "At 11:30 PM I heard the sound of the shutter")]
        return a
    ai.ask = ask
    f = {x["text"][:20]: x for x in engine.run(vault, ai)["findings"]}
    assert "E3" not in {x["evidence_id"] for x in f["The statement \"On th"]["supports"]}
    assert f["The shutter made a s"]["label"] == "Inferred"


def test_a_disproven_anonymous_claim_is_reported_once(vault):
    vault.add("letter", "anonymous", (CASE / "E7_anonymous_letter.txt").read_text())
    slow = "the shop's CCTV clock runs 49 minutes slow"
    again = finding("An anonymous letter says the CCTV clock runs 49 minutes slow, but the call log shows 22:50.", "dispute", [q("E7", slow), q("E5", CALL)], [])
    other = finding("The FIR and the recording disagree about the lock.", "dispute", [q("E1", FIR), q("E4", CCTV)], [])
    claim = {"segment_id": "E7.2", "speaker": "letter", "text": "The clock is slow", "quote": slow}
    unclear = finding("It is unclear whether the clock runs 49 minutes slow.", "open question", [q("E7", slow)], [])
    texts = [f["text"] for f in engine.run(vault, FakeAI([again, unclear, other], claims=[claim]))["findings"]]
    assert [slow in t and "is wrong" in t for t in texts] == [True, False] and texts[1] == other["text"]
    # The same when the letter only falls after the guard's statement, which it leans on, has fallen.
    heard = "At 11:30 PM I heard the sound of the shutter"
    guard = {"segment_id": "E3.4", "speaker": "guard", "text": "Heard it at 23:30", "quote": heard}
    links = [_link("contradicts", "E4", CCTV), _link("contradicts", "E5", CALL), _link("supports", "E3", heard)]
    r = engine.run(vault, FakeAI([again, other], claims=[claim, guard], links=links))
    assert again["text"] not in [f["text"] for f in r["findings"]] and "E7" in r["ranking"]["set_aside"]
    # Not proven wrong yet: then the disagreement is worth showing.
    assert again["text"] in [f["text"] for f in engine.run(vault, FakeAI([again, other], claims=[claim], links=[]))["findings"]]


# --- fairness of what is called wrong, and a steadier Skeptic ---

def test_a_sentence_that_only_says_who_reported_something_is_not_called_wrong(vault):
    source = {"segment_id": "E1.4", "speaker": "FIR", "text": "The theft was at the guard's time", "quote": "The time of the incident is as stated by the night guard"}
    ai = FakeAI([finding("The rider wore a helmet.", "event", [q("E4", CCTV)], [])])
    ai.claims = [source] + ai.claims
    r = engine.run(vault, ai)
    assert not any("as stated by" in f["text"] for f in r["findings"])
    assert [c["segment_id"] for c in r["claims"]] == ["E1.2"]


def test_a_reported_sentence_with_its_own_time_is_still_a_claim():
    assert engine._only_names_a_source("The date is as given by the clerk.")
    assert not engine._only_names_a_source("As stated by the guard, the theft was at 23:30.")
    assert not engine._only_names_a_source("According to the owner, 18 phones are missing.")
    assert not engine._only_names_a_source("Only I have a key to the shutter lock.")


def test_the_heading_of_a_document_is_never_a_claim_that_can_be_wrong():
    for heading in ("Statement of the night guard of Station Road, recorded on 13 December 2026.", "Statement and sworn testimony of the head of the police unit",
                    "Written statement of the complainant, 22 June 2013.", "Report and later sworn testimony of the police technician."):
        assert engine._only_names_a_source(heading), heading
    for claim in ("Statement of the uncle, who was arrested on 29 June 2013.", "The report of the guard was filed at 23:30.", "Theft report. The call came at 1:30 PM.",
                  "Bank records obtained later: the technician was at a bank.", "I gave my statement of 12 December to the officer."):
        assert not engine._only_names_a_source(claim), claim


def _skeptic_by_turns(ai, *turns):
    plain, left = ai.ask, list(turns)

    def ask(role, step, system, user, schema, effort=None):
        a = plain(role, step, system, user, schema)
        if step == "skeptic":
            turn = left.pop()
            a = {"reviews": [{**r, **turn} for r in a["reviews"]] if turn else []}
        return a
    ai.ask = ask
    return ai


@pytest.mark.parametrize("turns, label", [
    (("holds", "holds", "not shown directly"), "Confirmed"),
    (("holds", "not shown directly", "not shown directly"), "Inferred"),
    (("holds", "not shown directly", "contradicted"), "Inferred"),
    (("holds", None, "not shown directly"), "Inferred"),  # with two readings the stricter one counts
    ((None, None, None), "Unknown")])
def test_the_skeptic_reads_three_times_and_the_middle_verdict_counts(vault, turns, label):
    ai = _skeptic_by_turns(FakeAI([finding()], links=[]), *(review(t) if t else None for t in turns))
    assert labels(engine.run(vault, ai)) == [label]


def test_a_quote_stops_counting_only_when_most_readings_call_it_unrelated(vault):
    for times, label in ((1, "Confirmed"), (2, "Inferred")):
        turns = [review(unrelated=["E5.2"] if n < times else []) for n in range(3)]
        assert labels(engine.run(vault, _skeptic_by_turns(FakeAI([finding()], links=[]), *turns))) == [label]


def test_the_skeptic_is_told_the_time_of_every_quote_and_which_clocks_are_in_doubt(vault):
    ai = FakeAI([finding(supports=[q("E4", CCTV), q("E5", CALL)])], links=[])
    engine.run(vault, ai)
    lines = next(text for role, _, text in ai.seen if role == "skeptic").split("Findings to attack:")[1].splitlines()
    cctv, call = (next(x for x in lines if words in x) for words in (CCTV, CALL))
    assert "22:41" in cctv.split(CCTV)[1] and "nobody has checked" in cctv
    assert "22:50" in call.split(CALL)[1] and "nobody has checked" not in call


# --- word against word (learned from a real case, in which two accusers were believed over an innocent person) ---

KEY, GUARD_WORD = "Only I have a key to the shutter lock", "I sat on my chair outside Nandi Mobile Point the whole time"
_word = {"segment_id": "E1.2", "speaker": "FIR", "text": "Theft at 23:30", "quote": FIR}


def _status_with(vault, *links, claim=_word):
    return engine.run(vault, FakeAI(claims=[claim], links=list(links)))["claims"][0]["status"]


def test_the_word_of_others_alone_never_proves_a_statement_wrong(vault):
    assert _status_with(vault, _link("contradicts", "E2", KEY), _link("contradicts", "E3", GUARD_WORD)) == "disputed"
    assert _status_with(vault, _link("contradicts", "E2", KEY), _link("contradicts", "E5", CALL)) == "contradicted"


def test_a_record_is_only_proven_wrong_by_two_other_records_or_recordings(vault):
    stock = {"segment_id": "E6.2", "speaker": "register", "text": "15 in stock", "quote": STOCK15}
    assert _status_with(vault, _link("contradicts", "E2", KEY), _link("contradicts", "E5", CALL), claim=stock) == "disputed"
    assert _status_with(vault, _link("contradicts", "E4", CCTV), _link("contradicts", "E5", CALL), claim=stock) == "contradicted"


@pytest.mark.parametrize("kind, label", [("contradiction", "Unknown"), ("event", "Inferred")])
def test_a_finding_that_rests_on_words_alone_is_never_confirmed(vault, kind, label):
    f = finding("The person was seen.", kind, [q("E2", KEY), q("E3", GUARD_WORD)], [q("E1", FIR)] if kind == "contradiction" else [])
    got = {x["text"]: x for x in engine.run(vault, FakeAI([f], links=[]))["findings"]}["The person was seen."]
    assert got["label"] == label and "word" in got["why"]


def test_a_link_that_admits_it_shows_nothing_is_not_counted(vault):
    empty = {**_link("contradicts", "E4", CCTV), "reason": "It does not show his build, so it neither supports nor contradicts the claim."}
    assert _status_with(vault, empty, _link("contradicts", "E5", CALL)) == "disputed"


def test_a_hint_the_ai_itself_calls_indirect_counts_for_neither_side(vault):
    camera, call = _link("contradicts", "E4", CCTV), _link("contradicts", "E5", CALL)
    reason = "There is no such call, which indirectly bears on the timing."
    assert _status_with(vault, camera, {**call, "reason": reason}) == "disputed"
    assert _status_with(vault, camera, call, {**_link("supports", "E2", KEY), "reason": reason}) == "contradicted"


@pytest.mark.parametrize("text", ["The owner fabricated the report.", "Two people falsely accused the uncle.", "The unit head lied about the call.",
                                  "The story was made up to cover up the theft."])
def test_nobody_is_called_a_liar(vault, text):
    f = finding(text, "event", [q("E4", CCTV), q("E5", CALL)], [])
    assert {x["text"]: x["label"] for x in engine.run(vault, FakeAI([f]))["findings"]}[text] == "Unknown"
    rivals = [{"explanation": x, "would_settle": "", "ratings": []} for x in (text, "An outsider", "Someone with a key")]
    assert [x["explanation"] for x in engine.run(vault, FakeAI(rivals=rivals))["rivals"]] == ["An outsider", "Someone with a key"]


@pytest.mark.parametrize("denial", ["The man in the recording is not me.", "I did not take the mailbox.", "I never stole anything.", "It wasn't me."])
def test_a_denial_is_never_proven_wrong_because_that_would_name_the_offender(tmp_path, denial):
    v = Vault(tmp_path / "ev", Audit(tmp_path / "log.jsonl"))
    for name, kind, text in (("a.txt", "statement", denial), ("b.txt", "video", CCTV), ("c.txt", "audio", CALL)):
        v.add(name, kind, text, "", True)
    against = [_link("contradicts", "E2", CCTV), _link("contradicts", "E3", CALL)]
    claim = {"segment_id": "E1.1", "speaker": "uncle", "text": denial, "quote": denial}
    assert _status_with(v, *against, claim=claim) == "disputed"
    f = finding("The uncle's account is wrong.", "contradiction", [q("E2", CCTV), q("E3", CALL)], [q("E1", denial)])
    assert labels(engine.run(v, FakeAI([f], claims=[claim], links=[]))) == ["Unknown"]


def test_other_statements_with_not_in_them_can_still_be_proven_wrong(vault):
    never_left = {"segment_id": "E3.3", "speaker": "guard", "text": "never left", "quote": GUARD_WORD}
    assert _status_with(vault, _link("contradicts", "E4", CCTV), _link("contradicts", "E5", CALL), claim=never_left) == "contradicted"


@pytest.mark.parametrize("reason", ["The owner locked it earlier, but this does not confirm the time or manner of entry.",
                                    "Consistent with a key being used, but it does not directly confirm who had it."])
def test_support_that_admits_it_confirms_nothing_is_not_support(vault, reason):
    against = [_link("contradicts", "E4", CCTV), _link("contradicts", "E5", CALL)]
    weak = {**_link("supports", "E2", KEY), "reason": reason}
    assert _status_with(vault, *against, weak) == "contradicted"
    assert _status_with(vault, *against, _link("supports", "E2", KEY)) == "disputed"
    # The same words in a link against a claim are left alone.
    assert _status_with(vault, against[0], {**against[1], "reason": reason}) == "contradicted"


def test_the_same_explanation_is_not_shown_twice(vault):
    rivals = [{"explanation": x, "would_settle": "", "ratings": []} for x in ("An outsider took it.", "An outsider  took it", "Someone with a key")]
    assert [x["explanation"] for x in engine.run(vault, FakeAI(rivals=rivals))["rivals"]] == ["An outsider took it.", "Someone with a key"]


def test_what_a_recording_cannot_show_counts_for_neither_side(vault):
    plate = "The number plate cannot be read"
    assert _status_with(vault, _link("contradicts", "E4", plate), _link("contradicts", "E3", GUARD_WORD)) == "disputed"
    assert _status_with(vault, _link("supports", "E4", plate)) == "no evidence"
    seen = "The same person leaves on a scooter with a full bag. The number plate cannot be read"  # the first half does show something
    assert _status_with(vault, _link("supports", "E4", seen)) == "supported"


def test_a_link_that_says_it_establishes_nothing_is_not_counted(vault):
    empty = {**_link("contradicts", "E4", CCTV), "reason": "There was no call at 9 AM, but this does not establish a later call either."}
    assert _status_with(vault, empty, _link("contradicts", "E3", GUARD_WORD)) == "disputed"


def test_an_open_question_that_hides_a_clash_with_a_record_is_written_as_a_clash(vault):
    empty = "The guard's chair outside the shop is empty"
    claim = {"segment_id": "E3.3", "speaker": "guard", "text": "Never left", "quote": GUARD_WORD}
    ask = lambda *quotes: finding("It is unclear whether the guard stayed.", "open question", list(quotes), [])
    run = lambda f, link: engine.run(vault, FakeAI([f], claims=[claim], links=[link]))["findings"]
    found = run(ask(q("E3", GUARD_WORD), q("E4", empty)), _link("contradicts", "E4", empty))
    assert [f["kind"] for f in found] == ["dispute"] and found[0]["text"].startswith("These do not fit together") and found[0]["label"] == "Confirmed"
    # It stays a question when only another person says otherwise, or when the record is not quoted.
    assert run(ask(q("E3", GUARD_WORD), q("E2", KEY)), _link("contradicts", "E2", KEY))[0]["kind"] == "open question"
    assert run(ask(q("E3", GUARD_WORD)), _link("contradicts", "E4", empty))[0]["kind"] == "open question"


@pytest.mark.parametrize("said, record, status", [
    ("I was on duty from 10 PM to 6 AM.", "The guard's chair is empty at 22:41.", "no evidence"),
    ("I was on duty from 10 PM to 6 AM and never left.", "The guard's chair is empty at 22:41.", "contradicted"),
    ("I was on duty from 10 PM to 6 AM.", "Duty roster: the guard was absent that night.", "contradicted"),
])
def test_a_short_break_does_not_make_a_shift_untrue(tmp_path, said, record, status):
    v = Vault(tmp_path / "ev", Audit(tmp_path / "log.jsonl"))
    for name, kind, text in (("a.txt", "statement", said), ("b.txt", "video", record), ("c.txt", "document", record)):
        v.add(name, kind, text, "", True)
    claim = {"segment_id": "E1.1", "speaker": "guard", "text": "on duty the whole time", "quote": said}
    assert _status_with(v, _link("contradicts", "E2", record), _link("contradicts", "E3", record), claim=claim) == status
    f = finding("The guard was not on duty.", "contradiction", [q("E2", record), q("E3", record)], [q("E1", said)])
    result = engine.run(v, FakeAI([f], claims=[claim], links=[]))
    assert (labels(result)[-1] == "Unknown") == (status == "no evidence")


def test_internal_numbers_are_not_shown_to_the_reader(vault):
    f = finding("The guard (E3.4, E3.5) and the FIR (E1) disagree with the recording [E4.2].", "dispute", [q("E4", CCTV), q("E5", CALL)], [])
    assert "The guard and the FIR disagree with the recording." in [x["text"] for x in engine.run(vault, FakeAI([f]))["findings"]]
