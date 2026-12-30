"""Turns a recording into lines with times. The AI only writes a draft: a named person checks every line before it is locked."""
import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .evidence import _STAMP
from .llm import obj

# ending: what a browser calls it, and the one format ffmpeg may read it as. A playlist that
# pretends to be a film could otherwise make ffmpeg open other files on this computer.
MEDIA = {".mp4": ("video/mp4", "mov"), ".mov": ("video/quicktime", "mov"), ".webm": ("video/webm", "matroska"),
         ".mp3": ("audio/mpeg", "mp3"), ".m4a": ("audio/mp4", "mov"), ".wav": ("audio/wav", "wav"),
         ".ogg": ("audio/ogg", "ogg"), ".opus": ("audio/ogg", "ogg")}
EVERY = 3           # seconds between two frames
MOST_FRAMES = 60    # a longer recording is looked at less often
LONGEST = 600       # seconds
TOGETHER = 4        # the most pictures the model takes at once
SEEN = obj(lines=[obj(second="integer", text="string", changed="boolean")])


def kind(name: str) -> str | None:
    media = MEDIA.get(Path(name).suffix.lower())
    return media and media[0].split("/")[0]


def every(seconds: float) -> int:
    return max(EVERY, -(-int(seconds) // MOST_FRAMES))


def timed(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    return bool(lines) and all(_STAMP.match(line) for line in lines)


def _run(*command: str) -> bytes:
    try:
        return subprocess.run(command, check=True, capture_output=True, timeout=60).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("This recording cannot be opened. Save it as MP4 or MP3 and try again.")


def read(ai, name: str, data: bytes) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        film = Path(tmp) / "recording"
        film.write_bytes(data)
        source = ["-protocol_whitelist", "file", "-f", MEDIA[Path(name).suffix.lower()][1], "-i", str(film)]
        about = json.loads(_run("ffprobe", "-v", "error", *source, "-show_entries", "format=duration:stream=codec_type", "-of", "json"))
        streams = {s.get("codec_type") for s in about.get("streams", [])}
        seconds = float(about.get("format", {}).get("duration") or LONGEST)
        if not streams & {"audio", "video"}:
            raise ValueError("This recording cannot be opened. Save it as MP4 or MP3 and try again.")
        if seconds > LONGEST:
            raise ValueError(f"The recording is too long. The limit is {LONGEST // 60} minutes.")
        lines, ffmpeg = [], ["ffmpeg", "-v", "error", "-threads", "2", *source, "-t", str(LONGEST)]
        film_has_pictures = kind(name) == "video" and "video" in streams
        if film_has_pictures:
            gap = every(seconds)
            # The red square: the model refuses pictures without any colour, and most CCTV has none.
            _run(*ffmpeg, "-map", "0:v:0", "-vf", f"setpts=PTS-STARTPTS,select='gte(t,selected_n*{gap})',scale=640:-2,drawbox=w=6:h=6:color=red:t=fill",
                 "-fps_mode", "vfr", "-pix_fmt", "yuvj420p", "-q:v", "3", f"{tmp}/%04d.jpg")
            lines += _seen(ai, [(n * gap, p.read_bytes()) for n, p in enumerate(sorted(Path(tmp).glob("*.jpg")))])
        if "audio" in streams:
            _run(*ffmpeg, "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-b:a", "32k", f"{tmp}/sound.mp3")
            said = "Heard: " if film_has_pictures else ""
            lines += [(int(at), said + text) for at, text in ai.hear("reading the sound", (Path(tmp) / "sound.mp3").read_bytes())]
    if not lines:
        raise ValueError("The AI saw and heard nothing in this recording. Write the lines yourself.")
    return "\n".join(f"[{s // 60:02d}:{s % 60:02d}] {' '.join(text.split())}" for s, text in sorted(lines, key=lambda line: line[0]))


def _seen(ai, frames: list[tuple[int, bytes]]) -> list[tuple[int, str]]:
    """Groups share one frame, so that a change between two groups is seen as well."""
    prompt = (Path(__file__).parent / "prompts" / "video.md").read_text("utf-8")
    groups = [frames[n:n + TOGETHER] for n in range(0, max(1, len(frames) - 1), TOGETHER - 1)]

    def look(group):
        return ai.ask("eyes", "reading the pictures", prompt, "The frames follow.", SEEN, pictures=[(f"Second {s}:", p) for s, p in group])["lines"]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(look, groups))
    out = {}
    for n, (group, lines) in enumerate(zip(groups, answers)):
        new = {s for s, _ in (group[1:] if n else group)}
        for line in lines:
            if line["second"] in new and line["text"].strip() and (line["changed"] or line["second"] == 0):
                out.setdefault(line["second"], line["text"])
    return list(out.items())
