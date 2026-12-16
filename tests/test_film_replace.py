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


@needs_ffmpeg
def test_the_result_is_an_mkv_by_default(tmp_path, capsys):
    lib, mkv, mp4 = film(tmp_path)
    torrent = os.path.join(lib, "0unsort", "Shrek.2.2004.BluRay", "Shrek.2.mkv")
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    out = capsys.readouterr().out
    assert "REMOVED" in out and "an mkv" in out
    final = mp4[:-4] + ".mkv"
    assert os.path.exists(final) and not os.path.exists(mp4) and not os.path.exists(mkv) and not os.path.exists(torrent)
    assert not os.path.exists(final + ".part") and ".mkv" in open(os.path.join(lib, film_replace.LOG)).read()
    # Done: the mkv is the film now, nothing is left to replace
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    assert "nothing to do" in capsys.readouterr().out and os.path.exists(final)


@needs_ffmpeg
def test_an_mkv_that_fails_its_check_leaves_the_source_and_the_mp4(tmp_path, monkeypatch, capsys):
    import mkv_pass
    lib, mkv, mp4 = film(tmp_path)
    monkeypatch.setattr(mkv_pass, "check", lambda a, b, full=True: ["the packets of the video or audio differ"])
    assert film_replace.main(["--library", lib, "--delete"]) == 0
    assert "KEEP" in capsys.readouterr().out
    assert os.path.exists(mkv) and os.path.exists(mp4)
    assert not os.path.exists(mp4[:-4] + ".mkv") and not os.path.exists(mp4[:-4] + ".mkv.part")


def test_a_missing_language_is_the_same_as_und():
    assert film_replace.language({}) == film_replace.language({"tags": {"language": "und"}}) == "und"
    assert film_replace.language({"tags": {"language": ""}}) == "und"
    assert film_replace.language({"tags": {"language": "ENG"}}) == "eng"
    assert film_replace.language({"tags": {"language": "rus"}}) != film_replace.language({})


def test_the_same_picture_in_square_pixels_has_the_same_size():
    avi = {"width": 720, "height": 400, "sample_aspect_ratio": "80:81"}   # stored squeezed, shown 16:9
    mp4 = {"width": 712, "height": 400, "sample_aspect_ratio": "1:1"}     # the converter made the pixels square
    assert film_replace.same_picture_size(avi, mp4)
    assert film_replace.same_picture_size({"width": 1920, "height": 1080}, {"width": 1920, "height": 1080, "sample_aspect_ratio": "N/A"})
    # A real difference is still caught: another height, or a picture 5% narrower
    assert not film_replace.same_picture_size(avi, {"width": 712, "height": 480, "sample_aspect_ratio": "1:1"})
    assert not film_replace.same_picture_size({"width": 1920, "height": 1080}, {"width": 1824, "height": 1080})


def test_a_layout_with_heights_is_expected_folded_in_the_mp4():
    mkv = {"streams": [{"codec_type": "audio", "codec_name": "eac3", "channels": 8, "channel_layout": "5.1.2", "tags": {"language": "eng"}},
                       {"codec_type": "audio", "codec_name": "ac3", "channels": 6, "channel_layout": "5.1(side)", "tags": {"language": "rus"}}]}
    mp4 = {"streams": [{"codec_type": "audio", "codec_name": "aac", "channels": 6, "tags": {"language": "eng"}},
                       {"codec_type": "audio", "codec_name": "aac", "channels": 6, "tags": {"language": "rus"}}]}
    assert film_replace.audio_tracks(mkv, fold=True) == film_replace.audio_tracks(mp4) == [("eng", 6), ("rus", 6)]
    # Without the fold the 8 channels would be a difference, and a lost channel in an ordinary track still is one
    assert film_replace.audio_tracks(mkv) != film_replace.audio_tracks(mp4)
    mp4["streams"][1]["channels"] = 2
    assert film_replace.audio_tracks(mkv, fold=True) != film_replace.audio_tracks(mp4)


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
    assert film_replace.main(["--library", lib, "--delete", "--container", "mp4"]) == 0
    out = capsys.readouterr().out
    assert "REMOVED" in out and "2 links" in out
    assert not os.path.exists(mkv) and not os.path.exists(torrent) and os.path.exists(mp4)
    assert "Shrek.2.2004" in open(os.path.join(lib, film_replace.LOG)).read()
    # Again: the mp4 is the film now, there is nothing to replace
    assert film_replace.main(["--library", lib, "--delete", "--container", "mp4"]) == 0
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
    assert film_replace.main(["--library", lib, "--delete", "--container", "mp4"]) == 0
    assert "KEEP" in capsys.readouterr().out and os.path.exists(mkv)
    # No mp4 at all: not a film of this kind yet, left alone
    os.remove(mp4)
    assert film_replace.main(["--library", lib, "--delete", "--container", "mp4"]) == 0
    assert "nothing to do" in capsys.readouterr().out and os.path.exists(mkv)


@needs_ffmpeg
def test_picture_subtitles_or_a_missing_text_track_keep_the_mkv(tmp_path):
    lib, mkv, mp4 = film(tmp_path, subs=("eng", "rus"))
    assert film_replace.verify(mkv, mp4) == []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-map", "0:v", "-map", "0:a", "-map", "0:s:0", "-c", "copy", "-f", "mp4", mp4 + ".x"], check=True)
    os.replace(mp4 + ".x", mp4)
    assert any("text subtitles" in w for w in film_replace.verify(mkv, mp4))
