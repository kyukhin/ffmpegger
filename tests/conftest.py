import os

# Homebrew's ffmpeg is built without libass, so the tests that burn in subtitles or the clock fail on a Mac with
# "No such filter: 'subtitles'". Its keg-only ffmpeg-full has it (brew install ffmpeg-full); when it is there the
# tests use it, whatever the PATH of the shell.
FULL = "/opt/homebrew/opt/ffmpeg-full/bin"
if os.path.isdir(FULL):
    os.environ["PATH"] = FULL + os.pathsep + os.environ.get("PATH", "")
