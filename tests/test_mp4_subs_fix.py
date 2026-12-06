import hashlib
import json
import os
import struct
import subprocess

import pytest

import mp4_subs_fix
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import SRT, make_video, needs_ffmpeg


def make_mp4(path, subs=("eng", "rus")):
    """A one-second 160x90 MP4 as ffmpeg's muxer makes them: mov_text subtitle tracks with nothing set."""
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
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
    cmd += ["-c:v", "libx264", "-c:a", "aac", "-c:s", "mov_text", "-t", "1", "-f", "mp4", str(path)]
    subprocess.run(cmd, check=True)
    return str(path)


def streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_disposition=default",
                        "-of", "json", path], capture_output=True, text=True, check=True)
    return [(x["codec_type"], x["disposition"]["default"]) for x in json.loads(r.stdout)["streams"]]


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


@needs_ffmpeg
def test_empty_subtitle_boxes_get_the_size_of_the_picture(tmp_path):
    mp4 = make_mp4(tmp_path / "m.mp4")
    size, before = os.path.getsize(mp4), sha(mp4)
    # ffmpeg switches the first subtitle track on although nobody asked
    assert streams(mp4).count(("subtitle", 1)) == 1
    would = ce.fix_subtitle_boxes(mp4, apply=False)
    # Two subtitle tracks, each: the size of the track, the text box with the background; the first one is on
    assert len(would) == 5 and sha(mp4) == before  # a look changes nothing
    boxes = [new for _, _, new in would if len(new) == 12]
    assert len(boxes) == 2
    for new in boxes:
        assert new[:4] == bytes(4)  # the opaque black background becomes transparent
        assert struct.unpack(">hhhh", new[4:]) == (0, 0, 90, 160)  # top, left, bottom, right of the picture
    assert sorted(new for _, _, new in would if len(new) == 8) == [struct.pack(">II", 160 << 16, 90 << 16)] * 2
    assert all(old == bytes(8) or old[:4] == b"\0\0\0\xff" or (len(old) == 3 and old[2] & 1) for _, old, _ in would)
    assert len([n for _, _, n in would if len(n) == 3]) == 1  # the flags: only one track was on
    assert len(ce.fix_subtitle_boxes(mp4)) == 5
    assert os.path.getsize(mp4) == size
    assert [s for s in streams(mp4) if s[0] == "subtitle"] == [("subtitle", 0), ("subtitle", 0)]  # both off, the audio as it was
    assert ("audio", 1) in streams(mp4) and ("video", 1) in streams(mp4)
    assert ce.fix_subtitle_boxes(mp4) == []  # again: nothing to do
    # A good file still: it decodes, and both subtitle tracks are there to be read
    subprocess.run(["ffmpeg", "-v", "error", "-i", mp4, "-map", "0:v", "-map", "0:a", "-f", "null", "-"], check=True)
    for n in (0, 1):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", mp4, "-map", "0:s:%d" % n, "-f", "srt", "-"],
                           capture_output=True, text=True, check=True)
        assert "Hello" in r.stdout


@needs_ffmpeg
def test_a_file_without_subtitles_or_not_an_mp4_is_left_alone(tmp_path):
    bare = make_mp4(tmp_path / "bare.mp4", subs=())
    before = sha(bare)
    assert ce.fix_subtitle_boxes(bare) == [] and sha(bare) == before
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"x" * 100)
    assert ce.fix_subtitle_boxes(str(junk)) == []


@needs_ffmpeg
def test_the_converter_sets_it_on_what_it_makes(tmp_path):
    movie = make_video(tmp_path / "m.mkv", audio=("eng",), subs=("eng", "rus"))
    out = str(tmp_path / "0out")
    assert ce.main(["-d", movie, "-o", out, "-s", "50", "--keep_tracks"]) == 0
    assert ce.fix_subtitle_boxes(os.path.join(out, "m.mp4"), apply=False) == []  # nothing left to fix
    assert ("subtitle", 1) not in streams(os.path.join(out, "m.mp4"))
    # The same through the copy of the picture (8-bit 4:2:0 only)
    movie = make_video(tmp_path / "c.mkv", audio=("eng",), subs=("eng", "rus"), pix_fmt="yuv420p")
    assert ce.main(["-d", movie, "-o", str(tmp_path / "0out2"), "-q", "30", "--video_copy"]) == 0
    assert ce.fix_subtitle_boxes(os.path.join(str(tmp_path / "0out2"), "c.mp4"), apply=False) == []


@needs_ffmpeg
def test_the_script_keeps_the_old_bytes_and_puts_them_back(tmp_path, capsys):
    folder = tmp_path / "lib"
    one, two = make_mp4(folder / "one.mp4"), make_mp4(folder / "sub" / "two.mp4", subs=("eng",))
    plain = make_mp4(folder / "plain.mp4", subs=())
    before = {p: sha(p) for p in (one, two, plain)}
    undo = str(tmp_path / "undo.json")
    assert mp4_subs_fix.main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "would fix" in out and "3 files, 2 with" in out and {p: sha(p) for p in before} == before
    with pytest.raises(SystemExit):
        mp4_subs_fix.main(["--apply", str(folder)])  # no place for the old bytes: no
    assert {p: sha(p) for p in before} == before
    assert mp4_subs_fix.main(["--apply", "--undo", undo, str(folder)]) == 0
    assert sorted(json.load(open(undo))) == sorted([one, two])
    assert sha(plain) == before[plain] and sha(one) != before[one] and sha(two) != before[two]
    assert mp4_subs_fix.main(["--apply", "--undo", undo, str(folder)]) == 0  # again: nothing more changes
    assert "0 with" in capsys.readouterr().out.splitlines()[-1]
    assert mp4_subs_fix.main(["--restore", undo]) == 0
    assert {p: sha(p) for p in before} == before  # every byte as it was
