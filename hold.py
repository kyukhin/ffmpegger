#!/usr/bin/python3
"""Holds the in-place conversions (the profiles with "inplace": web-orig, film-orig, whose mp4 is written next to the mkv) until
the mkv may be replaced. While the hold is on, such a job is not queued but put aside in .convert/held/ (a new /tadd with web
or flash does it too), and the ones already waiting are moved there; the other conversions go on. Off: the flag goes and the held
jobs come back to the queue as they were. A running job is not touched.

    hold.py --library /mnt/lib status
    hold.py --library /mnt/lib on
    hold.py --library /mnt/lib off
"""
import argparse
import glob
import json
import os
import shutil
import sys

from ffmpegger import jobs

HERE = os.path.dirname(os.path.realpath(__file__))


def flag(library):
    return os.path.join(library, jobs.QUEUE, "inplace-hold")


def is_on(library):
    return os.path.exists(flag(library))


def inplace_profiles(path=None):
    cfg = jobs.read(path or os.path.join(HERE, "profiles.json"))
    return {n for n, p in cfg["profiles"].items() if p.get("inplace")}


def move(library, src, dst, names):
    """Moves the job files of these profiles from the folder src to the folder dst of .convert; returns how many."""
    moved = 0
    os.makedirs(os.path.join(library, jobs.QUEUE, dst), exist_ok=True)
    for f in sorted(glob.glob(os.path.join(library, jobs.QUEUE, src, "*.json"))):
        if f.endswith(".report.json"):
            continue
        try:
            profile = json.load(open(f)).get("profile")
        except ValueError:
            continue
        if profile in names:
            shutil.move(f, os.path.join(library, jobs.QUEUE, dst, os.path.basename(f)))
            moved += 1
    return moved


def main(argv=None):
    p = argparse.ArgumentParser(description="Hold or release the in-place conversions.")
    p.add_argument("--library", required=True)
    p.add_argument("--profiles", default=os.path.join(HERE, "profiles.json"))
    p.add_argument("action", choices=("status", "on", "off"))
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    names = inplace_profiles(a.profiles)
    jobs.ensure(library)
    if a.action == "on":
        open(flag(library), "a").close()
        print("hold on: %d waiting jobs of %s put aside" % (move(library, "queue", "held", names), ", ".join(sorted(names))))
    elif a.action == "off":
        if is_on(library):
            os.remove(flag(library))
        print("hold off: %d held jobs back in the queue" % move(library, "held", "queue", names))
    held = len([f for f in glob.glob(os.path.join(library, jobs.QUEUE, "held", "*.json")) if not f.endswith(".report.json")])
    print("the hold is %s, %d held jobs" % ("ON" if is_on(library) else "off", held))
    return 0


if __name__ == "__main__":
    sys.exit(main())
