import json
from datetime import date

import pytest

from backend import engine, guidance
from backend.guidance import PackRefused, districts, steps

TODAY = date(2026, 12, 31)


@pytest.fixture
def knowledge(tmp_path, monkeypatch):
    """A copy of one small pack that a test can break."""
    good = {"name": "X", "review_by": "2027-06-30", "steps": [
        {"text": "Check the depot.", "why": "Seen before.", "urgency": "today",
         "source": {"title": "Paper", "link": "https://example.org/a", "date": "2026-01-02"}}]}
    monkeypatch.setattr(guidance, "KNOWLEDGE", tmp_path)

    def write(change=lambda pack: None):
        for folder, name in (("playbooks", "theft"), ("districts", "x")):
            pack = json.loads(json.dumps(good))
            if folder == "districts":
                change(pack)
            (tmp_path / folder).mkdir(exist_ok=True)
            (tmp_path / folder / f"{name}.json").write_text(json.dumps(pack))
    return write


def test_switching_district_changes_only_the_district_steps():
    delhi, malda = steps("theft", "delhi", TODAY), steps("theft", "malda", TODAY)
    common = [s for s in delhi if s["from"] == "playbook"]
    assert common and common == [s for s in malda if s["from"] == "playbook"]
    a, b = ({s["text"] for s in x if s["from"] == "district"} for x in (delhi, malda))
    assert len(a) >= 3 and len(b) >= 3 and not a & b


def test_every_shipped_step_says_why_and_names_a_dated_source():
    assert districts() == ["delhi", "malda"]
    for d in districts():
        found = steps("theft", d, TODAY)
        assert len(found) >= 8
        for s in found:
            assert s["why"] and s["source"]["title"] and s["source"]["link"].startswith("https://")
            assert date.fromisoformat(s["source"]["date"]) <= TODAY


def test_urgent_steps_come_first():
    order = [guidance.URGENCY.index(s["urgency"]) for s in steps("theft", "delhi", TODAY)]
    assert order == sorted(order)


def test_a_sound_pack_is_accepted(knowledge):
    knowledge()
    assert len(steps("theft", "x", TODAY)) == 2


@pytest.mark.parametrize("change, why", [
    (lambda p: p["steps"][0].pop("source"), "source"),
    (lambda p: p["steps"][0]["source"].pop("date"), "source"),
    (lambda p: p["steps"][0]["source"].update(date="last year"), "source"),
    (lambda p: p["steps"][0]["source"].update(link="javascript:alert(1)"), "source"),
    (lambda p: p["steps"][0].update(why=""), "why"),
    (lambda p: p["steps"][0].update(urgency="whenever"), "urgency"),
    (lambda p: p.update(review_by="2026-12-30"), "review"),
    (lambda p: p.pop("review_by"), "review"),
    (lambda p: p.update(steps=[]), "no steps"),
    (lambda p: p["steps"][0].update(text="Question the tribal families nearby."), "people"),
    (lambda p: p["steps"][0].update(why="This community is known for it."), "people"),
])
def test_an_unsound_pack_is_refused(knowledge, change, why):
    knowledge(change)
    with pytest.raises(PackRefused, match=why):
        steps("theft", "x", TODAY)


@pytest.mark.parametrize("name", ["../../secret", "mumbai", "", "/etc/passwd"])
def test_unknown_district_is_refused(name):
    with pytest.raises(PackRefused):
        steps("theft", name, TODAY)


def test_findings_cannot_see_the_district():
    code = (guidance.Path(engine.__file__)).read_text().lower()
    prompts = "".join(p.read_text().lower() for p in (guidance.Path(engine.__file__).parent / "prompts").glob("*.md"))
    assert "guidance" not in code and "district" not in code + prompts
    assert "engine" not in guidance.Path(guidance.__file__).read_text()
