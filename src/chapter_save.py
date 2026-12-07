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
import re
import shutil
import struct
import subprocess

import chapter_files
import chapter_mp4
import chapter_pictures
import web_optimised
import chapter_sound
import chapters
import job_control
import mp4_edits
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
    """One digest of every packet (its time, size and bytes) of every picture, sound and subtitle track, in one pass.
    The hidden picture track of chapter pictures (FFmpeg lists it as a picture stream marked timed_thumbnails) is not
    part of the film: it is checked on its own by `verify_pictures`."""
    probe = subprocess.run([tools['ffprobe'], '-v', 'error', '-show_entries', 'stream=index:stream_disposition=timed_thumbnails',
                            '-of', 'json', str(path)], capture_output=True)
    skip = []
    try:
        skip = [item['index'] for item in json.loads(probe.stdout or b'{}').get('streams', [])
                if (item.get('disposition') or {}).get('timed_thumbnails')]
    except (ValueError, KeyError, TypeError):
        skip = []
    maps = ['-map', '0:v?', '-map', '0:a?', '-map', '0:s?'] + [part for index in skip for part in ('-map', f'-0:{index}')]
    process = subprocess.Popen([tools['ffmpeg'], '-v', 'error', '-nostdin', '-i', str(path), *maps, '-c', 'copy',
                                '-f', 'framemd5', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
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
                'ChapterFlagEnabled', 'ChapLanguageIETF', 'EditionDisplay', 'ChapterCountry'}   # country: mkvpropedit adds it (measured with 104.0)


def _canonical(element, webm=False):
    # RFC 9559: where a BCP 47 element is present the legacy language and country elements MUST be ignored, and
    # MKVToolNix works them out itself (it adds ChapterCountry and picks its own three-letter code), so they are
    # not compared. The BCP 47 text is compared in the case convention, as MKVToolNix stores it.
    has_tag = not webm and any(child.tag in ('ChapLanguageIETF', 'EditionLanguageIETF') for child in element)

    def kept(child):
        if child.tag == 'ChapLanguageIETF' and (child.text or '').strip() == 'und':
            return False
        if has_tag and child.tag in ('ChapterLanguage', 'ChapterCountry'):
            return False
        if webm and (child.tag in WEBM_DROPPED or (child.tag == 'ChapterLanguage' and (child.text or '').strip() == 'eng')):
            return False
        return True
    others = sorted(_canonical(child, webm) for child in element if child.tag not in ORDERED_TAGS and kept(child))
    ordered = [_canonical(child, webm) for child in element if child.tag in ORDERED_TAGS and kept(child)]
    text = (element.text or '').strip()
    if element.tag in ('ChapLanguageIETF', 'EditionLanguageIETF'):
        text = chapters.case_tag(text)
    return (element.tag, text, tuple(others), tuple(ordered))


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
    document['pictureFolder'] = job.get('pictureFolder') or ''
    document['automaticPictures'] = job.get('automaticPictures') is True
    agreed = job.get('agreedTagLoss', [])   # what the person agreed to lose from an MP3 tag; none when not sent
    document['agreedTagLoss'] = [str(item) for item in agreed] if isinstance(agreed, list) else []
    for _, chapter in chapter_pictures.pictured(document):
        chapter_pictures.load(document['pictureFolder'], chapter['picture'])   # missing or changed: stop before any work
    if kind in chapters.MP4_FAMILY:
        # A JPEG the person chose beside the PNG pictures the file keeps is made PNG; the check predicts the same.
        chapter_pictures.unify_formats(document, tools)
    frames, _ = chapter_files._resolver(source, tools, info)
    chapters.resolve_times(document, frames)
    chapters.fill_uids(document)  # a chapter or set made in the editor has none yet
    errors = chapters.blocking(chapters.check(document, kind, info['duration'], info['frameNs']))
    if document['automaticPictures'] and info.get('hasVideo') and kind in chapters.MP4_FAMILY and kind != 'm4a' \
            and not chapter_pictures.automatic_unavailable(source, tools, info):
        errors = [error for error in errors if error['code'] != 'mixed-pictures']   # the save adds the missing ones
    if errors:
        more = f' (and {len(errors) - 1} more)' if len(errors) > 1 else ''
        raise ValueError(f'The chapters have a problem that must be fixed before saving: {errors[0]["message"]}{more}')
    return document, info, kind


# ---------------------------------------------------------------- MP4, M4A, M4V and MOV (package C4)

TICK_NS = chapters.NS / chapter_mp4.TICKS


def intended_rows(document, kind):
    """(rows, languages) the file will hold: the first set's top level, hidden and disabled chapters left out, the
    first chapter at 0 (D-090), names in every language the format keeps (D-121)."""
    rows, languages = chapters.plain_list(document, kind)
    if rows and rows[0][0] > 0:
        rows[0] = (0, rows[0][1], rows[0][2])
    return rows, languages


def picture_bytes(document):
    """One JPEG (bytes) or None for each chapter `plain_list` turns into a row, from the picture folder, checked."""
    folder = document.get('pictureFolder') or ''
    return [chapter_pictures.load(folder, chapter['picture']) if chapter.get('picture') else None
            for chapter in chapters.plain_chapters(document)]


AUTOMATIC_SKIPPED = 'No automatic chapter pictures were added, because a frame could not be taken exactly:'


def add_automatic_pictures(source, document, kind, tools, say):
    """With the setting on, give each chapter of a video file that has no picture the frame at its start (D-126)."""
    if not document.get('automaticPictures') or kind not in chapters.MP4_FAMILY or kind == 'm4a':
        return 0
    info = chapter_files.probe_summary(source, tools)
    if not info.get('hasVideo'):
        return 0
    cannot = chapter_pictures.automatic_unavailable(source, tools, info)
    if cannot:
        if any(not chapter.get('picture') for chapter in chapters.plain_chapters(document)):
            say(cannot)   # the check told the person this before they agreed; the chapters are saved without them
        return 0
    say('Taking the first frame of each chapter that has no picture…')
    added, failed = chapter_pictures.automatic_first_frames(document, source, document.get('pictureFolder'), tools)
    if failed:
        say(AUTOMATIC_SKIPPED + ' ' + ' '.join(failed))   # the check said so before the person agreed
        if chapter_pictures.pictured(document):
            raise ValueError('Some chapters have pictures and others cannot be given one, and a file keeps pictures for all '
                             'its chapters or none. ' + ' '.join(failed) + ' Nothing was changed.')
    return added


def stage_quicktime(source, staged, document, kind, tools, say=None, free_bytes=None, report=None):
    say = say or (lambda text: None)
    add_automatic_pictures(source, document, kind, tools, say)
    rows, languages = intended_rows(document, kind)
    pictures = picture_bytes(document)
    for note in chapters.losses_for(document, kind)[1]:
        say(note)
    layout = chapter_mp4.layout_or_refuse(staged)
    unmatched = chapter_files.unmatched_chapter_tracks(source)
    if unmatched:
        raise ValueError('This file has a chapter track in ' + ', '.join(unmatched) + ' that does not line up with the '
                         'main chapter track. The editor cannot show or keep it, and saving would delete it. Nothing '
                         'was changed.')
    before = chapter_mp4.other_tracks(staged)
    say('Writing the chapters into the copy…')
    staged = chapter_mp4.write_chapters(staged, rows, languages, say, free_bytes, report, pictures)
    if web_optimised.enabled() and not library.movie_layout(staged)['fast_start']:
        # D-122: with the setting on, a saved edit leaves the file web-optimised. The staged copy is rewritten after
        # the room check; with no room, or if it cannot be done, the layout stays and the Run Log says why.
        say('Putting the index of the copy in front of the media data (the web-optimised setting is on)…')
        result = web_optimised.optimise(staged, say=say, setting=True)
        if report is not None:
            report['web_optimised'] = result
    say('Checking the copy…')
    if layout['fast_start'] and not library.movie_layout(staged)['fast_start']:
        raise ValueError('The copy lost its web-optimised layout. Nothing was changed.')
    if chapter_mp4.other_tracks(staged) != before:
        raise ValueError('The other tracks of the copy changed. Nothing was changed.')
    verify_quicktime(staged, rows, languages, tools)
    verify_pictures(staged, pictures)
    say('Checking every packet of the copy against the original…')
    if packet_digest(staged, tools) != packet_digest(source, tools):
        raise ValueError('The pictures or sound of the copy differ from the original. Nothing was changed.')
    return staged


def verify_pictures(path, pictures):
    """The picture track of the copy holds exactly the intended pictures, byte for byte (D-125)."""
    wanted = [hashlib.sha256(data).hexdigest() if data else None for data in pictures]
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
        found = chapter_files.mp4_chapter_pictures(file, movie)
    got = [hashlib.sha256(data).hexdigest() if data else None for data in found]
    if any(wanted):
        if [w for w in wanted if w] != [g for g in got if g]:
            raise ValueError('The chapter pictures of the copy are not the pictures that were asked for. Nothing was '
                             'changed.')
    elif found:
        raise ValueError('The copy still holds chapter pictures that were taken away. Nothing was changed.')


def verify_quicktime(path, rows, languages, tools):
    """The chapters the file now holds equal the intended ones: read by this app's reader (every language) and by
    FFprobe (the main language)."""
    document, _ = chapter_files.read_mp4(path)
    read = document['editions'][0]['chapters'] if document['editions'] else []
    if len(read) != len(rows):
        raise ValueError('The copy holds a different number of chapters than was asked for. Nothing was changed.')
    for chapter, (start, _, names) in zip(read, rows):
        if abs(chapter['start'] - start) > TICK_NS:
            raise ValueError('A chapter in the copy starts at a different time than was asked for. Nothing was changed.')
        found = {entry['language']: entry['name'] for entry in chapter['names']}
        for tag in languages:
            if found.get(chapters.case_tag(tag)) != names[tag]:
                raise ValueError('A chapter name in the copy is not the name that was asked for. Nothing was '
                                 'changed.')
    probed = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]).stdout)
    probed = probed.get('chapters', [])
    if len(probed) != len(rows):
        raise ValueError('FFprobe reads a different number of chapters from the copy. Nothing was changed.')
    for item, (start, _, names) in zip(probed, rows):
        if (item.get('tags') or {}).get('title') != names[languages[0]]:
            raise ValueError('FFprobe reads a different chapter name from the copy. Nothing was changed.')
        if abs(chapters.seconds_to_ns(chapter_files.Fraction(item['start_time'])) - start) > TICK_NS + 1000:
            raise ValueError('FFprobe reads a different chapter time from the copy. Nothing was changed.')


# ---------------------------------------------------------------- MP3, FLAC and Ogg (package C5)

def escape_ffmetadata(text):
    return ''.join('\\' + c if c in '=;#\\' else c for c in text).replace('\n', '\\\n')


def sound_rows(document, kind):
    """[(start ns, end ns, name)] for a one-list sound format: the first set's top level, hidden and disabled chapters
    left out, the main language only. MP3 keeps each chapter's own start and end; the others keep starts only."""
    rows, languages = chapters.plain_list(document, kind)
    main = languages[0] if languages else 'und'
    result = []
    for number, (start, end, names) in enumerate(rows):
        if end is None:
            end = rows[number + 1][0] if number + 1 < len(rows) else None
        result.append((start, end, names[main]))
    return result


def sound_command(source, target, rows, kind, tools, folder):
    """The FFmpeg command that copies the sound unchanged and gives the file these chapters. FFmpeg's own Ogg and FLAC
    chapter writers are not used (they lose or mistime chapters, plan section 11): those formats get Vorbis comments."""
    command = [tools['ffmpeg'], '-v', 'error', '-nostdin', '-y', '-i', str(source)]
    if kind == 'mp3':
        listing = Path(folder) / 'chapters.ffmeta'
        end_of_file = chapter_files.probe_summary(source, tools)['duration'] or 0
        lines = [';FFMETADATA1']
        for number, (start, end, text) in enumerate(rows):
            end = end if end is not None else max(end_of_file, start + 1_000_000)
            lines += ['[CHAPTER]', 'TIMEBASE=1/1000', f'START={chapters.units(start, 1000)}',
                      f'END={chapters.units(end, 1000)}',
                      f'title={escape_ffmetadata(text)}']
        listing.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        command += ['-i', str(listing), '-map', '0', '-map_metadata', '0', '-map_chapters', '1']
    else:
        command += ['-map', '0', '-map_metadata', '0', '-map_chapters', '-1']
        old = [line.partition('=')[0] for line in chapter_files.vorbis_comments(source)
               if re.fullmatch(r'(?i)CHAPTER\d+(NAME)?=.*', line, re.S)]
        for key in dict.fromkeys(old):
            command += ['-metadata', f'{key}=']
        for number, (start, _, text) in enumerate(rows, 1):
            # Thousandths of a second, rounded the same way as the editor shows them (D-235).
            command += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(chapters.saved_time(start, "flac"), 3)}',
                        '-metadata', f'CHAPTER{number:03d}NAME={text}']
    return command + ['-c', 'copy', '-fflags', '+bitexact', str(target)]


def stage_sound(source, folder, document, kind, tools, say=None, free_bytes=None):
    """MP3, FLAC and Ogg keep their tags at the start, so a chapter change rewrites the file once through FFmpeg
    (no change to the sound). Same staging, checks and publishing as every other format."""
    say = say or (lambda text: None)
    size = Path(source).stat().st_size
    needed = needed_space(size)
    free = free_bytes if free_bytes is not None else shutil.disk_usage(folder).free
    if free < needed:
        raise ValueError(f'There is not enough room to rewrite this file safely: it needs {gigabytes(needed)} free on '
                         f'this drive and {gigabytes(free)} is free. Nothing was changed.')
    rows = sound_rows(document, kind)
    for note in chapters.losses_for(document, kind)[1]:
        say(note)
    target = Path(folder) / Path(source).name
    say('Rewriting the file with its new chapters (the sound and every other tag are copied, not changed)…')
    if kind in ('mp3', 'flac'):
        # Only the chapter frames or comments are rewritten; FFmpeg would drop frames and blocks it cannot carry.
        before = chapter_sound.mp3_inventory(source) if kind == 'mp3' else chapter_sound.flac_inventory(source)
        try:
            if kind == 'mp3':
                shown = chapter_files.read_mp3(source, tools)['editions']
                held = sum(1 for name, _ in chapter_sound.read_tag(chapter_sound.tag_head(source))[1] if name == 'CHAP')
                counted = len(shown[0]['chapters']) if shown else 0
                if counted != held:
                    raise ValueError('This file has chapter frames that FFmpeg cannot read, so they are not shown in the '
                                     'list and saving would delete them. Nothing was changed.')
                end_of_file = chapter_files.probe_summary(source, tools)['duration'] or 0
                filled = [(start, end if end is not None else max(end_of_file, start + 1_000_000), text)
                          for start, end, text in rows]
                chapter_sound.write_mp3(source, target, filled, say,
                                        [chapter.get('id3Element') for chapter in chapters.plain_chapters(document)],
                                        picture_bytes(document), document.get('agreedTagLoss'))
            else:
                chapter_sound.write_flac(source, target, rows)
        except (ValueError, OSError, struct.error):
            Path(target).unlink(missing_ok=True)
            raise
    else:
        before = None
        command = sound_command(source, target, rows, kind, tools, folder)
        result = subprocess.run(command, capture_output=True)
        if result.returncode:
            target.unlink(missing_ok=True)
            raise ValueError('FFmpeg could not write the file: ' + result.stderr.decode(errors='replace').strip()[-300:])
    say('Checking the copy…')
    read = chapter_files.read_document(target, tools)[0]
    got = [(c['start'], c['names'][0]['name'] if c['names'] else '') for c in
           (read['editions'][0]['chapters'] if read['editions'] else [])]
    if len(got) != len(rows) or any(abs(a[0] - b[0]) > 1_000_000 or a[1] != b[2] for a, b in zip(got, rows)):
        target.unlink(missing_ok=True)
        raise ValueError('The chapters of the copy are not the chapters that were asked for. Nothing was changed.')
    if kind == 'mp3':
        verify_mp3_pictures(target, picture_bytes(document), tools)
    if kind == 'mp3' and rows:
        # Whole milliseconds, rounded exactly as the writer rounded them (chapters.units, D-235).
        ends = [chapters.units(c.get('end') or 0, 1000) for c in read['editions'][0]['chapters']]
        if any(abs(a - chapters.units(row[1], 1000)) > 1 for a, row in zip(ends, rows) if row[1] is not None):
            raise ValueError('A chapter in the copy ends at a different time than was asked for. Nothing was changed.')
    after = chapter_sound.mp3_inventory(target) if kind == 'mp3' else chapter_sound.flac_inventory(target) \
        if kind == 'flac' else None
    if before is not None and not (chapter_sound.same_apart_from_chapters(before, after) if kind == 'mp3' else after == before):
        target.unlink(missing_ok=True)
        raise ValueError('A tag block or some sound of the copy differs from the original. Nothing was changed.')
    if kind == 'ogg':
        keep = lambda path: [line for line in chapter_files.vorbis_comments(path)
                             if not re.fullmatch(r'(?i)CHAPTER\d+(NAME)?=.*', line, re.S)]
        if sorted(keep(target)) != sorted(keep(source)):
            target.unlink(missing_ok=True)
            raise ValueError('A tag of the copy differs from the original (a comment was lost). Nothing was changed.')
    converted = kind == 'mp3' and chapter_sound.read_tag(chapter_sound.tag_head(source))[0] == 4 \
        and chapter_sound.read_tag(chapter_sound.tag_head(target))[0] == 3
    wanted, written = sound_description(source, tools), sound_description(target, tools)
    if converted:
        # A version 2.4 tag written as 2.3 has its frames compared by value (`same_apart_from_chapters`); FFmpeg's own
        # list of tags may differ where a date was split or a frame had no 2.3 form, so only the tracks are compared.
        wanted, written = wanted['streams'], written['streams']
    if wanted != written:
        raise ValueError('The tags or tracks of the copy differ from the original. Nothing was changed.')
    say('Checking every packet of the copy against the original…')
    if packet_digest(target, tools) != packet_digest(source, tools):
        raise ValueError('The sound of the copy differs from the original. Nothing was changed.')
    return target


def verify_mp3_pictures(path, pictures, tools):
    """The chapter pictures of the written MP3 are the intended ones byte for byte (read by this app's own reader), and
    FFprobe, a second reader, finds the same chapters and names (D-127)."""
    found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
    wanted = [hashlib.sha256(data).hexdigest() for data in pictures if data]
    got = [hashlib.sha256(item['picture']).hexdigest() for item in found if item['picture']]
    if wanted != got:
        raise ValueError('The chapter pictures of the copy are not the pictures that were asked for. Nothing was '
                         'changed.')
    probed = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]).stdout)
    if [c.get('tags', {}).get('title', '') for c in probed.get('chapters', [])] != [item['title'] for item in found]:
        raise ValueError('FFmpeg does not read the same chapters from the copy. Nothing was changed.')


def sound_description(path, tools):
    """The tracks and the tags (without chapters and the writing program) of a sound file."""
    data = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_entries',
                                'format_tags:stream=codec_name,codec_type,channels,sample_rate,duration_ts:stream_tags',
                                '-of', 'json', path]).stdout)
    tags = {key.casefold(): value for key, value in (data.get('format', {}).get('tags') or {}).items()
            if not re.fullmatch(r'(?i)chapter\d+(name)?', key) and key.casefold() not in ('encoder', 'movie/encoder')}
    streams = [{k: v for k, v in stream.items() if k != 'duration_ts'} for stream in data.get('streams', [])]
    return {'tags': tags, 'streams': streams}


def apply_to_output(partial, document, tools, say=None, free_bytes=None):
    """Give a finished, not yet published remux output the edited chapters (Remuxing, Chapters…). The output is the
    app's own staged file, so it is changed through a second staged copy and checked like a saved file: the chapters
    equal the edited ones and nothing else changed. Returns the number of chapters written."""
    partial = Path(partial)
    kind = chapter_files.family(partial)
    chapter_files.validate_shape(document)
    chapters.fill_uids(document)
    info = chapter_files.probe_summary(partial, tools)
    chapters.resolve_times(document, None)
    errors = chapters.blocking(chapters.check(document, kind, info['duration'], info['frameNs']))
    if errors:
        raise ValueError(f'The edited chapters have a problem: {errors[0]["message"]}')
    # The same private folder as a saved file: one that cannot be deleted at first (a deny-delete rule, a locked flag) is
    # still removed, and one a crash left behind is swept once it is a day old.
    job_control.sweep_staging('.chap-', partial.parent)
    with job_control.staging('.chap-', partial.parent) as folder:
        staged = stage(partial, Path(folder), document, kind, tools, say, free_bytes)
        library.copy_file_attributes(partial, staged)
        os.replace(staged, partial)
    return chapters.count_chapters(document)


def stage(source, folder, document, kind, tools, say=None, free_bytes=None, report=None):
    """The verified staged copy for any format. Raises ValueError (or another error) and leaves nothing published."""
    if kind in ('mp3', 'flac', 'ogg'):
        return stage_sound(source, folder, document, kind, tools, say, free_bytes)
    staged = staged_copy(source, folder, free_bytes, say)
    if kind in ('mkv', 'webm'):
        return stage_matroska(source, staged, document, tools, say, kind == 'webm')
    if kind in ('mp4', 'm4a', 'mov'):
        return stage_quicktime(source, staged, document, kind, tools, say, free_bytes, report)
    raise ValueError('Saving chapters in this kind of file is not available yet.')
