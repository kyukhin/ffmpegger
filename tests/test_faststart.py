import os
import struct
import subprocess

import pytest

import faststart
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg


def atom(kind, body):
    return struct.pack(">I4s", 8 + len(body), kind) + body


def moov_with(kind, values, fmt):
    """A moov with one track whose stco or co64 holds values."""
    table = struct.pack(">II", 0, len(values)) + b"".join(struct.pack(fmt, v) for v in values)
    return bytearray(atom(b"moov", atom(b"trak", atom(b"mdia", atom(b"minf", atom(b"stbl", atom(kind, table)))))))


def test_the_chunk_offsets_move_by_the_shift_and_a_32_bit_overflow_is_refused():
    buf = moov_with(b"stco", [100, 200, 300], ">I")
    assert faststart.patch_offsets(buf, 1000) == 3
    assert struct.unpack(">3I", bytes(buf[-12:])) == (1100, 1200, 1300)
    wide = moov_with(b"co64", [2**33, 5], ">Q")
    assert faststart.patch_offsets(wide, 7) == 2
    assert struct.unpack(">2Q", bytes(wide[-16:])) == (2**33 + 7, 12)
    with pytest.raises(OverflowError):
        faststart.patch_offsets(moov_with(b"stco", [0xFFFFFFF0], ">I"), 100)


def end_moov_mp4(tmp_path):
    """An mp4 the way -size_target writes it: the moov at the end, mov_text subtitles, the iOS settings of the converter applied."""
    mkv = make_video(tmp_path / "src.mkv", audio=("rus", "eng"), subs=("eng", "rus"), pix_fmt="yuv420p")
    mp4 = str(tmp_path / "light.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mkv, "-map", "0", "-c:v", "copy", "-c:a", "aac", "-c:s", "mov_text", "-f", "mp4", mp4], check=True)
    ce.fix_subtitle_boxes(mp4)
    return mp4


@needs_ffmpeg
def test_the_moov_goes_to_the_front_and_nothing_else_changes(tmp_path):
    mp4 = end_moov_mp4(tmp_path)
    assert faststart.at_the_end(mp4)
    before = faststart.stream_hashes(mp4)
    assert faststart.ios_settings(mp4) == []  # the converter's settings are in
    status, text = faststart.process(mp4, apply=False)
    assert status == "ok" and faststart.at_the_end(mp4)          # a look changes nothing
    status, text = faststart.process(mp4, apply=True)
    assert status == "done", text
    assert not faststart.at_the_end(mp4) and not os.path.exists(mp4 + ".faststart.part")
    assert faststart.stream_hashes(mp4) == before                # every packet of every stream, the subtitles too
    assert faststart.ios_settings(mp4) == []                     # the iOS settings are still there
    assert faststart.process(mp4, apply=True)[0] == "already"


@needs_ffmpeg
def test_a_copy_that_differs_is_not_taken(tmp_path, monkeypatch):
    mp4 = end_moov_mp4(tmp_path)
    original = open(mp4, "rb").read()
    monkeypatch.setattr(faststart, "stream_hashes", lambda p: ["x"] if p.endswith(".part") else ["y"])
    status, text = faststart.process(mp4, apply=True)
    assert status == "kept" and "differ" in text
    assert open(mp4, "rb").read() == original and not os.path.exists(mp4 + ".faststart.part")
