#!/usr/bin/python3
"""What happens to a finished torrent. Transmission runs it as script-torrent-done
through a small wrapper that passes --library; it can also be run by hand.

The torrent's labels (set by the bot) say what to do, wherever it was downloaded:
    show:<name>       arrange it into series/<name>/sNN/ (arrange.py), --series for another folder
    film[:<title>]    arrange it flat as films/<title>.<ext> (several videos: into films/<title>/)
    convert:<profile> queue a conversion, of the arranged season folders when it was arranged;
                      one label per profile
    ts                with convert: the time from the start in the corner (convert_eng.py --timestamp)
    redo              with convert: convert again over the results already there (convert_eng.py -y)
Without labels, a torrent inside a profile's folder (profiles.json) is queued with that profile.

    enqueue.py --library /mnt/lib                       # Transmission: TR_TORRENT_DIR, _NAME, _LABELS
    enqueue.py --library /mnt/lib /mnt/lib/0unsort/0web/Show.S01
    enqueue.py --library /mnt/lib --profile bmw /mnt/lib/films/Rio.mkv
    enqueue.py --library /mnt/lib --labels "show:Better Call Saul,convert:bmw" /mnt/lib/0unsort/BCS.S03
    enqueue.py --library /mnt/lib --labels "convert:bmw,ts" "/mnt/lib/0unsort/Some lectures"
    enqueue.py --library /mnt/lib --profile bmw --timestamp --arg=--ignore_no_subtitles /mnt/lib/films/Shrek.2.2004
                                    # a film the profile stops on: one more flag for this job only
    enqueue.py --library /mnt/lib --profile web-film --output 0conv/web/films /mnt/lib/0unsort/0web-film/Shrek.2.2004.mkv
                                    # the result lands flat as 0conv/web/films/Shrek.2.2004.mp4

It only links files and writes job files into the queue on the share; worker.py
does the converting. Results go to 0conv/<the profile's results folder>/ plus the source's
path (see output_of). See README.md."""

import argparse
import os
import posixpath
import sys

import arrange
from ffmpegger import jobs

HERE = os.path.dirname(os.path.realpath(__file__))


def match(profiles, rel):
    """The profile whose folder holds rel, the deepest one; or None."""
    best = None
    for name, p in profiles.items():
        f = p["folder"].strip("/")
        if (rel == f or rel.startswith(f + "/")) and (best is None or len(f) > len(profiles[best]["folder"])):
            best = name
    return best


def output_of(cfg, profile, rel, is_dir):
    """Where the results go, relative to the library: 0conv/<the profile's "results", its name by
    default>/ plus the source's folder, minus the profile folder or the downloads folder it was
    downloaded into:
        0unsort/0web/Show.S01      -> 0conv/web/Show.S01
        0unsort/0web-rus/Show.S01  -> 0conv/web/Show.S01 (web-rus has "results": "web")
        0unsort/0bmw/Rio.mkv       -> 0conv/bmw
        series/Better.Call.Saul    -> 0conv/bmw/series/Better.Call.Saul"""
    folder = rel if is_dir else posixpath.dirname(rel)
    prefixes = [p["folder"].strip("/") for p in cfg["profiles"].values()] + [cfg.get("downloads", "").strip("/")]
    inside = [p for p in prefixes if p and (folder == p or folder.startswith(p + "/"))]
    if inside:
        folder = folder[len(max(inside, key=len)):].strip("/")
    results = cfg["profiles"].get(profile, {}).get("results", profile)
    return posixpath.join(cfg.get("output", "0conv"), results, folder).rstrip("/")


def log(library, line):
    """One line per decision into .convert/enqueue.log: Transmission keeps no output of the script."""
    line = "%s %s" % (jobs.now(), line)
    print(line)
    try:
        with open(os.path.join(library, jobs.QUEUE, "enqueue.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def parse_labels(text):
    """"show:Better Call Saul,convert:bmw,convert:web,ts" -> {"show": ..., "film": ..., "convert": [...], "ts": True,
    "redo": False}. Transmission gives a script the labels comma separated; a label of its own (say "kids") is
    ignored. mult, edu (the category), web, flash (where it goes) are labels without a value."""
    out = {"show": None, "film": None, "convert": [], "ts": False, "redo": False,
           "mult": False, "edu": False, "web": False, "flash": False}
    for label in (text or "").split(","):
        key, _, value = label.strip().partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "show" and value:
            out["show"] = value
        elif key == "film":
            out["film"] = value or True
        elif key == "convert" and value:
            out["convert"] += [v.strip() for v in value.split("+") if v.strip()]
        elif key in ("ts", "redo", "mult", "edu", "web", "flash") and not value:
            out[key] = True
    return out


STAGE = "0unsort/0orig"
WEB_STAGE = "0unsort/0web-film"  # the film's one video as <Title>.<ext>: the converter names a result after its source
WEB_OUT, BMW_OUT = "0conv/web/films", "0conv/bmw/films"
VIDEO = (".avi", ".m4v", ".mkv")  # an mp4 is not a source to replace: it is what the replacement makes
SERIES_BY = {"mult": "0multseries", "edu": "0edu"}  # the category words and the folders they mean
FILMS_BY = {"mult": "0mult", "edu": "0edu"}


def categories(library):
    """{show or film name: "mult" or "edu"}: what a title is, whatever its labels say; the names of the library's titles, so
    <library>/.convert/categories.json and not the repository."""
    try:
        return jobs.read(os.path.join(library, jobs.QUEUE, "categories.json"))
    except (OSError, ValueError):
        return {}


def category(library, labels):
    """"mult", "edu" or None: from the labels, else from the table by the show's or the film's name."""
    if labels["mult"]:
        return "mult"
    if labels["edu"]:
        return "edu"
    name = labels["show"] or (labels["film"] if isinstance(labels["film"], str) else None)
    if name:
        table = categories(library)
        for key in (name, arrange.dotted(arrange.safe(name))):
            if table.get(key) in SERIES_BY:
                return table[key]
    return None


def swap(folder, name):
    """films/0series -> films/<name>; a plain folder (films, series) holds the category folder: films/<name>."""
    parent = posixpath.dirname(folder) if posixpath.basename(folder).startswith("0") else folder
    return posixpath.join(parent, name) if parent else name


def expand(labels):
    """The profiles a download is converted with: convert:… as given, web (a film: the light version and the original in
    place; a show: the same two), flash (the car's version), without repeats."""
    out = list(labels["convert"])
    if labels["web"]:
        out += ["web-film", "film-orig"] if labels["film"] and not labels["show"] else ["web-raw", "web-orig"]
    if labels["flash"]:
        out += ["bmw"]
    return list(dict.fromkeys(out))


def register_flash(library, kind, name):
    """Puts a film or a show on the list of what the flash holds (<library>/.convert/flash.json, which build_0flash.py reads)."""
    path = os.path.join(library, jobs.QUEUE, "flash.json")
    try:
        listed = jobs.read(path)
    except (OSError, ValueError):
        listed = {}
    names = listed.setdefault(kind, [])
    if name not in names:
        names.append(name)
        jobs.write(path, listed)
        log(library, "on the flash list: %s %s" % (kind[:-1], name))


def stage_links(library, rel, is_dir):
    """For an in-place profile: hard links (no room taken) of the videos of the source in a folder of their own, so that the
    converter, which leaves its own output folder out of the search, reads the links and writes next to the originals.
    Returns (the staged path, the results folder, the number of videos), the results folder being the source's own."""
    src = os.path.join(library, *rel.split("/"))
    base = rel if is_dir else posixpath.dirname(rel)
    stage = posixpath.join(STAGE, base)
    found = []
    if is_dir:
        for d, _, files in os.walk(src):
            found += [(os.path.join(d, f), os.path.relpath(os.path.join(d, f), src)) for f in sorted(files)
                      if f.lower().endswith(VIDEO) and not f.endswith(".part")]
    elif src.lower().endswith(VIDEO):
        found = [(src, os.path.basename(src))]
    for path, inside in found:
        link = os.path.join(library, *stage.split("/"), inside)
        os.makedirs(os.path.dirname(link), exist_ok=True)
        if not os.path.exists(link):
            os.link(path, link)
    return (stage if is_dir else posixpath.join(stage, posixpath.basename(rel))), base, len(found)


def queue(library, cfg, rel, name, is_dir, timestamp=False, redo=False, extra=(), output=None):
    """Writes the job unless the same source is already waiting or running for this profile. timestamp: the
    time from the start in the corner; redo: over the results already there (a result is replaced only when
    the new one is complete); extra: more flags for convert_eng.py (--arg); for this job only; output: the
    results folder relative to the library, instead of the one output_of works out. A profile with "inplace" (the
    original made playable: the mkv's mp4 next to it) is queued for hard links of the videos, results in the source's
    own folder; the caller that gives output itself has staged its links already."""
    if output is None and cfg["profiles"][name].get("inplace"):
        staged, output, count = stage_links(library, rel, is_dir)
        if not count:
            log(library, "no mkv, avi or m4v to replace in %s: %s" % (rel, name))
            return
        rel = staged
    for state in ("queue", "running", "held"):
        for job_id, job in jobs.listing(library, state):
            if job.get("path") == rel and job.get("profile") == name:
                log(library, "already %s as %s: %s" % ({"queue": "queued", "held": "held"}.get(state, "running"), job_id, rel))
                return
    job_id = jobs.new_id(rel + "|" + name)  # one torrent can be queued for several profiles at once
    own = cfg["profiles"][name]["args"]
    timestamp = timestamp or "--timestamp" in own  # the profile may carry the clock itself (bmw: always)
    # While hold.py has the in-place conversions on hold, such a job is put aside in held/ instead of the queue
    held = bool(cfg["profiles"][name].get("inplace")) and os.path.exists(os.path.join(library, jobs.QUEUE, "inplace-hold"))
    if held:
        os.makedirs(os.path.join(library, jobs.QUEUE, "held"), exist_ok=True)
    jobs.write(jobs.file(library, "held" if held else "queue", job_id), {
        "id": job_id,
        "path": rel,
        "profile": name,
        "output": output or output_of(cfg, name, rel, is_dir),
        "args": cfg.get("common", []) + own + (["--timestamp"] if timestamp and "--timestamp" not in own else [])
                + (["-y"] if redo else []) + list(extra),
        "timestamp": timestamp,
        "redo": redo,
        "queued": jobs.now(),
        "server": os.uname().nodename if hasattr(os, "uname") else "",
    })
    log(library, "%s %s%s%s as %s: %s" % ("held (hold.py)" if held else "queued", name, " with the time" if timestamp else "",
                                           " over the results there" if redo else "", job_id, rel))


def queue_film(library, cfg, source, name, is_dir=True, **kw):
    """A film arranged flat as <films>/<category>/<Title>.<ext> (is_dir False), or into a folder <films>/<category>/<Title>/:
    its one video is hard-linked as <Title>.<ext> in 0unsort/0web-film (the converter names a result after its source) and
    the job is for that link. The results: web-film flat in 0conv/web/films/<category>, an in-place profile (film-orig,
    web-orig) next to the video, bmw in 0conv/bmw/films/<Title>, where the flash looks for it. Any other profile, or a
    folder with more than one video, is queued as the source itself."""
    if is_dir:
        src = os.path.join(library, *source.split("/"))
        videos = [f for f in sorted(os.listdir(src)) if f.lower().endswith(VIDEO + (".mp4",)) and not f.endswith(".part")]
        folder, title = source, posixpath.basename(source)
    else:
        videos = [posixpath.basename(source)]
        folder, title = posixpath.dirname(source), posixpath.splitext(posixpath.basename(source))[0]
    inplace = cfg["profiles"][name].get("inplace")
    if len(videos) != 1 or not (name == "web-film" or inplace or name.startswith("bmw")):
        return queue(library, cfg, source, name, is_dir, **kw)
    parent = posixpath.basename(posixpath.dirname(source))
    cat = parent if parent.startswith("0") else ""  # 0films, 0mult; "" in the layout without categories (films/<Title>)
    ext = os.path.splitext(videos[0])[1].lower()
    link = os.path.join(library, *WEB_STAGE.split("/"), title + ext)
    os.makedirs(os.path.dirname(link), exist_ok=True)
    if not os.path.exists(link):
        os.link(os.path.join(library, *folder.split("/"), videos[0]), link)
    out = (posixpath.join(WEB_OUT, cat).rstrip("/") if name == "web-film" else folder if inplace
           else posixpath.join(BMW_OUT, title))
    queue(library, cfg, posixpath.join(WEB_STAGE, title + ext), name, False, output=out, **kw)


def main(argv=None):
    p = argparse.ArgumentParser(description="Queue a finished torrent for conversion.")
    p.add_argument("--library", required=True, help="library root on this server, the folder the share serves")
    p.add_argument("--profiles", default=os.path.join(HERE, "profiles.json"))
    p.add_argument("--profile", help="use this profile whatever the folder")
    p.add_argument("--labels", help="as Transmission's labels, comma separated; default: $TR_TORRENT_LABELS")
    p.add_argument("--series", default="series", help="the shows' folder in the library, default series")
    p.add_argument("--films", default="films", help="the films' folder in the library, default films")
    p.add_argument("--timestamp", action="store_true", help="the time from the start in the corner, as the ts label")
    p.add_argument("--redo", action="store_true", help="convert again over the results there, as the redo label")
    p.add_argument("--arg", action="append", default=[], metavar="FLAG",
                   help="one more flag for convert_eng.py in this job, written --arg=--ignore_no_subtitles or "
                        "--arg=--astream=0:1; repeat for more. For a film the profile cannot convert as it is")
    p.add_argument("--output", metavar="FOLDER",
                   help="the results folder relative to the library, say 0conv/web/films, instead of the one worked out "
                        "from the source's folder; for a film that must land flat next to the others")
    p.add_argument("path", nargs="?", help="default: $TR_TORRENT_DIR/$TR_TORRENT_NAME")
    a = p.parse_args(argv)
    if a.output is not None:
        a.output = a.output.strip("/")
        if not a.output or ".." in a.output.split("/"):
            p.error("--output must be a folder inside the library")

    path = a.path
    if not path:
        if not os.environ.get("TR_TORRENT_DIR"):
            p.error("no path and no TR_TORRENT_DIR")
        path = os.path.join(os.environ["TR_TORRENT_DIR"], os.environ.get("TR_TORRENT_NAME", ""))
    library = os.path.realpath(a.library)
    rel = os.path.relpath(os.path.realpath(path), library).replace(os.sep, "/")
    if rel in (".", "..") or rel.startswith("../"):
        print("ERR: %s is outside the library %s" % (path, library), file=sys.stderr)
        return 1

    cfg = jobs.read(a.profiles)
    profiles = cfg["profiles"]
    labels = parse_labels(a.labels if a.labels is not None else os.environ.get("TR_TORRENT_LABELS"))
    names = [a.profile] if a.profile else expand(labels)
    unknown = [n for n in names if n not in profiles]
    jobs.ensure(library)
    if unknown:
        log(library, "no profile %s (there are %s): %s" % (", ".join(unknown), ", ".join(profiles), rel))
        names = [n for n in names if n in profiles]

    # The sources to convert: the season or film folders it was arranged into, or the torrent itself
    sources = [(rel, os.path.isdir(path))]
    arranged, series_dir = False, a.series
    if labels["show"] or labels["film"]:
        # The category (mult, edu: from the labels or the table of titles) picks the folder it is arranged into
        word = category(library, labels)
        series_dir = swap(a.series, SERIES_BY[word]) if word else a.series
        try:
            record = arrange.arrange(library, path, show=labels["show"], film=bool(labels["film"]),
                                     title=labels["film"] if isinstance(labels["film"], str) else None,
                                     series=series_dir, films=swap(a.films, FILMS_BY[word]) if word else a.films)
        except (ValueError, OSError) as e:
            log(library, "cannot arrange %s: %s" % (rel, e))
            return 1
        arrange.save(library, record)
        log(library, "arranged %s: %d placed, %d there, %d not placed, into %s"
            % (rel, len(record["placed"]), len(record["there"]), len(record["unplaced"]) + len(record["clash"]),
               ", ".join(record["folders"] + record["files"]) or "nothing"))
        sources, arranged = [(f, True) for f in record["folders"]] + [(f, False) for f in record["files"]], True
        if labels["flash"] and (record["folders"] or record["files"]):
            if labels["film"] and not labels["show"]:
                register_flash(library, "films", record["film"])
            else:
                register_flash(library, "shows", arrange.dotted(arrange.safe(labels["show"])))
    elif not names:
        # No labels for us: the folder it was downloaded into decides, as before labels
        names = [n for n in [match(profiles, rel)] if n]
        if not names:
            log(library, "no profile, not queued: " + rel)

    film = arranged and labels["film"] and not labels["show"]
    for name in names:
        for source, is_dir in sources:
            kw = dict(timestamp=a.timestamp or labels["ts"], redo=a.redo or labels["redo"], extra=a.arg)
            if film and not a.output:
                queue_film(library, cfg, source, name, is_dir, **kw)
                continue
            out = a.output
            if not out and arranged and name.startswith("bmw") and series_dir.startswith("films/"):
                # The flash holds every show under 0series, a cartoon series too
                out = posixpath.join(BMW_OUT, "0series", source[len(series_dir) + 1:])
            queue(library, cfg, source, name, is_dir, output=out, **kw)
    return 1 if unknown else 0


if __name__ == "__main__":
    sys.exit(main())
