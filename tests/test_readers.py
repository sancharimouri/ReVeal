import subprocess

import pytest

from backend import readers


def record(path, *inputs, seconds=10):
    subprocess.run(["ffmpeg", "-loglevel", "error", *[x for i in inputs for x in ("-f", "lavfi", "-i", i)], "-t", str(seconds), str(path)], check=True)
    return path.read_bytes()


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    grey, tone = "color=gray:s=320x180:r=5", "sine=f=300:r=16000"
    return {"silent.mp4": record(d / "silent.mp4", grey), "spoken.mp4": record(d / "spoken.mp4", grey, tone), "call.mp3": record(d / "call.mp3", tone)}


class Ai:
    """Writes one line for every picture it gets, and hears two sentences."""
    def __init__(self, says=lambda second: f"At {second}\nthe chair is empty."):
        self.batches, self.sounds, self.says = [], [], says

    def ask(self, role, step, system, user, schema, pictures=()):
        seconds = [int(label.split()[1].strip(":")) for label, _ in pictures]
        self.batches.append(seconds)
        assert role == "eyes" and all(p.startswith(b"\xff\xd8") for _, p in pictures)
        return {"lines": [{"second": s, "text": self.says(s)} for s in seconds]}

    def hear(self, step, sound):
        self.sounds.append(sound)
        return [(3.7, "Where were you?"), (8.0, "I had gone for tea.")]


def test_every_frame_is_read_at_its_own_second(clips):
    ai = Ai()
    text = readers.read(ai, "silent.mp4", clips["silent.mp4"])
    assert sorted({s for b in ai.batches for s in b}) == [0, 2, 4, 6, 8] and ai.sounds == []
    assert text.splitlines() == [f"[00:0{s}] At {s} the chair is empty." for s in (0, 2, 4, 6, 8)]


def test_groups_share_one_frame_so_that_a_change_between_them_is_seen(clips, monkeypatch):
    monkeypatch.setattr(readers, "EVERY", 1)
    monkeypatch.setattr(readers, "TOGETHER", 4)
    ai = Ai()
    text = readers.read(ai, "silent.mp4", clips["silent.mp4"])
    assert sorted(ai.batches) == [[0, 1, 2, 3], [3, 4, 5, 6], [6, 7, 8, 9]]
    assert [line[1:6] for line in text.splitlines()] == [f"00:0{s}" for s in range(10)]


def test_only_a_line_that_repeats_the_one_before_it_word_for_word_is_left_out(clips):
    """The clock does not count. The AI is never asked whether something matters: it once left out a whole robbery that way."""
    says = lambda s: f"The clock on the screen shows 12-12-2026 22:41:1{s}. " + ("A person lies on the floor." if s in (4, 6) else "The chair is empty.")
    text = readers.read(Ai(says), "silent.mp4", clips["silent.mp4"])
    assert [line[1:6] for line in text.splitlines()] == ["00:00", "00:04", "00:08"]


def test_a_second_that_was_never_shown_to_the_ai_is_dropped(clips):
    ai = Ai()
    seen = ai.ask
    ai.ask = lambda *a, **k: {"lines": seen(*a, **k)["lines"] + [{"second": 42, "text": "invented"}]}
    assert "invented" not in readers.read(ai, "silent.mp4", clips["silent.mp4"])


def test_a_video_with_sound_is_also_heard_and_the_lines_are_in_order(clips):
    lines = readers.read(Ai(), "spoken.mp4", clips["spoken.mp4"]).splitlines()
    assert lines[2] == "[00:03] Heard: Where were you?" and sorted(lines[-2:]) == ["[00:08] At 8 the chair is empty.", "[00:08] Heard: I had gone for tea."]


def test_a_call_becomes_lines_with_times(clips):
    ai = Ai()
    assert readers.read(ai, "call.mp3", clips["call.mp3"]) == "[00:03] Where were you?\n[00:08] I had gone for tea."
    assert len(ai.sounds) == 1 and ai.batches == []


def test_longer_recordings_are_looked_at_less_often_so_the_cost_has_a_ceiling():
    assert readers.every(50) == 2 and readers.every(600) == 10


@pytest.mark.parametrize("name, data", [("x.mp4", b"not a video"), ("x.mp3", b"#EXTM3U\nfile:///etc/passwd"), ("x.mp4", b"")])
def test_a_file_that_is_no_recording_is_refused_in_plain_words(name, data):
    with pytest.raises(ValueError, match="cannot be opened"):
        readers.read(Ai(), name, data)


def test_a_recording_that_is_too_long_is_refused(clips, monkeypatch):
    monkeypatch.setattr(readers, "LONGEST", 5)
    with pytest.raises(ValueError, match="too long"):
        readers.read(Ai(), "call.mp3", clips["call.mp3"])


def test_nothing_seen_or_heard_is_said_and_not_passed_off_as_a_transcript(clips):
    ai = Ai()
    ai.hear = lambda *a: []
    with pytest.raises(ValueError, match="nothing"):
        readers.read(ai, "call.mp3", clips["call.mp3"])


@pytest.mark.parametrize("text, fine", [("[00:03] A door.\n\n[1:02:03] Shut.", True), ("A door.", False), ("[00:03] A door.\nand more", False), ("  ", False), ("[00:03]", False)])
def test_every_line_needs_a_time(text, fine):
    assert readers.timed(text) is fine


def test_a_picture_becomes_one_passage_for_every_thing_that_is_seen(tmp_path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=1800x900", "-frames:v", "1", str(tmp_path / "door.png")], check=True)
    photo, asked = (tmp_path / "door.png").read_bytes(), []

    class Eyes:
        def ask(self, role, step, system, user, schema, pictures=()):
            asked.extend(pictures)
            assert role == "eyes" and "second" not in str(schema)
            return {"lines": ["The lock is\nbroken.", " ", "A tool lies on the floor."]}
    assert readers.kind("door.PNG") == "photo" and readers.read(Eyes(), "door.png", photo) == "The lock is broken.\n\nA tool lies on the floor."
    assert len(asked) == 1 and asked[0][1].startswith(b"\xff\xd8")


def test_a_file_that_only_pretends_to_be_a_picture_is_refused():
    with pytest.raises(ValueError, match="cannot be opened"):
        readers.read(Ai(), "door.jpg", b"#EXTM3U\nfile:///etc/passwd")
