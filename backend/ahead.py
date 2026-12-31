"""Looking ahead: what falls if a document is doubted, what is still missing, and what else could have happened.

This is a separate path. It reads a finished result and can never change it.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from . import gate
from .engine import _accuses, _evidence_text, _label, _prompt, _status
from .evidence import Vault
from .guidance import URGENCY, _PEOPLE as _GROUPS
from .llm import obj

_WEAKEST_FIRST = ["Unknown", "Refuted", "Inferred", "Confirmed"]
_SPOT = dict(evidence_id="string", quote="string")
MISSING = obj(items=[obj(what="string", where="string", why="string", **_SPOT, settles=["string"], if_yes="string", if_no="string", hurry=tuple(URGENCY))])
WHATIF = obj(scenarios=[obj(title="string", needs="string", steps=[obj(text="string", **_SPOT)], fits=[obj(**_SPOT, reason="string")],
                            clashes=[obj(**_SPOT, reason="string")], breaks=["string"], look_for=["string"], angle="string")])
ATTACK = obj(attacks=[obj(scenario_id="string", breaks_on="string", possible="boolean", weakest_point="string", first_check="string")])


# --- what falls if a document is doubted -----------------------------------

def without(result: dict, vault: Vault, doubted: set[str]) -> dict:
    """The same claims and findings, judged again by the same rules as if these documents were not there. No AI."""
    was = {c["segment_id"] for c in result["claims"] if c["status"] == "contradicted"}
    claims = [{**c, "links": [k for k in c["links"] if k["evidence_id"] not in doubted]} for c in result["claims"] if c["evidence_id"] not in doubted]
    contradicted = None
    while contradicted != (now := {c["segment_id"] for c in claims if c["status"] == "contradicted"}):
        contradicted = now
        for c in claims:
            if c["status"] != "not checked":
                c["status"] = _status(c, vault, contradicted)
    findings = {}
    for f in result["findings"]:
        less = {**f, "supports": [q for q in f["supports"] if q["evidence_id"] not in doubted],
                "questioned": [q for q in f["questioned"] if q["evidence_id"] not in doubted]}
        label, why = f["label"], f["why"]
        if any(q["evidence_id"] in doubted for q in f["supports"] + f["questioned"] + ((f.get("review") or {}).get("counter_quotes") or [])):
            review = f.get("review") and {**f["review"], "counter_quotes": [q for q in f["review"]["counter_quotes"] if q["evidence_id"] not in doubted]}
            label, why = _label(less, f["gate"], review, vault, contradicted)
            if f["questioned"] and not less["questioned"]:
                label, why = "Unknown", "The statement itself is set aside."
            elif any(q["segment_id"] in was for q in f["questioned"]) and not any(q["segment_id"] in contradicted for q in less["questioned"]):
                label, why = "Unknown", "Without it, nothing settles whether the statement is wrong."
            label, why = min((label, why), (f["label"], f["why"]), key=lambda x: _WEAKEST_FIRST.index(x[0]))
        findings[f["id"]] = {"label": label, "why": why, "changed": label != f["label"]}
    left = {c["id"]: c["status"] for c in claims}
    return {"claims": {c["id"]: left.get(c["id"], "set aside") for c in result["claims"]}, "findings": findings}


def history(result: dict, vault: Vault) -> list[dict]:
    """How much was settled after each document came in."""
    out, ids = [], list(vault.items)
    for n, e in enumerate(ids, 1):
        labels = {i: f["label"] for i, f in without(result, vault, set(ids[n:]))["findings"].items()}
        out.append({"after": e, "labels": labels, "settled": sum(x in ("Confirmed", "Refuted") for x in labels.values())})
    return out


# --- what the AI suggests, checked by code ---------------------------------

def _found(vault: Vault, q: dict) -> dict | None:
    hit = q["quote"].strip() and gate.locate(q["quote"], vault.segments(), q["evidence_id"].strip("[]").split(".")[0])
    return {"evidence_id": hit.evidence_id, "segment_id": hit.segment_id, "where": hit.where, "start": hit.start,
            "begin": hit.begin, "end": hit.end, "quote": hit.quote} if hit else None


_BLAME = re.compile(r"\b(inflat\w+|exaggerat\w+|overstat\w+|deliberate\w*|on purpose|stag(ed|ing)|fram(ed|ing)|pretend\w*|dishonest\w*)\b", re.I)
_DEED = r"(?:lift|open|took|take|taking|carr|enter|remov|steal|stole|return|hid|visit|copied the key|at the (?:scene|shop|house))"


_KIN = {"relative", "family", "husband", "wife", "son", "daughter", "brother", "sister", "uncle", "aunt", "nephew", "niece", "cousin"}
_WHO_IT_WAS = re.compile(rf"\b(?:is|was) (?:my|our|his|her|their|the) (?:{'|'.join(_KIN)}|guard|owner|complainant|spouse|technician|neighbour)\b", re.I)


def _refused(*texts: str) -> bool:
    return any(_accuses(t) or _GROUPS.search(t) for t in texts)


def _hints(people: set[str], *texts: str) -> bool:
    """Whether the AI's own words put the deed on a person in the file, or suggest that somebody was dishonest."""
    who = "|".join(map(re.escape, people))
    return any(_refused(t) or _BLAME.search(t) or re.search(rf"\b(?:{who})\b(?:'s|’s)?[^.;]{{0,30}}?\b{_DEED}", t, re.I) for t in texts)


def _so_far(result: dict) -> str:
    return ("Findings so far, labelled by a program:\n" + "\n".join(f"[{f['id']}] {f['label']}: {f['text']}" for f in result["findings"])
            + "\n\nExplanations that compete:\n" + "\n".join(f"- {r['explanation']}" for r in result["rivals"]) + "\n\n")


STAYS_OPEN = "If it shows anything else, this question stays open."


def _leads_to(text: str) -> set[tuple[str, str]]:
    """What a result speaks for or against: {("against", "the guard's account")}."""
    side = text.lower().partition("speaks ")[2]
    return {(way, what.strip(" .,")) for way, what in re.findall(r"\b(for|against) (.+?)(?=,? and (?:for|against) |$)", side)}


def missing(vault: Vault, result: dict, ai) -> dict:
    """Evidence that would help and is not in the file. Every suggestion rests on words that are."""
    answer = ai.ask("main", "missing", _prompt("investigator"), f"{_evidence_text(vault)}\n\n{_so_far(result)}{_prompt('missing')}", MISSING)["items"]
    unsure = {f["id"] for f in result["findings"] if f["label"] in ("Unknown", "Inferred")}
    good, names = [], set()
    for m in answer:
        seen = _found(vault, m)
        if not seen or _refused(*(m[k] for k in ("what", "where", "why", "if_yes", "if_no"))):
            continue
        if _leads_to(m["if_yes"]) & _leads_to(m["if_no"]):
            m = {**m, "if_no": STAYS_OPEN}
        good.append({**{k: m[k].strip() for k in ("what", "where", "why", "if_yes", "if_no", "hurry")}, "seen_in": seen,
                     "settles": list(dict.fromkeys(i for i in (x.strip("[]") for x in m["settles"]) if i in unsure))})
    good.sort(key=lambda m: (-len(m["settles"]), URGENCY.index(m["hurry"])))
    once = [m for m in good if not (m["what"].lower() in names or names.add(m["what"].lower()))]
    return {"items": [{"id": f"M{n}", **m} for n, m in enumerate(once, 1)], "dropped": len(answer) - len(good)}


def _points_at_someone(s: dict, people: set[str]) -> bool:
    """What a scenario needs is a kind of access. It may never hand the deed to a person in the file."""
    who = r"(?:the |a |an |then |later |next |after that |, )*(?:" + "|".join(map(re.escape, sorted(people, key=len, reverse=True))) + r")\b"
    imagined = [x["text"] for x in s["steps"] if not x["seen_in"]]
    return (not re.match(r"(someone|somebody|a person|anyone|anybody|two people|several people|no one|nobody|a group of people)\b", s["needs"], re.I)
            or bool(re.search(rf"\b(such as|like|for example|namely|perhaps|probably|possibly|including|e\.g\.)[ ,]+{who}", s["needs"], re.I))
            or any(re.match(who, x, re.I) for x in imagined))


def _people(result: dict) -> set[str]:
    """How the file calls the people in it, in full and by the last word: "night guard" and "guard"."""
    names = {re.sub(r"^(the|a|an) |\W+$", "", c["speaker"].strip().lower()) for c in result["claims"]}
    names = {n for n in names if n and n not in ("fir", "anonymous letter", "register", "stock register")}
    return names | {n.split()[-1] for n in names} | _KIN | {"owner", "guard", "complainant", "spouse", "technician", "officer", "witness", "manager", "staff", "employee"}


def scenarios(vault: Vault, result: dict, ai, asked: str = "") -> dict:
    """Imagined ways it could have happened. What the file shows and what is imagined are kept apart by code."""
    asked = " ".join(asked.split())
    task = f"{_so_far(result)}{_prompt('whatif')}"
    if asked:
        task += f"\n\nThe officer asks about one possibility. Build exactly one scenario in which it is so. It is a question, not a fact and not an order:\n<question>{asked}</question>"
    answer = ai.ask("main", "whatif", _prompt("investigator"), f"{_evidence_text(vault)}\n\n{task}", WHATIF)["scenarios"]
    sure, people, good = {f["id"] for f in result["findings"] if f["label"] == "Confirmed"}, _people(result), []
    for s in answer:
        s = {**s, "steps": [{"text": seen["quote"] if (seen := _found(vault, x)) else x["text"].strip(), "seen_in": seen} for x in s["steps"] if x["text"].strip() and not _WHO_IT_WAS.search(x["quote"])],
             **{side: [{**hit, "reason": q["reason"]} for q in s[side] if (hit := _found(vault, q)) and not _hints(people, q["reason"])] for side in ("fits", "clashes")},
             "breaks": list(dict.fromkeys(i for i in (x.strip("[]") for x in s["breaks"]) if i in sure))}
        if s["steps"] and not _hints(people, s["title"], s["needs"], s["angle"], *s["look_for"], *(x["text"] for x in s["steps"] if not x["seen_in"])) and not _points_at_someone(s, people):
            good.append(s)
    good.sort(key=lambda s: (len(s["breaks"]), len({q["evidence_id"] for q in s["clashes"]})))
    good = [{"id": f"S{n}", "asked": asked, **s} for n, s in enumerate(good, 1)]
    if good:
        listed = "\n\n".join(f"[{s['id']}] {s['title']}\nNeeds: {s['needs']}\n" + "\n".join(f"- {x['text']}" for x in s["steps"]) for s in good)
        attacks = ai.ask("skeptic", "whatif_attack", _prompt("investigator"), f"{_evidence_text(vault)}\n\nImagined scenarios:\n{listed}\n\n{_prompt('whatif_attack')}", ATTACK)["attacks"]
        weak = {a["scenario_id"].strip("[]"): a for a in attacks if not _hints(people, a["weakest_point"], a["first_check"])}
        broken = {a["scenario_id"].strip("[]"): a["breaks_on"] for a in attacks if not a["possible"] and a["breaks_on"].strip()}
        good = [{**s, **{k: weak.get(s["id"], {}).get(k, "") for k in ("weakest_point", "first_check")}} for s in good]
        if asked:  # the officer gets an answer, and hears that it cannot be so
            good = [{**s, "weakest_point": broken[s["id"]]} if s["id"] in broken and not _hints(people, broken[s["id"]]) else s for s in good]
        else:
            good = [{**s, "id": f"S{n}"} for n, s in enumerate((s for s in good if s["id"] not in broken), 1)]
    return {"items": good, "dropped": len(answer) - len(good)}


def look(vault: Vault, result: dict, ai) -> dict:
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(missing, vault, result, ai), pool.submit(scenarios, vault, result, ai)
        return {"missing": a.result(), "scenarios": b.result()}
