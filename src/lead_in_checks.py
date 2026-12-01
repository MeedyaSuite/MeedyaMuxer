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

# Pictures compared each side of a start with FFmpeg.
SEAM_PICTURES = 3
# How long before the wanted pictures FFmpeg seeks, in seconds.
SEEK_EARLY = 1
# Pictures compared from each hidden start with Apple's decoder.
APPLE_PICTURES = 60
# How long one run of Apple's decoder may take. A run that has stalled has not finished by then (E17 h).
APPLE_LIMIT = 60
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


def apple_pictures(helper, path, start, count):
    """[(time, hash)] of the first count pictures Apple's decoder gives from a time on."""
    try:
        result = _run((helper, path, f'{float(start):.6f}', count), APPLE_LIMIT)
    except subprocess.TimeoutExpired as error:
        raise CheckFailed(f'Apple\'s decoder did not finish within {APPLE_LIMIT} seconds') from error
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
