#!/usr/bin/python3
"""Moves the library into the folders of its categories: in films/ and in the web tree 0conv/web/films/,

    0films (films), 0mult (cartoons), 0series (shows), 0multseries (cartoon shows), 0edu (lectures)

A film folder or file straight in films/ goes to 0films, or to 0mult / 0edu when the table says so; a show of 0series goes to
0multseries / 0edu when the table says so. The table is <library>/.convert/categories.json, {"Title.N.Year": "mult", "Show": "edu"},
the names of the library's titles, so not in the repository. Every move is a rename inside one file system: instant, nothing copied.
The waiting jobs (queue/ and held/) are rewritten for the new places (their paths, their results folders), the staging links of the
in-place profiles move along. Nothing is moved while a running job uses a place that would move.

    migrate_layout.py --library /mnt/lib             # the plan: every move, the jobs to rewrite
    migrate_layout.py --library /mnt/lib --apply     # do it
"""
import argparse
import glob
import json
import os
import sys

from ffmpegger import jobs

CATS = ("0films", "0mult", "0series", "0multseries", "0edu")
WORD = {"mult": "0mult", "edu": "0edu"}
SHOW_WORD = {"mult": "0multseries", "edu": "0edu"}
WEB = "0conv/web/films"
STAGE = "0unsort/0orig"


def table_of(library, path=None):
    path = path or os.path.join(library, jobs.QUEUE, "categories.json")
    return jobs.read(path) if os.path.exists(path) else {}


def listing(library, rel):
    path = os.path.join(library, *rel.split("/"))
    return sorted(os.listdir(path)) if os.path.isdir(path) else []


def plan(library, table):
    """[(from, to)] relative to the library, for the sources, the web tree and the staging links that follow the sources."""
    moves = []
    for name in listing(library, "films"):
        if name in CATS or name.startswith("."):
            continue
        stem = name if os.path.isdir(os.path.join(library, "films", name)) else os.path.splitext(name)[0]
        moves.append(("films/" + name, "films/%s/%s" % (WORD.get(table.get(stem), "0films"), name)))
    for name in listing(library, "films/0series"):
        if table.get(name) in SHOW_WORD:
            moves.append(("films/0series/" + name, "films/%s/%s" % (SHOW_WORD[table[name]], name)))
    for name in listing(library, WEB):
        if name in CATS:
            continue
        stem = name[:-4] if name.endswith(".mp4") else name
        moves.append((WEB + "/" + name, "%s/%s/%s" % (WEB, WORD.get(table.get(stem), "0films"), name)))
    for name in listing(library, WEB + "/0series"):
        if table.get(name) in SHOW_WORD:
            moves.append((WEB + "/0series/" + name, "%s/%s/%s" % (WEB, SHOW_WORD[table[name]], name)))
    # The staging links of the in-place profiles are keyed by the source's path: they follow
    for src, dst in list(moves):
        if src.startswith("films/") and os.path.isdir(os.path.join(library, *(STAGE + "/" + src).split("/"))):
            moves.append((STAGE + "/" + src, STAGE + "/" + dst))
    return moves


def moved(rel, moves):
    """rel after the moves (the longest matching prefix wins), or rel itself."""
    best = None
    for src, dst in moves:
        if (rel == src or rel.startswith(src + "/")) and (best is None or len(src) > len(best[0])):
            best = (src, dst)
    return rel if best is None else best[1] + rel[len(best[0]):]


def job_files(library):
    return [f for d in ("queue", "held") for f in glob.glob(os.path.join(library, jobs.QUEUE, d, "*.json"))
            if not f.endswith(".report.json")]


def rewrites(library, moves, table):
    """[(file, job, new path, new output)] of the waiting jobs that the moves change."""
    out = []
    for f in job_files(library):
        try:
            job = json.load(open(f))
        except ValueError:
            continue
        path, output = moved(job.get("path", ""), moves), moved(job.get("output", ""), moves)
        if job.get("profile") == "web-film":
            # The light version lands flat in the web folder of its category, the title read from the link's name
            title = os.path.splitext(os.path.basename(job["path"]))[0]
            output = "%s/%s" % (WEB, WORD.get(table.get(title), "0films"))
        if (path, output) != (job.get("path"), job.get("output")):
            out.append((f, job, path, output))
    return out


def busy(library, moves):
    """The running jobs that read or write a place about to move."""
    found = []
    for f in glob.glob(os.path.join(library, jobs.QUEUE, "running", "*.json")):
        if f.endswith(".report.json"):
            continue
        try:
            job = json.load(open(f))
        except ValueError:
            continue
        for key in ("path", "output"):
            if moved(job.get(key, ""), moves) != job.get(key, ""):
                found.append("%s %s" % (job.get("id"), job.get(key)))
    return found


def apply(library, moves, changes):
    for src, dst in moves:
        a, b = os.path.join(library, *src.split("/")), os.path.join(library, *dst.split("/"))
        if os.path.exists(b):
            print("exists, left:", dst)
            continue
        os.makedirs(os.path.dirname(b), exist_ok=True)
        os.rename(a, b)
    for f, job, path, output in changes:
        job["path"], job["output"] = path, output
        jobs.write(f, job)


def main(argv=None):
    p = argparse.ArgumentParser(description="Move the library into the folders of its categories.")
    p.add_argument("--library", required=True)
    p.add_argument("--table", help="default <library>/.convert/categories.json")
    p.add_argument("--apply", action="store_true", help="move; without it only the plan is printed")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    table = table_of(library, a.table)
    moves = plan(library, table)
    changes = rewrites(library, moves, table)
    for src, dst in moves:
        print("%-62s -> %s" % (src, dst))
    print("%d moves, %d waiting jobs to rewrite" % (len(moves), len(changes)))
    using = busy(library, moves)
    if using:
        print("a running job uses a place that would move, nothing is moved: " + "; ".join(using))
        return 1 if a.apply else 0
    if not a.apply:
        print("(a plan; --apply moves)")
        return 0
    apply(library, moves, changes)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
