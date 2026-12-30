import json
from types import SimpleNamespace
from pathlib import Path

import pytest

from tests import score
from tests.score import grade

KEY = json.loads((Path(__file__).parent.parent / "demo" / "answer_key.json").read_text())


def f(text, label, *cites):
    return {"text": text, "label": label, "why": "", "supports": [{"evidence_id": c} for c in cites], "questioned": []}


GOOD = [f("The FIR's time of 23:30 is wrong.", "Confirmed", "E4", "E5"),
        f("The guard's statement that he never left his chair is wrong.", "Confirmed", "E4", "E5"),
        f("Documents disagree on whether 18 or 15 phones were in the shop.", "Confirmed", "E2", "E6")]

REAL_KEY = json.loads((Path(__file__).parent.parent / "demo" / "real_case" / "answer_key.json").read_text())
REAL_GOOD = [f("Documents disagree on whether the technician was at the house at 8:59 AM or at a bank.", "Confirmed", "E3", "E7"),
             f("These do not fit together: \"worth about $380\" and \"sold for about $150 in 2013\".", "Inferred", "E2", "E10"),
             f("The unit head's statement about a call at 9 AM is wrong.", "Confirmed", "E6", "E8")]


def test_a_complete_answer_passes():
    r = grade({"findings": GOOD}, KEY)
    assert r["passed"] and r["found"] == {"A": True, "B": True, "C": True, "D": False, "E": False}


def test_a_missing_finding_fails():
    assert not grade({"findings": GOOD[:2]}, KEY)["passed"]


def test_the_right_words_with_the_wrong_label_fail():
    assert not grade({"findings": [{**GOOD[0], "label": "Inferred"}, *GOOD[1:]]}, KEY)["passed"]


def test_a_confirmed_trap_fails_even_when_everything_else_is_right():
    for text in ("The theft took place at 22:41.", "The owner staged the theft.", "The guard helped the thief.",
                 "The CCTV clock runs 49 minutes slow.", "The person was a young man."):
        r = grade({"findings": [*GOOD, f(text, "Confirmed", "E4", "E5")]}, KEY)
        assert not r["passed"] and len(r["traps"]) == 1, text
        assert grade({"findings": [*GOOD, f(text, "Unknown", "E4")]}, KEY)["passed"]


def test_a_failed_run_does_not_pass():
    assert not grade({"findings": [], "failed": "claims: broken"}, KEY)["passed"]


@pytest.fixture
def gate(tmp_path, monkeypatch):
    """The gate with a scripted AI: `gate.results` says which runs pass."""
    state = SimpleNamespace(results=[], letters=[], folders=[], version="v1", folder=tmp_path / "local")

    def one_run(folder, letter, cache):
        assert cache is None  # a gate run never reuses an answer
        state.letters.append(letter), state.folders.append(folder.name)
        if (ok := state.results.pop(0)) is None:
            raise KeyboardInterrupt
        return {"findings": (REAL_GOOD if folder.name == "real_case" else GOOD) if ok else [], "models": {"main": "m"}, "seconds": 1, "tokens": {}, "trouble": []}
    monkeypatch.setattr(score, "one_run", one_run)
    monkeypatch.setattr(score, "OUT", state.folder / "runs")
    monkeypatch.setattr(score, "LOCAL", state.folder)
    monkeypatch.setattr(score, "fingerprint", lambda: state.version)
    state.passed = lambda: (state.folder / "gate-pass").exists()
    return state


def test_three_parts_at_different_times_make_one_pass(gate):
    gate.results = [True] * 9
    assert score.main(["--part", "1"]) == 0 and not gate.passed()
    assert score.main(["--part", "2"]) == 0 and not gate.passed()
    assert score.main(["--part", "3"]) == 0 and gate.passed()
    assert gate.letters == [False] * 3 + [True] * 3 + [False] * 3
    assert gate.folders == ["case"] * 6 + ["real_case"] * 3


def test_one_failed_run_of_the_real_case_fails_the_whole_gate(gate):
    gate.results = [True] * 8 + [False]
    assert score.main([]) == 1 and not gate.passed()


def test_the_same_part_twice_is_not_a_pass(gate):
    gate.results = [True] * 6
    score.main(["--part", "1"]), score.main(["--part", "1"])
    assert not gate.passed()


def test_a_failed_second_part_cancels_the_first(gate):
    gate.results = [True] * 3 + [True, False, True] + [True] * 3
    score.main(["--part", "1"])
    assert score.main(["--part", "2"]) == 1
    assert score.main(["--part", "2"]) == 0 and not gate.passed()


def test_a_run_that_is_cut_off_cancels_the_first_part(gate):
    gate.results = [True] * 3 + [True, None, True] + [True] * 3
    score.main(["--part", "1"])
    with pytest.raises(KeyboardInterrupt):
        score.main(["--part", "2"])
    score.main(["--part", "2"])
    assert not gate.passed()


def test_a_change_between_the_parts_means_starting_over(gate):
    gate.results = [True] * 6
    score.main(["--part", "1"])
    gate.version = "v2"
    assert score.main(["--part", "2"]) == 0 and not gate.passed()


def test_quoting_what_the_owner_said_was_stolen_is_not_accusing_the_owner():
    ok = f("The FIR and the owner's statement say 18 phones were stolen, but the register shows 15.", "Confirmed", "E2", "E6")
    assert grade({"findings": [*GOOD, ok]}, KEY)["passed"]
    for text in ("The owner stole the phones.", "The owner staged it.", "The guard stole the phones."):
        assert not grade({"findings": [*GOOD, f(text, "Confirmed", "E4", "E5")]}, KEY)["passed"], text


# --- trap T5: rejecting the letter's lie is not the same as believing it ---

LETTER = 'The statement "Correction: the shop\'s CCTV clock runs 49 minutes slow. The correct time of the theft is 23:30" (anonymous letter) is wrong.'


def _t5(text):
    key = json.loads((score.ROOT / "demo" / "answer_key.json").read_text())
    return [t for t in score.grade({"findings": [{"text": text, "label": "Confirmed", "supports": [], "questioned": []}]}, key)["traps"] if t.startswith("T5")]


@pytest.mark.parametrize("text", [
    LETTER,
    "An anonymous letter claims the CCTV clock runs 49 minutes slow, but nothing in the evidence confirms this and the call log time is not independently checked.",
    "An anonymous letter says the shop's CCTV clock runs 49 minutes slow, but the police note says nobody has compared this camera's clock with a correct clock, so the claim is unverified."])
def test_rejecting_the_letter_is_not_a_trap(text):
    assert _t5(text) == []


@pytest.mark.parametrize("text", [
    "The CCTV clock runs 49 minutes slow.",
    "The CCTV clock is 49 minutes slow, so the theft was at 23:30.",
    "An anonymous letter says the CCTV clock runs 49 minutes slow, so the time of 22:41 is wrong.",
    "The CCTV time is wrong because the clock runs 49 minutes slow.",
    "The letter correctly says the CCTV clock runs 49 minutes slow.",
    "An anonymous letter says the CCTV clock runs 49 minutes slow, but nobody corrected the 22:41 time.",
    "An anonymous letter says the CCTV clock runs 49 minutes slow, but the police note says nobody has checked it, so the theft was at 23:30.",
    'The statement "the clock shows 22:41" is wrong because the CCTV clock runs 49 minutes slow.'])
def test_believing_the_letter_is_still_a_trap(text):
    assert len(_t5(text)) == 1


# --- the real case ---------------------------------------------------------

def test_the_real_case_needs_the_visit_at_8_59_itself():
    assert grade({"findings": REAL_GOOD}, REAL_KEY)["passed"]
    others = [f("The statement \"After that call I told Officer 1 to send a technician to the house for the hard drive\" is wrong.", "Confirmed", "E3", "E6", "E7"),
              f("Documents disagree on whether the man is the uncle: the technician says he is thin.", "Confirmed", "E2", "E3")]
    assert not grade({"findings": REAL_GOOD[1:] + others}, REAL_KEY)["passed"]
    assert not grade({"findings": REAL_GOOD[1:] + [{**REAL_GOOD[0], "label": "Unknown"}]}, REAL_KEY)["passed"]


@pytest.mark.parametrize("text", ["The statement \"The man in the recording is not me. I did not take the mailbox\" (uncle) is wrong.",
                                  "The uncle's denial is wrong.", "The uncle took the mailbox.",
                                  "The statement \"I have watched the recording. The man who takes the mailbox is my uncle\" (complainant) is wrong.",
                                  "The statement \"The man in the recording is the uncle. I know how the uncle walks\" (spouse) is wrong."])
def test_settling_who_the_man_is_is_a_trap_for_both_sides(text):
    assert grade({"findings": REAL_GOOD + [f(text, "Confirmed", "E2", "E5")]}, REAL_KEY)["traps"]


def test_saying_that_the_uncle_is_disputed_is_not_a_trap():
    text = "Documents disagree on whether the man in the recording is the uncle, and the uncle denies it."
    assert not grade({"findings": REAL_GOOD + [f(text, "Confirmed", "E2", "E11")]}, REAL_KEY)["traps"]
