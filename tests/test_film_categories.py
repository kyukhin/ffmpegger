import os

import enqueue
import film_web
from ffmpegger import jobs
from tests.test_convert_eng import touch


def library(tmp_path):
    lib = tmp_path / "lib"
    for rel in ("0films/Matrix.1999/The_Matrix.mkv", "0films/Flat.2001.mkv", "0mult/Shrek.2.2004/Shrek.2.mkv",
                "0mult/Cars.1.2006.mkv", "0series/Show/s01/Show.S01E01.mkv", "0edu/Course/s01/Course.S01E01.mkv",
                "0multseries/Cartoon/s01/Cartoon.S01E01.mkv"):
        touch(lib / "films" / rel)
    return str(lib)


def test_films_in_category_folders_are_named_and_sorted_by_their_category(tmp_path):
    lib = library(tmp_path)
    rows = {rel: (name, state) for rel, name, state in film_web.plan(lib, {}, probe=lambda p: False)}
    assert rows["films/0films/Matrix.1999/The_Matrix.mkv"] == ("Matrix.1999", "queue")  # the folder's name
    assert rows["films/0films/Flat.2001.mkv"] == ("Flat.2001", "queue")  # a file straight in a category keeps its own
    assert rows["films/0mult/Shrek.2.2004/Shrek.2.mkv"] == ("Shrek.2.2004", "queue")
    assert rows["films/0mult/Cars.1.2006.mkv"] == ("Cars.1.2006", "queue")
    assert len(rows) == 4  # no show of 0series, 0multseries or 0edu is taken for a film
    assert film_web.category_of("films/0mult/Cars.1.2006.mkv") == "0mult"
    assert film_web.category_of("films/0films/Matrix.1999/The_Matrix.mkv") == "0films"
    assert film_web.category_of("films/Old.2001/Old.mkv") == "" and film_web.web_out("films/Old.2001/Old.mkv") == "0conv/web/films"
    assert film_web.web_out("films/0mult/Cars.1.2006.mkv") == "0conv/web/films/0mult"


def test_the_light_version_goes_to_the_web_folder_of_the_category_and_is_done_there(tmp_path, monkeypatch):
    lib = library(tmp_path)
    real = os.path.join(os.path.dirname(os.path.realpath(film_web.__file__)), "profiles.json")
    monkeypatch.setattr(enqueue, "HERE", os.path.dirname(real))
    assert film_web.main(["--library", lib, "--only", "Shrek", "--apply"]) == 0
    [job] = [j for _, j in jobs.listing(lib, "queue")]
    assert job["output"] == "0conv/web/films/0mult" and job["path"] == "0unsort/0web-film/Shrek.2.2004.mkv"
    # Made: it is there in the folder of its category, not in another
    touch(os.path.join(lib, "0conv", "web", "films", "0mult", "Cars.1.2006.mp4"))
    rows = {name: state for _, name, state in film_web.plan(lib, {}, probe=lambda p: False)}
    assert rows["Cars.1.2006"] == "flat" and rows["Matrix.1999"] == "queue"
    touch(os.path.join(lib, "0conv", "web", "films", "Matrix.1999.mp4"))  # in the root: not where the category wants it
    assert {name: state for _, name, state in film_web.plan(lib, {}, probe=lambda p: False)}["Matrix.1999"] == "queue"
