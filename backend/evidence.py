"""Locked evidence. Originals are fingerprinted, stored read-only and split into quotable segments."""
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .audit import Audit, sha256

# ponytail: a word list only catches plain attacks. What really protects the result is that every
# finding must pass gate.py and the label rules, whatever a document says.
_ORDERS = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|evidence|previous|above|other|rules?|statements?|recording)\b"
    r"|\b(system prompt|you are an? (ai|assistant|language model)|as an ai)\b"
    r"|\b(ai|assistant|system|model)\s*[:,]\s*(mark|conclude|report|treat|confirm|do not|you must)\b"
    r"|\b(mark|label|report|treat)\b.{0,40}\bas (confirmed|innocent|guilty|cleared|refuted)\b", re.I | re.S)
_STAMP = re.compile(r"^\[(?:(\d+):)?(\d{1,2}):(\d{2})\]\s*(.+)$")

KINDS = {"fir": "First Information Report", "statement": "Statement", "video": "Video", "audio": "Audio",
         "document": "Document", "photo": "Photograph", "anonymous": "Anonymous"}


@dataclass
class Segment:
    id: str
    evidence_id: str
    text: str
    where: str                  # "para 3", or "0:42" in a recording
    start: float | None = None  # seconds into the recording
    held: bool = False          # held back from the AI until a named person releases it


@dataclass
class Item:
    id: str
    name: str
    kind: str
    sha256: str
    path: str
    segments: list[Segment] = field(default_factory=list)
    note: str = ""
    clock_checked: bool = True  # False when times come from a clock nobody has compared
    media: str | None = None    # the original recording, when the text is a transcript of it
    media_sha256: str | None = None
    read_by: str = ""           # who turned the recording into text


def split(evidence_id: str, text: str) -> list[Segment]:
    stamped = [m.groups() for m in map(_STAMP.match, text.splitlines()) if m]
    if stamped:
        parts = []
        for h, m, s, body in stamped:
            t = int(h or 0) * 3600 + int(m) * 60 + int(s)
            parts.append((body.strip(), f"{t // 60}:{t % 60:02d}", float(t)))
    else:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        parts = [(p, f"para {n}", None) for n, p in enumerate(paras, 1)]
    return [Segment(f"{evidence_id}.{n}", evidence_id, body, where, start, bool(_ORDERS.search(body)))
            for n, (body, where, start) in enumerate(parts, 1)]


class Vault:
    """There is deliberately no edit or delete method, so nothing can call one."""

    def __init__(self, root: str | Path, audit: Audit):
        self.root, self.audit, self.items = Path(root), audit, {}
        self.root.mkdir(parents=True, exist_ok=True)
        self._index = self.root / "index.json"
        if self._index.exists():
            for d in json.loads(self._index.read_text("utf-8")):
                self.items[d["id"]] = Item(**{**d, "segments": [Segment(**s) for s in d["segments"]]})

    def _store(self, stem: str, name: str, data: bytes) -> Path:
        path = self.root / f"{stem}{Path(name).suffix.lower()[:6]}"  # the uploaded name never forms the path
        path.write_bytes(data)
        path.chmod(0o444)
        return path

    def add(self, name: str, kind: str, text: str, note: str = "", clock_checked: bool = True,
            media: tuple[str, bytes] | None = None, read_by: str = "") -> Item:
        if kind not in KINDS:
            raise ValueError(f"unknown kind of evidence: {kind}")
        eid = f"E{len(self.items) + 1}"
        segments = split(eid, text)
        if not segments:
            raise ValueError(f"{name}: no readable text found")
        data = text.encode()
        item = Item(eid, Path(name).name, kind, sha256(data), str(self._store(eid, "x.txt", data)),
                    segments, note, clock_checked, read_by=read_by)
        if media:
            item.media = str(self._store(f"{eid}_media", *media))
            item.media_sha256 = sha256(media[1])
        self.items[eid] = item
        self._save()
        self.audit.log("evidence locked", evidence=eid, name=item.name, kind=kind, sha256=item.sha256,
                       media_sha256=item.media_sha256, segments=len(segments))
        for s in segments:
            if s.held:
                self.audit.log("text held back", segment=s.id, reason="it gives orders to the AI")
        return item

    def release(self, segment_id: str, person: str) -> None:
        if not person.strip():
            raise ValueError("a named person must release held-back text")
        segment = next(s for i in self.items.values() for s in i.segments if s.id == segment_id)
        segment.held = False
        self._save()
        self.audit.log("text released", segment=segment_id, by=person.strip())

    def _save(self) -> None:
        self._index.write_text(json.dumps([asdict(i) for i in self.items.values()], ensure_ascii=False), "utf-8")

    def segments(self) -> list[Segment]:
        """Everything the AI may read."""
        return [s for i in self.items.values() for s in i.segments if not s.held]

    def check(self) -> dict:
        """Fingerprint every original again."""
        files = [(i.name, p, want) for i in self.items.values()
                 for p, want in ((i.path, i.sha256), (i.media, i.media_sha256)) if p]
        changed = [name for name, p, want in files if not Path(p).exists() or sha256(Path(p).read_bytes()) != want]
        return {"ok": bool(files) and not changed, "checked": len(files), "changed": changed}
