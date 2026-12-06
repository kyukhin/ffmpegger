import os

import enqueue
from ffmpegger import jobs
from tests.test_convert_eng import touch


def jobs_of(lib):
    return [j for _, j in jobs.listing(lib, "queue")]


def test_a_season_is_queued_through_hard_links_and_lands_in_its_own_folder(tmp_path):
    lib = str(tmp_path / "lib")
    season = os.path.join(lib, "films", "0series", "Show", "s01")
    for name in ("Show.S01E01.mkv", "Show.S01E02.mkv", "Show.S01E03.mp4", "Show.S01E04.mkv.part", "notes.txt"):
        touch(os.path.join(season, name))
    assert enqueue.main(["--library", lib, "--profile", "web-orig", season]) == 0
    [job] = jobs_of(lib)
    assert job["path"] == "0unsort/0orig/films/0series/Show/s01"  # the links, not the season: the converter skips its own output
    assert job["output"] == "films/0series/Show/s01"  # next to the mkv
    assert "--video_copy" in job["args"] and not any(a.startswith("--name_suffix") for a in job["args"])
    stage = os.path.join(lib, "0unsort", "0orig", "films", "0series", "Show", "s01")
    assert sorted(os.listdir(stage)) == ["Show.S01E01.mkv", "Show.S01E02.mkv"]  # no mp4 (already one), no .part, no text
    for name in os.listdir(stage):
        assert os.path.samefile(os.path.join(stage, name), os.path.join(season, name))  # a link: no room taken
    # The same season again is not queued twice
    assert enqueue.main(["--library", lib, "--profile", "web-orig", season]) == 0
    assert len(jobs_of(lib)) == 1


def test_a_single_file_and_a_folder_of_subfolders(tmp_path):
    lib = str(tmp_path / "lib")
    film = touch(os.path.join(lib, "films", "0films", "Film.2001", "Film.mkv"))
    assert enqueue.main(["--library", lib, "--profile", "web-orig", film]) == 0
    [job] = jobs_of(lib)
    assert job["path"] == "0unsort/0orig/films/0films/Film.2001/Film.mkv" and job["output"] == "films/0films/Film.2001"
    assert os.path.samefile(os.path.join(lib, job["path"]), film)
    # A show given whole: the seasons stay seasons inside the links
    touch(os.path.join(lib, "films", "0series", "Show", "s01", "a.mkv"))
    touch(os.path.join(lib, "films", "0series", "Show", "s02", "b.mkv"))
    assert enqueue.main(["--library", lib, "--profile", "web-orig", os.path.join(lib, "films", "0series", "Show")]) == 0
    stage = os.path.join(lib, "0unsort", "0orig", "films", "0series", "Show")
    assert sorted(os.listdir(stage)) == ["s01", "s02"] and os.listdir(os.path.join(stage, "s02")) == ["b.mkv"]


def test_nothing_to_replace_queues_nothing_and_light_profiles_are_as_before(tmp_path):
    lib = str(tmp_path / "lib")
    only_mp4 = os.path.join(lib, "films", "0series", "Show", "s01")
    touch(os.path.join(only_mp4, "Show.S01E01.mp4"))
    assert enqueue.main(["--library", lib, "--profile", "web-orig", only_mp4]) == 0
    assert jobs_of(lib) == []
    # web-raw is not in place: the season itself, the results in the web tree
    assert enqueue.main(["--library", lib, "--profile", "web-raw", only_mp4]) == 0
    [job] = jobs_of(lib)
    assert job["path"] == "films/0series/Show/s01" and job["output"] == "0conv/web/films/0series/Show/s01"
