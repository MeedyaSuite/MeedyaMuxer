# Dolby Vision Level 5 (picture area) for video that already has Dolby Vision, from the confirmed black-bar stretches (#618, stage 7, D-466).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 7 of build 91 (docs/plans/build91-crop-hints.md): the rules and the checks for writing Dolby Vision Level 5 active-area offsets.

What this module does: when the Setting "Add Dolby Vision picture-area data (Level 5)" is on and the person confirmed black-bar stretches
(the section `com.meedyasuite.display` of the .meedyameta file, spec 13.6), it decides which stored pictures of a video that ALREADY has
Dolby Vision fall inside a confirmed stretch, builds the `dovi_tool editor` `active_area` edit for them, reads the edited per-picture
data back with `dovi_tool export -d level5` and compares it with what was meant, and checks the finished file the same way. The edit
itself runs inside the HDR staging step of `remux_helper.py` (`edit_rpus_level5`), which already rewrites the per-picture Dolby Vision
data of a video without re-encoding it.

What it does NOT do: it never adds Dolby Vision to a video (the Setting only acts where Dolby Vision exists), never replaces a Level 5 the
video already states (D-105), never writes anything without a confirmed stretch (D-133), never touches the original, and detects nothing.

Two kinds of "no": a reason text (plain English, from `reason_*` and the REASON_ constants) means nothing was changed and the job goes on
without Level 5; a RuntimeError ending "Nothing was saved." means a write did not read back as meant and the job stops. Every number from
a file or from dovi_tool is range-checked (D-257). Pictures are counted in two orders: DECODE order (the order they are stored; the
per-picture data is edited in this order) and DISPLAY order (the order they are shown; dovi_tool lists a stream this way when it extracts
it). Most Dolby Vision players ignore Level 5; the guide says so."""
# json: dovi_tool's report and edit files. https://docs.python.org/3/library/json.html
import json
# os: the environment variable of the Setting. https://docs.python.org/3/library/os.html
import os
# subprocess runs dovi_tool with an argument list and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess
# tempfile: a private folder for the check of a finished file. https://docs.python.org/3/library/tempfile.html
import tempfile
# Fraction: exact times from the stream's time base. https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# Path: files. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# Sibling modules: the section reader, the signal readers and the plain reasons stage 6 already uses.
import display_section
import display_signals
import display_write

# The environment variable the app sets from the Setting ("1" on, anything else off).
ENVIRONMENT_KEY = 'MEEDYA_DV_LEVEL5'
# The largest dovi_tool report read, in bytes (it is untrusted data).
MAX_REPORT = 64 * 1024 * 1024

# The plain-English reasons (one place, so the app, the Run Log and the guide say the same words).
REASON_NO_DV = 'This video has no Dolby Vision. Level 5 is only added to video that already has it.'
REASON_PROFILE7 = 'Choose Change Dolby Vision 7 to 8.1 as well, or leave this off.'
REASON_COMBINED = 'Level 5 cannot be combined with adding or removing Dolby Vision.'
REASON_HAS_L5 = "This video's Dolby Vision already says where the picture is."
REASON_NONE = display_write.REASON_NONE
REASON_TOOL = 'Needs the dovi_tool program, which was not found.'
REASON_OVERLAP = 'Two confirmed black-bar stretches overlap, so Level 5 cannot be placed.'
REASON_NOT_HEVC = 'Only HEVC video can carry Dolby Vision Level 5 here.'
REASON_NO_PICTURE = 'No picture of this video falls inside a confirmed black-bar stretch.'


# Whether the Setting is on for this worker. Input: none (reads the environment). Output: True only for "1".
def enabled():
    # Off unless the app said "1".
    return os.environ.get(ENVIRONMENT_KEY) == '1'


# The Dolby Vision profile number a video stream states, or None. Input: one ffprobe stream. Output: a whole number or None. Never raises.
def stream_profile(stream):
    # The Dolby Vision configuration record, when ffprobe shows one.
    for item in stream.get('side_data_list') or []:
        # Its name.
        if 'DOVI' in str(item.get('side_data_type', '')):
            # The profile, as a whole number only.
            value = item.get('dv_profile')
            # Only a real whole number counts (D-257).
            return value if isinstance(value, int) and not isinstance(value, bool) else None
    # None found.
    return None


# The confirmed stretches that Level 5 would be written for. Input: the section record (or None), the stored (width, height). Output:
# (runs sorted by start, None) or (None, reason). A run counts when a person confirmed it and it has a crop box. A Level 5 the video
# already states (a read signal from `dolby-vision-level5`) is kept and refused (D-105); overlapping confirmed runs are refused.
def confirmed_runs(record, stored):
    # The checked runs (none for a section about another picture size).
    runs, _ = display_section.parse(record, stored) if record is not None else ([], [])
    # Only what a person confirmed and that cuts something.
    confirmed = sorted((run for run in runs if run['confirmed'] and 'crop' in run), key=lambda run: (run['start'], run['end']))
    # Nothing confirmed.
    if not confirmed:
        # Say so.
        return None, REASON_NONE
    # Level 5 the video already has: kept.
    if any(run['source'] == 'dolby-vision-level5' for run in runs):
        # Say so.
        return None, REASON_HAS_L5
    # No overlap: a picture must belong to one stretch only.
    for before, after in zip(confirmed, confirmed[1:]):
        # The next one starts before this one ends.
        if after['start'] < before['end']:
            # Ambiguous.
            return None, REASON_OVERLAP
    # The runs.
    return confirmed, None


# Why Level 5 cannot be added for this SOURCE file, from what can be known before the job runs (the queue row and the guide's reasons).
# Input: the probe, the section record (or None) and whether the dovi_tool program was found. Output: None when it may be added, else the
# plain reason. A profile 7 video is reported with the reason that asks for the 8.1 change, because that choice is made per job.
# Never raises.
def reason_for_source(movie, record, have_tool=True):
    # The picture size and the first real video.
    stored = display_section.stored_size(movie)
    # The video stream the section is about.
    stream, _ = display_write._video_at(movie, record.get('video') if isinstance(record, dict) else 1)
    # No video.
    if stored is None or stream is None:
        # Nothing to add Level 5 to.
        return REASON_NONE
    # Only video that already has Dolby Vision.
    profile = stream_profile(stream)
    # None.
    if profile is None:
        # Never add Dolby Vision for this.
        return REASON_NO_DV
    # HEVC only.
    if stream.get('codec_name') != 'hevc':
        # Say so.
        return REASON_NOT_HEVC
    # The confirmed stretches.
    _, why = confirmed_runs(record, stored)
    # None or refused.
    if why:
        # The reason.
        return why
    # Profile 7 needs the 8.1 change in the same run.
    if profile == 7:
        # Say so.
        return REASON_PROFILE7
    # The program.
    if not have_tool:
        # Say so.
        return REASON_TOOL
    # May be added.
    return None


# Put Level 5 into the job's HDR requests for the video it can be added to. Input: `hdr_ops` (stream index -> the job's HDR operations,
# changed in place), the probe of the file the job reads, the section record carried for this job (or None), whether dovi_tool was
# found and `report` (a function that takes one line of plain text). Output: none. A request is added or extended only when every rule
# allows it; otherwise the reason goes to the Run Log and the job goes on without Level 5. Never raises on bad data.
def add_to_job(hdr_ops, movie, record, have_tool, report):
    # The picture size and the stream.
    stored = display_section.stored_size(movie)
    # Which video the section is about.
    number = record.get('video') if isinstance(record, dict) else 1
    # Its stream.
    stream, position = display_write._video_at(movie, number)
    # No video at all: nothing to say.
    if stored is None or stream is None:
        # Done.
        return
    # What the stream is.
    profile = stream_profile(stream)
    # The operations already asked for this track.
    ops = hdr_ops.get(stream['index'])
    # Each rule gives a reason, in the order the guide lists them.
    why = None
    # Only video that already has Dolby Vision.
    if profile is None:
        # Never add Dolby Vision for this.
        why = REASON_NO_DV
    # HEVC only.
    elif stream.get('codec_name') != 'hevc':
        # Say so.
        why = REASON_NOT_HEVC
    # Adding or removing Dolby Vision in the same run.
    elif ops and (ops.get('generate') or ops.get('strip_dolby_vision')):
        # Version 1 does not combine them.
        why = REASON_COMBINED
    # Profile 7 only together with the 8.1 change.
    elif profile == 7 and not (ops and ops.get('to81')):
        # Say so.
        why = REASON_PROFILE7
    # The confirmed stretches.
    runs = None
    # Not refused yet.
    if why is None:
        # The runs, or why not.
        runs, why = confirmed_runs(record, stored)
    # The program.
    if why is None and not have_tool:
        # Say so.
        why = REASON_TOOL
    # Refused: say why, change nothing.
    if why is not None:
        # The Run Log line.
        report(f'Dolby Vision Level 5 was not added: {why}')
        # Done.
        return
    # Make the request, or extend the one for this track.
    if ops is None:
        # The same shape `hdr_metadata.normalize_ops` gives, with nothing else asked for.
        ops = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': False, 'accept_fel': False}
        # Keep it.
        hdr_ops[stream['index']] = ops
    # The stretches and which video they are about.
    ops['level5'] = runs
    # The video number from 1, so the finished file's video can be found again.
    ops['level5_video'] = position


# Which stretch each picture belongs to. Input: the runs and the presentation time of each picture IN STORED ORDER, in whole
# nanoseconds from the start of the file. Output: a list, one entry per picture: the index of its run or None. A picture is inside a run
# when its time, rounded to the microsecond (the way the stretches were found), is at or after the start and before the end. Raises
# ValueError for a picture without a time.
def positions(runs, times):
    # One answer per picture.
    answer = []
    # Each picture, in stored order.
    for time in times:
        # No time, no place.
        if time is None:
            # The order cannot be worked out.
            raise ValueError('A picture of this video has no time.')
        # The stretches were found from times printed to the microsecond: round the same way.
        rounded = int(round(time / 1000.0)) * 1000
        # The run it is in.
        found = None
        # Each run.
        for number, run in enumerate(runs):
            # Inside.
            if run['start'] <= rounded < run['end']:
                # This one (the runs do not overlap).
                found = number
                # Done.
                break
        # Keep it.
        answer.append(found)
    # All pictures.
    return answer


# Whole nanoseconds of each picture, from ffprobe's packet list. Input: the time base (a Fraction), the packets as (pts, dts, duration,
# flags) in stored order and the start of the file in nanoseconds (or None). Output: a list of whole nanoseconds from the start of the
# file, or None for a picture without a time. Never raises.
def times_ns(base, packets, origin):
    # Each packet.
    out = []
    # The start of the file counts as 0.
    start = origin or 0
    # Walk them.
    for packet in packets:
        # The presentation time.
        pts = packet[0]
        # A whole number only.
        if not isinstance(pts, int) or isinstance(pts, bool):
            # Unknown.
            out.append(None)
            # Next.
            continue
        # Exact seconds to whole nanoseconds, never before the file's start.
        out.append(max(0, int(round(Fraction(pts) * base * 1_000_000_000)) - start))
    # The times.
    return out


# The edit for dovi_tool and what it should produce. Input: the runs and the answer of `positions`. Output: (edit, expected). `edit` is
# the `active_area` block: preset 0 is "no area", each run has its own preset, and `edits` gives "all" the first preset and then each
# stretch of pictures that follow each other in stored order and belong to one run its run's preset. `expected` has one
# (left, top, right, bottom) per picture in stored order. Raises ValueError when no picture is inside a run.
def build_edit(runs, assigned):
    # Nothing to add.
    if not any(item is not None for item in assigned):
        # The caller says so.
        raise ValueError(REASON_NO_PICTURE)
    # Preset 0 is the empty area; the other presets are the distinct boxes, in the order the runs use them.
    presets = [{'id': 0, 'left': 0, 'right': 0, 'top': 0, 'bottom': 0}]
    # A run's preset id (runs with the same box share one).
    ids = {}
    # Each run that has a picture.
    for number in sorted({item for item in assigned if item is not None}):
        # Its box as dovi_tool names the sides.
        crop = runs[number]['crop']
        # The key.
        key = (crop['left'], crop['right'], crop['top'], crop['bottom'])
        # A new box.
        if key not in ids:
            # Next id.
            ids[key] = len(presets)
            # Keep it.
            presets.append({'id': ids[key], 'left': key[0], 'right': key[1], 'top': key[2], 'bottom': key[3]})
        # The run's preset.
        ids[number] = ids[key]
    # The edits: everything first, then each stretch of equal neighbours.
    edits = {'all': 0}
    # Expected per picture.
    expected = []
    # Where the open stretch started and which preset it uses.
    begin, current = None, 0
    # Each picture, with one more step at the end to close the last stretch.
    for place, item in enumerate(list(assigned) + [None]):
        # This picture's preset.
        preset = ids[item] if item is not None else 0
        # What it is expected to carry.
        if place < len(assigned):
            # The box of its preset.
            box = presets[preset]
            # Keep it.
            expected.append((box['left'], box['top'], box['right'], box['bottom']))
        # A change of preset closes the open stretch.
        if preset != current or place == len(assigned):
            # Only non-empty stretches are written.
            if current != 0 and begin is not None:
                # "a-b", the pictures begin..place-1.
                edits[f'{begin}-{place - 1}'] = current
            # Start the next.
            begin, current = place, preset
    # The block dovi_tool takes; "crop": false keeps the picture data as it is.
    return {'crop': False, 'presets': presets, 'edits': edits}, expected


# The Level 5 report of a per-picture data file, read with dovi_tool. Input: dovi_tool's path, the data file and a path for the report.
# Output: the report as a dict. Raises RuntimeError (plain English) when the tool fails or the report is too large or not JSON.
def export_level5(dovi_tool, rpu_file, report_file):
    # Ask for the Level 5 ranges.
    done = subprocess.run([str(dovi_tool), 'export', '-i', str(rpu_file), '-d', f'level5={report_file}'], capture_output=True, timeout=600)
    # Failure.
    if done.returncode or not Path(report_file).is_file():
        # Plain message.
        raise RuntimeError('dovi_tool could not report the Level 5 areas: ' + done.stderr.decode(errors='replace').strip()[:200]
                           + ' Nothing was saved.')
    # The report is untrusted data: bounded size.
    if Path(report_file).stat().st_size > MAX_REPORT:
        # Too large to be sane.
        raise RuntimeError('The Level 5 report is larger than expected. Nothing was saved.')
    # Read it.
    try:
        # Strict JSON.
        return json.loads(Path(report_file).read_text(encoding='utf-8'))
    # Not JSON.
    except ValueError:
        # Plain message.
        raise RuntimeError('The Level 5 report could not be read. Nothing was saved.') from None


# The area each picture carries, from a report. Input: the report (as `export_level5` gives it) and the number of pictures. Output: a list
# with one (left, top, right, bottom) per picture in the order the file lists them (zeros where none is stated). Raises RuntimeError when
# the report has a wrong shape, or names a picture beyond the count.
def offsets_from_report(data, count):
    # The block, range-checked by the same reader stage 3 uses.
    area = data.get('active_area') if isinstance(data, dict) else None
    # Wrong shape.
    if not isinstance(area, dict):
        # Say so.
        raise RuntimeError('The Level 5 report has an unexpected shape. Nothing was saved.')
    # Preset boxes and the picture ranges, every number checked.
    try:
        # Non-empty ranges, every number checked.
        ranges, _ = display_signals._level5_ranges(data, count)
    # A wrong value.
    except (RuntimeError, KeyError, TypeError) as error:
        # Plain message.
        raise RuntimeError(f'The Level 5 report could not be trusted ({error}). Nothing was saved.') from None
    # Start with "no area" for everything.
    out = [(0, 0, 0, 0)] * count
    # Each non-empty range.
    for first, last, crop in ranges:
        # Beyond the pictures there are.
        if last >= count:
            # Wrong.
            raise RuntimeError('The Level 5 report names more pictures than the video has. Nothing was saved.')
        # Fill it.
        for place in range(first, last + 1):
            # The box.
            out[place] = (crop['left'], crop['top'], crop['right'], crop['bottom'])
    # The pictures.
    return out


# Put per-picture values from stored order into shown order. Input: the values in stored order and the packets' presentation times in
# stored order. Output: the values in shown order. Raises ValueError for a missing or repeated time.
def to_display_order(values, pts):
    # Import here: the same ranking the HDR step uses.
    import hdr_metadata
    # Each picture's place in shown order.
    ranks = hdr_metadata.presentation_ranks(list(pts))
    # One slot per picture.
    out = [None] * len(values)
    # Place each.
    for place, rank in enumerate(ranks):
        # Its slot.
        out[rank] = values[place]
    # In shown order.
    return out


# Read the Level 5 areas of a finished file, picture by picture in shown order, with dovi_tool (independently of how it was written).
# Input: the file, the position of its video among the real video tracks (from 1), the tools (ffmpeg, ffprobe, dovi_tool) and the number
# of pictures. Output: a list of (left, top, right, bottom) in shown order. Raises RuntimeError (plain English, ends "Nothing was saved.")
# when the video or the Dolby Vision data cannot be read or the picture count differs.
def read_back(path, number, tools, count):
    # The file's streams.
    movie = display_section._probe(path, tools)
    # The video.
    stream, _ = display_write._video_at(movie, number)
    # Not there.
    if stream is None:
        # Say so.
        raise RuntimeError('The Dolby Vision video could not be found in the new file. Nothing was saved.')
    # A private folder for the tool's files.
    with tempfile.TemporaryDirectory(prefix='meedya-l5-') as folder:
        # Extract and export through the stage 3 reader (the file is read as a player would find it).
        records, report = str(Path(folder) / 'rpu.bin'), str(Path(folder) / 'level5.json')
        # The extraction, as in `display_signals.level5_scan` but keeping the file for the report that lists every picture.
        first = subprocess.Popen([tools['ffmpeg'], '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy',
                                  '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # dovi_tool reads it.
        second = subprocess.Popen([tools['dovi_tool'], 'extract-rpu', '-o', records, '-'], stdin=first.stdout, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE)
        # Only dovi_tool holds the read end now.
        first.stdout.close()
        # Wait for it.
        try:
            # Its text.
            _, failure = second.communicate(timeout=3600)
        # Always end ffmpeg.
        finally:
            # Stop it if it is still running.
            if first.poll() is None:
                # Politely.
                first.terminate()
            # Wait.
            first.wait()
        # dovi_tool failed.
        if second.returncode or not Path(records).is_file():
            # Plain message.
            raise RuntimeError('The Dolby Vision data of the new file could not be read back: ' + failure.decode(errors='replace').strip()[:200]
                               + ' Nothing was saved.')
        # The report.
        data = export_level5(tools['dovi_tool'], records, report)
        # The areas, in shown order (dovi_tool extracts a stream in shown order).
        return offsets_from_report(data, count)


# Check a finished file against what was meant. Input: the file, the video number from 1, the tools, and the expected areas in shown
# order. Output: none. Raises RuntimeError (ends "Nothing was saved.") when the areas read back differ in any picture.
def check_output(path, number, tools, expected_shown):
    # What the file says now.
    found = read_back(path, number, tools, len(expected_shown))
    # Compare every picture.
    if found != list(expected_shown):
        # Differs.
        raise RuntimeError('The Dolby Vision picture area read back from the new file is not the one that was meant. Nothing was saved.')
