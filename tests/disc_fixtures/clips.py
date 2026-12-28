# Tiny video clips for the test-disc makers, made with the FFmpeg on this machine (test machine only).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Makes a few seconds of coloured picture and a tone, as a DVD program stream or a Blu-ray transport stream.

The clips are made at test time into a temporary folder, read back into memory and the folder removed, so no generated
media is ever kept in git. FFmpeg's bit-exact switches and one thread make the same call give the same bytes every time.
"""
# os.path and environment checks for finding FFmpeg.
import os
# subprocess runs FFmpeg.
import subprocess
# tempfile gives a throw-away folder for each clip.
import tempfile

# Where Homebrew puts FFmpeg on this Mac; tests that need it are skipped when it is missing.
FFMPEG = "/opt/homebrew/bin/ffmpeg"

# Clips already made in this run, keyed by their settings, so a test run makes each only once.
_CACHE = {}


# Say whether FFmpeg is available, so tests can skip cleanly on a machine without it.
# Input: nothing. Output: True or False. No side effects.
def ffmpeg_available():
    """True when the FFmpeg program used to make tiny clips exists."""
    return os.access(FFMPEG, os.X_OK)


# Run FFmpeg once with the given output settings and return the bytes it wrote.
# Input: the picture colour, length in seconds, tone pitch, the extra output arguments and the picture size.
# Output: the clip bytes. Side effects: runs a program and uses a temporary folder that is removed afterwards.
def _make(colour, seconds, pitch, size, extra):
    """Make one clip with FFmpeg and return its bytes."""
    # Cache key: the same settings always give the same clip.
    key = (colour, seconds, pitch, size, tuple(extra))
    # Return the clip made earlier in this run if there is one.
    if key in _CACHE:
        return _CACHE[key]
    # The throw-away folder holds the one output file.
    with tempfile.TemporaryDirectory(prefix="discfix-") as folder:
        # Output file path inside the throw-away folder.
        out = os.path.join(folder, "clip.bin")
        # Build the FFmpeg command: a solid colour picture at 25 pictures a second, plus a sine tone.
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", "color=c=%s:s=%s:r=25:d=%d" % (colour, size, seconds),
               "-f", "lavfi", "-i", "sine=f=%d:d=%d:sample_rate=48000" % (pitch, seconds)]
        # The bit-exact flags and a single thread make the output identical from run to run.
        cmd += ["-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "-threads", "1"]
        # The format-specific arguments, then the output name.
        cmd += list(extra) + [out]
        # Run it; a failure raises an error with FFmpeg's own message.
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Read the clip back into memory.
        with open(out, "rb") as handle:
            data = handle.read()
    # Remember it for the rest of this run.
    _CACHE[key] = data
    return data


# Make a DVD-style MPEG-2 program stream (2048-byte sectors, PAL, 352x288, AC-3 sound).
# Input: colour name, whole seconds, tone pitch in Hz. Output: bytes whose length is a multiple of 2048.
def dvd_clip(colour, seconds=1, pitch=440):
    """A tiny DVD program stream."""
    # Arguments: MPEG-2 video with a picture group of 12, AC-3 stereo at 48 kHz, and the DVD muxer.
    extra = ["-c:v", "mpeg2video", "-b:v", "400k", "-g", "12", "-c:a", "ac3", "-b:a", "96k", "-ac", "2",
             "-ar", "48000", "-f", "dvd", "-t", str(seconds)]
    return _make(colour, seconds, pitch, "352x288", extra)


# Make a DVD-style program stream that is heavy: noisy video at a fixed high quality, a couple of megabytes a second, with the same stream header as dvd_clip (so it joins with it), so a few seconds are several megabytes.
# FFmpeg lists a disc piece's tracks from the first few megabytes it reads, so a track whose first packet comes later than that
# is missed (review items 3 and 4). Input: colour name, whole seconds, tone pitch in Hz. Output: bytes of whole 2048-byte sectors.
def dvd_clip_heavy(colour, seconds=8, pitch=440):
    """A DVD program stream of about two megabytes for each second."""
    extra = ["-vf", "noise=alls=80:allf=t+u", "-c:v", "mpeg2video", "-b:v", "400k", "-qmin", "2", "-qmax", "2", "-g", "12", "-c:a", "ac3",
             "-b:a", "96k", "-ac", "2", "-ar", "48000", "-f", "dvd", "-t", str(seconds)]
    return _make(colour, seconds, pitch, "352x288", extra)


# Make a Blu-ray style transport stream in 192-byte source packets (4-byte extra header then a 188-byte packet).
# Input: colour name, whole seconds, tone pitch in Hz. Output: bytes whose length is a multiple of 192.
# The video is on packet id 0x1011 and the sound on 0x1100, as on Blu-ray discs; times start at 0.
def bluray_clip(colour, seconds=2, pitch=440):
    """A tiny Blu-ray transport stream."""
    # H.264 video with a picture group of 25, AC-3 sound, fixed packet ids and the 192-byte packet mode.
    extra = ["-c:v", "libx264", "-g", "25", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "ac3",
             "-b:a", "96k", "-ac", "2", "-muxdelay", "0", "-muxpreload", "0", "-streamid", "0:0x1011",
             "-streamid", "1:0x1100", "-f", "mpegts", "-mpegts_m2ts_mode", "1"]
    return _make(colour, seconds, pitch, "720x576", extra)
