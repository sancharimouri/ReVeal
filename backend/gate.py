"""The exact-quote gate. Plain code, no AI.

Does every quote really exist, and do the finding's own times, amounts, phone numbers and
number plates appear in the evidence it quotes?
"""
import re
from dataclasses import dataclass
from functools import lru_cache

from lodge_verbatim import QuoteSearcher

from .evidence import Segment

_CLOCK = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2})(?::\d{2})?(?![\d:])\s*(am|pm|a\.m\.?|p\.m\.?)?", re.I)
_DOTTED = re.compile(r"(?<![\d:.])(\d{1,2})\.(\d{2})\s*(am|pm|a\.m\.?|p\.m\.?|hrs|hours)\b", re.I)
_HOUR = re.compile(r"(?<![\d:.])(\d{1,2})\s*(am|pm|a\.m\.?|p\.m\.?)(?!\w)", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?([6-9]\d{4})[ -]?(\d{5})(?!\d)")
_MONEY = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*)", re.I)
_STATES = ("AN|AP|AR|AS|BH|BR|CG|CH|DD|DL|DN|GA|GJ|HP|HR|JH|JK|KA|KL|LA|LD|MH|ML|MN|MP|MZ|NL|OD|PB|PY|RJ|SK|"
           "TN|TR|TS|TG|UK|UP|WB")
_PLATE = re.compile(rf"\b({_STATES})[ -]?(\d{{1,2}})[ -]?([A-Z]{{0,3}})[ -]?([A-Z]{{0,3}})[ -]?(\d{{4}})\b", re.I)

SHORTEST = 8  # characters: "the" is in every document and proves nothing


@dataclass
class Hit:
    evidence_id: str
    segment_id: str
    where: str
    start: float | None
    begin: int  # position inside the segment, for highlighting
    end: int
    quote: str


@lru_cache(maxsize=2048)
def _searcher(text: str) -> QuoteSearcher:
    return QuoteSearcher(text)


def locate(quote: str, segments: list[Segment], evidence_id: str | None = None) -> Hit | None:
    """Where this quote appears word for word, or None."""
    quote = (quote or "").strip().strip("\"“”").strip()
    if len(quote) < SHORTEST:
        return None
    for s in segments:
        if evidence_id in (None, s.evidence_id, s.id) and (m := _searcher(s.text).find(quote)):
            return Hit(s.evidence_id, s.id, s.where, s.start, m.start, m.end, s.text[m.start:m.end])
    return None


def _time(hour: str, minute: str, suffix: str) -> str | None:
    h, m, suffix = int(hour), int(minute), suffix.lower()[:1]
    if h > 23 or m > 59:
        return None
    if suffix in ("a", "p") and h <= 12:
        h = h % 12 + (12 if suffix == "p" else 0)
    return f"time {h:02d}:{m:02d}"


def details(text: str) -> set[str]:
    """Checkable facts in one common form, so 9:40 PM and 21:40 count as equal."""
    found = {_time(*m) for m in _CLOCK.findall(text) + _DOTTED.findall(text)}
    found |= {_time(h, "00", s) for h, s in _HOUR.findall(text) if 1 <= int(h) <= 12}
    found |= {"plate " + "".join(m).upper() for m in _PLATE.findall(text)}
    found |= {"phone " + "".join(m) for m in _PHONE.findall(text)}
    found |= {"money " + m.replace(",", "") for m in _MONEY.findall(text)}
    return found - {None}


def clock_times(segments: list[Segment]) -> dict[str, set[str]]:
    """The clock times that apply to each segment. In a recording, a line keeps the last clock time above it."""
    out: dict[str, set[str]] = {}
    last: dict[str, set[str]] = {}
    for s in segments:
        times = {d for d in details(s.text) if d.startswith("time")}
        if s.start is not None:
            times = last[s.evidence_id] = times or last.get(s.evidence_id, set())
        out[s.id] = times
    return out


def check(claim: str, quotes: list[dict], segments: list[Segment]) -> dict:
    """quotes: [{'evidence_id', 'quote'}]. Always reports how many things were checked."""
    hits, problems = [], []
    for q in quotes:
        if hit := locate(q["quote"], segments, q.get("evidence_id")):
            hits.append(hit)
        else:
            problems.append(f"quote not found in {q.get('evidence_id') or 'the evidence'}: {q['quote']}")
    # The whole cited segment counts, because a clock reading may sit just outside the quoted words.
    cited = {h.segment_id for h in hits}
    times = clock_times(segments)
    known = set().union(*(details(s.text) | times[s.id] for s in segments if s.id in cited))
    wanted = details(claim)
    problems += [f"{d.split(' ', 1)[1]} is not in the quoted evidence" for d in sorted(wanted - known)]
    if not quotes:
        problems.append("nothing was quoted")
    return {"ok": bool(hits) and not problems, "checked": len(quotes) + (len(wanted) if quotes else 0),
            "problems": problems, "hits": hits}
