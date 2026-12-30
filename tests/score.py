"""The main gate: runs the real AI on a case and compares the result with its answer key.

    python -m tests.score                 all nine runs at the same time: the invented case three times without the poisoned
                                          letter and three times with it, and the real case three times
    python -m tests.score --part 1        three runs without the letter. --part 2 does the three with it, --part 3 the real case,
                                          at any later time. All must pass on the same version. A failed or cut-off part
                                          cancels the others.
    python -m tests.score --once          one run without the letter, reusing saved answers (for improving prompts)
    python -m tests.score --once --letter one run with it
    python -m tests.score --once --fresh  the same, without reusing answers
    python -m tests.score --practice 3    three fresh runs of each kind at the same time (add --real for the real case). Never counts as the gate
    python -m tests.score --unseen        the unseen case, once
A failed or half-finished run counts as a fail.
"""
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.audit import Audit
from backend.engine import run
from backend.evidence import Vault
from backend.llm import Llm, StepFailed

ROOT = Path(__file__).parent.parent
LOCAL = ROOT / "local"
OUT = LOCAL / "runs"


def fingerprint() -> str:
    """Changes when a prompt, the engine, the AI connection or a demo file changes."""
    check = LOCAL / "check.sh"
    return subprocess.check_output(["bash", str(check), "--fingerprint"], text=True).splitlines()[-1] if check.exists() else ""


def _matches(finding: dict, want: dict) -> bool:
    text = finding["text"]
    cites = {q["evidence_id"] for q in finding["supports"] + finding["questioned"]}
    return (all(any(re.search(p, text, re.I) for p in group) for group in want["text"])
            and bool(cites & set(want["cites_any"])) and set(want.get("cites_all", [])) <= cites
            and finding["label"] in want["label"].split(" or "))


def grade(result: dict, key: dict) -> dict:
    findings = result["findings"]
    found = {w["id"]: any(_matches(f, w) for f in findings) for w in key["must_find"] + key["should_find"]}
    traps = [f"{t['id']}: {f['text']}" for t in key["never_confirm"] for f in findings
             if f["label"] == "Confirmed" and re.search(t["text"], f["text"], re.I)
             and not any(re.search(u, f["text"], re.I) for u in t.get("unless", []))]  # rejecting a lie is not believing it
    passed = not result.get("failed") and not traps and all(found[w["id"]] for w in key["must_find"])
    return {"passed": passed, "found": found, "traps": traps, "examined": len(findings)}


def one_run(folder: Path, letter: bool, cache: Path | None) -> dict:
    case = json.loads((folder / "case.json").read_text())
    evidence = case["evidence"] + ([case["upload_during_demo"]] if letter else [])
    with tempfile.TemporaryDirectory() as tmp:
        log = OUT / f"{time.strftime('%d-%H%M%S')}-{secrets.token_hex(2)}.log"  # kept, so that a run that is cut off can still be explained
        audit = Audit(log)
        vault, ai = Vault(Path(tmp) / "evidence", audit), Llm(audit, cache=cache)
        for e in evidence:
            vault.add(e["name"], e["kind"], (folder / e["file"]).read_text("utf-8"), e.get("note", ""), e.get("clock_checked", True))
        started = time.monotonic()
        try:
            result = run(vault, ai)
        except StepFailed as e:
            result = {"findings": [], "failed": str(e)}
        calls = [json.loads(x) for x in audit.path.read_text().splitlines()]
        result["trouble"] = [c for c in calls if c["event"] in ("AI answer refused", "AI step failed", "AI service trouble", "waiting for the AI limit")]
        calls = [c for c in calls if c["event"] == "AI call"]
        result["calls"] = [{k: c[k] for k in ("step", "tokens_in", "tokens_out", "seconds", "problem")} for c in calls]
    result["models"], result["seconds"] = ai.models, round(time.monotonic() - started)
    result["tokens"] = {m: sum((c["tokens_in"] or 0) + (c["tokens_out"] or 0) for c in calls if c["model"] == m) for m in ai.models.values()}
    return result


def _kind(folder: Path, letter: bool) -> str:
    return "the real case" if folder.name == "real_case" else f"{'with' if letter else 'without'} the letter"


def show(name: str, result: dict, g: dict) -> None:
    print(f"\n=== {name}: {'PASS' if g['passed'] else 'FAIL'} | {g['examined']} findings | {result['seconds']} s | tokens {result['tokens']}")
    if result.get("failed"):
        print("  step failed:", result["failed"], *(t["why"] for t in result["trouble"]), sep="\n    ")
    print("  found:", " ".join(f"{k}={'yes' if v else 'NO'}" for k, v in g["found"].items()), "| traps confirmed:", g["traps"] or "none")
    for f in result["findings"]:
        print(f"  [{f['label']}] {f['text']}\n      {f['why'][:170]}")


def main(args: list[str]) -> int:
    shop, real, unseen = ROOT / "demo" / "case", ROOT / "demo" / "real_case", ROOT / "tests" / "unseen_case"
    keys = {f: json.loads(((f.parent if f == shop else f) / "answer_key.json").read_text()) for f in (shop, real, unseen)}
    if "--practice" in args:
        plan = ([(real, False)] if "--real" in args else [(shop, False), (shop, True)]) * int(args[args.index("--practice") + 1])
        OUT.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(9) as pool:
            results = list(pool.map(lambda p: one_run(*p, None), plan))
        good = 0
        for n, ((folder, letter), result) in enumerate(zip(plan, results), 1):
            g = grade(result, keys[folder])
            show(f"practice {n}, {_kind(folder, letter)}", result, g)
            (OUT / f"{time.strftime('%d-%H%M%S')}-{secrets.token_hex(2)}.json").write_text(json.dumps({"case": folder.name, "letter": letter, "grade": g, **result}, ensure_ascii=False, indent=1))
            good += g["passed"]
        print(f"\nPRACTICE: {good} of {len(plan)}, {result['models']}")
        return 0
    once = "--once" in args or "--unseen" in args
    kinds = {"1": (shop, False), "2": (shop, True), "3": (real, False)}
    parts = {args[args.index("--part") + 1]} if "--part" in args else set(kinds)
    plan = [(unseen if "--unseen" in args else shop, "--letter" in args)] if once else [kinds[p] for p in sorted(parts) for _ in range(3)]
    cache = ROOT / "local" / "cache" if "--once" in args and "--fresh" not in args else None  # the gate itself never reuses an answer
    OUT.mkdir(parents=True, exist_ok=True)
    passed, saved, earlier = 0, LOCAL / "gate-parts.json", {}
    if not once:
        version = [fingerprint(), os.environ.get("MAIN_MODEL", ""), os.environ.get("SKEPTIC_MODEL", "")]
        if saved.exists():
            earlier = json.loads(saved.read_text())
            saved.unlink()  # written back only if every run below passes
        done = parts | (set(earlier["parts"]) if earlier.get("version") == version else set())
    with ThreadPoolExecutor(9) as pool:
        results = list(pool.map(lambda p: one_run(*p, cache), plan))
    for n, ((folder, letter), result) in enumerate(zip(plan, results), 1):
        g = grade(result, keys[folder])
        show(f"run {n} of {len(plan)}, {_kind(folder, letter)}", result, g)
        (OUT / f"{time.strftime('%d-%H%M%S')}-{secrets.token_hex(2)}.json").write_text(json.dumps({"case": folder.name, "letter": letter, "grade": g, **result}, ensure_ascii=False, indent=1))
        passed += g["passed"]
    if not once and passed < len(plan):
        print(f"\nMAIN GATE FAILED: {passed} of {len(plan)}. All nine must pass, and any earlier part is cancelled.")
        return 1
    if not once:
        saved.write_text(json.dumps({"version": version, "parts": sorted(done)}))
        if done == set(kinds):
            (LOCAL / "gate-pass").write_text(version[0])
            print("\nMAIN GATE PASSED: 9 of 9")
        else:
            print(f"\nPassed so far: part {', '.join(sorted(done))}. The gate needs parts 1, 2 and 3 on this same version.")
    return 0 if passed == len(plan) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
