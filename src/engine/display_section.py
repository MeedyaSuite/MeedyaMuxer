# The display section of a .meedyameta entry: where a video has black bars or a smaller picture area (#618, D-461, D-462, D-463).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checking, merging and saving the readable section `com.meedyasuite.display` (spec 13.6).

What this module does: it turns a section record of an entry into plain runs (stretches of the video with a crop box and the
place the note came from), checks every number as untrusted input (D-257), merges new runs into an old record without losing
runs it did not make, and saves the result into the entry of a media file through `meedyameta_write.set_display_section`.

What it does NOT do: it detects nothing and reads no signal from a video (that is `display_signals`), and it never changes the
video. Times are whole nanoseconds and crop boxes are whole numbers of stored pixels (D-262).
"""
# json: the probe of a media file is JSON text. https://docs.python.org/3/library/json.html
import json
# subprocess runs ffprobe with an argument list and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess
# Path: the media file and its manifest. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# The readable-section version this module writes and reads (spec 13.6).
VERSION = 1
# At most this many runs in one section (spec 13.6).
MAX_RUNS = 10_000
# The largest time: 2^53 - 1 nanoseconds, the largest whole number every JSON reader keeps exactly.
MAX_TIME = 2 ** 53 - 1
# The largest picture side accepted, in stored pixels.
MAX_SIDE = 65_535
# The places a run may come from (spec 13.6). Any other word is kept and not used.
SOURCES = ('detected', 'person', 'afd', 'dolby-vision-level5', 'mp4-clap', 'mkv-pixelcrop')
# The sources that are signals read from the video file itself.
SIGNAL_SOURCES = ('afd', 'dolby-vision-level5', 'mp4-clap', 'mkv-pixelcrop')
# The members a run is written with, in this order; members this version does not know follow them.
RUN_ORDER = ('start', 'end', 'crop', 'source', 'code', 'confirmed', 'confidence')
# The four crop sides.
SIDES = ('left', 'top', 'right', 'bottom')


def _whole(value):
    """True for a real whole number (a bool, a float with a fraction or a string is not one)."""
    # bool is a subclass of int, so it is excluded by name.
    return isinstance(value, int) and not isinstance(value, bool)


def _stored_of(record):
    """The (width, height) in a record's `stored` member, or None when it is missing or not two sensible whole numbers."""
    # The member.
    stored = record.get('stored') if isinstance(record, dict) else None
    # An object with both sides.
    if not isinstance(stored, dict):
        # Not usable.
        return None
    # The two numbers.
    width, height = stored.get('width'), stored.get('height')
    # Both whole, positive and within the bound.
    if not (_whole(width) and _whole(height) and 1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE):
        # Not usable.
        return None
    # Fine.
    return width, height


def _check_crop(crop, width, height):
    """A plain sentence saying why a crop box is wrong, or None when it is fine. At least half the picture must remain (D-133)."""
    # An object with exactly the four sides, each a whole number from 0.
    if not isinstance(crop, dict) or any(not _whole(crop.get(side)) or crop[side] < 0 for side in SIDES):
        # Wrong shape.
        return 'a crop box is not four whole numbers'
    # The sides as numbers.
    left, top, right, bottom = (crop[side] for side in SIDES)
    # Not more than the picture.
    if left + right >= width or top + bottom >= height:
        # Too big.
        return 'a crop box is as large as the picture or larger'
    # Half the picture stays.
    if (width - left - right) * (height - top - bottom) * 2 < width * height:
        # Too much cut.
        return 'a crop box leaves less than half of the picture'
    # Fine.
    return None


def _inspect(record, stored=None):
    """Check a section record. Returns (usable runs, problems, fatal): `fatal` is True when a required member is wrong, in which
    case there are no runs. A run with a source word this version does not know is left out of the runs and named in the problems
    only, and `fatal` stays False (the run is kept by the writers, never used)."""
    # Not an object at all.
    if not isinstance(record, dict):
        # Nothing to use.
        return [], ['the picture-area section is not an object'], True
    # The version must be a whole number this module knows.
    version = record.get('version')
    # A newer or unknown version is kept and not used.
    if not _whole(version) or version != VERSION:
        # Say so.
        return [], ['the picture-area section has a version this version does not know'], True
    # The video track: counted from 1.
    if not _whole(record.get('video')) or record['video'] < 1:
        # Wrong.
        return [], ['the picture-area section does not say which video it is about'], True
    # The stored picture size.
    size = _stored_of(record)
    # Required.
    if size is None:
        # Wrong.
        return [], ['the picture-area section has no usable stored picture size'], True
    # A section about another picture size is not used (and is kept).
    if stored is not None and tuple(stored) != size:
        # Say so.
        return [], ['the picture-area section describes another picture size'], True
    # The runs.
    runs = record.get('runs')
    # A list, within the bound.
    if not isinstance(runs, list):
        # Wrong.
        return [], ['the picture-area section has no list of runs'], True
    # Too many.
    if len(runs) > MAX_RUNS:
        # Wrong.
        return [], [f'the picture-area section has more than {MAX_RUNS} runs'], True
    # The picture size.
    width, height = size
    # Usable runs, notes, and the last end per source (for the overlap rule).
    good, problems, last_end, previous_start = [], [], {}, -1
    # Each run.
    for run in runs:
        # An object.
        if not isinstance(run, dict):
            # Wrong.
            return [], ['a run is not an object'], True
        # Times: whole, in order inside the bound.
        start, end = run.get('start'), run.get('end')
        # Check them.
        if not (_whole(start) and _whole(end) and 0 <= start < end <= MAX_TIME):
            # Wrong.
            return [], ['a run has times that are not whole nanoseconds in order'], True
        # Sorted by start.
        if start < previous_start:
            # Wrong.
            return [], ['the runs are not in order of their start time'], True
        # Remember it.
        previous_start = start
        # The source word.
        source = run.get('source')
        # It must be a word.
        if not isinstance(source, str):
            # Wrong.
            return [], ['a run does not say where it came from'], True
        # confirmed: true or false only.
        if not isinstance(run.get('confirmed'), bool):
            # Wrong.
            return [], ['a run does not say whether it was confirmed'], True
        # confidence: 0 to 100, whole.
        confidence = run.get('confidence')
        # Check it.
        if not (_whole(confidence) and 0 <= confidence <= 100):
            # Wrong.
            return [], ['a run has a confidence that is not a whole number from 0 to 100'], True
        # The AFD code: 0 to 15 and only with the afd source.
        code = run.get('code')
        # Present on another source.
        if code is not None and source != 'afd':
            # Wrong.
            return [], ['a run has an AFD code but did not come from AFD'], True
        # A code of the wrong kind.
        if source == 'afd' and not (_whole(code) and 0 <= code <= 15):
            # Wrong.
            return [], ['an AFD run has no code from 0 to 15'], True
        # The crop box: required, except for an AFD run that fixes no exact shape.
        if 'crop' in run or source != 'afd':
            # Check it.
            why = _check_crop(run.get('crop'), width, height)
            # Wrong.
            if why:
                # Stop.
                return [], [why], True
        # Runs of one source may not overlap.
        if source in last_end and start < last_end[source]:
            # Wrong.
            return [], ['two runs from the same source overlap'], True
        # Remember where this source's runs end.
        last_end[source] = end
        # An unknown source word: kept by writers, not used.
        if source not in SOURCES:
            # Say so.
            problems.append('a run from a source this version does not know was left unused')
            # Skip it.
            continue
        # A usable run, as a copy.
        good.append(dict(run))
    # Done.
    return good, problems, False


def parse(record, stored=None):
    """Check a section record. Returns (runs, problems): the usable runs as plain dicts and plain-English problems.

    record: the extension record as read from the file. stored: the (width, height) of the video it is used with, or None to skip
    that check; a section about another size gives no runs. Never raises on bad data; a section with a wrong required member gives
    no runs, and a run from an unknown source is left out and named in the problems."""
    # The shared inspection.
    runs, problems, _ = _inspect(record, stored)
    # The answer.
    return runs, problems


def can_replace(existing):
    """True only when `existing` is a readable version-1 section a writer may replace (the others are kept, spec 13.6)."""
    # Fatal means unreadable.
    return not _inspect(existing)[2]


def _ordered(run):
    """A copy of a run with its known members first in the written order, then any members this version does not know."""
    # Known members, in order.
    out = {name: run[name] for name in RUN_ORDER if name in run}
    # The rest, as they were.
    out.update({name: value for name, value in run.items() if name not in out})
    # The copy.
    return out


def make(video, stored, runs):
    """Build a version-1 record from runs. video: the track number from 1. stored: (width, height). runs: dicts of run members.

    The runs are sorted by start time and checked. Raises ValueError, saying why, when a run is wrong."""
    # The record.
    record = {'version': VERSION, 'video': video, 'stored': {'width': stored[0], 'height': stored[1]},
              'runs': [_ordered(run) for run in sorted(runs, key=lambda item: (item.get('start', 0), item.get('end', 0)))]}
    # Check it the way a reader will.
    _, problems, fatal = _inspect(record)
    # A wrong run is a mistake in the caller.
    if fatal or problems:
        # Say what.
        raise ValueError('; '.join(problems) or 'the picture-area runs are not valid')
    # Fine.
    return record


def merge(old_record, new_runs, sources, stored=None, video=1):
    """Return a new record that keeps what the old one holds and puts `new_runs` in.

    old_record: the record already in the entry, or None. new_runs: run dicts. sources: the source words these runs replace.
    Every run whose source is not in `sources` is kept, and so is every unknown member of the old record. For the source
    `detected` a new run replaces only the older detected runs it overlaps; for every other source in `sources` all the older
    runs of that source are replaced. stored: (width, height), needed when there is no old record. Raises ValueError when the
    result is not valid, or when the old record is about another picture size (it is kept by the caller instead)."""
    # The old record's runs and members, as they were.
    base = dict(old_record) if isinstance(old_record, dict) else {}
    # The size of the picture the old record is about.
    old_size = _stored_of(base) if base else None
    # The size the new runs are about.
    size = tuple(stored) if stored is not None else old_size
    # Needed.
    if size is None:
        # Cannot build.
        raise ValueError('the stored picture size is not known')
    # Another picture: never mix.
    if old_size is not None and old_size != size:
        # The caller keeps the old section.
        raise ValueError('the old section describes another picture size')
    # The old runs, untouched (including unknown sources).
    kept = [dict(run) for run in base.get('runs', []) if isinstance(run, dict)] if base else []
    # Drop what the new runs replace.
    for source in sources:
        # The new runs of this source.
        mine = [run for run in new_runs if run.get('source') == source]
        # Detected runs replace only what they overlap.
        if source == 'detected':
            # Keep an old detected run unless a new one overlaps it.
            kept = [run for run in kept if run.get('source') != 'detected'
                    or not any(run.get('start', 0) < new['end'] and new['start'] < run.get('end', 0) for new in mine)]
        # Every other source is replaced whole.
        else:
            # Keep the other sources.
            kept = [run for run in kept if run.get('source') != source]
    # The runs, new and kept.
    runs = kept + [dict(run) for run in new_runs]
    # The record: the old members first (unknown ones kept), the known ones updated.
    record = {key: value for key, value in base.items() if key not in ('version', 'video', 'stored', 'runs')}
    # The known members, in the written order, ahead of the unknown ones.
    record = dict([('version', VERSION), ('video', base.get('video', video) if base else video),
                   ('stored', {'width': size[0], 'height': size[1]}),
                   ('runs', [_ordered(run) for run in sorted(runs, key=lambda item: (item.get('start', 0), item.get('end', 0)))])],
                  **record)
    # Check it the way a reader will; unknown-source notes are fine, a fatal problem is not.
    _, problems, fatal = _inspect(record)
    # Wrong.
    if fatal:
        # Say what.
        raise ValueError('; '.join(problems) or 'the picture-area runs are not valid')
    # Fine.
    return record


def usable(record, stored, duration_ns):
    """The runs a writer or a player may use for a video of stored size `stored` and length `duration_ns` (or None).

    Confirmed runs first, then unconfirmed signals read from the file, each group in time order. Runs without a crop box, runs about
    another picture size, and runs starting after the end of the video are left out."""
    # Checked runs (none for another picture size).
    runs, _ = parse(record, stored)
    # Only runs that cut something.
    runs = [run for run in runs if 'crop' in run and (duration_ns is None or run['start'] < duration_ns)]
    # Confirmed first, then read signals; unconfirmed detections are never used.
    confirmed = [run for run in runs if run['confirmed']]
    # Signals the file itself carries.
    signals = [run for run in runs if not run['confirmed'] and run['source'] in SIGNAL_SOURCES]
    # The order.
    return confirmed + signals


def shift(record, offset_ns, length_ns):
    """The record for a trimmed output: runs move earlier by `offset_ns` and are cut to `length_ns` (None for no end).

    Runs that fall outside the new length are dropped. Returns None when the record cannot be read or nothing is left. Every
    other member, and members of runs this version does not know, stay as they were."""
    # Only a readable record.
    if _inspect(record)[2]:
        # Nothing to carry.
        return None
    # The shifted runs.
    moved = []
    # Each old run, including those of unknown sources.
    for run in record['runs']:
        # New times.
        start = max(0, run['start'] - offset_ns)
        # The end, cut to the length.
        end = run['end'] - offset_ns
        # Clip.
        if length_ns is not None:
            # No later than the new end.
            end = min(end, length_ns)
        # Nothing left of it.
        if end <= start:
            # Drop it.
            continue
        # A copy with the new times.
        moved.append(dict(run, start=start, end=end))
    # Nothing left at all.
    if not moved:
        # No section.
        return None
    # The record with the new runs, everything else as it was.
    return dict(record, runs=[_ordered(run) for run in moved])


def _probe(path, tools):
    """ffprobe's description of a media file (streams and format) as a dict. Raises OSError, ValueError or subprocess errors."""
    # Run ffprobe with no shell.
    done = subprocess.run([tools['ffprobe'], '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
                          capture_output=True, text=True, timeout=120, check=True)
    # Parse its answer.
    return json.loads(done.stdout)


def stored_size(movie):
    """The (width, height) of the first video stream of a probe, or None."""
    # Each stream.
    for stream in movie.get('streams', []):
        # The first picture track.
        if stream.get('codec_type') == 'video' and stream.get('disposition', {}).get('attached_pic', 0) != 1:
            # Its stored size.
            width, height = stream.get('width'), stream.get('height')
            # Sensible.
            if _whole(width) and _whole(height) and 1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE:
                # Found.
                return width, height
            # A video track without a size.
            return None
    # No video.
    return None


def existing_record(path, identity):
    """The display record in the entry of `path` (the manifest beside it), or None when there is no manifest, no entry for this file
    or no record. Never raises on a missing or refused manifest."""
    # Imported here with the reading code.
    import meedyameta
    # The manifest beside the media file.
    destination = Path(path).parent / meedyameta.manifest_name(Path(path).name)
    # Open it as untrusted input.
    try:
        # A missing file is simply none; a link or odd file is refused by the reader.
        with meedyameta.open_manifest(destination) as manifest:
            # The entry that is this file.
            match = manifest.match(identity)
            # No single entry for this file.
            if match.result != 'use':
                # Nothing.
                return None
            # Its extensions.
            extensions = match.entry.get('extensions')
            # The record under the display key.
            return extensions.get(meedyameta.DISPLAY_EXTENSION) if isinstance(extensions, dict) else None
    # Nothing to read.
    except (OSError, meedyameta.MetaRefused):
        # No record.
        return None


def save(media_path, runs, sources, tools, movie=None):
    """Merge `runs` into the display section of the entry for `media_path` and save it. Returns the WriteResult.

    sources: the source words the runs replace (see `merge`). tools: needs `ffprobe`. movie: the probe, or None to run it. If there
    is no entry for the file yet, one is made the usual way first. Raises `meedyameta_write.WriteRefused` with its plain message
    when nothing was saved (an unreadable old section is kept, reason `display-kept`)."""
    # Imported here with the writing code.
    import meedyameta_sidecar
    import meedyameta_write
    import chapter_summary
    # The file's description.
    movie = movie if movie is not None else _probe(media_path, tools)
    # The picture size the runs are about.
    size = stored_size(movie)
    # Needed.
    if size is None:
        # Plain words.
        raise meedyameta_write.WriteRefused('no-video', 'The file has no video picture, so no picture-area note was saved. Nothing was changed.')
    # Who the file is.
    identity = meedyameta_sidecar.identity_of(media_path, movie)
    # The folder and the name.
    folder, name = Path(media_path).parent, Path(media_path).name
    # Two tries: the second after the entry has been made.
    for attempt in range(2):
        # What the entry holds now.
        old = existing_record(media_path, identity)
        # A section this version cannot read stays as it is.
        if old is not None and not can_replace(old):
            # Keep it.
            raise meedyameta_write.WriteRefused('display-kept', meedyameta_write.DISPLAY_KEPT_TEXT)
        # The merged record.
        try:
            # Keeps other sources and unknown members.
            record = merge(old, runs, sources, stored=size)
        # Another picture size or a wrong run: the old section is kept.
        except ValueError as error:
            # Plain words.
            raise meedyameta_write.WriteRefused('display-kept', f'The picture-area note was not saved: {error}. Nothing was changed.') from None
        # Write it.
        try:
            # Changes only the one key of the entry.
            return meedyameta_write.set_display_section(folder, name, identity, record, can_replace=can_replace)
        # Refused.
        except meedyameta_write.WriteRefused as refused:
            # No entry yet: make one the usual way and try again.
            if refused.reason == 'no-entry' and attempt == 0:
                # Make the entry.
                made = chapter_summary._make_entry(media_path, tools)
                # It could not be made.
                if made:
                    # Plain words.
                    raise meedyameta_write.WriteRefused('no-entry', f'The picture-area note was not saved: {made}') from None
                # Try again with the entry in place.
                continue
            # Anything else goes up as it is.
            raise
    # Not reached: the loop returns or raises.
    raise meedyameta_write.WriteRefused('no-entry', 'The .meedyameta file has no entry for this file, so nothing was saved. Nothing was changed.')


def carried(source_path, movie, offset_ns=None, length_ns=None, output_size=None):
    """The display record of the source's own entry, ready for an output's entry, or None.

    offset_ns / length_ns: the trim start and the output length in nanoseconds (None for a whole-file remux). output_size: the
    (width, height) of the output's video; a record about another size is not carried. Never raises: any trouble means None."""
    # Any failure means nothing is carried.
    try:
        # Imported here with the reading code.
        import meedyameta_sidecar
        # The source's identity.
        identity = meedyameta_sidecar.identity_of(source_path, movie)
        # What its entry holds.
        record = existing_record(source_path, identity)
        # Nothing, or not readable.
        if record is None or _inspect(record)[2]:
            # Nothing to carry.
            return None
        # A different picture size does not carry over.
        if output_size is not None and _stored_of(record) != tuple(output_size):
            # Nothing.
            return None
        # A trim moves and clips the runs.
        if offset_ns is not None or length_ns is not None:
            # Shift them.
            return shift(record, offset_ns or 0, length_ns)
        # A whole-file remux keeps it as it is.
        return record
    # Never stop a job for this.
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # Nothing.
        return None
