# Save changed chapters into a staged copy of a file, check it, and hand it to the worker to replace the original.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Packages C3 to C5 of docs/plans/chapter-editor-and-release-items.md, section 6.4 (D-119, D-120, D-121).

Nothing here ever opens the original for writing. Every format works the same way:

1. `staged_copy` makes a copy in the staging folder, beside the file: an instant clone on APFS, else a full copy after
   a check that the volume has room (file size x 1.02 + 256 MB). If there is no room the save is refused with the
   amounts; it never falls back to editing in place.
2. A format function changes the copy only (MKV: `mkvpropedit`; MP4 and MOV: the index; sound files: FFmpeg).
3. The copy is checked against the original: the new chapters equal the intended ones, and everything else is unchanged.
4. The caller (`remux_helper.save_chapters`) replaces the original with the verified copy through the same route as
   Metadata Save Changes (`trash_original_and_publish`), after the revision of the original has been checked again.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import chapter_files
import chapters
import library_metadata as library
import safe_xml

EXTRA_FRACTION = 0.02
EXTRA_BYTES = 256 * 1024 * 1024
ORDERED_TAGS = ('EditionEntry', 'ChapterAtom', 'ChapterDisplay', 'EditionDisplay')


def gigabytes(size):
    return f'{size / 1e9:.1f} GB'


def needed_space(size):
    return int(size * (1 + EXTRA_FRACTION)) + EXTRA_BYTES


revision = chapter_files.revision


def clone(source, target):
    """An APFS clone (no extra space), or False when the volume cannot make one."""
    result = subprocess.run(['/bin/cp', '-c', '-p', str(source), str(target)], capture_output=True)
    if result.returncode:
        Path(target).unlink(missing_ok=True)
        return False
    return True


def staged_copy(source, folder, free_bytes=None, say=None):
    """A copy of source named like it inside folder. Refuses, before writing anything, when a full copy would not
    fit. Returns the staged path."""
    source, target = Path(source), Path(folder) / Path(source).name
    if clone(source, target):
        return target
    size = source.stat().st_size
    needed = needed_space(size)
    free = free_bytes if free_bytes is not None else shutil.disk_usage(folder).free
    if free < needed:
        raise ValueError(f'There is not enough room to edit this file safely: it needs {gigabytes(needed)} free on '
                         f'this drive and {gigabytes(free)} is free. Nothing was changed.')
    if say:
        say('Making a full copy to edit (this drive cannot clone files)…')
    try:
        shutil.copyfile(source, target)
    except OSError as error:
        target.unlink(missing_ok=True)
        if error.errno == 27:
            raise ValueError('This drive cannot hold a file over 4 GB (it is formatted as FAT32), so a copy to edit '
                             'cannot be made. Nothing was changed.') from None
        raise
    library.copy_file_attributes(source, target)
    return target


def run_tool(arguments, allowed=(0,)):
    result = subprocess.run(list(map(str, arguments)), capture_output=True)
    if result.returncode not in allowed:
        message = (result.stdout + result.stderr).decode(errors='replace').strip()
        raise ValueError(f'{Path(str(arguments[0])).name} could not do this: {message[-400:]}')
    return result


def packet_digest(path, tools):
    """One digest of every packet (its time, size and bytes) of every picture, sound and subtitle track, in one pass."""
    process = subprocess.Popen([tools['ffmpeg'], '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v?', '-map',
                                '0:a?', '-map', '0:s?', '-c', 'copy', '-f', 'framemd5', '-'], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    digest = hashlib.sha256()
    with process.stdout:
        for line in process.stdout:
            if not line.startswith(b'#'):
                digest.update(line)
    if process.wait():
        raise ValueError('The packets of the file could not be read to check the copy.')
    return digest.hexdigest()


# What a WebM file cannot hold (measured with mkvpropedit 103.0: it writes none of these, and leaves out an English
# language element because English is the default): both sides are compared without them.
WEBM_DROPPED = {'EditionUID', 'EditionFlagDefault', 'EditionFlagHidden', 'EditionFlagOrdered', 'ChapterFlagHidden',
                'ChapterFlagEnabled', 'ChapLanguageIETF', 'EditionDisplay'}


def _canonical(element, webm=False):
    def kept(child):
        if child.tag == 'ChapLanguageIETF' and (child.text or '').strip() == 'und':
            return False
        if webm and (child.tag in WEBM_DROPPED or (child.tag == 'ChapterLanguage' and (child.text or '').strip() == 'eng')):
            return False
        return True
    others = sorted(_canonical(child, webm) for child in element if child.tag not in ORDERED_TAGS and kept(child))
    ordered = [_canonical(child, webm) for child in element if child.tag in ORDERED_TAGS and kept(child)]
    return (element.tag, (element.text or '').strip(), tuple(others), tuple(ordered))


# ---------------------------------------------------------------- MKV and WebM (package C3)

def identification(path, tools):
    """The track, attachment and tag lists of a Matroska file, without what a chapter edit is meant to change."""
    data = json.loads(run_tool([tools['mkvmerge'], '-J', path]).stdout)
    data.pop('file_name', None)
    data.pop('chapters', None)
    return data


def stage_matroska(source, staged, document, tools, say=None, webm=False):
    """Write `document` as the chapters of the staged copy with mkvpropedit and check it. Raises ValueError."""
    say = say or (lambda text: None)
    chapters.fill_uids(document)
    intended = chapters.to_matroska_xml(document)
    before = identification(staged, tools)
    if document['editions']:
        xml = Path(staged).parent / 'chapters.xml'
        xml.write_text(chapters.export_xml(document), encoding='utf-8')
        argument = str(xml)
    else:
        argument = ''
    say('Writing the chapters into the copy…')
    result = run_tool([tools['mkvpropedit'], staged, '--chapters', argument], allowed=(0, 1))
    if result.returncode == 1:
        say('MKVToolNix said: ' + result.stdout.decode(errors='replace').strip()[-300:])
    say('Checking the chapters in the copy…')
    written = run_tool([tools['mkvextract'], staged, 'chapters', '-']).stdout.removeprefix(b'\xef\xbb\xbf').strip()
    if document['editions']:
        if not written or _canonical(safe_xml.fromstring(written), webm) != _canonical(intended, webm):
            raise ValueError('The chapters written into the copy are not the chapters that were asked for. '
                             'Nothing was changed.')
    elif written:
        raise ValueError('The chapters could not be removed from the copy. Nothing was changed.')
    if identification(staged, tools) != before:
        raise ValueError('The tracks, tags or attachments of the copy changed. Nothing was changed.')
    say('Checking every packet of the copy against the original…')
    if packet_digest(staged, tools) != packet_digest(source, tools):
        raise ValueError('The pictures or sound of the copy differ from the original. Nothing was changed.')
    return staged


def prepare(job, tools):
    """The document, resolved to nanoseconds and checked, with the file's facts. Refuses when the checks find an error.

    Returns (document, info, kind). job: {'source', 'document'}.
    """
    source = Path(job['source'])
    kind = chapter_files.family(source)
    info = chapter_files.probe_summary(source, tools)
    document = job['document']
    chapter_files.validate_shape(document)
    frames, _ = chapter_files._resolver(source, tools, info)
    chapters.resolve_times(document, frames)
    chapters.fill_uids(document)  # a chapter or set made in the editor has none yet
    errors = chapters.blocking(chapters.check(document, kind, info['duration'], info['frameNs']))
    if errors:
        more = f' (and {len(errors) - 1} more)' if len(errors) > 1 else ''
        raise ValueError(f'The chapters have a problem that must be fixed before saving: {errors[0]["message"]}{more}')
    return document, info, kind


def stage(source, folder, document, kind, tools, say=None, free_bytes=None):
    """The verified staged copy for any format. Raises ValueError (or another error) and leaves nothing published."""
    staged = staged_copy(source, folder, free_bytes, say)
    if kind in ('mkv', 'webm'):
        return stage_matroska(source, staged, document, tools, say, kind == 'webm')
    raise ValueError('Saving chapters in this kind of file is not available yet.')
