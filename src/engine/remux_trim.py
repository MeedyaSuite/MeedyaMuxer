# The rules of an optional trim in the Remux workflow (docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: remux_helper.py calls refusals() before a trim job starts (and raises with REASON_END appended when
# there are reasons), uses CARRIED_AGREEMENTS to pass the person's earlier agreements to the cutting step, and calls
# retime_chapter_document() to move edited chapters onto the trimmed file's timeline. The rules follow the plan in
# docs/plans/remux-trim.md.
"""Pure helpers for a remux that first cuts one section: what may be trimmed, how chapters the person edited move, and
the sound allow list. Nothing here writes a file. remux_helper.run_native_job does the cutting and the remux."""
# Fraction: exact rational arithmetic, so seconds like 1/3 do not pick up floating-point error (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction

# chapters: the chapter document model (editions, chapters, resolve_times) and NS, nanoseconds per second.
import chapters
# is_dts_uhd names DTS:X Profile 2 / DTS-UHD streams, which have no FFmpeg codec name (D-310).
from dts_variant import is_dts_uhd

# The output file types a trim can produce in this version.
TRIMMED_OUTPUTS = ('.mkv', '.mp4', '.mov')
# The job keys the person's agreements travel in, passed to the cut exactly as a join receives them (D-102, D-113).
# Job fields copied into the cut step unchanged: whether detail loss and listed losses were accepted, and whether plain chapters are allowed.
CARRIED_AGREEMENTS = ('acceptDetailLoss', 'acceptedLosses', 'acceptedLossItems', 'allowPlainChapters')

# Sound whose packets are independent enough to cut and copy (plan section 3). Anything else is refused: an allow list,
# never a deny list, because a cut through a format nobody has checked could break it silently.
# Audio codec names (FFmpeg codec_name values) known to be safe to cut and copy. PCM is handled separately by is_pcm.
CUTTABLE_AUDIO = {'ac3', 'eac3', 'dts', 'truehd', 'mlp', 'aac', 'alac', 'flac', 'opus', 'mp3', 'mp2', 'vorbis'}
# Codecs with a known reason they cannot be cut, and the sentence shown for each. Used in audio_refusals.
REFUSED_AUDIO = {
    'apac': 'Apple spatial audio (APAC) cannot be cut by FFmpeg, and the Apple route for it is not built yet',
    'iamf': 'IAMF sound has its own setup and pre-roll rules that this app cannot check',
    'mpegh_3d_audio': 'MPEG-H 3D Audio has its own random-access rules that this app cannot check',
    'ac4': 'AC-4 sound restarts only at its own frames, which this app cannot check',
}
# Appended after the joined refusal reasons so the person knows the job stopped before changing anything.
REASON_END = ' Nothing was changed.'


# True when an FFmpeg codec name is a PCM (uncompressed) kind such as pcm_s16le, which can be cut anywhere. Input: the name (any type). Output: bool.
def is_pcm(name):
    # str() makes a missing (None) name safe; startswith checks the prefix.
    return str(name).startswith('pcm_')


# List the audio tracks that stop a trim. Input: movie, the ffprobe-style dict with a "streams" list. Output: a list
# of sentences, one per blocking track (empty when all audio is fine). Track numbers shown are 1-based.
def audio_refusals(movie):
    """Plain reasons a kept audio track cannot be trimmed safely, one line per track; empty when all can."""
    # Collected sentences.
    lines = []
    # Every stream in the file.
    for stream in movie['streams']:
        # Video, subtitles and data do not matter here.
        if stream.get('codec_type') != 'audio':
            # Next stream.
            continue
        # Codec name, or the word "unknown" when probe gave none.
        name = str(stream.get('codec_name') or 'unknown')
        # Streams count from 0 in the probe; people count from 1.
        number = stream['index'] + 1
        # DTS:X Profile 2 (DTS-UHD) has no FFmpeg codec name, so it is named by its tag instead of "unknown" (D-310).
        if is_dts_uhd(stream):
            # Sentence naming the track and the reason.
            lines.append(f'Sound track {number} is DTS:X Profile 2 (DTS-UHD), which FFmpeg cannot copy safely, so it cannot be cut.')
        # A codec with its own stated reason.
        elif name in REFUSED_AUDIO:
            # Sentence naming the track and the reason.
            lines.append(f'Sound track {number} ({name}): {REFUSED_AUDIO[name]}, so it cannot be cut safely yet.')
        # Anything not on the allow list and not PCM is refused, because an unchecked cut could break it silently.
        elif name not in CUTTABLE_AUDIO and not is_pcm(name):
            # Sentence for an unknown kind (the second line of text is part of the same message).
            lines.append(f'Sound track {number} is {name}, a kind of sound this app has not checked a cut for, so it '
                         'cannot be cut safely yet.')
    # An empty list means every audio track can be cut.
    return lines


# Collect every reason the whole job cannot be trimmed, before anything is written (plan section 2.1).
# Inputs: job (the job dict from the app); extension (output file extension with dot); movie (probe dict);
# source_suffix (source file extension, for the message); in_video_inputs (True when the source is a supported
# container); whole_copy (True when the recording has content that can only be copied whole). Output: a list of
# sentences; empty means the trim may go ahead.
def refusals(job, extension, movie, source_suffix, in_video_inputs, whole_copy):
    """Plain reasons the whole job cannot take a trim, checked before anything is written (plan section 2.1)."""
    # Collected sentences.
    lines = []
    # Only MKV, MP4 and MOV outputs can be trimmed.
    if extension not in TRIMMED_OUTPUTS:
        # Say which outputs work.
        lines.append('A trim can be made only into MKV, MP4 or MOV in this version.')
    # A trim removes material, so replacing or trashing the original would lose the cut-away part for good.
    if job.get('overwrite') or job.get('trash_source_after_export') is True:
        # Explain why (the next line of text continues this message).
        lines.append('A trimmed file is always a new file, so the original is never replaced or moved to the Trash: '
                     'the part cut away would otherwise exist nowhere.')
    # Library packages are not supported together with a trim yet.
    if job.get('package'):
        # Say so.
        lines.append('A trim cannot be combined with a library package in this version.')
    # The source must be MKV, MP4, M4V or MOV.
    if not in_video_inputs:
        # Name the source type that was refused.
        lines.append(f'A trim needs an MKV, MP4, M4V or MOV source, not {source_suffix}.')
    # Apple spatial audio, two-view video and timed data can only be copied whole today.
    if whole_copy:
        # Explain (continued on the next line).
        lines.append('This recording has Apple spatial audio, two-view video or timed data, which can only be copied '
                     'whole in this version, so it cannot be trimmed yet.')
    # Add the per-track audio reasons.
    lines += audio_refusals(movie)
    # Empty when nothing blocks the trim.
    return lines


# Move edited chapters onto the timeline of the cut section. Inputs and rules are in the docstring below. Details worth
# knowing: times are held as integer nanoseconds (chapters.NS per second); the chapter in force at the cut start is
# kept as the first chapter, starting at zero, even though it began earlier; chapters that start at or after the end are
# dropped; end times are clamped to the section. Operates recursively on nested chapters (children).
def retime_chapter_document(document, seen, until):
    """The chapters a person edited, on the original's timeline, moved onto the cut section's (D-090, D-091).

    seen and until are seconds on the source's own timeline: the first picture shown and the end (None: to the end).
    The chapter in force at the start begins at zero and keeps its name; later ones move earlier; chapters after the end
    are dropped. Changes the document in place and returns it."""
    # Fill in any chapter start or end times that were given indirectly, so every chapter has numeric times.
    chapters.resolve_times(document, None)
    # Cut start in nanoseconds. Fraction(seen) turns the seconds value into an exact fraction first so rounding happens once.
    start = round(Fraction(seen) * chapters.NS)
    # Length of the section in nanoseconds, or None for "to the end of the source".
    length = None if until is None else round((Fraction(until) - Fraction(seen)) * chapters.NS)
    # Absolute end of the section on the source timeline, or None.
    limit = None if length is None else start + length

    # Re-time one list of sibling chapters (recursively for children). Input: chapter dicts with start and optional end.
    # Output: the kept chapters with times relative to the cut start; the list may be shorter.
    def moved(items):
        # Work in time order so "the chapter before the cut" is the last earlier one.
        items = sorted(items, key=lambda item: item['start'])
        # Chapters that start before the cut.
        before = [item for item in items if item['start'] < start]
        # A chapter that begins exactly at the cut is the first; otherwise the one in force there becomes the first.
        # Position of the chapter in force at the cut start, which will be carried over. If a chapter starts exactly at the cut there is no need, so -1.
        # (len(before) - 1 is -1 too when nothing starts before the cut.)
        carried = len(before) - 1 if not any(item['start'] == start for item in items) else -1
        # Chapters that survive.
        kept = []
        # enumerate gives each chapter its position so the carried one can be recognised.
        for position, item in enumerate(items):
            # Start and end of this chapter on the source timeline (end may be None).
            time, end = item['start'], item.get('end')
            # Starts at or after the end of the section.
            if limit is not None and time >= limit:
                # Drop it.
                continue
            # Starts before the cut: keep it only if it is the carried chapter or it ends after the cut start.
            if time < start and not (position == carried or end is not None and end > start):
                # Drop it.
                continue
            # An earlier chapter that also ended before the cut is dropped, even if it was the carried one.
            if time < start and end is not None and end <= start:
                # Drop it.
                continue
            # Move earlier by the cut start; the carried chapter would be negative, so clamp to zero.
            item['start'] = max(time - start, 0)
            # Only chapters with an explicit end have one to move.
            if end is not None:
                # Clamp the end to the section's end, never before the start, then shift.
                item['end'] = max(min(end, limit) if limit is not None else end, start) - start
            # Nested chapters move by the same rules.
            if item.get('children'):
                # Recurse.
                item['children'] = moved(item['children'])
            # Keep this chapter.
            kept.append(item)
        # The re-timed siblings.
        return kept

    # A chapter document can hold several editions (alternative chapter sets); each is re-timed on its own.
    for edition in document['editions']:
        # Replace the list with the re-timed one.
        edition['chapters'] = moved(edition['chapters'])
    # The same dict that was passed in, changed in place.
    return document
