import json
import os
import shutil
import subprocess

import pytest

from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg

needs_zscale = pytest.mark.skipif(not (shutil.which("ffmpeg") and ce.has_filters("zscale", "tonemap")),
                                  reason="this ffmpeg has no zscale/tonemap")


def make_hdr(path):
    """The one-second test video again with a 10-bit HEVC picture marked as PQ (HDR10), the tracks as they were."""
    src = make_video(path, audio=("eng",), subs=("eng",))
    hdr = os.path.join(os.path.dirname(src), "hdr", os.path.basename(src))
    os.makedirs(os.path.dirname(hdr))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0", "-c:a", "copy", "-c:s", "copy", "-c:v", "libx265",
                    "-pix_fmt", "yuv420p10le", "-x265-params",
                    "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:log-level=none", hdr], check=True)
    return hdr


def video_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                        "stream=codec_name,pix_fmt,color_transfer,color_primaries,color_space", "-of", "json", path],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["streams"][0]


def test_hdr_is_told_by_the_transfer_function():
    assert ce.is_hdr({"color_transfer": "smpte2084"}) and ce.is_hdr({"color_transfer": "arib-std-b67"})
    assert not ce.is_hdr({"color_transfer": "bt709"}) and not ce.is_hdr({}) and not ce.is_hdr({"color_transfer": None})


@needs_ffmpeg
@needs_zscale
def test_hdr_is_tone_mapped_to_sdr(tmp_path):
    hdr = make_hdr(tmp_path / "m.mkv")
    assert video_of(hdr)["color_transfer"] == "smpte2084"  # a PQ source indeed
    out, report = str(tmp_path / "0out"), str(tmp_path / "r.json")
    assert ce.main(["-d", hdr, "-o", out, "-s", "50", "-r", report]) == 0
    v = video_of(os.path.join(out, "m.mp4"))
    # 8-bit H.264 in the colours of a normal screen, and the file says so
    assert (v["codec_name"], v["pix_fmt"]) == ("h264", "yuv420p")
    assert (v["color_transfer"], v["color_primaries"], v["color_space"]) == ("bt709", "bt709", "bt709")
    assert json.load(open(report))["videos"][0]["hdr"] == "tone-mapped to SDR"
    # A normal video has nothing of the kind
    sdr = make_video(tmp_path / "sdr" / "s.mkv", audio=("eng",), subs=("eng",))
    report2 = str(tmp_path / "r2.json")
    assert ce.main(["-d", sdr, "-o", str(tmp_path / "0sdr"), "-s", "50", "-r", report2]) == 0
    assert "hdr" not in json.load(open(report2))["videos"][0]


@needs_ffmpeg
@needs_zscale
def test_hdr_without_the_filters_is_skipped_with_the_reason(tmp_path, monkeypatch):
    hdr = make_hdr(tmp_path / "m.mkv")
    monkeypatch.setattr(ce, "has_filters", lambda *names: False)
    report = str(tmp_path / "r.json")
    ce.main(["-d", hdr, "-o", str(tmp_path / "0out"), "-s", "50", "-r", report])
    e = json.load(open(report))["videos"][0]
    assert e["status"] == "skipped" and "zscale" in e["reason"]
    assert not os.path.exists(str(tmp_path / "0out" / "m.mp4"))
