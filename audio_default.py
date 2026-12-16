#!/usr/bin/env python3
"""The audio track of a language first and the only one marked default, in files that are made already (mp4 or mkv), one at a time, checked.

The converter puts the track of the language it was asked for first (a browser plays the default, Jellyfin takes the first track for the
one the browser plays and remuxes only for another). Files made before a choice of language was made have the English track first. This
copies every stream (nothing is re-encoded) with the audio in the new order, the new first track marked default, the others not.
An mp4 is written with the moov in front and gets the iOS subtitle settings again (an ffmpeg run writes a mov_text track with nothing
set, see convert_eng.fix_subtitle_boxes); an mkv stays an mkv. The copy is checked (the md5 of the packets of every video, audio and
subtitle stream, whatever their order; the first audio track is the language and the only default; for an mp4 the iOS settings and the moov
in front); only then it takes the place of the file.

    audio_default.py --root /mnt/lib2/0conv/web/films --only SpongeBob --lang rus            # what would change
    audio_default.py --root /mnt/lib/films --only SpongeBob --lang rus --apply"""
import argparse
import json
import os
import subprocess
import sys
import time


def streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_entries", "stream=index,codec_type:stream_tags=language:stream_disposition=default", path],
                       capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout).get("streams", []) if r.returncode == 0 else None


def language(s):
    lang = ((s.get("tags") or {}).get("language") or "").lower()
    return lang if lang and lang != "und" else "und"


def plan(st, lang):
    """(the order of the audio tracks as numbers among the audio ones, or None when nothing is to change)."""
    audio = [s for s in st if s["codec_type"] == "audio"]
    pick = next((i for i, s in enumerate(audio) if language(s) == lang), None)
    if pick is None:
        return None
    order = [pick] + [i for i in range(len(audio)) if i != pick]
    defaults = [i for i, s in enumerate(audio) if s["disposition"]["default"]]
    return None if order == list(range(len(audio))) and defaults == [0] else order


def payload_hashes(path):
    """The md5 of the packets of every video, audio and subtitle stream, without their order: [(size, hash)] sorted, or None."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:v", "-map", "0:a", "-map", "0:s?", "-c", "copy", "-f", "streamhash", "-hash", "md5", "-"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    rows = [tuple(x.strip() for x in l.split(",")[1:]) for l in r.stdout.splitlines() if l.strip() and not l.startswith("#")]
    return sorted(rows) or None


def remux(path, part, order):
    mp4 = path.lower().endswith(".mp4")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", path, "-map", "0:v", "-map_chapters", "0"]
    for n in order:
        cmd += ["-map", "0:a:%d" % n]
    cmd += ["-map", "0:s?", "-c", "copy"]
    for i in range(len(order)):
        cmd += ["-disposition:a:%d" % i, "default" if i == 0 else "0"]
    cmd += (["-movflags", "+faststart", "-f", "mp4"] if mp4 else ["-f", "matroska"]) + [part]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stderr.strip()[-200:] or "exit code %d" % r.returncode)


def check(path, part, lang):
    from ffmpegger import convert_eng as ce
    import faststart
    why = []
    a, b = payload_hashes(path), payload_hashes(part)
    if not a or a != b:
        why.append("the packets differ")
    st = streams(part) or []
    audio = [s for s in st if s["codec_type"] == "audio"]
    if not audio or language(audio[0]) != lang or [i for i, s in enumerate(audio) if s["disposition"]["default"]] != [0]:
        why.append("the first audio track is not the only default of the language")
    if part.endswith(".part") and path.lower().endswith(".mp4"):
        if ce.fix_subtitle_boxes(part, apply=False):
            why.append("the iOS subtitle settings are not right")
        if faststart.at_the_end(part):
            why.append("the moov is not in front")
    return why


def process(path, lang, apply):
    """(status, text): ok (would change), done, already, kept, failed."""
    st = streams(path)
    if st is None:
        return "failed", "ffprobe cannot read it"
    order = plan(st, lang)
    if order is None:
        has = any(language(s) == lang for s in st if s["codec_type"] == "audio")
        return "already", "the %s track is first and the only default" % lang if has else "no %s audio track" % lang
    if not apply:
        return "ok", "audio order %s" % order
    from ffmpegger import convert_eng as ce
    part = path + ".part"
    started = time.time()
    error = remux(path, part, order)
    if error:
        if os.path.exists(part):
            os.remove(part)
        return "failed", "remux: " + error
    if path.lower().endswith(".mp4"):
        ce.fix_subtitle_boxes(part)
    why = check(path, part, lang)
    if why:
        os.remove(part)
        return "kept", "; ".join(why)
    os.replace(part, path)
    return "done", "%.2f GB in %.0f s" % (os.path.getsize(path) / 1e9, time.time() - started)


def main(argv=None):
    p = argparse.ArgumentParser(description="The audio track of a language first and the only default, in made files.")
    p.add_argument("--root", required=True, help="a folder: every .mp4 and .mkv in it, at any depth")
    p.add_argument("--lang", default="rus", help="the ISO 639-2 code of the language (default rus)")
    p.add_argument("--only", help="only the paths with this text")
    p.add_argument("--apply", action="store_true", help="do it; without it only the files that would change are listed")
    a = p.parse_args(argv)
    counts = {}
    for folder, _, files in sorted(os.walk(a.root)):
        for f in sorted(files):
            path = os.path.join(folder, f)
            if not f.lower().endswith((".mp4", ".mkv")) or (a.only and a.only not in path):
                continue
            status, text = process(path, a.lang.lower(), a.apply)
            counts[status] = counts.get(status, 0) + 1
            if status != "already":
                print("%-7s %s  %s" % (status.upper(), os.path.relpath(path, a.root), text), flush=True)
    print(", ".join("%s %d" % kv for kv in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
