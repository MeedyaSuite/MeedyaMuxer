# The rules of an optional trim in the Remux workflow (docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Pure helpers for a remux that first cuts one section: what may be trimmed, how chapters the person edited move, and
the sound allow list. Nothing here writes a file. remux_helper.run_native_job does the cutting and the remux."""
from fractions import Fraction

import chapters

TRIMMED_OUTPUTS = ('.mkv', '.mp4', '.mov')
# The job keys the person's agreements travel in, passed to the cut exactly as a join receives them (D-102, D-113).
CARRIED_AGREEMENTS = ('acceptDetailLoss', 'acceptedLosses', 'acceptedLossItems', 'allowPlainChapters')

# Sound whose packets are independent enough to cut and copy (plan section 3). Anything else is refused: an allow list,
# never a deny list, because a cut through a format nobody has checked could break it silently.
CUTTABLE_AUDIO = {'ac3', 'eac3', 'dts', 'truehd', 'mlp', 'aac', 'alac', 'flac', 'opus', 'mp3', 'mp2', 'vorbis'}
REFUSED_AUDIO = {
    'apac': 'Apple spatial audio (APAC) cannot be cut by FFmpeg, and the Apple route for it is not built yet',
    'iamf': 'IAMF sound has its own setup and pre-roll rules that this app cannot check',
    'mpegh_3d_audio': 'MPEG-H 3D Audio has its own random-access rules that this app cannot check',
    'ac4': 'AC-4 sound restarts only at its own frames, which this app cannot check',
}
REASON_END = ' Nothing was changed.'


def is_pcm(name):
    return str(name).startswith('pcm_')


def audio_refusals(movie):
    """Plain reasons a kept audio track cannot be trimmed safely, one line per track; empty when all can."""
    lines = []
    for stream in movie['streams']:
        if stream.get('codec_type') != 'audio':
            continue
        name = str(stream.get('codec_name') or 'unknown')
        number = stream['index'] + 1
        if name in REFUSED_AUDIO:
            lines.append(f'Sound track {number} ({name}): {REFUSED_AUDIO[name]}, so it cannot be cut safely yet.')
        elif name not in CUTTABLE_AUDIO and not is_pcm(name):
            lines.append(f'Sound track {number} is {name}, a kind of sound this app has not checked a cut for, so it '
                         'cannot be cut safely yet.')
    return lines


def refusals(job, extension, movie, source_suffix, in_video_inputs, whole_copy):
    """Plain reasons the whole job cannot take a trim, checked before anything is written (plan section 2.1)."""
    lines = []
    if extension not in TRIMMED_OUTPUTS:
        lines.append('A trim can be made only into MKV, MP4 or MOV in this version.')
    if job.get('overwrite') or job.get('trash_source_after_export') is True:
        lines.append('A trimmed file is always a new file, so the original is never replaced or moved to the Trash: '
                     'the part cut away would otherwise exist nowhere.')
    if job.get('package'):
        lines.append('A trim cannot be combined with a library package in this version.')
    if not in_video_inputs:
        lines.append(f'A trim needs an MKV, MP4, M4V or MOV source, not {source_suffix}.')
    if whole_copy:
        lines.append('This recording has Apple spatial audio, two-view video or timed data, which can only be copied '
                     'whole in this version, so it cannot be trimmed yet.')
    lines += audio_refusals(movie)
    return lines


def retime_chapter_document(document, seen, until):
    """The chapters a person edited, on the original's timeline, moved onto the cut section's (D-090, D-091).

    seen and until are seconds on the source's own timeline: the first picture shown and the end (None: to the end).
    The chapter in force at the start begins at zero and keeps its name; later ones move earlier; chapters after the end
    are dropped. Changes the document in place and returns it."""
    chapters.resolve_times(document, None)
    start = round(Fraction(seen) * chapters.NS)
    length = None if until is None else round((Fraction(until) - Fraction(seen)) * chapters.NS)
    limit = None if length is None else start + length

    def moved(items):
        items = sorted(items, key=lambda item: item['start'])
        before = [item for item in items if item['start'] < start]
        # A chapter that begins exactly at the cut is the first; otherwise the one in force there becomes the first.
        carried = len(before) - 1 if not any(item['start'] == start for item in items) else -1
        kept = []
        for position, item in enumerate(items):
            time, end = item['start'], item.get('end')
            if limit is not None and time >= limit:
                continue
            if time < start and not (position == carried or end is not None and end > start):
                continue
            if time < start and end is not None and end <= start:
                continue
            item['start'] = max(time - start, 0)
            if end is not None:
                item['end'] = max(min(end, limit) if limit is not None else end, start) - start
            if item.get('children'):
                item['children'] = moved(item['children'])
            kept.append(item)
        return kept

    for edition in document['editions']:
        edition['chapters'] = moved(edition['chapters'])
    return document
