#!/usr/bin/python3
"""Puts waiting conversion jobs at the front of the queue. The worker takes the job whose file name
sorts first, and a name starts with the time it was queued, so a job is raised by giving it a name that
sorts before every ordinary one: the id with a 0 in front. Raised jobs keep their order among themselves.

    bump.py --library /mnt/lib SpongeBob            raise the waiting jobs whose path has SpongeBob in it
    bump.py --library /mnt/lib SpongeBob --wait 7200 --count 2
                                                    wait up to two hours for two such jobs to appear (a
                                                    download that has not finished yet), raise them, exit

A job a worker has taken is not touched, and whoever renames a job owns it, so a worker taking it at
the same moment is no problem: one of the two renames fails, and that one gives way. Exit 0 when something
was raised (or there was something raised already), 1 when nothing matched."""

import argparse
import os
import sys
import time

from ffmpegger import jobs

FIRST = "0"


def bump(library, pattern):
    """Raises the waiting jobs with pattern (any case) in their path; returns the ids raised now and the
    ids of the matching jobs that were raised before."""
    raised, already = [], []
    for job_id, job in jobs.listing(library, "queue"):
        if pattern.lower() not in str(job.get("path", "")).lower():
            continue
        if job_id.startswith(FIRST):
            already.append(job_id)
            continue
        new = FIRST + job_id
        try:
            os.replace(jobs.file(library, "queue", job_id), jobs.file(library, "queue", new))
        except FileNotFoundError:
            continue  # a worker took it first
        job["id"] = new
        jobs.write(jobs.file(library, "queue", new), job)
        raised.append(new)
    return raised, already


def main(argv=None):
    p = argparse.ArgumentParser(description="Put waiting conversion jobs at the front of the queue.")
    p.add_argument("--library", required=True, help="library root on this server, the folder the share serves")
    p.add_argument("pattern", help="part of the job's path, say a show's name; case does not matter")
    p.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                   help="keep looking this long for jobs that are not there yet")
    p.add_argument("--count", type=int, default=1, help="with --wait: stop when this many jobs are raised")
    a = p.parse_args(argv)
    library = os.path.realpath(a.library)
    deadline = time.time() + a.wait
    total = 0
    while True:
        raised, already = bump(library, a.pattern)
        for job_id in raised:
            print("raised %s" % job_id)
        total += len(raised) + len(already) if total == 0 else len(raised)
        if total >= a.count or time.time() >= deadline:
            break
        time.sleep(30)
    if not total:
        print("nothing waiting matches %r" % a.pattern, file=sys.stderr)
        return 1
    print("%d raised or already first" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
