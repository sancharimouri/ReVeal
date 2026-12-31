"""The web service. Every visitor works on separate copies of the two cases, and a case is a folder of files."""
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import google.auth
from fastapi import FastAPI, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.auth.transport.requests import Request as Ask
from google.oauth2.service_account import Credentials
from pydantic import BaseModel, Field

from . import ahead, engine, guidance, readers
from .audit import Audit, sha256, verify
from .evidence import KINDS, Vault
from .llm import Llm, StepFailed

ROOT = Path(__file__).parent.parent
SHIPPED = {"mailbox": ROOT / "demo" / "real_case", "shop": ROOT / "demo" / "case"}  # the first one opens first
SAVED = ROOT / "demo" / "saved_runs.json"
CASES = ROOT / "cases"
SITE = ROOT / "frontend" / "dist"
MOST_CASES = 60         # the oldest are deleted
MOST_LIVE_RUNS = 40     # until the server restarts, so that a leaked code cannot use up the budget
MOST_TEXT = 200_000     # bytes
MOST_MEDIA = 20_000_000   # bytes
TEXT_FILES = {".txt", ".md", ".csv"}

app = FastAPI(title="RE:VEAL", docs_url=None, redoc_url=None, openapi_url=None)
open_cases: dict[str, "Case"] = {}
opening = threading.Lock()
live = {"busy": threading.Lock(), "runs": 0}


def investigate(vault: Vault, audit: Audit, progress) -> dict:
    ai = Llm(audit)
    result = {**engine.run(vault, ai, progress), "models": ai.models}
    progress("ahead")
    try:
        return {**result, "ahead": ahead.look(vault, result, ai)}
    except StepFailed as e:  # the findings are finished, and they stand without it
        return {**result, "ahead": {"problem": str(e)[:300]}}


class Case:
    def __init__(self, folder: Path):
        self.folder, self.lock, self.name = folder, threading.RLock(), folder.name.split("-")[1]
        new = not (folder / "state.json").exists()
        self.audit = Audit(folder / "log.jsonl")
        self.vault = Vault(folder / "evidence", self.audit)
        self.about = json.loads((SHIPPED[self.name] / "case.json").read_text("utf-8"))
        self.run = {"state": "idle", "step": None, "problem": None}
        if new:
            for e in self.about["evidence"]:
                self.add_demo(e)
            self.result, self.decisions, self.own, self.officer = None, {}, {}, ""
            self.save()
        else:
            state = json.loads((folder / "state.json").read_text("utf-8"))
            self.result, self.decisions, self.own = state["result"], state["decisions"], state.get("own", {})
            self.officer = state.get("officer", "")

    def add_demo(self, e: dict) -> None:
        folder = SHIPPED[self.name]
        media = (e["media"], (folder / e["media"]).read_bytes()) if e.get("media") else None
        self.vault.add(e["name"], e["kind"], (folder / e["file"]).read_text("utf-8"), e.get("note", ""), e.get("clock_checked", True), media)

    def save(self) -> None:
        part = self.folder / "state.part"
        part.write_text(json.dumps({"result": self.result, "decisions": self.decisions, "own": self.own, "officer": self.officer}, ensure_ascii=False), "utf-8")
        part.replace(self.folder / "state.json")

    def version(self) -> list[str]:
        """What the AI may read right now. A result belongs to exactly one version."""
        return [i.sha256 for i in self.vault.items.values()] + sorted(
            e["segment"] for e in self.entries() if e["event"] == "text released")

    def entries(self) -> list[dict]:
        return [json.loads(x) for x in self.audit.path.read_text("utf-8").splitlines() if x.strip()]

    def saved_run(self) -> dict | None:
        runs = json.loads(SAVED.read_text("utf-8")) if SAVED.exists() else []
        return next((r["result"] for r in runs if r["evidence"] == self.version()), None)

    def finish(self, result: dict, mode: str, version: list[str]) -> None:
        with self.lock:
            now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            self.result = {"made": now, **result, "mode": mode, "version": version}
            self.decisions = {}
            self.audit.log("result shown", officer=self.officer, mode=mode, findings=len(result["findings"]))
            self.save()

    def signed(self) -> str:
        if not self.officer:
            raise HTTPException(400, "Write your name first. The case is logged under it.")
        return self.officer

    def busy(self) -> None:
        if self.run["state"] == "running":
            raise HTTPException(409, "An analysis is running. Wait until it has finished.")


def _clear_old() -> None:
    folders = sorted((p for p in CASES.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    for p in folders[:max(0, len(folders) - MOST_CASES + 1)]:
        old = open_cases.get(p.name)
        if not (old and old.run["state"] == "running"):
            open_cases.pop(p.name, None)
            shutil.rmtree(p, ignore_errors=True)


def _remember(request: Request, response: Response, key: str, value: str) -> None:
    response.set_cookie(key, value, httponly=True, samesite="lax", secure=request.url.scheme == "https", max_age=7 * 86400)


def case_of(request: Request, response: Response) -> Case:
    visitor, which = request.cookies.get("visitor", ""), request.cookies.get("open", "")
    which = which if which in SHIPPED else next(iter(SHIPPED))
    with opening:
        if not re.fullmatch(r"[0-9a-f]{32}", visitor) or not any((CASES / f"{visitor}-{c}").is_dir() for c in SHIPPED):
            visitor = secrets.token_hex(16)
            _remember(request, response, "visitor", visitor)
        name = f"{visitor}-{which}"
        if not (CASES / name).is_dir():
            CASES.mkdir(parents=True, exist_ok=True)
            _clear_old()
            (CASES / name).mkdir()
        if name not in open_cases:
            open_cases[name] = Case(CASES / name)
        return open_cases[name]


@app.get("/api/case")
def show_case(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        return {"title": c.about["title"], "notice": c.about["notice"], "written_by": "", **c.own, "officer": c.officer, "kinds": KINDS,
                "evidence": [{"id": i.id, "name": i.name, "kind": i.kind, "sha256": i.sha256, "note": i.note, "clock_checked": i.clock_checked,
                              "media": bool(i.media), "media_sha256": i.media_sha256, "read_by": i.read_by, "segments": [vars(s) for s in i.segments]} for i in c.vault.items.values()],
                "open": c.name, "cases": [{"id": k, "label": json.loads((p / "case.json").read_text("utf-8"))["label"]} for k, p in SHIPPED.items()],
                "letter": {**letter, "added": any(i.name == letter["name"] for i in c.vault.items.values())}
                if (letter := c.about.get("upload_during_demo")) else None,
                "result": c.result, "stale": bool(c.result) and c.result["version"] != c.version(), "decisions": c.decisions,
                "saved": c.saved_run() is not None, "live": bool(os.environ.get("ACCESS_CODE")),
                "district": c.about["district"], "districts": guidance.districts()}


class Officer(BaseModel):
    name: str = Field(max_length=80)


@app.post("/api/officer")
def sign_in(body: Officer, request: Request, response: Response) -> dict:
    """Asked once for each case. Everything decided in it from then on carries this name."""
    c = case_of(request, response)
    if not (name := body.name.strip()):
        raise HTTPException(400, "Write your name first. The case is logged under it.")
    with c.lock:
        if name != c.officer:
            c.audit.log("officer signed in", officer=name, before=c.officer)
            c.officer = name
            c.save()
    return {"officer": name}


class About(BaseModel):
    title: str = Field(max_length=120)
    notice: str = Field(max_length=600)


@app.post("/api/about")
def describe(body: About, request: Request, response: Response) -> dict:
    """The officer in charge writes in their own words what this case is. The AI never sees it."""
    c = case_of(request, response)
    if not body.title.strip():
        raise HTTPException(400, "Write a title for the case.")
    with c.lock:
        c.own = {"title": body.title.strip(), "notice": body.notice.strip(), "written_by": c.signed()}
        c.audit.log("case described", title=c.own["title"], description=c.own["notice"], officer=c.own["written_by"])
        c.save()
    return c.own


@app.post("/api/restart")
def restart(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        c.busy()
        open_cases.pop(c.folder.name, None)
        for p in c.folder.iterdir():  # the empty folder stays, so that the visitor is still known
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    return {"ok": True}


@app.post("/api/open/{which}")
def open_case(which: str, request: Request, response: Response) -> dict:
    if which not in SHIPPED:
        raise HTTPException(404, "There is no such case.")
    _remember(request, response, "open", which)
    return {"ok": True}


# --- evidence --------------------------------------------------------------

@app.post("/api/evidence")
def add_evidence(request: Request, response: Response, file: UploadFile, kind: str = Form(), name: str = Form(""),
                 lines: str = Form("", max_length=MOST_TEXT), person: str = Form("", max_length=80), code: str = Form("", max_length=200), clock: str = Form("")) -> dict:
    c = case_of(request, response)
    if readers.kind(file.filename or ""):
        return _add_recording(c, file, name, lines, person.strip(), code, bool(clock))
    data = file.file.read(MOST_TEXT + 1)
    if Path(file.filename or "").suffix.lower() not in TEXT_FILES:
        raise HTTPException(400, "This kind of file cannot be added. Use .txt, .md or .csv for text, .mp4, .mov or .webm for video, .mp3, .m4a, .wav, .ogg or .opus for sound, and .jpg, .png or .webp for pictures.")
    if len(data) > MOST_TEXT:
        raise HTTPException(400, f"The file is too large. The limit is {MOST_TEXT // 1000} KB of text.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "The file is not readable text. Save it as UTF-8 and try again.")
    with c.lock:
        c.busy()
        try:
            item = c.vault.add((name.strip() or file.filename)[:80], kind, text)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"id": item.id, "held": sum(s.held for s in item.segments)}


def _recording(file: UploadFile, code: str) -> bytes:
    _allow(code)
    if not readers.kind(file.filename or ""):
        raise HTTPException(400, "This is not a file we can read. Use .mp4, .mov, .webm, .mp3, .m4a, .wav, .ogg, .opus, .jpg, .png or .webp.")
    data = file.file.read(MOST_MEDIA + 1)
    if len(data) > MOST_MEDIA:
        raise HTTPException(400, f"The file is too large. The limit is {MOST_MEDIA // 1_000_000} MB.")
    return data


@app.post("/api/recording/read")
def read_recording(request: Request, response: Response, file: UploadFile, code: str = Form("", max_length=200)) -> dict:
    """A draft for a person to check. Nothing is locked here."""
    c = case_of(request, response)
    data = _recording(file, code)
    _take_live_turn()
    try:
        live["runs"] += 1
        lines = readers.read(Llm(c.audit), file.filename, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except StepFailed as e:
        raise HTTPException(502, f"The file could not be read. {e}"[:300])
    finally:
        live["busy"].release()
    c.audit.log("lines drafted by AI", media_sha256=sha256(data), lines_sha256=sha256(lines))
    return {"lines": lines}


def _add_recording(c: Case, file: UploadFile, name: str, lines: str, person: str, code: str, clock: bool) -> dict:
    data = _recording(file, code)
    lines, photo = lines.replace("\r\n", "\n").strip(), readers.kind(file.filename) == "photo"
    if not person:
        raise HTTPException(400, "Write the name of the person who checked the lines.")
    if photo and not lines:
        raise HTTPException(400, "Write down what is seen in the picture.")
    if not photo and not readers.timed(lines):
        raise HTTPException(400, "Every line must start with its time, such as [00:42].")
    with c.lock:
        c.busy()
        drafts = [e["lines_sha256"] for e in c.entries() if e["event"] == "lines drafted by AI" and e["media_sha256"] == sha256(data)]
        read_by = f"Written down by AI, then checked by {person}." if drafts else f"Written down by {person}."
        item = c.vault.add((name.strip() or file.filename)[:80], readers.kind(file.filename), lines,
                           clock_checked=clock or photo, media=(file.filename, data), read_by=read_by)
        c.audit.log("lines checked", evidence=item.id, by=person, drafted_by_ai=bool(drafts), changed=bool(drafts) and sha256(lines) not in drafts)
    return {"id": item.id, "held": sum(s.held for s in item.segments)}


@app.get("/api/evidence/{evidence_id}/media")
def play(evidence_id: str, request: Request, response: Response) -> FileResponse:
    item = case_of(request, response).vault.items.get(evidence_id)
    if not item or not item.media:
        raise HTTPException(404, "There is no recording with that number.")
    return FileResponse(item.media, media_type=readers.MEDIA[Path(item.media).suffix][0], headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/evidence/letter")
def add_letter(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        c.busy()
        if not (letter := c.about.get("upload_during_demo")):
            raise HTTPException(404, "No letter belongs to this case.")
        if any(i.name == letter["name"] for i in c.vault.items.values()):
            raise HTTPException(409, "The letter is already in the case.")
        c.add_demo(letter)
        item = list(c.vault.items.values())[-1]
    return {"id": item.id, "held": sum(s.held for s in item.segments)}


@app.get("/api/evidence/check")
def check_evidence(request: Request, response: Response) -> dict:
    return case_of(request, response).vault.check()


class Person(BaseModel):
    person: str = Field(max_length=80)


@app.post("/api/segments/{segment_id}/release")
def release(segment_id: str, body: Person, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        c.busy()
        if not any(s.id == segment_id and s.held for i in c.vault.items.values() for s in i.segments):
            raise HTTPException(404, "There is no held-back text with that number.")
        try:
            c.vault.release(segment_id, body.person)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


# --- the analysis ----------------------------------------------------------

class Start(BaseModel):
    mode: Literal["saved", "live"]
    code: str = Field("", max_length=200)


def _allow(given: str) -> None:
    code = os.environ.get("ACCESS_CODE", "")
    if not code or not secrets.compare_digest(given.encode(), code.encode()):
        raise HTTPException(403, "That access code is not right. The saved run works without one.")


google_login = None
GOOGLE = ["https://www.googleapis.com/auth/cloud-platform"]


def renew_login(env=os.environ, ask=None) -> None:
    """Google's token lasts an hour. A hosted app gets a new one 10 minutes before the end: on Google Cloud
    as the server itself (K_SERVICE is set there), elsewhere with the service account in GOOGLE_LOGIN."""
    global google_login
    key = env.get("GOOGLE_LOGIN")
    if not key and not env.get("K_SERVICE"):
        return
    try:
        google_login = google_login or (
            Credentials.from_service_account_info(json.loads(key), scopes=GOOGLE) if key else google.auth.default(scopes=GOOGLE)[0])
        if not google_login.expiry or google_login.expiry < datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10):
            google_login.refresh(ask or Ask())
        env["VERTEX_TOKEN"] = google_login.token
    except Exception as e:  # the live run then fails with a clear message, and the saved run still works
        logging.error("Google login failed: %s", type(e).__name__)


def _take_live_turn() -> None:
    """Whoever takes a turn must release live["busy"] afterwards."""
    if live["runs"] >= MOST_LIVE_RUNS:
        raise HTTPException(429, "The limit for live runs has been reached. The saved run still works.")
    if not live["busy"].acquire(blocking=False):
        raise HTTPException(409, "Another live run is going on. Try again in a minute.")
    renew_login()


@app.post("/api/run")
def start(body: Start, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    c.signed()
    if body.mode == "saved":
        with c.lock:
            c.busy()
            if not (found := c.saved_run()):
                raise HTTPException(404, "There is no saved run for exactly this evidence. Start a live run.")
            c.finish(found, "saved", c.version())
            c.run = {"state": "done", "step": None, "problem": None}
        return c.run
    _allow(body.code)
    _take_live_turn()
    try:
        with c.lock:
            c.busy()
            live["runs"] += 1
            c.run = {"state": "running", "step": "claims", "problem": None}
            threading.Thread(target=_work, args=(c, c.version()), daemon=True).start()
    except BaseException:
        live["busy"].release()
        raise
    return c.run


def _work(c: Case, version: list[str]) -> None:
    def progress(step: str) -> None:
        c.run = {**c.run, "step": step}
    try:
        started = time.monotonic()
        result = investigate(c.vault, c.audit, progress)
        c.finish({**result, "seconds": round(time.monotonic() - started)}, "live", version)
        c.run = {"state": "done", "step": None, "problem": None}
    except StepFailed as e:
        c.run = {"state": "failed", "step": c.run["step"], "problem": str(e)[:300]}
    except Exception:
        logging.exception("the analysis stopped")
        c.run = {"state": "failed", "step": c.run["step"], "problem": "The analysis stopped because of an error in the program."}
    finally:
        live["busy"].release()


@app.get("/api/run")
def progress_of_run(request: Request, response: Response) -> dict:
    return case_of(request, response).run


class Decision(BaseModel):
    decision: Literal["accepted", "rejected"]
    note: str = Field("", max_length=500)


@app.post("/api/findings/{finding_id}/decision")
def decide(finding_id: str, body: Decision, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        c.busy()
        if not c.result or finding_id not in {f["id"] for f in c.result["findings"]}:
            raise HTTPException(404, "There is no finding with that number.")
        c.decisions[finding_id] = {"decision": body.decision, "officer": c.signed(), "note": body.note.strip()}
        c.audit.log("officer decided", finding=finding_id, **c.decisions[finding_id])
        c.save()
    return c.decisions[finding_id]


# --- looking ahead ---------------------------------------------------------

def _finished(c: Case) -> dict:
    if not c.result or c.result["version"] != c.version():
        raise HTTPException(404, "Analyse the evidence first.")
    return c.result


@app.get("/api/without")
def doubt(doubted: str, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        return ahead.without(_finished(c), c.vault, set(doubted.split(",")) & set(c.vault.items))


@app.get("/api/history")
def history(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        return {"story": ahead.history(_finished(c), c.vault)}


class Question(BaseModel):
    text: str = Field(max_length=300)
    code: str = Field("", max_length=200)


@app.post("/api/whatif")
def what_if(body: Question, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    _allow(body.code)
    if not body.text.strip():
        raise HTTPException(400, "Write what you want to imagine, such as: what if the clock was slow?")
    with c.lock:
        c.busy()
        result, made = _finished(c), c.result["made"]
    _take_live_turn()
    try:
        live["runs"] += 1
        new = ahead.scenarios(c.vault, result, Llm(c.audit), body.text)["items"]
    except StepFailed as e:
        raise HTTPException(502, f"That could not be imagined. {e}"[:300])
    finally:
        live["busy"].release()
    with c.lock:
        if not c.result or c.result["made"] != made:
            raise HTTPException(409, "The case was analysed again in the meantime. Ask once more.")
        look = c.result.get("ahead") or {}
        old = (look.get("scenarios") or {"items": [], "dropped": 0})
        for n, s in enumerate(new, len(old["items"]) + 1):
            s["id"] = f"S{n}"
        c.result["ahead"] = {**look, "scenarios": {**old, "items": new + old["items"]}}
        c.audit.log("what if asked", question=body.text.strip(), scenarios=len(new))
        c.save()
    return {"added": len(new)}


class Search(BaseModel):
    state: Literal["asked for", "found", "not available"]


@app.post("/api/missing/{item_id}")
def note_missing(item_id: str, body: Search, request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with c.lock:
        c.busy()
        items = (((c.result or {}).get("ahead") or {}).get("missing") or {}).get("items", [])
        if item_id not in {m["id"] for m in items}:
            raise HTTPException(404, "There is no missing evidence with that number.")
        c.decisions[item_id] = {"state": body.state, "officer": c.signed()}
        c.audit.log("missing evidence noted", item=item_id, **c.decisions[item_id])
        c.save()
    return c.decisions[item_id]


# --- next steps, log -------------------------------------------------------

@app.get("/api/steps")
def next_steps(district: str) -> dict:
    """Needs no case at all, so nothing here can reach a finding."""
    try:
        return {"steps": guidance.steps("theft", district), "note": guidance.note("theft")}
    except guidance.PackRefused as e:
        raise HTTPException(404, str(e))


@app.get("/api/log")
def show_log(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    return {"entries": c.entries(), "check": verify(c.audit.path)}


@app.post("/api/log/tamper-test")
def tamper_test(request: Request, response: Response) -> dict:
    c = case_of(request, response)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "log.jsonl"
        with c.audit._lock:
            shutil.copy(c.audit.path, copy)
            shutil.copy(f"{c.audit.path}.seal", f"{copy}.seal")
        lines = copy.read_text("utf-8").splitlines()
        n = len(lines) // 2
        entry = json.loads(lines[n])
        before, entry["time"] = entry["time"], "2026-12-12T23:30:00+00:00"
        lines[n] = json.dumps(entry, ensure_ascii=False)
        copy.write_text("\n".join(lines) + "\n", "utf-8")
        return {"real": verify(c.audit.path), "copy": verify(copy),
                "changed": {"seq": entry["seq"], "event": entry["event"], "before": before, "after": entry["time"]}}


def page(path: str, folder: Path = SITE) -> Path:
    return folder / ("case.html" if path.strip("/") == "case" else "index.html")


if SITE.exists():
    app.mount("/assets", StaticFiles(directory=SITE / "assets"), name="assets")

    @app.get("/{path:path}")
    def site(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "There is no such address.")
        return FileResponse(page(path), headers={"Cache-Control": "no-cache"})  # or an old page stays after an update
