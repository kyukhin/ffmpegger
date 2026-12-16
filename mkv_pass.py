#!/usr/bin/env python3
"""The in-place originals back to mkv, one file at a time.

The mp4 that the in-place profiles (web-orig, film-orig, orig-enc) make has an index of tens of megabytes when it has many audio and
subtitle tracks, and a player reads it all before the first frame: 11-26 s in Kodi over NFS, against 0.1 s for an mkv with the same
streams. This copies every stream of such an mp4 into an mkv beside it (picture and audio as they are, mov_text subtitles to text
subtitles, chapters), checks the mkv and only then removes the mp4:
  - the same number of video, audio and subtitle tracks, the same audio languages, channels and titles, the same subtitle languages;
  - the same chapters and, within 0.5%, the same length;
  - with --verify full (the default): the md5 of the packets of every video and audio stream is the same, so nothing was changed.
An mp4 is left alone when an mkv, avi or m4v of the same name lies beside it (the film_replace.py work is not done yet), or when a job
waiting or running reads its folder.

    mkv_pass.py --library /mnt/lib                          # a look: what would be done
    mkv_pass.py --library /mnt/lib --delete --only Pluribus # do it for the paths that have this text
"""
import argparse
import os
import subprocess
import sys
import time

import film_replace as fr


def remux(mp4, part):
    """Copy the streams of the mp4 into an mkv at part: None on success, else the end of ffmpeg's error output."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", mp4, "-map", "0:v", "-map", "0:a", "-map", "0:s?", "-map_chapters", "0",
           "-c", "copy", "-c:s", "srt", "-f", "matroska", part]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stderr.strip()[-200:] or "exit code %d" % r.returncode)


def info(path):
    """The streams and chapters of a file as ffprobe sees them, or None."""
    r = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_chapters", "-show_entries",
                        "format=duration:stream=index,codec_type,codec_name,channels:stream_tags=language,title", path],
                       capture_output=True, text=True, timeout=300)
    if r.returncode:
        return None
    import json
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def packet_hashes(path):
    """{line: ...} of the md5 of the packets of every video and audio stream, or None."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:v", "-map", "0:a", "-c", "copy", "-f", "streamhash", "-hash", "md5", "-"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    # The header lines (# ...) name the time base of each stream, which differs between an mp4 and an mkv: only the data lines count
    lines = sorted(" ".join(l.split()) for l in r.stdout.splitlines() if l.strip() and not l.startswith("#"))
    return lines or None


def track_labels(info, kind):
    """[(language, title)] of the tracks of one kind, sorted. No language tag and "und" are the same (an mp4 writes und, an mkv leaves it out)."""
    return sorted((fr.language(s), (s.get("tags") or {}).get("title", "")) for s in info["streams"] if s["codec_type"] == kind)


def check(mp4, mkv, full=True):
    """The reasons the mkv cannot take the place of the mp4: [] when it can."""
    a, b = info(mp4), info(mkv)
    if not a or not b:
        return ["cannot read the " + ("mp4" if not a else "mkv")]
    why = []
    for kind in ("video", "audio", "subtitle"):
        na = [s for s in a["streams"] if s["codec_type"] == kind]
        nb = [s for s in b["streams"] if s["codec_type"] == kind]
        if len(na) != len(nb):
            why.append("%s tracks: mp4 %d, mkv %d" % (kind, len(na), len(nb)))
    if fr.audio_tracks(a) != fr.audio_tracks(b):
        why.append("audio tracks differ: mp4 %s, mkv %s" % (fr.audio_tracks(a), fr.audio_tracks(b)))
    if track_labels(a, "audio") != track_labels(b, "audio"):
        why.append("audio titles or languages differ")
    if [x[0] for x in track_labels(a, "subtitle")] != [x[0] for x in track_labels(b, "subtitle")]:
        why.append("subtitle languages differ")
    if len(a.get("chapters", [])) != len(b.get("chapters", [])):
        why.append("chapters: mp4 %d, mkv %d" % (len(a.get("chapters", [])), len(b.get("chapters", []))))
    da, db = float(a["format"]["duration"]), float(b["format"]["duration"])
    if abs(da - db) > max(2.0, 0.005 * da):
        why.append("length %.0f s against %.0f s" % (db, da))
    if full and not why:
        ha, hb = packet_hashes(mp4), packet_hashes(mkv)
        if not ha or ha != hb:
            why.append("the packets of the video or audio differ")
    return why


def candidates(library, only=None):
    """[mp4 paths] of the in-place originals: films/**/*.mp4 without a light-version name and without a source of the same name beside."""
    out = []
    for folder, _, files in os.walk(os.path.join(library, "films")):
        names = set(files)
        mp4s = [f for f in files if f.endswith(".mp4") and ".1600k" not in f]
        sources = [f for f in files if f.endswith(fr.SOURCES)]
        for f in sorted(files):
            if not f.endswith(".mp4") or ".1600k" in f or f.endswith(".part"):
                continue
            stem = f[:-4]
            if any(stem + ext in names for ext in fr.SOURCES):
                continue
            if len(mp4s) == 1 and sources:  # a film of its own folder whose source (another name) film_replace has not taken yet
                continue
            p = os.path.join(folder, f)
            if only and only not in p:
                continue
            out.append(p)
    return out


def process(library, mp4, delete, full, pending=()):
    """(status, text): status is ok, kept, blocked or failed."""
    mkv = mp4[:-4] + ".mkv"
    part = mkv + ".part"
    blocker = fr.blocked(library, mp4, [mp4], pending)
    if blocker:
        return "blocked", "a job still reads it: " + blocker
    if os.path.exists(mkv):
        return "kept", "an mkv of that name is there"
    started = time.time()
    error = remux(mp4, part)
    if error:
        if os.path.exists(part):
            os.remove(part)
        return "failed", "remux: " + error
    why = check(mp4, part, full)
    if why:
        os.remove(part)
        return "kept", "; ".join(why)
    if not delete:
        os.remove(part)
        return "ok", "the mkv would do (%.0f s)" % (time.time() - started)
    os.replace(part, mkv)
    size = os.path.getsize(mp4)
    os.remove(mp4)
    return "removed", "%.2f GB mp4 -> %.2f GB mkv in %.0f s" % (size / 1e9, os.path.getsize(mkv) / 1e9, time.time() - started)


def main(argv=None):
    p = argparse.ArgumentParser(description="The in-place mp4 originals back to mkv, checked, one at a time.")
    p.add_argument("--library", required=True)
    p.add_argument("--delete", action="store_true", help="keep the mkv and remove the mp4; without it each mkv is made, checked and thrown away")
    p.add_argument("--only", help="only the paths that have this text")
    p.add_argument("--limit", type=int, help="at most this many files")
    p.add_argument("--verify", choices=("full", "quick"), default="full", help="full also compares the md5 of the video and audio packets")
    a = p.parse_args(argv)
    todo = candidates(a.library, a.only)
    if a.limit:
        todo = todo[:a.limit]
    pending = fr.pending_paths(a.library)
    counts = {}
    for mp4 in todo:
        status, text = process(a.library, mp4, a.delete, a.verify == "full", pending)
        counts[status] = counts.get(status, 0) + 1
        print("%-8s %s  %s" % (status.upper(), os.path.relpath(mp4, a.library), text), flush=True)
    print("%d files: %s" % (len(todo), ", ".join("%s %d" % kv for kv in sorted(counts.items()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
