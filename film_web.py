#!/usr/bin/python3
"""The light version of every film of the library for the web player: one flat file per film,
0conv/web/films/<Film>.mp4 (profile web-film: 1600 kbit/s, at most 1080p, every audio track, every text subtitle track,
nothing burnt in; one version, so a player has nothing to group).

A film's name is what its folder is called (Shrek.2.2004/Shrek.2.mkv -> Shrek.2.2004), a file straight in films/ or in
films/0mult/ keeps its own name; film_web_names.json gives the name of the rest (several films in a folder, a name without a
year) or null for a file to leave alone. Each source gets a hard link of that name in 0unsort/0web-film/ (the converter names
a result after its source; a hard link costs no space), and a job for the link is queued with --output 0conv/web/films.
A film that is already there, flat or in a folder, is left alone. A film in HDR (a PQ or HLG picture) is queued like any other:
the converter tone-maps it to SDR (--no-hdr leaves such films out of the plan, listed as HDR).

    film_web.py --library /mnt/lib                    # the plan, nothing is changed
    film_web.py --library /mnt/lib --apply            # link and queue every film that is not done
    film_web.py --library /mnt/lib --apply --only Shrek --limit 3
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
STAGE = "0unsort/0web-film"
OUTPUT = "0conv/web/films"
HDR = ("smpte2084", "arib-std-b67")


def videos(library):
    """The films' sources, relative to the library, without the shows' folder and unfinished downloads."""
    root = os.path.join(library, "films")
    found = []
    for folder, dirs, files in os.walk(root):
        if os.path.relpath(folder, root) == ".":
            dirs[:] = [d for d in dirs if d != "0series"]
        for f in files:
            if f.lower().endswith(EXTS):
                found.append(os.path.relpath(os.path.join(folder, f), library).replace(os.sep, "/"))
    return sorted(found)


def name_of(rel, names, siblings):
    """(name, why not): the film's name from the table, from its folder, or from its own file name."""
    if rel in names:
        return names[rel], ("left alone by film_web_names.json" if names[rel] is None else None)
    parts = rel.split("/")[1:]  # without "films"
    stem = os.path.splitext(parts[-1])[0]
    if len(parts) == 1 or parts[0] == "0mult":
        return stem, None
    if len(siblings[os.path.dirname(rel)]) == 1:
        return parts[0], None
    return None, "several videos in %s, name it in film_web_names.json" % os.path.dirname(rel)


def done(library, name):
    """How the film is there already: flat, in a folder of its name, or not."""
    out = os.path.join(library, OUTPUT)
    if os.path.exists(os.path.join(out, name + ".mp4")):
        return "flat"
    folder = os.path.join(out, name)
    if os.path.isdir(folder) and any(f.endswith(".mp4") for f in os.listdir(folder)):
        return "in a folder"
    return None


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


def plan(library, names, skip_hdr=False, only=None, probe=is_hdr):
    """[(rel, name, state)] for every source; state is queue, flat, in a folder, hdr (left out: skip_hdr), or why not."""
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
            state = done(library, name)
            if not state and skip_hdr and probe(os.path.join(library, *rel.split("/"))):
                state = "hdr"
            rows.append((rel, name, state or "queue"))
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description="Queue the light web version of every film.")
    p.add_argument("--library", required=True, help="library root on this server")
    p.add_argument("--names", default=os.path.join(HERE, "film_web_names.json"))
    p.add_argument("--apply", action="store_true", help="link and queue; without it only the plan is printed")
    p.add_argument("--no-hdr", action="store_true", help="leave the HDR films out (the converter tone-maps them to SDR)")
    p.add_argument("--only", help="only the films whose name has this text")
    p.add_argument("--limit", type=int, help="queue at most this many films")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    names = jobs.read(a.names) if os.path.exists(a.names) else {}
    rows = plan(library, names, a.no_hdr, a.only)
    todo = [r for r in rows if r[2] == "queue"]
    if a.limit is not None:
        todo = todo[:a.limit]
    for rel, name, state in rows:
        print("%-9s %-52s %s" % ("QUEUE" if (rel, name, state) in todo else state[:9].upper(), name or "?", rel))
    print("%d to queue, %d done, %d HDR, %d not named or skipped, %d sources" % (
        len(todo), sum(r[2] in ("flat", "in a folder") for r in rows), sum(r[2] == "hdr" for r in rows),
        sum(r[2] not in ("queue", "flat", "in a folder", "hdr") for r in rows), len(rows)))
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
        enqueue.main(["--library", library, "--profile", "web-film", "--output", OUTPUT, link])
    return 0


if __name__ == "__main__":
    sys.exit(main())
