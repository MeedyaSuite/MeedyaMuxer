# Hide the black bars for the whole film: one crop written into the NEW file only (#618, stage 6, D-465).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 6 of build 91 (docs/plans/build91-crop-hints.md): the whole-film crop writer.

What this module does: when the Setting "Hide the black bars for the whole film" is on and the person confirmed ONE black-bar stretch
that covers the whole film (the section `com.meedyasuite.display` of the .meedyameta file, spec 13.6), it writes that crop into the
new file the job made: the `PixelCrop` values of the first video track of an MKV (through mkvpropedit), or one `clap` box of the only
picture description of an MP4 or MOV. The picture is not re-encoded and no packet changes. The saved file is read back with an
independent reader; if it does not say what was meant, nothing is saved (a RuntimeError ends the job and the temporary new file is
thrown away with it).

What it does NOT do: it never touches the original, never crops without a confirmed stretch (D-133), never replaces a crop the video
already states (D-105), never writes a different crop for part of a film (D-462), and detects nothing.

Two kinds of "no": `NotWritten` is a refusal before anything is changed (the job goes on, the Run Log says why); `RuntimeError` is a
write that did not read back as meant (the job stops and saves nothing). Every number from a file or a tool is range-checked (D-257).
Apple's players ignore these crops and FFmpeg-based players (VLC, mpv, FFmpeg itself) follow them."""
# Fraction: exact arithmetic for the display size. https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# hashlib: SHA-256 of the media bytes before the movie box. https://docs.python.org/3/library/hashlib.html
import hashlib
# os: the environment variable of the Setting. https://docs.python.org/3/library/os.html
import os
# Path: the media file. https://docs.python.org/3/library/pathlib.html
from pathlib import Path
# subprocess runs mkvpropedit with an argument list and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess

# Sibling modules: the section reader and the signal readers.
import display_section
import display_signals

# The environment variable the app sets from the Setting ("1" on, anything else off).
ENVIRONMENT_KEY = 'MEEDYA_HIDE_BARS_WHOLE_FILM'
# The stretch must cover at least this per cent of the film.
WHOLE_PERCENT = 99
# The four sides and the mkvpropedit property each one is written to.
MKV_PROPERTIES = (('left', 'pixel-crop-left'), ('top', 'pixel-crop-top'), ('right', 'pixel-crop-right'), ('bottom', 'pixel-crop-bottom'))
# The Matroska element names of the same four sides, as `matroska_details` calls them.
MKV_ELEMENTS = (('left', 'PixelCropLeft'), ('top', 'PixelCropTop'), ('right', 'PixelCropRight'), ('bottom', 'PixelCropBottom'))

# The plain-English reasons (one place, so the app, the Run Log and the guide say the same words).
REASON_NONE = 'No confirmed black-bar stretch for this file. Use Find Black Bars… in Properties first.'
REASON_CHANGING = 'The black bars change during this film, so they cannot be hidden for the whole film.'
REASON_SHAPES = 'This file holds more than one picture shape, so a crop cannot be added.'
REASON_HAS_CROP = 'This video already says how to crop its picture.'
REASON_LENGTH = 'The length of this film is not known, so a crop cannot be checked against it.'


class NotWritten(Exception):
    """A refusal made before the new file was changed. The text is plain English and is shown in the Run Log as it is."""


# Whether the Setting is on for this worker. Input: none (reads the environment). Output: True only for "1".
def enabled():
    # Off unless the app said "1".
    return os.environ.get(ENVIRONMENT_KEY) == '1'


# The one crop to write for a whole film, or the reason there is none. Input: the section record of the entry (or None), the stored
# (width, height) of the video, and the film's length in whole nanoseconds (or None). Output: (crop dict, None) or (None, reason).
# Exactly one confirmed run with a crop box must cover at least 99 per cent of the film and no other confirmed run may exist; a
# crop the file already states (source `mkv-pixelcrop` or `mp4-clap`) is kept and refused (D-105). Never raises on bad data.
def whole_film_crop(record, stored, duration_ns):
    # The checked runs (none for a section about another picture size).
    runs, _ = display_section.parse(record, stored) if record is not None else ([], [])
    # Only runs a person confirmed and that cut something.
    confirmed = [run for run in runs if run['confirmed'] and 'crop' in run]
    # Nothing confirmed.
    if not confirmed:
        # Say so.
        return None, REASON_NONE
    # A crop the video already states is kept.
    if any(run['source'] in ('mkv-pixelcrop', 'mp4-clap') for run in runs):
        # Say so.
        return None, REASON_HAS_CROP
    # The length is needed to say what "whole" means.
    if not duration_ns or duration_ns <= 0:
        # Say so.
        return None, REASON_LENGTH
    # Several confirmed stretches: the bars change.
    if len(confirmed) != 1:
        # Say so.
        return None, REASON_CHANGING
    # The one run, and how much of the film it covers.
    run = confirmed[0]
    # Whole nanoseconds, clamped to the film.
    covered = min(run['end'], duration_ns) - max(run['start'], 0)
    # At least 99 per cent.
    if covered * 100 < duration_ns * WHOLE_PERCENT:
        # An intro or a single scene.
        return None, REASON_CHANGING
    # The crop box, as a plain copy.
    return {side: run['crop'][side] for side in display_section.SIDES}, None


# The position (counted from 1) of the main video among the real video tracks of a probe, and its stream. Input: ffprobe's result and
# the video number the section names. Output: (stream, position) or (None, None). Cover art is not a video track here.
def _video_at(movie, number):
    # The real video tracks, in file order.
    videos = [stream for stream in movie.get('streams', [])
              if stream.get('codec_type') == 'video' and not (stream.get('disposition') or {}).get('attached_pic')]
    # The track the section is about.
    if isinstance(number, int) and not isinstance(number, bool) and 1 <= number <= len(videos):
        # Found.
        return videos[number - 1], number
    # Not there.
    return None, None


# The crop and display size a Matroska video track states now. Input: the output path and the video number from 1. Output: a dict
# with `crop` (left, top, right, bottom, each a whole number), `size` (PixelWidth, PixelHeight), `display` ((DisplayWidth,
# DisplayHeight) or None when the file leaves them out) and `unit` (DisplayUnit). Raises ValueError for a file or value that cannot
# be read. Used both before the write (to refuse) and after it (to check).
def _mkv_state(path, number):
    # Imported here: only a Matroska file needs the reader.
    import matroska_details as mkv
    # The tracks, video ones only (TrackType 1).
    videos = [track for track in mkv.tracks(mkv.read(path)) if mkv.get(track, 'TrackType') == 1]
    # The one asked for.
    if not 1 <= number <= len(videos):
        # Not found.
        raise ValueError('The video track was not found.')
    # Its video settings.
    video = mkv.get(videos[number - 1], 'Video') or []
    # The four sides.
    crop = {side: mkv.get(video, name, 0) for side, name in MKV_ELEMENTS}
    # The stored size.
    size = (mkv.get(video, 'PixelWidth'), mkv.get(video, 'PixelHeight'))
    # The display size, when stated.
    shown = (mkv.get(video, 'DisplayWidth'), mkv.get(video, 'DisplayHeight'))
    # Every value must be a whole number (D-257).
    values = list(crop.values()) + list(size) + [value for value in shown if value is not None]
    # Check.
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in values) or None in size:
        # Unusable.
        raise ValueError('A picture setting in the file is not a whole number.')
    # The display unit (0 is pixels).
    unit = mkv.get(video, 'DisplayUnit', 0)
    # The state.
    return {'crop': crop, 'size': size, 'display': shown if None not in shown else None, 'unit': unit}


# The display size an MKV needs after a crop, when the file states one. Input: the state before and the crop. Output: (width, height)
# or None when the file states none. Raises NotWritten when the shape could not be kept exactly (a display size in other units, or one
# that would need fractions), because a wrong display size would stretch the picture.
def _kept_display(state, crop):
    # Nothing stated: the default is the cropped size, which is what is wanted.
    if state['display'] is None:
        # Leave it out.
        return None
    # Another unit (aspect ratio or centimetres): not changed here.
    if state['unit'] != 0:
        # Refuse.
        raise NotWritten('This MKV states its display size in units this app does not change, so a crop cannot be added.')
    # The shown part of the stored picture.
    width = state['size'][0] - crop['left'] - crop['right']
    # And its height.
    height = state['size'][1] - crop['top'] - crop['bottom']
    # The same share of the stated display size, exactly.
    new = (Fraction(state['display'][0]) * width / state['size'][0], Fraction(state['display'][1]) * height / state['size'][1])
    # It must be whole pixels.
    if new[0].denominator != 1 or new[1].denominator != 1 or new[0] < 1 or new[1] < 1:
        # Refuse.
        raise NotWritten('This MKV\'s display size cannot be kept exactly after the crop, so a crop cannot be added.')
    # Whole numbers.
    return int(new[0]), int(new[1])


# Write the crop into the first... named video track of a new MKV with mkvpropedit and read it back. Input: the output path, the video
# number from 1, the crop and the tools (needs `mkvpropedit`). Output: none. Raises NotWritten before any change (no tool, the file
# already has a crop, an unkept display size) and RuntimeError ("... Nothing was saved.") when the read-back differs.
def write_mkv_crop(output, number, crop, tools):
    # The tool.
    program = tools.get('mkvpropedit')
    # Without MKVToolNix there is no way to write it.
    if not program:
        # Refuse.
        raise NotWritten('MKVToolNix is not installed, so the crop cannot be written. Use Set Up Tools to install it.')
    # What the track says now.
    try:
        # Read it.
        before = _mkv_state(output, number)
    # A file that cannot be read.
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Refuse in plain words.
        raise NotWritten(f'The new file\'s video settings could not be read, so no crop was added ({error}).') from None
    # A crop already there is kept (D-105).
    if any(before['crop'].values()):
        # Refuse.
        raise NotWritten(REASON_HAS_CROP)
    # The crop must fit this picture and keep at least half of it (D-133).
    why = display_section._check_crop(crop, before['size'][0], before['size'][1])
    # Wrong.
    if why:
        # Refuse.
        raise NotWritten(f'No crop was added: {why}.')
    # The display size to keep.
    display = _kept_display(before, crop)
    # The arguments: only the new file is named.
    command = [str(program), str(output), '--edit', f'track:v{number}']
    # The four sides.
    for side, name in MKV_PROPERTIES:
        # One --set each.
        command += ['--set', f'{name}={crop[side]}']
    # The display size, when the file states one.
    if display is not None:
        # Keep the shape.
        command += ['--set', f'display-width={display[0]}', '--set', f'display-height={display[1]}']
    # Run it with no shell.
    done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    # A failed run: say so, and the file is judged by the read-back below too.
    failed = done.returncode > 1
    # Read it back with the independent reader.
    try:
        # The track now.
        after = _mkv_state(output, number)
    # Unreadable now.
    except (OSError, ValueError, KeyError, TypeError):
        # Nothing may be kept.
        raise RuntimeError('The crop could not be read back from the new file. Nothing was saved.') from None
    # What it must say now.
    wanted_display = display if display is not None else None
    # Compare everything: the crop, the stored size and the display size.
    if failed or after['crop'] != crop or after['size'] != before['size'] or after['display'] != wanted_display:
        # Differs.
        raise RuntimeError('The crop read back from the new file is not the one that was meant. Nothing was saved.')


# Write one `clap` box into the only picture description of the named video track of a new MP4 or MOV and read it back. Input: the
# output path, the video's track id, the stored (width, height) and the crop. Output: none. Raises NotWritten before any change (more
# than one picture description, a clap already there, an index not at the end of the file) and RuntimeError ("... Nothing was saved.")
# when the read-back differs or any byte outside the movie box changed.
def write_mp4_crop(output, track_id, stored, crop):
    # Imported here: only an MP4 or MOV needs them.
    import hdr_metadata
    import properties_ours
    # The crop must keep at least half of the picture (D-133).
    why = display_section._check_crop(crop, stored[0], stored[1])
    # Wrong.
    if why:
        # Refuse.
        raise NotWritten(f'No crop was added: {why}.')
    # What the track says now.
    try:
        # Its picture descriptions.
        tracks = properties_ours.mp4_stereo_tracks(output)
    # Unreadable.
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        # Refuse.
        raise NotWritten('The new file\'s picture descriptions could not be read, so no crop was added.') from None
    # The track.
    entries = (tracks.get(track_id) or {}).get('entries') or []
    # Not found.
    if not entries:
        # Refuse.
        raise NotWritten('The video track to crop was not found in the new file.')
    # Several descriptions: the crop would apply to pictures that differ (D-087, D-110).
    if len(entries) != 1:
        # Refuse.
        raise NotWritten(REASON_SHAPES)
    # A clean aperture already there is kept (D-105), even one that cannot be read.
    if entries[0].get('crop') is not None or entries[0].get('crop_box') is not None:
        # Refuse.
        raise NotWritten(REASON_HAS_CROP)
    # The stored size the description records must be the one the crop is about.
    if entries[0].get('size') != tuple(stored):
        # Refuse.
        raise NotWritten('The picture size in the new file is not the one the black bars were measured on, so no crop was added.')
    # Everything before the movie box must stay exactly as it is: remember the bytes in front of it.
    with Path(output).open('rb') as file:
        # Where the movie box starts, and whether it is last.
        import library_metadata
        offset, _, _ = library_metadata.mp4_movie_index(file)
        # The bytes in front of it.
        head = _front_digest(file, offset)
    # Write it.
    try:
        # Only the movie box changes.
        hdr_metadata.set_mp4_clap(output, {track_id: (tuple(stored), crop)})
    # The index is not at the end, or the description changed meanwhile.
    except ValueError as error:
        # Nothing was written.
        raise NotWritten(f'The crop could not be added to the new file: {error}') from None
    # Read it back with the independent reader.
    try:
        # The track again.
        again = properties_ours.mp4_stereo_tracks(output).get(track_id, {}).get('entries') or []
        # The bytes in front of the movie box.
        with Path(output).open('rb') as file:
            # The same length.
            # Compare.
            unchanged = _front_digest(file, offset) == head
    # Unreadable.
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        # Nothing may be kept.
        raise RuntimeError('The crop could not be read back from the new file. Nothing was saved.') from None
    # One description, the crop as meant, and nothing in front of the movie box touched.
    if len(again) != 1 or again[0].get('crop_box') != crop or again[0].get('size') != tuple(stored) or not unchanged:
        # Differs.
        raise RuntimeError('The crop read back from the new file is not the one that was meant. Nothing was saved.')


# _front_digest(file, count): a fingerprint of the first `count` bytes of an open file, read in 1 MiB blocks so a film of any size is
# checked with a small, fixed amount of memory. Input: a binary file object and a byte count. Output: the SHA-256 digest (bytes).
def _front_digest(file, count):
    # The running fingerprint.
    digest = hashlib.sha256()
    # From the start.
    file.seek(0)
    # Bytes still to read.
    left = count
    # One block at a time.
    while left > 0:
        # The next block.
        block = file.read(min(left, 1 << 20))
        # The file ended early.
        if not block:
            # Stop; the fingerprint then differs from a full one.
            break
        # Add it.
        digest.update(block)
        # Fewer to go.
        left -= len(block)
    # The fingerprint.
    return digest.digest()


# Why a crop cannot be written for this SOURCE file, from what can be known before the job runs (used for the queue row and the
# guide's reasons). Input: the source path, its probe and its section record (or None). Output: None when a crop may be written, else the
# plain reason. Reads the file's own crop and, for an MP4 or MOV, its picture descriptions. Never raises.
def reason_for_source(path, movie, record):
    # The stored size and length.
    stored = display_section.stored_size(movie)
    # No video.
    if stored is None:
        # Nothing to crop.
        return REASON_NONE
    # The section's answer first.
    crop, why = whole_film_crop(record, stored, display_signals._duration_ns(movie))
    # No crop to write.
    if crop is None:
        # The reason.
        return why
    # The file's own crop.
    try:
        # Container signals: an existing crop or clap.
        runs, _ = display_signals.container_signals(path, movie)
        # Present.
        if runs:
            # Kept.
            return REASON_HAS_CROP
        # MP4 and MOV: more than one picture description.
        if Path(path).suffix.lower() in ('.mp4', '.m4v', '.mov'):
            # Imported here with the MP4 reader.
            import properties_ours
            # Every video track's descriptions.
            if any(len(track['entries']) > 1 for track in properties_ours.mp4_stereo_tracks(path).values()):
                # Several shapes.
                return REASON_SHAPES
    # An unreadable file gives no reason of its own: the job will say.
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        # Nothing to say.
        return None
    # A crop may be written.
    return None


# Hide the black bars for the whole film in a NEW file. Input: the new file's path, the section record carried from the source (or
# None), the tools (ffprobe, mkvpropedit) and `report` (a function that takes one line of plain text). Output: the crop that was
# written, or None when nothing was written (the reason has been reported). Raises RuntimeError when a write did not read back as
# meant, so the caller stops and saves nothing. Never changes anything but the file it is given. `output_number` is the video's number in
# the new file when it differs from the one the notes name (an earlier video track was dropped); None means the notes' own number.
def hide_whole_film(output, record, tools, report, output_number=None):
    # Probe the new file: it decides the stored size, the length and the video track.
    try:
        # ffprobe's description.
        movie = display_section._probe(output, tools)
    # No probe.
    except (OSError, ValueError, subprocess.SubprocessError):
        # Say so; the job goes on without a crop.
        report('Bars were not hidden: the new file could not be read.')
        # Nothing written.
        return None
    # The picture size and length.
    stored = display_section.stored_size(movie)
    # Which video the section is about.
    number = output_number or (record.get('video') if isinstance(record, dict) else 1)
    # Its stream.
    stream, position = _video_at(movie, number)
    # Not there, or no size.
    if stored is None or stream is None:
        # Say so.
        report(f'Bars were not hidden: {REASON_NONE}')
        # Nothing written.
        return None
    # The stored size of THAT video (the section checks it against the first one only through `stored_size`).
    size = (stream.get('width'), stream.get('height'))
    # A video that is not the one measured.
    if size != tuple(stored):
        # Say so.
        report('Bars were not hidden: the picture size of the new file is not the one the black bars were measured on.')
        # Nothing written.
        return None
    # The decision.
    crop, why = whole_film_crop(record, size, display_signals._duration_ns(movie))
    # Nothing to write.
    if crop is None:
        # The reason, plainly.
        report(f'Bars were not hidden: {why}')
        # Done.
        return None
    # The container decides how.
    suffix = Path(output).suffix.lower()
    # Any refusal before a change.
    try:
        # Matroska.
        if suffix == '.mkv':
            # mkvpropedit and a read-back.
            write_mkv_crop(output, position, crop, tools)
        # QuickTime family.
        elif suffix in ('.mp4', '.m4v', '.mov'):
            # One clap and a read-back.
            write_mp4_crop(output, int(str(stream.get('id')), 0), size, crop)
        # Anything else holds no whole-film crop.
        else:
            # Say so.
            report(f'Bars were not hidden: {suffix or "this kind of"} files cannot hold a crop.')
            # Done.
            return None
    # A refusal: the new file is as it was.
    except NotWritten as refused:
        # Say why.
        report(f'Bars were not hidden: {refused}')
        # Nothing written.
        return None
    # An unreadable id.
    except (TypeError, ValueError):
        # Say so.
        report('Bars were not hidden: the video track could not be identified.')
        # Nothing written.
        return None
    # Written and read back.
    report('Bars hidden (whole film): the new file says to show the picture without the bars '
           f'(left {crop["left"]}, top {crop["top"]}, right {crop["right"]}, bottom {crop["bottom"]} pixels). '
           'The picture itself is not changed. FFmpeg-based players follow this; Apple\'s players ignore it.')
    # The crop.
    return crop
