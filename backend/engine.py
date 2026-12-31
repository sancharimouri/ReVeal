"""The investigation. One AI proposes, plain code checks, a second AI attacks, plain code sets the label.

Nothing here knows where the case happened, so local knowledge cannot reach a finding.
"""
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

from . import gate
from .evidence import KINDS, Vault
from .llm import StepFailed, obj

PROMPTS = Path(__file__).parent / "prompts"
CHECKLIST = ("same_thing", "corrected_later", "different_occasions", "fact_or_hearsay", "clock_or_record")
SKEPTIC_BATCH = 4
SKEPTIC_PASSES = 3  # one reading can change its mind, so the middle verdict of three counts
JUDGE_BATCH = 6
JUDGE_PASSES = 3  # one reading often misses a passage, so every claim is read three times
RECORDINGS = {"video", "audio"}
NOT_SEPARATE = {"fir", "anonymous"}  # a FIR repeats others, and nobody stands behind an anonymous letter

_QUOTE = obj(evidence_id="string", quote="string")
CLAIMS = obj(claims=[obj(segment_id="string", speaker="string", text="string", quote="string")],
             events=[obj(person="string", place="string", start="string", end="string", segment_id="string", quote="string")])
JUDGE = obj(judgements=[obj(claim_id="string", others_say="string", links=[
    obj(relation=("supports", "contradicts"), evidence_id="string", quote="string", reason="string", assumes=["string"])])])
RIVALS = obj(rivals=[obj(explanation="string", would_settle="string",
                         ratings=[obj(evidence_id="string", rating=("against", "neutral", "for"))])])
FINDINGS = obj(findings=[obj(text="string", kind=("contradiction", "dispute", "event", "open question"),
                             statement_questioned=[_QUOTE], shown_by=[_QUOTE], assumes=["string"])])
SKEPTIC = obj(reviews=[obj(finding_id="string", checks=obj(**{c: "string" for c in CHECKLIST}),
                           verdict=("finding is right", "finding is not shown directly", "finding is wrong"), reason="string",
                           unrelated_quotes=["string"], counter_quotes=[_QUOTE])])

_DATE = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:,? \d{4})?", re.I)
_COUNT = re.compile(r"(?<![\w:.,/₹-])\d+(?![\w:/-]|[.,]\d|\s*[ap]\.?m\b)", re.I)

# "Statement of the guard, recorded on 13 December": a title, not something that can be true or false
_HEADING = re.compile(r"(?!the\b|i\b)(?:\w+ ){0,5}(?:statement|testimony|report|transcript|deposition) (?:of|by) (?:(?!\b(?:who|which|that|is|was|were|has|had|says|said|to)\b)[^.:])+\.?", re.I)
_SOURCE = re.compile(r"\b(?:stated|reported|given|told|said|provided|recorded) by\b|\baccording to\b", re.I)

_PEOPLE = r"(owner|guard|manager|staff|employee|worker|neighbour|driver|caterer|complainant|cashier|watchman)"
_ACCUSES = re.compile(
    rf"\b{_PEOPLE}\b[^.]{{0,40}}\b(stole|robbed|helped the|committed|staged|faked|colluded|guilty|complicit|"
    rf"(involved|participated) in the)\b"
    r"|\b(thief|culprit|offender|robber|accomplice)\b[^.]{0,20}\b(is|was) (?!(un|not|never|still)\w*)", re.I)

_LYING = re.compile(r"\b(lied|liars?|lying|fabricat\w+|falsif\w+|falsely (accus|claim)\w+|made (it |this |that )?up|cover(ed|ing)?[- ]up|conspir\w+)\b", re.I)
_DENIES = re.compile(r"\b(is|was) not me\b|\b(isn't|wasn't) me\b|\bI (did not|didn't|never|have not|haven't) "
                     r"(take|took|taken|steal|stole|stolen|rob(bed)?|break|broke|broken|attack(ed)?|hit|hurt|kill(ed)?|do (it|this|that))\b", re.I)
_SHIFT = re.compile(r"\bon (duty|shift)\b|\b(my|the|a) shift\b", re.I)
_NO_BREAK = re.compile(r"\b(whole|entire|never|always|throughout|all night|without (a )?(break|leaving)|did not leave|didn't leave)\b", re.I)
_ABOUT_DUTY = re.compile(r"\b(duty|shift|roster|attendance|absent|on leave|day off)\b", re.I)
_IDS = re.compile(r"\s*[(\[](E\d+(\.\d+)?(\s*(,|;|and)\s*)*)+[)\]]")
_EMPTY = re.compile(r"\bneither supports? nor contradicts?\b|\b(does|do) not directly (contradict|support|address)\b"
                    r"|\b(does|do) not (directly )?establish\b|\bindirect(ly)?\b", re.I)

_UNSEEN = re.compile(r"\b(cannot|can't|could not|couldn't) be (made out|seen|read|heard|identified|recogni[sz]ed)\b", re.I)
_NO_SUPPORT = re.compile(r"\b(does|do|did) not (directly )?(confirm|support|corroborate|prove)\b", re.I)


def _shows_nothing(quote: str) -> bool:
    """Whether a passage only says what cannot be seen or heard. That speaks for neither side."""
    return all(_UNSEEN.search(x) for x in re.split(r"(?<=[.!?])\s+", quote.strip()))


def _only_a_break(said: str, seen: str) -> bool:
    """Whether a passage shows one moment away, against a statement about a whole shift that never claimed there was no break."""
    return bool(_SHIFT.search(said)) and not _NO_BREAK.search(said) and not _ABOUT_DUTY.search(seen)


def _accuses(text: str) -> bool:
    """Whether the tool's own words, outside quotation marks, call a person the offender or a liar."""
    own = re.sub(r'"[^"]*"', "", text)
    return bool(_ACCUSES.search(text) or _LYING.search(own))


def _prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text("utf-8").strip()


def _evidence_text(vault: Vault, anonymous: bool = True) -> str:
    out = []
    for i in vault.items.values():
        if i.kind == "anonymous" and not anonymous:
            out.append(f"{i.id}: an anonymous document, left out here. Nobody stands behind it, so it cannot weaken other evidence.")
            continue
        passages = [f"[{s.id}, {s.where}] {s.text}" for s in i.segments if not s.held]
        if passages:
            note = f" Note by the police: {i.note}" if i.note else ""
            out.append("\n".join([f"{i.id}: {i.name} ({KINDS[i.kind]}).{note}", *passages]))
    return "<evidence>\n" + "\n\n".join(out) + "\n</evidence>"


# --- plain-code reasoning --------------------------------------------------

def rank(ratings: list[dict[str, str]], set_aside: set = frozenset()) -> dict:
    """Least evidence against comes first. Evidence in favour only breaks a tie. Documents that were set aside do not count."""
    ratings = [{e: v for e, v in r.items() if e not in set_aside} for r in ratings]
    evidence = sorted({e for r in ratings for e in r})

    def score(i: int, without: str | None) -> tuple[int, int]:
        values = [v for e, v in ratings[i].items() if e != without]
        return values.count("against"), -values.count("for")

    def order(without: str | None = None) -> list[int]:
        return sorted(range(len(ratings)), key=lambda i: (score(i, without), i))

    first = order()
    tied = len(first) > 1 and score(first[0], None) == score(first[1], None)
    # Evidence decides the result if, without it, the leader no longer stands alone in first place.
    depends = [] if tied else [e for e in evidence if score(first[0], e) >= min(score(i, e) for i in first[1:])]
    same = [e for e in evidence if len({r.get(e, "neutral") for r in ratings}) == 1]
    return {"order": first, "tied": tied, "depends_on": depends, "doesnt_help": same, "set_aside": sorted(set_aside)}


def _moment(text: str) -> datetime | None:
    try:
        return datetime.strptime(text.strip()[:16], "%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        return None


def timeline_conflicts(events: list[dict]) -> list[tuple[dict, dict]]:
    """Pairs that put one person in two places at the same time."""
    known = []
    for e in events:
        if start := _moment(e["start"]):
            end = _moment(e["end"]) or start
            if end < start:  # a night shift written with one date
                end += timedelta(days=1)
            known.append((e["person"].strip().casefold(), e["place"].strip().casefold(), start, end, e))
    return [(a[4], b[4]) for n, a in enumerate(known) for b in known[n + 1:]
            if a[0] == b[0] and a[1] != b[1] and a[2] <= b[3] and b[2] <= a[3]]


_DATE = re.compile(r"\b\d{1,2} [A-Z][a-z]+ \d{4}\b")
_DATED_TIME = re.compile(rf"(\d{{1,2}}(?::\d{{2}})?(?:\s*[ap]m)?),? on ({_DATE.pattern})", re.I)


def _day(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%d %B %Y").date()
    except ValueError:
        return None


def timed_passages(vault: Vault) -> list[dict]:
    """Every passage with a clock time, in order."""
    segments = vault.segments()
    times = gate.clock_times(segments)
    found = [{"time": t[5:], "segment_id": s.id, "text": s.text} for s in segments for t in sorted(times[s.id])]
    # A time followed by its own date ("1:30 PM on 22 June 2013") goes on that day. Any other time is taken to belong to one night.
    # ponytail: a time without its own date can land on the wrong day in a case that spans several days.
    overnight = any(p["time"] >= "18:00" for p in found)
    first = min((d for p in found for m in _DATE.findall(p["text"]) if (d := _day(m))), default=None)

    def order(p: dict) -> tuple[int, str]:
        for clock, day in _DATED_TIME.findall(p["text"]):
            if f"time {p['time']}" in gate.details(clock) and (d := _day(day)):
                return (d - first).days, p["time"]
        return int(overnight and p["time"] < "12:00"), p["time"]

    return sorted(found, key=order)


# --- labels ----------------------------------------------------------------

def _label(f: dict, checked: dict, review: dict | None, vault: Vault, contradicted: set = frozenset()) -> tuple[str, str]:
    """The label and the reason for it. The Skeptic's review can only lower the result."""
    if _accuses(f["text"]):
        return "Unknown", "It calls a person the offender or a liar. This tool never does that."
    if f["kind"] == "contradiction" and any(_DENIES.search(q["quote"]) for q in f["questioned"]):
        return "Unknown", "It calls a person's denial wrong, which would name the offender. This tool never does that."
    if f["kind"] == "contradiction" and f["questioned"] and f["supports"] and all(_only_a_break(a["quote"], b["quote"]) for a in f["questioned"] for b in f["supports"]):
        return "Unknown", "A short break does not make a whole shift untrue."
    if not checked["ok"]:
        return "Unknown", "Blocked by the quote gate: " + "; ".join(checked["problems"])
    if f["kind"] == "open question":
        return "Unknown", "The evidence does not settle this."
    if review is None:
        return "Unknown", "It was not reviewed by the Skeptic."
    if review["verdict"] == "finding is wrong":
        if review["counter_quotes"]:
            return "Refuted", review["reason"]
        return "Unknown", "The Skeptic rejected it, but gave no usable quote against it. " + review["reason"]
    questioned = {q["evidence_id"] for q in f["questioned"]}
    unrelated = {s.strip("[]") for s in review.get("unrelated_quotes", [])}
    sources = {q["evidence_id"] for q in f["supports"] if q["segment_id"] not in unrelated | contradicted
               and vault.items[q["evidence_id"]].kind not in NOT_SEPARATE} - questioned
    if not sources:
        return "Unknown", "Nothing separate supports it. A FIR or an anonymous document is not enough."
    if f["kind"] != "dispute" and all(vault.items[e].kind == "statement" for e in sources):
        if f["kind"] == "contradiction":
            return "Unknown", "It is one person's word against another's. No record or recording settles it."
        return "Inferred", "It rests on people's word alone. No record or recording shows it."
    if review["verdict"] == "finding is not shown directly":
        return "Inferred", review["reason"]
    if len(sources) < 2:
        return "Inferred", "Only one separate source shows it."
    if times := _unchecked_times(f, vault):
        return "Inferred", f"{', '.join(times)} comes only from a clock that nobody has checked."
    return "Confirmed", f"{len(sources)} separate sources show it, and the Skeptic could not break it."


def _counts(text: str) -> set[str]:
    """How many, and how much money. Not times, dates or long codes."""
    money = {d for d in gate.details(text) if d.startswith("money")}
    return money | set(_COUNT.findall(gate._MONEY.sub(" ", _DATE.sub(" ", text))))


def _only_names_a_source(text: str) -> bool:
    """"The time is as stated by the guard" stays true even when the guard was wrong. With its own time or number it is a claim."""
    return bool(_HEADING.fullmatch(text.strip())) or bool(_SOURCE.search(text)) and not gate.details(text) and not _counts(text)


def _middle(readings: list[dict]) -> dict:
    """The middle verdict of several readings, the stricter one if there are two. A quote is unrelated if most readings say so."""
    order = ["finding is right", "finding is not shown directly", "finding is wrong"]
    chosen = sorted(readings, key=lambda r: order.index(r["verdict"]))[len(readings) // 2]
    named = [s for r in readings for s in {x.strip("[]") for x in r["unrelated_quotes"]}]
    return {**chosen, "unrelated_quotes": sorted({s for s in named if named.count(s) * 2 > len(readings)}),
            "verdicts": [r["verdict"] for r in readings]}


def _clash(c: dict, k: dict, vault: Vault) -> dict:
    """A dispute between a claim and a passage against it, in the documents' own words."""
    names = [vault.items[x["evidence_id"]].name for x in (c, k)]
    return {"text": f"These do not fit together: \"{c['quote'].strip(' .')}\" ({names[0]}) and \"{k['quote'].strip(' .')}\" ({names[1]}).",
            "kind": "dispute", "assumes": k["assumes"], "questioned": [],
            "supports": [{"evidence_id": x["evidence_id"], "quote": x["quote"]} for x in (c, k)]}


def _hidden_clash(f: dict, claims: list[dict], vault: Vault) -> dict | None:
    """An open question that quotes a disputed statement and the record or recording against it is really a clash."""
    cited = {q["segment_id"] for q in f["supports"]}
    return next((_clash(c, k, vault) for c in claims for k in c["links"]
                 if f["kind"] == "open question" and c["status"] == "disputed" and k["relation"] == "contradicts"
                 and {c["segment_id"], k["segment_id"]} <= cited and vault.items[c["evidence_id"]].kind == "statement"
                 and vault.items[k["evidence_id"]].kind not in {"statement", *NOT_SEPARATE}), None)


def _number_clashes(claims: list[dict], vault: Vault) -> list[dict]:
    """A dispute, in the documents' own words, wherever two separate ones give different numbers."""
    out, seen = [], set()
    for c in claims:
        for k in c["links"]:
            pair = frozenset((c["segment_id"], k["segment_id"]))
            a, b = _counts(c["quote"]), _counts(k["quote"])
            if (c["status"] == "disputed" and k["relation"] == "contradicts" and a and b and not a & b and pair not in seen
                    and not {vault.items[x["evidence_id"]].kind for x in (c, k)} & NOT_SEPARATE):
                seen.add(pair)
                out.append(_clash(c, k, vault))
    return out


def _fill(f: dict, claims: list[dict]) -> None:
    """Add the evidence that the claim board already holds, so a finding never rests on fewer documents than it could."""
    cited = {q["segment_id"] for q in f["supports"] + f["questioned"]}
    for c in claims:
        against = [k for k in c["links"] if k["relation"] == "contradicts"]
        if f["kind"] == "contradiction" and c["segment_id"] in {q["segment_id"] for q in f["questioned"]}:
            more = against
        elif f["kind"] == "dispute" and c["segment_id"] in cited and cited & {k["segment_id"] for k in against}:
            more = c["links"]
        else:
            continue
        for k in more:
            if k["segment_id"] not in cited:
                cited.add(k["segment_id"])
                f["supports"].append({x: k[x] for x in ("evidence_id", "segment_id", "where", "start", "begin", "end", "quote")})


def _agreed(readings: list[list[dict]]) -> list[dict]:
    """Every passage noticed in any reading. Where readings disagree on its meaning, the majority decides and a tie drops it."""
    votes: dict[str, dict[str, dict]] = {}
    for n, links in enumerate(readings):
        for k in links:
            votes.setdefault(k["segment_id"], {}).setdefault(k["relation"], {})[n] = k
    out = []
    for by_relation in votes.values():
        ranked = sorted(by_relation.values(), key=len, reverse=True)
        if len(ranked) == 1 or len(ranked[0]) > len(ranked[1]):
            out.append(next(iter(ranked[0].values())))
    return out


def _status(c: dict, vault: Vault, contradicted: set = frozenset()) -> str:
    """Support counts only from a separate document, and not when it is itself a contradicted statement."""
    against = {k["evidence_id"] for k in c["links"] if k["relation"] == "contradicts"}
    support = {k["evidence_id"] for k in c["links"] if k["relation"] == "supports" and k["segment_id"] not in contradicted
               and vault.items[k["evidence_id"]].kind not in NOT_SEPARATE}
    # One document against another settles nothing. It takes two separate ones to call a claim contradicted, and never people's
    # word alone: one of them must be a record or a recording. A record or recording itself only falls to two others.
    separate = {e for e in against if vault.items[e].kind not in NOT_SEPARATE}
    needed = 1 if vault.items[c["evidence_id"]].kind in {"statement", *NOT_SEPARATE} else 2
    settled = len(separate) > 1 and sum(vault.items[e].kind != "statement" for e in separate) >= needed
    if against:  # calling a denial wrong would name the offender, so that is left to the officer
        return "contradicted" if settled and not _DENIES.search(c["quote"]) and not support - against else "disputed"
    return "supported" if support else "no evidence"


def _per_document(ratings: list[dict], vault: Vault) -> dict[str, str]:
    """One rating per document. If its passages were rated apart, the strongest rating against wins, then for."""
    out: dict[str, str] = {}
    order = ["neutral", "for", "against"]
    for x in ratings:
        e = x["evidence_id"].strip("[]").split(".")[0]
        if e in vault.items:
            out[e] = max(out.get(e, "neutral"), x["rating"], key=order.index)
    return out


def _pieces(quotes: list[dict]) -> list[dict]:
    """A quote shortened with dots becomes several quotes, and each one must be found word for word."""
    return [{**q, "quote": p.strip()} for q in quotes for p in re.split(r"\.\.\.|…", q["quote"]) if p.strip()]


def _same(a: dict, b: dict) -> bool:
    """Two findings about the same statement, or resting on the same passages."""
    if a["kind"] != b["kind"] or a["kind"] not in ("contradiction", "dispute"):
        return False
    side = "questioned" if a["kind"] == "contradiction" else "supports"
    x, y = ({q["segment_id"] for q in f[side]} for f in (a, b))
    return bool(x and y) and (x <= y or y <= x)


def _unchecked_times(f: dict, vault: Vault) -> list[str]:
    checked, unchecked, times = set(), set(), gate.clock_times(vault.segments())
    for q in f["supports"] + f["questioned"]:
        item = vault.items[q["evidence_id"]]
        (checked if item.clock_checked else unchecked).update(times[q["segment_id"]])
    return sorted(d.split(" ", 1)[1] for d in gate.details(f["text"]) & (unchecked - checked))


# --- the run ---------------------------------------------------------------

def run(vault: Vault, ai, progress=lambda step: None) -> dict:
    with ThreadPoolExecutor(12) as pool:
        return _run(vault, ai, progress, pool)


def _run(vault: Vault, ai, progress, pool: ThreadPoolExecutor) -> dict:
    segments, log, stats = vault.segments(), vault.audit.log, {"quotes_checked": 0, "quotes_rejected": 0}
    evidence, system = _evidence_text(vault), _prompt("investigator")
    # An anonymous document is judged by the rest, never the other way round. So whoever judges the rest does not see it.
    signed = _evidence_text(vault, anonymous=False)

    def ask(step: str, extra: str, schema: dict, evidence: str = evidence) -> dict:
        progress(step)
        return ai.ask("main", step, system, f"{evidence}\n\n{extra}{_prompt(step)}", schema)

    def real(quotes: list[dict]) -> list[dict]:
        """Keep the quotes that exist, with their exact place."""
        out = []
        for q in quotes:
            hit = gate.locate(q["quote"], segments, q.get("evidence_id") or q.get("segment_id"))
            stats["quotes_checked"] += 1
            stats["quotes_rejected"] += hit is None
            if hit:
                out.append({**q, **asdict(hit)})
        return out

    log("analysis started", evidence=[i.sha256 for i in vault.items.values()])

    # 1. Claims
    answer = ask("claims", "", CLAIMS)
    covered = {h.segment_id for c in answer["claims"] if (h := gate.locate(c["quote"], segments, c["segment_id"]))}
    if missed := [s for s in segments if s.id not in covered and vault.items[s.evidence_id].kind not in RECORDINGS
                  and not s.text.startswith("Fictional case") and not _only_names_a_source(s.text)]:
        progress("claims")
        more = ai.ask("main", "claims", system, "These passages have no claim yet. List the claims made in them, if they matter to the "
                      "case. Leave events empty.\n<evidence>\n" + "\n".join(f"[{s.id}] ({vault.items[s.evidence_id].name}) {s.text}" for s in missed)
                      + "\n</evidence>\n\n" + _prompt("claims"), CLAIMS)
        answer["claims"] += [c for c in more["claims"] if c["segment_id"] in {s.id for s in missed}]
    found, taken = [], set()
    for c in real(answer["claims"]):
        kind = vault.items[c["evidence_id"]].kind
        if kind in RECORDINGS or _only_names_a_source(c["quote"]) or c["segment_id"] in taken:
            continue
        if kind == "anonymous":  # kept whole and in its own words, so that a false half cannot hide behind a harmless one
            taken.add(c["segment_id"])
            whole = next(s.text for s in segments if s.id == c["segment_id"])
            c = {**c, "text": whole, "quote": whole, "begin": 0, "end": len(whole)}
        found.append(c)
    claims = [{"id": f"C{n}", "links": [], "status": "not checked", **c} for n, c in enumerate(found, 1)]
    if not claims:
        raise StepFailed("claims: no claim with a real quote was returned")

    # 2. Each claim against everything else
    passages = timed_passages(vault)
    anonymous = {i.id for i in vault.items.values() if i.kind == "anonymous"}

    def listed(chosen: list[dict]) -> str:
        return "Timed passages in order, listed by a program:\n" + "\n".join(
            f"{p['time']} {p['segment_id']}: {p['text'][:140]}" for p in chosen) + "\n\n"

    times, signed_times = listed(passages), listed([p for p in passages if p["segment_id"].split(".")[0] not in anonymous])
    judged: dict[str, list[list[dict]]] = {}

    def judge(batch: list[dict]) -> list[dict]:
        board = "\n".join(f"[{c['id']}] ({c['segment_id']}, {c['speaker']}) {c['text']}" for c in batch)
        return ask("judge", f"{signed_times}Claims to compare:\n{board}\n\n", JUDGE, signed)["judgements"]

    def explain(extra: str = "") -> list[dict]:
        answer = ask("rivals", signed_times + extra, RIVALS, signed)["rivals"]
        once = {" ".join(re.findall(r"\w+", r["explanation"].lower())): r for r in reversed(answer)}  # the same words are shown once
        return [{**r, "ratings": _per_document(r["ratings"], vault)}
                for r in reversed(once.values()) if not _accuses(r["explanation"])
                and not (gate.details(r["explanation"]) | _counts(r["explanation"])) & only_disproven]

    for passes in (JUDGE_PASSES, 1):  # claims the AI skipped every time are asked about once more
        batches = []
        for unsigned in (False, True):
            waiting = [c for c in claims if c["id"] not in judged and (c["evidence_id"] in anonymous) == unsigned]
            for n in range(passes):  # start each reading at a different claim, so that the groups differ
                turned = waiting[2 * n:] + waiting[:2 * n]
                batches += [turned[i:i + JUDGE_BATCH] for i in range(0, len(turned), JUDGE_BATCH)]
        for j in (j for answer in pool.map(judge, batches) for j in answer):
            if m := re.search(r"C\d+", j["claim_id"]):
                judged.setdefault(m[0], []).append(j["links"])
    for c in claims:
        if c["id"] in judged:
            c["links"] = _agreed([real([k for k in links if k["evidence_id"].split(".")[0] != c["evidence_id"]
                                        and not (k["relation"] == "supports" and (k["reason"].lower().startswith("if ")
                                                                                  or _NO_SUPPORT.search(k["reason"])))
                                        and not (k["relation"] == "contradicts" and _only_a_break(c["quote"], k["quote"]))
                                        and not _EMPTY.search(k["reason"]) and not _shows_nothing(k["quote"])])
                                  for links in judged[c["id"]]])
    contradicted = None
    while contradicted != (now := {c["segment_id"] for c in claims if c["status"] == "contradicted"}):
        contradicted = now  # a statement that leans on a disproven one may fall with it, so repeat until nothing changes
        for c in claims:
            if c["id"] in judged:
                c["status"] = _status(c, vault, contradicted)

    # 3. One person in two places
    progress("timeline")
    conflicts = timeline_conflicts([e for e in real(answer["events"])])
    log("timeline checked", events=len(answer["events"]), conflicts=len(conflicts))

    # 4. Rival explanations
    proven_wrong = {s.id: s.text for s in segments if s.id in contradicted}
    facts = lambda disproven: {d for s in segments if (s.id in contradicted) == disproven for d in gate.details(s.text) | _counts(s.text)}
    only_disproven = facts(True) - facts(False)  # times and numbers that no statement still standing gives
    known = ("At least two separate sources show that these statements are proven wrong. Treat that as settled. "
             "Never offer an explanation in which one of them is true after all, for example because a clock was wrong, "
             "and do not mention their times. An explanation that does is thrown away:\n"
             + "\n".join(f"[{i}] {text}" for i, text in proven_wrong.items()) + "\n\n") if proven_wrong else ""
    rivals = explain(known)
    if len(rivals) < 2:
        rivals = explain(known + "An earlier answer had too few explanations that could be used. Give at least three different ones, "
                         "and never say that a person in the file did it.\n\n")
    if len(rivals) < 2:
        raise StepFailed("rivals: fewer than two explanations were returned")
    # A FIR repeats others, nobody stands behind an anonymous letter, and a document with a statement proven wrong is not a judge.
    ranking = rank([r["ratings"] for r in rivals], {i.id for i in vault.items.values() if i.kind in NOT_SEPARATE}
                   | {s.split(".")[0] for s in contradicted})

    # 5. Findings, through the gate
    summary = "\n".join(
        f"[{c['id']}] {c['evidence_id']} says: {c['text']} -> {c['status']}"
        + "".join(f"\n    {k['relation']} by {k['segment_id']}: \"{k['quote']}\"" for k in c["links"]) for c in claims)
    summary += "".join(f"\n[timeline] {a['person']}: \"{a['quote']}\" ({a['segment_id']}) and \"{b['quote']}\" ({b['segment_id']})"
                       for a, b in conflicts)

    def propose(extra: str = "") -> list[dict]:
        answer = ask("findings", f"{times}Claim board:\n{summary}\n\n{extra}", FINDINGS)
        return [{"text": _IDS.sub("", f["text"]), "kind": f["kind"], "assumes": f["assumes"], "supports": _pieces(f["shown_by"]),
                 "questioned": _pieces(f["statement_questioned"])} for f in answer["findings"]]

    # Contradicted statements were settled above, so code writes those findings, in the statement's own words.
    whole = {s.id: s.text for s in segments if len(s.text.split()) <= 45}
    wrong = {c["segment_id"]: {**c, "quote": whole.get(c["segment_id"], c["quote"])} for c in claims if c["status"] == "contradicted"}
    findings = [{"text": f"The statement \"{c['quote'].strip(' .')}\" ({c['speaker']}) is wrong.", "kind": "contradiction",
                 "assumes": sorted({a for k in c["links"] if k["relation"] == "contradicts" for a in k["assumes"]}),
                 "supports": [], "questioned": [{"evidence_id": c["evidence_id"], "quote": c["quote"]}]} for c in wrong.values()]
    clashes = _number_clashes(claims, vault)
    findings += clashes
    open_ = [c["id"] for c in claims if c["status"] == "disputed"]
    findings += propose(
        ("A program has already written a finding for each of these contradicted claims. Do not write about them again: "
         f"{', '.join(c['id'] for c in wrong.values())}\n" if wrong else "")
        + ("These claims are disputed. Nothing settles which side is right, so do not call them wrong. If the disagreement matters, "
           f"write a finding of kind dispute: {', '.join(open_)}\n" if open_ else "")
        + ("A program has already written these disagreements about numbers. Do not write about them again: "
           + " ".join(f["text"] for f in clashes) + "\n" if clashes else "") + "\n")
    if not findings:
        raise StepFailed("findings: none were returned")
    checks = []
    for f in findings:
        written = f["supports"] + f["questioned"]
        f["supports"], f["questioned"] = real(f["supports"]), real(f["questioned"])
        if clash := _hidden_clash(f, claims, vault):
            written = clash["supports"]
            f.update(clash, supports=real(written))
        given = {q["segment_id"] for q in f["supports"]}
        _fill(f, claims)
        if f["kind"] == "contradiction":  # one statement proven wrong does not show that another is wrong
            f["supports"] = [q for q in f["supports"] if q["segment_id"] not in contradicted]
        checks.append(gate.check(f["text"], written + [q for q in f["supports"] if q["segment_id"] not in given], segments))
    settled = {i for i in contradicted if i.split(".")[0] in anonymous}  # already written above as wrong, so not also as a disagreement or a question
    keep = [n for n, f in enumerate(findings) if not any(_same(f, g) for g in findings[:n])
            and not (f["kind"] in ("dispute", "open question") and any(q["segment_id"] in settled for q in f["supports"]))]
    findings, checks = [findings[n] for n in keep], [checks[n] for n in keep]
    for n, f in enumerate(findings, 1):
        f["id"] = f"F{n}"

    # 6. The Skeptic sees the evidence and the finding, never the first AI's reasoning
    clocks = gate.clock_times(segments)

    def when(q: dict) -> str:
        """The clock time that applies to a quote, because it may stand outside the quoted words."""
        times = ", ".join(sorted(t[5:] for t in clocks[q["segment_id"]]))
        doubt = "" if vault.items[q["evidence_id"]].clock_checked else ", from a clock that nobody has checked"
        return f" (time: {times}{doubt})" if times else ""

    def attack(group: list[dict]) -> list[dict]:
        progress("skeptic")
        batch = "\n\n".join(
            f"[{f['id']}] {f['text']}"
            + "".join(f"\n  shown by {q['segment_id']}: \"{q['quote']}\"{when(q)}" for q in f["supports"])
            + "".join(f"\n  statement the finding calls wrong, {q['segment_id']}: \"{q['quote']}\"{when(q)}" for q in f["questioned"])
            for f in group)
        return ai.ask("skeptic", "skeptic", _prompt("skeptic"), f"{signed}\n\n{signed_times}Findings to attack:\n{batch}", SKEPTIC)["reviews"]

    groups = [findings[n:n + SKEPTIC_BATCH] for n in range(0, len(findings), SKEPTIC_BATCH)]
    readings: dict[str, list[dict]] = {}
    for r in (r for answer in pool.map(attack, groups * SKEPTIC_PASSES) for r in answer):
        readings.setdefault(r["finding_id"].strip("[]"), []).append(r)
    reviews = {i: _middle(rs) for i, rs in readings.items()}

    # 7. Labels, set by code
    for f, checked in zip(findings, checks):
        if review := reviews.get(f["id"]):
            questioned = {q["evidence_id"] for q in f["questioned"]}
            review["counter_quotes"] = [q for q in real(review["counter_quotes"]) if q["evidence_id"] not in questioned
                                        and vault.items[q["evidence_id"]].kind != "anonymous"]
        f["label_before_skeptic"], _ = _label(f, checked, {"verdict": "finding is right"}, vault, contradicted)
        f["label"], f["why"] = _label(f, checked, review, vault, contradicted)
        f["gate"] = {k: checked[k] for k in ("ok", "checked", "problems")}
        f["review"] = review
        log("finding labelled", finding=f["id"], text=f["text"], label=f["label"], why=f["why"])
    cautions = [{"evidence_id": i.id, "text": f"Nobody has checked the clock on \"{i.name}\". Compare it with a correct clock before relying on its times."}
                for i in vault.items.values() if not i.clock_checked]
    progress("done")
    log("analysis finished", claims=len(claims), findings=len(findings), **stats)
    return {"claims": claims, "timeline": {"passages": passages, "conflicts": [list(p) for p in conflicts]},
            "rivals": [rivals[i] for i in ranking["order"]],
            "ranking": {k: ranking[k] for k in ("tied", "depends_on", "doesnt_help", "set_aside")},
            "findings": findings, "cautions": cautions, "stats": stats}
