"""Tamper-evident log. Each entry carries the hash of the one before it.

A chain alone cannot notice that the last entries were cut off, so the entry count and
final hash are also kept in a separate seal file.
"""
import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

START = "0" * 64


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _digest(prev: str, entry: dict) -> str:
    return sha256(prev + json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str))


def _seal(path: str | Path) -> Path:
    return Path(f"{path}.seal")


def _entries(path: str | Path) -> list[str]:
    return [line for line in Path(path).read_text("utf-8").splitlines() if line.strip()]


class Audit:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock, self._count, self._last = threading.Lock(), 0, START
        if self.path.exists() and (lines := _entries(self.path)):
            entry = json.loads(lines[-1])
            self._count, self._last = entry["seq"], entry["hash"]

    def log(self, event: str, **fields) -> dict:
        with self._lock:
            entry = {"seq": self._count + 1, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "event": event, **fields, "prev": self._last}
            entry = json.loads(json.dumps(entry, ensure_ascii=False, default=str))
            entry["hash"] = _digest(self._last, entry)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._count, self._last = entry["seq"], entry["hash"]
            # ponytail: the seal sits beside the log, so someone who can rewrite both can fake both.
            # Upgrade: also send it to a second machine or a timestamping service.
            _seal(self.path).write_text(json.dumps({"count": self._count, "last": self._last}))
            return entry


def verify(path: str | Path) -> dict:
    """{'ok', 'checked', 'problem'}. 'checked' counts the good entries: zero checked is not a pass."""
    prev, n = START, 0

    def fail(problem: str) -> dict:
        return {"ok": False, "checked": n, "problem": problem}

    for line in _entries(path):
        try:
            entry = json.loads(line)
            stored = entry.pop("hash")
        except (ValueError, KeyError, AttributeError, TypeError):
            return fail(f"entry {n + 1} cannot be read")
        if stored != _digest(prev, entry):
            return fail(f"entry {n + 1} was changed, moved or removed")
        prev, n = stored, n + 1
    if not _seal(path).exists():
        return fail("the seal is missing")
    seal = json.loads(_seal(path).read_text())
    if seal != {"count": n, "last": prev}:
        return fail(f"the log has {n} entries but the seal says {seal.get('count')}")
    return {"ok": n > 0, "checked": n, "problem": None if n else "the log is empty"}
