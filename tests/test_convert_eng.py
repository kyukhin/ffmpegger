"""Unit tests run anywhere; the ones marked needs_ffmpeg make tiny videos with
ffmpeg and convert them for real (about a second each)."""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from ffmpegger import convert_eng as ce

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="ffmpeg is not installed")

SRT = "1\n00:00:00,000 --> 00:00:01,000\nHello\n"


def cfg(**kw):
    c = ce.parse_args([])
    c.update(kw)
    return c


def touch(path, size=10):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("x" * size)
    return str(path)


def make_video(path, audio=("rus", "eng"), subs=("eng",), pix_fmt=None):
    """A one-second mkv: test picture, one sine track per audio language, one
    text subtitle track per subtitle language."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    srt = str(path) + ".input.srt"
    with open(srt, "w") as f:
        f.write(SRT)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=5"]
    for _ in audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    for _ in subs:
        cmd += ["-i", srt]
    for i in range(1 + len(audio) + len(subs)):
        cmd += ["-map", str(i)]
    for i, lang in enumerate(audio):
        cmd += ["-metadata:s:a:%d" % i, "language=" + lang]
    for i, lang in enumerate(subs):
        cmd += ["-metadata:s:s:%d" % i, "language=" + lang]
    cmd += ["-t", "1", "-c:v", "libx264", "-preset", "ultrafast"] + (["-pix_fmt", pix_fmt] if pix_fmt else [])
    cmd += ["-c:a", "ac3", "-c:s", "srt", str(path)]  # AC3 as in the real sources: an mkv with AAC only counts as already processed
    subprocess.run(cmd, check=True)
    os.remove(srt)
    return str(path)


def tree_hash(root, skip):
    """Every file's path and content under root, except the skip folder."""
    h = hashlib.sha256()
    for path, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if os.path.join(path, d) != skip)
        for fn in sorted(files):
            full = os.path.join(path, fn)
            h.update(os.path.relpath(full, root).encode())
            with open(full, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


# --- names -------------------------------------------------------------------

@pytest.mark.parametrize("name,ep", [
    ("Rick.and.Morty.S01E02.Lawnmower.Dog.720p.BDRip.Rus.2xEng.mkv", (1, 2)),
    ("show.s04x03.mkv", (4, 3)),
    ("Show S01.E10.mkv", (1, 10)),
    ("Family.Guy.6x01.Blue.Harvest.mkv", (6, 1)),
    ("/lib/Show.S02E01.1920x1080/Movie.mkv", None),
    ("Movie.1920x1080.mkv", None),
    ("Rio.2011.1080p.BluRay.x264.mkv", None),
    # No SxxEyy: season from the folder, then that season's number in the name
    ("dl/Rick and Morty (3 season) [Blu-ray Remux 1080p]/Rick and Morty - 301 - The Rickshank Rickdemption.mkv", (3, 1)),
    ("dl/Rick and Morty (4 season)/Rick and Morty - 410 - Star Mort Rickturn of the Jerri.mkv", (4, 10)),
    ("series/Rick and Morty/s03/Rick and Morty - 307 - The Ricklantis Mixup.mkv", (3, 7)),
    ("dl/Show Season 10/Show - 1002 - Title.mkv", (10, 2)),
    ("dl/Шоу 2 сезон/Шоу 205.mkv", (2, 5)),
    ("dl/Show.S02.1080p/Show - 205 x264.mkv", (2, 5)),
    ("dl/Show (3 season)/Show - 301 - 302.mkv", None),
    ("dl/Show (3 season)/Show - 101.mkv", None),
    ("dl/Show Season 10/Show.1080p.mkv", None),
    ("dl/Show (2 season)/Show.x264.mkv", None),
    # Lectures and the like, numbered without a season: season 1, or the one the folder names
    ("dl/Стэнфорд/Биология поведения человека Лекция #10. Введение, I [Роберт Сапольски, 2010. Стэнфорд].mkv", (1, 10)),
    ("dl/Course/1-Robert Sapolsky's Human Behavioral Biology Introduction.mkv", (1, 1)),
    ("dl/Course/Lecture 7 - Title.mkv", (1, 7)),
    ("dl/Show Season 2/01. Title.mkv", (2, 1)),
    ("series/HBB/s02/16-Advanced Topics in Neuroendocrinology II.mkv", (2, 16)),
    ("2001.A.Space.Odyssey.1968.mkv", None),
])
def test_episode_of(name, ep):
    assert ce.episode_of(name) == ep


@pytest.mark.parametrize("stem,tidy", [
    ("The.Big.Bang.Theory.S03E06.1080p.BluRay.Rus.Eng.TeamHD", "The.Big.Bang.Theory.S03E06"),
    ("Better.Call.Saul.S03E06.WEB-DL.2160p.SDR.HEVC.2xRus.Eng", "Better.Call.Saul.S03E06"),
    ("Rick.and.Morty.S09E01.There's.Something.About.Morty.AMZN.WEB-DL.1080p.by.AKTEP",
     "Rick.and.Morty.S09E01.There's.Something.About.Morty"),
    ("How to Train Your Dragon (IMAX) 2025  BDRip,720p", "How to Train Your Dragon (IMAX) 2025"),
    ("Марсианин.2015.Extended.Cut.WEB-DL.2160p", "Марсианин.2015.Extended.Cut"),
    ("Тачки 2.2011.Hybrid.UHD.Blu-Ray.Remux.2160p", "Тачки 2.2011"),
    # Junk words are whole words: Engagement, Russia and Rusty stay
    ("The.Big.Bang.Theory.S04E10.The.Engagement.Reaction.720p", "The.Big.Bang.Theory.S04E10.The.Engagement.Reaction"),
    ("From.Russia.with.Love.1963.Rusty.x264-GROUP", "From.Russia.with.Love.1963.Rusty"),
    # Weak junk only before more junk or at the end
    ("Charlotte's.Web.2006.1080p.BluRay", "Charlotte's.Web.2006"),
    ("Show.S01E01.WEB.H.264", "Show.S01E01"),
    ("Show.S01E01.Rus", "Show.S01E01"),
    ("Film.2010.DD5.1.AAC2.0", "Film.2010"),
    # Brackets of junk go, the others stay; a cut inside brackets closes them
    ("[HDCLUB] Show S01E01 [rutracker.org]", "Show S01E01"),
    ("Лекция #5. Генетика [Роберт Сапольски, 2010. Стэнфорд]", "Лекция #5. Генетика [Роберт Сапольски, 2010. Стэнфорд]"),
    ("Film (2019, 1080p)", "Film (2019)"),
    # Nothing before the episode goes, nor the whole name
    ("Show.1080p.S01E02.Title", "Show.1080p.S01E02.Title"),
    ("1080p.x264", "1080p.x264"),
    ("Breaking.Bad.s03e03.I.F.T.", "Breaking.Bad.s03e03.I.F.T"),
    ("Back.to.the.Future.Part.2.1989.1080p", "Back.to.the.Future.Part.2.1989"),
])
def test_tidy_name(stem, tidy):
    assert ce.tidy_name(stem) == tidy
    assert ce.tidy_name(tidy) == tidy


@pytest.mark.parametrize("name,folder,new", [
    ("The Secret Life of Pets 2 (2019) 1080p.mkv", False, "The.Secret.Life.of.Pets.2.2019.mkv"),
    ("Cars.2006.WEB-DL.OM.KP.1080p-SOFCJ.mkv", False, "Cars.2006.mkv"),
    ("Тачки 2.2011.Hybrid.UHD.Blu-Ray.Remux.2160p.mkv", False, "Тачки.2.2011.mkv"),
    ("Kung.Fu.Panda.2008.mkv", False, "Kung.Fu.Panda.2008.mkv"),
    ("Show.S01.1080p.WEB-DL", True, "Show.S01"),
    ("Film (2019)", True, "Film.2019"),
    ("Rick and Morty - 307 - The Ricklantis Mixup.mkv", False, "Rick.and.Morty.307.The.Ricklantis.Mixup.mkv"),
    ("Spider-Man - Homecoming (2017).mkv", False, "Spider-Man.Homecoming.2017.mkv"),
    ("Breaking.Bad.s01e02.Cat's.in.the.Bag.mkv", False, "Breaking.Bad.s01e02.Cat's.in.the.Bag.mkv"),
    ("Fargo_S01_E01_1080p_WEB_DL.mkv", False, "Fargo_S01_E01.mkv"),
    ("Лекция #5. Генетика [Сапольски, 2010].mkv", False, "Лекция.#5.Генетика.Сапольски.2010.mkv"),
])
def test_library_name(name, folder, new):
    assert ce.library_name(name, folder) == new
    assert ce.library_name(new, folder) == new


def test_tidy_name_pads_numbers():
    assert ce.number_width(["Лекция #5. Генетика", "Лекция #12. Агрессия", "Show.S01E25"]) == 2
    assert ce.number_width(["1-Intro", "9-End"]) is None and ce.number_width(["Show.S01E10"]) is None
    assert ce.tidy_name("Лекция #5. Генетика", 2) == "Лекция #05. Генетика"
    assert ce.tidy_name("5-Molecular Genetics I.1080p", 2) == "05-Molecular Genetics I"
    assert ce.tidy_name("Show.S01E05", 2) == "Show.S01E05"
    assert ce.tidy_name("Лекция #105", 3) == "Лекция #105"


def test_output_stems():
    c = cfg(fixup_names=True)
    names = ce.output_stems(c, ["s01/Show.S01E01.1080p.mkv", "s01/Show.S01E02.1080p.mkv", "s01/Show.S01E02.720p.mkv",
                                "s02/2-Lecture.WEB-DL.mkv", "s02/10-Lecture.WEB-DL.mkv"])
    assert names == {"s01/Show.S01E01.1080p.mkv": ("Show.S01E01", "Show S01E01"),
                     # Two releases of one episode would get one name: they keep theirs
                     "s01/Show.S01E02.1080p.mkv": ("Show.S01E02.1080p", "Show S01E02"),
                     "s01/Show.S01E02.720p.mkv": ("Show.S01E02.720p", "Show S01E02"),
                     "s02/2-Lecture.WEB-DL.mkv": ("02-Lecture", "02-Lecture"),
                     "s02/10-Lecture.WEB-DL.mkv": ("10-Lecture", "10-Lecture")}
    # Without --fixup_names the name stays, the title is clean anyway
    assert ce.output_stems(cfg(), ["Show.S01E01.1080p.mkv"]) == {"Show.S01E01.1080p.mkv": ("Show.S01E01.1080p",
                                                                                           "Show S01E01")}
    assert ce.title_of("Rick and Morty - 307 - The Ricklantis Mixup") == "Rick and Morty - 307 - The Ricklantis Mixup"


def test_clean_name():
    assert ce.clean_name("Some Show (2001) [x].mp4") == "Some.Show.2001.x.mp4"
    assert ce.clean_name("[Group] Show «1», it’s.mp4") == "Group.Show.1.it.s.mp4"


@pytest.mark.parametrize("rel,english", [
    ("Sub.Eng/01.srt", True),
    ("Subs/English/S01E01.srt", True),
    ("Movie.en.srt", True),
    ("Show.S01E01.Rus.2xEng.srt", True),
    ("Subs/Rus/S01E01.srt", False),
    ("Revenge.S01E01.srt", False),
    ("Engine.srt", False),
])
def test_english(rel, english):
    assert bool(ce.ENGLISH.search(rel)) == english


def test_filter_path_posix():
    assert ce.filter_path("/a/it's [x]: y, z; w.mkv") == "/a/it\\\\\\'s \\[x\\]\\\\: y\\, z\\; w.mkv"


def test_filter_path_windows(monkeypatch):
    monkeypatch.setattr(ce.os, "sep", "\\")
    assert ce.filter_path("C:\\Users\\k\\a.srt") == "C\\\\:/Users/k/a.srt"
    assert ce.filter_path("\\\\server\\lib\\0unsort\\it's.mkv") == "//server/lib/0unsort/it\\\\\\'s.mkv"


# --- picking tracks ----------------------------------------------------------

def stream(i, kind, codec="", lang="", title="", **disposition):
    return {"index": i, "codec_type": kind, "codec_name": codec, "width": 1920, "height": 1080,
            "tags": {"language": lang, "title": title}, "disposition": disposition}


def test_pick_video_skips_cover():
    streams = [stream(0, "video", "mjpeg", attached_pic=1), stream(1, "video", "h264")]
    assert ce.pick_video(streams)["index"] == 1


def test_pick_audio():
    tagged = [stream(0, "video"), stream(1, "audio", lang="rus"), stream(2, "audio", lang="eng")]
    assert ce.pick_audio(cfg(), tagged)[0] == "0:2"
    assert ce.pick_audio(cfg(audio_lang="rus"), tagged)[0] == "0:1"
    untagged = [stream(0, "video"), stream(1, "audio"), stream(2, "audio")]
    assert ce.pick_audio(cfg(), untagged)[0] == "0:2"
    assert ce.pick_audio(cfg(audio_lang="rus"), untagged)[0] == "0:1"
    assert ce.pick_audio(cfg(audio_enforce=1), untagged)[0] == "0:1"
    assert ce.pick_audio(cfg(), [stream(0, "video"), stream(1, "audio")])[0] is None
    # A dub in a file of its own beats a guess among untagged tracks, not a tagged one
    assert ce.pick_audio(cfg(audio_lang="rus"), untagged, "x.ru.mka")[0] == "1:a:0"
    assert ce.pick_audio(cfg(audio_lang="rus"), tagged, "x.ru.mka")[0] == "0:1"


def test_pick_subtitles():
    streams = [stream(0, "video"), stream(1, "audio"),
               stream(2, "subtitle", "subrip", "rus"),
               stream(3, "subtitle", "subrip", "eng", "Forced", forced=1),
               stream(4, "subtitle", "subrip", "eng", "SDH"),
               stream(5, "subtitle", "subrip", "eng", "Full")]
    assert ce.pick_subtitles(streams)[0] == 3  # si counts subtitle streams only
    assert ce.pick_subtitles(streams[:5])[0] == 2


def test_pick_subtitles_pictures():
    si, why = ce.pick_subtitles([stream(0, "video"), stream(1, "subtitle", "hdmv_pgs_subtitle", "eng")])
    assert si is None and "pictures" in why
    assert ce.pick_subtitles([stream(0, "video")])[0] is None


# --- matching external subtitles ---------------------------------------------

def test_season_subtitles(tmp_path):
    root = tmp_path / "Show.S01.1080p.Rus.Eng"
    v1 = touch(root / "Show.S01E01.mkv")
    v2 = touch(root / "Show.S01E02.mkv")
    v3 = touch(root / "Show.S01E03.mkv")
    touch(root / "Sample" / "sample.mkv")
    e1 = touch(root / "Sub.Eng" / "Show.S01E01.English.srt", 100)
    touch(root / "Sub.Eng" / "Show.S01E01.English.SDH.srt", 200)
    touch(root / "Sub.Eng" / "Show.S01E02.forced.eng.srt", 50)
    e2 = touch(root / "Sub.Eng" / "Show.S01E02.eng.srt", 40)
    touch(root / "Sub.Eng" / "readme.eng.srt")
    touch(root / "Sub.Rus" / "Show.S01E03.srt")
    c = cfg(root_dir=str(root), out_dir=str(root / "0out"))
    v_list, s_list = ce.scan_videos(c)
    assert v_list == [v1, v2, v3]
    assert len(s_list) == 5  # more English .srt than videos used to be a crash
    assert ce.analyze_episodes(c, v_list, s_list) == [(1, 1, v1, e1), (1, 2, v2, e2), (1, 3, v3, None)]


def test_movie_with_external_subtitles(tmp_path):
    movie = touch(tmp_path / "Rio.2011.1080p.mkv")
    subs = touch(tmp_path / "Rio.2011.1080p.en.srt")
    touch(tmp_path / "Rio.2011.1080p.ru.srt")
    touch(tmp_path / "Other.Movie.en.srt")
    c = cfg(root_dir=movie, out_dir=str(tmp_path / "0out"))
    v_list, s_list = ce.scan_videos(c)
    assert (v_list, s_list) == ([movie], [subs])
    assert ce.analyze_episodes(c, v_list, s_list) == [(None, None, movie, subs)]


# --- converting for real -----------------------------------------------------

@needs_ffmpeg
def test_season_converts_resumes_and_keeps_sources(tmp_path):
    root = tmp_path / "Show (2001) S01"
    make_video(root / "Show.S01E01.mkv")
    make_video(root / "Show.S01E02.mkv")
    make_video(root / "Sample" / "sample.mkv")
    out = str(root / "0out")
    report = str(tmp_path / "report.json")
    before = tree_hash(str(root), out)
    args = ["-d", str(root), "-o", out, "-f", "-s", "50", "-r", report]

    assert ce.main(args) == 0
    assert sorted(os.listdir(out)) == ["Show.S01E01.mp4", "Show.S01E02.mp4"]
    assert title(os.path.join(out, "Show.S01E01.mp4")) == "Show S01E01"
    r = json.load(open(report))
    assert r["status"] == "done" and r["counts"]["converted"] == 2 and r["total"] == 2
    assert tree_hash(str(root), out) == before

    # Run again: nothing to do, and the results inside the source are not taken for episodes
    assert ce.main(args) == 0
    r = json.load(open(report))
    assert r["total"] == 2 and r["counts"]["exists"] == 2


def title(path):
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags=title", "-of", "csv=p=0", path],
                          capture_output=True, text=True, check=True).stdout.strip()


@needs_ffmpeg
def test_release_junk_leaves_names_and_titles(tmp_path):
    root = tmp_path / "Show.S01.1080p"
    make_video(root / "Show.S01E01.1080p.WEB-DL.Rus.Eng.mkv")
    out = str(tmp_path / "0out")
    assert ce.main(["-d", str(root), "-o", out, "-f", "-s", "50"]) == 0
    assert os.listdir(out) == ["Show.S01E01.mp4"]
    assert title(os.path.join(out, "Show.S01E01.mp4")) == "Show S01E01"
    # Without -f the name stays, the title is clean anyway
    assert ce.main(["-d", str(root), "-o", out + "2", "-s", "50"]) == 0
    assert os.listdir(out + "2") == ["Show.S01E01.1080p.WEB-DL.Rus.Eng.mp4"]
    assert title(os.path.join(out + "2", "Show.S01E01.1080p.WEB-DL.Rus.Eng.mp4")) == "Show S01E01"


@needs_ffmpeg
def test_external_audio(tmp_path):
    """English inside without a tag, the Russian dub next to it as arrange.py names it."""
    root = tmp_path / "s02"
    for n in (1, 2):
        make_video(root / ("%d-Lecture.mkv" % n), audio=("",), subs=())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=8000",
                    "-t", "1", "-c:a", "aac", str(root / "1-Lecture.ru.mka")], check=True)
    out, report = str(tmp_path / "0out"), str(tmp_path / "report.json")
    assert ce.main(["-d", str(root), "-o", out, "-f", "-s", "50", "--audio_lang=rus", "--subtitles_disabled",
                    "-r", report]) == 0
    audio = {e["video"]: e["audio"] for e in json.load(open(report))["videos"]}
    assert audio == {"1-Lecture.mkv": "external 1-Lecture.ru.mka", "2-Lecture.mkv": "track 1 of 1, untagged"}
    assert sorted(os.listdir(out)) == ["1-Lecture.mp4", "2-Lecture.mp4"]


@needs_ffmpeg
def test_missing_subtitles_skips_and_fails(tmp_path):
    root = tmp_path / "Show.S01"
    make_video(root / "Show.S01E01.mkv")
    make_video(root / "Show.S01E02.mkv", subs=())
    report = str(tmp_path / "report.json")
    args = ["-d", str(root), "-o", str(root / "0out"), "-s", "50", "-r", report]

    assert ce.main(args) == 1
    r = json.load(open(report))
    assert r["status"] == "incomplete"
    assert [(v["output"], v["status"]) for v in r["videos"]] == [("Show.S01E01.mp4", "converted"),
                                                                 ("Show.S01E02.mp4", "skipped")]
    assert "no English subtitles" in r["videos"][1]["reason"]

    assert ce.main(args + ["-ins"]) == 0


@needs_ffmpeg
def test_awkward_names(tmp_path):
    """Quotes, brackets, colons, commas, semicolons and Cyrillic in the paths the
    subtitles filter reads, embedded and external."""
    folder = tmp_path / "it's [a]; b, c=d: Тест"
    movie = make_video(folder / "Фильм it's [1], x; y.mkv", subs=())
    with open(str(folder / "Фильм it's [1], x; y.en.srt"), "w") as f:
        f.write(SRT)
    assert ce.main(["-d", movie, "-o", str(folder / "0out"), "-s", "50"]) == 0
    episode = make_video(folder / "season" / "Show it's [x]: S01E01.mkv")
    make_video(folder / "season" / "Show it's [x]: S01E02.mkv")
    assert ce.main(["-d", str(folder / "season"), "-o", str(folder / "0out2"), "-s", "50"]) == 0
    assert len(os.listdir(str(folder / "0out2"))) == 2 and os.path.exists(episode)


@needs_ffmpeg
def test_single_pass_and_video_fit(tmp_path):
    movie = make_video(tmp_path / "m.mkv")
    out = str(tmp_path / "0out")
    assert ce.main(["-d", movie, "-o", out, "-q", "30", "-vf", "160x60"]) == 0
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", os.path.join(out, "m.mp4")],
                           capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "160,60"


def tracks(path):
    """(codec_type, codec_name, language, default) of every stream of a file, in order."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name:stream_tags=language:stream_disposition=default",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return [(s["codec_type"], s["codec_name"], (s.get("tags") or {}).get("language", ""), s["disposition"]["default"])
            for s in json.loads(out)["streams"]]


def test_keep_audio_default_is_the_wanted_language():
    streams = [{"index": 0, "codec_type": "video"},
               {"index": 1, "codec_type": "audio", "tags": {"language": "rus"}},
               {"index": 2, "codec_type": "audio", "tags": {"language": "eng"}},
               {"index": 3, "codec_type": "audio", "tags": {"language": "fra"}}]
    assert ce.keep_audio(cfg(), streams) == ([1, 2, 3], 1, "all 3, track 2 is the default")
    assert ce.keep_audio(cfg(audio_lang="rus"), streams)[:2] == ([1, 2, 3], 0)
    assert ce.keep_audio(cfg(a_stream="0:3"), streams)[:2] == ([1, 2, 3], 2)
    assert ce.keep_audio(cfg(), [streams[0]]) == ([], 0, "no audio tracks")


def test_keep_subtitles_leaves_pictures_out():
    streams = [{"index": 2, "codec_type": "subtitle", "codec_name": "subrip"},
               {"index": 3, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"},
               {"index": 4, "codec_type": "subtitle", "codec_name": "ass"}]
    assert ce.keep_subtitles(streams) == ([2, 4], [3])


def test_keep_options():
    audio, subs = ce.keep_options([1, 2], 1, [4, 5], None)
    # The default track (the second) goes first and is the only one marked, the other follows
    assert audio == ["-map", "0:2", "-map", "0:1", "-c:a", "aac", "-ac", "2",
                     "-disposition:a:0", "default", "-disposition:a:1", "0"]
    assert subs == ["-map", "0:4", "-map", "0:5", "-c:s", "mov_text", "-disposition:s", "0"]
    # --video_copy keeps the channels of every track: no -ac
    assert ce.keep_options([1, 2], 1, [], None, stereo=False)[0] == [
        "-map", "0:2", "-map", "0:1", "-c:a", "aac", "-disposition:a:0", "default", "-disposition:a:1", "0"]
    # An external .srt is the second input, after the text tracks inside
    assert "language=eng" in ce.keep_options([1], 0, [4], "/x/y.en.srt")[1]
    assert ce.keep_options([1], 0, [], None)[1] == []


@needs_ffmpeg
def test_long_cue_streams(tmp_path):
    # A release with a subtitle cue of hours: the mp4 muxer refuses it, so the track has to be found and left out
    good, bad = tmp_path / "good.srt", tmp_path / "bad.srt"
    good.write_text("1\n00:00:00,500 --> 00:00:01,500\nhello\n")
    bad.write_text("1\n00:00:00,500 --> 05:00:00,000\nhello\n")
    video = tmp_path / "v.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=2:r=10",
                    "-i", str(good), "-i", str(bad), "-map", "0", "-map", "1", "-map", "2", "-c:v", "libx264", "-c:s", "srt",
                    str(video)], check=True)
    assert ce.long_cue_streams(str(video)) == {2}


def test_an_mkv_with_aac_audio_is_already_processed():
    aac = [{"codec_type": "video", "codec_name": "h264"}, {"codec_type": "audio", "codec_name": "aac"}, {"codec_type": "audio", "codec_name": "aac"}]
    assert ce.already_processed("/x/Show.S01E01.mkv", aac)
    # An mp4 is not (it is what the replacement turns into an mkv); one track not AAC, or no audio at all, is not either
    assert not ce.already_processed("/x/Show.S01E01.mp4", aac)
    assert not ce.already_processed("/x/a.mkv", aac + [{"codec_type": "audio", "codec_name": "ac3"}])
    assert not ce.already_processed("/x/a.mkv", [{"codec_type": "video", "codec_name": "h264"}])


def test_aac_channels():
    # The AAC encoder cannot write height channels (Atmos beds): they are folded into the bed
    assert ce.aac_channels("5.1.2") == 6
    assert ce.aac_channels("5.1.2(back)") == 6
    assert ce.aac_channels("7.1.4") == 8
    for ok in ("5.1(side)", "5.1", "7.1", "stereo", "mono", "", None):
        assert ce.aac_channels(ok) is None


def test_keep_options_folds_heights():
    layouts = {1: "5.1(side)", 2: "5.1.2"}
    audio = ce.keep_options([1, 2], 1, [], None, stereo=False, layouts=layouts)[0]
    # The 5.1.2 track is the default, so it is the first output audio stream
    assert audio == ["-map", "0:2", "-map", "0:1", "-c:a", "aac", "-ac:a:0", "6",
                     "-disposition:a:0", "default", "-disposition:a:1", "0"]
    # The light versions are stereo anyway: nothing extra
    assert "-ac:a:0" not in ce.keep_options([1, 2], 1, [], None, layouts=layouts)[0]


@needs_ffmpeg
def test_keep_tracks_keeps_every_track(tmp_path):
    movie = make_video(tmp_path / "m.mkv", audio=("rus", "eng", "fra"), subs=("eng", "rus"))
    out, report = str(tmp_path / "0out"), str(tmp_path / "report.json")
    assert ce.main(["-d", movie, "-o", out, "-s", "50", "--keep_tracks", "-r", report]) == 0
    # The wanted language is the default audio; the default flag of a subtitle is the muxer's business (it flags
    # the first one whatever is asked), so only its codec and language count
    got = [t if t[0] != "subtitle" else t[:3] for t in tracks(os.path.join(out, "m.mp4"))]
    # The default one first, the others in their order: a browser plays the default track, Jellyfin takes the first
    assert got == [("video", "h264", "und", 1),
                   ("audio", "aac", "eng", 1), ("audio", "aac", "rus", 0), ("audio", "aac", "fra", 0),
                   ("subtitle", "mov_text", "eng"), ("subtitle", "mov_text", "rus")]
    e = json.load(open(report))["videos"][0]
    assert e["status"] == "converted" and e["audio"] == "all 3, track 2 is the default"
    assert e["subtitles"] == "2 text tracks"
    # The single pass (no bitrate asked for) takes the same options, and -kt is the short form
    assert ce.main(["-d", movie, "-o", str(tmp_path / "0out2"), "-q", "30", "-kt"]) == 0
    assert [t[:3] for t in tracks(str(tmp_path / "0out2" / "m.mp4"))] == [t[:3] for t in tracks(os.path.join(out, "m.mp4"))]


@needs_ffmpeg
def test_keep_tracks_takes_an_external_srt_and_asks_for_no_subtitles(tmp_path):
    folder = tmp_path / "lib"
    movie = make_video(folder / "Movie.2020.mkv", audio=("eng",), subs=())
    with open(str(folder / "Movie.2020.en.srt"), "w") as f:
        f.write(SRT)
    out = str(tmp_path / "0out")
    assert ce.main(["-d", movie, "-o", out, "-s", "50", "--keep_tracks"]) == 0
    assert [t[:3] for t in tracks(os.path.join(out, "Movie.2020.mp4"))] == [
        ("video", "h264", "und"), ("audio", "aac", "eng"), ("subtitle", "mov_text", "eng")]
    # No subtitles at all is no reason to skip, unlike the burning profiles
    bare = make_video(tmp_path / "bare" / "Bare.mkv", audio=("eng",), subs=())
    assert ce.main(["-d", bare, "-o", str(tmp_path / "0bare"), "-s", "50", "-kt"]) == 0


def test_video_copyable():
    assert ce.video_copyable({"codec_name": "h264", "pix_fmt": "yuv420p", "profile": "High"}) == (True, "")
    for v in ({"codec_name": "hevc", "pix_fmt": "yuv420p", "profile": "Main"},
              {"codec_name": "h264", "pix_fmt": "yuv420p10le", "profile": "High 10"},
              {"codec_name": "h264", "pix_fmt": "yuv444p", "profile": "High 4:4:4 Predictive"},
              {"codec_name": "h264"}):
        ok, why = ce.video_copyable(v)
        assert not ok and "re-encodes" in why


def test_video_copy_implies_keep_tracks_and_refuses_what_changes_the_picture():
    c = ce.parse_args(["--video_copy"])
    assert c["video_copy"] and c["keep_tracks"]
    assert not ce.parse_args(["--keep_tracks"])["video_copy"]
    for flag in ("--timestamp", "--size_target=1600", "--max_height=1080", "--video_fit=1920x700"):
        with pytest.raises(SystemExit):
            ce.parse_args(["--video_copy", flag])


def test_keep_channels_keeps_the_tracks_and_does_not_copy_the_picture():
    c = ce.parse_args(["--keep_channels", "--quality=18"])
    assert c["keep_channels"] and c["keep_tracks"] and not c["video_copy"] and c["quality"] == 18
    assert not ce.parse_args(["--keep_tracks"])["keep_channels"]


@needs_ffmpeg
def test_keep_channels_reencodes_to_h264_and_keeps_every_track(tmp_path):
    src = make_video(tmp_path / "src" / "ep.mkv", audio=("rus", "eng"), subs=("eng",), pix_fmt="yuv420p")
    out = str(tmp_path / "out")
    assert ce.main(["-d", src, "-o", out, "--keep_tracks", "--keep_channels", "-q", "30"]) == 0
    mp4 = os.path.join(out, "ep.mp4")
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "csv=p=0", mp4],
                       capture_output=True, text=True, check=True).stdout.split()
    assert sorted(r) == ["h264,video", "aac,audio", "aac,audio", "mov_text,subtitle"][::-1] or sorted(r) == sorted(["h264,video", "aac,audio", "aac,audio", "mov_text,subtitle"])


def frames(path):
    """The md5 of every decoded frame of the first video stream: equal for an untouched picture."""
    return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-f", "framemd5", "-"],
                          capture_output=True, text=True, check=True).stdout.split("\n#", 1)[-1]


@needs_ffmpeg
def test_video_copy_leaves_the_picture_alone(tmp_path):
    movie = make_video(tmp_path / "m.mkv", audio=("rus", "eng", "fra"), subs=("eng", "rus"), pix_fmt="yuv420p")
    out, report = str(tmp_path / "0out"), str(tmp_path / "report.json")
    assert ce.main(["-d", movie, "-o", out, "--video_copy", "-r", report]) == 0
    result = os.path.join(out, "m.mp4")
    assert frames(result) == frames(movie)  # the same picture, frame for frame: nothing re-encoded
    got = [t if t[0] != "subtitle" else t[:3] for t in tracks(result)]
    assert got == [("video", "h264", "und", 1),
                   ("audio", "aac", "eng", 1), ("audio", "aac", "rus", 0), ("audio", "aac", "fra", 0),
                   ("subtitle", "mov_text", "eng"), ("subtitle", "mov_text", "rus")]
    assert json.load(open(report))["videos"][0]["status"] == "converted"


@needs_ffmpeg
def test_video_copy_skips_a_video_browsers_do_not_play(tmp_path):
    movie = make_video(tmp_path / "m.mkv", audio=("eng",), subs=(), pix_fmt="yuv444p")
    out, report = str(tmp_path / "0out"), str(tmp_path / "report.json")
    assert ce.main(["-d", movie, "-o", out, "--video_copy", "-r", report]) == 1
    v = json.load(open(report))["videos"][0]
    assert v["status"] == "skipped" and "not 8-bit 4:2:0" in v["reason"]
    assert not os.path.exists(os.path.join(out, "m.mp4"))


def test_bitrate_text():
    assert ce.bitrate_text(1_600_000) == "2M" and ce.bitrate_text(9_912_921) == "10M"
    assert ce.bitrate_text(1_000_000) == "1M" and ce.bitrate_text(800_000) == "800k" and ce.bitrate_text(10) == "1k"


def test_bitrate_label_without_a_source(tmp_path):
    assert ce.bitrate_label(cfg(size_target=1600), "x.mkv") == "1600k"
    assert ce.bitrate_label(cfg(), "x.mkv") == "crf16"
    assert ce.bitrate_label(cfg(video_copy=True), str(tmp_path / "missing.mkv")) == "orig"


@needs_ffmpeg
def test_name_suffix_with_the_bitrate(tmp_path):
    movie = make_video(tmp_path / "m.mkv", audio=("eng",), subs=(), pix_fmt="yuv420p")
    out = str(tmp_path / "0out")
    assert ce.main(["-d", movie, "-o", out, "-s", "50", "--keep_tracks", "--name_suffix=.{bitrate}"]) == 0
    assert os.listdir(out) == ["m.50k.mp4"]
    out2 = str(tmp_path / "0out2")
    assert ce.main(["-d", movie, "-o", out2, "--video_copy", "--name_suffix=.original.{bitrate}"]) == 0
    name = os.listdir(out2)[0]
    assert name.startswith("m.original.") and name.endswith(("k.mp4", "M.mp4"))  # the source's, not a made-up one
    # Again: the name is the same, so it is "already there"
    assert ce.main(["-d", movie, "-o", out2, "--video_copy", "--name_suffix=.original.{bitrate}"]) == 0
    assert os.listdir(out2) == [name]


@needs_ffmpeg
def test_name_suffix_names_the_result(tmp_path):
    assert ce.parse_args([])["name_suffix"] == ""
    movie = make_video(tmp_path / "m.mkv", audio=("eng",), subs=(), pix_fmt="yuv420p")
    out = str(tmp_path / "0out")
    args = ["-d", movie, "-o", out, "--video_copy", "--name_suffix=.original"]
    assert ce.main(args) == 0
    assert os.listdir(out) == ["m.original.mp4"]
    # Again: it is there under that name, nothing is made twice
    assert ce.main(args + ["-r", str(tmp_path / "report.json")]) == 0
    assert os.listdir(out) == ["m.original.mp4"]
    assert json.load(open(str(tmp_path / "report.json")))["videos"][0]["status"] == "exists"


def test_non_square_pixels():
    assert ce.non_square({"sample_aspect_ratio": "32:27"}) == (32, 27)
    assert ce.non_square({"sample_aspect_ratio": "64:45"}) == (64, 45)
    for v in ({"sample_aspect_ratio": "1:1"}, {"sample_aspect_ratio": "0:1"}, {"sample_aspect_ratio": "N/A"}, {}):
        assert ce.non_square(v) is None


def test_anamorphic_dvd_is_stretched_before_the_crop():
    # 720x480 with SAR 32:27 is shown 854x480: the crop for 1920x700 must see that shape, not 720 wide
    fit = cfg(video_fit=(1920, 700))
    sq = ce.video_filters(fit, 720, 480)
    ana = ce.video_filters(fit, 720, 480, (32, 27))
    assert sq[0].startswith("crop=w=720") and len(sq) == 2
    assert ana[0] == "scale=w=854:h=480,setsar=1" and ana[1].startswith("crop=w=854:h=312") and ana[2] == "scale=w=1920:h=700"
    # Without a fit: the stretch first, then the height limit
    assert ce.video_filters(cfg(max_height=360), 720, 480, (32, 27)) == ["scale=w=854:h=480,setsar=1", "scale=w=-2:h=360"]
    assert ce.frame_size(cfg(max_height=360), 720, 480, (32, 27)) == (640, 360)
    assert ce.frame_size(cfg(), 720, 480) == (720, 480)


@needs_ffmpeg
def test_anamorphic_source_converts(tmp_path):
    src = str(tmp_path / "dvd" / "Film.2006.mkv")
    os.makedirs(os.path.dirname(src))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=5", "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000", "-t", "1", "-vf", "setsar=4/3", "-c:v", "libx264", "-c:a", "aac",
                    "-metadata:s:a:0", "language=eng", src], check=True)
    out = str(tmp_path / "0out")
    assert ce.main(["-d", src, "-o", out, "-ins", "-vf", "160x60", "-q", "30"]) == 0
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height,"
                            "sample_aspect_ratio", "-of", "csv=p=0", os.path.join(out, "Film.2006.mp4")],
                           capture_output=True, text=True, check=True)
    assert probe.stdout.strip().startswith("160,60")


def test_max_height():
    assert ce.video_filters(cfg(max_height=1080), 3840, 2160) == ["scale=w=-2:h=1080"]
    assert ce.video_filters(cfg(max_height=1080), 1920, 800) == []
    assert ce.video_filters(cfg(max_height=1080, video_fit=(1920, 700)), 3840, 2160)[-1] == "scale=w=1920:h=700"


def test_timestamp_layout(tmp_path):
    assert ce.frame_size(cfg(max_height=1080), 3840, 2160) == (1920, 1080)
    assert ce.frame_size(cfg(max_height=1080, video_fit=(1920, 700)), 3840, 2160) == (1920, 700)
    assert ce.frame_size(cfg(), 1280, 720) == (1280, 720)
    assert ce.clock_text(65, False) == "01:05" and ce.clock_text(3725, True) == "01:02:05"
    ass = str(tmp_path / "t.ass")
    ce.timestamp_ass(ass, 1920, 700, 90.4)
    lines = open(ass).read().splitlines()
    assert "PlayResX: 1920" in lines and "PlayResY: 700" in lines
    assert [line for line in lines if line.startswith("Style: TS,Arial,32,")]
    events = [line for line in lines if ",TS,," in line]
    assert events[0] == "Dialogue: 0,0:00:00.00,0:00:01.00,TS,,0,0,0,,00:00"
    assert len(events) == 91 and events[-1].endswith(",01:30")
    # An hour or longer: hours from the first second
    ce.timestamp_ass(ass, 1920, 1080, 3600)
    events = [line for line in open(ass).read().splitlines() if ",TS,," in line]
    assert events[0].endswith(",00:00:00") and events[-1].endswith(",01:00:00")


def test_timestamp_progress_bar(tmp_path):
    """Under the clock: a frame, a track and a fill whose clip grows from nothing to the whole bar over the video."""
    ass = str(tmp_path / "t.ass")
    ce.timestamp_ass(ass, 1920, 700, 90.4)
    bars = [line for line in open(ass).read().splitlines() if ",BAR,," in line]
    x, y, w, h = ce.progress_bar_box(1920, 700, False)
    assert (x + w, y, h) == (1920 - 14, 52, 6) and len(bars) == 3
    assert all("0:00:00.00,0:01:31.00,BAR" in line for line in bars)
    clip = "\\clip(%d,%d,%d,%d)\\t(0,90400,\\clip(%d,%d,%d,%d))" % (x, y, x, y + h, x, y, x + w, y + h)
    assert clip in bars[2]
    # On the clock's right edge and as wide as it: wider for hh:mm:ss
    xl, yl, wl, hl = ce.progress_bar_box(1920, 1080, True)
    assert xl + wl == 1920 - 22 and wl > ce.progress_bar_box(1920, 1080, False)[2]
    # A video of unknown length has no bar, only the clock
    ce.timestamp_ass(ass, 1920, 1080, None)
    text = open(ass).read()
    assert ",BAR,," not in text and ",TS,," in text


def top_right(path):
    """The top right corner of the first frame, as raw bytes."""
    return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", "crop=60:30:100:0", "-frames:v", "1",
                           "-f", "rawvideo", "-"], capture_output=True, check=True).stdout


@needs_ffmpeg
def test_timestamp_burnt_in(tmp_path):
    movie = make_video(tmp_path / "m.mkv")
    plain, stamped = str(tmp_path / "plain"), str(tmp_path / "stamped")
    assert ce.main(["-d", movie, "-o", plain, "-q", "30"]) == 0
    assert ce.main(["-d", movie, "-o", stamped, "-q", "30", "-ts", "-r", str(tmp_path / "r.json")]) == 0
    assert top_right(os.path.join(plain, "m.mp4")) != top_right(os.path.join(stamped, "m.mp4"))
    assert json.load(open(str(tmp_path / "r.json")))["videos"][0]["timestamp"] is True


@needs_ffmpeg
def test_ten_bit_source_scaled_down_to_eight_bits(tmp_path):
    """A 4K WEB-DL is HEVC Main 10: the result must be 8-bit H.264 that plays anywhere, at --max_height."""
    src = str(tmp_path / "m.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "1",
                    "-metadata:s:a:0", "language=eng", "-c:v", "libx264", "-pix_fmt", "yuv420p10le", "-preset", "ultrafast", "-c:a", "aac", src],
                   check=True)
    out = str(tmp_path / "0out")
    assert ce.main(["-d", src, "-o", out, "-s", "50", "-sd", "-mh", "90"]) == 0
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                            "stream=width,height,pix_fmt", "-of", "csv=p=0", os.path.join(out, "m.mp4")],
                           capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "160,90,yuv420p"


@needs_ffmpeg
def test_cyrillic_names_with_a_windows_console_encoding(tmp_path):
    """Under the worker on Windows the output goes to a file in cp1252: names in Cyrillic must not kill it."""
    folder = tmp_path / "Тест (2001)"
    make_video(folder / "Серия.S01E01.mkv")
    make_video(folder / "Серия.S01E02.mkv")
    log = tmp_path / "log.txt"
    with open(str(log), "w") as f:
        code = subprocess.call([sys.executable, ce.__file__, "-v", "-d", str(folder), "-o", str(folder / "0out"),
                                "-s", "50"], stdout=f, stderr=subprocess.STDOUT,
                               env=dict(os.environ, PYTHONIOENCODING="cp1252"))
    assert code == 0, open(str(log), encoding="utf-8").read()[-2000:]
    assert "Тест" in open(str(log), encoding="utf-8").read()


@needs_ffmpeg
def test_keep_tree_converts_a_show_season_by_season(tmp_path):
    show = tmp_path / "series" / "Better Call Saul"
    make_video(show / "s01" / "BCS.S01E01.mkv")
    make_video(show / "s02" / "BCS.S02E01.mkv")
    out = tmp_path / "0conv" / "web" / "series" / "Better Call Saul"
    report = str(tmp_path / "report.json")
    args = ["-d", str(show), "-o", str(out), "-k", "-f", "-s", "50", "-r", report]
    assert ce.main(args) == 0
    assert sorted(os.path.relpath(os.path.join(p, f), str(out)) for p, _, fs in os.walk(str(out)) for f in fs) == \
        [os.path.join("s01", "BCS.S01E01.mp4"), os.path.join("s02", "BCS.S02E01.mp4")]

    # A new season arrives: only it is converted
    make_video(show / "s03" / "BCS.S03E01.mkv")
    assert ce.main(args) == 0
    r = json.load(open(report))
    assert r["counts"] == {"converted": 1, "exists": 2, "skipped": 0, "failed": 0}
    assert r["videos"][2]["output"] == os.path.join("s03", "BCS.S03E01.mp4")


@needs_ffmpeg
def test_local_copy(tmp_path, monkeypatch):
    folder = tmp_path / "share" / "Show"
    make_video(folder / "Show.S01E01.mkv")
    make_video(folder / "Show.S01E02.mkv", subs=())
    with open(str(folder / "Show.S01E02.en.srt"), "w") as f:
        f.write(SRT)
    report = str(tmp_path / "r.json")
    assert ce.main(["-d", str(folder), "-o", str(folder / "0out"), "-s", "50", "-lc", "-r", report]) == 0
    assert sorted(os.listdir(str(folder / "0out"))) == ["Show.S01E01.mp4", "Show.S01E02.mp4"]

    # Short of space: straight from the source
    monkeypatch.setattr(ce.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 10))
    os.remove(str(folder / "0out" / "Show.S01E01.mp4"))
    assert ce.main(["-d", str(folder), "-o", str(folder / "0out"), "-s", "50", "-lc"]) == 0


@needs_ffmpeg
def test_video_copy_keeps_the_channels_and_the_light_version_is_stereo(tmp_path):
    src = make_video(tmp_path / "s.mkv", audio=("eng",), subs=(), pix_fmt="yuv420p")
    five = str(tmp_path / "lib" / "Five.mkv")
    os.makedirs(os.path.dirname(five))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-c:a", "ac3",
                    "-ac", "6", five], check=True)

    def channels(path):
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=channels", "-of", "csv=p=0", path],
                           capture_output=True, text=True, check=True)
        return [int(x) for x in r.stdout.split()]

    assert channels(five) == [6]
    assert ce.main(["-d", five, "-o", str(tmp_path / "orig"), "-q", "30", "--video_copy"]) == 0
    assert channels(str(tmp_path / "orig" / "Five.mp4")) == [6]  # the original quality: 5.1 stays 5.1
    assert ce.main(["-d", five, "-o", str(tmp_path / "light"), "-s", "50", "--keep_tracks"]) == 0
    assert channels(str(tmp_path / "light" / "Five.mp4")) == [2]  # the light version is stereo


@needs_ffmpeg
def test_every_result_has_its_moov_in_front(tmp_path):
    # A light version (two passes, -size_target) and a crf one: a browser must not ask for the end of the file first
    for extra in (["--size_target=200"], []):
        src = make_video(tmp_path / ("src%d" % len(extra)) / "ep.mkv", audio=("rus", "eng"), subs=("eng",), pix_fmt="yuv420p")
        out = str(tmp_path / ("out%d" % len(extra)))
        assert ce.main(["-d", src, "-o", out, "--keep_tracks", "-q", "30"] + extra) == 0
        import faststart
        assert not faststart.at_the_end(os.path.join(out, "ep.mp4"))
