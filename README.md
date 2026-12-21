# ffmpegger

Converts movies and whole seasons to MP4 that plays anywhere (H.264, AAC
stereo) with English subtitles burnt in, picking the audio and subtitle tracks
itself. A torrent server arranges finished downloads into a library and queues
them, a desktop converts them when it is on.

```
torrent server                                  library share                   desktop (Windows)
Transmission done ──▶ enqueue.py ─┬─ arrange.py ──▶ series/<Show>/s01/…
                                  └────────────▶ .convert/queue/<id>.json ◀── worker.py ──▶ 0conv/<profile>/…
```

## Pieces

| File | Runs on | Does |
|---|---|---|
| `ffmpegger/convert_eng.py` | anywhere with Python 3.8+ and ffmpeg | converts one movie or a season folder |
| `enqueue.py` | the torrent server | Transmission's script-torrent-done: by the torrent's labels (or its folder) arranges it and queues jobs |
| `arrange.py` | the torrent server | hardlinks a download into `series/<Show>/s01/`, a film flat as `films/<Title>.<ext>` (several videos: `films/<Title>/`) |
| `worker.py` | the desktop | takes jobs from the queue, runs `convert_eng.py`, files the result |
| `bump.py` | the torrent server | puts waiting jobs at the front of the queue: `bump.py --library /mnt/lib SpongeBob.SquarePants/s02`, any text of the job's path; `--wait SECONDS --count N` waits for jobs of a download that has not finished. A raised job gets a 0 in front of its id (the worker takes the name that sorts first), raised jobs keep their order, one a worker has taken is not touched; the bot's hub knows the 0 and does not announce the raised job as a new one |
| `ffmpegger/jobs.py` | both | the queue layout |
| `profiles.json` | the torrent server | folder → `convert_eng.py` arguments |
| `install-windows.ps1` | the desktop | Python, ffmpeg, share password, logon task |
| `cleanup-names.py` | by hand, the torrent server | takes release junk out of the names already there, the converted results and their MP4 titles along; any folder of videos too |
| `transmission-invoke-convert.sh`, `convert-remote.sh` | old | the previous push over ssh/rsync to a Linux VM; removed once the queue has converted a season |

## Labels

The bot puts labels on a torrent when it adds it; when the torrent finishes,
`enqueue.py` gets them from Transmission and acts on them, wherever the torrent
was downloaded:

| Label | Does |
|---|---|
| `show:Better Call Saul` | arranges the episodes into `series/Better.Call.Saul/s01/`, `s02/`, … by `SxxEyy`; lectures numbered without a season (`Лекция #10`, `Lecture 10`, `1-Title`) into the season their folder names, else one season per folder of them |
| `film` or `film:Rio (2011)` | arranges it flat as `films/Rio.2011.mkv`, its subtitles beside it (`Rio.2011.en.srt`), the title from the name when not given; a download of several videos goes into a folder `films/Rio.2011/` |
| `convert:bmw` | queues a conversion with that profile, of each arranged season, film or film folder, else of the torrent itself; one label per profile |
| `redo` | with `convert:`, the jobs get `-y`: convert again over the results already there (a result is replaced only when the new one is complete); without it a video converted before is skipped. For a folder already in the library: `enqueue.py --labels "convert:bmw-rus,ts,redo" PATH`, which the bot's `/tadd folder …` runs |
| `ts` | (the `bmw` and `bmw-rus` profiles always have it; the label is for the other profiles) with `convert:`, the jobs get `--timestamp`: the time from the start of each video, `mm:ss` (`hh:mm:ss` for an hour or longer), in the top right corner of the result, white with a black outline, and under it a progress bar as wide as the clock: a grey track that a white fill grows over, empty at the start and full at the end (a video of unknown length gets no bar). `convert_eng.py` writes it as an ASS file with an event a second for the clock and one `\clip` animation for the fill, laid out for the picture's final size, and libass burns it in after the subtitles, so the worker needs no font file of its own. The result goes to the same folder: a video converted without it is not converted again (`-y` would) |
| `mult`, `edu` | the category of the title (see below): a cartoon (film or show) or a lecture course; no label: a film or a show |
| `web` | for the player, without naming profiles: a film gets `web-film` (the light version) and `film-orig` (the original made playable in place), a show gets `web-raw` and `web-orig` |
| `flash` | for the car: the `bmw` profile (the clock and the bar are in it), and the title is put on the flash list `<library>/.convert/flash.json`, which `build_0flash.py` reads |

**Categories.** Every title lives in the folder of its category in `films/` (in the sources and, under `0conv/web/films/`, in the
web tree): `0films` (films), `0mult` (cartoons), `0series` (shows), `0multseries` (cartoon shows), `0edu` (lectures). The
player has one section for each. The category comes from the label (`mult`, `edu`), else from the table
`<library>/.convert/categories.json`, `{"Show.Name": "mult", "Course": "edu"}`, which lists the titles by name: it lives on the share,
not in this repository, because it holds the names of the library's titles. `enqueue.py --series films/0series --films films/0films`
gives the default folders (the wrapper Transmission runs passes them). The car's version of a show always goes to `0conv/bmw/films/0series/`
and of a film to `0conv/bmw/films/<Title>/`, whatever the category: the flash has one layout.

**Holding the in-place conversions.** A conversion in place writes the mp4 next to the mkv, so until `film_replace.py` removes the
mkv the disk of the sources holds both. `hold.py --library /mnt/lib on` puts the waiting in-place jobs (`web-orig`, `film-orig`) aside
in `.convert/held/` and keeps any new one there (a `/tadd … web` too) while the other conversions go on; `off` brings them back
into the queue as they were, `status` says how it stands. It is for the time the mkv may not be replaced yet (the new mp4 not
tried on the TV, the disk short).

**The result of an in-place conversion is an mkv.** The converter still writes the mp4 next to the source (it is the file `film_replace.py`
checks against the source: length, picture size, audio tracks and channels, text subtitles, a readable end). With `--delete` (the default
`--container mkv`) the checked mp4 is then copied stream by stream into an mkv beside it, that is checked again (`mkv_pass.check`: tracks,
languages, chapters, length, the md5 of the packets of video and audio), the source and every hard link of it go, the mkv takes the name of the
mp4 and the mp4 is removed. Why not leave the mp4: its index (`moov`) holds one entry for every sample of every track, tens of MB for a film with a
few dubs, and a player reads it all before the first frame (11-26 s in Kodi over NFS on a Mi Box, 0.1-0.5 s for the mkv of the same streams).
`--container mp4` leaves the mp4. A source that is an mkv with only AAC audio is skipped by the in-place profiles (already processed).
`mkv_pass.py --library /mnt/lib --delete` does the same for the mp4 that are there already (one at a time, the mp4 goes only after the check).

Arranging uses hardlinks: no extra space, the torrent keeps seeding from where
it is, deleting the torrent leaves the library alone. Several torrents of one
show meet in one folder; an episode already there from another release is kept
and the new one reported. Names lose their release junk on the way, see
[Names](#names). English and Russian `.srt` files follow their video as
`<video>.en.srt`, `<video>.ru.srt`, audio files (a dub in `.mka`, `.ac3`, …) as
`<video>.ru.mka`, the language from the path inside the torrent (`[Нейронка
RUS]/…`). Each run leaves a record in
`.convert/arranged/`. By hand: `arrange.py --library /mnt/lib --show NAME PATH`,
or `enqueue.py --library /mnt/lib --labels "show:NAME,convert:web,ts" PATH`. Both take
`--series films/0series` to keep the shows in another folder of the library.

## Profiles

A torrent without labels for us that finishes inside one of these folders of
the library is queued with that profile; anything else is left alone. The
deepest matching folder wins.

| Profile | Folder | Result |
|---|---|---|
| web | `0unsort/0web` | English audio, English subtitles burnt in, 1600 kbit/s, at most 1080p |
| web-raw | `0unsort/0web-raw` | as web, but every audio track and every text subtitle track stays a track of its own (`--keep_tracks`), nothing is burnt in; into web's folder, the files named `.1600k` |
| web-film | `0unsort/0web-film` | web-raw for a film: one light version, no `.1600k` in the name (nothing to group); queue it with `enqueue.py --output 0conv/web/films` and the source named as the film should be (a hard link `Shrek.2.2004.mkv`), and the result lands flat as `0conv/web/films/Shrek.2.2004.mp4`, `film_web.py` does this for the whole film library |
| web-orig | `0unsort/0web-orig` | **in place**: the original picture, copied and not re-encoded (`--video_copy`, H.264 8-bit only), every audio track in AAC with its own channels, every text subtitle track as its own track; the episode's (or film's) mp4 is written next to its mkv in the source's folder, with no suffix and no copy anywhere else (the mkv goes once `film_replace.py` has checked the mp4); the light version for the player is web-raw's (`film-orig` is the same, named for films) |
| web-rus | `0unsort/0web-rus` | Russian audio, no subtitles, 1600 kbit/s, at most 1080p, into web's folder |
| bmw | `0unsort/0bmw` | as web, cropped and scaled to the car's 1920x700 screen, **always with the clock and the progress bar** (the flash has them on everything, so no `ts` label is needed) |
| bmw-rus | `0unsort/0bmw-rus` | as bmw, Russian audio, no subtitles, with the clock and the bar, into bmw's folder |
| ipad-rus | `0unsort/0ipad-rus` | Russian audio, no subtitles, 800 kbit/s, at most 720p |

Results go to `0conv/<profile>/` plus the source's path, with its subfolders; a
profile's `results` names another folder there (web-rus has `"results": "web"`,
bmw-rus `"bmw"`: a device gets one folder whatever the language, and a video
converted for one of the two is not converted again for the other; web-raw writes into
web's folder too, its files named `.1600k`; web-orig is the exception, a profile with `"inplace"`:
it is queued for hard links of the videos in `0unsort/0orig/<the source's path>` (the converter leaves its own
output folder out of the search, and the output here is the source's own folder) and writes the mp4 next to the mkv):
`series/Better.Call.Saul/s01` converts into `0conv/bmw/series/Better.Call.Saul/s01/`,
a download into `0unsort/0web/Show.S01` into `0conv/web/Show.S01/` (the profile or
downloads folder is dropped). With `-f` (all profiles) file names lose their
release junk and special characters become dots; the MP4 title is the clean
name always. The sources are never changed, so Transmission keeps seeding them,
and converting a folder again only does what is not there yet.

### Films for the web player: `film_web.py`

A film is one flat file, `0conv/web/films/Shrek.2.2004.mp4`, light (profile `web-film`, no `.1600k` in the name: with
one version a player has nothing to group; shows keep their `.1600k` and `.original.*` pair in one folder).
`film_web.py --library /mnt/lib` prints the plan for every video in `films/` (not `0series`), `--apply` queues it:

- the name is the film's folder (`Shrek.2.2004/Shrek.2.mkv` gives `Shrek.2.2004`); a file straight in `films/` or in
  `films/0mult/` keeps its own name; `<library>/.convert/film_web_names.json` names the rest (several films in one folder, a
  name with no year) or gives `null` for a file to leave alone (a second copy of a film). It is a plain JSON object,
  `{"films/Some.Folder/the file name.mkv": "Film.Name.2001", "films/Copy/another.mkv": null}`, and lives on the share next to
  the queue, not in this repository: it holds the names of the library's files;
- the converter names a result after its source, so each film gets a hard link of its name in `0unsort/0web-film/` (no space)
  and the job is queued for the link with `enqueue.py --output 0conv/web/films`;
- a film that is there already, flat or in a folder, is not queued again; an HDR film (PQ/HLG) is queued like the rest and
  the converter tone-maps it to SDR (see below; `--no-hdr` leaves such films out, listed as `HDR`);
- `--only TEXT` and `--limit N` queue a few first.

**Replacing the mkv: `film_web.py --profile film-orig`.** A film's original is made playable by a browser in place: the
picture is copied as it is (H.264 8-bit 4:2:0 only; HDR, HEVC, MPEG-2 and MPEG-4 films are listed as `not copyable` and
keep their mkv: nothing of the right quality can replace them), every audio track goes to AAC **with the channels it has**
(5.1 stays 5.1), every text subtitle track is kept as its own track. The result is `Title.N.Year.mp4` in the folder of the
source in `films/` (profile `film-orig`, `--output films/<folder of the source>`, no name suffix), so the mp4 lies where
the mkv was. The mkv is not touched by the conversion; once the mp4 is there the plan says `mp4 there`. An mp4 beside a
video of another kind counts as the result, not as a second film. Removing the mkv, and with it the other hard links of the
same file (the torrent's folder in `0unsort`, the staging link in `0unsort/0web-film`), is a separate step done only after
the mp4 has been checked against the mkv (picture, the audio tracks and their channels, the subtitle tracks, the length).

## Names

The car and players show a file's name or its title, and a release's are full
of junk: `The.Big.Bang.Theory.S03E06.1080p.BluRay.Rus.Eng.TeamHD.mkv` titled
"The Big Bang Theory 1x10 - Release serial_M". One function,
`convert_eng.tidy_name`, cleans them up everywhere:

| Where | Does |
|---|---|
| `arrange.py` | puts episodes and films into the library under clean names, their `.srt` and `.mka` along: `The.Big.Bang.Theory.S03E06.mkv` |
| `convert_eng.py -f` | names the result after the clean name, `-metadata title` "The Big Bang Theory S03E06" (the title also without `-f`) |
| `cleanup-names.py` | the same for what is there already, see below |

Everything from the first junk word after the title and the episode goes:
quality (`1080p`), source (`WEB-DL`, `BDRip`, `HMAX`), codec (`x264`, `HEVC`),
audio (`DD5.1`), dubs (`2xRus`), groups and sites (`TeamHD`, `by.AKTEP`,
`[rutracker.org]`). Words count whole, so "Engagement" keeps its "Eng";
`Rus`, `Eng`, `Web` count only before more junk or at the end, so "Charlotte's
Web (2006)" stays. Brackets go when they hold nothing but junk. Lectures and
the like numbered without a season get leading zeros when a folder has ten or
more, so that they sort: `Лекция #5` → `Лекция #05`, `1-Title` → `01-Title`.
Two videos of a folder that would get one name keep theirs.

In the library the words are joined by dots (`convert_eng.dotted`): spaces,
brackets and commas become dots, and so does a dash between words, so
`Rick and Morty - 301 - Pilot.mkv` is `Rick.and.Morty.301.Pilot.mkv` and a film
is `films/Rio.2011.mkv`. Apostrophes, underscores and dashes inside a word
stay: `Cat's`, `Fargo_S01_E01`, `Spider-Man`.

`cleanup-names.py` brings what is there already in line, the library and the
results converted from it in every profile's folder:

```
cleanup-names.py --library /mnt/lib --profiles ~/ffmpegger/profiles.json --dry-run films/0series
cleanup-names.py --library /mnt/lib --profiles ~/ffmpegger/profiles.json films/0series
cleanup-names.py /Volumes/usb/films          # any folder: names, and titles of its MP4s
```

It renames the results first and the videos after, so a run cut short is
finished by running it again. A name taken already is left alone and reported
(exit code 1). A file with another hard link, a torrent's file in the library,
is renamed but never written to, so it keeps seeding. The library's downloads
and output folders are not walked. Titles are set in place with mutagen
(`python3-mutagen`), without copying the video.

## How convert_eng.py picks things

- **Movie or season**: one video is a movie; more are episodes, numbered by
  `S01E02`, `s01x02` or `1x02` in the file name, or by `Show - 301 - Title` in
  a folder that names its season (`s03`, `Season 3`, `(3 season)`, `3 сезон`), or by a number without a
  season (`Лекция #10`, `Lecture 10`, `1-Title`, `01. Title`) in that season or season 1. Videos with
  `sample` in the path and the output folder are skipped
- **Subtitles**: an English `.srt` (`en`, `eng`, `english` in its path inside
  the torrent, e.g. `Sub.Eng/` or `Movie.en.srt`) for the same episode; full
  ones over SDH over forced, then the bigger file. Without one, an English
  text track inside the video. Picture subtitles (PGS, VobSub) cannot be burnt
  in: such an episode is skipped with that reason
- **HDR**: a video whose picture is PQ or HLG (HDR10, 10-bit HEVC, often 4K) comes out pale and grey from a plain re-encode,
  because a screen of a car or a browser shows a narrower range. The converter tone-maps it to SDR (`zscale` to linear
  light, `tonemap=hable`, back to bt709 8-bit 4:2:0, after the scale, and the output is tagged bt709), whatever the
  profile. It needs an ffmpeg with `zscale` (libzimg); without it the video is skipped with that reason, not
  converted pale. `--video_copy` takes H.264 8-bit only, so an HDR film has no original version for the web
- **`--keep_tracks`** (`-kt`, the `web-raw` profile) changes both of the above: nothing is burnt in and nothing
  is picked. Every audio track goes to AAC stereo with its language and title, the wanted language's one
  (`--audio_lang`, `--astream`, `--audio_enforce` as usual) put first and marked as the default, the others after
  it in their order: a browser plays the default track, Jellyfin takes the first for the one it plays and remuxes
  only for another, so the two must be the same track (else choosing the first played the default). Every text subtitle track inside
  the video (and an English `.srt` next to it) becomes a `mov_text` track of its own with its language, so a
  player such as Jellyfin lets you switch them. Picture subtitles (PGS, VobSub) cannot go into an mp4 and are
  left out with a warning; a video without subtitles is converted, not skipped. The mp4 muxer flags the first
  subtitle track as default whatever is asked, so a player may show it unless told otherwise. The clock (`ts`)
  is still burnt in when asked. ffmpeg writes those `mov_text` tracks with nothing set (the track 0x0, the text box
  0,0,0,0, an opaque black background) and the first one switched on: a desktop browser draws subtitles by itself and
  does not care, but iOS (iPhone, iPad, every browser there) draws a switched-on track natively, into the corner of the
  screen in a dark box, and the player's "Off" does not reach it. Both the box and the flag matter (tried on an iPad:
  the box alone left the subtitles always on, the flag alone left a chosen track in the corner). So before a result is
  renamed from `.part` the converter sets the subtitle tracks right (`fix_subtitle_boxes`: the track and the text box
  the size of the picture, the background transparent, the "enabled" flag cleared; a player still lists the track in
  its menu; a few bytes in the file, no re-encoding, idempotent). Files made before: 
  `mp4_subs_fix.py PATH` shows what it would change, `--apply --undo undo.json PATH` changes the files and keeps
  the old bytes, `--restore undo.json` puts them back
- **`--video_copy`** (`-vc`, the `web-orig` profile) is `--keep_tracks` with the picture copied as it is: the
  original quality in an mp4 that plays everywhere, in a couple of minutes an episode instead of hours (2.5 min
  for a 23-minute episode on a busy Pi 5), since only the audio is encoded (AAC, with the channels each track has: a 5.1 track stays 5.1, only `web-raw` and `web-film` make stereo) and the
  file is written in one pass with the index at the start. It takes only
  a video that browsers play, H.264 8-bit 4:2:0 (what most series and cartoons are); another (HEVC, 10-bit,
  4:4:4) is skipped with that reason and wants a profile that re-encodes. Nothing that changes the picture goes
  with it: `--timestamp`, `--size_target`, `--max_height`, `--video_fit`, `--settings_video` are refused. The size
  is about that of the source (a season of a 1080p series is some 30 GB) and, the profile being in place, the mp4 takes
  the room of its mkv once that is removed, so nothing is kept twice. `--name_suffix` (`-ns`, added to every result's
  name before `.mp4`; `{bitrate}` is the source's rounded bitrate: `web-raw` has `.{bitrate}`, `.1600k`, so that a
  player such as Jellyfin can tell the versions of one episode apart) is not used by the in-place profiles
- **Audio**: the track tagged with the wanted language (`--audio_lang`,
  default `eng`). Untagged files (`.avi`): English is taken as the second
  track, other languages as the first; `--audio_enforce N` overrides. A file
  next to the video in the language, `<video>.ru.mka` (`.ac3`, `.aac`, … also
  `<video>.rus.mka`), comes before that guess: a dub kept apart from an
  English video
- **Picture**: always 8-bit H.264 (a 4K WEB-DL is 10-bit HEVC, and 10-bit
  H.264 plays almost nowhere); `--max_height 1080` scales a taller video down,
  keeping its shape, `--video_fit` crops and scales to a screen
- **Seasons resume**: each episode is written as `.part` and renamed when
  done; episodes whose result exists are skipped, `-y` converts them again
- **Exit code** 0 when everything is converted or there already, 1 when an
  episode was skipped or failed, 2 when there are no videos. `--report FILE`
  keeps a JSON report, rewritten after every episode

```
python ffmpegger/convert_eng.py -d "Show S01" -o "Show S01/0out" -f -s 1600 -r report.json
python ffmpegger/convert_eng.py -d Rio.mkv -o 0out -f -s 1600 --video_fit=1920x700
python ffmpegger/convert_eng.py --help
```

## The queue

On the library share, next to the media:

```
.convert/queue/    <id>.json waiting
.convert/running/  <id>.json taken by a worker, <id>.log and <id>.report.json growing
.convert/done/     converted or there already
.convert/failed/   something skipped or failed
.convert/enqueue.log  one line per torrent Transmission finished
```

A job moves by renaming its `.json`, which the file server does atomically, so
two workers never take the same job. A job holds the path relative to the
library root, the profile and its arguments; `worker.py` adds who took it, when,
the exit code and a summary with every skipped or failed episode and the
reason. To run a failed job again after fixing it, move its `.json` back to
`queue/` (or queue the folder again with `enqueue.py`).

On Windows the worker copies each video to the local temp folder before
converting it (`--local_copy`, skipped when the disk is short of space): ffmpeg's
subtitles filter reads the whole file before each pass, so two passes over the
share would read a 12 GB film four times. The worker converts one job at a time
on every core, keeps Windows from sleeping while a job runs, and on start returns its own unfinished jobs to
the queue: a shutdown in the middle of a season costs only the episode that was
running.

## Setup

**Torrent server.** Python 3 and the repo, the library shared over Samba to the
desktop, `.convert` writable by Transmission's user and by the share's user. A
wrapper as Transmission's `script-torrent-done-filename`:

```sh
#!/bin/sh
exec /path/to/ffmpegger/enqueue.py --library /mnt/lib
```

By hand: `enqueue.py --library /mnt/lib PATH`, `--profile NAME` to choose the
profile whatever the folder.

**Desktop (Windows).** Get the repo (`git clone` or the ZIP), then in PowerShell:

```
powershell -ExecutionPolicy Bypass -File install-windows.ps1 -Library \\SERVER\lib
```

Run it as administrator. It installs Python and ffmpeg with winget when missing,
asks for the share's password once (kept in Credential Manager) and for this
account's Windows password (kept by Task Scheduler), and adds the task
"ffmpegger worker" that starts with Windows, before anyone logs in, and
restarts if it dies. `-AtLogon` starts it at logon instead, without the Windows
password. The worker's log is
`%LOCALAPPDATA%\ffmpegger\worker.log`; each job's own log lies next to the job.
`-Uninstall` removes the task and the password. `-Priority low` puts games and
the desktop first; on a hybrid CPU (an i9 with P- and E-cores) Windows 11 then
converts on the efficiency cores only. In normal
priority ffmpeg also opts out of Windows' power throttling (EcoQoS), which would
otherwise keep a process without a window on the E-cores.

**Updates and restarts.** The desktop keeps itself current: when the task
starts (a boot), before each job and once an hour while idle the worker does
`git pull --ff-only` of its checkout, and when the code changed it starts again
on it (before taking the job), so a job queued by a newer torrent server never
meets an older converter and a fix arrives within the hour with an empty queue. For that the task runs a small
supervisor (`worker.py` itself) that runs the worker as its child: it starts
the worker again at once after an update, and a minute later (after another
pull) when it dies. On Windows the worker, the converter and ffmpeg are in a
job object that dies with the supervisor, so stopping the task stops the
conversion too. Its own log is `worker-supervisor.log`; the heartbeat says
which commit the worker runs. A change to the supervisor itself takes a
restart of the task or the machine. After a reboot or a power cut the worker
starts with Windows, takes back the job it was running and goes on with the
episodes not yet done; the one cut in the middle is converted again.

**Power.** `power.py` on the torrent server switches the desktop on and off:
`power.py wake --mac <MAC> --interface eth0` sends a Wake-on-LAN packet;
`power.py --library /mnt/lib off <name>` (or `off-when-idle`) leaves a command
in `.convert/control/` that the worker carries out within a minute, also while
it converts, with `shutdown /s /t 60` (cancel on the machine with `shutdown /a`);
`status` lists the workers' heartbeats from `.convert/workers/`, which also say
who is logged in to Windows and how busy its CPU and memory are, and for an
NVIDIA card what `nvidia-smi` says (load, VRAM, temperature, power, clocks,
PCIe link, why it holds its clocks back). Voltages are not there on GeForce
cards: the heartbeat also carries whatever HWiNFO reports to the registry
(its "Report value in Gadget" sensors) while HWiNFO runs as the worker's user.
The heartbeat is once a minute; for the seconds before a card dies the worker
also writes a line a second to `0diag/gpu-trace/<name>-<start>.csv` in the
library (nvidia-smi's fields and HWiNFO's GPU voltages, powers and
temperatures), a new file per start and each line flushed to the server, so a
hard reset loses at most the last second. The server side cleans up old files. `power.py --library /mnt/lib pause <name>` leaves
`.convert/control/<name>.pause.json`: within 20 seconds the worker freezes the
running converter and ffmpeg where they are (nothing is lost, the CPU is free,
Windows is still kept awake) and takes no new job, also after a reboot, until
`resume` removes the file. For when someone sits down to play, `power.py
--library /mnt/lib low <name>` leaves `.convert/control/<name>.low.json`: within
20 seconds the converter and ffmpeg drop to idle priority on the last half of
the logical CPUs (`--cpus 0.25` for a quarter). Intel's hybrid CPUs number the
P-cores' threads first, so on the i9-14900KS these are its 16 E-cores and the 8
P-cores stay with the game. It holds for the next jobs and after a reboot too,
until `normal` removes the file; the heartbeat says how many CPUs it uses.
`power.py auto`, run every minute on the server,
wakes a worker that is off when jobs wait and it is not paused (again every 10
minutes while it stays off) and switches it off once the queue has been empty and the worker idle for
10 minutes, but only a machine it woke itself and only while nobody is logged
in: a machine someone switched on or logged in to is theirs. Its memory and
events are in `.convert/power/<name>.json`. Wake-on-LAN
needs, on an ASUS board, Advanced → APM Configuration → Power On By PCI-E
Enabled and ErP Ready Disabled; in Windows, the network card's Wake on Magic
Packet and Enable PME, its "allow this device to wake the computer" and "only a
magic packet", and Fast Startup off (`powercfg /h off`). The port's LED stays
lit when the machine is off if the card listens.

Any other machine works the same way: `worker.py --library /Volumes/lib`, or
`--once` to empty the queue and exit.

## Tests

```
python -m pytest tests
```

The tests make tiny videos with ffmpeg and convert them for real, through the
queue too (a few seconds); without ffmpeg those are skipped. Burning in subtitles and the clock needs an ffmpeg with
libass: Homebrew's `ffmpeg` has none (10 tests fail with `No such filter: 'subtitles'`), its keg-only `ffmpeg-full`
has it (`brew install ffmpeg-full`), and `tests/conftest.py` puts it first in the PATH when it is installed.
