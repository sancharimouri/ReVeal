"""What to check next: a playbook for the crime plus a pack for the district.

This is a separate path. Findings never see it, so a district can suggest a step but can never change a conclusion.
"""
import json
import re
from datetime import date
from pathlib import Path

KNOWLEDGE = Path(__file__).parent.parent / "knowledge"
URGENCY = ["now", "today", "this week"]
# Steps point to places and records, never to groups of people. A person still reviews every pack before it is added.
_PEOPLE = re.compile(r"\b(caste|religio\w*|communit\w+|communal|trib(e|es|al|als)|hindus?|muslims?|christians?|sikhs?|dalits?|adivasis?"
                     r"|migrants?|refugees?|rohingyas?|bangladeshis?|nepalis?|immigrants?|slum[- ]dwellers?)\b", re.I)


class PackRefused(Exception):
    pass


def _past_date(text) -> bool:
    try:
        return date.fromisoformat(text) <= date.today()
    except (TypeError, ValueError):
        return False


def _load(folder: str, name: str, today: date) -> list[dict]:
    if name not in _names(folder):
        raise PackRefused(f"there is no {folder[:-1]} called {name!r}")
    pack = json.loads((KNOWLEDGE / folder / f"{name}.json").read_text("utf-8"))
    try:
        fresh = date.fromisoformat(pack["review_by"]) >= today
    except (KeyError, ValueError):
        fresh = False
    if not fresh:
        raise PackRefused(f"{name}: past its review date, or has none")
    if not pack.get("steps"):
        raise PackRefused(f"{name}: no steps")
    for n, s in enumerate(pack["steps"], 1):
        source = s.get("source") or {}
        if not (source.get("title") and str(source.get("link", "")).startswith("https://") and _past_date(source.get("date"))):
            raise PackRefused(f"{name}, step {n}: needs a source with a title, a link and a date")
        if not s.get("text") or not s.get("why"):
            raise PackRefused(f"{name}, step {n}: does not say what to do and why")
        if s.get("urgency") not in URGENCY:
            raise PackRefused(f"{name}, step {n}: urgency must be one of {', '.join(URGENCY)}")
        if _PEOPLE.search(s["text"] + " " + s["why"]):
            raise PackRefused(f"{name}, step {n}: points to a group of people, not to a place or a record")
    return [{**s, "from": folder[:-1]} for s in pack["steps"]]


def _names(folder: str) -> list[str]:
    return sorted(p.stem for p in (KNOWLEDGE / folder).glob("*.json"))


def districts() -> list[str]:
    return _names("districts")


def note(playbook: str) -> str:
    return json.loads((KNOWLEDGE / "playbooks" / f"{playbook}.json").read_text("utf-8")).get("note", "")


def steps(playbook: str, district: str, today: date | None = None) -> list[dict]:
    today = today or date.today()
    found = _load("playbooks", playbook, today) + _load("districts", district, today)
    return sorted(found, key=lambda s: URGENCY.index(s["urgency"]))
