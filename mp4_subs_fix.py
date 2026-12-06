#!/usr/bin/python3
"""Gives the subtitle tracks of MP4 files already converted the size of the picture, in place, a few bytes each (the converter
does it by itself now; see convert_eng.fix_subtitle_boxes for what is wrong and why: iOS draws such subtitles in the corner of
the screen and ignores "Off"). Nothing is re-encoded; a file already right is left alone.

    mp4_subs_fix.py PATH...                           # what it would change (a folder: every .mp4 below it)
    mp4_subs_fix.py --apply --undo undo.json PATH...  # change the files; the old bytes go into undo.json
    mp4_subs_fix.py --restore undo.json               # put the old bytes back
"""
import argparse
import json
import os
import struct
import sys

from ffmpegger import convert_eng as ce


def files(paths):
    for p in paths:
        if os.path.isdir(p):
            for d, _, fs in os.walk(p):
                for name in sorted(fs):
                    if name.lower().endswith(".mp4"):
                        yield os.path.join(d, name)
        else:
            yield p


def restore(undo_file):
    undo = json.load(open(undo_file))
    for path, patches in undo.items():
        with open(path, "r+b") as f:
            for at, old in patches:
                f.seek(at)
                f.write(bytes.fromhex(old))
        print("restored", path)
    print("%d files restored" % len(undo))


def main(argv=None):
    p = argparse.ArgumentParser(description="Set the size of the subtitle tracks of MP4 files, in place.")
    p.add_argument("--apply", action="store_true", help="change the files; without it only report")
    p.add_argument("--undo", metavar="FILE", help="with --apply: where the old bytes are kept (added to if there)")
    p.add_argument("--restore", metavar="FILE", help="put the bytes of an --undo file back")
    p.add_argument("path", nargs="*")
    a = p.parse_args(argv)
    if a.restore:
        restore(a.restore)
        return 0
    if not a.path:
        p.error("a file or a folder")
    if a.apply and not a.undo:
        p.error("--apply needs --undo FILE: where else would the old bytes go")
    undo = json.load(open(a.undo)) if a.apply and os.path.exists(a.undo) else {}
    total = changed = 0
    for path in files(a.path):
        try:
            patches = ce.fix_subtitle_boxes(path, apply=False)
            if patches and a.apply:
                # The undo file first: a crash halfway leaves the means to put the file back
                undo.setdefault(path, [])
                undo[path] += [[at, old.hex()] for at, old, _ in patches]
                json.dump(undo, open(a.undo, "w"))
                ce.fix_subtitle_boxes(path, apply=True)
        except (OSError, struct.error) as e:
            print("%s: %s" % (path, e))
            continue
        total += 1
        changed += bool(patches)
        if patches:
            print("%s %s" % ("fixed" if a.apply else "would fix", path))
    print("%d files, %d with subtitle tracks to fix%s" % (total, changed, "" if a.apply else " (--apply --undo FILE fixes them)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
