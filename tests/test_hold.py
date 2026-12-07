import os

import enqueue
import hold
from ffmpegger import jobs
from tests.test_convert_eng import touch


def listing(lib, state):
    return sorted(j["profile"] + " " + j["path"].split("/")[-1] for _, j in jobs.listing(lib, state))


def test_hold_puts_the_in_place_jobs_aside_and_off_brings_them_back(tmp_path, capsys):
    lib = str(tmp_path / "lib")
    season = os.path.join(lib, "films", "0series", "Show", "s01")
    touch(os.path.join(season, "Show.S01E01.mkv"))
    # One in-place job and one light job are waiting
    assert enqueue.main(["--library", lib, "--profile", "web-orig", season]) == 0
    assert enqueue.main(["--library", lib, "--profile", "web-raw", season]) == 0
    assert len(listing(lib, "queue")) == 2
    assert hold.main(["--library", lib, "on"]) == 0
    assert "1 waiting jobs" in capsys.readouterr().out and hold.is_on(lib)
    assert listing(lib, "queue") == ["web-raw s01"] and listing(lib, "held") == ["web-orig s01"]  # the light one goes on
    # A new in-place job while the hold is on lands in held/, not in the queue, and not twice
    other = os.path.join(lib, "films", "0series", "Other", "s01")
    touch(os.path.join(other, "Other.S01E01.mkv"))
    assert enqueue.main(["--library", lib, "--profile", "web-orig", other]) == 0
    assert enqueue.main(["--library", lib, "--profile", "web-orig", other]) == 0
    assert len(listing(lib, "held")) == 2 and listing(lib, "queue") == ["web-raw s01"]
    assert enqueue.main(["--library", lib, "--profile", "web-raw", other]) == 0  # a light job is queued as ever
    assert len(listing(lib, "queue")) == 2
    assert hold.main(["--library", lib, "off"]) == 0
    assert "2 held jobs back" in capsys.readouterr().out and not hold.is_on(lib)
    assert len(listing(lib, "queue")) == 4 and listing(lib, "held") == []
    # Status changes nothing
    assert hold.main(["--library", lib, "status"]) == 0
    assert "off, 0 held" in capsys.readouterr().out
