#!/usr/bin/python3
"""Converts a movie or a whole season to MP4 (H.264 + AAC stereo) with English
subtitles burnt in. Picks the audio and subtitle tracks itself and never
touches the source files. Runs on Linux, macOS and Windows; needs only
Python 3.8+ and ffmpeg/ffprobe in PATH. See README.md."""

import argparse
import datetime
import json
import math
import os
from os.path import basename, dirname, isdir, join, realpath, relpath, splitext
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

VIDEO_EXTS = (".avi", ".m4v", ".mkv", ".mp4")
SUBS_EXTS = (".srt",)
# Audio tracks in files of their own, a dub next to the video: <video>.ru.mka as arrange.py names it
AUDIO_EXTS = (".mka", ".ac3", ".eac3", ".dts", ".aac", ".m4a", ".flac", ".opus")
# Subtitle codecs libass can draw. Picture subtitles (PGS, VobSub) it cannot
TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")
# S01E02, s04x03, S01.E02, then 6x01. Only the file name is searched: a folder
# called 1920x1080 is not an episode
EPISODE = [re.compile(r"s(\d{1,2})[ ._-]?[ex](\d{1,3})", re.IGNORECASE),
           re.compile(r"(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)", re.IGNORECASE)]
# The season of a folder: s03 (as arranged), Show.S04.1080p, Season 4, (3 season), 3 сезон
SEASON = [re.compile(r"(?:^|[^a-z])s(\d{1,2})(?![e\d])", re.IGNORECASE),
          re.compile(r"(?:season|сезон)[ ._-]*(\d{1,2})(?!\d)", re.IGNORECASE),
          re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th|-?й)?[ ._-]*(?:season|сезон)", re.IGNORECASE)]
# A number without a season, for lectures and the like: Лекция #10, Lecture 10, Серия 3, Part 2,
# then #10, then a number first: 1-Title, 01. Title (not 2001.A.Space.Odyssey)
NUMBER = [re.compile(r"\b(?:лекция|lecture|серия|episode|эпизод|часть|part|урок|lesson)[ ._-]*(?:#|№)?[ ._-]*(\d{1,3})(?!\d)",
                     re.IGNORECASE),
          re.compile(r"[#№][ ._-]*(\d{1,3})(?!\d)"),
          re.compile(r"^(\d{1,3})(?=[ ._-])")]
# en, eng, english as a word, also 2xEng from release names
ENGLISH = re.compile(r"(?:^|[^a-z])(?:\d+x)?(?:en|eng|english)(?:[^a-z]|$)", re.IGNORECASE)
# Worse kinds of subtitles: forced has only the foreign bits, SDH adds [door creaks]
FORCED = re.compile(r"forced", re.IGNORECASE)
SDH = re.compile(r"(?:^|[^a-z])(?:sdh|hi|cc)(?:[^a-z]|$)", re.IGNORECASE)
SAMPLE = re.compile(r"(?:^|[^a-z])sample(?:[^a-z]|$)", re.IGNORECASE)
BAD_CHARS = [' ', '(', ')', '[', ']', '\'', '«', '»', ',', '’']
# Release junk in a file name, word by word: from the first one after the title and the episode on, the
# rest of the name goes. Quality, source, service, codec, audio, dub, release groups and sites
JUNK = re.compile(r"""\d{3,4}[pi] | [48]k | uhd | web-?dl(?:rip)? | web-?rip | [bh]d-?rip | br-?rip | blu-?ray
    | bd-?remux | remux | hybrid | hdtv(?:rip)? | dvd-?rip | dvd[59] | sat-?rip | tv-?rip | hd-?rip
    | amzn | hmax | dsnp | atvp | nf | [xh]\.?26[45] | hevc | avc | xvid | divx | 10-?bit | sdr | hdr(?:10)?\+?
    | aac[\d.]* | e?ac-?3 | ddp | ddp?\+?\d(?:\.\d)? | dts(?:-hd)? | truehd | atmos | flac
    | \d+x(?:rus|eng|ukr) | mvo | dvo | avo | subs | repack | proper
    | teamhd | rgzsrutracker | rutracker | rutor | nnmclub | hdclub | kvk | casstudio | goblin | aktep | lostfilm
    | newstudio | baibako | coldfilm | alexfilm | kubik | multreactor | filiza | dfcbit""", re.IGNORECASE | re.VERBOSE)
# Junk only before more junk or at the end: Rus.Eng.TeamHD, by.AKTEP, but Charlotte's Web
WEAK = re.compile(r"web|dvd|sat|rus|eng|ukr|multi|by", re.IGNORECASE)
# The end of a site's name in brackets: [rutracker.org]
SITE = re.compile(r"ru|org|com|net|tv|info|me|su|to", re.IGNORECASE)
# The words of a name; H.264 and DD5.1 are one word each
WORD = re.compile(r"[hx]\.26[45]|ddp?\+?\d\.\d|[^\s._\[\](){},;]+", re.IGNORECASE)
BRACKETS = re.compile(r"\[[^\[\]]*\]|\([^()]*\)")

def parse_resolution(resolution):
    try:
        width, height = map(int, resolution.split('x'))
        return width, height
    except ValueError:
        raise argparse.ArgumentTypeError("Resolution must be in the format "\
                                         "WIDTHxHEIGHT (e.g., 1280x1024)")

def parse_args(argv=None):
    cfg = {
        "audio_enforce": -1,
        "audio_lang": "eng",
        "fixup_names": False,
        "keep_tree": False,
        "local_copy": False,
        "max_height": None,
        "root_dir": os.getcwd(),
        "out_dir": os.getcwd(),
        "overwrite": False,
        "report": None,
        "verbose": False,
        "settings_video": None,
        "video_fit": None,
        "settings_subtitles": None,
        "subtitles_disabled": None,
        "ignore_no_subtitles": False,
        "keep_tracks": False,
        "video_copy": False,
        "keep_channels": False,
        "name_suffix": "",
        "timestamp": False,
        "test_mode": False,
        "a_stream": None,
        "quality": 16,
        "size_target": None
    }

    parser = argparse.ArgumentParser()

    parser.add_argument("-as", "--astream",
                        help="Do not guess audio track, set it explicitly.",
                        type=str)

    parser.add_argument("-al", "--audio_lang",
                        help="Language of the audio track to pick. Default: eng.",
                        type=str)

    parser.add_argument("-d", "--directory",
                        help="Scan given directory or take one video file, instead of current directory.",
                        type=str)

    parser.add_argument("-f", "--fixup_names",
                        help="Output file names without release junk (1080p, WEB-DL, the group) and special "
                             "characters. Source files are never renamed.",
                        action="store_true")

    parser.add_argument("-ae", "--audio_enforce",
                        help="If failed to guess - use specified track number.",
                        type=int)

    parser.add_argument("-k", "--keep_tree",
                        help="Keep the source's subfolders in the output: s01/x.mkv -> OUTPUT/s01/x.mp4.",
                        action="store_true")

    parser.add_argument("-lc", "--local_copy",
                        help="Copy each video to the local temp folder first: for sources on a network share.",
                        action="store_true")

    parser.add_argument("-mh", "--max_height",
                        help="Scale a taller video down to this height, keeping its shape: 1080 for a 4K source.",
                        type=int)

    parser.add_argument("-o", "--output",
                        help="Set output directory.",
                        type=str)

    parser.add_argument("-q", "--quality",
                        help="Set video quality. Google H264's crf for details. Default: 16.",
                        type=int)

    parser.add_argument("-r", "--report",
                        help="Write a JSON report here, updated after every video.",
                        type=str)

    parser.add_argument("-s", "--size_target",
                        help="Set target video bitrate in kbs/s.",
                        type=int)

    parser.add_argument("-t", "--test",
                        help="Do a single conversion.",
                        action="store_true")

    parser.add_argument("-sv", "--settings_video",
                        help="Video settings to pass to video filters, for example:",
                        type=str)

    parser.add_argument("-ss", "--settings_subtitles",
                        help="Subtitles settings to pass to libass, for example",
                        type=str)

    parser.add_argument("-sd", "--subtitles_disabled",
                        help="Do not burn in subtitles.",
                        action="store_true")

    parser.add_argument("-ins", "--ignore_no_subtitles",
                        help="Proceed without subtitles if English track not found.",
                        action="store_true")

    parser.add_argument("-kt", "--keep_tracks",
                        help="Keep every audio track (AAC stereo, the language's one is the default) and every "
                             "text subtitle track (mov_text) as tracks of their own, and burn nothing in. An "
                             "English .srt next to the video comes along. Picture subtitles (PGS, VobSub) cannot "
                             "go into an mp4 and are left out. The mp4 muxer flags the first subtitle track as "
                             "default whatever is asked.",
                        action="store_true")

    parser.add_argument("-vc", "--video_copy",
                        help="Copy the video as it is, no re-encoding: the original picture in an mp4 with every "
                             "audio track in AAC and every text subtitle track, as --keep_tracks (which it implies). "
                             "Only for H.264 8-bit (yuv420p), what browsers play; another video is skipped with "
                             "that reason. Nothing that changes the picture goes with it: --timestamp, "
                             "--size_target, --max_height, --video_fit, --settings_video.",
                        action="store_true")

    parser.add_argument("-kc", "--keep_channels",
                        help="With --keep_tracks: every audio track keeps the channels it has (5.1 stays 5.1) instead "
                             "of stereo, while the picture is still re-encoded (to H.264 8-bit, HDR tone-mapped): the "
                             "original made playable in place from a source --video_copy cannot take (HEVC, MPEG-4, VP9).",
                        action="store_true")

    parser.add_argument("-ns", "--name_suffix",
                        help="Added to the name of every result before .mp4, say .original: two versions of "
                             "one episode in a player (Jellyfin lists them by file name) tell themselves apart. "
                             "{bitrate} in it becomes 1600k for --size_target=1600, the source's rounded bitrate "
                             "(10M) with --video_copy, crf16 otherwise.",
                        type=str, default="")

    parser.add_argument("-ts", "--timestamp",
                        help="Burn in the time from the start, mm:ss (hh:mm:ss for an hour or longer), "
                             "in the top right corner, with a progress bar under it.",
                        action="store_true")

    parser.add_argument("-v", "--verbose",
                        help="Be verbose (TODO: make it integer).",
                        action="store_true")

    parser.add_argument("-vf", "--video_fit",
                        help="Fit video stream to given resolution by using" \
                        "scale and crop filters",
                        type=parse_resolution)

    parser.add_argument("-y", "--yes",
                        help="Convert again even if the output file exists.",
                        action="store_true")

    args = parser.parse_args(argv)

    cfg["a_stream"] = args.astream
    if args.audio_lang: cfg["audio_lang"] = args.audio_lang.lower()
    if args.directory: cfg["root_dir"] = args.directory
    cfg["fixup_names"] = args.fixup_names
    cfg["keep_tree"] = args.keep_tree
    cfg["local_copy"] = args.local_copy
    if args.max_height: cfg["max_height"] = args.max_height
    if args.audio_enforce is not None: cfg["audio_enforce"] = args.audio_enforce
    if args.output: cfg["out_dir"] = args.output
    cfg["report"] = args.report
    cfg["verbose"] = args.verbose
    if args.settings_video: cfg["settings_video"] = args.settings_video
    if args.settings_subtitles: cfg["settings_subtitles"] = args.settings_subtitles
    cfg["test_mode"] = args.test
    cfg["overwrite"] = args.yes
    cfg["subtitles_disabled"] = args.subtitles_disabled
    cfg["ignore_no_subtitles"] = args.ignore_no_subtitles
    cfg["keep_tracks"] = args.keep_tracks or args.video_copy or args.keep_channels
    cfg["video_copy"] = args.video_copy
    cfg["keep_channels"] = args.keep_channels
    cfg["name_suffix"] = args.name_suffix
    cfg["timestamp"] = args.timestamp
    if args.quality is not None: cfg["quality"] = args.quality
    if args.size_target is not None: cfg["size_target"] = args.size_target

    if args.video_fit is not None:
        cfg["video_fit"] = args.video_fit # w, h
        if args.settings_video is not None:
            print("WRN: --settings_video switch should not contain crop or " \
                  "scale filters. This is for subtitles mostly until it is " \
                  "extracted into separate option.")

    if args.video_copy:
        clash = [name for name, on in (("--timestamp", args.timestamp),
                                       ("--size_target", args.size_target is not None),
                                       ("--max_height", args.max_height),
                                       ("--video_fit", args.video_fit is not None),
                                       ("--settings_video", args.settings_video)) if on]
        if clash:
            parser.error("--video_copy copies the picture as it is, it cannot go with " + ", ".join(clash))

    return cfg

def season_episode(path):
    """(season, episode) when the path names the season, or None. Without S01E02 in the name, a name like
    "Show - 301 - Title.mkv" in a folder of season 3 is s03e01: the season from the nearest folder that
    names one, then exactly one number of that season and two digits in the name (not x264, 1080p)."""
    name = basename(path)
    for regex in EPISODE:
        m = regex.search(name)
        if m:
            return int(m.group(1)), int(m.group(2))
    season = folder_season(path)
    if season is not None:
        eps = set(re.findall(r"(?<![\dxh])%d(\d{2})(?![\dpi])" % season, name, re.IGNORECASE))
        return (season, int(eps.pop())) if len(eps) == 1 and season else None
    return None

def folder_season(path):
    """The season the nearest folder of path names: s03, Season 3, (3 season), 3 сезон; or None."""
    folder = dirname(path)
    while basename(folder):
        season = next((int(m.group(1)) for m in (r.search(basename(folder)) for r in SEASON) if m), None)
        if season is not None:
            return season
        folder = dirname(folder)
    return None

def number_of(path):
    """The episode in a file name that names no season: Лекция #10, Lecture 10, 1-Title, 01. Title; or None."""
    name = splitext(basename(path))[0]
    for regex in NUMBER:
        m = regex.search(name)
        if m:
            return int(m.group(1))
    return None

def episode_of(path):
    """(season, episode) from a file name, or None: season_episode, else a number without a season
    (number_of) is an episode of the season its folder names, or of season 1."""
    ep = season_episode(path)
    if ep:
        return ep
    n = number_of(path)
    return (folder_season(path) or 1, n) if n is not None else None

def clean_name(name):
    """Special characters to dots, runs of dots to one:
    "Some Show (2001) [x].mkv" -> "Some.Show.2001.x.mkv"."""
    for char in BAD_CHARS:
        name = name.replace(char, '.')
    return re.sub(r'\.\.+', '.', name).lstrip('.')

def junk(word, weak=False):
    """Whether a word of a name is release junk: 1080p, WEB-DL, x264-GROUP; with weak, also Rus, Web."""
    return bool(JUNK.fullmatch(word) or JUNK.fullmatch(word.split("-")[0]) or weak and WEAK.fullmatch(word))

def numbered(name):
    """The episode in a name numbered without a season (Лекция #5, 1-Title), or None."""
    return None if any(r.search(name) for r in EPISODE) else number_of(name + ".x")

def number_width(names):
    """Digits for the episodes of names numbered without a season, so that they sort: 2 for Лекция #5 …
    Лекция #12; None when nothing needs padding."""
    numbers = [n for n in map(numbered, names) if n is not None]
    return len(str(max(numbers))) if numbers and max(numbers) >= 10 else None

def tidy_name(stem, width=None):
    """A name without its release junk, no extension:
    The.Big.Bang.Theory.S03E06.1080p.BluRay.Rus.Eng.TeamHD -> The.Big.Bang.Theory.S03E06,
    How to Train Your Dragon (IMAX) 2025  BDRip,720p -> How to Train Your Dragon (IMAX) 2025.
    Brackets go when they hold junk only: [HDCLUB], [rutracker.org]. Nothing before the episode goes,
    nor the last word of the title. With width, the episode of a name numbered without a season gets
    leading zeros: Лекция #5 -> Лекция #05."""
    def all_junk(m):
        words = WORD.findall(m.group(0))
        return words and all(junk(w, weak=True) or SITE.fullmatch(w) for w in words)

    name = BRACKETS.sub(lambda m: "" if all_junk(m) else m.group(0), stem)
    marker = next((m for r in EPISODE + NUMBER for m in [r.search(name)] if m), None)
    words = list(WORD.finditer(name))
    title = False
    for i, w in enumerate(words):
        if w.start() < (marker.end() if marker else 0):
            title = True
            continue
        if title and junk(w.group()):
            name = name[:w.start()]
            break
        if title and junk(w.group(), weak=True):
            # Weak junk counts when the first word after it that is not weak junk is junk, or none is
            after = next((v.group() for v in words[i + 1:] if not WEAK.fullmatch(v.group())), None)
            if after is None or junk(after):
                name = name[:w.start()]
                break
        title = title or not junk(w.group(), weak=True)
    name = re.sub(r"\.{2,}", ".", re.sub(r" {2,}", " ", name)).strip(" ._-,;")
    if not name:
        return stem
    for left, right in ("()", "[]"):
        # Cut inside brackets: Title (2019, 1080p) -> Title (2019)
        if name.count(left) > name.count(right):
            name += right
    if width and numbered(name) is not None:
        m = next(m for r in NUMBER for m in [r.search(name)] if m)
        name = name[:m.start(1)] + m.group(1).zfill(width) + name[m.end(1):]
    return name

def tidy_file(name, width=None):
    """tidy_name of a file name, the extension kept."""
    stem, ext = splitext(name)
    return tidy_name(stem, width) + ext

BETWEEN_WORDS = re.compile(r"[\s()\[\]{}«»,;]+")

def dotted(stem):
    """A name with dots between its words: spaces, brackets, commas to dots, and a dash standing between
    words with them: "Rick and Morty - 301 - Pilot" -> "Rick.and.Morty.301.Pilot", "Film (2019)" ->
    "Film.2019". Spider-Man keeps its dash, Cat's its apostrophe, Fargo_S01 its underscore."""
    return re.sub(r"[.-]*\.[.-]*", ".", BETWEEN_WORDS.sub(".", stem)).strip(".") or stem

def library_name(name, folder=False, width=None):
    """The name a video gets in the library: no release junk (tidy_name, width as there), dots between the
    words. "The Secret Life of Pets 2 (2019) 1080p.mkv" -> "The.Secret.Life.of.Pets.2.2019.mkv". A folder's
    name keeps no extension: Show.S01.1080p -> Show.S01."""
    stem, ext = (name, "") if folder else splitext(name)
    return dotted(tidy_name(stem, width)) + ext

def title_of(stem):
    """What a player shows for a file: its name, dots and underscores as spaces when it has no spaces."""
    return stem if " " in stem else re.sub(r"[._]+", " ", stem).strip()

def filter_path(path):
    """A path as a value inside -vf. ffmpeg unescapes it twice, first as a
    filtergraph, then as an option value, so it is escaped for both."""
    if os.sep == "\\":
        # C:/x and //host/share/x work on Windows and need no backslashes
        path = path.replace("\\", "/")
    for char in "\\':":
        path = path.replace(char, "\\" + char)
    for char in "\\'[],;":
        path = path.replace(char, "\\" + char)
    return path

OTHER_VIDEO_EXTS = (".m2ts", ".mts", ".ts", ".vob", ".mov", ".wmv", ".webm", ".flv", ".mpg", ".mpeg", ".iso")


def why_no_videos(root):
    """What the folder holds instead of videos, for the message and the bot: a Blu-ray or DVD structure, or
    files of a kind not converted."""
    if not isdir(root):
        return ""
    found, bdmv, dvd = {}, False, False
    for path, dirs, files in os.walk(root):
        bdmv = bdmv or basename(path).upper() == "BDMV"
        dvd = dvd or basename(path).upper() == "VIDEO_TS"
        for fn in files:
            ext = splitext(fn)[1].lower()
            if ext in OTHER_VIDEO_EXTS:
                found[ext] = found.get(ext, 0) + 1
    if not found:
        return ""
    files = ", ".join("%d %s" % (n, ext) for ext, n in sorted(found.items(), key=lambda x: -x[1]))
    disc = "a Blu-ray disc (BDMV): " if bdmv else "a DVD (VIDEO_TS): " if dvd else ""
    return ": %s%s, only %s are converted" % (disc, files, " ".join(VIDEO_EXTS))


def scan_videos(cfg):
    """Videos and English .srt files under root_dir. root_dir can be a single
    video: then its subtitles are the .srt files next to it named after it."""
    root = cfg["root_dir"]
    print("INFO: Searching for video files")
    if not isdir(root):
        folder, stem = dirname(root) or ".", splitext(basename(root))[0]
        s_list = [join(folder, f) for f in sorted(os.listdir(folder))
                  if f.lower().endswith(SUBS_EXTS) and f.startswith(stem) and ENGLISH.search(f[len(stem):])]
        return [root], s_list

    out = realpath(cfg["out_dir"])
    v_list = []
    s_list = []
    for path, dirs, files in os.walk(root):
        if cfg["verbose"]: print("DBG: Entering", path)
        # Results may live inside the source (0out next to the episodes): never convert them again
        dirs[:] = sorted(d for d in dirs if realpath(join(path, d)) != out)
        for fn in sorted(files):
            full = join(path, fn)
            rel = relpath(full, root)
            if fn.lower().endswith(VIDEO_EXTS):
                if SAMPLE.search(rel):
                    print("INFO: sample, skipped:", rel)
                    continue
                v_list.append(full)
            elif fn.lower().endswith(SUBS_EXTS):
                # The path inside the torrent counts (Sub.Eng/01.srt), not the torrent's own name
                if ENGLISH.search(rel):
                    s_list.append(full)
                elif cfg["verbose"]:
                    print("DBG: not English subtitles:", rel)

    return v_list, s_list

def subtitles_rank(path):
    """Lower is better: full subtitles over SDH over forced, then the bigger file."""
    name = join(basename(dirname(path)), basename(path))
    kind = 2 if FORCED.search(name) else 1 if SDH.search(name) else 0
    return kind, -os.path.getsize(path)

def best_subtitles(paths):
    return min(paths, key=subtitles_rank) if paths else None

def analyze_episodes(cfg, v_list, s_list):
    """(season, episode, video, external subtitles or None) for every video.
    A movie takes the best English .srt there is. An episode takes the best one
    with its season and episode, otherwise subtitles inside the video are used."""
    if len(v_list) == 1:
        print("INFO: Detected single video. Treat it as a movie")
        return [(None, None, v_list[0], best_subtitles(s_list))]

    print("INFO: Looks like directory contains series.")
    by_episode = {}
    for s in s_list:
        ep = episode_of(s)
        if ep is None:
            print("WRN: no season and episode in the name, ignored:", s)
            continue
        by_episode.setdefault(ep, []).append(s)

    e_list = []
    for v in v_list:
        ep = episode_of(v)
        if ep is None:
            print("WRN: looks like filenames are not in sXXeYY or sXXxYY format. External subtitles match won't work:", v)
            e_list.append((None, None, v, None))
            continue
        subs = best_subtitles(by_episode.get(ep, []))
        if subs:
            print("MATCHED:", v, subs)
        e_list.append((ep[0], ep[1], v, subs))
    return e_list

def probe(cfg, video):
    """The video's streams as ffprobe sees them, or None."""
    cmd = ["ffprobe", "-v", "error", "-of", "json", "-show_entries",
           "stream=index,codec_type,codec_name,profile,pix_fmt,color_transfer,width,height,sample_aspect_ratio,channel_layout:"
           "stream_tags=language,title:"
           "stream_disposition=attached_pic,forced,hearing_impaired",
           "-i", video]
    if cfg["verbose"]: print("DBG:", cmd)
    res = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        print("ERR: ffprobe failed:", res.stderr.strip()[-500:])
        return None
    return json.loads(res.stdout).get("streams", [])

def duration_of(video):
    """The video's length in seconds as ffprobe sees it, or None."""
    res = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_entries", "format=duration", "-i", video],
                         capture_output=True, encoding="utf-8", errors="replace")
    try:
        return float(json.loads(res.stdout)["format"]["duration"])
    except (ValueError, KeyError, TypeError):
        return None

def bitrate_text(bits_per_second):
    """1600000 -> 1600k, 9912921 -> 10M: what a player shows to tell two versions apart."""
    if bits_per_second >= 1_000_000:
        return "%dM" % max(1, round(bits_per_second / 1e6))
    return "%dk" % max(1, round(bits_per_second / 1e3))

def bitrate_label(cfg, video):
    """For {bitrate} in --name_suffix, known before the conversion starts, so that "already there" can be told by
    the name: the wanted bitrate when there is one (--size_target, 1600k); the bitrate of the source when the
    picture is copied (--video_copy, the whole file's, which the copy comes close to); else the quality (crf16)."""
    if cfg["video_copy"]:
        res = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_entries", "format=bit_rate", "-i", video],
                             capture_output=True, encoding="utf-8", errors="replace")
        try:
            return bitrate_text(float(json.loads(res.stdout)["format"]["bit_rate"]))
        except (ValueError, KeyError, TypeError):
            return "orig"
    if cfg["size_target"]:
        return "%dk" % cfg["size_target"]
    return "crf%s" % cfg["quality"]

def tag(stream, name):
    return (stream.get("tags") or {}).get(name, "")

def flag(stream, name):
    return (stream.get("disposition") or {}).get(name, 0) == 1

def is_lang(stream, lang):
    """eng matches eng and en."""
    return tag(stream, "language").lower() in (lang, lang[:2])

def pick_video(streams):
    """The first video stream that is not a cover picture."""
    for s in streams:
        if s.get("codec_type") == "video" and not flag(s, "attached_pic"):
            return s
    return None

def external_audio(cfg, video):
    """An audio file next to the video in the wanted language: <video>.ru.mka, <video>.rus.ac3; or None."""
    stem, lang = splitext(video)[0], cfg["audio_lang"]
    for code in dict.fromkeys((lang[:2], lang)):
        for ext in AUDIO_EXTS:
            if os.path.isfile(stem + "." + code + ext):
                return stem + "." + code + ext
    return None

def pick_audio(cfg, streams, external=None):
    """("0:N", why), ("1:a:0", why) for the external audio file, or (None, why). A track tagged with the
    language first, then --audio_enforce, then the external file, then a guess among untagged tracks."""
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    lang = cfg["audio_lang"]
    for s in audio:
        if is_lang(s, lang):
            return "0:%d" % s["index"], "%s by language tag" % lang
    print("WRN: cannot find %s audio track by language tag." % lang)
    if cfg["audio_enforce"] != -1:
        print("INF: enforcing track", cfg["audio_enforce"])
        return "0:%d" % cfg["audio_enforce"], "enforced"
    if external:
        print("INFO: OK: %s audio in a file of its own: %s" % (lang, external))
        return "1:a:0", "external " + basename(external)
    # Without tags (.avi) English is usually the second track, Russian the first
    nth = 1 if lang == "eng" else 0
    if len(audio) <= nth:
        return None, "no %s audio track: %d audio tracks, none tagged %s" % (lang, len(audio), lang)
    print("WRN: falling back to audio track %d of %d" % (nth + 1, len(audio)))
    return "0:%d" % audio[nth]["index"], "track %d of %d, untagged" % (nth + 1, len(audio))

def pick_subtitles(streams):
    """(si, why) for English text subtitles inside the video, or (None, why).
    si counts subtitle streams only, as the subtitles filter wants it."""
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    english = [(i, s) for i, s in enumerate(subs)
               if re.search("eng", tag(s, "language"), re.IGNORECASE) or re.search("eng", tag(s, "title"), re.IGNORECASE)]
    if not english:
        return None, "no English subtitles in the video or next to it"
    text = [(i, s) for i, s in english if s.get("codec_name") in TEXT_SUBS]
    if not text:
        return None, "English subtitles in the video are pictures (%s), they cannot be burnt in" % english[0][1].get("codec_name")

    def rank(pair):
        s = pair[1]
        kind = (2 if flag(s, "forced") or FORCED.search(tag(s, "title"))
                else 1 if flag(s, "hearing_impaired") or SDH.search(tag(s, "title")) else 0)
        return kind, pair[0]

    i, s = min(text, key=rank)
    return i, "inside, subtitle track %d %s" % (i + 1, tag(s, "title") or tag(s, "language"))

HDR_TRANSFERS = ("smpte2084", "arib-std-b67")  # PQ (HDR10, Dolby Vision's base layer) and HLG

def is_hdr(v):
    """The video stream is HDR: its picture is written for a brighter and wider range than a screen of the web or a car
    shows, and without a conversion it comes out pale and grey."""
    return (v.get("color_transfer") or "") in HDR_TRANSFERS

# HDR to SDR as ffmpeg's documentation does it: to linear light, to the primaries of bt709, Hable's curve (it keeps the
# highlights and does not clip them), back to the gamma of bt709 in 8-bit 4:2:0 limited range
TONEMAP = ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709", "tonemap=tonemap=hable:desat=0",
           "zscale=t=bt709:m=bt709:r=tv", "format=yuv420p"]
SDR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
_filters = None

def has_filters(*names):
    """This ffmpeg has all these filters (zscale needs libzimg, which not every build has)."""
    global _filters
    if _filters is None:
        res = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, encoding="utf-8", errors="replace")
        _filters = {line.split()[1] for line in res.stdout.splitlines() if len(line.split()) > 2 and line.startswith(" ")}
    return all(n in _filters for n in names)

def video_copyable(v):
    """For --video_copy: (True, "") when the video stream can go into the mp4 as it is and plays in a browser:
    H.264, 8 bits, 4:2:0 (High 10, 4:4:4 and the like are not played by phones and browsers). Else (False, why)."""
    codec, pix_fmt, profile = v.get("codec_name"), v.get("pix_fmt") or "", v.get("profile") or ""
    if codec != "h264":
        return False, "the video is %s, not H.264: it cannot be copied for browsers, use a profile that re-encodes" % codec
    if pix_fmt != "yuv420p" or "10" in profile or "4:" in profile:
        return False, "the video is H.264 %s %s, not 8-bit 4:2:0: browsers do not play it, use a profile that re-encodes" % (
            profile or "?", pix_fmt or "?")
    return True, ""

def keep_audio(cfg, streams):
    """For --keep_tracks: (the indexes of every audio stream, the position of the default one among them, why).
    The default is the track the other profiles would take (the wanted language, --astream, --audio_enforce),
    else the first; ([], 0, why) when the video has no audio at all."""
    audio = [s["index"] for s in streams if s.get("codec_type") == "audio"]
    if not audio:
        return [], 0, "no audio tracks"
    astream = cfg["a_stream"] or pick_audio(cfg, streams)[0]
    wanted = int(astream.split(":")[1]) if astream and re.fullmatch(r"0:\d+", astream) else None
    default = audio.index(wanted) if wanted in audio else 0
    return audio, default, "all %d, track %d is the default" % (len(audio), default + 1)

def keep_subtitles(streams):
    """For --keep_tracks: (the indexes of the text subtitle streams, the picture ones that cannot go into an mp4)."""
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    return ([s["index"] for s in subs if s.get("codec_name") in TEXT_SUBS],
            [s["index"] for s in subs if s.get("codec_name") not in TEXT_SUBS])

def long_cue_streams(video, limit=3600):
    """The indexes of the subtitle streams of a file that have a cue longer than limit seconds. A broken release has one cue
    of hours (a cue of 17 hours seen): the mp4 muxer refuses it ("Application provided duration ... is invalid") and the whole
    conversion fails, so such a track is left out. One ffprobe pass over the subtitle packets only."""
    res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", "packet=stream_index,duration_time",
                          "-of", "csv=p=0", "-i", video], capture_output=True, encoding="utf-8", errors="replace")
    bad = set()
    for line in res.stdout.splitlines():
        index, _, seconds = line.partition(",")
        try:
            if float(seconds) > limit:
                bad.add(int(index))
        except ValueError:
            continue
    return bad

def aac_channels(layout):
    """The channel count to ask of the AAC encoder for a layout it cannot write, else None. The encoder takes up to 7.1 but not
    the layouts with height channels (5.1.2, 7.1.2, 7.1.4: Atmos beds): it stops with "Could not open encoder". The heights are
    folded into the bed: 5.1.x gives 6 channels, 7.1.x gives 8."""
    m = re.fullmatch(r"(\d)\.(\d)\.(\d+)(?:\(.*\))?", layout or "")
    if not m:
        return None
    return int(m.group(1)) + int(m.group(2))

def keep_options(audio, default, subs, external_subs, stereo=True, layouts=None):
    """The ffmpeg options of --keep_tracks: (audio, subtitles). Every audio stream goes to AAC with
    its language and title, in stereo (--video_copy keeps the channels the track has: stereo=False);
    the default one is put first and is the only one marked, the others follow in
    their order. First and default have to be the same track: a browser plays the track marked default, while
    Jellyfin takes the first track for the one the browser plays and remuxes only for another, so with a
    default that is not first, choosing the first track played the default one instead. The subtitle streams
    (and an external .srt, taken as English, which is how best_subtitles picks it) go to mov_text. No subtitle
    is asked to be the default, but the mp4 muxer marks the first track of every kind as default whatever is
    asked (checked with ffmpeg 9.1), so the first subtitle track carries the flag; a player decides whether
    that shows it."""
    opts_a = []
    for index in [audio[default]] + [a for n, a in enumerate(audio) if n != default]:
        opts_a += ["-map", "0:%d" % index]
    opts_a += ["-c:a", "aac"] + (["-ac", "2"] if stereo else [])
    if not stereo:
        for n, index in enumerate([audio[default]] + [a for k, a in enumerate(audio) if k != default]):
            fold = aac_channels((layouts or {}).get(index))
            if fold:
                opts_a += ["-ac:a:%d" % n, str(fold)]
    for n in range(len(audio)):
        opts_a += ["-disposition:a:%d" % n, "default" if n == 0 else "0"]
    opts_s = []
    for index in subs:
        opts_s += ["-map", "0:%d" % index]
    if external_subs:
        opts_s += ["-map", "1:0", "-metadata:s:s:%d" % len(subs), "language=eng"]
    if subs or external_subs:
        opts_s += ["-c:s", "mov_text", "-disposition:s", "0"]
    return opts_a, opts_s

def non_square(v):
    """(num, den) of a video stream's sample aspect ratio when its pixels are not square, else None. A DVD's 720x480
    is stored squeezed and shown 853x480 (SAR 32:27): the shape of the picture is the stored size times this."""
    m = re.fullmatch(r"(\d+):(\d+)", v.get("sample_aspect_ratio") or "")
    if m and int(m.group(1)) and int(m.group(2)) and m.group(1) != m.group(2):
        return int(m.group(1)), int(m.group(2))
    return None

def video_filters(cfg, width, height, sar=None):
    """Crop and scale for --video_fit, or --max_height and --settings_video. sar: the pixel shape from non_square():
    the picture is first stretched to the width it is shown at, so that the crop and the scale see its real shape."""
    pre = []
    if sar:
        width = int(round(width * sar[0] / sar[1] / 2) * 2)  # the shown width, even
        pre = ["scale=w=%d:h=%d,setsar=1" % (width, height)]
    if cfg["video_fit"] is None:
        out = list(pre)
        if cfg["max_height"] and height > cfg["max_height"]:
            out.append("scale=w=-2:h=%d" % cfg["max_height"])  # -2: the width that keeps the shape, even
        return out + ([cfg["settings_video"]] if cfg["settings_video"] else [])
    fit_w, fit_h = cfg["video_fit"]
    if width <= height or fit_w <= fit_h:
        raise ValueError("video_fit works only from landscape to landscape: %dx%d to %dx%d"
                         % (width, height, fit_w, fit_h))
    d = fit_w / fit_h
    # Crop
    crop_h = width / d
    crop_h = int(round(crop_h) + (round(crop_h) % 2)) # Even int for codec
    shift_y = (height - crop_h) / 2
    crop = "crop=w="+str(width)+":h="+str(crop_h)+":x=0"+":y="+str(shift_y)
    # Scale
    scale = "scale=w="+str(fit_w)+":h="+str(fit_h)
    print("INFO: video track conversion command is", ",".join(pre + [crop, scale]))
    return pre + [crop, scale]

def frame_size(cfg, width, height, sar=None):
    """The picture's size after video_filters, which the timestamp is laid out for."""
    if cfg["video_fit"] is not None:
        return cfg["video_fit"]
    if not width or not height:
        return 1920, 1080
    if sar:
        width = int(round(width * sar[0] / sar[1] / 2) * 2)  # stretched to the shown width first
    if cfg["max_height"] and height > cfg["max_height"]:
        return int(round(width * cfg["max_height"] / height / 2) * 2), cfg["max_height"]
    return width, height

def clock_text(seconds, hours):
    h, rest = divmod(int(seconds), 3600)
    return ("%02d:%02d:%02d" % (h, rest // 60, rest % 60)) if hours else "%02d:%02d" % (rest // 60, rest % 60)

def progress_bar_box(width, height, hours):
    """Where the progress bar goes: (x, y, w, h) in the picture's pixels, right under the clock, as wide as the
    clock (Arial digits are 0.556 em, the colon 0.278 em) and right-aligned with it."""
    size, margin = max(16, round(height * 0.045)), max(8, round(height * 0.02))
    w = round(size * (4.0 if hours else 2.6))
    return width - margin - w, margin + round(size * 1.2), w, max(4, round(size * 0.2))

def timestamp_ass(path, width, height, seconds):
    """The time from the start as ASS subtitles, one event a second, in the top right corner, white with a
    black outline: libass burns it in as it burns subtitles, so no font file has to be found on the worker.
    hh: when the video is an hour or longer; a video of unknown length gets 6 hours of it.
    Under the clock a progress bar: a black frame, a grey track and a white fill that one \\clip animation
    grows over the whole video (vector drawings, so no font either). A video of unknown length gets no bar."""
    known = bool(seconds)
    seconds = seconds or 6 * 3600
    hours = seconds >= 3600
    size, margin = max(16, round(height * 0.045)), max(8, round(height * 0.02))
    style = ("Style: %s,Arial," + "%d,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,%d,0,9,%d,%d,%d,1"
             % (size, max(1, size // 16), margin, margin, margin))
    head = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: %d" % width, "PlayResY: %d" % height,
            "ScaledBorderAndShadow: yes", "WrapStyle: 2", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding",
            style % "TS", style % "BAR",
            "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def at(t):
        return "%d:%02d:%02d.00" % (t // 3600, t % 3600 // 60, t % 60)

    def rect(x, y, w, h, layer, colour, end, clip=""):
        """A filled rectangle from the first second to end: a vector drawing placed at x, y."""
        return ("Dialogue: %d,0:00:00.00,%s,BAR,,0,0,0,,{\\an7\\pos(%d,%d)\\p1\\bord0\\shad0\\1c&H%s&%s}"
                "m 0 0 l %d 0 l %d %d l 0 %d\n" % (layer, end, x, y, colour, clip, w, w, h, h))

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(head) + "\n")
        if known:
            x, y, w, h = progress_bar_box(width, height, hours)
            frame, end = max(1, h // 4), at(math.ceil(seconds))
            f.write(rect(x - frame, y - frame, w + 2 * frame, h + 2 * frame, 0, "000000", end))
            f.write(rect(x, y, w, h, 1, "606060", end))
            # The fill is the whole bar, clipped to nothing at the start and to all of it at the end
            f.write(rect(x, y, w, h, 2, "FFFFFF", end,
                         "\\clip(%d,%d,%d,%d)\\t(0,%d,\\clip(%d,%d,%d,%d))"
                         % (x, y, x, y + h, round(seconds * 1000), x, y, x + w, y + h)))
        for t in range(int(seconds) + 1):
            f.write("Dialogue: 0,%s,%s,TS,,0,0,0,,%s\n" % (at(t), at(t + 1), clock_text(t, hours)))

def full_speed(proc):
    """Windows 11 throttles a process that has no window (EcoQoS) and keeps it on the efficiency
    cores of a hybrid CPU: an i9 then converts on its E-cores with the P-cores idle. Opt out."""
    if os.name != "nt":
        return
    import ctypes

    class PowerThrottlingState(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    process_power_throttling, execution_speed = 4, 1
    state = PowerThrottlingState(1, execution_speed, 0)  # control execution speed, throttling off
    # Popen keeps the process handle in _handle on Windows
    ctypes.windll.kernel32.SetProcessInformation(ctypes.c_void_p(int(proc._handle)), process_power_throttling,
                                                 ctypes.byref(state), ctypes.sizeof(state))

def local_copy(path, tmp):
    """A copy of path in tmp, or path itself when the disk is short of space. Over a network share
    one copy at full speed beats ffmpeg's reads: the subtitles filter reads the whole file before
    each pass starts, then the pass reads it again, four times in all for two passes."""
    size = os.path.getsize(path)
    free = shutil.disk_usage(tmp).free
    if free < size + (2 << 30):
        print("WRN: %.1f GB free in %s, %.1f GB needed: reading over the network" % (free / 2**30, tmp, size / 2**30))
        return path
    dst = join(tmp, "source" + splitext(path)[1])
    while os.path.exists(dst):
        dst = join(tmp, "source-%d%s" % (len(os.listdir(tmp)), splitext(path)[1]))
    started = time.time()
    with open(path, "rb") as fi, open(dst, "wb") as fo:
        shutil.copyfileobj(fi, fo, 8 << 20)
    took = max(time.time() - started, 0.001)
    print("INFO: copied %s to the local disk, %.1f GB in %d s, %.0f MB/s"
          % (basename(path), size / 2**30, took, size / 2**20 / took))
    return dst

def run_ffmpeg(cmd):
    """None on success, otherwise the end of ffmpeg's error output.
    In a terminal ffmpeg shows its progress; under a worker its output is kept
    and printed only if it fails."""
    print(cmd)
    if sys.stdout.isatty():
        proc = subprocess.Popen(cmd)
        full_speed(proc)
        return None if proc.wait() == 0 else "see the output above"
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    full_speed(proc)
    _, err = proc.communicate()
    if proc.returncode == 0:
        return None
    tail = err.strip().splitlines()[-20:]
    print("\n".join(tail))
    return tail[-1] if tail else "exit code %d" % proc.returncode

def output_stem(cfg, video, width=None):
    """(name without extension, title) of a video's result: with --fixup_names without release junk
    (tidy_name), the title without it always."""
    stem = splitext(basename(video))[0]
    tidy = tidy_name(stem, width)
    return (tidy if cfg["fixup_names"] else stem), title_of(tidy)

def output_stems(cfg, videos):
    """output_stem of each video, the episodes of a folder numbered without a season padded alike. Two
    videos of a folder that would get one name keep theirs."""
    folders = {}
    for v in videos:
        folders.setdefault(dirname(v), []).append(v)
    names = {}
    for vs in folders.values():
        width = number_width([splitext(basename(v))[0] for v in vs])
        got = {v: output_stem(cfg, v, width) for v in vs}
        taken = [stem.lower() for stem, _ in got.values()]
        for v, (stem, title) in got.items():
            names[v] = (stem, title) if taken.count(stem.lower()) == 1 else (splitext(basename(v))[0], title)
    return names

def already_processed(video, streams):
    """For the in-place profiles: the source is an mkv whose audio is all AAC. It is what the replacement leaves (the mp4 turned into an
    mkv), so converting it again would only make an mp4 beside it that replaces it again; a source that was AAC from the start is as good."""
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    return video.lower().endswith(".mkv") and bool(audio) and all(s.get("codec_name") == "aac" for s in audio)

def convert_one(cfg, e):
    """Converts one video. Returns its report entry: status converted,
    exists (done before), skipped (no subtitles or audio) or failed."""
    video, ext_subs = e[2], e[3]
    stem, title = cfg.get("names", {}).get(video) or output_stem(cfg, video)
    suffix = cfg["name_suffix"].replace("{bitrate}", bitrate_label(cfg, video)) if "{bitrate}" in cfg["name_suffix"] \
        else cfg["name_suffix"]
    name = stem + suffix + ".mp4"
    if cfg["fixup_names"]:
        name = clean_name(name)
    root = cfg["root_dir"] if isdir(cfg["root_dir"]) else dirname(cfg["root_dir"]) or "."
    if cfg["keep_tree"]:
        # The season folders of a show come along: series/Show/s01/x.mkv -> OUTPUT/s01/x.mp4
        name = join(relpath(dirname(video), root), name)
    name = os.path.normpath(name)
    out = join(cfg["out_dir"], name)
    item = {"video": relpath(video, root), "output": name, "status": "", "reason": "",
            "audio": "", "subtitles": "", "seconds": 0}

    if os.path.exists(out) and not cfg["overwrite"]:
        print("INFO: already converted, skipped:", out)
        return dict(item, status="exists")

    streams = probe(cfg, video)
    if streams is None:
        return dict(item, status="failed", reason="ffprobe cannot read it")
    v = pick_video(streams)
    if v is None:
        print("ERR: cannot find video stream.")
        return dict(item, status="failed", reason="no video stream")
    print("INFO: OK: found video track 0:%d Resolution %sx%s" % (v["index"], v.get("width"), v.get("height")))
    if (cfg["video_copy"] or cfg["keep_channels"]) and already_processed(video, streams):
        print("INFO: already an mkv with AAC audio (made by this conversion or as good), left as it is:", video)
        return dict(item, status="exists")

    copy = cfg["video_copy"]  # the picture is not touched: the original quality
    if copy:
        ok, why = video_copyable(v)
        if not ok:
            print("ERR:", why)
            return dict(item, status="skipped", reason=why)
        print("INFO: OK: the video is copied as it is")

    burn, si = False, None
    keep = cfg["keep_tracks"]  # every track stays a track of its own, nothing is burnt in
    if not cfg["subtitles_disabled"] and not keep:
        if ext_subs:
            burn = True
            item["subtitles"] = "external " + relpath(ext_subs, root)
        else:
            si, why = pick_subtitles(streams)
            if si is not None:
                burn = True
                item["subtitles"] = why
            elif cfg["ignore_no_subtitles"]:
                print("WRN: %s, proceeding without subtitles." % why)
                item["subtitles"] = "none: " + why
            else:
                print("ERR:", why)
                return dict(item, status="skipped", reason=why)
        if burn:
            print("INFO: OK: subtitles", item["subtitles"])

    ext_audio = None
    if keep:
        keep_ids, keep_default, item["audio"] = keep_audio(cfg, streams)
        astream = "all" if keep_ids else None
    elif cfg["a_stream"]:
        astream, item["audio"] = cfg["a_stream"], "set explicitly"
    else:
        astream, item["audio"] = pick_audio(cfg, streams, external_audio(cfg, video))
        if astream == "1:a:0":
            ext_audio = external_audio(cfg, video)
    if not astream:
        print("ERR: no audio stream defined or guessed:", item["audio"])
        return dict(item, status="skipped", reason=item["audio"])
    print("INFO: OK: audio track", astream, item["audio"])

    keep_a = keep_s = None
    if keep:
        text_ids, picture_ids = keep_subtitles(streams)
        if picture_ids:
            print("WRN: picture subtitles cannot go into an mp4, left out: streams", picture_ids)
        item["subtitles"] = "%d text track%s%s" % (len(text_ids), "" if len(text_ids) == 1 else "s",
                                                    " and an external one" if ext_subs else "")
        # The original quality keeps its channels too (a 5.1 track stays 5.1 in AAC); the light versions are stereo
        layouts = {s["index"]: s.get("channel_layout") for s in streams if s.get("codec_type") == "audio"}
        keep_a, keep_s = keep_options(keep_ids, keep_default, text_ids, ext_subs, stereo=not (copy or cfg["keep_channels"]), layouts=layouts)
        print("INFO: OK: subtitles kept as tracks:", item["subtitles"])

    try:
        vf = [] if copy else video_filters(cfg, v.get("width") or 0, v.get("height") or 0, non_square(v))
    except ValueError as err:
        print("ERR:", err)
        return dict(item, status="failed", reason=str(err))
    hdr = not copy and is_hdr(v)
    if hdr:
        if not has_filters("zscale", "tonemap"):
            why = "the video is HDR (%s) and this ffmpeg has no zscale/tonemap filters (libzimg) to turn it into SDR" % v.get("color_transfer")
            print("ERR:", why)
            return dict(item, status="skipped", reason=why)
        # After the scale: the conversion runs on the picture that is kept, not on a 4K one
        vf += TONEMAP
        item["hdr"] = "tone-mapped to SDR"
        print("INFO: OK: HDR source (%s), tone-mapped to SDR" % v.get("color_transfer"))

    # Written under another name and renamed when complete: an interrupted run
    # leaves no half file that a later run would take for done
    part = out + ".part"
    os.makedirs(dirname(out), exist_ok=True)
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="ffmpegger-") as tmp:
        src, subs_src, audio_src = video, ext_subs, ext_audio
        if cfg["local_copy"]:
            src = local_copy(video, tmp)
            if ext_subs and src != video:
                subs_src = local_copy(ext_subs, tmp)
            if ext_audio and src != video:
                audio_src = local_copy(ext_audio, tmp)
        if keep and text_ids:
            broken = long_cue_streams(src)
            if broken & set(text_ids):
                print("WRN: subtitle streams with a cue of over an hour (broken in the source) left out:", sorted(broken & set(text_ids)))
                text_ids = [i for i in text_ids if i not in broken]
                keep_a, keep_s = keep_options(keep_ids, keep_default, text_ids, ext_subs, stereo=not (copy or cfg["keep_channels"]), layouts=layouts)
        if burn:
            subs = ("subtitles=filename=" + filter_path(subs_src) if ext_subs
                    else "subtitles=filename=%s:si=%d" % (filter_path(src), si))
            vf.append(subs + (":" + cfg["settings_subtitles"] if cfg["settings_subtitles"] else ""))
        if cfg["timestamp"]:
            ass = join(tmp, "timestamp.ass")
            timestamp_ass(ass, *frame_size(cfg, v.get("width") or 0, v.get("height") or 0, non_square(v)),
                          duration_of(src))
            vf.append("subtitles=filename=" + filter_path(ass))
            item["timestamp"] = True
        if cfg["verbose"]: print("DBG: video filter setting:", vf)

        common = ["ffmpeg", "-hide_banner", "-nostdin", "-y",
                  "-i", src, *(["-i", audio_src] if ext_audio else []),
                  *(["-i", subs_src] if keep and ext_subs else []),
                  # Video setting
                  "-map", "0:%d" % v["index"],
                  *(["-c:v", "copy"] if copy else [
                      "-c:v", "libx264",
                      # 8 bits: from a 10-bit source x264 makes High 10, which phones,
                      # browsers and cars do not play
                      "-pix_fmt", "yuv420p"]),
                  # Audio setting
                  # TODO: extract into param. These key turns sound into stereo
                  # from, say 5.1. Nothing but mono/stereo can be played on iPhone
                  *(keep_a if keep else ["-map", astream, "-c:a", "aac", "-ac", "2"]),
                  # What the car and players show instead of the release's "1x10 - Release by ..."
                  "-metadata", "title=" + title]
        if hdr:
            common += SDR_TAGS  # what the picture is now: a player must not read the HDR tags that are no longer true
        if vf:
            common += ["-vf", ",".join(vf)]

        if copy:
            # One quick pass, no bitrate: only the audio is encoded; the index at the start for seeking
            steps = [("", common + (keep_s or []) + ["-movflags", "+faststart", "-f", "mp4", part])]
        elif cfg["size_target"]:
            print("Will do two pass converion as bitrate was specified")
            rate = ["-b:v", str(cfg["size_target"]) + "k"]
            passlog = join(tmp, "pass")
            steps = [("pass 1 ", common + rate + ["-pass", "1", "-passlogfile", passlog, "-an",
                                                   "-f", "null", os.devnull]),
                     ("pass 2 ", common + rate + ["-pass", "2", "-passlogfile", passlog] + (keep_s or [])
                      + ["-movflags", "+faststart", "-f", "mp4", part])]
        else:
            steps = [("", common + ["-preset", "slower", "-crf", str(cfg["quality"])] + (keep_s or [])
                      + ["-movflags", "+faststart", "-f", "mp4", part])]
        for label, cmd in steps:
            error = run_ffmpeg(cmd)
            if error:
                print("ERR: FFmpeg %sfailed" % label)
                if os.path.exists(part):
                    os.remove(part)
                return dict(item, status="failed", reason="ffmpeg %sfailed: %s" % (label, error),
                            seconds=round(time.time() - started))
            print("OK: FFmpeg %sfinished" % label)
    try:
        fixed = fix_subtitle_boxes(part)
        if fixed:
            print("OK: the subtitle tracks set for iOS: the size of the picture, switched off (it draws them in a corner otherwise)")
    except (OSError, struct.error) as e:
        # The result is good without it (only an iPhone shows its subtitles badly): not a reason to fail
        print("WARN: subtitle track size not set: %s" % e)
    os.replace(part, out)
    return dict(item, status="converted", seconds=round(time.time() - started))

def _boxes(f, start, end):
    """(type, payload offset, box end) of the MP4 boxes between start and end."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        size, kind = struct.unpack(">I4s", f.read(8))
        header = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            return
        yield kind, pos + header, pos + size
        pos += size


def _box(f, start, end, kind):
    return next(((s, e) for k, s, e in _boxes(f, start, end) if k == kind), None)


def fix_subtitle_boxes(path, apply=True):
    """Sets the subtitle tracks of an MP4 right for iOS. ffmpeg writes a mov_text track with nothing set: the track 0x0, the
    text box 0,0,0,0, an opaque black background, and the first subtitle track switched on whatever -disposition says. A
    desktop browser draws subtitles itself and takes no notice; iOS draws a switched-on track natively, puts the text into
    the empty box (a corner of the screen, in a dark box), and the player's "Off" does not reach it. Both are needed: with
    the box set and the track still on the subtitles are in the right place and always there; with the track off and the
    box empty a track the player picks is in the corner (tried on an iPad: only both gave subtitles at the bottom that
    come when asked). So: the track size and the text box to the picture's, a black background to transparent, the
    "enabled" flag of the track cleared (a player still offers the track in its menu). A few bytes each, in the file,
    nothing is re-encoded. Idempotent. Returns [(offset, old bytes, new bytes)]; with apply false the file is not
    written, the list says what would change."""
    changes = []
    with open(path, "r+b" if apply else "rb") as f:
        f.seek(0, 2)
        moov = _box(f, 0, f.tell(), b"moov")
        if not moov:
            return changes
        traks = [(s, e) for k, s, e in _boxes(f, *moov) if k == b"trak"]

        def kind_of(s, e):
            mdia = _box(f, s, e, b"mdia")
            hdlr = _box(f, *mdia, b"hdlr") if mdia else None
            if not hdlr:
                return None, None
            f.seek(hdlr[0] + 8)  # version and flags, pre_defined, then the handler type
            return f.read(4), mdia

        def size_at(tkhd):
            f.seek(tkhd[0])  # width and height as 16.16, after the matrix
            return tkhd[0] + (88 if f.read(1)[0] == 1 else 76)

        vw = vh = 0
        for s, e in traks:
            if kind_of(s, e)[0] == b"vide":
                tkhd = _box(f, s, e, b"tkhd")
                if tkhd:
                    f.seek(size_at(tkhd))
                    vw, vh = struct.unpack(">II", f.read(8))
                break
        width, height = vw >> 16, vh >> 16
        if not (0 < width < 32768 and 0 < height < 32768):
            return changes
        for s, e in traks:
            kind, mdia = kind_of(s, e)
            if kind != b"sbtl":
                continue
            todo = []
            tkhd = _box(f, s, e, b"tkhd")
            if tkhd:
                f.seek(size_at(tkhd))
                if f.read(8) == bytes(8):
                    todo.append((size_at(tkhd), struct.pack(">II", vw, vh)))
                f.seek(tkhd[0] + 1)  # after the version byte: three bytes of flags, the first bit is "enabled"
                flags = int.from_bytes(f.read(3), "big")
                if flags & 1:
                    todo.append((tkhd[0] + 1, (flags & ~1).to_bytes(3, "big")))
            minf = _box(f, *mdia, b"minf")
            stbl = _box(f, *minf, b"stbl") if minf else None
            stsd = _box(f, *stbl, b"stsd") if stbl else None
            if stsd:
                f.seek(stsd[0] + 8)  # version, flags, entry count; then the first entry: size, type
                if f.read(8)[4:] == b"tx3g":
                    at = stsd[0] + 16 + 14  # after the type, 6 + 2 bytes of references, 4 of flags, 2 of justification
                    f.seek(at)
                    background, box = f.read(4), f.read(8)
                    if box == bytes(8):
                        todo.append((at, (bytes(4) if background == b"\0\0\0\xff" else background)
                                     + struct.pack(">hhhh", 0, 0, height, width)))
            for at, new in todo:
                f.seek(at)
                old = f.read(len(new))
                changes.append((at, old, new))
                if apply:
                    f.seek(at)
                    f.write(new)
    return changes


def write_report(cfg, report):
    if not cfg["report"]:
        return
    tmp = cfg["report"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    os.replace(tmp, cfg["report"])

def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")

def main(argv=None):
    """0: everything converted or there already. 1: something was skipped or
    failed, see the report. 2: no videos found."""
    try:
        # Into a file Windows Python writes cp1252 and dies on the first Cyrillic name
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except AttributeError:
        pass
    cfg = parse_args(argv)
    report = {"root": cfg["root_dir"], "out_dir": cfg["out_dir"], "started": now(), "finished": None,
              "status": "running", "total": 0, "counts": {}, "videos": []}

    v_list, s_list = scan_videos(cfg)

    if cfg["verbose"]:
        for i in v_list: print(i)
        for i in s_list: print(i)

    if len(v_list) == 0:
        print("No videos found%s. Exiting" % why_no_videos(cfg["root_dir"]))
        write_report(cfg, dict(report, finished=now(), status="no videos"))
        return 2

    if len(s_list) == 0:
        print("INFO: No external English subtitles detected.")
        print("INFO: Will still try to extract it from main video file.")
    else:
        print("INFO: subtitles list length: ", len(s_list))
        print("INFO: videos list length: ", len(v_list))

    e_list = analyze_episodes(cfg, v_list, s_list)
    cfg["names"] = output_stems(cfg, v_list)
    if cfg["test_mode"]:
        print("INFO: Test mode, converting single video")
        e_list = e_list[:1]

    print("INFO: List of found videos:")
    for e in e_list: print(e)

    os.makedirs(cfg["out_dir"], exist_ok=True)
    report["total"] = len(e_list)
    for n, e in enumerate(e_list, 1):
        print("INFO: video %d of %d: %s" % (n, len(e_list), e[2]))
        report["videos"].append(convert_one(cfg, e))
        write_report(cfg, report)

    counts = {k: sum(1 for v in report["videos"] if v["status"] == k)
              for k in ("converted", "exists", "skipped", "failed")}
    ok = counts["skipped"] == 0 and counts["failed"] == 0
    write_report(cfg, dict(report, finished=now(), status="done" if ok else "incomplete", counts=counts))
    print("INFO: converted %(converted)d, there already %(exists)d, skipped %(skipped)d, failed %(failed)d" % counts)
    return 0 if ok else 1

if __name__ == '__main__':
    sys.exit(main())
