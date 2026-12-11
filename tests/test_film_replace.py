import os
import subprocess

import film_replace
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg


def film(tmp_path, audio=("rus", "eng"), subs=("eng",)):
    """films/Shrek.2.2004/Shrek.2.mkv, hard-linked as the torrent keeps it in 0unsort, and the mp4 that film-orig makes for it."""
    lib = tmp_path / "lib"
    mkv = make_video(lib / "films" / "Shrek.2.2004" / "Shrek.2.mkv", audio=audio, subs=subs, pix_fmt="yuv420p")
    os.makedirs(lib / "0unsort" / "Shrek.2.2004.BluRay")
    os.link(mkv, str(lib / "0unsort" / "Shrek.2.2004.BluRay" / "Shrek.2.mkv"))
    out = str(lib / "films" / "Shrek.2.2004")
    assert ce.main(["-d", mkv, "-o", out, "-q", "30", "--video_copy"]) == 0
    os.rename(os.path.join(out, "Shrek.2.mp4"), os.path.join(out, "Shrek.2.2004.mp4"))  # the name film_web.py gives
    return str(lib), mkv, os.path.join(out, "Shrek.2.2004.mp4")


def test_a_missing_language_is_the_same_as_und():
    assert film_replace.language({}) == film_replace.language({"tags": {"language": "und"}}) == "und"
    assert film_replace.language({"tags": {"language": ""}}) == "und"
    assert film_replace.language({"tags": {"language": "ENG"}}) == "eng"
    assert film_replace.language({"tags": {"language": "rus"}}) != film_replace.language({})


def test_only_a_repeated_dts_warning_is_forgiven_at_the_end_of_the_file():
    warn = "[mp4 @ 0x1] Application provided invalid, non monotonically increasing dts to muxer in stream 0: 479 >= 479\nLast message repeated 1 times\n"
    assert film_replace.real_errors(warn) == []
    # A chapter reference to a track the mp4 does not have is a warning of the reader too: the picture and sound play
    assert film_replace.real_errors("[mov,mp4,m4a,3gp,3g2,mj2 @ 0x3] Referenced QT chapter track not found\n") == []
    bad = warn + "[h264 @ 0x2] error while decoding MB 16 14, bytestream 472010\n"
    assert film_replace.real_errors(bad) == ["[h264 @ 0x2] error while decoding MB 16 14, bytestream 472010"]


@needs_ffmpeg
def test_a_good_mp4_replaces_the_mkv_and_every_link_of_it(tmp_path, capsys):
    lib, mkv, mp4 = film(tmp_path)
    torrent = os.path.join(lib, "0unsort", "Shrek.2.2004.BluRay", "Shrek.2.mkv")
    assert film_replace.verify(mkv, mp4) == []
    assert film_replace.main(["--library", lib]) == 0  # a look removes nothing
    assert "OK" in capsys.readouterr().out and os.path.exists(mkv) and os.path.exists(torrent)
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    out = capsys.readouterr().out
    assert "REMOVED" in out and "2 links" in out
    assert not os.path.exists(mkv) and not os.path.exists(torrent) and os.path.exists(mp4)
    assert "Shrek.2.2004" in open(os.path.join(lib, film_replace.LOG)).read()
    # Again: the mp4 is the film now, there is nothing to replace
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    assert "nothing to do" in capsys.readouterr().out and os.path.exists(mp4)


@needs_ffmpeg
def test_nothing_is_removed_unless_the_mp4_is_right(tmp_path, capsys):
    lib, mkv, mp4 = film(tmp_path)
    good = open(mp4, "rb").read()
    # A conversion cut short: the beginning plays, the end does not
    with open(mp4, "wb") as f:
        f.write(good[: len(good) // 2])
    assert film_replace.verify(mkv, mp4)
    # One audio track less
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mkv, "-map", "0:v", "-map", "0:a:0", "-c", "copy", "-f", "mp4", mp4 + ".x"], check=True)
    os.replace(mp4 + ".x", mp4)
    why = film_replace.verify(mkv, mp4)
    assert any("audio tracks differ" in w for w in why)
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    assert "KEEP" in capsys.readouterr().out and os.path.exists(mkv)
    # No mp4 at all: not a film of this kind yet, left alone
    os.remove(mp4)
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    assert "nothing to do" in capsys.readouterr().out and os.path.exists(mkv)


@needs_ffmpeg
def test_picture_subtitles_or_a_missing_text_track_keep_the_mkv(tmp_path):
    lib, mkv, mp4 = film(tmp_path, subs=("eng", "rus"))
    assert film_replace.verify(mkv, mp4) == []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-map", "0:v", "-map", "0:a", "-map", "0:s:0", "-c", "copy", "-f", "mp4", mp4 + ".x"], check=True)
    os.replace(mp4 + ".x", mp4)
    assert any("text subtitles" in w for w in film_replace.verify(mkv, mp4))
