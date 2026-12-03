# Check what players show where a joined MP4 or MOV file hides lead-in pictures.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks 5 and 6 of docs/plans/exact-starts.md (4.5.4 and 4.12) for a file with hidden lead-in pictures.

Each compares the pictures at the start of sections in the new file with the same pictures somewhere else, decoded
the same way. FFmpeg's are compared with the parts the join was made from. Apple's decoder cannot read those, which
are Matroska files, so it compares with the exported file the new one was written from, which still shows every
picture and holds the same packets. Only the pictures around each start are decoded, not the whole file.

plan is what mp4_edits.write_join_edits returned: 'sections' gives each section's old start, new start, length and
hidden time, and 'pictures' the times of its shown pictures from its first, all in seconds.
"""
from fractions import Fraction
import os
from pathlib import Path
import subprocess

import exact_starts

# Pictures compared each side of a start with FFmpeg.
SEAM_PICTURES = 3
# How long before the wanted pictures FFmpeg seeks, in seconds.
SEEK_EARLY = 1
# Pictures compared from each hidden start with Apple's decoder.
APPLE_PICTURES = exact_starts.APPLE_PICTURES
# How long one run of Apple's decoder may take. A run that has stalled has not finished by then (E17 h).
APPLE_LIMIT = 60
# A long re-compressed run takes Apple's decoder longer, so each of its pictures adds to the limit (#170 point 6).
APPLE_PER_PICTURE = 0.25
# The most Apple's decoder is ever given, however many pictures (#195, item 1). Past it the check counts as "could not finish".
APPLE_CEILING = 600
# How far a picture may be from its planned time.
NEAR = 0.002


class CheckFailed(ValueError):
    """What players would show at a start is not what was planned. The message says what was found."""


def _run(command, limit=None):
    return subprocess.run(list(map(str, command)), capture_output=True, text=True, timeout=limit)


def decoded(ffmpeg, path, seek, first, last):
    """The hashes of the pictures FFmpeg decodes from the time first to the time last, having sought to seek."""
    result = _run((ffmpeg, '-v', 'error', '-nostdin', '-noautorotate', '-seek_timestamp', '1', '-ss',
                   f'{float(seek):.6f}', '-copyts', '-i', path, '-map', '0:V:0', '-to', f'{float(last) + NEAR:.6f}',
                   '-fps_mode', 'passthrough', '-enc_time_base', 'demux', '-f', 'framemd5', '-'))
    if result.returncode:
        raise CheckFailed(f'FFmpeg could not decode the pictures at {float(first):.3f} s')
    base, found = None, []
    for line in result.stdout.splitlines():
        if line.startswith('#tb 0:'):
            base = Fraction(line.split(':', 1)[1].strip())
        elif line and not line.startswith('#'):
            fields = [field.strip() for field in line.split(',')]
            if base is None:
                raise CheckFailed('The times FFmpeg gives the pictures could not be read')
            if float(first) - NEAR <= int(fields[2]) * base <= float(last) + NEAR:
                found.append(fields[-1])
    return found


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
    sections, pictures = plan['sections'], plan['pictures']
    if [len(times) for _, times in parts] != [len(times) for times in pictures]:
        raise CheckFailed('The sections do not hold the planned number of pictures')

    def expected(path, times):
        return decoded(ffmpeg, path, times[0] - SEEK_EARLY, times[0], times[-1])

    for number, ((_, new, _, hidden), times) in enumerate(zip(sections, pictures)):
        times = times[:SEAM_PICTURES]
        wanted = expected(parts[number][0], parts[number][1][:SEAM_PICTURES])
        count = len(times)
        first = new + times[0]
        seek = new
        if number:
            last = pictures[number - 1][-SEAM_PICTURES:]
            wanted = expected(parts[number - 1][0], parts[number - 1][1][-SEAM_PICTURES:]) + wanted
            count += len(last)
            first = sections[number - 1][1] + last[0]
            seek = min(first, new - hidden)
        found = decoded(ffmpeg, after, max(seek - SEEK_EARLY, 0), first, new + times[-1])
        if len(wanted) != count or found != wanted:
            raise CheckFailed(f'FFmpeg shows other pictures than planned where section {number + 1} starts')


def apple_helper():
    """The bundled program that asks Apple's decoder for pictures, or None where this copy of the app has none."""
    helper = os.getenv('MEEDYA_APPLE_DECODE') or Path(__file__).resolve().parent.parent / 'MacOS' / 'AppleDecodeCheck'
    return str(helper) if Path(helper).is_file() else None


def apple_limit(count):
    """Seconds Apple's decoder is given for count pictures."""
    return min(APPLE_CEILING, APPLE_LIMIT + max(0, count - APPLE_PICTURES) * APPLE_PER_PICTURE)


def apple_pictures(helper, path, start, count):
    """[(time, hash)] of the first count pictures Apple's decoder gives from a time on."""
    limit = apple_limit(count)
    try:
        result = _run((helper, path, f'{float(start):.6f}', count), limit)
    except subprocess.TimeoutExpired as error:
        raise CheckFailed(f'Apple\'s decoder did not finish within {limit:g} seconds') from error
    if result.returncode:
        reason = (result.stderr.strip().splitlines() or ['no reason given'])[-1]
        raise CheckFailed(f'Apple\'s decoder could not read the pictures ({reason.rstrip(".")})')
    return [(float(time), digest) for time, digest in (line.split() for line in result.stdout.splitlines())]


def check_apple(helper, before, after, plan, numbers):
    """Check 5: from each of the sections numbers (counted from 0), Apple's decoder shows the chosen picture and the
    ones after it, at their planned times.
    """
    for number in numbers:
        old, new, _, _ = plan['sections'][number]
        times = plan['pictures'][number][:APPLE_PICTURES]
        wanted = apple_pictures(helper, before, old, len(times))
        found = apple_pictures(helper, after, new, len(times))
        if len(wanted) != len(times) or len(found) != len(times) or [d for _, d in found] != [d for _, d in wanted]:
            raise CheckFailed(f'Apple\'s decoder shows other pictures than planned where section {number + 1} starts')
        if any(abs(time - float(new + planned)) > NEAR for (time, _), planned in zip(found, times)):
            raise CheckFailed(f'Apple\'s decoder shows the pictures of section {number + 1} at other times than '
                              'planned')


# Pictures compared after a re-compressed run, which are copied from the source and so must also be the same.
AFTER_RUN = 3


def check_runs(ffmpeg, parts, after, plan, runs):
    """Check 1 of docs/plans/exact-starts.md 4.11 for each section with a re-compressed run (runs[number] is its
    description, or None): FFmpeg, in software, decodes the pictures of the run and the first ones copied after it
    from the new file, and they are the pictures of the section it was joined from, which was itself compared with
    the source (4.3.7).
    """
    sections, pictures = plan['sections'], plan['pictures']
    for number, run in enumerate(runs):
        if not run:
            continue
        times = parts[number][1][:len(run['times']) + AFTER_RUN]
        planned = pictures[number][:len(times)]
        wanted = decoded(ffmpeg, parts[number][0], times[0] - SEEK_EARLY, times[0], times[-1])
        new = sections[number][1]
        found = decoded(ffmpeg, after, max(new - SEEK_EARLY, 0), new + planned[0], new + planned[-1])
        if len(wanted) != len(times) or found != wanted:
            raise CheckFailed(f'FFmpeg shows other pictures than the re-compressed ones where section {number + 1} '
                              'starts')


def _first_key_time(ffprobe, path):
    result = _run((ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time,flags',
                   '-of', 'csv=p=0', path), APPLE_LIMIT)
    for line in result.stdout.splitlines():
        time, _, flags = line.partition(',')
        if 'K' in flags and time not in ('', 'N/A'):
            return Fraction(time)
    raise CheckFailed('The pictures copied from the source for the Apple check could not be read')


def apple_reference(ffmpeg, ffprobe, run, folder, number):
    """A small MP4 holding the source's own packets from the keyframe before the run to a second past the keyframe
    after it, which Apple's decoder reads whatever the source's container is. Returns (path, how far its times
    are from the source's)."""
    source = run['source']
    start = _run((ffprobe, '-v', 'error', '-show_entries', 'format=start_time', '-of', 'csv=p=0', source)).stdout.strip()
    offset = Fraction(start) if start not in ('', 'N/A') else Fraction(0)
    path = Path(folder) / f'apple-reference-{number}.mp4'
    length = float(run['key'] - run['first_key']) + 1
    result = _run((ffmpeg, '-v', 'error', '-nostdin', '-y', '-ss', f'{float(max(run["first_key"] - offset, 0)):.6f}',
                   '-i', source, '-map', '0:V:0', '-c', 'copy', '-tag:v', 'hvc1', '-t', f'{length:.6f}', '-f', 'mp4',
                   path))
    if result.returncode or not path.is_file():
        raise CheckFailed('The pictures of the source could not be copied for the Apple check')
    return path, _first_key_time(ffprobe, path) - run['first_key']


def check_apple_runs(helper, ffmpeg, ffprobe, after, plan, runs, folder):
    """Check 3 of 4.11: Apple's decoder shows the pictures of each run, and the ones copied after it, as it shows
    the same pictures from the source's own packets. A stall counts as a failure (E17 h)."""
    for number, run in enumerate(runs):
        if not run:
            continue
        count = len(run['times']) + AFTER_RUN
        reference, shift = apple_reference(ffmpeg, ffprobe, run, folder, number)
        try:
            wanted = apple_pictures(helper, reference, run['times'][0] + shift, count)
        finally:
            reference.unlink(missing_ok=True)
        new = plan['sections'][number][1]
        found = apple_pictures(helper, after, new + plan['pictures'][number][0], count)
        if len(wanted) != count or len(found) != count or [d for _, d in found] != [d for _, d in wanted]:
            raise CheckFailed(f'Apple\'s decoder shows other pictures than the source\'s where section {number + 1} '
                              'starts')
