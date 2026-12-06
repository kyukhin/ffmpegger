#!/usr/bin/python3
"""The light version of every film of the library for the web player: one flat file per film,
0conv/web/films/<Film>.mp4 (profile web-film: 1600 kbit/s, at most 1080p, every audio track, every text subtitle track,
nothing burnt in; one version, so a player has nothing to group).

A film's name is what its folder is called (Shrek.2.2004/Shrek.2.mkv -> Shrek.2.2004), a file straight in films/ or in
films/0mult/ keeps its own name; <library>/.convert/film_web_names.json (not in the repository: it holds the names of the
library's files) gives the name of the rest (several films in a folder, a name without a year) or null for a file to leave alone. Each source gets a hard link of that name in 0unsort/0web-film/ (the converter names
a result after its source; a hard link costs no space), and a job for the link is queued with --output 0conv/web/films.
A film that is already there, flat or in a folder, is left alone. A film in HDR (a PQ or HLG picture) is queued like any other:
the converter tone-maps it to SDR (--no-hdr leaves such films out of the plan, listed as HDR).

    film_web.py --library /mnt/lib                    # the plan, nothing is changed
    film_web.py --library /mnt/lib --apply            # link and queue every film that is not done
    film_web.py --library /mnt/lib --apply --only Shrek --limit 3
    film_web.py --library /mnt/lib --profile film-orig --apply  # the mkv replaced: Title.N.Year.mp4 next to it in films/
"""
import argparse
import json
import os
import subprocess
import sys

import enqueue
from ffmpegger import jobs

HERE = os.path.dirname(os.path.realpath(__file__))
EXTS = (".avi", ".m4v", ".mkv", ".mp4")
SERIES = ("0series", "0multseries", "0edu")  # the folders of films/ that hold shows, not films
STAGE = "0unsort/0web-film"
OUTPUT = "0conv/web/films"
HDR = ("smpte2084", "arib-std-b67")


def load_names(library, path=None):
    """The table of names: {source path in the library: film name, or null for a file to leave alone}. It lives next to the
    queue, <library>/.convert/film_web_names.json, and not in the repository: it holds the names of the library's files."""
    path = path or os.path.join(library, jobs.QUEUE, "film_web_names.json")
    return jobs.read(path) if os.path.exists(path) else {}


def videos(library):
    """The films' sources, relative to the library, without the shows' folder and unfinished downloads. An mp4 beside a
    video of another kind (the mkv) is the result of film-orig, not a second film: it is left out."""
    root = os.path.join(library, "films")
    found = []
    for folder, dirs, files in os.walk(root):
        if os.path.relpath(folder, root) == ".":
            dirs[:] = [d for d in dirs if d not in SERIES]
        for f in files:
            if f.lower().endswith(EXTS):
                found.append(os.path.relpath(os.path.join(folder, f), library).replace(os.sep, "/"))
    other = {os.path.dirname(r) for r in found if not r.lower().endswith(".mp4")}
    return sorted(r for r in found if not (r.lower().endswith(".mp4") and os.path.dirname(r) in other))


def name_of(rel, names, siblings):
    """(name, why not): the film's name from the table, from its folder, or from its own file name."""
    if rel in names:
        return names[rel], ("left alone by film_web_names.json" if names[rel] is None else None)
    parts = rel.split("/")[1:]  # without "films"
    if len(parts) > 1 and parts[0].startswith("0"):
        parts = parts[1:]  # without the category folder: 0films, 0mult
    stem = os.path.splitext(parts[-1])[0]
    if len(parts) == 1:
        return stem, None  # a file straight in films/ or in its category folder keeps its own name
    if len(siblings[os.path.dirname(rel)]) == 1:
        return parts[0], None
    return None, "several videos in %s, name it in film_web_names.json" % os.path.dirname(rel)


def category_of(rel):
    """The category folder of a film's source (films/0mult/...: 0mult), "" in the layout without categories."""
    parts = rel.split("/")
    return parts[1] if len(parts) > 2 and parts[1].startswith("0") else ""


def web_out(rel):
    """Where the light version of this film goes: flat in the web films of its category."""
    return os.path.join(OUTPUT, category_of(rel)).rstrip("/")


def done(library, name, profile="web-film", rel=""):
    """How the film is there already: flat, in a folder of its name, or not. film-orig: the mp4 next to the source."""
    if profile == "film-orig":
        return "mp4 there" if os.path.exists(os.path.join(library, os.path.dirname(rel), name + ".mp4")) else None
    out = os.path.join(library, web_out(rel))
    if os.path.exists(os.path.join(out, name + ".mp4")):
        return "flat"
    folder = os.path.join(out, name)
    if os.path.isdir(folder) and any(f.endswith(".mp4") for f in os.listdir(folder)):
        return "in a folder"
    return None


def can_copy(path):
    """The picture can go into the mp4 as it is and plays in a browser: H.264 8-bit 4:2:0 (what web-orig takes)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
        fields = [x.strip() for x in r.stdout.split(",") if x.strip()]
        return "h264" in fields and "yuv420p" in fields
    except (OSError, subprocess.SubprocessError):
        return False


def hdr_in(output):
    """ffprobe's csv line for the picture, 'smpte2084,' or 'hevc,smpte2084,' (the field order and a trailing comma vary)."""
    return any(field.strip() in HDR for field in output.split(","))


def is_hdr(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
        return hdr_in(r.stdout)
    except (OSError, subprocess.SubprocessError):
        return False


def plan(library, names, skip_hdr=False, only=None, probe=None, profile="web-film", copyable=None):
    """[(rel, name, state)] for every source; state is queue, flat, in a folder, mp4 there (film-orig), hdr (left out:
    skip_hdr), not copyable (film-orig takes only a picture it can copy), or why not."""
    probe, copyable = probe or is_hdr, copyable or can_copy  # looked up now, so that a test can put its own in
    rels = videos(library)
    siblings = {}
    for r in rels:
        siblings.setdefault(os.path.dirname(r), []).append(r)
    rows, seen = [], {}
    for rel in rels:
        name, why = name_of(rel, names, siblings)
        if why:
            rows.append((rel, name, why))
        elif only and only.lower() not in name.lower():
            continue
        elif name in seen:
            rows.append((rel, name, "same name as " + seen[name]))
        else:
            seen[name] = rel
            state = done(library, name, profile, rel)
            path = os.path.join(library, *rel.split("/"))
            if not state and profile == "film-orig" and not copyable(path):
                state = "not copyable"
            elif not state and skip_hdr and probe(path):
                state = "hdr"
            rows.append((rel, name, state or "queue"))
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description="Queue the light web version of every film.")
    p.add_argument("--library", required=True, help="library root on this server")
    p.add_argument("--names", help="the names of the films (see the top), default <library>/.convert/film_web_names.json: "
                                   "the names of the files of the library, so not in this repository")
    p.add_argument("--apply", action="store_true", help="link and queue; without it only the plan is printed")
    p.add_argument("--no-hdr", action="store_true", help="leave the HDR films out (the converter tone-maps them to SDR)")
    p.add_argument("--only", help="only the films whose name has this text")
    p.add_argument("--limit", type=int, help="queue at most this many films")
    p.add_argument("--profile", default="web-film", choices=("web-film", "film-orig"),
                   help="web-film: the light version, flat in the web films (default); film-orig: the original picture "
                        "copied, the audio in AAC with its channels, as Name.mp4 next to the source mkv in films/ "
                        "(the replacement of the mkv: that is deleted only after film_replace.py has checked the mp4); "
                        "only a picture H.264 8-bit can be copied")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    names = load_names(library, a.names)
    rows = plan(library, names, a.no_hdr, a.only, profile=a.profile)
    todo = [r for r in rows if r[2] == "queue"]
    if a.limit is not None:
        todo = todo[:a.limit]
    for rel, name, state in rows:
        print("%-9s %-52s %s" % ("QUEUE" if (rel, name, state) in todo else state[:9].upper(), name or "?", rel))
    print("%d to queue, %d done, %d HDR, %d not named or skipped, %d sources" % (
        len(todo), sum(r[2] in ("flat", "in a folder", "mp4 there") for r in rows), sum(r[2] == "hdr" for r in rows),
        sum(r[2] not in ("queue", "flat", "in a folder", "mp4 there", "hdr") for r in rows), len(rows)))
    if not a.apply:
        print("(a plan; --apply links and queues)")
        return 0
    stage = os.path.join(library, *STAGE.split("/"))
    os.makedirs(stage, exist_ok=True)
    for rel, name, _ in todo:
        src = os.path.join(library, *rel.split("/"))
        link = os.path.join(stage, name + os.path.splitext(rel)[1].lower())
        if not os.path.exists(link):
            os.link(src, link)
        # film-orig writes next to the source: the new mp4 takes the place of the mkv in its folder of films/
        out = os.path.dirname(rel) if a.profile == "film-orig" else web_out(rel)
        enqueue.main(["--library", library, "--profile", a.profile, "--output", out, link])
    return 0


if __name__ == "__main__":
    sys.exit(main())
