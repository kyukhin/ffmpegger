import json
import os

import enqueue
import film_web
from ffmpegger import jobs
from tests.test_convert_eng import touch


def library(tmp_path):
    lib = tmp_path / "lib"
    for rel in ("Shrek.2.2004/Shrek.2.mkv", "Coco.2017/Coco.2017.mkv", "Interstellar.2014/Interstellar.m4v",
                "0mult/Cars.1.2006.mkv", "0mult/Cars.2.2011.mkv", "The.Martian.2015.Extended.mkv",
                "The.Hobbit/The.Hobbit.One.mkv", "The.Hobbit/The.Hobbit.Two.mkv", "Home.Alone.1990/Home.Alone.1990.mkv",
                "Soul.2020/Soul.mkv", "Soul.2020/Soul.en.srt", "0series/Show/s01/Show.S01E01.mkv", "Brave.2012/Brave.2012.mkv.part"):
        touch(lib / "films" / rel)
    return str(lib)


NAMES = {"films/The.Martian.2015.Extended.mkv": "The.Martian.2015",
         "films/The.Hobbit/The.Hobbit.One.mkv": "The.Hobbit.1.2012",
         "films/The.Hobbit/The.Hobbit.Two.mkv": None}


def test_names_and_states(tmp_path):
    lib = library(tmp_path)
    touch(os.path.join(lib, "0conv", "web", "films", "Coco.2017.mp4"))
    touch(os.path.join(lib, "0conv", "web", "films", "Home.Alone.1990", "Home.Alone.1990.1600k.mp4"))
    hdr = lambda p: p.endswith("Cars.2.2011.mkv")
    # An HDR film is queued like the rest: the converter tone-maps it
    assert {rel: state for rel, _, state in film_web.plan(lib, NAMES, probe=hdr)}["films/0mult/Cars.2.2011.mkv"] == "queue"
    rows = {rel: (name, state) for rel, name, state in film_web.plan(lib, NAMES, skip_hdr=True, probe=hdr)}
    assert rows["films/Shrek.2.2004/Shrek.2.mkv"] == ("Shrek.2.2004", "queue")  # the folder's name, not the file's
    assert rows["films/Interstellar.2014/Interstellar.m4v"] == ("Interstellar.2014", "queue")
    assert rows["films/0mult/Cars.1.2006.mkv"] == ("Cars.1.2006", "queue")  # 0mult keeps the file's name
    assert rows["films/The.Martian.2015.Extended.mkv"] == ("The.Martian.2015", "queue")
    assert rows["films/The.Hobbit/The.Hobbit.One.mkv"] == ("The.Hobbit.1.2012", "queue")
    assert rows["films/The.Hobbit/The.Hobbit.Two.mkv"][1].startswith("left alone")
    assert rows["films/Coco.2017/Coco.2017.mkv"] == ("Coco.2017", "flat")
    assert rows["films/Home.Alone.1990/Home.Alone.1990.mkv"] == ("Home.Alone.1990", "in a folder")
    assert rows["films/0mult/Cars.2.2011.mkv"] == ("Cars.2.2011", "hdr")
    assert rows["films/Soul.2020/Soul.mkv"] == ("Soul.2020", "queue")  # the subtitle file next to it is not a video
    assert not any("0series" in r or r.endswith(".part") for r in rows)


def test_hdr_in_ffprobes_line():
    assert film_web.hdr_in("smpte2084,\n") and film_web.hdr_in("hevc,smpte2084,") and film_web.hdr_in("arib-std-b67")
    assert not film_web.hdr_in("bt709,\n") and not film_web.hdr_in("") and not film_web.hdr_in("unknown,")


def test_several_videos_without_a_name_are_not_guessed(tmp_path):
    lib = library(tmp_path)
    rows = {rel: state for rel, _, state in film_web.plan(lib, {}, probe=lambda p: False)}
    assert rows["films/The.Hobbit/The.Hobbit.One.mkv"].startswith("several videos")


def test_apply_links_and_queues_flat(tmp_path, monkeypatch):
    lib = library(tmp_path)
    names = tmp_path / "names.json"
    names.write_text(json.dumps(NAMES))
    monkeypatch.setattr(film_web, "is_hdr", lambda p: False)
    # the test's own profiles have no web-film: take the real ones
    real = os.path.join(os.path.dirname(os.path.realpath(film_web.__file__)), "profiles.json")
    monkeypatch.setattr(enqueue, "HERE", os.path.dirname(real))
    args = ["--library", lib, "--names", str(names), "--only", "Shrek"]
    assert film_web.main(args) == 0  # a plan changes nothing
    assert not jobs.listing(lib, "queue") and not os.path.exists(os.path.join(lib, "0unsort"))
    assert film_web.main(args + ["--apply"]) == 0
    [(_, job)] = jobs.listing(lib, "queue")
    assert job["path"] == "0unsort/0web-film/Shrek.2.2004.mkv" and job["profile"] == "web-film"
    assert job["output"] == "0conv/web/films"
    assert "--name_suffix=.{bitrate}" not in job["args"] and "--keep_tracks" in job["args"]
    link = os.path.join(lib, "0unsort", "0web-film", "Shrek.2.2004.mkv")
    assert os.path.samefile(link, os.path.join(lib, "films", "Shrek.2.2004", "Shrek.2.mkv"))  # a hard link, no copy
    assert film_web.main(args + ["--apply"]) == 0  # again: neither linked nor queued twice
    assert len(jobs.listing(lib, "queue")) == 1
