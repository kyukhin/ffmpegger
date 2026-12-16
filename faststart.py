#!/usr/bin/env python3
"""The index of an mp4 to the front of the file (what qt-faststart does), one file at a time, checked, in place.

A player (a browser, the Jellyfin client) reads the index (moov) before the first frame. ffmpeg's -size_target conversions wrote it at the
end, so a browser first has to ask for the end of a 2 GB file (28 MB of index for a film with seven dubs). This writes a copy with
the moov before the mdat: every byte of the media data is copied as it is, the moov is the same atom with its chunk offsets (stco, co64)
moved by its own size, so nothing else of the file changes (not the subtitle tracks that fix_subtitle_boxes set right for iOS, which a
new ffmpeg run would write again with nothing set). The copy is checked: the md5 of the packets of every stream (the subtitles too) is the
same, the streams are the same, the iOS settings are the same; only then it takes the place of the file (os.replace).

    faststart.py --root /mnt/lib2/0conv/web/films                      # which files have the moov at the end
    faststart.py --root /mnt/lib2/0conv/web/films --apply --only Show   # do it for the paths that have this text
A fragmented mp4, a file with more than one mdat, and one whose 32-bit offsets would not hold the shift are left alone with a reason."""
import argparse
import array
import os
import struct
import subprocess
import sys
import time

CONTAINERS = (b"trak", b"mdia", b"minf", b"stbl")
CHUNK = 8 << 20


def top_atoms(f, size):
    """[(type, offset, size)] of the top-level atoms, or None when the file does not parse."""
    out, pos = [], 0
    while pos + 8 <= size:
        f.seek(pos)
        n, kind = struct.unpack(">I4s", f.read(8))
        if n == 1:
            n = struct.unpack(">Q", f.read(8))[0]
        elif n == 0:
            n = size - pos
        if n < 8 or pos + n > size:
            return None
        out.append((kind, pos, n))
        pos += n
    return out if pos == size else None


def patch_offsets(buf, shift):
    """The chunk offsets of every track in a moov atom (the bytearray buf, header included) moved by shift. Raises OverflowError when a
    32-bit offset (stco) would pass 4 GB. Returns the number of offsets moved."""
    moved = 0

    def walk(start, end):
        nonlocal moved
        pos = start
        while pos + 8 <= end:
            size, kind = struct.unpack_from(">I4s", buf, pos)
            hdr = 8
            if size == 1:
                size, hdr = struct.unpack_from(">Q", buf, pos + 8)[0], 16
            elif size == 0:
                size = end - pos
            body = pos + hdr
            if kind in CONTAINERS:
                walk(body, pos + size)
            elif kind in (b"stco", b"co64"):
                wide = kind == b"co64"
                n = struct.unpack_from(">I", buf, body + 4)[0]
                first, width = body + 8, 8 if wide else 4
                values = array.array("Q" if wide else "I")
                values.frombytes(bytes(buf[first:first + n * width]))
                if sys.byteorder == "little":
                    values.byteswap()
                moved_values = [v + shift for v in values]
                if not wide and moved_values and max(moved_values) > 0xFFFFFFFF:
                    raise OverflowError("a 32-bit chunk offset would pass 4 GB")
                new = array.array(values.typecode, moved_values)
                if sys.byteorder == "little":
                    new.byteswap()
                buf[first:first + n * width] = new.tobytes()
                moved += n
            pos += size

    size, kind = struct.unpack_from(">I4s", buf, 0)
    walk(16 if size == 1 else 8, len(buf))
    return moved


def copy_range(src, out, pos, size):
    src.seek(pos)
    while size > 0:
        block = src.read(min(CHUNK, size))
        if not block:
            raise OSError("the file ended early")
        out.write(block)
        size -= len(block)


def move_moov(src_path, dst_path):
    """Write dst_path: src_path with the moov in front of the mdat. Returns None on success, "already" when it is in front, else the reason."""
    size = os.path.getsize(src_path)
    with open(src_path, "rb") as f:
        top = top_atoms(f, size)
        if not top:
            return "the atoms of the file do not parse"
        kinds = [a[0] for a in top]
        if b"moof" in kinds:
            return "a fragmented mp4"
        if kinds.count(b"mdat") != 1 or kinds.count(b"moov") != 1:
            return "not exactly one mdat and one moov"
        im, imd = kinds.index(b"moov"), kinds.index(b"mdat")
        if im < imd:
            return "already"
        moov, mdat = top[im], top[imd]
        before = top[:imd]
        after = [a for i, a in enumerate(top) if i > imd and i != im]
        shift = sum(a[2] for a in before) + moov[2] - mdat[1]
        f.seek(moov[1])
        buf = bytearray(f.read(moov[2]))
        try:
            patch_offsets(buf, shift)
        except OverflowError as e:
            return str(e)
        with open(dst_path, "wb") as out:
            for a in before:
                copy_range(f, out, a[1], a[2])
            out.write(buf)
            copy_range(f, out, mdat[1], mdat[2])
            for a in after:
                copy_range(f, out, a[1], a[2])
    return None


def stream_hashes(path):
    """The md5 of the packets of every stream (data lines of ffmpeg's streamhash), sorted, or None."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0", "-c", "copy", "-f", "streamhash", "-hash", "md5", "-"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    lines = sorted(" ".join(l.split()) for l in r.stdout.splitlines() if l.strip() and not l.startswith("#"))
    return lines or None


def ios_settings(path):
    """What fix_subtitle_boxes would still change: [] when the subtitle tracks are set right for iOS."""
    from ffmpegger import convert_eng as ce
    return [(off, old) for off, old, new in ce.fix_subtitle_boxes(path, apply=False)]


def check(src_path, new_path):
    """The reasons the new file is not the file it copies: [] when it is."""
    from ffmpegger import convert_eng as ce
    why = []
    a, b = stream_hashes(src_path), stream_hashes(new_path)
    if not a or a != b:
        why.append("the packets differ")
    ia, ib = ce.probe({"verbose": False}, src_path), ce.probe({"verbose": False}, new_path)
    if not ia or [(s["codec_type"], s["codec_name"]) for s in ia] != [(s["codec_type"], s["codec_name"]) for s in (ib or [])]:
        why.append("the streams differ")
    if bool(ios_settings(src_path)) != bool(ios_settings(new_path)):
        why.append("the iOS subtitle settings differ")
    with open(new_path, "rb") as f:
        kinds = [x[0] for x in (top_atoms(f, os.path.getsize(new_path)) or [])]
    if b"moov" not in kinds or b"mdat" not in kinds or kinds.index(b"moov") > kinds.index(b"mdat"):
        why.append("the moov is not in front")
    return why


def candidates(root, only=None):
    out = []
    for folder, _, files in os.walk(root):
        for f in sorted(files):
            p = os.path.join(folder, f)
            if f.endswith(".mp4") and (not only or only in p):
                out.append(p)
    return out


def at_the_end(path):
    with open(path, "rb") as f:
        top = top_atoms(f, os.path.getsize(path))
    kinds = [a[0] for a in top or []]
    return bool(top) and b"moov" in kinds and b"mdat" in kinds and kinds.index(b"moov") > kinds.index(b"mdat")


def process(path, apply, verify=True):
    """(status, text): ok, done, already, kept or failed."""
    if not at_the_end(path):
        return "already", "the moov is in front (or the file is not a plain mp4)"
    if not apply:
        return "ok", "the moov is at the end: would be moved"
    new = path + ".faststart.part"
    started = time.time()
    try:
        reason = move_moov(path, new)
        if reason:
            if os.path.exists(new):
                os.remove(new)
            return "kept", reason
        why = check(path, new) if verify else []
    except OSError as e:
        if os.path.exists(new):
            os.remove(new)
        return "failed", str(e)
    if why:
        os.remove(new)
        return "kept", "; ".join(why)
    os.replace(new, path)
    return "done", "%.2f GB in %.0f s" % (os.path.getsize(path) / 1e9, time.time() - started)


def main(argv=None):
    p = argparse.ArgumentParser(description="The moov of an mp4 to the front, checked, in place.")
    p.add_argument("--root", required=True, help="a folder: every .mp4 in it, at any depth")
    p.add_argument("--apply", action="store_true", help="do it; without it only the files that need it are listed")
    p.add_argument("--only", help="only the paths with this text")
    p.add_argument("--limit", type=int, help="at most this many files that need it")
    a = p.parse_args(argv)
    counts, todo = {}, 0
    for path in candidates(a.root, a.only):
        if a.limit and todo >= a.limit:
            break
        status, text = process(path, a.apply)
        counts[status] = counts.get(status, 0) + 1
        if status != "already":
            todo += 1
            print("%-7s %s  %s" % (status.upper(), os.path.relpath(path, a.root), text), flush=True)
    print("%s" % ", ".join("%s %d" % kv for kv in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
