"""arrange.py: hardlinks from a download into series/<show>/sNN/, a film flat as films/<title>.<ext>."""

import json
import os

import pytest

import arrange
from ffmpegger import convert_eng as ce
from tests.test_convert_eng import touch


def tree(root):
    return sorted(os.path.relpath(os.path.join(p, f), str(root)) for p, _, fs in os.walk(str(root)) for f in fs)


def test_film_title():
    assert arrange.film_title("Rio.2011.1080p.BluRay.x264.DTS-WiKi.mkv") == "Rio (2011)"
    assert arrange.film_title("Марсианин.2015.Extended.Cut.WEB-DL.2160p.mkv") == "Марсианин (2015)"
    assert arrange.film_title("How to Train Your Dragon 2.mkv") == "How to Train Your Dragon 2"
    assert arrange.film_title("Blade Runner 2049 (2017) [1080p]") == "Blade Runner 2049 (2017)"
    assert arrange.film_title("2001.A.Space.Odyssey.1968.1080p.mkv") == "2001 A Space Odyssey (1968)"
    assert arrange.film_title("2012.2009.BDRip.mkv") == "2012 (2009)"
    assert arrange.safe('Show: "Part 2"?') == "Show   Part 2"


def test_show_pack(tmp_path):
    lib = tmp_path / "lib"
    pack = lib / "0unsort" / "Show.S01-S02.1080p.Rus.Eng"
    e1 = touch(pack / "Season 1" / "Show.S01E01.mkv")
    touch(pack / "Season 1" / "Show.S01E02.mkv")
    touch(pack / "Season 1" / "Show.S01E02.eng.srt")
    touch(pack / "Season 2" / "Show.S02E01.mkv")
    touch(pack / "Subs" / "English" / "Show.S01E01.srt", 100)
    touch(pack / "Subs" / "English SDH" / "Show.S01E01.srt", 120)
    touch(pack / "Subs" / "Rus" / "Show.S01E01.srt")
    touch(pack / "Subs" / "Ukr" / "Show.S01E01.srt")
    touch(pack / "Sample" / "sample.mkv")
    touch(pack / "Extras" / "Making of.mkv")

    r = arrange.arrange(str(lib), str(pack), show="Show")
    assert tree(lib / "series") == [
        "Show/s01/Show.S01E01.en.sdh.srt", "Show/s01/Show.S01E01.en.srt", "Show/s01/Show.S01E01.mkv",
        "Show/s01/Show.S01E01.ru.srt", "Show/s01/Show.S01E02.en.srt", "Show/s01/Show.S01E02.mkv",
        "Show/s02/Show.S02E01.mkv"]
    assert r["folders"] == ["series/Show/s01", "series/Show/s02"]
    assert r["unplaced"] == ["Extras/Making of.mkv"]
    assert os.stat(e1).st_ino == os.stat(str(lib / "series" / "Show" / "s01" / "Show.S01E01.mkv")).st_ino

    # The converter reads the arranged season: full English subtitles, not SDH
    c = ce.parse_args(["-d", str(lib / "series" / "Show" / "s01")])
    v, s = ce.scan_videos(c)
    assert [os.path.basename(e[3]) for e in ce.analyze_episodes(c, v, s)] == \
        ["Show.S01E01.en.srt", "Show.S01E02.en.srt"]

    # Again: nothing new. Another release of S02E01: kept out, reported
    assert arrange.arrange(str(lib), str(pack), show="Show")["placed"] == []
    other = touch(lib / "0unsort" / "Show.S02E01.720p.mkv")
    r = arrange.arrange(str(lib), other, show="Show")
    assert r["placed"] == [] and "s02 has Show.S02E01.mkv" in r["clash"][0]
    # A new season from another torrent joins the same show
    r = arrange.arrange(str(lib), touch(lib / "0unsort" / "S3" / "Show.S03E01.mkv"), show="Show")
    assert r["folders"] == ["series/Show/s03"]
    assert r["where"] == "series/Show"


def test_lectures(tmp_path):
    """Numbered without a season, in two folders, the dub of the second in files of its own."""
    lib = tmp_path / "lib"
    pack = lib / "0unsort" / "Стэнфорд. Лекция Биология"
    touch(pack / "Биология Лекция #2. Эволюция [2010].mkv")
    touch(pack / "Биология Лекция #1. Введение [2010].mkv")
    yt = pack / "Версия для YouTube 2024"
    touch(yt / "1-Introduction.mkv")
    touch(yt / "2-Evolution of Behavior I.mkv")
    touch(yt / "Биология [Нейронка RUS]" / "1-Introduction 1. Введение..mka")
    touch(yt / "Биология [Нейронка RUS]" / "2-Evolution of Behavior I 2. Эволюция поведения I..mka")
    r = arrange.arrange(str(lib), str(pack), show="HBB", series="films/0series")
    assert r["folders"] == ["films/0series/HBB/s01", "films/0series/HBB/s02"] and not r["unplaced"]
    assert tree(lib / "films" / "0series") == [
        "HBB/s01/Биология.Лекция.#1.Введение.2010.mkv", "HBB/s01/Биология.Лекция.#2.Эволюция.2010.mkv",
        "HBB/s02/1-Introduction.mkv", "HBB/s02/1-Introduction.ru.mka",
        "HBB/s02/2-Evolution.of.Behavior.I.mkv", "HBB/s02/2-Evolution.of.Behavior.I.ru.mka"]


def test_film(tmp_path):
    lib = tmp_path / "lib"
    movie = touch(lib / "0unsort" / "Rio.2011.1080p.BluRay.x264.mkv")
    r = arrange.arrange(str(lib), movie, film=True)
    # One video lies flat, named after the film: a folder for one file holds nothing
    assert r["files"] == ["films/Rio.2011.mkv"] and r["folders"] == [] and r["where"] == "films/Rio.2011.mkv"
    folder = lib / "0unsort" / "Big.Fish.2003.1080p"
    touch(folder / "Big.Fish.2003.1080p.mkv")
    touch(folder / "Subs" / "2_English.srt")
    arrange.arrange(str(lib), str(folder), film=True)
    assert tree(lib / "films") == ["Big.Fish.2003.en.srt", "Big.Fish.2003.mkv", "Rio.2011.mkv"]
    again = arrange.arrange(str(lib), movie, film=True)  # the same download once more: there, still ours
    assert again["there"] == ["films/Rio.2011.mkv"] and again["files"] == ["films/Rio.2011.mkv"]


def test_a_film_whose_name_is_taken_is_not_ours(tmp_path):
    lib = tmp_path / "lib"
    touch(lib / "films" / "Rio.2011.mkv")  # another release of it, there before
    movie = touch(lib / "0unsort" / "Rio.2011.720p.WEB.mkv")
    r = arrange.arrange(str(lib), movie, film=True)
    assert r["clash"] == ["films/Rio.2011.mkv"] and r["files"] == [] and r["folders"] == []
    assert arrange.main(["--library", str(lib), "--film", movie]) == 1  # nothing to convert


def test_a_film_of_several_videos_keeps_its_folder(tmp_path):
    lib = tmp_path / "lib"
    pack = lib / "0unsort" / "Trilogy.Pack"
    touch(pack / "Part.One.2001.mkv")
    touch(pack / "Part.Two.2002.mkv")
    r = arrange.arrange(str(lib), str(pack), film=True, title="Trilogy", films="films/0films")
    assert r["folders"] == ["films/0films/Trilogy"] and r["files"] == [] and r["where"] == "films/0films/Trilogy"
    assert tree(lib / "films") == ["0films/Trilogy/Part.One.2001.mkv", "0films/Trilogy/Part.Two.2002.mkv"]


def test_names_lose_release_junk(tmp_path):
    lib = tmp_path / "lib"
    pack = lib / "0unsort" / "Show.S01.1080p.WEB-DL"
    touch(pack / "Show.S01E01.1080p.WEB-DL.Rus.Eng.mkv")
    touch(pack / "Show.S01E02.1080p.WEB-DL.Rus.Eng.mkv")
    touch(pack / "Subs" / "Eng" / "Show.S01E01.1080p.WEB-DL.Rus.Eng.srt")
    # S01E02 is there already under the name it had before names were cleaned: not again
    old = lib / "films" / "0series" / "Show" / "s01" / "Show.S01E02.1080p.WEB-DL.Rus.Eng.mkv"
    os.makedirs(str(old.parent))
    os.link(str(pack / "Show.S01E02.1080p.WEB-DL.Rus.Eng.mkv"), str(old))
    r = arrange.arrange(str(lib), str(pack), show="Show", series="films/0series")
    assert tree(lib / "films") == ["0series/Show/s01/Show.S01E01.en.srt", "0series/Show/s01/Show.S01E01.mkv",
                                   "0series/Show/s01/Show.S01E02.1080p.WEB-DL.Rus.Eng.mkv"]
    assert r["there"] == ["films/0series/Show/s01/Show.S01E02.1080p.WEB-DL.Rus.Eng.mkv"]
    # Lectures of a season with ten and more get leading zeros, so that they sort
    course = lib / "0unsort" / "Course"
    for n in range(1, 11):
        touch(course / ("Лекция #%d. Тема [2010].mkv" % n))
    arrange.arrange(str(lib), str(course), show="Course", series="films/0series")
    assert sorted(os.listdir(str(lib / "films" / "0series" / "Course" / "s01")))[:2] == [
        "Лекция.#01.Тема.2010.mkv", "Лекция.#02.Тема.2010.mkv"]


def test_cli_writes_a_record(tmp_path):
    lib = tmp_path / "lib"
    ep = touch(lib / "0unsort" / "x" / "Show.S01E01.mkv")
    assert arrange.main(["--library", str(lib), "--show", "Show", ep]) == 0
    [name] = os.listdir(str(lib / ".convert" / "arranged"))
    r = json.load(open(str(lib / ".convert" / "arranged" / name)))
    assert r["show"] == "Show" and r["placed"] == ["series/Show/s01/Show.S01E01.mkv"]
    assert arrange.main(["--library", str(lib), "--show", "Show", str(tmp_path)]) == 2  # outside the library
    with pytest.raises(SystemExit):
        arrange.main(["--library", str(lib), ep])  # neither --show nor --film
