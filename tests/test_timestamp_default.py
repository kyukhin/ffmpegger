import json
import os

import enqueue
from ffmpegger import jobs
from tests.test_convert_eng import touch


def queued(lib, *extra, profile):
    src = str(touch(os.path.join(lib, "films", "0films", "Film.2001", "Film.2001.mkv")))
    assert enqueue.main(["--library", lib, "--profile", profile, *extra, src]) == 0
    [(_, job)] = jobs.listing(lib, "queue")
    os.remove(jobs.file(lib, "queue", job["id"]))
    return job


def test_the_car_profiles_always_carry_the_clock_and_the_bar(tmp_path):
    lib = str(tmp_path / "lib")
    for profile in ("bmw", "bmw-rus"):
        job = queued(lib, profile=profile)
        assert job["args"].count("--timestamp") == 1 and job["timestamp"] is True
        # The ts label or flag on top of it changes nothing: the flag is there once
        job = queued(lib, "--timestamp", profile=profile)
        assert job["args"].count("--timestamp") == 1 and job["timestamp"] is True


def test_the_other_profiles_have_no_clock_unless_asked(tmp_path):
    lib = str(tmp_path / "lib")
    for profile in ("web", "web-raw", "web-orig", "web-film"):
        job = queued(lib, profile=profile)
        assert "--timestamp" not in job["args"] and job["timestamp"] is False
    job = queued(lib, "--timestamp", profile="web")
    assert job["args"].count("--timestamp") == 1 and job["timestamp"] is True
    assert json.load(open(os.path.join(os.path.dirname(os.path.realpath(enqueue.__file__)), "profiles.json")))["profiles"]["bmw"]["args"][-1] == "--timestamp"
