#!/usr/bin/python3
"""The mkv of a film or an episode is replaced by its mp4, one at a time. The in-place profiles (web-orig, film-orig) have made the
mp4 next to the mkv in films/; this checks the mp4 against the mkv and, with --delete, removes the mkv and every other hard link of the
same file (the folder of the torrent in 0unsort, the staging links in 0unsort/0orig and 0unsort/0web-film), so that the room comes back
at once, file after file (a disk that is nearly full cannot wait for the last one). Nothing is removed unless every check passes:

  - the mp4 can be read, also its end (a conversion cut short leaves a file that opens), is not a .part;
  - the length is the same (within half a percent), the picture is H.264 8-bit of the same size;
  - the audio tracks are as many, with the same languages and the same channels (5.1 stays 5.1);
  - every text subtitle track is there, and the mkv has no picture subtitles (PGS, VobSub) that an mp4 would lose;
  - no waiting or running job still reads it: the light version of a season is converted from the season's folder, a film's from its
    staging link, and a source that vanishes under such a job fails it (status WAIT; the next pass finds the way clear).

With --delete the result is an mkv (--container mkv, the default): the checked mp4 is copied stream by stream into an mkv beside it
(mkv_pass.py's checks again, the md5 of the packets), the source goes, the mkv takes the name of the mp4 and the mp4 is removed.

A film's mp4 is films/<category>/<Title>/<Title>.mp4 (named by film_web.py); an episode's is named as the converter names it
(convert_eng.output_stems), in the folder of its mkv.

    film_replace.py --library /mnt/lib                      # what would happen, one by one (films and shows)
    film_replace.py --library /mnt/lib --delete             # replace what passes
    film_replace.py --library /mnt/lib --delete --loop 300  # again and again: what the converter finished meanwhile
    film_replace.py --library /mnt/lib --only Pluribus      # a name has this text; --scope films or shows for one kind
"""
import argparse
import os
import stat
import subprocess
import sys
import time

import film_web
from ffmpegger import convert_eng as ce
from ffmpegger import jobs

TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")
SOURCES = (".avi", ".m4v", ".mkv")
LOG = "film_replace.log"


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=index,codec_type,codec_name,pix_fmt,width,height,sample_aspect_ratio,channel_layout,channels:stream_tags=language",
                        "-of", "json", path], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return None
    try:
        import json
        return json.loads(r.stdout)
    except ValueError:
        return None


def of_kind(info, kind):
    return [s for s in info["streams"] if s.get("codec_type") == kind and s.get("codec_name") not in ("mjpeg", "png", "ttf", "otf")]


def language(stream):
    """The language tag of a stream; none, empty and "und" are the same thing (mkv leaves it out, the mp4 writes und)."""
    lang = ((stream.get("tags") or {}).get("language") or "").lower()
    return lang if lang and lang != "und" else "und"


def shown_width(stream):
    """The width of the picture as it is shown: the stored width times the pixel shape (SAR). A DVD or an old avi stores 720x400 with
    SAR 80:81; the converter stretches it to square pixels (712x400), the same picture."""
    w, h = stream.get("width") or 0, stream.get("height") or 0
    num, _, den = (stream.get("sample_aspect_ratio") or "").partition(":")
    try:
        if int(num) > 0 and int(den) > 0:
            return w * int(num) / int(den)
    except ValueError:
        pass
    return float(w)


def same_picture_size(a, b):
    """The two video streams show a picture of the same height and, within 1%, the same shown width."""
    if (a.get("height") or 0) != (b.get("height") or 0):
        return False
    wa, wb = shown_width(a), shown_width(b)
    return bool(wa) and abs(wa - wb) <= 0.01 * wa


def audio_tracks(info, fold=False):
    """[(language, channels)] of the audio tracks, sorted. fold=True for the source: the converter writes a layout with height
    channels (5.1.2, 7.1.4) as 6 or 8 channels (ce.aac_channels), as the AAC encoder cannot take it."""
    out = []
    for s in of_kind(info, "audio"):
        ch = s.get("channels")
        if fold:
            ch = ce.aac_channels(s.get("channel_layout")) or ch
        out.append((language(s), ch))
    return sorted(out)


def real_errors(stderr):
    """The lines of ffmpeg's error output that mean a broken file. The warning about a repeated dts (seen at the very end of a good
    file, 479 >= 479) and its "repeated" line are not that: the end of the file reads."""
    return [l for l in stderr.splitlines() if l.strip() and "non monotonically increasing dts" not in l
            and "Last message repeated" not in l and "Referenced QT chapter track not found" not in l]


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
        if (va[0].get("width"), va[0].get("height")) != (vb[0].get("width"), vb[0].get("height")) and not same_picture_size(va[0], vb[0]):
            why.append("size %sx%s against %sx%s" % (vb[0].get("width"), vb[0].get("height"), va[0].get("width"), va[0].get("height")))

    if audio_tracks(a, fold=True) != audio_tracks(b):
        why.append("audio tracks differ: mkv %s, mp4 %s" % (audio_tracks(a, fold=True), audio_tracks(b)))
    sa, sb = of_kind(a, "subtitle"), of_kind(b, "subtitle")
    picture = [s for s in sa if s.get("codec_name") not in TEXT_SUBS]
    if picture:
        why.append("%d picture subtitle tracks would be lost" % len(picture))
    text = [s for s in sa if s.get("codec_name") in TEXT_SUBS]
    if len(text) != len(sb):
        why.append("text subtitles: mkv %d, mp4 %d" % (len(text), len(sb)))
    if os.path.getsize(mp4) < 0.3 * os.path.getsize(mkv):
        why.append("the mp4 is much smaller than the mkv")
    # The end of the file: a conversion cut short opens and plays the beginning
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(max(0, int(db) - 40)), "-i", mp4, "-map", "0:v:0", "-t", "20",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    errors = real_errors(r.stderr)
    if r.returncode or errors:
        why.append("the end of the mp4 does not read: " + " ".join(errors)[-80:])
    return why


def hard_links(library):
    """{(device, inode): [paths]} of the files of films/ and 0unsort that have more than one link, in one walk."""
    index = {}
    for top in ("films", "0unsort"):
        for folder, _, files in os.walk(os.path.join(library, top)):
            for f in files:
                path = os.path.join(folder, f)
                try:
                    st = os.lstat(path)
                except OSError:
                    continue
                if st.st_nlink > 1 and stat.S_ISREG(st.st_mode):
                    index.setdefault((st.st_dev, st.st_ino), []).append(path)
    return index


def film_pairs(library, names):
    """[(label, mkv path, mp4 path)] of the films whose mp4 is there."""
    out = []
    for rel, name, state in film_web.plan(library, names, profile="film-orig", copyable=lambda p: True):
        if state == "mp4 there" and not rel.lower().endswith(".mp4"):
            out.append((name, os.path.join(library, *rel.split("/")),
                        os.path.join(library, os.path.dirname(rel), name + ".mp4")))
    return out


def show_pairs(library):
    """[(label, mkv path, mp4 path)] of the episodes whose mp4 (named as the converter names it) lies beside the mkv."""
    cfg = ce.parse_args(["-f"])
    out = []
    for cat in film_web.SERIES:
        base = os.path.join(library, "films", cat)
        for folder, dirs, files in os.walk(base):
            dirs.sort()
            videos = [os.path.join(folder, f) for f in sorted(files) if f.lower().endswith(SOURCES) and not f.endswith(".part")]
            if not videos:
                continue
            stems = ce.output_stems(cfg, videos)
            for v in videos:
                name = ce.clean_name(stems[v][0] + ".mp4")
                mp4 = os.path.join(folder, os.path.normpath(name))
                if os.path.exists(mp4):
                    out.append((os.path.relpath(v, base), v, mp4))
    return out


def pending_paths(library):
    """The paths (relative to the library) that the jobs waiting or running read: a light version of a season is converted from the
    season's folder, a film's from its staging link."""
    return {j.get("path", "") for state in ("queue", "running") for _, j in jobs.listing(library, state)}


def blocked(library, mkv, paths, pending):
    """The path of a waiting or running job that still reads this mkv (its folder, or one of its links), or None."""
    folder = os.path.relpath(os.path.dirname(mkv), library)
    rels = {os.path.relpath(p, library) for p in paths}
    return next((p for p in sorted(pending) if p in rels or p == folder or folder.startswith(p + "/")), None)


def to_mkv(mp4):
    """An mkv made of the mp4 beside it, as <name>.mkv.part, and checked against it (mkv_pass.check, with the md5 of the packets).
    (the part path, None) when it is good, else (None, the reason). An mp4 with many tracks has an index that a player reads for
    10-25 s before the first frame; the mkv of the same streams opens at once."""
    import mkv_pass  # late: mkv_pass imports this module
    part = mp4[:-4] + ".mkv.part"
    error = mkv_pass.remux(mp4, part)
    why = [error] if error else mkv_pass.check(mp4, part, True)
    if why:
        if os.path.exists(part):
            os.remove(part)
        return None, "the mkv of it: " + "; ".join(why)
    return part, None


def replace(library, label, mkv, mp4, delete, index, pending=(), container="mkv"):
    """(status, text) for one file: the source checked against its mp4 and, with delete and when all is well, replaced.
    container mkv (the default): the mp4 is turned into an mkv beside it (checked again), the source and every link of it go,
    the mkv takes the name of the mp4 and the mp4 is removed; container mp4: the mp4 stays."""
    if not os.path.exists(mkv):
        return "gone", "no mkv"
    st = os.lstat(mkv)
    paths = index.get((st.st_dev, st.st_ino), [mkv])
    reader = blocked(library, mkv, paths, pending)
    if reader:
        return "wait", "a job still reads it: " + reader
    why = verify(mkv, mp4)
    if why:
        return "keep", "; ".join(why)
    elsewhere = st.st_nlink - len(paths)
    note = (", %d more links elsewhere keep the room" % elsewhere) if elsewhere > 0 else ""
    if not delete:
        return "ok", "%.2f GB, %d links: %s%s" % (st.st_size / 1e9, len(paths), ", ".join(os.path.relpath(p, library) for p in paths), note)
    final = mp4
    part = None
    if container == "mkv":
        final = mp4[:-4] + ".mkv"
        if os.path.exists(final) and final not in paths:
            return "keep", "an mkv of the result's name is there and is not the source"
        part, why = to_mkv(mp4)
        if why:
            return "keep", why
    for p in paths:
        os.remove(p)
    if part:
        os.replace(part, final)  # the source (which may have this very name) is gone
        os.remove(mp4)
    with open(os.path.join(library, LOG), "a") as f:
        f.write("%s removed %s (%d bytes), the %s %s\n  links: %s\n" % (
            time.strftime("%F %T"), os.path.relpath(mkv, library), st.st_size, "mkv" if part else "mp4", os.path.relpath(final, library),
            ", ".join(os.path.relpath(p, library) for p in paths)))
    return "removed", "%.2f GB, %d links removed%s%s" % (st.st_size / 1e9, len(paths), note, ", the result is an mkv" if part else "")


def once(library, names, delete, only=None, scope="all", container="mkv"):
    pairs = (film_pairs(library, names) if scope in ("all", "films") else []) + (show_pairs(library) if scope in ("all", "shows") else [])
    pairs = [p for p in pairs if not only or only.lower() in p[0].lower() or only.lower() in p[1].lower()]
    index = hard_links(library) if pairs else {}
    pending = pending_paths(library)
    counts = {}
    for label, mkv, mp4 in pairs:
        status, text = replace(library, label, mkv, mp4, delete, index, pending, container)
        counts[status] = counts.get(status, 0) + 1
        print("%-8s %-58s %s" % (status.upper(), label[-58:], text), flush=True)
    return counts


def main(argv=None):
    p = argparse.ArgumentParser(description="Replace the mkv of a film or an episode by its checked mp4, one at a time.")
    p.add_argument("--library", required=True)
    p.add_argument("--names", help="as for film_web.py: default <library>/.convert/film_web_names.json")
    p.add_argument("--delete", action="store_true", help="remove the mkv (and its other links) of everything that passes")
    p.add_argument("--only", help="only the names (or paths) with this text")
    p.add_argument("--scope", choices=("all", "films", "shows"), default="all")
    p.add_argument("--loop", type=int, metavar="SECONDS", help="with --delete: look again every so often, for ever")
    p.add_argument("--container", choices=("mkv", "mp4"), default="mkv",
                   help="what is left after the replacement: mkv (default: the checked mp4 is turned into an mkv, which a player opens at once) or the mp4 itself")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    names = film_web.load_names(library, a.names)
    if a.loop and not a.delete:
        p.error("--loop removes things: with --delete only")
    while True:
        counts = once(library, names, a.delete, a.only, a.scope, a.container)
        print("%s: %s" % (time.strftime("%F %T"), ", ".join("%d %s" % (n, s) for s, n in sorted(counts.items())) or "nothing to do"), flush=True)
        if not a.loop:
            return 0
        time.sleep(a.loop)


if __name__ == "__main__":
    sys.exit(main())
