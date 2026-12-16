import os

import enqueue
import film_replace
from ffmpegger import jobs
from tests.test_convert_eng import needs_ffmpeg
from tests.test_film_replace import film
from tests.test_show_replace import season


def drop_jobs(lib):
    for state in ("queue", "running"):
        for job_id, _ in jobs.listing(lib, state):
            os.remove(jobs.file(lib, state, job_id))


@needs_ffmpeg
def test_a_waiting_light_job_of_the_season_keeps_the_mkv_until_it_is_gone(tmp_path, capsys):
    lib, folder, torrent, stage = season(tmp_path)
    capsys.readouterr()
    # The light version of the season still waits: it is converted from the season's folder, from these very mkv
    assert enqueue.main(["--library", lib, "--profile", "web-raw", folder]) == 0
    assert film_replace.main(["--library", lib, "--scope", "shows", "--delete", "--container", "mp4"]) == 0
    out = capsys.readouterr().out
    assert "WAIT" in out and "a job still reads it" in out and "REMOVED" not in out
    assert os.path.exists(os.path.join(folder, "Show.S01E01.mkv"))
    # The job gone (done): the mkv may go
    drop_jobs(lib)
    assert film_replace.main(["--library", lib, "--scope", "shows", "--delete", "--container", "mp4"]) == 0
    assert "REMOVED" in capsys.readouterr().out and not os.path.exists(os.path.join(folder, "Show.S01E01.mkv"))
    assert os.path.exists(os.path.join(folder, "Show.S01E01.mp4"))


@needs_ffmpeg
def test_a_waiting_light_job_of_a_film_keeps_its_mkv_through_the_staging_link(tmp_path, capsys):
    lib, mkv, mp4 = film(tmp_path)
    link = os.path.join(lib, "0unsort", "0web-film", "Shrek.2.2004.mkv")
    os.makedirs(os.path.dirname(link))
    os.link(mkv, link)
    assert enqueue.main(["--library", lib, "--profile", "web-film", "--output", "0conv/web/films", link]) == 0
    capsys.readouterr()
    assert film_replace.main(["--library", lib, "--scope", "films", "--delete", "--container", "mp4"]) == 0
    assert "WAIT" in capsys.readouterr().out and os.path.exists(mkv) and os.path.exists(link)
    drop_jobs(lib)
    assert film_replace.main(["--library", lib, "--scope", "films", "--delete", "--container", "mp4"]) == 0
    assert "REMOVED" in capsys.readouterr().out and not os.path.exists(mkv) and not os.path.exists(link) and os.path.exists(mp4)
