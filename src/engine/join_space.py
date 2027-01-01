# Space a join needs on the drive it stages on, and the release of staging files once their checks pass.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: build_join in src/engine/remux_helper.py calls `release_staged` each time an intermediate file has passed its
# checks, and calls `estimate`, `trimmed_size` and `report` before a join starts so that a join that cannot fit on the
# drive is refused with a plain message instead of failing half way. The sizes here are estimates in bytes (decimal,
# 1 GB = 1,000,000,000 bytes), built from the stages the join goes through, not measured while it runs.
"""Releasing staging files (#188, D-141) and the join's space estimate (#308, D-142).

release_staged is the only way a join deletes one of its own intermediate files before the whole staging folder is
removed. It deletes nothing but a regular file inside the folder it is given: never a link, never one of the files it
is told to keep (the sources), and never anything outside the staging folder.
"""
# dataclass generates __init__ and comparison methods from the annotated fields (https://docs.python.org/3/library/dataclasses.html).
from dataclasses import dataclass
# logging writes the warning when an early release fails (https://docs.python.org/3/library/logging.html).
import logging
# os gives exists, samefile and ismount (https://docs.python.org/3/library/os.html).
import os
# Path gives resolve, is_file, unlink and parents (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# The app-wide logger; the name is shared with the other modules so the Run Log gets the line.
LOG = logging.getLogger('MacRemuxHelper')
# Bytes left for the Mac itself when counting space macOS can clear (D-633).
KEEP_BACK = 15 * 1000 * 1000 * 1000


# A join's need is rounded up to a multiple of this, as a buffer (D-636).
ROUND_NEED_TO = 5 * 1000 * 1000 * 1000


# The figure a join shows and asks for: rounded up to the next 5 GB. Input and output: bytes. A need under 5 GB is left
# exact, so a tiny join is not refused on a small drive.
def rounded_need(size):
    if size < ROUND_NEED_TO:
        return size
    return -(-size // ROUND_NEED_TO) * ROUND_NEED_TO


# Deletes one intermediate file of a join, but only when it is safe. Inputs: path the file, root the staging folder it must
# be inside, keep files that must survive (the sources). Output: True if deleted, False if skipped or if deleting failed.
# Side effect: unlinks one file. Never raises for file-system errors (they are logged), so a failed early release cannot stop a join.
def release_staged(path, root, keep=()):
    """Delete one intermediate file of a join. Returns True when it was deleted.

    root is the staging folder it must be inside. keep are files that must never be deleted, whatever the path says
    (a whole clip used from its start is staged as the source itself).
    """
    # Accept a str or a Path.
    path = Path(path)
    # Any file-system error below is caught at the bottom.
    try:
        # Never touch a link (it could point outside staging) or anything that is not an ordinary file (also covers "already gone").
        if path.is_symlink() or not path.is_file():
            # Skipped.
            return False
        # resolve(strict=True) follows links and raises if a part is missing; this gives the real file and the real staging folder.
        real, base = path.resolve(strict=True), Path(root).resolve(strict=True)
        # The staging folder must be one of the real file's parent folders: a file elsewhere is never deleted.
        if base not in real.parents:
            # Skipped.
            return False
        # A whole clip used from its start is staged as the source itself, so the sources are protected here.
        for other in keep:
            # samefile compares the underlying file (device and inode), so a hard link or another spelling of the path still matches.
            if os.path.exists(other) and os.path.samefile(real, other):
                # Skipped: this is a source.
                return False
        # All checks passed: delete the file.
        real.unlink()
    # Catches only OS errors (permissions, a race with another delete).
    except OSError:
        # A file that cannot be released is removed with the staging folder at the end.
        # Warn, with the traceback, but carry on.
        LOG.warning('A staging file could not be released early.', exc_info=True)
        # Report "not released".
        return False
    # Released.
    return True


# Size estimate constants. TRIMMED_MARGIN is 10 percent extra.
# A section cut from a clip is sized from the clip's average bit rate, so some room is added for a busy stretch.
TRIMMED_MARGIN = 1.1
# CONTAINER_OVERHEAD is 3 percent extra.
# What a container adds around its packets (indexes, headers).
CONTAINER_OVERHEAD = 1.03
# COPY_MARGIN is 2 percent extra.
# A copy of a section, and the joined file, can be a little larger than what they are made from (setup data in the
# packets, another index).
COPY_MARGIN = 1.02
# PAD is 64 MB (decimal) added once to the whole estimate.
# Headers, indexes, chapter lists, logs and the check's own small files.
PAD = 64 * 1000 * 1000


# One section of a join, as the size estimate sees it. Frozen so a Section cannot change while the stages are being worked out.
# The fields are all sizes in bytes or flags describing how the section is cut; the trailing note on each says more.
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
    direct: bool = False       # FFmpeg's append reads the section's final form as it is, with no copy of its own


# Size of a section's final staged form, or of the section itself when nothing more was staged. Input: a Section. Output: bytes.
def _newest(section):
    """The size of the section as it stands after cutting, pairing and converting."""
    # The last layer is the most recent copy; with no layers, the section's own size.
    return section.layers[-1] if section.layers else section.size


# Like `_newest`, but counts only what really sits in the staging folder: an uncut clip is the source file, so it counts 0.
def _newest_staged(section):
    """The same, where that file is in the staging folder; a whole clip left as it is, is the source itself."""
    # Conditional expression chain: last layer if any, else the size if the section was cut, else 0.
    return section.layers[-1] if section.layers else section.size if section.cut else 0


# Lists, for ONE attempt at the join, each stage and the most bytes the staging folder holds during it. Inputs: sections is
# a list of Section; quicktime is True when an MP4 or MOV is also written; mkvtoolnix and opus are as in the docstring.
# Output: list of (words for the stage, bytes). The caller takes the largest. Pure arithmetic: nothing is read from disk.
def attempt_stages(sections, quicktime, mkvtoolnix, opus, fallback=True, extras=()):
    """[(what is being done, bytes in the staging folder at its busiest)] for one attempt at the join.

    mkvtoolnix says MKVToolNix is tried first; opus that a section cuts Opus sound, which FFmpeg's append is not
    used for. Intermediate files are counted only for as long as build_join keeps them (D-141).
    """
    # Result list of (stage name, bytes).
    stages = []
    # Bytes of staged files kept so far (earlier cut sections stay until the join finishes with them).
    held = 0
    # Number the sections from 1 for the messages.
    for number, section in enumerate(sections, 1):
        # A section that is not cut is the source file itself and needs no staging space.
        if not section.cut:
            # Next section.
            continue
        # Re-compressed starts need the most room.
        if section.method == 'recompress':
            # The joined video and the section, or the section's tail and the joined video, beside each other.
            # 2 x size plus the re-compressed pictures.
            working = 2 * section.size + section.extra
        else:
            # A section normally needs its own size while being cut; twice that when the cut is written a second time.
            working = (2 if section.rewrite else 1) * section.size
        # Peak during this cut is what is already held plus the working space.
        stages.append((f'cutting section {number} of {len(sections)}', held + working))
        # After the cut the section stays staged.
        held += section.size
    # Second pass: files made by pairing tracks or converting sound.
    for number, section in enumerate(sections, 1):
        # Each further copy is a separate staged file.
        for layer in section.layers:
            # It stays in staging, so it adds to the held total.
            held += layer
            # Peak at the moment this copy exists.
            stages.append((f'pairing or converting the tracks of section {number} of {len(sections)}', held))
    # Estimated size of the joined file: the newest form of every section, plus a little.
    joined = int(sum(map(_newest, sections)) * COPY_MARGIN)
    # Bytes of section files that will stand in staging when the sections are appended.
    standing = sum(map(_newest_staged, sections))
    # FFmpeg's append copies each section it cannot read as it is, beside the joined file.
    unreadable = int(sum(_newest(section) for section in sections if not section.direct) * COPY_MARGIN)
    # Putting the clips' chapters back by copying ('chapters') writes the joined file once more, on FFmpeg's route only.
    again = joined if 'chapters' in extras else 0
    # Only when MKVToolNix is the joiner.
    if mkvtoolnix:
        # FFmpeg's append, which cannot take a re-compressed start or Opus pre-roll, appends the sections as they
        # were before MKVToolNix's copies, so where it can be reached they are kept until MKVToolNix has succeeded.
        # FFmpeg's append can be used as a fallback only without Opus cuts and without any re-compressed start.
        reachable = not opus and all(section.method != 'recompress' for section in sections)
        # fallback=False sizes only the usual way of joining (D-635); the room for FFmpeg's is asked for if it comes to it.
        # retained: bytes held while MKVToolNix runs; after: bytes the staging folder holds once the sections have been consumed.
        retained, after = held, held - standing
        # One pass per section.
        for number, section in enumerate(sections, 1):
            # Some sections must be copied once more before MKVToolNix can append them.
            if section.needs_copy and section.method != 'recompress':
                # Size of that extra copy, with its margin.
                copy = int(_newest(section) * COPY_MARGIN)
                # Peak while that copy exists.
                stages.append((f'preparing section {number} of {len(sections)} for MKVToolNix', retained + copy))
                # When a fallback is possible the original is kept as well, otherwise its staged file is released as the copy is made.
                retained += copy if reachable else copy - _newest_staged(section)
                # The copy counts toward what remains.
                after += copy
            else:
                # No extra copy: the section's own staged file remains.
                after += _newest_staged(section)
        # MKVToolNix writes the joined file while the sections are still held.
        stages.append(('appending the sections', retained + joined))
        # FFmpeg's append can be used as a fallback only in this case.
        if reachable and fallback:
            # Fallback: the sections, FFmpeg's copies of those it cannot read as they are, and the joined file.
            stages.append(('appending with FFmpeg, if MKVToolNix\'s result does not pass the checks',
                           held + unreadable + joined + again))
            # The larger of the two figures is what remains.
            after = max(after, held)
    else:
        # FFmpeg's copies, where it needs any, and the joined file; then the joined file's chapter rewrite.
        stages.append(('appending the sections', held + unreadable + joined + again))
        # Only the sections remain.
        after = held
    # Each section's own picture shape is written into a second copy of the joined file.
    if 'shapes' in extras:
        stages.append(('keeping each clip\'s picture shape', after + 2 * joined))
    # 24-bit, 32-bit and float sound is stored as ALAC or FLAC in a second copy of the finished file (D-603).
    if 'deep' in extras:
        stages.append(('storing the sound as ALAC or FLAC', after + 2 * joined))
    # Only when the output is an MP4 or MOV file.
    if quicktime:
        # The joined MKV and the export. The export is not rewritten for web use here: the join's last step does that.
        stages.append(('writing the MP4 or MOV file', after + 2 * joined))
        # Peak while the sound of that file is lined up.
        stages.append(('lining up the sound of the MP4 or MOV file', after + 2 * joined))
    # Hand the stages back.
    return stages


# The need for a whole join. Inputs: attempts is a list of section lists (first the join as chosen, then fall-backs); other
# arguments as in `attempt_stages`. Output: (bytes needed including PAD, name of the stage that needs them, size of the finished file).
def estimate(attempts, quicktime, mkvtoolnix, opus, fallback=True, extras=()):
    """(bytes needed, the stage that needs them, the size of the finished file).

    attempts lists the sections of each attempt the join can make: as chosen, then with exact starts given up one
    step at a time. An attempt's folder is removed before the next begins, so the need is the largest stage of any
    attempt, never their sum (#308).
    """
    # Every (peak bytes, stage name) over all attempts.
    found = []
    # Attempt 0 is the join as chosen; later ones are fall-backs.
    for number, sections in enumerate(attempts):
        # Each stage of this attempt.
        for name, size in attempt_stages(sections, quicktime, mkvtoolnix, opus, fallback, extras):
            # Fall-back attempts get a suffix so the message says the need arises only if the join is made again.
            found.append((size, name if not number else f'{name} (if the join has to be made again)'))
    # The largest peak wins: max with a key function compares only the byte figure.
    needed, stage = max(found, key=lambda item: item[0])
    # Add the fixed padding; the finished size is that of the first (chosen) attempt.
    return needed + PAD, stage, sum(map(_newest, attempts[0]))


# Estimates the bytes of a trimmed section from the clip's average rate. Inputs: file_bytes size of the whole clip, length
# its duration in seconds, kept seconds wanted, widening seconds the start moves back to a keyframe. Output: bytes, never more than the clip.
def trimmed_size(file_bytes, length, kept, widening=0):
    """The bytes of a section of `kept` seconds of a clip `length` seconds long. widening is how far its start moves
    back to a keyframe; two seconds more allow for where an end falls."""
    # Unknown or zero duration: assume the whole clip.
    if length <= 0:
        # Whole file size.
        return file_bytes
    # Fraction of the clip kept, plus the two seconds of slack, capped at 1.0 (a share above one would exceed the clip).
    share = min(1.0, float(max(kept, 0) + widening + 2) / float(length))
    # Share of the file with the busy-stretch margin, never above the file itself.
    return min(file_bytes, int(file_bytes * share * TRIMMED_MARGIN))


# Names the drive that holds a folder, for the space message. Input: a folder path. Output: words such as 'this Mac's own drive' or 'the drive "Name"'.
def volume_name(folder):
    """The drive that holds a folder, in words."""
    # Real path with links followed.
    path = Path(folder).resolve()
    # Walk up until a mount point is reached (or the root, whose parent is itself).
    while path != path.parent and not os.path.ismount(path):
        # One folder up.
        path = path.parent
    # The boot drive appears as / and as the Data volume on current macOS; both mean the Mac's own drive.
    if str(path) in ('/', '/System/Volumes/Data'):
        # Friendly wording.
        return 'this Mac\'s own drive'
    # Otherwise the mount point's folder name is the drive's name.
    return f'the drive "{path.name}"'


# Formats a byte count as GB (decimal). Input: size in bytes; up=True rounds up (for "needed"), False rounds down (for "free"). Output: text such as '12 GB' or '3.4 GB'.
# Rounding up for needs and down for free space keeps the message on the safe side.
def gigabytes(size, up=True):
    # Convert bytes to decimal gigabytes.
    value = size / 1_000_000_000
    # From 10 GB up show whole numbers.
    if value >= 10:
        # Round down with int(); add one only when rounding up and the value was not already whole.
        return f'{int(value) + (1 if up and value != int(value) else 0)} GB'
    # Under 10 GB show one decimal place, counted in whole tenths of a gigabyte (100,000,000 bytes) with integer arithmetic so a float error cannot nudge an exact tenth (#440).
    # Rounding up uses ceiling division, so 2.0 GB stays 2.0 and one byte more becomes 2.1; rounding down uses floor division.
    tenths = -(-size // 100_000_000) if up else size // 100_000_000
    # Show the tenths with one decimal place.
    return f'{tenths / 10:.1f} GB'


# The message when the usual way of joining fits and the other ways would not (D-635). Inputs as for `report`: usual is the
# bytes the usual way needs, most what the other ways can need. Output: the text.
def report_usual(usual, most, finished, free, folder, expected=0):
    free_words = f'{gigabytes(free, up=False)} is free'
    if free < usual and expected > KEEP_BACK:
        free_words += (f' now, and macOS expects to clear about {gigabytes(expected, up=False)} more when it is needed (old '
                       'local backup snapshots, caches, and local copies of files that are also in iCloud)')
    return (f'Space for this join: about {gigabytes(usual)} of free space is needed on {volume_name(folder)} for the usual '
            f'way of joining, and {free_words}. If that does not pass its checks, the other ways of joining need up to about '
            f'{gigabytes(most)}. Unless more space is free by then, the join stops there, removes its unfinished files and '
            f'leaves your files unchanged. The finished file will be about {gigabytes(finished)}.')


# Builds the message shown before a join starts. Inputs: needed, finished, free in bytes, stage the stage name, folder the destination folder,
# keyframes the need if every section started on a keyframe (None if not known). Output: the text. If space is enough it is a note, otherwise a refusal with what could help.
def report(needed, stage, finished, free, folder, keyframes=None, expected=0, allowed=False):
    """The words shown before a join starts. keyframes is the need with every section started on a keyframe.
    allowed says the join goes ahead even if the figures read now are lower than when it was let in."""
    # Name of the drive in words.
    drive = volume_name(folder)
    # What may be counted on: free now, or free plus what macOS can clear less what is kept back (D-633).
    usable = max(free, free + expected - KEEP_BACK) if expected else free
    enough = allowed or usable >= needed
    # The free space in words; what macOS can clear is said only when it matters.
    free_words = f'{gigabytes(free, up=False)} is free.'
    # Clearable space counts for nothing until there is more of it than is kept back, so it is not mentioned before that.
    if free < needed and expected > KEEP_BACK:
        free_words = (f'{gigabytes(free, up=False)} is free now, and macOS expects to clear about '
                      f'{gigabytes(expected, up=False)} more when it is needed')
        free_words += (' (old local backup snapshots, caches, and local copies of files that are also in iCloud, which '
                       'download again when opened).' if enough
                       else f', but {gigabytes(KEEP_BACK)} is kept free for the Mac itself.')
    # Shared sentence (needed, busiest stage, free space, finished size); adjacent f-strings join into one.
    text = (f'About {gigabytes(needed)} of free space is needed on {drive} at the busiest point, while {stage}. '
            f'{free_words} The finished file will be about {gigabytes(finished)}.')
    # Enough only with clearing: say what happens if it does not come in time.
    if free < needed and enough:
        text += (' If it does not clear enough in time, the join stops, removes its unfinished files and leaves your '
                 'files unchanged.')
    # Enough space: just a note.
    if enough:
        # Lower-case the first letter so the sentence continues after the label.
        return 'Space for this join: ' + text[0].lower() + text[1:]
    # Suggestions for the user, built up below.
    helps = ['choose a folder on a drive with more space under Save to']
    # Offer the keyframe option only when it would really need less.
    if keyframes is not None and keyframes < needed:
        # Add that suggestion with its figure.
        helps.append(f'start every section on a keyframe (Preview and Trim, Start method), which needs about '
                     f'{gigabytes(keyframes)}')
    # Refusal wording; the last sentence promises nothing was changed.
    return ('Not enough free space beside the destination. ' + text + ' What helps: ' + '; or '.join(helps)
            + '. Nothing was joined and your files are unchanged.')
