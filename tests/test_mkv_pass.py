import os
import subprocess

import mkv_pass
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg


def episode(tmp_path, audio=("rus", "eng"), subs=("eng", "rus")):
    """films/0series/Show/s01/Show.S01E01.mp4 made by the in-place conversion of an mkv that is gone (as after film_replace.py)."""
    lib = tmp_path / "lib"
    mkv = make_video(lib / "films" / "0series" / "Show" / "s01" / "Show.S01E01.mkv", audio=audio, subs=subs, pix_fmt="yuv420p")
    out = os.path.dirname(mkv)
    assert ce.main(["-d", mkv, "-o", out, "-q", "30", "--video_copy"]) == 0
    os.remove(mkv)
    return str(lib), os.path.join(out, "Show.S01E01.mp4")


def tracks(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name:stream_tags=language", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return sorted(r.stdout.split())


@needs_ffmpeg
def test_the_mp4_becomes_an_mkv_with_the_same_streams(tmp_path):
    lib, mp4 = episode(tmp_path)
    assert mkv_pass.candidates(lib) == [mp4]
    before = tracks(mp4)
    status, text = mkv_pass.process(lib, mp4, delete=True, full=True)
    assert status == "removed", text
    mkv = mp4[:-4] + ".mkv"
    assert os.path.exists(mkv) and not os.path.exists(mp4) and not os.path.exists(mkv + ".part")
    after = tracks(mkv)
    # Picture and audio are the same, the mov_text tracks became text subtitles of the same languages
    plain = lambda ts: sorted(t.replace(",video,und", ",video") for t in ts if "subrip" not in t and "mov_text" not in t)  # und = no language tag
    assert plain(after) == plain(before)
    assert sorted(t.split(",")[2] for t in after if "subrip" in t) == sorted(t.split(",")[2] for t in before if "mov_text" in t)
    assert mkv_pass.candidates(lib) == []


def test_no_language_tag_and_und_are_the_same_label():
    mp4 = {"streams": [{"codec_type": "audio", "tags": {"language": "und", "title": "Dub"}}, {"codec_type": "subtitle", "tags": {"language": "eng"}}]}
    mkv = {"streams": [{"codec_type": "audio", "tags": {"title": "Dub"}}, {"codec_type": "subtitle", "tags": {"language": "eng"}}]}
    assert mkv_pass.track_labels(mp4, "audio") == mkv_pass.track_labels(mkv, "audio")
    assert mkv_pass.track_labels(mp4, "subtitle") == mkv_pass.track_labels(mkv, "subtitle")
    mkv["streams"][0]["tags"]["language"] = "rus"
    assert mkv_pass.track_labels(mp4, "audio") != mkv_pass.track_labels(mkv, "audio")


@needs_ffmpeg
def test_a_look_changes_nothing_and_a_source_beside_or_a_job_blocks_it(tmp_path):
    lib, mp4 = episode(tmp_path)
    status, text = mkv_pass.process(lib, mp4, delete=False, full=False)
    assert status == "ok" and os.path.exists(mp4) and not os.path.exists(mp4[:-4] + ".mkv")
    # A job that reads the folder
    status, text = mkv_pass.process(lib, mp4, delete=True, full=True, pending={"films/0series/Show/s01"})
    assert status == "blocked" and os.path.exists(mp4)
    # The mkv source of the same name is still there: film_replace.py has not done its work, the pass leaves it
    open(mp4[:-4] + ".mkv", "wb").close()
    assert mkv_pass.candidates(lib) == []


@needs_ffmpeg
def test_a_changed_mkv_is_not_taken(tmp_path, monkeypatch):
    lib, mp4 = episode(tmp_path)
    monkeypatch.setattr(mkv_pass, "packet_hashes", lambda p: ["x"] if p.endswith(".part") else ["y"])
    status, text = mkv_pass.process(lib, mp4, delete=True, full=True)
    assert status == "kept" and "differ" in text
    assert os.path.exists(mp4) and not os.path.exists(mp4[:-4] + ".mkv") and not os.path.exists(mp4[:-4] + ".mkv.part")
