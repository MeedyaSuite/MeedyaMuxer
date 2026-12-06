# Space a join needs on the drive it stages on, and the release of staging files once their checks pass.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Releasing staging files (#188, D-141) and the join's space estimate (#308, D-142).

release_staged is the only way a join deletes one of its own intermediate files before the whole staging folder is
removed. It deletes nothing but a regular file inside the folder it is given: never a link, never one of the files it
is told to keep (the sources), and never anything outside the staging folder.
"""
from dataclasses import dataclass
import logging
import os
from pathlib import Path

LOG = logging.getLogger('MacRemuxHelper')


def release_staged(path, root, keep=()):
    """Delete one intermediate file of a join. Returns True when it was deleted.

    root is the staging folder it must be inside. keep are files that must never be deleted, whatever the path says
    (a whole clip used from its start is staged as the source itself).
    """
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return False
        real, base = path.resolve(strict=True), Path(root).resolve(strict=True)
        if base not in real.parents:
            return False
        for other in keep:
            if os.path.exists(other) and os.path.samefile(real, other):
                return False
        real.unlink()
    except OSError:
        # A file that cannot be released is removed with the staging folder at the end.
        LOG.warning('A staging file could not be released early.', exc_info=True)
        return False
    return True


# A section cut from a clip is sized from the clip's average bit rate, so some room is added for a busy stretch.
TRIMMED_MARGIN = 1.1
# What a container adds around its packets (indexes, headers).
CONTAINER_OVERHEAD = 1.03
# A copy of a section, and the joined file, can be a little larger than what they are made from (setup data in the
# packets, another index).
COPY_MARGIN = 1.02
# Headers, indexes, chapter lists, logs and the check's own small files.
PAD = 64 * 1000 * 1000


@dataclass(frozen=True)
class Section:
    """What the estimate needs to know about one section of a join, in bytes."""
    size: int                  # the section as it is staged: the whole clip, or the part kept of it
    cut: bool                  # a trimmed section, which the cut writes into the staging folder
    method: str                # how it starts: 'copy', 'keyframe', 'lead_in' or 'recompress'
    needs_copy: bool = False   # copied once more before MKVToolNix appends it (setup data, start-up sound)
    extra: int = 0             # the re-compressed pictures
    rewrite: bool = False      # the cut section is written a second time (Opus pre-roll with chapters)
    layers: tuple = ()         # further staged copies, in order: paired tracks, converted sound


def _newest(section):
    """The size of the section as it stands after cutting, pairing and converting."""
    return section.layers[-1] if section.layers else section.size


def _newest_staged(section):
    """The same, where that file is in the staging folder; a whole clip left as it is, is the source itself."""
    return section.layers[-1] if section.layers else section.size if section.cut else 0


def attempt_stages(sections, quicktime, mkvtoolnix, opus):
    """[(what is being done, bytes in the staging folder at its busiest)] for one attempt at the join.

    mkvtoolnix says MKVToolNix is tried first; opus that a section cuts Opus sound, which FFmpeg's append is not
    used for. Intermediate files are counted only for as long as build_join keeps them (D-141).
    """
    stages = []
    held = 0
    for number, section in enumerate(sections, 1):
        if not section.cut:
            continue
        if section.method == 'recompress':
            # The joined video and the section, or the section's tail and the joined video, beside each other.
            working = 2 * section.size + section.extra
        else:
            working = (2 if section.rewrite else 1) * section.size
        stages.append((f'cutting section {number} of {len(sections)}', held + working))
        held += section.size
    for number, section in enumerate(sections, 1):
        for layer in section.layers:
            held += layer
            stages.append((f'pairing or converting the tracks of section {number} of {len(sections)}', held))
    joined = int(sum(map(_newest, sections)) * COPY_MARGIN)
    standing = sum(map(_newest_staged, sections))
    if mkvtoolnix:
        # FFmpeg's append, which cannot take a re-compressed start or Opus pre-roll, appends the sections as they
        # were before MKVToolNix's copies, so where it can be reached they are kept until MKVToolNix has succeeded.
        reachable = not opus and all(section.method != 'recompress' for section in sections)
        retained, after = held, held - standing
        for number, section in enumerate(sections, 1):
            if section.needs_copy and section.method != 'recompress':
                copy = int(_newest(section) * COPY_MARGIN)
                stages.append((f'preparing section {number} of {len(sections)} for MKVToolNix', retained + copy))
                retained += copy if reachable else copy - _newest_staged(section)
                after += copy
            else:
                after += _newest_staged(section)
        stages.append(('appending the sections', retained + joined))
        if reachable:
            stages.append(('appending with FFmpeg, if MKVToolNix\'s result does not pass the checks', held + 2 * joined))
            after = max(after, held)
    else:
        # FFmpeg's copy of every section and the joined file; then the joined file and its chapter rewrite.
        stages.append(('appending the sections', held + 2 * joined))
        after = held
    if quicktime:
        # The joined MKV, the export, and the export's rewrite into a web-optimised layout.
        stages.append(('writing the MP4 or MOV file', after + 3 * joined))
        stages.append(('lining up the sound of the MP4 or MOV file', after + 2 * joined))
    return stages


def estimate(attempts, quicktime, mkvtoolnix, opus):
    """(bytes needed, the stage that needs them, the size of the finished file).

    attempts lists the sections of each attempt the join can make: as chosen, then with exact starts given up one
    step at a time. An attempt's folder is removed before the next begins, so the need is the largest stage of any
    attempt, never their sum (#308).
    """
    found = []
    for number, sections in enumerate(attempts):
        for name, size in attempt_stages(sections, quicktime, mkvtoolnix, opus):
            found.append((size, name if not number else f'{name} (if the join has to be made again)'))
    needed, stage = max(found, key=lambda item: item[0])
    return needed + PAD, stage, sum(map(_newest, attempts[0]))


def trimmed_size(file_bytes, length, kept, widening=0):
    """The bytes of a section of `kept` seconds of a clip `length` seconds long. widening is how far its start moves
    back to a keyframe; two seconds more allow for where an end falls."""
    if length <= 0:
        return file_bytes
    share = min(1.0, float(max(kept, 0) + widening + 2) / float(length))
    return min(file_bytes, int(file_bytes * share * TRIMMED_MARGIN))


def volume_name(folder):
    """The drive that holds a folder, in words."""
    path = Path(folder).resolve()
    while path != path.parent and not os.path.ismount(path):
        path = path.parent
    if str(path) in ('/', '/System/Volumes/Data'):
        return 'this Mac\'s own drive'
    return f'the drive "{path.name}"'


def gigabytes(size, up=True):
    value = size / 1_000_000_000
    if value >= 10:
        return f'{int(value) + (1 if up and value != int(value) else 0)} GB'
    return f'{(int(value * 10) + (1 if up else 0)) / 10:.1f} GB'


def report(needed, stage, finished, free, folder, keyframes=None):
    """The words shown before a join starts. keyframes is the need with every section started on a keyframe."""
    drive = volume_name(folder)
    text = (f'About {gigabytes(needed)} of free space is needed on {drive} at the busiest point, while {stage}. '
            f'{gigabytes(free, up=False)} is free. The finished file will be about {gigabytes(finished)}.')
    if free >= needed:
        return 'Space for this join: ' + text[0].lower() + text[1:]
    helps = ['choose a folder on a drive with more space under Save to']
    if keyframes is not None and keyframes < needed:
        helps.append(f'start every section on a keyframe (Preview and Trim, Start method), which needs about '
                     f'{gigabytes(keyframes)}')
    return ('Not enough free space beside the destination. ' + text + ' What helps: ' + '; or '.join(helps)
            + '. Nothing was joined and your files are unchanged.')
