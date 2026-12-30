# Measure a whole media file for the Properties tab, without playing or changing it.
# Copyright © 2026 MWBM Partners. All rights reserved.

# What this file is for: it is a stand-alone helper program that the app starts to measure a whole media file for the
# Properties tab. The normal Properties report is built from the start of the file only; this helper reads or decodes
# the entire file, so it can report figures such as bit rate over time, timing gaps, Dolby dialogue level, loudness
# and the brightest picture.
# How it fits: the app starts this script as a child process with two arguments, the file path and a comma-separated
# list of stages (scan, loudness, picture). The script prints lines of the form MEEDYA_ANALYSIS_STATE=<json>,
# MEEDYA_ANALYSIS=<json text> and MEEDYA_ANALYSIS_FACTS=<json facts> on standard output, which the app reads as they
# arrive (see main and analyse at the bottom). It calls the ffprobe and ffmpeg programs
# (https://ffmpeg.org/ffprobe.html, https://ffmpeg.org/ffmpeg.html) and never changes the file it measures.
# Exit status: 0 when everything was measured, INCOMPLETE (3) when a report was produced but part of it failed, 130
# when stopped.
"""Whole-file figures that a report based on the start of a file cannot show.

Three levels, each printed as soon as it is ready:
  scan      reads the packet table and Dolby frame headers. Nothing is decoded.
  loudness  decodes the audio.
  picture   decodes the video: HEVC with the Mac's video decoder (VideoToolbox) where that gives a clean result,
            everything else, and any doubtful result, in software.
The stages asked for run at the same time; their reports are printed in the order above.
"""
# array: typed arrays store raw numbers (8 bytes each) instead of one Python object per number, which matters for
# millions of packets.
from array import array
# Counter: a dictionary that counts how many times each value is seen (used for frame spacing and dialogue levels).
from collections import Counter
# json: ffprobe prints its results as JSON text; this module also writes JSON back to the app.
import json
# math: isnan, isfinite, inf, log10 and similar number helpers.
import math
# os: file access checks, file size, parent process id.
import os
# re: regular expressions, used to pull figures out of FFmpeg's text output.
import re
# shutil: shutil.which searches the PATH for a program by name.
import shutil
# signal: lets the program react when the app asks it to stop (SIGTERM).
import signal
# subprocess: starts ffprobe and ffmpeg as separate programs.
import subprocess
# sys: standard output settings and the command line arguments.
import sys
# tempfile: temporary files that hold a tool's error text (a pipe could fill up and block the tool).
import tempfile
# threading: runs the stages side by side, and the watcher that stops the work if the app disappears.
import threading
# time: sleep between checks of the parent process, and the spacing of progress lines.
import time

# ffmpeg_choice: sibling module that decides which FFmpeg folder is used, so this helper and the remux worker agree.
import ffmpeg_choice
# input_format: tells FFmpeg that camcorder .MOD/.EVOB files are MPEG program streams and .TOD files are transport streams (D-510, D-511).
import input_format
# Wrap subprocess.Popen once, so every FFmpeg and FFprobe command of this process names the format of camcorder files.
input_format.install()

# Lengths in seconds of the stretches over which the lowest and highest bit rates are measured (1 second and 10
# seconds).
WINDOWS = (1, 10)
# The same order the remux worker uses, so both use the same FFmpeg.
TOOL_DIRECTORIES = ('/opt/homebrew/opt/ffmpeg-full/bin', '/usr/local/opt/ffmpeg-full/bin', '/opt/homebrew/bin',
                    '/usr/local/bin', '/usr/bin', '/opt/homebrew/opt/ffmpeg/bin', '/usr/local/opt/ffmpeg/bin')
# Enough of a Dolby frame to hold its header, including the optional extra header data.
HEADER_BYTES = 128
# Exit status when a report was produced but part of it could not be measured.
INCOMPLETE = 3
# Every tool process started by start() is kept here so that stop() and stop_when_orphaned() can terminate them.
# Global state, changed by start(), finish() and discard().
children = []
# Set when the analysis is being stopped: no new tool may start and nothing more is printed.
stopping = threading.Event()
# Held while a tool is started and while stopping begins, so a tool cannot start unseen between the two. Re-entrant
# because the signal handler runs on the main thread, which may already hold it.
children_lock = threading.RLock()


# Recorder: collects the same figures that the text report prints, as structured 'facts' for the Properties view (#349
# package P3). Used through the single shared instance RECORD below, so the text and the facts cannot disagree.
class Recorder:
    """The numbers behind the text lines, kept as facts for the Properties view (#349 package P3).

    One function works a figure out; `line` writes it as a text line and records it as a fact in the same step, so the
    two can never disagree. A fact is {id, label, value, number?, exact?, level}; `target` is the FFprobe stream index the
    figure belongs to, or 'file'; `group` is the heading it is shown under."""

    # Set up empty state: target 'file' means the figure belongs to the whole file, group is the heading it is shown
    # under, sections maps (target, group) to a list of facts, spans lists each stream's measured duration.
    def __init__(self):
        # Four attributes are set in one tuple assignment; the dictionary and list are created fresh for each
        # Recorder.
        self.target, self.group, self.sections, self.spans = 'file', 'Measured across the whole file', {}, []

    # Put the recorder back to its starting state after each stage has been sent, so facts from one stage never leak
    # into the next.
    def reset(self):
        # Same four values as in __init__ (the code is duplicated rather than shared; keep the two lines in step).
        self.target, self.group, self.sections, self.spans = 'file', 'Measured across the whole file', {}, []

    # Record one fact. fact_id is a dotted name such as 'scan.packets'; number is the figure as a number when there is
    # one; exact is the unrounded text; level says how prominently the view shows it.
    def add(self, fact_id, label, value, number=None, exact=None, level='standard'):
        # Build the fact dictionary. The value is always stored as text so the view can show it as is.
        fact = {'id': fact_id, 'label': label, 'value': str(value), 'level': level}
        # Store the number only when it is a real, finite number: NaN and infinity cannot be written as JSON
        # (allow_nan=False is used when sending).
        if number is not None and math.isfinite(number):
            # Round to 6 decimal places to keep the JSON short and free of float noise.
            fact['number'] = round(number, 6)
        # Store the exact text only when one was given (for example '1,234 bit/s'), so the view can show a precise
        # figure beside the rounded one.
        if exact:
            # The key is only present when there is something to show, which keeps the JSON small.
            fact['exact'] = exact
        # setdefault returns the existing list for this (stream, heading) pair or creates an empty one; the fact is
        # appended to it so facts stay grouped.
        self.sections.setdefault((self.target, self.group), []).append(fact)

    # Turn everything recorded so far into the JSON-ready document the app expects for one stage. Returns {'stage':
    # name, 'sections': [...]}.
    def document(self, stage):
        # One section per (stream index or 'file', heading) pair; the dictionary comprehension keeps them in the order
        # they were recorded.
        return {'stage': stage, 'sections': [{'streamIndex': target, 'group': group, 'facts': facts}
                                              for (target, group), facts in self.sections.items()]}


# The stages run at the same time, each in its own thread, so each thread needs facts of its own. threading.local
# gives every thread a separate copy of the attributes and runs __init__ again the first time a thread uses it.
class ThreadRecorder(Recorder, threading.local):
    pass


# The one shared name used by every report function below; what it holds is separate for each thread.
RECORD = ThreadRecorder()


# Format one line of the text report and, when fact_id is given, record the same figure as a fact. Returns the text
# line. note is extra text appended after the value (for example a clipping warning).
def report_line(label, value, fact_id=None, number=None, exact=None, level='standard', note=''):
    """One report line, padded as before, and the same figure recorded as a fact."""
    # Lines without a fact_id are text only and are not recorded.
    if fact_id:
        # Record the fact first, so the number and the printed text come from the same call.
        RECORD.add(fact_id, label, value, number, exact, level)
    # Layout: two spaces, the label, padded with ljust to 31 characters so every colon lines up in the Properties
    # text; then ': ', the value and any trailing note.
    return f'  {label}'.ljust(31) + f': {value}{note}'


# Locate an FFmpeg program by name and return its full path. Raises RuntimeError with a message the user can act on
# when it is not installed.
def find(name):
    # A folder named by MEEDYA_FFMPEG_DIR comes first (D-200), the same as in the remux worker.
    # A folder named in MEEDYA_FFMPEG_DIR is used first, but only for the programs ffmpeg_choice lists (ffmpeg,
    # ffprobe, qt-faststart). The conditional expression gives None otherwise.
    chosen = ffmpeg_choice.override_for(name)
    # Finds the installed copy of any program: the override folder if any, then the fixed folders, then the PATH search.
    def installed(program):
        # The override folder only applies to the programs ffmpeg_choice lists.
        folder_override = chosen if program in ffmpeg_choice.PROGRAMS else None  # chosen is None unless the folder may supply this pair
        # Search order: the override folder if any, then the fixed folders in TOOL_DIRECTORIES.
        tool_order = ((folder_override,) if folder_override else ()) + (
            ffmpeg_choice.INSTALLED_DIRECTORIES if program in ffmpeg_choice.PROGRAMS else TOOL_DIRECTORIES)
        # The first executable candidate, else the PATH search (None when not installed).
        return next((candidate for candidate in (f'{folder}/{program}' for folder in tool_order)
                     if os.access(candidate, os.X_OK)), None) or shutil.which(program)
    # With no override folder, ffmpeg and ffprobe go through the bundled-or-installed choice (D-432).
    if not chosen and name in ('ffmpeg', 'ffprobe'):
        # The chooser returns the path from the chosen side, or None.
        path = ffmpeg_choice.pick(name, installed)
    else:
        # Everything else is the installed copy as before.
        path = installed(name)
    # Fall back to the PATH search (shutil.which) when none of the fixed folders held the program; still empty means
    # not installed.
    if not path:
        # Plain-English error; the app shows it to the user.
        raise RuntimeError(f'{name} is not installed. Use Set Up Tools first.')
    # Return the full path so callers can pass it straight to subprocess.
    return path


# Start a tool and remember it, so that stopping the analysis also stops the tool.
# Start the tool as a child process and remember it in children. Extra keyword options (stdout, stderr, text) are
# passed straight to subprocess.Popen. Returns the Popen object.
def start(command, **options):
    # Held so that stopping cannot begin between the check and the new tool being listed.
    with children_lock:
        # A stage thread must not start another tool once Stop has been pressed.
        if stopping.is_set():
            raise SystemExit(130)
        # Popen starts the program and returns at once without waiting for it to finish.
        process = subprocess.Popen(command, **options)
        # Remember the process so stop() can terminate it if the analysis is cancelled.
        children.append(process)
    # Return the Popen object so the caller can read its output pipe and later pass it to finish().
    return process


# Wait for a started tool to finish, forget it, and raise RuntimeError carrying the tool's last error line if it
# failed. errors is the temporary file the tool wrote its error text to.
def finish(process, errors):
    # wait() blocks until the program ends and returns its exit status (0 means success).
    status = process.wait()
    # The process has ended, so it no longer needs to be stopped on cancel.
    children.remove(process)
    # A non-zero exit status means the tool failed.
    if status:
        # Rewind the error file to the beginning so its whole content can be read.
        errors.seek(0)
        # Read everything the tool wrote to its error output.
        text = errors.read()
        # The error file is opened in binary mode, so decode the bytes; errors='replace' swaps undecodable bytes for a
        # placeholder instead of raising. Text is kept unchanged if it is already a string.
        text = text.decode(errors='replace') if isinstance(text, bytes) else text
        # Raise with the last non-empty line of the error text (FFmpeg prints the real cause last); if the tool
        # printed nothing, use a generic message that names the exit status.
        raise RuntimeError((text.strip().splitlines() or [f'The tool stopped with status {status}.'])[-1])


# End a tool whose result is no longer wanted: ask it to stop, force it after a few seconds, and forget it.
def discard(process):
    # Still running.
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    # finish() may already have removed it.
    if process in children:
        children.remove(process)


# Stop every running tool, and wait until each has really gone.
def end_tools():
    # After this no further tool can start, so the copied list is complete.
    with children_lock:
        stopping.set()
        running = list(children)
    # Ask them all first (SIGTERM), so none keeps decoding while another is waited for.
    for process in running:
        process.terminate()
    for process in running:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


# Signal handler for SIGTERM (the app asking us to stop): terminate every running tool and exit with status 130. The
# *_ parameter accepts and ignores the signal number and frame that Python passes in.
def stop(*_):
    # Ask every tool to stop and wait for it.
    end_tools()
    # SystemExit(130) ends the program; 130 is the usual status for 'stopped by a signal'.
    raise SystemExit(130)


# If the app disappears without stopping us, do not leave tools decoding on their own.
# Runs on a background thread. os.getppid() is the id of the parent process; if the app dies the id changes (the
# process is adopted by another), and this loop notices and shuts the tools down.
def stop_when_orphaned(parent):
    # Still the same parent: the app is alive.
    while os.getppid() == parent:
        # Check again in 2 seconds; a short sleep keeps the cost of watching negligible.
        time.sleep(2)
    # Parent is gone: end every tool, so no orphaned decode keeps using the processor.
    end_tools()
    # os._exit ends the process immediately without cleanup, which is right for a watcher thread; 130 matches the stop
    # status.
    os._exit(130)


# Format a time in seconds as H:MM:SS.mmm. Negative times get a leading minus; the sign is suppressed when the rounded
# value is zero so '-0:00:00.000' never appears.
def clock(seconds):
    # Convert to whole milliseconds, rounded; abs() handles the sign separately.
    whole = int(round(abs(seconds) * 1000))
    # A '-' only for a genuinely negative, non-zero time.
    sign = '-' if seconds < 0 and whole else ''
    # Split milliseconds into hours, minutes, seconds and milliseconds with integer division and remainder; :02 and
    # :03 pad with zeros. Underscores in 3_600_000 are only digit separators.
    return f'{sign}{whole // 3_600_000}:{whole // 60_000 % 60:02}:{whole // 1000 % 60:02}.{whole % 1000:03}'


# Format a bit rate given in bits per second as thousands of bits per second ('kb/s') with thousands separators and no
# decimals.
def rate(bits_per_second):
    # The ',.0f' format adds thousands separators and rounds to a whole number.
    return f'{bits_per_second / 1000:,.0f} kb/s'


# Run ffprobe once and return its JSON description of every stream and of the container ('format'). Raises
# RuntimeError with ffprobe's message when the file cannot be read.
def probe(path):
    # -v error shows only errors; -show_streams and -show_format list the streams and the container; -of json prints
    # JSON (https://ffmpeg.org/ffprobe.html).
    result = subprocess.run((find('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path),
                            # text=True returns text instead of bytes; capture_output=True collects standard output
                            # and standard error.
                            text=True, capture_output=True)
    # A non-zero exit status means ffprobe could not read the file, for example because it is missing or damaged.
    if result.returncode:
        # Prefer ffprobe's own message; fall back to a generic one when it printed nothing.
        raise RuntimeError(result.stderr.strip() or 'The file could not be read.')
    # Parse the JSON text into dictionaries and lists; callers read ['streams'] and ['format'].
    return json.loads(result.stdout)


# Build the heading line for one stream, for example 'Audio track 2 (stream 3) · eac3 · eng · Main mix'. number counts
# tracks of the same kind from 1; stream shows ffprobe's 0-based index plus one so it reads as a normal position.
def title(stream, number):
    # Make a copy of the stream's tags with lower-case keys, because tag names differ in capitals between containers
    # (LANGUAGE, language).
    tags = {key.lower(): value for key, value in stream.get('tags', {}).items()}
    # First part: the kind of stream (video, audio, subtitle) with a capital letter, its track number and its position
    # in the file.
    parts = [f'{stream["codec_type"].title()} track {number} (stream {stream["index"] + 1})',
             # Then the codec name, the language tag and the title tag; any of these may be missing (None).
             stream.get('codec_name', 'unknown'), tags.get('language'), tags.get('title')]
    # Join only the parts that exist, separated by ' · '.
    return ' · '.join(part for part in parts if part)


# Packets: one stream's packet table (time, size, key-frame flag, duration of every packet) kept in flat typed arrays,
# because a long film has millions of audio packets and Python lists of floats would use far too much memory.
class Packets:
    """One stream's packet table, held in flat arrays: a long film has millions of audio packets."""

    # Create empty arrays: 'd' is a double-precision float, 'q' a signed 64-bit integer, bytearray holds one flag byte
    # per packet.
    def __init__(self):
        # decode times, presentation times and durations, all in seconds.
        self.times, self.shown_times, self.durations = array('d'), array('d'), array('d')
        # packet sizes in bytes, and a 1 or 0 key-frame flag per packet.
        self.sizes, self.keys = array('q'), bytearray()

    # Add one packet. dts is the decode time (when it must be decoded) and pts the presentation time (when it is shown);
    # both may be None when the container does not store them, and they differ for video with B-frames. size is in
    # bytes; key is 1 for a key frame; duration is in seconds.
    def add(self, dts, pts, size, key, duration):
        # NaN (not a number) marks a time the file does not give.
        missing = math.nan
        # The decode time falls back to the presentation time, then to NaN, so every packet gets the best available
        # value.
        self.times.append(dts if dts is not None else pts if pts is not None else missing)
        # The presentation time falls back to the decode time, then to NaN.
        self.shown_times.append(pts if pts is not None else dts if dts is not None else missing)
        # Store the duration.
        self.durations.append(duration)
        # Store the packet size in bytes.
        self.sizes.append(size)
        # Store the key flag (True becomes 1, False becomes 0 when added to a bytearray).
        self.keys.append(key)

    # len(packets) is the number of packets, taken from the size array.
    def __len__(self):
        # One size is stored for each packet, so the length of the size array is the packet count.
        return len(self.sizes)


# Again: wraps a function that builds a generator so the same sequence can be walked more than once without storing
# it. Several report functions loop over the packets twice (once to find the range, once to count).
class Again:
    """A sequence that is rebuilt each time it is read, so it never has to be stored."""

    # Keep the function that creates a fresh generator.
    def __init__(self, make):
        # Keep the function that creates a fresh generator each time it is called.
        self.make = make

    # Called by a for loop: each loop gets a brand new generator, so earlier loops do not use it up.
    def __iter__(self):
        # Return a brand new generator from the stored function, so every for loop starts at the beginning.
        return self.make()


# (time, size, duration) of every packet that has a time.
# Return a re-readable sequence of (time, size, duration) for every packet that has a decode time. Packets with no
# time (NaN) are skipped because they cannot be placed on the timeline.
def timed_packets(packets):
    # zip pairs up the three arrays packet by packet; the lambda is only run when somebody loops, so nothing is
    # stored.
    return Again(lambda: (entry for entry in zip(packets.times, packets.sizes, packets.durations)
                          # entry[0] is the time; math.isnan filters out packets without one.
                          if not math.isnan(entry[0])))


# (presentation time, duration) in presentation order. Only reordered video needs sorting.
# Return (presentation time, duration) pairs in presentation order. Video with B-frames is stored in decode order, so
# its presentation times can go backwards; only that case needs the cost of sorting.
def shown_packets(packets):
    # Nested helper that builds a fresh generator of the pairs, skipping packets whose presentation time is NaN.
    def pairs():
        # Generator expression over the two arrays.
        return (pair for pair in zip(packets.shown_times, packets.durations) if not math.isnan(pair[0]))

    # Start lower than any time so the first packet never counts as going backwards.
    previous = -math.inf
    # Walk the pairs once to check whether the times only ever go up.
    for when, _ in pairs():
        # A time lower than the one before means the packets are in decode order, not presentation order.
        if when < previous:
            # Build the sorted list (tuples sort by presentation time first) and return it. This costs memory but is
            # only needed for reordered video.
            return sorted(pairs())
        # Remember this time so the next one can be compared with it.
        previous = when
    # The times already go up, so return the cheap re-readable wrapper instead of a stored list.
    return Again(pairs)


# Collect time, size, key flag and duration for every packet.
# Run ffprobe over the whole file and fill one Packets table per stream. Returns {stream index: Packets}.
# report_progress(seconds) is called every 20000 packets so the app can show how far along the scan is. Raises
# RuntimeError if ffprobe fails.
def read_packets(path, report_progress=lambda seconds: None):
    # -show_packets lists every packet and -show_entries limits the fields to stream_index, pts_time, dts_time,
    # duration_time, size and flags; compact=p=0 prints one line per packet as name=value pairs separated by '|'
    # (https://ffmpeg.org/ffprobe.html).
    command = (find('ffprobe'), '-v', 'error', '-show_packets', '-show_entries',
               'packet=stream_index,pts_time,dts_time,duration_time,size,flags', '-of', 'compact=p=0', path)
    # packets maps stream index to its table; count numbers the packets read for the progress calls.
    packets, count = {}, 0
    # Temporary file collects ffprobe's error text; the with-statement closes and deletes it even if an error is
    # raised.
    with tempfile.TemporaryFile() as errors:
        # Start ffprobe with its standard output as a pipe we read line by line; text=True gives str lines.
        process = start(command, stdout=subprocess.PIPE, stderr=errors, text=True)
        # Read the output as it is produced, one packet per line, so the whole listing is never held in memory.
        for line in process.stdout:
            # Split 'a=1|b=2' into pieces at '|', then each piece at the first '=' only (split('=', 1)), and build a
            # dictionary of field name to text. Pieces without '=' are ignored.
            fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
            # A line without a stream index or size is not a packet line (blank or unexpected), so skip it.
            if 'stream_index' not in fields or 'size' not in fields:
                # continue goes straight to the next line.
                continue

            # Nested helper: read one field as a float, or None when it is missing or 'N/A' (ffprobe's word for
            # unknown).
            def number(name):
                # fields.get returns None for a missing name.
                value = fields.get(name)
                # Convert to a float unless the value was missing or N/A.
                return None if value in (None, 'N/A') else float(value)

            # Presentation and decode times in seconds, or None.
            pts, dts = number('pts_time'), number('dts_time')
            # Which stream this packet belongs to (ffprobe's 0-based index).
            index = int(fields['stream_index'])
            # First packet seen for this stream: create its table.
            if index not in packets:
                # Create an empty Packets table for the stream.
                packets[index] = Packets()
            # Add the packet: 'K' in the flags text means a key frame (ffprobe writes flags like 'K_' or '__'); size
            # comes as text, so int().
            packets[index].add(dts, pts, int(fields['size']), 'K' in fields.get('flags', ''),
                               # A missing or zero duration is stored as 0.0.
                               number('duration_time') or 0.0)
            # Count the packet for the progress report.
            count += 1
            # Report progress only every 20000 packets (to keep the output small), and only when there is a time to
            # show; the 'or' prefers the presentation time and falls back to the decode time.
            if count % 20000 == 0 and (pts or dts):
                # Tell the app how far into the file the scan has reached.
                report_progress(pts or dts)
        # Wait for ffprobe to end and raise RuntimeError with its message if it failed.
        finish(process, errors)
    # Return the tables, one per stream index.
    return packets


# Bits per second in each complete stretch of the given length, counted from the first packet.
# The returned times are file times, so they can be compared with the other times in the report.
# Compute the bit rate for each complete stretch of the given length. Returns a list of (bits per second, start time
# of the stretch) with file times so they can be compared with other times in the report; the part-filled stretch at
# the end is left out because it would look falsely low.
def window_rates(timed, length):
    # timed is a re-readable sequence of (time, size, duration) because it is read twice here.
    """timed: (time, size, duration), readable twice. The part-filled stretch at the end is left out."""
    # First pass state: the earliest time and the latest end time (time plus duration).
    origin, end = math.inf, -math.inf
    # Walk every packet once to find the span of the stream.
    for when, _, duration in timed:
        # min and max keep the running earliest start and latest end.
        origin, end = min(origin, when), max(end, when + duration)
    # No packet had a time, so there is nothing to measure.
    if origin == math.inf:
        # No packets had a time, so return an empty list; the callers then say the track is too short or skip the lines.
        return []
    # How many whole stretches fit; the +0.001 absorbs floating point error so an exact fit is not lost.
    complete = int((end - origin) / length + 0.001)
    # One bit counter per complete stretch, all starting at zero.
    totals = [0] * complete
    # Second pass: put every packet into the stretch it starts in.
    for when, size, _ in timed:
        # Integer part of the offset divided by the stretch length is the stretch number.
        slot = int((when - origin) / length)
        # Packets that start in the incomplete last stretch are ignored.
        if slot < complete:
            # Add the packet's size in bits (bytes times 8).
            totals[slot] += size * 8
    # Divide each stretch's bits by its length to get bits per second; pair each rate with the file time where its
    # stretch starts (origin + slot * length).
    return [(total / length, origin + slot * length) for slot, total in enumerate(totals)]


# Build the 'average, minimum and maximum bit rate' report lines for one stream from its timed packets. Returns a list
# of text lines and records the same figures as facts.
def bit_rate_lines(timed):
    # Find the stream's first time, last end and total bytes in one pass.
    origin, end, size = math.inf, -math.inf, 0
    # Loop over every packet's time, size and duration.
    for when, bytes_used, duration in timed:
        # Update the earliest start, latest end and running byte total in one tuple assignment.
        origin, end, size = min(origin, when), max(end, when + duration), size + bytes_used
    # Collect the lines to return.
    lines = []
    # Only report an average when the span has a positive length (a single packet has none).
    if end > origin:
        # Average bits per second = total bytes * 8 divided by the time span; the fact stores the number, with an
        # exact 'bit/s' text.
        lines.append(report_line('Average bit rate', rate(size * 8 / (end - origin)), 'scan.average_bitrate', size * 8 / (end - origin),
                          f'{size * 8 / (end - origin):,.0f} bit/s'))
    # Repeat for each window length (1 second and 10 seconds).
    for length in WINDOWS:
        # Per-stretch bit rates for this length.
        found = window_rates(timed, length)
        # Empty means the track is shorter than one stretch.
        if not found:
            # Say plainly that the track is too short for this window (a text line only, no fact is recorded).
            lines.append(f'  Min/max over {length} s'.ljust(31) + ': the track is shorter than that')
            # continue skips to the next window length.
            continue
        # Tuples compare by their first item, so min and max pick the lowest and highest bit rate; item [0] is the
        # rate, [1] the time.
        low, high = min(found), max(found)
        # Minimum line with the file time it happens at; the fact id includes the window length.
        lines.append(report_line(f'Minimum bit rate ({length} s)', f'{rate(low[0])} at {clock(low[1])}',
                          f'scan.min_bitrate_{length}s', low[0], f'{low[0]:,.0f} bit/s'))
        # Maximum line, built the same way.
        lines.append(report_line(f'Maximum bit rate ({length} s)', f'{rate(high[0])} at {clock(high[1])}',
                          f'scan.max_bitrate_{length}s', high[0], f'{high[0]:,.0f} bit/s'))
    # Return all lines: average first, then minimum and maximum for each window length.
    return lines


# Generator that yields each item together with the one that follows it, for example [a, b, c] gives (a, b) then (b,
# c). Used to compare neighbouring packets.
def pairs_in(sequence):
    """Each item with the one that follows it."""
    # iter() makes a one-use iterator so the first item can be taken out separately.
    iterator = iter(sequence)
    # next(iterator, None) takes the first item, or None for an empty sequence.
    previous = next(iterator, None)
    # Loop over the remaining items.
    for item in iterator:
        # yield hands one pair to the caller and pauses until the next is asked for.
        yield previous, item
        # The current item becomes the 'previous' item for the next pair.
        previous = item


# Find places where one packet does not follow on from the one before it.
# Find places where one packet does not follow on from the one before it. Returns (gaps, overlaps, typical spacing):
# gaps and overlaps are lists of (time, size of the problem in seconds). shown is (presentation time, duration) in
# presentation order and can be read twice.
def timing_breaks(shown):
    """shown: (presentation time, duration), in presentation order, readable twice."""
    # Count how often each spacing between neighbouring presentation times occurs, rounded to a microsecond so tiny
    # float differences do not split the groups.
    steps = Counter(round(b[0] - a[0], 6) for a, b in pairs_in(shown))
    # No neighbouring pairs (fewer than two packets): nothing to analyse.
    if not steps:
        # Return no gaps, no overlaps and a typical spacing of 0 so callers need no special case.
        return [], [], 0
    # middle is half the number of spacings; passed counts how many have been used so far.
    middle, passed = sum(steps.values()) // 2, 0
    # Walk the spacings from smallest to largest to find the median spacing (the value where more than half have been
    # seen).
    for typical in sorted(steps):
        # Add how often this spacing occurred.
        passed += steps[typical]
        # Past the halfway point: this spacing is the median.
        if passed > middle:
            # Stop: 'typical' now holds the median spacing between neighbouring packets.
            break
    # Lists for gaps (a hole before the next packet) and overlaps (the next packet starts before this one ends).
    gaps, overlaps = [], []
    # Look at each packet and the one after it; the underscore ignores the next packet's duration.
    for (when, duration), (following, _) in pairs_in(shown):
        # Where this packet should end: its own duration, or the typical spacing when the duration is unknown or zero.
        expected = when + (duration or typical)
        # A hole larger than half a typical spacing (and at least 5 ms, so ordinary timestamp jitter is ignored)
        # counts as a gap.
        if following - expected > max(typical * 0.5, 0.005):
            # Record the time of the gap and its size in seconds.
            gaps.append((when, following - expected))
        # The next packet starts earlier than expected by the same margin: an overlap.
        elif expected - following > max(typical * 0.5, 0.005):
            # Record the time of the overlap and its size.
            overlaps.append((when, expected - following))
    # Return the gaps, the overlaps and the median spacing the caller uses for frame-rate figures.
    return gaps, overlaps, typical


# Make one report line for a list of timing problems: 'none', or how many there are with the largest one and where it
# is. found is a list of (time, size in seconds).
def break_line(label, found, fact_id=None):
    # Empty list: nothing wrong.
    if not found:
        # Report 'none' and record zero as the number.
        return report_line(label, 'none', fact_id, 0)
    # The largest problem by size (item [1]).
    worst = max(found, key=lambda item: item[1])
    # Count, then the largest problem in milliseconds and the file time where it happens; the recorded number is the
    # count.
    return report_line(label, f'{len(found)}, largest {worst[1] * 1000:.0f} ms at {clock(worst[0])}', fact_id, len(found))


# Picture subtitles come as "display sets": one packet each in MKV, one per segment in MPEG-TS and .sup.
# Generator that groups the packets of a picture-subtitle stream into display sets, yielding (start time, total size
# in bytes) for each. Packets less than 1 ms apart belong to the same set.
def display_sets(packets):
    """(time, total size) of each set. Packets less than 1 ms apart belong to the same set."""
    # Start state: no set open yet, no previous time, zero bytes.
    start_time, previous, size = None, None, 0
    # Walk presentation times and sizes together.
    for when, bytes_used in zip(packets.shown_times, packets.sizes):
        # A packet with no time takes the previous packet's time (or 0.0 at the very start).
        if math.isnan(when):
            # Use the previous time, so it joins the set that is already open.
            when = previous or 0.0
        # A gap of 1 ms or more since the previous packet means a new set starts here.
        if previous is not None and abs(when - previous) >= 0.001:
            # Hand the finished set (start time and bytes) to the caller.
            yield start_time, size
            # Begin the next set at this packet's time with no bytes yet.
            start_time, size = when, 0
        # The very first packet opens the first set.
        if start_time is None:
            # The first packet opens the first display set, so its time becomes the set's start time.
            start_time = when
        # Remember this time and add the packet's bytes to the current set.
        previous, size = when, size + bytes_used
    # After the loop, the last set is still open.
    if previous is not None:
        # Yield the final set, which the loop above never closed.
        yield start_time, size


# A picture caption is on screen from the first set that draws something until a short set clears it.
# Count captions in a picture-subtitle stream (Blu-ray PGS) and how long they are on screen. Returns report lines. A
# caption is on screen from the first set that draws something until a short set clears it.
def picture_subtitle_lines(packets):
    # captions counts captions; updates counts changes while one is on screen; on_screen totals seconds; since is when
    # the current caption appeared (None when nothing is on screen).
    captions, updates, on_screen, since = 0, 0, 0.0, None
    # Look at each display set in time order.
    for when, size in display_sets(packets):
        # NOTE: the 64-byte limit for 'this display set draws something' is a heuristic, not taken from the PGS
        # specification; Reason not recorded.
        # A set bigger than 64 bytes draws something; smaller ones are 'clear the screen' sets. The threshold is an
        # assumption that these small sets carry no picture.
        if size > 64:
            # Nothing was on screen, so this set makes a new caption appear.
            if since is None:
                # Count the caption and remember when it appeared (a tuple assignment sets both values at once).
                captions, since = captions + 1, when
            # A caption was already showing: this set changes it (a fade or a replacement).
            else:
                # Count the change (a fade, or one caption replacing another).
                updates += 1
        # A small set while a caption is showing clears it.
        elif since is not None:
            # Add the time it was visible and mark the screen as empty again.
            on_screen, since = on_screen + when - since, None
    # First report line: the caption count, recorded as a fact.
    lines = [report_line('Subtitle events', f'{captions:,}', 'scan.subtitle_events', captions)]
    # Mention changes only when there were some.
    if updates:
        # A plain text line only; this figure is not recorded as a fact.
        lines.append(f'  Changes while on screen      : {updates:,} (fades, or a caption replacing another)')
    # Show the total time, or say it is not recorded when it is zero.
    shown = clock(on_screen) if on_screen > 0 else 'not recorded in the file'
    # A caption still showing at the end of the file has no recorded end.
    if since is not None and on_screen > 0:
        # Say that the total leaves out that last caption.
        shown += ' (the last caption has no end time)'
    # Return the lines plus the time line; the recorded number is None when no time is known.
    return lines + [report_line('Time on screen', shown, 'scan.time_on_screen', on_screen if on_screen > 0 else None)]


# Count captions and the time they are on screen.
# Report line(s) for a subtitle stream: number of captions and their total time on screen. Picture subtitles take a
# separate path; text subtitles (such as SRT or ASS) count packets here.
def subtitle_lines(codec, packets):
    # hdmv_pgs_subtitle is FFmpeg's name for Blu-ray picture subtitles.
    if codec == 'hdmv_pgs_subtitle':
        # Hand picture subtitles to the display-set method above and return its lines.
        return picture_subtitle_lines(packets)
    # Text subtitles: count of events, total time, and whether any event had no end time.
    cues, on_screen, unknown = 0, 0.0, False
    # Each packet is one caption: its size and duration.
    for size, duration in zip(packets.sizes, packets.durations):
        # Each text-subtitle packet is one caption. The size and duration of each packet are read from the table.
        # An empty text caption is 2 bytes.
        # A caption of 2 bytes or fewer is empty text, not a real caption.
        if size <= 2:
            # Empty text caption: not counted as an event, so it adds nothing to the caption count or the time on screen.
            continue
        # Count this caption as one subtitle event.
        cues += 1
        # Add its duration when the file gives one.
        if duration > 0:
            # Add to the on-screen total.
            on_screen += duration
        # No duration recorded for this caption.
        else:
            # Remember this, so the total is labelled as incomplete.
            unknown = True
    # Two report lines: the caption count, and the time on screen (with a note when some captions have no end time, or
    # 'not recorded' when there is none).
    return [report_line('Subtitle events', f'{cues:,}', 'scan.subtitle_events', cues),
            report_line('Time on screen', (clock(on_screen) + (' (some captions have no end time)' if unknown else '')
                                    if on_screen else 'not recorded in the file'), 'scan.time_on_screen',
                 on_screen if on_screen else None)]


# Build the 'stream size, start and end, packet counts, frame rate, keyframes, timing gaps' report lines for one
# stream. stream is ffprobe's stream dictionary, packets its Packets table and total_bytes the file size (to show a
# percentage). Returns a list of lines; also records facts and each stream's span.
def structure_lines(stream, packets, total_bytes):
    # video, audio or subtitle.
    kind = stream['codec_type']
    # Total bytes of all packets of this stream.
    size = sum(packets.sizes)
    # Presentation-order times (sorted when the video is reordered).
    shown = shown_packets(packets)
    # count of timed packets, first time, latest end, and the last presentation time.
    count, first, last, final = 0, None, -math.inf, None
    # Walk the (time, duration) pairs once.
    for when, duration in shown:
        # Count the packet, remember the first time (only set the first time round) and keep the last presentation
        # time seen.
        count, first, final = count + 1, when if first is None else first, when
        # The stream ends where the furthest packet ends (time plus duration).
        last = max(last, when + duration)
    # Size line: bytes and the share of the whole file; max(total_bytes, 1) avoids dividing by zero.
    lines = [report_line('Stream size', f'{size:,} bytes ({size * 100 / max(total_bytes, 1):.2f}% of the file)', 'scan.stream_size',
                  size, f'{size:,} bytes')]
    # No packet had a time: nothing more can be reported.
    if not count:
        # Return the size line alone; there is nothing more to say about a stream with no timed packets.
        return lines
    # Start and end of the stream in file time; the fact is its length in seconds.
    lines.append(report_line('Starts / ends', f'{clock(first)} / {clock(last)}', 'scan.span', last - first))
    # Remember the length so scan() can report the longest as the measured duration.
    RECORD.spans.append(last - first)
    # Subtitles have their own, simpler statistics.
    if kind == 'subtitle':
        # Add the caption statistics and return; subtitles have no frame rate or key frames.
        return lines + subtitle_lines(stream.get('codec_name'), packets)
    # Number of pictures (video) or audio packets.
    lines.append(report_line('Pictures' if kind == 'video' else 'Audio packets', f'{len(packets):,}', 'scan.packets', len(packets)))
    # Smallest and largest packet in bytes. The recorded fact 'scan.packet_sizes' holds only the largest, although the text line
    # shows both; the fact name is kept as it is because the Properties view may read stored facts by it.
    lines.append(report_line('Smallest / largest packet', f'{min(packets.sizes):,} / {max(packets.sizes):,} bytes', 'scan.packet_sizes',
                      max(packets.sizes)))
    # Timing problems and the typical spacing between packets.
    gaps, overlaps, typical = timing_breaks(shown)
    # For video with a usable typical spacing, report frame rate and keyframes.
    if kind == 'video' and typical:
        # Spacing counts again, rounded to a millisecond for grouping.
        steps = Counter(round(b[0] - a[0], 3) for a, b in pairs_in(shown))
        # Frame rate measured = (frames - 1) / elapsed time from first to last presentation time.
        lines.append(report_line('Frame rate measured', f'{(count - 1) / (final - first):.3f} fps', 'scan.frame_rate',
                          (count - 1) / (final - first)))
        # Count the spacings that are within 2 ms of the typical one, to see how steady the frame rate is.
        common = sum(number for step, number in steps.items() if abs(step - typical) <= 0.002)
        # Constant when at least 99.9% of spacings are typical (with one spacing of slack).
        steady = common >= count * 0.999 - 1
        # Frame spacing line: constant or variable, with the share at the typical spacing in milliseconds; the fact is
        # 1 for variable and 0 for constant.
        lines.append(report_line('Frame spacing', f'{"constant" if steady else "variable"}'
                          f' ({common * 100 / max(count - 1, 1):.2f}% at {typical * 1000:.2f} ms)',
                          'scan.frame_rate_variable', 0 if steady else 1))
        # Times of the key frames, sorted; packets without a time are left out.
        keys = sorted(when for when, key in zip(packets.shown_times, packets.keys) if key and not math.isnan(when))
        # Report how many key frames (frames that can be decoded on their own) there are.
        lines.append(report_line('Keyframes', f'{len(keys):,}', 'scan.keyframes', len(keys)))
        # Spacing needs at least two key frames.
        if len(keys) > 1:
            # Distance in seconds between each key frame and the next: zip pairs the list with itself shifted by one
            # place.
            distances = [b - a for a, b in zip(keys, keys[1:])]
            # Index of the longest distance (max over the positions, keyed by the distance).
            longest = max(range(len(distances)), key=distances.__getitem__)
            # Average and longest distance, and where the longest one is.
            lines.append(report_line('Keyframe spacing', f'average {sum(distances) / len(distances):.2f} s, '
                              f'longest {distances[longest]:.2f} s at {clock(keys[longest])}',
                              'scan.keyframe_spacing_max', distances[longest]))
    # Report timing gaps (places where the next packet starts late).
    lines.append(break_line('Timing gaps', gaps, 'scan.timing_gaps'))
    # Report timing overlaps (places where the next packet starts before the previous one ends).
    lines.append(break_line('Timing overlaps', overlaps, 'scan.timing_overlaps'))
    # Return all the lines for this stream.
    return lines


# Bits: reads a frame header bit by bit (big-endian, most significant bit first), as Dolby frame headers are not byte
# aligned.
class Bits:
    # Keep the whole header as one big integer, its length in bits, and how many bits have been taken.
    def __init__(self, data):
        # int.from_bytes(data, 'big') treats the bytes as one big-endian number; bits = bytes * 8.
        self.value, self.length, self.position = int.from_bytes(data, 'big'), len(data) * 8, 0

    # Return the next count bits as a number, or raise ValueError when the data runs out. take(0) returns 0.
    def take(self, count):
        # Advance the position first.
        self.position += count
        # Past the end of the data: the frame was cut short.
        if self.position > self.length:
            # The caller (read_dolby_track) catches this ValueError and skips on to the next sync word.
            raise ValueError('The frame is too short.')
        # Shift the wanted bits down to the bottom (right shift) and mask off the higher ones with (1 << count) - 1.
        return self.value >> (self.length - self.position) & ((1 << count) - 1)


# Heavy compression word (compr) in decibels, ATSC A/52 section 7.7.2. Dolby Digital frames carry an 8-bit gain word;
# this converts it to the gain in dB. Input: 0-255. Output: float.
# Heavy compression word (compr) in decibels, ATSC A/52 section 7.7.2.
# The top 4 bits are a signed exponent, the low 4 bits a mantissa.
def compr_decibels(word):
    # The top 4 bits of the word are the exponent.
    shift = word >> 4
    # Convert the 4-bit exponent from unsigned to signed (values above 7 are negative).
    shift -= 16 if shift > 7 else 0
    # Gain = (exponent + 1) * 6.02 dB (each step doubles the level, 20*log10(2) dB) plus the mantissa part
    # 20*log10((16 + m) / 32), where m is the low 4 bits.
    return (shift + 1) * 20 * math.log10(2) + 20 * math.log10((16 + (word & 15)) / 32)


# Dynamic range word (dynrng) in decibels, ATSC A/52 section 7.7.1. Same idea as compr but with a 3-bit signed
# exponent and a 5-bit mantissa. Input: 0-255. Output: float.
# Dynamic range word (dynrng) in decibels, ATSC A/52 section 7.7.1.
# Top 3 bits are the signed exponent.
def dynrng_decibels(word):
    # The top 3 bits of the word are the exponent.
    shift = word >> 5
    # Make it signed (values above 3 are negative).
    shift -= 8 if shift > 3 else 0
    # Gain = (exponent + 1) * 6.02 dB plus the mantissa part 20*log10((32 + m) / 64), where m is the low 5 bits.
    return (shift + 1) * 20 * math.log10(2) + 20 * math.log10((32 + (word & 31)) / 64)


# AC-3 bit rates in kb/s, indexed by frmsizecod divided by 2 (ATSC A/52 table 5.18). Only 19 entries are valid.
AC3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)
# AC-3 sample rates in Hz, indexed by the 2-bit fscod code (0 = 48 kHz, 1 = 44.1 kHz, 2 = 32 kHz; 3 is reserved).
AC3_SAMPLE_RATES = (48000, 44100, 32000)
# Channel layouts indexed by acmod (front/back channel counts); mode 0 is dual mono. LFE (the low-frequency effects
# channel) is added separately.
CHANNEL_MODES = ('1+1 (two mono)', '1/0', '2/0', '3/0', '2/1', '3/1', '2/2', '3/2')


# Frame length in bytes for an AC-3 frame, from the sample-rate code and the frame size code. Returns an int.
def ac3_frame_size(code_rate, code_size):
    # Look up the bit rate for this size code (the low bit only selects a rounding variant).
    kilobits = AC3_RATES[code_size >> 1]
    # 48 kHz frames are 4 bytes per kb/s of bit rate.
    if code_rate == 0:
        # Frame length in bytes for 48 kHz.
        return kilobits * 4
    # 32 kHz frames are 6 bytes per kb/s.
    if code_rate == 2:
        # Frame length in bytes for 32 kHz.
        return kilobits * 6
    # 44.1 kHz frames need a rounded figure: 2 * (320 * kb/s // 147) plus 2 bytes when the size code is odd.
    return 2 * (320 * kilobits // 147 + (code_size & 1))


# Read one frame's settings. dynrng is read from the first of the frame's blocks.
# Read the settings in one Dolby frame header. Dolby Digital (AC-3) and Digital Plus (E-AC-3) differ in layout. The
# dynrng value is read from the first of the frame's blocks.
def read_dolby_frame(data):
    # Return (settings dictionary, frame length in bytes), or None when the data is not a valid frame start.
    """Return (settings, frame length), or None when this is not a frame start."""
    # A frame needs at least 8 bytes and starts with the sync word 0x0B77.
    if len(data) < 8 or data[:2] != b'\x0b\x77':
        # Return None so the caller can tell 'not a frame' from a real frame and search on for the next sync word.
        return None
    # The bsid (bit stream id) is the top 5 bits of byte 5 in both formats; above 10 means Digital Plus (E-AC-3),
    # otherwise AC-3.
    stream_id = data[5] >> 3
    # Bit reader over the first HEADER_BYTES bytes of the frame.
    bits = Bits(data[:HEADER_BYTES])
    # Skip the 16-bit sync word.
    bits.take(16)
    # bsid above 10 marks Enhanced AC-3 (Dolby Digital Plus); the fields are laid out differently from AC-3.
    if stream_id > 10:
        # Stream type (0 independent, 1 dependent, 2 AC-3 convert, 3 reserved) and the 3-bit substream id.
        kind, substream = bits.take(2), bits.take(3)
        # The frame size field is 11 bits holding 'size in 16-bit words minus one'; (n + 1) * 2 converts to bytes.
        length = (bits.take(11) + 1) * 2
        # fscod: 2-bit sample rate code.
        code_rate = bits.take(2)
        # Code 3 means the real rate is in the next 2 bits (half rates).
        if code_rate == 3:
            # Pick 24000, 22050 or 16000 Hz; the fourth value is reserved.
            sample_rate = (24000, 22050, 16000, None)[bits.take(2)]
            # Reserved value: not a usable frame.
            if sample_rate is None:
                # Give up on this position; the caller will search for the next sync word.
                return None
        else:
            # Normal sample rate: look up the 2-bit code in the table.
            sample_rate = AC3_SAMPLE_RATES[code_rate]
            # Skip the 2-bit block-count code; read_dolby_track reads it again directly from the bytes.
            bits.take(2)
        # Channel mode (3 bits) and whether the low-frequency channel is on (1 bit).
        mode, lfe = bits.take(3), bits.take(1)
        # Skip the 5-bit bit stream id, which was already examined above.
        bits.take(5)
        # Settings: a core frame is 'independent' when it is not a dependent-stream frame and has substream id 0.
        # Dependent frames only add channels. dialnorm is the dialogue level in dB; a stored 0 means -31.
        found = {'independent': kind != 1 and substream == 0, 'format': 'E-AC-3', 'rate': sample_rate,
                 'mode': mode, 'lfe': lfe, 'dialnorm': -(bits.take(5) or 31)}
        # compr is present only when its 1-bit flag is set; otherwise None.
        found['compr'] = compr_decibels(bits.take(8)) if bits.take(1) else None
        # Return the settings and the frame length so the caller can step to the next frame.
        return found, length
    # AC-3 header layout: skip the 16-bit CRC.
    bits.take(16)
    # Sample rate code (2 bits) and frame size code (6 bits).
    code_rate, code_size = bits.take(2), bits.take(6)
    # Reserved rate code or a size code outside the table: not valid.
    if code_rate == 3 or code_size >> 1 >= len(AC3_RATES):
        # Reject this position as not a valid AC-3 frame.
        return None
    # Frame length from the tables.
    length = ac3_frame_size(code_rate, code_size)
    # Skip bsid and bsmod (8 bits).
    bits.take(8)
    # Audio coding mode (acmod, 3 bits): which front and surround channels exist.
    mode = bits.take(3)
    # When a centre channel exists (and mode is not 1), a 2-bit centre mix level follows.
    if mode & 1 and mode != 1:
        # Skip the 2-bit centre mix level; it is not reported.
        bits.take(2)
    # When a surround channel exists, a 2-bit surround mix level follows.
    if mode & 4:
        # Skip the 2-bit surround mix level.
        bits.take(2)
    # Stereo mode carries a 2-bit Dolby Surround flag.
    if mode == 2:
        # Skip the 2-bit Dolby Surround mode.
        bits.take(2)
    # Low-frequency effects flag.
    lfe = bits.take(1)
    # AC-3 settings, including the core bit rate (kbps).
    found = {'independent': True, 'format': 'AC-3', 'rate': AC3_SAMPLE_RATES[code_rate], 'mode': mode, 'lfe': lfe,
             'kbps': AC3_RATES[code_size >> 1]}
    # Dual-mono (mode 0) has two sets of dialogue settings, suffixed '' and '2'.
    for suffix in ('', '2') if mode == 0 else ('',):
        # Dialogue normalisation in dB (negative); 0 means -31.
        found['dialnorm' + suffix] = -(bits.take(5) or 31)
        # Heavy compression gain when present.
        found['compr' + suffix] = compr_decibels(bits.take(8)) if bits.take(1) else None
        # Optional language code flag: skip its 8 bits.
        if bits.take(1):
            # Skip the 8-bit language code.
            bits.take(8)
        # Optional audio production information flag: skip its 7 bits.
        if bits.take(1):
            # Skip the 7 bits of audio production information (mixing level and room type).
            bits.take(7)
    # Skip the copyright and original-bitstream flags (2 bits).
    bits.take(2)
    # Two optional time codes, or the same number of mixing bits in the alternate syntax.
    for _ in range(2):
        # 1-bit flag: a time code follows.
        if bits.take(1):
            # Skip the 14 bits of the time code.
            bits.take(14)
    # Optional extra bit stream information: a 6-bit length (plus one), counted in bytes.
    if bits.take(1):
        # Skip that many bytes (times 8 bits).
        bits.take((bits.take(6) + 1) * 8)
    # Number of full-range channels for each channel mode.
    channels = (2, 1, 2, 3, 3, 4, 4, 5)[mode]
    # Skip two bits per channel (block switch and dither flags) to reach the first block's dynamic range field.
    bits.take(channels * 2)
    # dynrng is present only when its flag bit is set.
    found['dynrng'] = dynrng_decibels(bits.take(8)) if bits.take(1) else None
    # Return the settings and the frame length so the caller can step to the next frame.
    return found, length


# Summarise a list of values (some None) as 'lowest, typical, highest' in dB and the share of frames that have a
# value. frames is the total frame count.
def spread(values, frames):
    """Lowest, typical and highest of the values present, and how often they are present."""
    # Keep the values that exist, sorted ascending.
    present = sorted(value for value in values if value is not None)
    # Every frame lacked the value.
    if not present:
        # Say plainly that the value is not carried by this stream.
        return 'not present'
    # Typical is the middle value (the median) of the sorted list.
    return (f'lowest {present[0]:.2f} dB, typical {present[len(present) // 2]:.2f} dB, '
            # Present share = number of values / number of frames, as a percentage.
            f'highest {present[-1]:.2f} dB; present in {len(present) * 100 / frames:.1f}% of frames')


# Build the Dolby section of the scan report from the frames read. frames is a list of (time, settings) for
# independent frames; extensions counts dependent frames; channels is the total channel count from ffprobe. Returns
# text lines and records facts.
def dolby_report(frames, extensions=0, channels=None):
    """frames: (time, settings) for the independent frames, in order."""
    # No independent frame could be parsed from the stream.
    if not frames:
        # Report that no frame could be read (a plain text line, nothing recorded).
        return ['  Dolby frame settings         : none could be read']
    # Total number of frames read.
    total = len(frames)
    # Put the facts that follow under the 'Dolby settings over time' heading.
    RECORD.group = 'Dolby settings over time'
    # First report line: how many frames were read.
    lines = [report_line('Dolby frames read', f'{total:,}', 'scan.dolby_frames', total)]
    # Digital Plus streams may carry extension frames that add channels.
    if extensions:
        # Explain that they are not analysed; the channel total is added when known.
        lines.append(f'  Extension frames             : {extensions:,}. They add channels'
                     + (f' ({channels} in total)' if channels else '')
                     + '. The settings and format below describe the core only.')
    # Count how often each dialogue level occurs across the frames.
    levels = Counter(found['dialnorm'] for _, found in frames)
    # List the four most common levels with their share of frames; the fact is the most common level.
    lines.append(report_line('Dialogue level (dialnorm)', ', '.join(
        f'{level} dB ({count * 100 / total:.1f}%)' for level, count in levels.most_common(4)), 'scan.dialnorm',
        levels.most_common(1)[0][0]))
    # Summary of heavy compression gain (compr) across all frames, as lowest, typical and highest.
    lines.append('  compr (heavy compression)    : ' + spread((f.get('compr') for _, f in frames), total))
    # dynrng is read only for AC-3, so check any frame has it.
    if any('dynrng' in found for _, found in frames):
        # Summary of the dynamic range gain (dynrng) read from each frame's first audio block.
        lines.append('  dynrng (first block)         : ' + spread((f.get('dynrng') for _, f in frames), total))
    else:
        # Digital Plus frames are not read this deeply, so say so rather than show an empty figure.
        lines.append('  dynrng                       : not read for Dolby Digital Plus')
    # Track format changes over time: a list of (time, shape) and the previous shape.
    changes, previous = [], None
    # Every frame in time order.
    for when, found in frames:
        # Shape: format name, sample rate, channel layout (with LFE) and bit rate.
        shape = (found['format'], found['rate'], CHANNEL_MODES[found['mode']] + (' + LFE' if found['lfe'] else ''),
                 found.get('kbps'))
        # A different shape from the previous frame is a format change.
        if shape != previous:
            # Keep the time and the new shape of the format change.
            changes.append((when, shape))
            # Make this the previous shape.
            previous = shape

    # Nested helper: text such as 'AC-3 3/2 + LFE, 48000 Hz, 640 kb/s'.
    def describe(shape):
        # Shape items: [0] format, [1] sample rate, [2] layout, [3] bit rate (only AC-3 has one).
        return f'{shape[0]} {shape[2]}, {shape[1]} Hz' + (f', {shape[3]} kb/s' if shape[3] else '')

    # Digital Plus streams with extension frames describe only the core.
    label = 'Core format at the start' if extensions else 'Format at the start'
    # Format at the start of the stream, with the label padded to 31 columns.
    lines.append(f'  {label}'.ljust(31) + f': {describe(changes[0][1])}')
    # Number of changes (the first shape is not a change); recorded as a fact.
    lines.append(report_line('Format changes', f'{len(changes) - 1}', 'scan.format_changes', len(changes) - 1))
    # List up to the first ten changes.
    for when, shape in changes[1:11]:
        # Show when the change happens and the new format.
        lines.append(f'    from {clock(when)}: {describe(shape)}')
    # Only the first ten changes are listed, so say how many more there were.
    if len(changes) > 11:
        # Say how many were left out.
        lines.append(f'    and {len(changes) - 11} more')
    # Return all the Dolby lines.
    return lines


# Give each frame the file time of the packet it starts in, so late starts and gaps are kept.
# FrameClock: gives each Dolby frame the file time of the packet it starts in, so late starts and gaps in the file are
# kept. The compressed stream copied by ffmpeg has no times, so they are rebuilt from the packet table by byte
# position.
class FrameClock:
    # packets is the stream's table (or None); number is the current packet index; before is the bytes of earlier
    # packets; within is time already used inside this packet; elapsed is the running time when there is no table.
    def __init__(self, packets):
        # Keeps the packet list and four running counters: the packet number, bytes before this packet, time used inside it and elapsed time.
        self.packets, self.number, self.before, self.within, self.elapsed = packets, 0, 0, 0.0, 0.0

    # Return the file time for the frame starting at the given byte offset and lasting duration seconds. Frames must
    # be given in order.
    def at(self, offset, duration):
        """offset: where the frame starts in the copied stream. Frames must be given in order."""
        # No packet table: just count time from zero.
        if self.packets is None:
            # Add this frame's duration.
            self.elapsed += duration
            # The frame started where the running total was before this frame's duration was added.
            return self.elapsed - duration
        # Move forward to the packet that contains this offset, never past the last packet.
        while self.number + 1 < len(self.packets) and offset >= self.before + self.packets.sizes[self.number]:
            # Add the finished packet's size to the byte count.
            self.before += self.packets.sizes[self.number]
            # Next packet; its inner time restarts at zero.
            self.number, self.within = self.number + 1, 0.0
        # The packet's presentation time.
        when = self.packets.shown_times[self.number]
        # File time = the packet's time plus time used by earlier frames in the same packet; a packet with no time
        # counts as 0.
        when = self.within + (0.0 if math.isnan(when) else when)
        # Add this frame's duration so the next frame in the same packet starts after it.
        self.within += duration
        # Return the file time of the frame.
        return when


# Copy the compressed Dolby stream and read every frame header. Nothing is decoded.
# Copy the compressed Dolby stream with ffmpeg and read every frame header. Nothing is decoded. Returns (list of
# (time, settings), number of extension frames). report_progress is called every 20000 frames. Raises RuntimeError if
# ffmpeg fails.
def read_dolby_track(path, stream, packets=None, report_progress=lambda seconds: None):
    """Return the independent frames as (time, settings), and how many extension frames there were."""
    # -map selects the stream; -c copy copies without decoding; -f writes the raw ac3 or eac3 format to pipe:1
    # (standard output) (https://ffmpeg.org/ffmpeg.html). -nostdin stops ffmpeg waiting for keyboard input.
    command = (find('ffmpeg'), '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{stream["index"]}',
               '-c', 'copy', '-f', stream['codec_name'], 'pipe:1')
    # frames found, extension frame count, the bytes read but not yet parsed, and bytes already consumed (used to
    # place frames in the packet table).
    frames, extensions, buffer, consumed = [], 0, b'', 0
    # Clock that maps byte offsets to file times.
    clocked = FrameClock(packets)
    # Temporary file for ffmpeg's error text.
    with tempfile.TemporaryFile() as errors:
        # Start ffmpeg with its output as a pipe.
        process = start(command, stdout=subprocess.PIPE, stderr=errors)
        # Read until the stream ends.
        while True:
            # Read up to 1 MiB (1 << 20) at a time.
            block = process.stdout.read(1 << 20)
            # Append to the unparsed bytes.
            buffer += block
            # Parse position inside the buffer.
            position = 0
            # Continue while enough bytes remain for a header: a full 128 bytes while more data may arrive, or just 8
            # at the end of the stream.
            while len(buffer) - position >= (HEADER_BYTES if block else 8):
                # Try to read one frame header at this position.
                try:
                    # read_dolby_frame returns None for non-frames and raises ValueError for short data.
                    read = read_dolby_frame(buffer[position:position + HEADER_BYTES])
                # A short or damaged header raises ValueError.
                except ValueError:
                    # Handle both failure kinds the same way: search on for the next sync word.
                    read = None
                # This position is not the start of a valid frame.
                if read is None:
                    # Search for the next sync word from the next byte.
                    following = buffer.find(b'\x0b\x77', position + 1)
                    # Jump there, or to the end of the buffer if there is none.
                    position = following if following >= 0 else len(buffer)
                    # Go round the loop again from the new position.
                    continue
                # Settings and length of the frame.
                found, length = read
                # The whole frame has not arrived yet.
                if len(buffer) - position < length:
                    # Leave the inner loop and read more data; the partly arrived frame stays in the buffer.
                    break
                # Only independent frames are timed and counted.
                if found['independent']:
                    # AC-3 frames hold 6 audio blocks.
                    blocks = 6
                    # For Digital Plus, a code other than 3 in the top two bits of byte 4 means the block count is
                    # stored.
                    if found['format'] == 'E-AC-3' and buffer[position + 4] >> 6 != 3:
                        # Two bits give 1, 2, 3 or 6 blocks.
                        blocks = (1, 2, 3, 6)[buffer[position + 4] >> 4 & 3]
                    # Time of this frame (byte offset in the whole stream = consumed + position); each block is 256
                    # samples, so duration = blocks * 256 / sample rate.
                    when = clocked.at(consumed + position, blocks * 256 / found['rate'])
                    # Store the frame's time and settings for the report (only independent frames are kept).
                    frames.append((when, found))
                    # Report progress only every 20000 frames, so the app is not flooded with status lines.
                    if len(frames) % 20000 == 0:
                        # Tell the app how far into the file the Dolby frames have been read.
                        report_progress(when)
                # A dependent frame (type 1 or on another substream): it extends the core frame rather than starting new audio.
                else:
                    # Count the extension frame; it is reported but not analysed.
                    extensions += 1
                # Advance by the frame's length so the next loop reads the following frame header.
                position += length
            # Add the bytes parsed to the consumed total.
            consumed += position
            # Drop the bytes that were parsed.
            buffer = buffer[position:]
            # An empty block means the end of the stream.
            if not block:
                # Stop reading: the pipe has been fully read.
                break
        # Wait for ffmpeg and raise if it failed.
        finish(process, errors)
    # Return all independent frames with their times, and how many extension frames were seen.
    return frames, extensions


# Stage 'scan': read the whole packet table (nothing decoded) and build the report text. movie is the ffprobe JSON;
# report_progress(seconds) updates the progress; status(label) switches the label. Returns the whole report as one
# string.
def scan(path, movie, report_progress, status=None):
    # Read every packet of every stream.
    packets = read_packets(path, report_progress)
    # File size from ffprobe's format, or from the disk when it is missing.
    total = int(movie['format'].get('size') or os.path.getsize(path))
    # Report heading lines.
    lines = ['WHOLE-FILE SCAN (every packet read; nothing decoded)',
             'Bit rates are measured over stretches of 1 second and of 10 seconds.', '']
    # Counts tracks of each kind so numbers start from 1.
    numbers = Counter()
    # Look at each stream.
    for stream in movie['streams']:
        # video, audio or subtitle.
        kind = stream['codec_type']
        # Skip data streams and attached pictures (cover art).
        if kind not in {'video', 'audio', 'subtitle'} or stream.get('disposition', {}).get('attached_pic'):
            # Not a track this stage measures (for example data or attachment streams) or cover art: leave it out of the report.
            continue
        # Number the track within its kind (video track 1, audio track 1, ...).
        numbers[kind] += 1
        # Look up this stream's packet table (None when it had no packets).
        entries = packets.get(stream['index'])
        # Direct the facts to this stream.
        RECORD.target, RECORD.group = stream['index'], 'Measured across the whole file'
        # Add the heading line that names the track, its codec, language and title.
        lines.append(title(stream, numbers[kind]))
        # No packets were read for this stream.
        if not entries:
            # Say so and go on to the next stream.
            lines.extend(('  No packets.', ''))
            # Nothing more to measure for a stream without packets.
            continue
        # Bit rates are not measured for subtitles.
        if kind != 'subtitle':
            # Re-readable list of timed packets.
            timed = timed_packets(entries)
            # Only report when at least one packet has a time.
            if next(iter(timed), None) is not None:
                # Average, minimum and maximum bit rate lines for this track.
                lines.extend(bit_rate_lines(timed))
        # Size, start and end, packet counts, frame rate, key frames and timing lines for this track.
        lines.extend(structure_lines(stream, entries, total))
        # Dolby Digital and Digital Plus get the frame header scan.
        if stream.get('codec_name') in {'ac3', 'eac3'}:
            # Text shown in the app while the Dolby frame headers are read (this can take a while on long files).
            label = f'Reading Dolby settings, audio track {numbers[kind]}…'
            # Use the status callback when given (it announces the label and returns a progress function); otherwise
            # keep the plain progress function.
            update = status(label) if status else report_progress
            # Copy the stream with ffmpeg and read every Dolby frame header.
            frames, extensions = read_dolby_track(path, stream, entries, update)
            # Add dialogue level, compression, format and format-change lines.
            lines.extend(dolby_report(frames, extensions, stream.get('channels')))
            # dolby_report moved the facts under a Dolby heading; put the heading back for the next stream.
            RECORD.group = 'Measured across the whole file'
        # Blank line between streams in the report.
        lines.append('')
    # Total bytes in all packets.
    used = sum(sum(entries.sizes) for entries in packets.values())
    # Facts that follow belong to the whole file.
    RECORD.target, RECORD.group = 'file', 'Measured across the whole file'
    # Copy of the stream lengths recorded earlier.
    spans = list(RECORD.spans)
    # Container overhead: the file size minus packet bytes (never below zero).
    lines.append(f'Container overhead and other data: {max(total - used, 0):,} bytes '
                 f'({max(total - used, 0) * 100 / max(total, 1):.2f}% of the file)')
    # Record the same figure as a fact.
    RECORD.add('scan.overhead', 'Container overhead and other data',
               f'{max(total - used, 0):,} bytes ({max(total - used, 0) * 100 / max(total, 1):.2f}% of the file)',
               max(total - used, 0), f'{max(total - used, 0):,} bytes')
    # Measured duration is the longest stream length.
    if spans:
        # Record the measured duration as a fact, with the exact seconds as text.
        RECORD.add('scan.duration', 'Measured duration', clock(max(spans)), max(spans), f'{max(spans):.3f} s')
    # Join all lines with line breaks into the single text the app shows.
    return '\n'.join(lines)


# Run a tool to the end, ignoring its output, and return its error text (where FFmpeg prints its measurements). Raises
# RuntimeError if it fails. With report_progress, the command must have '-progress pipe:1' (FFmpeg then writes lines
# such as out_time_us=12000000 to standard output) and report_progress is given the seconds done.
def run_tool(command, report_progress=None):
    # Temporary file for error text.
    with tempfile.TemporaryFile() as errors:
        # Start the tool, throwing away standard output.
        process = start(command, stdout=subprocess.PIPE if report_progress else subprocess.DEVNULL, stderr=errors)
        # Read the progress lines until the tool closes its output.
        if report_progress:
            for line in process.stdout:
                name, _, value = line.partition(b'=')
                # out_time_us is 'N/A' until the first sound or picture has come out.
                if name == b'out_time_us' and value.strip().isdigit():
                    report_progress(int(value) / 1_000_000)
            process.stdout.close()
        # Wait and raise on failure.
        finish(process, errors)
        # Go back to the start of the error file so it can be read from the beginning.
        errors.seek(0)
        # Return everything the tool wrote to its error output.
        return errors.read().decode(errors='replace')


# Stage 'loudness': decode each audio stream and measure loudness (EBU R 128 style), loudness range, true peak and
# silences. failures collects errors. Returns the report text.
def loudness(path, movie, failures, status=None):
    # FFmpeg counts from the file's start; the other figures use the file's own times, so keep the start offset.
    # FFmpeg counts from the file's start. The other figures use the file's own times.
    # Start time of the file (ffprobe 'start_time'), 0 when absent.
    begins = float(movie['format'].get('start_time') or 0)
    # Report heading and a blank line; the heading says Dolby range compression is switched off, which is why numbers can differ from a player's.
    lines = ['LOUDNESS AND PEAKS (audio decoded without Dolby range compression)', '']
    # Counts audio tracks so each gets a track number.
    number = 0
    # Look at every stream in the file.
    for stream in movie['streams']:
        # Only audio streams have loudness.
        if stream['codec_type'] != 'audio':
            # Skip video, subtitle and other streams; only audio is measured.
            continue
        # Number this audio track starting from 1.
        number += 1
        # Direct facts to this stream.
        RECORD.target, RECORD.group = stream['index'], 'Loudness and peaks'
        # Add the heading line that names the track.
        lines.append(title(stream, number))
        # The progress callback for this track. FFmpeg's progress counts from 0, the callback expects file time.
        update = status(f'Measuring loudness, audio track {number}…') if status else None
        extra = ('-progress', 'pipe:1') if update else ()
        report = (lambda seconds: update(seconds + begins),) if update else ()
        # For Dolby streams, '-drc_scale 0' turns off Dolby dynamic range compression in the decoder, so loudness is
        # measured at the full original range.
        decoder = ('-drc_scale', '0') if stream.get('codec_name') in {'ac3', 'eac3'} else ()
        # Run ffmpeg; a failure is caught below.
        try:
            # -af applies the audio filters: ebur128 measures loudness (peak=true adds true peak, framelog=quiet hides
            # per-frame lines) and silencedetect marks silences below -60 dB lasting 2 seconds or more
            # (https://ffmpeg.org/ffmpeg-filters.html). '-f null -' decodes and discards.
            text = run_tool((find('ffmpeg'), '-v', 'info', '-hide_banner', '-nostats', '-nostdin', *extra, *decoder,
                             '-i', path, '-map', f'0:{stream["index"]}', '-af',
                             'ebur128=peak=true:framelog=quiet,silencedetect=n=-60dB:d=2', '-f', 'null', '-'), *report)
        # ffmpeg exited with an error, for example because the audio could not be decoded.
        except RuntimeError as error:
            # Remember it so the final status shows an incomplete report.
            failures.append(error)
            # Show the problem in the report and carry on with the next audio stream.
            lines.extend((f'  Could not be measured: {error}', ''))
            # Nothing to report for this stream; go on to the next audio stream.
            continue
        # The ebur128 filter prints a 'Summary:' block at the end; take the text from there.
        summary = text[text.rfind('Summary:'):]

        # Nested helper: first captured group of a regular expression in the summary, or None.
        def value(pattern):
            # re.search returns the first match or None; group 1 is the figure in brackets.
            found = re.search(pattern, summary)
            # Return the captured text, or None when the pattern was not found.
            return found[1] if found else None

        # Integrated loudness (LUFS), loudness range (LU) and true peak (dBFS) from the summary text.
        integrated, spread_value, peak = (value(r'\bI:\s+(-?[\d.]+|-?inf) LUFS'), value(r'LRA:\s+(-?[\d.]+) LU'),
                                          value(r'Peak:\s+(-?[\d.]+|-?inf) dBFS'))
        # Only when loudness was measured.
        if integrated:
            # Loudness line; 'inf' values have no number.
            lines.append(report_line('Integrated loudness', f'{integrated} LUFS', 'loudness.integrated',
                              None if integrated.endswith('inf') else float(integrated)))
            # Loudness range (LRA) in LU, the spread between quiet and loud passages; shown as 'not measured' when absent.
            lines.append(report_line('Loudness range', f'{spread_value} LU' if spread_value is not None else 'not measured',
                                     'loudness.range', float(spread_value) if spread_value is not None else None))
        # Only when a peak was measured.
        if peak:
            # A peak at or above 0 dBFS means full scale and possible clipping (minus infinity is below 0, so it gives no warning).
            warning = '  (reaches full scale: possible clipping)' if float(peak) >= 0 else ''
            # True peak line with the warning as note.
            lines.append(report_line('True peak', f'{peak} dBFS', 'loudness.true_peak', None if peak.endswith('inf') else float(peak),
                              note=warning))
        # Silences: end time and duration from silencedetect lines; start = end minus duration.
        silences = [(float(end) - float(length), float(length)) for end, length in
                    re.findall(r'silence_end: (-?[\d.]+) \| silence_duration: ([\d.]+)', text)]
        # At least one silence of 2 seconds or more was found.
        if silences:
            # The silence with the greatest duration (item [1]).
            longest = max(silences, key=lambda item: item[1])
            # Count, longest and where it starts in file time.
            lines.append(report_line('Silences of 2 s or more', f'{len(silences)}, longest {longest[1]:.1f} s '
                              f'at {clock(begins + max(longest[0], 0))}', 'loudness.silences', len(silences)))
        # No silence reached the 2 second limit.
        else:
            # Report 'none' and record zero as the count.
            lines.append(report_line('Silences of 2 s or more', 'none', 'loudness.silences', 0))
        # Blank line between streams.
        lines.append('')
    # The loop never found an audio stream.
    if not number:
        # Tell the reader the file has no audio instead of leaving the report empty.
        lines.append('The file has no audio.')
    # Join all lines into the report text.
    return '\n'.join(lines)


# SMPTE ST 2084 (PQ): turn a signal level from 0 to 1 into brightness in candelas per square metre (nits). Used for
# the brightest-point estimate.
# SMPTE ST 2084 (PQ): turn a signal level from 0 to 1 into brightness in candelas per square metre.
def pq_brightness(level):
    # The constants defined by ST 2084.
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
    # Raise the clamped level to 1/m2.
    power = max(level, 0) ** (1 / m2)
    # Apply the PQ curve and scale to the 10000 nit maximum.
    return 10000 * (max(power - c1, 0) / (c2 - c3 * power)) ** (1 / m1)


# Decode one video stream in software and count its pictures. Returns (picture types, scan types, ffprobe's exit
# status, decoder messages).
def software_frames(path, stream, report_progress):
    # ffprobe -show_frames decodes every frame; -threads 0 uses all processor cores; the entries are picture type,
    # interlacing flags and a timestamp (https://ffmpeg.org/ffprobe.html).
    # 'repeat+' prints every message on its own line. Without it, identical messages that happen to arrive together are
    # folded into 'Last message repeated N times', and whether they arrive together depends on thread timing, so the
    # count differed between runs (https://ffmpeg.org/ffprobe.html#Generic-options, -loglevel).
    command = (find('ffprobe'), '-v', 'repeat+error', '-threads', '0', '-select_streams', str(stream['index']),
               '-show_frames', '-show_entries',
               'frame=pict_type,interlaced_frame,top_field_first,best_effort_timestamp_time',
               '-of', 'compact=p=0', path)
    # Counters for picture types and scan types.
    types, scans = Counter(), Counter()
    # Temporary file for decoding messages.
    with tempfile.TemporaryFile() as errors:
        # Start ffprobe with its output as a pipe.
        process = start(command, stdout=subprocess.PIPE, stderr=errors, text=True)
        # Read each frame line; enumerate numbers them from 1.
        for count, line in enumerate(process.stdout, 1):
            # Split a 'name=value|...' line into fields.
            fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
            # Skip lines that do not describe a frame (for example blank lines).
            if 'pict_type' not in fields:
                # Skip.
                continue
            # Count this picture type (I = key picture, P = predicted, B = bidirectionally predicted).
            types[fields['pict_type']] += 1
            # Progressive when interlaced_frame is 0, else interlaced with the field order.
            scans['progressive' if fields.get('interlaced_frame') == '0' else
                  'interlaced, top field first' if fields.get('top_field_first') == '1' else
                  'interlaced, bottom field first'] += 1
            # Every 200 frames report progress, when a timestamp exists.
            if count % 200 == 0 and fields.get('best_effort_timestamp_time', 'N/A') != 'N/A':
                # Tell the app how far into the file the decode has reached.
                report_progress(float(fields['best_effort_timestamp_time']))
        # Wait for ffprobe to end and keep its exit status (not raised here: a decoding failure is reported as
        # 'stopped early' instead).
        status = process.wait()
        # Forget the finished process so stop() does not try to end it.
        children.remove(process)
        # Go back to the start of the error file so all decoder messages can be read.
        errors.seek(0)
        # Keep the non-blank lines of decoder messages; these are warnings about damaged data.
        problems = [line for line in errors.read().decode(errors='replace').splitlines() if line.strip()]
    return types, scans, status, problems


# The line FFmpeg's showinfo filter prints for each picture: its time, where it is held, whether it is interlaced
# (P no, T top field first, B bottom field first) and its picture type.
SHOWN_FRAME = re.compile(r' n: *\d+ .*?pts_time:(\S+) .*?fmt:(\S+) .*? i:([PTB]) .*?type:(\S)')


# The video formats, by FFprobe's name, whose picture check may use the Mac's video decoder.
HARDWARE_CODECS = {'hevc'}


# True for a line of FFmpeg's log that means the hardware result must not be used: any error, or a warning from the
# video decoder or about the hardware. Warnings from elsewhere (for example about a subtitle track's header) are not
# decoding failures, and the software check does not report warnings either.
def hardware_trouble(line, codec):
    if re.search(r'\[(error|fatal|panic)\]', line):
        return True
    return '[warning]' in line and bool(re.search(
        rf'\[(dec:|vist#|{re.escape(codec)} @)|hwaccel|hardware|videotoolbox|\bvt\b', line, re.IGNORECASE))


# Count the video packets of one stream without decoding: how many pictures a full decode should give.
def start_packet_count(path, stream):
    return start((find('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']), '-count_packets',
                  '-show_entries', 'stream=nb_read_packets', '-of', 'csv=p=0', path),
                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


# Decode one video stream with the Mac's video decoder. Returns the same as software_frames, or None when the result
# cannot be trusted: FFmpeg failed or reported trouble, a picture did not come from the hardware, or the number of
# pictures differs from the number of video packets. The caller then repeats the whole check in software, so nothing
# is ever reported from a doubtful hardware run.
def hardware_frames(path, stream, report_progress, begins=0.0):
    # sidedata=mode=delete drops each picture's extra data, which showinfo would otherwise print at great length.
    # -map_metadata -1 stops a warning about tags that cannot be copied to the (discarded) output.
    command = (find('ffmpeg'), '-v', 'repeat+level+info', '-hide_banner', '-nostats', '-nostdin',
               '-hwaccel', 'videotoolbox', '-hwaccel_output_format', 'videotoolbox_vld', '-noautorotate', '-i', path,
               '-map', f'0:{stream["index"]}', '-vf', 'sidedata=mode=delete,showinfo=checksum=0',
               '-fps_mode', 'passthrough', '-map_metadata', '-1', '-f', 'null', '-')
    counter = process = None
    try:
        counter = start_packet_count(path, stream)
        process = start(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace')
        types, scans, total = Counter(), Counter(), 0
        codec = stream.get('codec_name', '')
        for line in process.stderr:
            if hardware_trouble(line, codec):
                return None
            if not line.startswith('[Parsed_showinfo'):
                continue
            found = SHOWN_FRAME.search(line)
            if not found:
                continue
            when, held, field, kind = found.groups()
            # FFmpeg quietly decodes in software where the hardware cannot; stop at once rather than do that twice.
            if held != 'videotoolbox_vld':
                return None
            types[kind] += 1
            scans['progressive' if field == 'P' else
                  'interlaced, top field first' if field == 'T' else 'interlaced, bottom field first'] += 1
            total += 1
            if total % 100 == 0 and when != 'NOPTS':
                report_progress(float(when) + begins)
        if process.wait():
            return None
        counted = counter.communicate()[0].split()
        if counter.returncode or not total or not counted or counted[0].rstrip(',') != str(total):
            return None
        return types, scans, 0, []
    finally:
        # End a tool that is still running when the hardware run was given up, and forget both.
        for tool in (process, counter):
            if tool:
                discard(tool)
                for pipe in (tool.stdout, tool.stderr):
                    if pipe:
                        pipe.close()


# Stage 'picture': decode every video stream to count picture types, scan type and decoding problems, and estimate the
# brightest point of PQ video. Returns the report text.
def picture(path, movie, report_progress, status=None):
    # Report heading and a blank line.
    lines = ['PICTURE CHECK (video decoded)', '']
    # Counts video tracks so each gets a track number.
    number = 0
    # Look at every stream in the file.
    for stream in movie['streams']:
        # Skip other types and cover art.
        if stream['codec_type'] != 'video' or stream.get('disposition', {}).get('attached_pic'):
            # Not a real video track (audio, subtitle, cover art): leave it out.
            continue
        # Number this video track starting from 1.
        number += 1
        # Direct facts to this stream.
        RECORD.target, RECORD.group = stream['index'], 'Picture check'
        # Add the heading line that names the track.
        lines.append(title(stream, number))
        # HEVC goes to the Mac's video decoder first; on any doubt, the whole check again in software. Every other
        # format is checked in software only: damaged ProRes and AV1 get through the hardware without a message while
        # software reports the damage, and 1080p H.264 is several times slower in hardware on the Mac this was
        # measured on.
        update = status(f'Checking the picture, video track {number}…') if status else report_progress
        tried = stream.get('codec_name') in HARDWARE_CODECS
        found = hardware_frames(path, stream, update, float(movie.get('format', {}).get('start_time') or 0)) \
            if tried else None
        if found is None:
            # Only a hardware run that was given up makes this a repeat.
            if status and tried:
                update = status(f'Checking the picture again in software, video track {number}…', again=True)
            found = software_frames(path, stream, update)
        types, scans, exit_status, problems = found
        # Total number of decoded frames, summed over all picture types.
        total = sum(types.values())
        # Total frames decoded, recorded as a fact.
        lines.append(report_line('Frames decoded', f'{total:,}', 'picture.frames', total))
        # One line per picture type.
        for name, count in sorted(types.items()):
            # Count of this picture type and its share of all frames.
            lines.append(report_line(f'{name} frames', f'{count:,} ({count * 100 / max(total, 1):.1f}%)', f'picture.frames_{name}', count))
        # One line per scan type, most common first.
        for name, count in scans.most_common():
            # Share of pictures marked with this scan type.
            lines.append(report_line(f'Pictures marked {name}', f'{count * 100 / max(total, 1):.1f}%', 'picture.scan_' + name.split(',')[0],
                              count * 100 / max(total, 1)))
        # Decoder stopped early with an error.
        if exit_status:
            # ffprobe exited with an error, so decoding stopped before the end of the video; say the file may be damaged.
            lines.append(report_line('Decoding stopped early', 'the file may be damaged', 'picture.stopped_early', 1))
        # How many warning or error lines the decoder printed ('none' when zero).
        lines.append(report_line('Software decoding messages', f'{len(problems) or "none"}', 'picture.messages', len(problems)))
        # Show up to five messages, each cut to 160 characters, indented under the count.
        lines.extend(f'    {line[:160]}' for line in problems[:5])
        # SMPTE ST 2084 (smpte2084) is the PQ transfer function used by HDR10 and Dolby Vision, so only those videos get a brightness estimate.
        if stream.get('color_transfer') == 'smpte2084':
            # Decode again with signalstats to get the highest luma value per frame.
            light = status(f'Checking the picture, brightness of video track {number}…') if status else None
            extra = ('-progress', 'pipe:1') if light else ()
            begins = float(movie.get('format', {}).get('start_time') or 0)
            report = (lambda seconds: light(seconds + begins),) if light else ()
            text = run_tool((find('ffmpeg'), '-v', 'info', '-hide_banner', '-nostats', '-nostdin', *extra, '-i', path,
                             '-map', f'0:{stream["index"]}', '-vf',
                             'format=yuv420p10le,signalstats,metadata=print:key=lavfi.signalstats.YMAX',
                             '-f', 'null', '-'), *report)
            # The highest luma value (YMAX) of every frame, from the signalstats lines in FFmpeg's output.
            peaks = [float(value) for value in re.findall(r'signalstats\.YMAX=([\d.]+)', text)]
            # Only when at least one frame reported a value.
            if peaks:
                # Limited range (16-235 style) unless the stream is marked full range (pc).
                limited = stream.get('color_range') != 'pc'
                # Convert the highest code to a 0 to 1 level: limited 10-bit video uses 64 to 940 (876 steps), full
                # range 0 to 1023.
                level = (max(peaks) - 64) / 876 if limited else max(peaks) / 1023
                # Brightness estimate in nits; the text states it is not MaxCLL.
                lines.append(report_line('Brightest point (estimate)', f'{pq_brightness(min(level, 1)):,.0f} cd/m², from '
                                  'brightness only. This is not the official MaxCLL figure.', 'picture.brightest',
                                  pq_brightness(min(level, 1))))
        # Blank line between streams in the report.
        lines.append('')
    # The loop never found a video stream.
    if not number:
        # Tell the reader the file has no video instead of leaving the report empty.
        lines.append('The file has no video.')
    # Join all lines into the report text.
    return '\n'.join(lines)


# How far one stage has got, printed as MEEDYA_ANALYSIS_STATE=<json> lines for the app:
#   stage     'scan', 'loudness' or 'picture'
#   state     'waiting', 'running', 'done' or 'failed'
#   label     what is being done, in words
#   fraction  how far the present pass is, 0 to 1, or null when it cannot be told
#   pass, passes  which reading of the file this is and how many the stage expects; only during the last one can the
#             time left be estimated, because the speed of a later pass is not known
#   run       goes up whenever a pass starts (also when the picture check starts again in software), so that speeds
#             measured before are not carried over
class StageState:
    def __init__(self, name, label, passes, duration, begins, say):
        self.duration, self.begins, self.say = duration, begins, say
        self.facts = {'stage': name, 'state': 'waiting', 'label': label, 'fraction': None, 'pass': 0,
                      'passes': max(passes, 1), 'run': 0}
        self.told = 0.0

    def tell(self, **changes):
        self.facts.update(changes)
        self.told = time.monotonic()
        self.say('MEEDYA_ANALYSIS_STATE=' + json.dumps(self.facts))

    # A repeat keeps the pass number but gets a new run number.
    def begin(self, label, again=False):
        """Start the next pass (or the same one again) and return the function that is told its position."""
        number = self.facts['pass'] + (0 if again and self.facts['pass'] else 1)
        self.tell(state='running', label=label, fraction=None, run=self.facts['run'] + 1, **{'pass': number})

        def update(seconds):
            # At most two lines a second.
            if self.duration and time.monotonic() - self.told >= 0.5:
                self.tell(fraction=round(min(max((seconds - self.begins) / self.duration, 0), 1), 4))

        return update


# Run the chosen stages at the same time and send results to emit (printed by default), in the order scan, loudness,
# picture. Returns True when no stage failed.
def analyse(path, stages, emit=print):
    # Read stream and container information.
    movie = probe(path)
    # Duration for progress percentages.
    duration = float(movie['format'].get('duration') or 0)
    # Start offset and the list of failures.
    begins, failures = float(movie['format'].get('start_time') or 0), []
    streams = movie.get('streams', [])
    videos = [stream for stream in streams if stream.get('codec_type') == 'video'
              and not stream.get('disposition', {}).get('attached_pic')]
    audios = [stream for stream in streams if stream.get('codec_type') == 'audio']
    # One line at a time, whichever thread is speaking, and nothing once Stop has been pressed.
    lock = threading.RLock()

    # Prints lines together, so two stages cannot mix their output.
    def say(*lines):
        with lock:
            if not stopping.is_set():
                for line in lines:
                    emit(line)

    scanning = 'Scanning the whole file…'
    # Each stage: its label, how many passes it makes over the file, and the function that runs it.
    work = {
        'scan': (scanning, 1 + sum(stream.get('codec_name') in {'ac3', 'eac3'} for stream in audios),
                 lambda state: scan(path, movie, state.begin(scanning), state.begin)),
        'loudness': ('Measuring loudness…', len(audios),
                     lambda state: loudness(path, movie, failures, state.begin)),
        'picture': ('Checking the picture…',
                    len(videos) + sum(stream.get('color_transfer') == 'smpte2084' for stream in videos),
                    lambda state: picture(path, movie, None, state.begin))}
    results, crashes, running = {}, [], []

    # The work of one stage's thread.
    def run_stage(name, label, job, state):
        try:
            state.tell(state='running')
            failed_before = len(failures)
            failed = False
            # Run the job, catching expected errors so one stage failing does not stop the others.
            try:
                # Run the stage; it returns the report as text.
                text = job(state)
                # The loudness stage notes a track it could not measure and carries on.
                failed = name == 'loudness' and len(failures) > failed_before
            # Errors from files, tools, parsing, lookups, arithmetic and memory.
            except (OSError, RuntimeError, ValueError, LookupError, ArithmeticError, MemoryError) as error:
                # Keep the error so analyse() returns False and main exits with status 3.
                failures.append(error)
                failed = True
                # Report text names the failure.
                text = f'{label.rstrip("…")} failed: {error}'
            # Send the report text as a JSON string.
            lines = ['MEEDYA_ANALYSIS=' + json.dumps(text)]
            # The same figures as the text, as facts the Properties view puts in each track (#349, package P3).
            # These are this thread's own facts.
            document = RECORD.document(name)
            # Send facts only when some exist.
            if document['sections']:
                # allow_nan=False makes json.dumps raise on NaN rather than write invalid JSON.
                lines.append('MEEDYA_ANALYSIS_FACTS=' + json.dumps(document, allow_nan=False))
            results[name] = lines
            state.tell(state='failed' if failed else 'done', fraction=None)
        # Stop was pressed.
        except SystemExit:
            pass
        # Anything unexpected is raised again on the main thread, as it would have been without threads.
        except BaseException as error:
            crashes.append(error)

    # Tests call this function more than once in one program.
    stopping.clear()
    for name, (label, passes, job) in work.items():
        if name in stages:
            state = StageState(name, label, passes, duration, begins, say)
            # Name every stage at once, so the app can list them.
            state.tell()
            # Daemon threads do not hold the program open after Stop.
            running.append((name, threading.Thread(target=run_stage, args=(name, label, job, state), daemon=True)))
    for _, thread in running:
        thread.start()
    # Print the reports in the fixed order, each as soon as it and those before it are ready. The wait is in short
    # steps so that the Stop signal is handled promptly.
    for name, thread in running:
        while thread.is_alive():
            thread.join(0.1)
        if crashes:
            end_tools()
            raise crashes[0]
        say(*results.get(name, ()))
    # True means no stage failed.
    return not failures


# Entry point. arguments[0] is the file path and arguments[1] a comma-separated list of stages. Raises
# SystemExit(INCOMPLETE) when part could not be measured.
def main(arguments):
    # Let SIGTERM stop the tools.
    signal.signal(signal.SIGTERM, stop)
    # The app is the only caller, but a person running it by hand gets a usage line, not an IndexError.
    if len(arguments) < 2:
        # Say how to run it and stop with 2 (the usual code for wrong arguments), apart from INCOMPLETE (3).
        sys.stderr.write('Usage: media_analysis.py FILE STAGE[,STAGE...]\n')
        raise SystemExit(2)
    # An unknown stage name is silently ignored (the app only sends the names it knows).
    # Read the path and the stages.
    path, stages = arguments[0], set(arguments[1].split(','))
    # Flush output after each line so the app sees progress at once.
    sys.stdout.reconfigure(line_buffering=True)
    # Start the parent watcher thread (daemon=True means it does not keep the program alive).
    threading.Thread(target=stop_when_orphaned, args=(os.getppid(),), daemon=True).start()
    # Run the analysis; a False result means some part failed.
    if not analyse(os.path.abspath(path), stages):
        # Exit with INCOMPLETE (3) so the app knows the report is partial.
        raise SystemExit(INCOMPLETE)


# Run main only when started as a program, not when imported by tests.
if __name__ == '__main__':
    # Pass the command line arguments, leaving out the script name.
    main(sys.argv[1:])
