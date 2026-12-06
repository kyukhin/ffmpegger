import json
import os

import enqueue
import film_web
from ffmpegger import jobs
from tests.test_convert_eng import touch
from tests.test_film_web import NAMES, library


def test_the_plan_for_film_orig(tmp_path):
    lib = library(tmp_path)
    touch(os.path.join(lib, "films", "Soul.2020", "Soul.2020.mp4"))  # replaced already: the mp4 is next to the source
    can = lambda p: not p.endswith("Cars.2.2011.mkv")  # the picture of this one cannot be copied (HDR, HEVC)
    rows = {rel: (name, state) for rel, name, state in film_web.plan(lib, NAMES, profile="film-orig", copyable=can)}
    assert rows["films/Soul.2020/Soul.mkv"] == ("Soul.2020", "mp4 there")
    assert rows["films/0mult/Cars.2.2011.mkv"] == ("Cars.2.2011", "not copyable")
    assert rows["films/Shrek.2.2004/Shrek.2.mkv"] == ("Shrek.2.2004", "queue")
    assert rows["films/The.Martian.2015.Extended.mkv"] == ("The.Martian.2015", "queue")
    assert rows["films/The.Hobbit/The.Hobbit.Two.mkv"][1].startswith("left alone")
    # The light version is another thing: nothing of it is there, so the web-film plan queues Soul still
    light = {rel: state for rel, _, state in film_web.plan(lib, NAMES, copyable=can)}
    assert light["films/Soul.2020/Soul.mkv"] == "queue" and light["films/0mult/Cars.2.2011.mkv"] == "queue"


def test_film_orig_writes_next_to_the_source(tmp_path, monkeypatch):
    lib = library(tmp_path)
    names = tmp_path / "names.json"
    names.write_text(json.dumps(NAMES))
    monkeypatch.setattr(film_web, "can_copy", lambda p: True)
    real = os.path.join(os.path.dirname(os.path.realpath(film_web.__file__)), "profiles.json")
    monkeypatch.setattr(enqueue, "HERE", os.path.dirname(real))

    def queue(only):
        assert film_web.main(["--library", lib, "--names", str(names), "--profile", "film-orig", "--only", only,
                              "--apply"]) == 0
        return [j for _, j in jobs.listing(lib, "queue")]

    [job] = queue("Shrek.2")
    assert job["profile"] == "film-orig" and job["path"] == "0unsort/0web-film/Shrek.2.2004.mkv"
    assert job["output"] == "films/Shrek.2.2004"  # the folder of the source: the mp4 takes the mkv's place
    assert "--video_copy" in job["args"] and not any(a.startswith("--name_suffix") for a in job["args"])
    # A source straight in films/ and one in 0mult/ keep their own folders
    outputs = {j["path"].split("/")[-1]: j["output"] for j in queue("Martian") + queue("Cars.1")}
    assert outputs["The.Martian.2015.mkv"] == "films" and outputs["Cars.1.2006.mkv"] == "films/0mult"
