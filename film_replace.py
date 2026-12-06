#!/usr/bin/python3
"""The mkv of a film is replaced by its mp4, one film at a time. film_web.py --profile film-orig has made Title.N.Year.mp4 next
to the mkv in films/; this checks the mp4 against the mkv and, with --delete, removes the mkv and every other hard link of the same
file (the folder of the torrent in 0unsort, the staging link in 0unsort/0web-film), so that the room comes back at once, film
after film (a disk that is nearly full cannot wait for the last film). Nothing is removed unless every check passes:

  - the mp4 can be read, also its end (a conversion cut short leaves a file that opens), is not a .part;
  - the length is the same (within half a percent), the picture is H.264 8-bit of the same size;
  - the audio tracks are as many, with the same languages and the same channels (5.1 stays 5.1);
  - every text subtitle track is there, and the mkv has no picture subtitles (PGS, VobSub) that an mp4 would lose.

    film_replace.py --library /mnt/lib                      # what would happen, film by film
    film_replace.py --library /mnt/lib --delete             # replace the films that pass, one by one
    film_replace.py --library /mnt/lib --delete --loop 300  # again and again: the films the converter finished meanwhile
"""
import argparse
import json
import os
import subprocess
import sys
import time

import film_web

TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")
LOG = "film_replace.log"


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=index,codec_type,codec_name,pix_fmt,width,height,channels:stream_tags=language",
                        "-of", "json", path], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def of_kind(info, kind):
    return [s for s in info["streams"] if s.get("codec_type") == kind and s.get("codec_name") not in ("mjpeg", "png", "ttf", "otf")]


def verify(mkv, mp4):
    """The reasons not to replace the mkv by the mp4: [] when the mp4 can take its place."""
    if not os.path.exists(mp4) or mp4.endswith(".part"):
        return ["no mp4"]
    a, b = probe(mkv), probe(mp4)
    if not a or not b:
        return ["cannot read the " + ("mkv" if not a else "mp4")]
    why = []
    da, db = float(a["format"]["duration"]), float(b["format"]["duration"])
    if abs(da - db) > max(2.0, 0.005 * da):
        why.append("length %.0f s against %.0f s" % (db, da))
    va, vb = of_kind(a, "video"), of_kind(b, "video")
    if not va or not vb:
        why.append("no picture")
    else:
        if (vb[0].get("codec_name"), vb[0].get("pix_fmt")) != ("h264", "yuv420p"):
            why.append("the picture is %s %s" % (vb[0].get("codec_name"), vb[0].get("pix_fmt")))
        if (va[0].get("width"), va[0].get("height")) != (vb[0].get("width"), vb[0].get("height")):
            why.append("size %sx%s against %sx%s" % (vb[0].get("width"), vb[0].get("height"), va[0].get("width"), va[0].get("height")))

    def tracks(info):
        return sorted(((s.get("tags") or {}).get("language", "?"), s.get("channels")) for s in of_kind(info, "audio"))

    if tracks(a) != tracks(b):
        why.append("audio tracks differ: mkv %s, mp4 %s" % (tracks(a), tracks(b)))
    sa, sb = of_kind(a, "subtitle"), of_kind(b, "subtitle")
    picture = [s for s in sa if s.get("codec_name") not in TEXT_SUBS]
    if picture:
        why.append("%d picture subtitle tracks would be lost" % len(picture))
    if len([s for s in sa if s.get("codec_name") in TEXT_SUBS]) != len(sb):
        why.append("text subtitles: mkv %d, mp4 %d" % (len([s for s in sa if s.get("codec_name") in TEXT_SUBS]), len(sb)))
    if os.path.getsize(mp4) < 0.3 * os.path.getsize(mkv):
        why.append("the mp4 is much smaller than the mkv")
    # The end of the file: a conversion cut short opens and plays the beginning
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(max(0, int(db) - 40)), "-i", mp4, "-map", "0:v:0", "-t", "20",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    if r.returncode or r.stderr.strip():
        why.append("the end of the mp4 does not read: " + r.stderr.strip()[-80:])
    return why


def links(library, path):
    """Every hard link of this file in films/ and 0unsort (where the torrent keeps it and where film_web.py linked it)."""
    roots = [os.path.join(library, d) for d in ("films", "0unsort") if os.path.isdir(os.path.join(library, d))]
    r = subprocess.run(["find"] + roots + ["-xdev", "-samefile", path, "-print0"], capture_output=True, text=True)
    found = [p for p in r.stdout.split("\0") if p]
    return found if path in found else [path] + found


def replace(library, rel, name, delete):
    """(status, text) for one film: the mkv checked against its mp4 and, with delete and when all is well, removed."""
    mkv = os.path.join(library, *rel.split("/"))
    mp4 = os.path.join(library, os.path.dirname(rel), name + ".mp4")
    if not os.path.exists(mkv):
        return "gone", "no mkv"
    why = verify(mkv, mp4)
    if why:
        return "keep", "; ".join(why)
    paths = links(library, mkv)
    size = os.path.getsize(mkv)
    if not delete:
        return "ok", "%.1f GB freed by removing %d links: %s" % (size / 1e9, len(paths), ", ".join(os.path.relpath(p, library) for p in paths))
    for p in paths:
        os.remove(p)
    with open(os.path.join(library, LOG), "a") as f:
        f.write("%s removed %s (%d bytes), the mp4 %s\n  links: %s\n" % (time.strftime("%F %T"), rel, size, os.path.relpath(mp4, library),
                                                                       ", ".join(os.path.relpath(p, library) for p in paths)))
    return "removed", "%.1f GB freed, %d links removed" % (size / 1e9, len(paths))


def once(library, names, delete, only=None):
    rows = [r for r in film_web.plan(library, names, profile="film-orig", copyable=lambda p: True)
            if r[2] == "mp4 there" and not r[0].lower().endswith(".mp4") and (not only or only.lower() in r[1].lower())]
    counts = {}
    for rel, name, _ in rows:
        status, text = replace(library, rel, name, delete)
        counts[status] = counts.get(status, 0) + 1
        print("%-8s %-50s %s" % (status.upper(), name, text), flush=True)
    return counts


def main(argv=None):
    p = argparse.ArgumentParser(description="Replace the mkv of a film by its checked mp4, one film at a time.")
    p.add_argument("--library", required=True)
    p.add_argument("--names", default=os.path.join(film_web.HERE, "film_web_names.json"))
    p.add_argument("--delete", action="store_true", help="remove the mkv (and its other links) of every film that passes")
    p.add_argument("--only", help="only the films whose name has this text")
    p.add_argument("--loop", type=int, metavar="SECONDS", help="with --delete: look again every so often, for ever")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    names = json.load(open(a.names)) if os.path.exists(a.names) else {}
    if a.loop and not a.delete:
        p.error("--loop removes things: with --delete only")
    while True:
        counts = once(library, names, a.delete, a.only)
        print("%s: %s" % (time.strftime("%F %T"), ", ".join("%d %s" % (n, s) for s, n in sorted(counts.items())) or "nothing to do"), flush=True)
        if not a.loop:
            return 0
        time.sleep(a.loop)


if __name__ == "__main__":
    sys.exit(main())
