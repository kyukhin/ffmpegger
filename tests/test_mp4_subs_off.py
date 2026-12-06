import json
import os
import subprocess

import mp4_subs_off
from tests.test_convert_eng import SRT, needs_ffmpeg


def make_mp4(path, subs=("eng", "rus")):
    """A one-second MP4 as the converter makes them: one audio track, mov_text subtitle tracks, -disposition:s 0."""
    srts = []
    for lang in subs:
        srts.append(str(path) + "." + lang + ".srt")
        with open(srts[-1], "w") as f:
            f.write(SRT)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=5",
           "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000"]
    for s in srts:
        cmd += ["-i", s]
    cmd += ["-map", "0:v", "-map", "1:a"] + sum((["-map", "%d:s" % (i + 2)] for i in range(len(srts))), [])
    cmd += ["-c:v", "libx264", "-c:a", "aac", "-c:s", "mov_text", "-disposition:s", "0", "-t", "1", "-f", "mp4", str(path)]
    for i, lang in enumerate(subs):
        cmd[-3:-3] = ["-metadata:s:s:%d" % i, "language=" + lang]
    subprocess.run(cmd, check=True)


def streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_disposition=default",
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return [(s["codec_type"], s["disposition"]["default"]) for s in json.loads(r.stdout)["streams"]]


@needs_ffmpeg
def test_the_first_subtitle_track_is_switched_off_and_nothing_else(tmp_path):
    mp4 = tmp_path / "m.mp4"
    make_mp4(mp4)
    before = streams(mp4)
    # ffmpeg enables the first subtitle track although -disposition:s 0 was given, the audio track as well
    assert ("subtitle", 1) in before and before.count(("subtitle", 1)) == 1 and ("audio", 1) in before
    size = os.path.getsize(mp4)
    assert mp4_subs_off.clear(str(mp4)) == (2, 1)  # a look changes nothing
    assert streams(mp4) == before
    assert mp4_subs_off.clear(str(mp4), apply=True) == (2, 1)
    after = streams(mp4)
    assert after.count(("subtitle", 1)) == 0 and after.count(("subtitle", 0)) == 2
    assert [s for s in after if s[0] != "subtitle"] == [s for s in before if s[0] != "subtitle"]  # audio and picture as before
    assert os.path.getsize(mp4) == size
    assert mp4_subs_off.clear(str(mp4), apply=True) == (2, 0)  # again: nothing to do
    # still a good file: it decodes to the end, subtitles included
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-map", "0:v", "-map", "0:a", "-f", "null", "-"], check=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-map", "0:s:1", "-f", "srt", "-"],
                       capture_output=True, text=True, check=True)
    assert "Hello" in r.stdout  # a switched-off track is still there to be chosen


@needs_ffmpeg
def test_a_folder_and_a_file_without_subtitles(tmp_path, capsys):
    make_mp4(tmp_path / "a" / "one.mp4") if os.makedirs(tmp_path / "a") is None else None
    make_mp4(tmp_path / "a" / "plain.mp4", subs=())
    assert mp4_subs_off.main([str(tmp_path / "a")]) == 0
    out = capsys.readouterr().out
    assert "would clear" in out and "one.mp4" in out and "plain.mp4" not in out and "2 files, 1 with" in out
    assert mp4_subs_off.main(["--apply", str(tmp_path / "a")]) == 0
    assert "2 files, 1 with" in capsys.readouterr().out and ("subtitle", 1) not in streams(tmp_path / "a" / "one.mp4")
