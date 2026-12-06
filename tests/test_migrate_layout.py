import json
import os

import migrate_layout
from ffmpegger import jobs
from tests.test_convert_eng import touch

TABLE = {"Cartoon.2001": "mult", "Flat.Cartoon.2002": "mult", "Toon.Show": "mult", "Course": "edu"}


def library(tmp_path):
    lib = tmp_path / "lib"
    for rel in ("films/Movie.1999/Movie.mkv", "films/Cartoon.2001/Cartoon.mkv", "films/Loose.2005.mkv", "films/0mult/Flat.Cartoon.2002.mkv",
                "films/0series/Show/s01/a.mkv", "films/0series/Toon.Show/s01/b.mkv", "films/0series/Course/s01/c.mkv",
                "0conv/web/films/Movie.1999.mp4", "0conv/web/films/Cartoon.2001.mp4", "0conv/web/films/Home.Alone/Home.Alone.1600k.mp4",
                "0conv/web/films/0series/Show/s01/a.mp4", "0conv/web/films/0series/Toon.Show/s01/b.mp4",
                "0unsort/0orig/films/0series/Toon.Show/s01/b.mkv"):
        touch(lib / rel)
    return str(lib)


def put(lib, state, name, **job):
    os.makedirs(os.path.join(lib, ".convert", state), exist_ok=True)
    jobs.write(os.path.join(lib, ".convert", state, name + ".json"), dict({"id": name}, **job))


def test_the_plan_sorts_by_the_table_and_leaves_what_is_in_place(tmp_path):
    lib = library(tmp_path)
    moves = dict(migrate_layout.plan(lib, TABLE))
    assert moves["films/Movie.1999"] == "films/0films/Movie.1999"
    assert moves["films/Cartoon.2001"] == "films/0mult/Cartoon.2001"
    assert moves["films/Loose.2005.mkv"] == "films/0films/Loose.2005.mkv"
    assert "films/0mult/Flat.Cartoon.2002.mkv" not in moves  # already in its category folder
    assert moves["films/0series/Toon.Show"] == "films/0multseries/Toon.Show"
    assert moves["films/0series/Course"] == "films/0edu/Course"
    assert "films/0series/Show" not in moves  # an ordinary show stays in 0series
    assert moves["0conv/web/films/Movie.1999.mp4"] == "0conv/web/films/0films/Movie.1999.mp4"
    assert moves["0conv/web/films/Cartoon.2001.mp4"] == "0conv/web/films/0mult/Cartoon.2001.mp4"
    assert moves["0conv/web/films/Home.Alone"] == "0conv/web/films/0films/Home.Alone"
    assert moves["0conv/web/films/0series/Toon.Show"] == "0conv/web/films/0multseries/Toon.Show"
    assert moves["0unsort/0orig/films/0series/Toon.Show"] == "0unsort/0orig/films/0multseries/Toon.Show"  # the links follow


def test_apply_moves_and_rewrites_the_waiting_jobs(tmp_path, capsys):
    lib = library(tmp_path)
    json.dump(TABLE, open(os.path.join(lib, "x.json"), "w"))
    os.makedirs(os.path.join(lib, ".convert"))
    json.dump(TABLE, open(os.path.join(lib, ".convert", "categories.json"), "w"))
    put(lib, "queue", "j1", profile="film-orig", path="0unsort/0web-film/Cartoon.2001.mkv", output="films/Cartoon.2001")
    put(lib, "queue", "j2", profile="web-film", path="0unsort/0web-film/Cartoon.2001.mkv", output="0conv/web/films")
    put(lib, "queue", "j3", profile="web-film", path="0unsort/0web-film/Movie.1999.mkv", output="0conv/web/films")
    put(lib, "held", "j4", profile="web-orig", path="0unsort/0orig/films/0series/Toon.Show/s01", output="films/0series/Toon.Show/s01")
    put(lib, "queue", "j5", profile="web-raw", path="films/0series/Toon.Show/s01", output="0conv/web/films/0series/Toon.Show/s01")
    put(lib, "queue", "j6", profile="web-raw", path="films/0series/Show/s01", output="0conv/web/films/0series/Show/s01")
    assert migrate_layout.main(["--library", lib]) == 0  # a look moves nothing
    assert os.path.exists(os.path.join(lib, "films", "Movie.1999")) and "5 waiting jobs to rewrite" in capsys.readouterr().out
    assert migrate_layout.main(["--library", lib, "--apply"]) == 0
    assert os.path.exists(os.path.join(lib, "films", "0films", "Movie.1999", "Movie.mkv"))
    assert os.path.exists(os.path.join(lib, "films", "0mult", "Cartoon.2001", "Cartoon.mkv"))
    assert os.path.exists(os.path.join(lib, "films", "0multseries", "Toon.Show", "s01", "b.mkv"))
    assert os.path.exists(os.path.join(lib, "0conv", "web", "films", "0mult", "Cartoon.2001.mp4"))
    assert os.path.exists(os.path.join(lib, "0unsort", "0orig", "films", "0multseries", "Toon.Show", "s01", "b.mkv"))
    got = {n: json.load(open(os.path.join(lib, ".convert", s, n + ".json"))) for n, s in
           (("j1", "queue"), ("j2", "queue"), ("j3", "queue"), ("j4", "held"), ("j5", "queue"), ("j6", "queue"))}
    assert got["j1"]["output"] == "films/0mult/Cartoon.2001" and got["j1"]["path"] == "0unsort/0web-film/Cartoon.2001.mkv"
    assert got["j2"]["output"] == "0conv/web/films/0mult" and got["j3"]["output"] == "0conv/web/films/0films"
    assert got["j4"]["path"] == "0unsort/0orig/films/0multseries/Toon.Show/s01" and got["j4"]["output"] == "films/0multseries/Toon.Show/s01"
    assert got["j5"]["path"] == "films/0multseries/Toon.Show/s01" and got["j5"]["output"] == "0conv/web/films/0multseries/Toon.Show/s01"
    assert got["j6"]["path"] == "films/0series/Show/s01"  # an ordinary show: nothing changed
    # A second run finds everything in place
    assert migrate_layout.main(["--library", lib, "--apply"]) == 0
    assert "0 moves" in capsys.readouterr().out.splitlines()[-2]


def test_nothing_moves_while_a_running_job_uses_the_place(tmp_path, capsys):
    lib = library(tmp_path)
    os.makedirs(os.path.join(lib, ".convert"))
    json.dump(TABLE, open(os.path.join(lib, ".convert", "categories.json"), "w"))
    put(lib, "running", "r1", profile="web-raw", path="films/0series/Toon.Show/s01", output="0conv/web/films/0series/Toon.Show/s01")
    assert migrate_layout.main(["--library", lib, "--apply"]) == 1
    assert "a running job uses a place" in capsys.readouterr().out
    assert os.path.exists(os.path.join(lib, "films", "Movie.1999"))  # not even the other moves
