import json
import os

import enqueue
from ffmpegger import jobs
from tests.test_convert_eng import touch

BASE = ["--series", "films/0series", "--films", "films/0films"]


def run(lib, labels, source):
    assert enqueue.main(["--library", lib, *BASE, "--labels", labels, source]) == 0
    return {(j["profile"]): j for _, j in jobs.listing(lib, "queue")}


def flash_list(lib):
    return json.load(open(os.path.join(lib, ".convert", "flash.json")))


def test_a_film_with_mult_and_web_lands_in_the_cartoons(tmp_path):
    lib = str(tmp_path / "lib")
    src = touch(os.path.join(lib, "0unsort", "Cars.2.2011.1080p.WEB", "Cars.2.2011.1080p.mkv"))
    got = run(lib, "film:Cars.2.2011,mult,web", os.path.dirname(src))
    arranged = os.listdir(os.path.join(lib, "films", "0mult", "Cars.2.2011"))  # arranged by the category
    assert len(arranged) == 1 and arranged[0].endswith(".mkv")
    assert sorted(got) == ["film-orig", "web-film"]
    # The light version flat in the web tree of its category, named by the link: Cars.2.2011.mp4
    assert got["web-film"]["path"] == "0unsort/0web-film/Cars.2.2011.mkv" and got["web-film"]["output"] == "0conv/web/films/0mult"
    # The original next to the mkv, from the same link
    assert got["film-orig"]["path"] == "0unsort/0web-film/Cars.2.2011.mkv" and got["film-orig"]["output"] == "films/0mult/Cars.2.2011"
    assert os.path.samefile(os.path.join(lib, got["web-film"]["path"]), src)


def test_a_plain_film_goes_to_films_and_the_flash_list_and_the_car_get_it(tmp_path):
    lib = str(tmp_path / "lib")
    src = touch(os.path.join(lib, "0unsort", "Film.2001.BluRay", "Film.2001.mkv"))
    got = run(lib, "film:Film.2001,web,flash", os.path.dirname(src))
    assert os.path.exists(os.path.join(lib, "films", "0films", "Film.2001", "Film.2001.mkv"))
    assert sorted(got) == ["bmw", "film-orig", "web-film"]
    assert got["web-film"]["output"] == "0conv/web/films/0films"
    # The car's version where the flash looks for a film, with the clock whatever the labels say
    assert got["bmw"]["output"] == "0conv/bmw/films/Film.2001" and got["bmw"]["timestamp"] is True
    assert got["bmw"]["args"].count("--timestamp") == 1
    assert flash_list(lib) == {"films": ["Film.2001"]}


def test_a_show_with_mult_web_and_flash(tmp_path):
    lib = str(tmp_path / "lib")
    src = touch(os.path.join(lib, "0unsort", "Cartoon.Show.S01", "Cartoon.Show.S01E01.mkv"))
    got = run(lib, "show:Cartoon Show,mult,web,flash", os.path.dirname(src))
    season = "films/0multseries/Cartoon.Show/s01"
    assert os.path.exists(os.path.join(lib, season, "Cartoon.Show.S01E01.mkv"))
    assert sorted(got) == ["bmw", "web-orig", "web-raw"]
    assert got["web-raw"]["path"] == season and got["web-raw"]["output"] == "0conv/web/films/0multseries/Cartoon.Show/s01"
    # The original in place, through hard links of the season
    assert got["web-orig"]["path"] == "0unsort/0orig/" + season and got["web-orig"]["output"] == season
    # The flash holds every show under 0series, a cartoon series too
    assert got["bmw"]["path"] == season and got["bmw"]["output"] == "0conv/bmw/films/0series/Cartoon.Show/s01"
    assert flash_list(lib) == {"shows": ["Cartoon.Show"]}


def test_the_private_table_of_categories_stands_for_the_labels(tmp_path):
    lib = str(tmp_path / "lib")
    os.makedirs(os.path.join(lib, ".convert"))
    json.dump({"Cartoon.Show": "mult", "Course": "edu"}, open(os.path.join(lib, ".convert", "categories.json"), "w"))
    src = touch(os.path.join(lib, "0unsort", "Cartoon.Show.S02", "Cartoon.Show.S02E01.mkv"))
    run(lib, "show:Cartoon Show,web", os.path.dirname(src))  # no mult label: the table knows the show
    assert os.path.exists(os.path.join(lib, "films", "0multseries", "Cartoon.Show", "s02", "Cartoon.Show.S02E01.mkv"))
    src = touch(os.path.join(lib, "0unsort", "Course.L01", "Course.S01E01.mkv"))
    run(lib, "show:Course,web", os.path.dirname(src))
    assert os.path.exists(os.path.join(lib, "films", "0edu", "Course", "s01", "Course.S01E01.mkv"))
    # A show the table does not know is an ordinary one
    src = touch(os.path.join(lib, "0unsort", "Other.S01", "Other.S01E01.mkv"))
    run(lib, "show:Other,web", os.path.dirname(src))
    assert os.path.exists(os.path.join(lib, "films", "0series", "Other", "s01", "Other.S01E01.mkv"))


def test_without_the_new_labels_and_categories_it_is_as_before(tmp_path):
    lib = str(tmp_path / "lib")
    src = touch(os.path.join(lib, "0unsort", "Rio.2011.1080p", "Rio.2011.mkv"))
    # The old layout: films/<Title>, shows in series/ (no --films, no --series)
    assert enqueue.main(["--library", lib, "--labels", "film:Rio.2011,convert:web-film", os.path.dirname(src)]) == 0
    [(_, job)] = jobs.listing(lib, "queue")
    assert os.path.exists(os.path.join(lib, "films", "Rio.2011", "Rio.2011.mkv"))
    assert job["output"] == "0conv/web/films"  # no category: no extra segment
