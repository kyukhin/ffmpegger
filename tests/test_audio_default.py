import os
import subprocess

import audio_default
import faststart
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg


def made(tmp_path, ext, audio=("eng", "rus", "ukr")):
    """A made file as the converter leaves it for a show: English audio first and default, one text subtitle track."""
    mkv = make_video(tmp_path / "src.mkv", audio=audio, subs=("eng",), pix_fmt="yuv420p")
    out = str(tmp_path / ("ep." + ext))
    if ext == "mp4":
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mkv, "-map", "0", "-c:v", "copy", "-c:a", "aac", "-c:s", "mov_text", "-f", "mp4", out], check=True)
        ce.fix_subtitle_boxes(out)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mkv, "-map", "0", "-c:v", "copy", "-c:a", "aac", "-c:s", "copy", out], check=True)
    return out


def audio_of(path):
    return [(audio_default.language(s), bool(s["disposition"]["default"])) for s in audio_default.streams(path) if s["codec_type"] == "audio"]


def test_the_plan():
    st = lambda *a: [{"codec_type": "audio", "tags": {"language": l}, "disposition": {"default": d}} for l, d in a]
    assert audio_default.plan(st(("eng", 1), ("rus", 0), ("ukr", 0)), "rus") == [1, 0, 2]
    assert audio_default.plan(st(("rus", 1), ("eng", 0)), "rus") is None                  # already
    assert audio_default.plan(st(("rus", 1), ("eng", 1)), "rus") == [0, 1]                # two defaults: only the first stays
    assert audio_default.plan(st(("eng", 1), ("ukr", 0)), "rus") is None                  # no such track
    assert audio_default.plan(st(("eng", 1), ("rus", 0), ("rus", 0)), "rus") == [1, 0, 2]  # the first of two Russian


@needs_ffmpeg
def test_an_mp4_gets_the_language_first_keeps_every_packet_and_the_ios_settings(tmp_path):
    mp4 = made(tmp_path, "mp4")
    assert audio_of(mp4)[0] == ("eng", True)
    before = audio_default.payload_hashes(mp4)
    assert audio_default.process(mp4, "rus", apply=False)[0] == "ok" and audio_of(mp4)[0] == ("eng", True)  # a look changes nothing
    status, text = audio_default.process(mp4, "rus", apply=True)
    assert status == "done", text
    assert audio_of(mp4) == [("rus", True), ("eng", False), ("ukr", False)]
    assert audio_default.payload_hashes(mp4) == before                      # every packet of every stream, in any order
    assert ce.fix_subtitle_boxes(mp4, apply=False) == [] and not faststart.at_the_end(mp4)
    assert not os.path.exists(mp4 + ".part")
    assert audio_default.process(mp4, "rus", apply=True)[0] == "already"


@needs_ffmpeg
def test_an_mkv_stays_an_mkv_and_a_file_without_the_language_is_left(tmp_path):
    mkv = made(tmp_path, "mkv")
    assert audio_default.process(mkv, "rus", apply=True)[0] == "done"
    assert audio_of(mkv)[0] == ("rus", True) and [d for _, d in audio_of(mkv)].count(True) == 1
    other = made(tmp_path / "x", "mkv", audio=("eng", "ukr"))
    status, text = audio_default.process(other, "rus", apply=True)
    assert status == "already" and "no rus" in text


@needs_ffmpeg
def test_a_copy_that_differs_is_not_taken(tmp_path, monkeypatch):
    mp4 = made(tmp_path, "mp4")
    original = open(mp4, "rb").read()
    monkeypatch.setattr(audio_default, "payload_hashes", lambda p: [("1", "x")] if p.endswith(".part") else [("1", "y")])
    status, text = audio_default.process(mp4, "rus", apply=True)
    assert status == "kept" and "differ" in text
    assert open(mp4, "rb").read() == original and not os.path.exists(mp4 + ".part")
