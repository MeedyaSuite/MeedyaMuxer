# Check what players show where a joined MP4 or MOV file hides lead-in pictures.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Where it fits: after a join of H.264 or HEVC clips has been written with hidden lead-in pictures (or with
# re-compressed runs) in an MP4 or MOV file, the worker calls these checks (#65, D-038, D-047) to prove that players
# will show what was planned at every section start. check_seams, check_runs and check_apple_runs raise CheckFailed
# with a plain message when they do not; the worker then falls back to a safer start method (see exact_starts.py).
# Two decoders are used: FFmpeg, for the new file itself, and Apple's, through the bundled AppleDecodeCheck program,
# because Apple's reader is the one that has stalled on some of these joins.

"""Checks 5 and 6 of docs/plans/exact-starts.md (4.5.4 and 4.12) for a file with hidden lead-in pictures.

Each compares the pictures at the start of sections in the new file with the same pictures somewhere else, decoded
the same way. FFmpeg's are compared with the parts the join was made from. Apple's decoder cannot read those, which
are Matroska files, so it compares with the exported file the new one was written from, which still shows every
picture and holds the same packets. Only the pictures around each start are decoded, not the whole file.

plan is what mp4_edits.write_join_edits returned: 'sections' gives each section's old start, new start, length and
hidden time, and 'pictures' the times of its shown pictures from its first, all in seconds.
"""
# Fraction: exact times (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction
# os.getenv reads the override for the Apple helper's path (https://docs.python.org/3/library/os.html).
import os
# Path builds and tests file paths (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# subprocess runs FFmpeg, ffprobe and the Apple helper (https://docs.python.org/3/library/subprocess.html).
import subprocess

# Shares the APPLE_PICTURES constant with the decision code.
import exact_starts

# Pictures compared each side of a start with FFmpeg.
# Number of pictures compared at a seam (the join between sections).
SEAM_PICTURES = 3
# How long before the wanted pictures FFmpeg seeks, in seconds.
# FFmpeg is told to seek this early, then decode forward, as playback does; seeking right to the start can land in the wrong group of pictures.
SEEK_EARLY = 1
# Pictures compared from each hidden start with Apple's decoder.
# Same value as the decision code uses.
APPLE_PICTURES = exact_starts.APPLE_PICTURES
# How long one run of Apple's decoder may take. A run that has stalled has not finished by then (E17 h).
# Seconds. E17 h is the recorded case of Apple's reader stalling on such joins.
APPLE_LIMIT = 60
# A long re-compressed run takes Apple's decoder longer, so each of its pictures adds to the limit (#170 point 6).
# Seconds added per picture beyond APPLE_PICTURES.
APPLE_PER_PICTURE = 0.25
# The most Apple's decoder is ever given, however many pictures (#195, item 1). Past it the check counts as "could not finish".
# Seconds.
APPLE_CEILING = 600
# How far a picture may be from its planned time.
# Seconds: the allowed difference between a picture's time and its planned time (2 ms).
NEAR = 0.002


# Raised by every check below when what a player would show differs from the plan, or when a check cannot be run; the message is meant for the person. Subclassing ValueError lets callers catch it as one kind of failure.
class CheckFailed(ValueError):
    """What players would show at a start is not what was planned. The message says what was found."""


# Runs a command and returns the finished process (its returncode, stdout and stderr as text). command is a list or tuple whose items are turned into text by map(str, ...), so numbers and paths can be mixed in. limit is the time allowed in seconds; subprocess.run raises TimeoutExpired when it is exceeded. No shell is used, so file names need no quoting.
def _run(command, limit=None):
    # Run the command and wait; capture_output keeps stdout and stderr as text (text=True); a timeout raises subprocess.TimeoutExpired, which callers handle.
    return subprocess.run(list(map(str, command)), capture_output=True, text=True, timeout=limit)


# Decodes pictures with FFmpeg and returns the MD5 hash text of each picture whose time is from `first` to `last` (seconds). The command: -noautorotate keeps the picture as stored; -seek_timestamp 1 and -ss seek by timestamp; -copyts keeps the file's own times; -map 0:V:0 selects the first real video stream (capital V skips cover pictures); -to stops after `last`; -fps_mode passthrough drops or repeats nothing; -f framemd5 prints one hash line per picture (see https://ffmpeg.org/ffmpeg.html and https://ffmpeg.org/ffmpeg-formats.html). Raises CheckFailed when FFmpeg fails or its times cannot be read.
def decoded(ffmpeg, path, seek, first, last):
    """The hashes of the pictures FFmpeg decodes from the time first to the time last, having sought to seek."""
    # Run FFmpeg with errors only and no keyboard reading.
    result = _run((ffmpeg, '-v', 'error', '-nostdin', '-noautorotate', '-seek_timestamp', '1', '-ss',
                   f'{float(seek):.6f}', '-copyts', '-i', path, '-map', '0:V:0', '-to', f'{float(last) + NEAR:.6f}',
                   '-fps_mode', 'passthrough', '-enc_time_base', 'demux', '-f', 'framemd5', '-'))
    # A non-zero exit means FFmpeg could not decode.
    if result.returncode:
        # Report the failure as a CheckFailed carrying the time of the first picture, so the person sees which section failed.
        raise CheckFailed(f'FFmpeg could not decode the pictures at {float(first):.3f} s')
    # base: the time base (seconds per tick) of the stream, from the '#tb 0:' header line; found: the hashes collected.
    base, found = None, []
    # framemd5 prints comment lines starting with # (header) and then one comma-separated line per picture.
    for line in result.stdout.splitlines():
        # The header line giving the time base, such as '#tb 0: 1/24'.
        if line.startswith('#tb 0:'):
            # Text after the first colon, as an exact fraction.
            base = Fraction(line.split(':', 1)[1].strip())
        # A picture line.
        elif line and not line.startswith('#'):
            # Fields: stream, dts, pts, duration, size, hash; the picture's time is field 2 (pts) and the hash is the last.
            fields = [field.strip() for field in line.split(',')]
            # A picture line before any time base: the times cannot be worked out.
            if base is None:
                # Refuse rather than guess the times.
                raise CheckFailed('The times FFmpeg gives the pictures could not be read')
            # Keep the picture if its time (pts x time base) is within the wanted range, give or take NEAR.
            if float(first) - NEAR <= int(fields[2]) * base <= float(last) + NEAR:
                # The hash is the last field.
                found.append(fields[-1])
    # The hashes in display order of the file's own times.
    return found


# See the docstring. after: the new file's path; plan: see the module docstring. Raises CheckFailed on any difference.
def check_seams(ffmpeg, parts, after, plan):
    """Check 6: around every section start, FFmpeg shows the last pictures of the section before and then the
    chosen picture and the ones after it, in order.

    parts gives, for each section in order, (the file it was joined from, the times in that file of the pictures a
    viewer should see). The expected pictures are decoded from those files, not from the export: where a section
    opens on a keyframe whose group is open, FFmpeg shows that keyframe out of its place in a file that hides nothing
    (#72).

    In the new file FFmpeg seeks to well before the hidden pictures of a section and decodes on into it, as playback
    does. A seek to the last moment before such a start can land in the hidden pictures' own group instead.
    """
    # The section table and the planned picture times of each section.
    sections, pictures = plan['sections'], plan['pictures']
    # Each part must offer exactly as many pictures as the plan says the section shows.
    if [len(times) for _, times in parts] != [len(times) for times in pictures]:
        # A different picture count means the join dropped or added pictures.
        raise CheckFailed('The sections do not hold the planned number of pictures')

    # Local helper: hashes of the expected pictures, decoded from the file the section was joined from.
    def expected(path, times):
        # Decode the expected pictures from the original file, starting a little early (SEEK_EARLY) so the seek lands on a keyframe.
        return decoded(ffmpeg, path, times[0] - SEEK_EARLY, times[0], times[-1])

    # For each section: its new start and hidden length (the old start and length are not needed) and the times of its shown pictures.
    for number, ((_, new, _, hidden), times) in enumerate(zip(sections, pictures)):
        # Compare only the first pictures of the section.
        times = times[:SEAM_PICTURES]
        # The expected hashes of the section's first pictures.
        wanted = expected(parts[number][0], parts[number][1][:SEAM_PICTURES])
        # How many pictures are expected in all.
        count = len(times)
        # The time in the new file of the first picture to compare.
        first = new + times[0]
        # Where to seek to (before SEEK_EARLY is taken off).
        seek = new
        # Not the first section: also compare the last pictures of the section before, so the seam itself is checked.
        if number:
            # Times of the previous section's last shown pictures.
            last = pictures[number - 1][-SEAM_PICTURES:]
            # Expected hashes: the previous section's last pictures, then this section's first.
            wanted = expected(parts[number - 1][0], parts[number - 1][1][-SEAM_PICTURES:]) + wanted
            # More pictures are now expected.
            count += len(last)
            # Start the comparison at the previous section's first of those pictures, in the new file's time.
            first = sections[number - 1][1] + last[0]
            # Seek early enough to reach the hidden lead-in pictures' own group as well.
            seek = min(first, new - hidden)
        # Decode the new file over the same span; max(..., 0) stops a negative seek.
        found = decoded(ffmpeg, after, max(seek - SEEK_EARLY, 0), first, new + times[-1])
        # The pictures and their order must match exactly.
        if len(wanted) != count or found != wanted:
            # Name the 1-based section whose pictures differ.
            raise CheckFailed(f'FFmpeg shows other pictures than planned where section {number + 1} starts')


# Where the Apple decode helper is. MEEDYA_APPLE_DECODE (an environment variable, used by tests) overrides the bundled path. Returns the path as text, or None when there is no such file.
def apple_helper():
    """The bundled program that asks Apple's decoder for pictures, or None where this copy of the app has none."""
    # The override if set and not empty, otherwise the helper inside the app bundle (the MacOS folder beside this file's own folder, as laid out by BuildApp.command).
    helper = os.getenv('MEEDYA_APPLE_DECODE') or Path(__file__).resolve().parent.parent / 'MacOS' / 'AppleDecodeCheck'
    # Only report a helper that exists.
    return str(helper) if Path(helper).is_file() else None


# The time allowed rises by APPLE_PER_PICTURE for each picture past APPLE_PICTURES and never exceeds APPLE_CEILING.
def apple_limit(count):
    """Seconds Apple's decoder is given for count pictures."""
    # Limit grows with the picture count but never above APPLE_CEILING, so a very long run cannot stall the job for ever.
    return min(APPLE_CEILING, APPLE_LIMIT + max(0, count - APPLE_PICTURES) * APPLE_PER_PICTURE)


# Runs the Apple decode helper (AppleDecodeCheck): arguments are the file, the start time and the picture count; it prints one line 'time hash' per picture. Raises CheckFailed on a stall (timeout), a non-zero exit, or output that cannot be read.
def apple_pictures(helper, path, start, count, limit=None):
    """[(time, hash)] of the first count pictures Apple's decoder gives from a time on."""
    # The time allowed: the caller's own, where it reads far more than a run around a start.
    limit = limit or apple_limit(count)
    # Always remove the reference file, even if the decoder fails.
    try:
        # Run it, with that limit.
        result = _run((helper, path, f'{float(start):.6f}', count), limit)
    # A run that stalled counts as a failure (E17 h).
    except subprocess.TimeoutExpired as error:
        # Chain the original TimeoutExpired as the cause (raise ... from error).
        raise CheckFailed(f'Apple\'s decoder did not finish within {limit:g} seconds') from error
    # The helper failed: report the last line it wrote on standard error.
    if result.returncode:
        # The last line of the error text, or a stand-in.
        reason = (result.stderr.strip().splitlines() or ['no reason given'])[-1]
        # Name the last line of the decoder's own error text.
        raise CheckFailed(f'Apple\'s decoder could not read the pictures ({reason.rstrip(".")})')
    # Parse each line into (time as a number, hash text); an unreadable line would raise ValueError here.
    return [(float(time), digest) for time, digest in (line.split() for line in result.stdout.splitlines())]


# The numbers are section indexes to check; Raises CheckFailed on any difference.
def check_apple(helper, before, after, plan, numbers):
    """Check 5: from each of the sections numbers (counted from 0), Apple's decoder shows the chosen picture and the
    ones after it, at their planned times.
    """
    # Check each wanted section.
    for number in numbers:
        # The section's start in the exported file (old) and in the new file (new).
        old, new, _, _ = plan['sections'][number]
        # Planned picture times; Apple's decoder is asked for at most APPLE_PICTURES.
        times = plan['pictures'][number][:APPLE_PICTURES]
        # What Apple's decoder shows from the exported file at the old start.
        wanted = apple_pictures(helper, before, old, len(times))
        # What it shows from the new file at the new start.
        found = apple_pictures(helper, after, new, len(times))
        # Counts and hashes must match.
        if len(wanted) != len(times) or len(found) != len(times) or [d for _, d in found] != [d for _, d in wanted]:
            # Name the section where the decoder's pictures differ.
            raise CheckFailed(f'Apple\'s decoder shows other pictures than planned where section {number + 1} starts')
        # And each picture must appear at its planned time, within NEAR.
        if any(abs(time - float(new + planned)) > NEAR for (time, _), planned in zip(found, times)):
            # Name the section whose pictures appear at the wrong times.
            raise CheckFailed(f'Apple\'s decoder shows the pictures of section {number + 1} at other times than '
                              'planned')


# Pictures compared after a re-compressed run, which are copied from the source and so must also be the same.
AFTER_RUN = 3


# Raises CheckFailed when FFmpeg shows other pictures for a re-compressed run.
def check_runs(ffmpeg, parts, after, plan, runs):
    """Check 1 of docs/plans/exact-starts.md 4.11 for each section with a re-compressed run (runs[number] is its
    description, or None): FFmpeg, in software, decodes the pictures of the run and the first ones copied after it
    from the new file, and they are the pictures of the section it was joined from, which was itself compared with
    the source (4.3.7).
    """
    # Two lists from the plan: the section list and the expected pictures of each.
    sections, pictures = plan['sections'], plan['pictures']
    # For each section; a None entry means no re-compressed run there.
    for number, run in enumerate(runs):
        # Nothing to check for this section.
        if not run:
            # Skip this section.
            continue
        # The expected times: the run's pictures plus the copied ones after it.
        times = parts[number][1][:len(run['times']) + AFTER_RUN]
        # The planned times of the same pictures in the new file.
        planned = pictures[number][:len(times)]
        # Hashes from the file the section was joined from.
        wanted = decoded(ffmpeg, parts[number][0], times[0] - SEEK_EARLY, times[0], times[-1])
        # The section's start in the new file.
        new = sections[number][1]
        # Hashes from the new file over the same pictures.
        found = decoded(ffmpeg, after, max(new - SEEK_EARLY, 0), new + planned[0], new + planned[-1])
        # They must be identical.
        if len(wanted) != len(times) or found != wanted:
            # Name the section whose re-compressed pictures differ.
            raise CheckFailed(f'FFmpeg shows other pictures than the re-compressed ones where section {number + 1} '
                              'starts')


# The display time of the first keyframe of the file's video, found with ffprobe's packet list (flags containing K mean keyframe). Raises CheckFailed when none can be read.
def _first_key_time(ffprobe, path):
    # Print one line per packet: its time and its flags, as CSV without headers.
    result = _run((ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time,flags',
                   '-of', 'csv=p=0', path), APPLE_LIMIT)
    # Look through the packet lines for the first keyframe.
    for line in result.stdout.splitlines():
        # Split at the first comma.
        time, _, flags = line.partition(',')
        # A keyframe with a usable time.
        if 'K' in flags and time not in ('', 'N/A'):
            # Exact.
            return Fraction(time)
    # No keyframe line found: the check cannot continue.
    raise CheckFailed('The pictures copied from the source for the Apple check could not be read')


# Makes a small reference file for check_apple_runs in `folder`; the caller deletes it. Raises CheckFailed if it cannot be made.
def apple_reference(ffmpeg, ffprobe, run, folder, number):
    """A small MP4 holding the source's own packets from the keyframe before the run to a second past the keyframe
    after it, which Apple's decoder reads whatever the source's container is. Returns (path, how far its times
    are from the source's)."""
    # The source file the re-compressed run came from.
    source = run['source']
    # The file's start time, which some containers set above 0.
    start = _run((ffprobe, '-v', 'error', '-show_entries', 'format=start_time', '-of', 'csv=p=0', source)).stdout.strip()
    # As an exact number, 0 when unknown.
    offset = Fraction(start) if start not in ('', 'N/A') else Fraction(0)
    # The reference file's path (the / operator joins path parts).
    path = Path(folder) / f'apple-reference-{number}.mp4'
    # Seconds to copy: from the keyframe before the run to the keyframe after it, plus one second.
    length = float(run['key'] - run['first_key']) + 1
    # Copy (-c copy, no re-encoding) the first video stream from there into an MP4 tagged hvc1, the tag Apple's players need for HEVC. NOTE: the hvc1 tag is fixed, so this reference is only right for HEVC sources; the runs here are HEVC only (see exact_starts).
    result = _run((ffmpeg, '-v', 'error', '-nostdin', '-y', '-ss', f'{float(max(run["first_key"] - offset, 0)):.6f}',
                   '-i', source, '-map', '0:V:0', '-c', 'copy', '-tag:v', 'hvc1', '-t', f'{length:.6f}', '-f', 'mp4',
                   path))
    # FFmpeg failed or wrote nothing.
    if result.returncode or not path.is_file():
        # The copy step failed; the check cannot continue.
        raise CheckFailed('The pictures of the source could not be copied for the Apple check')
    # The path, and how far the reference's own times are from the source's (the shift).
    return path, _first_key_time(ffprobe, path) - run['first_key']


# Raises CheckFailed on a difference or a stall.
def check_apple_runs(helper, ffmpeg, ffprobe, after, plan, runs, folder):
    """Check 3 of 4.11: Apple's decoder shows the pictures of each run, and the ones copied after it, as it shows
    the same pictures from the source's own packets. A stall counts as a failure (E17 h)."""
    # Check each run in turn (enumerate gives the section number).
    for number, run in enumerate(runs):
        # A None entry means no run in this section.
        if not run:
            # Skip the section.
            continue
        # Pictures to compare: the run and the first copied ones after it.
        count = len(run['times']) + AFTER_RUN
        # The source's own packets in a file Apple can read, and the time shift.
        reference, shift = apple_reference(ffmpeg, ffprobe, run, folder, number)
        try:
            # Apple's pictures from the reference.
            wanted = apple_pictures(helper, reference, run['times'][0] + shift, count)
        # Runs whether or not an error was raised.
        finally:
            # Delete the temporary file; missing_ok ignores one that is already gone.
            reference.unlink(missing_ok=True)
        # The section's start in the new file.
        new = plan['sections'][number][1]
        # Apple's pictures from the new file at the run's start.
        found = apple_pictures(helper, after, new + plan['pictures'][number][0], count)
        # Counts and hashes must match.
        if len(wanted) != count or len(found) != count or [d for _, d in found] != [d for _, d in wanted]:
            # Name the section whose pictures differ.
            raise CheckFailed(f'Apple\'s decoder shows other pictures than the source\'s where section {number + 1} '
                              'starts')
