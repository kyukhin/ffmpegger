#!/usr/bin/python3
"""Clears the "enabled" flag of every subtitle track of an MP4, in the file, a few bytes each; nothing is re-encoded.

ffmpeg's MP4 muxer enables the first track of each kind when no track is marked default, whatever -disposition says, so a
film comes out with its first subtitle track switched on. A player that honours the flag (every iPad browser: WebKit draws
such a track by itself, and the player's own "Off" does not reach it) shows the subtitles all the time. Without the flag a
track is only there to be chosen, and Jellyfin still extracts and offers it as before.

    mp4_subs_off.py FILE_OR_FOLDER...            # what it would do
    mp4_subs_off.py --apply FILE_OR_FOLDER...    # clear the flags in place (a folder: every .mp4 below it)
"""
import argparse
import os
import struct
import sys

SUBTITLE_HANDLERS = (b"sbtl", b"subt")
ENABLED = 0x1


def boxes(f, start, end):
    """(type, payload offset, box end) of the boxes between start and end."""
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


def find(f, start, end, kind):
    return next(((s, e) for k, s, e in boxes(f, start, end) if k == kind), None)


def subtitle_tracks(f):
    """[(offset of the tkhd flags, enabled)] for the subtitle tracks of the file."""
    f.seek(0, 2)
    size = f.tell()
    moov = find(f, 0, size, b"moov")
    found = []
    if not moov:
        return found
    for kind, s, e in boxes(f, *moov):
        if kind != b"trak":
            continue
        tkhd, mdia = find(f, s, e, b"tkhd"), find(f, s, e, b"mdia")
        hdlr = find(f, *mdia, b"hdlr") if mdia else None
        if not tkhd or not hdlr:
            continue
        f.seek(hdlr[0] + 8)  # version and flags, pre_defined, then the handler type
        if f.read(4) not in SUBTITLE_HANDLERS:
            continue
        f.seek(tkhd[0] + 1)  # after the version byte: three bytes of flags
        flags = int.from_bytes(f.read(3), "big")
        found.append((tkhd[0] + 1, bool(flags & ENABLED)))
    return found


def clear(path, apply=False):
    """(subtitle tracks, enabled ones before); with apply the enabled ones are switched off."""
    with open(path, "r+b" if apply else "rb") as f:
        tracks = subtitle_tracks(f)
        enabled = [off for off, on in tracks if on]
        if apply:
            for off in enabled:
                f.seek(off)
                flags = int.from_bytes(f.read(3), "big") & ~ENABLED
                f.seek(off)
                f.write(flags.to_bytes(3, "big"))
    return len(tracks), len(enabled)


def files(paths):
    for p in paths:
        if os.path.isdir(p):
            for d, _, fs in os.walk(p):
                for name in sorted(fs):
                    if name.lower().endswith(".mp4"):
                        yield os.path.join(d, name)
        else:
            yield p


def main(argv=None):
    p = argparse.ArgumentParser(description="Switch the subtitle tracks of MP4 files off, in place.")
    p.add_argument("--apply", action="store_true", help="change the files; without it only report")
    p.add_argument("path", nargs="+")
    a = p.parse_args(argv)
    total = changed = 0
    for path in files(a.path):
        try:
            tracks, enabled = clear(path, a.apply)
        except (OSError, struct.error) as e:
            print("%s: %s" % (path, e))
            continue
        total += 1
        changed += bool(enabled)
        if enabled:
            print("%s %s: %d of %d subtitle tracks enabled" % ("cleared" if a.apply else "would clear", path, enabled, tracks))
    print("%d files, %d with an enabled subtitle track%s" % (total, changed, "" if a.apply else " (--apply clears them)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
