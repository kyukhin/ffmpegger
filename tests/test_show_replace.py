import os
import subprocess

import film_replace
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import make_video, needs_ffmpeg


def season(tmp_path, episodes=("Show.S01E01", "Show.S01E02"), convert=("Show.S01E01",)):
    """films/0series/Show/s01 with mkv episodes, each hard-linked as the torrent keeps it in 0unsort; the converted ones have their
    mp4 next to the mkv, made as an in-place profile does it: from hard links in 0unsort/0orig, results into the season."""
    lib = tmp_path / "lib"
    folder = lib / "films" / "0series" / "Show" / "s01"
    stage = lib / "0unsort" / "0orig" / "films" / "0series" / "Show" / "s01"
    os.makedirs(stage)
    torrent = lib / "0unsort" / "Show.S01.WEB-DL"
    os.makedirs(torrent)
    for e in episodes:
        mkv = make_video(folder / (e + ".mkv"), audio=("rus", "eng"), subs=("eng",), pix_fmt="yuv420p")
        os.link(mkv, str(torrent / (e + ".mkv")))
        if e in convert:
            os.link(mkv, str(stage / (e + ".mkv")))
    assert ce.main(["-d", str(stage), "-o", str(folder), "-q", "30", "--video_copy", "-f"]) == 0
    return str(lib), str(folder), str(torrent), str(stage)


@needs_ffmpeg
def test_an_episode_with_its_mp4_is_replaced_with_every_link_the_others_stay(tmp_path, capsys):
    lib, folder, torrent, stage = season(tmp_path)
    capsys.readouterr()  # what the converter printed while the season was made
    assert sorted(os.listdir(folder)) == ["Show.S01E01.mkv", "Show.S01E01.mp4", "Show.S01E02.mkv"]
    assert film_replace.main(["--library", lib, "--scope", "shows"]) == 0  # a look removes nothing
    out = capsys.readouterr().out
    assert out.count("OK") == 1 and "Show.S01E01.mkv" in out and "3 links" in out
    assert os.path.exists(os.path.join(folder, "Show.S01E01.mkv"))
    assert film_replace.main(["--library", lib, "--scope", "shows", "--delete", "--container", "mp4"]) == 0
    assert "REMOVED" in capsys.readouterr().out
    # The mkv of the converted episode, its torrent link and its staging link are gone; the mp4 is the episode now
    assert sorted(os.listdir(folder)) == ["Show.S01E01.mp4", "Show.S01E02.mkv"]
    assert os.listdir(torrent) == ["Show.S01E02.mkv"] and os.listdir(stage) == []
    assert "Show.S01E01" in open(os.path.join(lib, film_replace.LOG)).read()
    # The episode not converted yet is left alone, and a second pass has nothing to do
    assert film_replace.main(["--library", lib, "--scope", "shows", "--delete", "--container", "mp4"]) == 0
    assert "nothing to do" in capsys.readouterr().out and os.path.exists(os.path.join(folder, "Show.S01E02.mkv"))


@needs_ffmpeg
def test_a_bad_episode_mp4_keeps_its_mkv_and_scope_films_does_not_see_shows(tmp_path, capsys):
    lib, folder, torrent, stage = season(tmp_path)
    capsys.readouterr()
    mp4 = os.path.join(folder, "Show.S01E01.mp4")
    good = open(mp4, "rb").read()
    with open(mp4, "wb") as f:
        f.write(good[: len(good) // 2])  # a conversion cut short
    assert film_replace.main(["--library", lib, "--scope", "shows", "--delete", "--container", "mp4"]) == 0
    assert "KEEP" in capsys.readouterr().out and os.path.exists(os.path.join(folder, "Show.S01E01.mkv"))
    assert film_replace.main(["--library", lib, "--scope", "films", "--delete", "--container", "mp4"]) == 0
    assert "nothing to do" in capsys.readouterr().out


@needs_ffmpeg
def test_a_show_in_the_other_series_folders_and_an_odd_name(tmp_path):
    lib = tmp_path / "lib"
    for cat in ("0multseries", "0edu"):
        folder = lib / "films" / cat / "Course" / "s01"
        mkv = make_video(folder / "Course.S01E01.1080p.WEB-DL.mkv", audio=("eng",), subs=(), pix_fmt="yuv420p")
        stage = lib / "0unsort" / "0orig" / "films" / cat / "Course" / "s01"
        os.makedirs(stage)
        os.link(mkv, str(stage / os.path.basename(mkv)))
        assert ce.main(["-d", str(stage), "-o", str(folder), "-q", "30", "--video_copy", "-f"]) == 0
    pairs = film_replace.show_pairs(str(lib))
    assert len(pairs) == 2 and all(p[2].endswith("Course.S01E01.mp4") for p in pairs)  # the converter's cleaned name is found
