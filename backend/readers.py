"""Turns a recording into lines with times, and a picture into lines without. The AI only writes a draft: a named person checks every line before it is locked."""
import json
import re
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
         ".ogg": ("audio/ogg", "ogg"), ".opus": ("audio/ogg", "ogg"),
         ".jpg": ("image/jpeg", "jpeg_pipe"), ".jpeg": ("image/jpeg", "jpeg_pipe"), ".png": ("image/png", "png_pipe"), ".webp": ("image/webp", "webp_pipe")}
EVERY = 2           # seconds between two frames
MOST_FRAMES = 60    # a longer recording is looked at less often
LONGEST = 600       # seconds
TOGETHER = 2        # pictures in one question. With more, the model overlooks people and hands
SEEN = obj(lines=[obj(second="integer", text="string")])
SHOWN = obj(lines=["string"])
_RED = "drawbox=w=6:h=6:color=red:t=fill"  # some models refuse pictures without any colour, and most CCTV has none
_CLOCK = re.compile(r"The clock on the screen shows [\d\s:/.-]*\d\.?")


def kind(name: str) -> str | None:
    media = MEDIA.get(Path(name).suffix.lower())
    return media and media[0].split("/")[0].replace("image", "photo")


def every(seconds: float) -> int:
    return max(EVERY, -(-int(seconds) // MOST_FRAMES))


def timed(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    return bool(lines) and all(_STAMP.match(line) for line in lines)


def _run(*command: str) -> bytes:
    try:
        return subprocess.run(command, check=True, capture_output=True, timeout=60).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("This file cannot be opened. Save it as MP4, MP3 or JPG and try again.")


def read(ai, name: str, data: bytes) -> str:
    if kind(name) == "photo":
        return _picture(ai, name, data)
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
            _run(*ffmpeg, "-map", "0:v:0", "-vf", f"setpts=PTS-STARTPTS,select='gte(t,selected_n*{gap})',scale=1280:-2:flags=lanczos,{_RED}",
                 "-fps_mode", "vfr", "-pix_fmt", "yuvj420p", "-q:v", "3", f"{tmp}/%04d.jpg")
            lines += _seen(ai, [(n * gap, p.read_bytes()) for n, p in enumerate(sorted(Path(tmp).glob("*.jpg")))])
        if "audio" in streams:
            _run(*ffmpeg, "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-b:a", "32k", f"{tmp}/sound.mp3")
            said = "Heard: " if film_has_pictures else ""
            lines += [(int(at), said + text) for at, text in ai.hear("reading the sound", (Path(tmp) / "sound.mp3").read_bytes())]
    if not lines:
        raise ValueError("The AI saw and heard nothing in this recording. Write the lines yourself.")
    return "\n".join(f"[{s // 60:02d}:{s % 60:02d}] {' '.join(text.split())}" for s, text in sorted(lines, key=lambda line: line[0]))


def _picture(ai, name: str, data: bytes) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "picture").write_bytes(data)
        _run("ffmpeg", "-v", "error", "-xerror", "-protocol_whitelist", "file", "-f", MEDIA[Path(name).suffix.lower()][1], "-i", f"{tmp}/picture", "-frames:v", "1",
             "-vf", f"scale='min(1600,iw)':-2:flags=lanczos,{_RED}", "-pix_fmt", "yuvj420p", "-q:v", "3", f"{tmp}/small.jpg")
        prompt = (Path(__file__).parent / "prompts" / "picture.md").read_text("utf-8")
        lines = ai.ask("eyes", "reading the picture", prompt, "The photograph follows.", SHOWN, pictures=[("Photograph:", (Path(tmp) / "small.jpg").read_bytes())])["lines"]
    if not (lines := [" ".join(line.split()) for line in lines if line.strip()]):
        raise ValueError("The AI saw nothing in this picture. Write the lines yourself.")
    return "\n\n".join(lines)


def _seen(ai, frames: list[tuple[int, bytes]]) -> list[tuple[int, str]]:
    """Groups share one frame, so that a change between two groups is seen as well."""
    prompt = (Path(__file__).parent / "prompts" / "video.md").read_text("utf-8")
    groups = [frames[n:n + TOGETHER] for n in range(0, max(1, len(frames) - 1), TOGETHER - 1)]

    def look(group):
        return ai.ask("eyes", "reading the pictures", prompt, "The frames follow.", SEEN, pictures=[(f"Second {s}:", p) for s, p in group])["lines"]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(look, groups))
    seen = {}
    for n, (group, lines) in enumerate(zip(groups, answers)):
        new = {s for s, _ in (group[1:] if n else group)}
        for line in lines:
            if line["second"] in new and line["text"].strip():
                seen.setdefault(line["second"], line["text"])
    out, before = [], None
    for second, text in sorted(seen.items()):  # only a word-for-word repeat is left out, whatever the clock shows
        if (now := _CLOCK.sub("", text).split()) != before:
            out.append((second, text))
        before = now
    return out
