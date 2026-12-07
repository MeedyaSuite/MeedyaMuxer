# Read the chapters of a file, and (later packages) save changed chapters without a full remux.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Package C1 of docs/plans/chapter-editor-and-release-items.md: reading, for every format the editor opens.

MKV, WebM and MKA are read with `mkvextract chapters`; MP4, M4A, M4V and MOV with this module's own box reader (it
sees every chapter track, one for each language, which FFprobe does not: D-121); MP3 through FFprobe; FLAC and Ogg
from their Vorbis comments, read here (FFmpeg's own reader loses the name of the last chapter, and its Ogg writer
writes wrong times: docs/plans/chapter-editor-and-release-items.md section 11).

`tools` is a dictionary of program paths: ffprobe, and mkvextract for Matroska. Nothing is ever written here by the
reading functions, and the files are only opened for reading.
"""
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import threading
import time

import chapter_mp4
import chapter_sound
import chapters
from damaged_input import plain_damage
import library_metadata as library
import mp4_edits

MATROSKA = ('.mkv', '.mka', '.mk3d', '.webm')
QUICKTIME = ('.mp4', '.m4a', '.m4v', '.mov')
VORBIS = ('.flac', '.ogg', '.oga', '.opus')
MP3 = ('.mp3',)
EDITABLE = MATROSKA + QUICKTIME + MP3 + VORBIS
LARGEST_COMMENT = 8 << 20


def family(path):
    """The short output name the checks and loss lists use: mkv, webm, mp4, m4a, mov, mp3, flac or ogg."""
    suffix = Path(path).suffix.lower()
    if suffix == '.webm':
        return 'webm'
    if suffix in ('.mkv', '.mka', '.mk3d'):
        return 'mkv'
    if suffix == '.m4v':
        return 'mp4'
    if suffix in ('.mp4', '.m4a', '.mov'):
        return suffix[1:]
    if suffix == '.mp3':
        return 'mp3'
    if suffix == '.flac':
        return 'flac'
    if suffix in ('.ogg', '.oga', '.opus'):
        return 'ogg'
    raise ValueError('Chapters can be edited in MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC and Ogg files.')


def revision(path):
    """The identity and times of a file, as remux_helper.file_revision gives them (the Trash step checks it)."""
    info = Path(path).lstat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink]


RUN_LIMIT = 120
RUN_CAP = 64 * 1024 * 1024
_bounds = threading.local()


class bounded:
    """`with chapter_files.bounded(limit, cap):` gives every `_run` in this thread a time limit and an output cap (the
    Properties read uses it). Everywhere else `_run` has none: listing the packet times of an 80 GB file takes as long as
    it takes, and nothing here may fail it for being slow."""

    def __init__(self, limit=RUN_LIMIT, cap=RUN_CAP):
        self.values = (limit, cap)

    def __enter__(self):
        self.before = getattr(_bounds, 'values', None)
        _bounds.values = self.values

    def __exit__(self, *unused):
        _bounds.values = self.before


def _run(arguments, limit=None, cap=None):
    """Run a program for its output. Inside `bounded(...)` (or with `limit` and `cap` given) it is stopped when it runs on
    or prints more than the cap; the output goes to a file while it runs, so memory holds at most `cap` bytes."""
    default = getattr(_bounds, 'values', None) or (None, None)
    limit = default[0] if limit is None else limit
    cap = default[1] if cap is None else cap
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(list(map(str, arguments)), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        name = Path(str(arguments[0])).name
        deadline = time.monotonic() + limit if limit else None
        while process.poll() is None:
            if (deadline is not None and time.monotonic() > deadline) or (cap and os.fstat(out.fileno()).st_size > cap):
                process.kill()
                process.wait()
                raise ValueError(f'{name} did not finish within {int(limit or 0)} s or printed more than '
                                 f'{(cap or 0) // (1024 * 1024)} MB.')
            time.sleep(0.02)
        out.seek(0)
        stdout = out.read(cap + 1 if cap else -1)
        err.seek(0)
        stderr = err.read(4096 * 16)
    if process.returncode:
        raise ValueError((stderr or stdout[:400]).decode(errors='replace').strip()[-400:] or f'{name} failed.')
    return stdout


def probe_summary(path, tools):
    """{'duration': ns or None, 'frameRate': 'n/d' or None, 'frameNs': ns or None, 'hasVideo': bool,
    'timeBase': Fraction} for the first picture track and the file."""
    data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-show_entries',
                            'format=duration:stream=index,codec_type,avg_frame_rate,r_frame_rate,time_base,disposition',
                            '-of', 'json', path]))
    duration = data.get('format', {}).get('duration')
    info = {'duration': chapters.seconds_to_ns(Fraction(duration)) if duration not in (None, 'N/A') else None,
            'frameRate': None, 'frameNs': None, 'hasVideo': False, 'videoIndex': None}
    for stream in data.get('streams', []):
        if stream.get('codec_type') == 'video' and not stream.get('disposition', {}).get('attached_pic'):
            rate = stream.get('avg_frame_rate') or stream.get('r_frame_rate')
            try:
                value = Fraction(rate)
            except (ValueError, ZeroDivisionError, TypeError):
                value = Fraction(0)
            info.update(hasVideo=True, videoIndex=stream.get('index'), frameRate=rate if value > 0 else None,
                        frameNs=round(NS_PER_SECOND / value) if value > 0 else None)
            break
    return info


NS_PER_SECOND = Fraction(chapters.NS)


def frame_times(path, tools, index=None):
    """The exact presentation time of every picture of the first picture track, as sorted Fractions of a second,
    from the file's own packet timestamps and time base (never from a rounded display value)."""
    info = probe_summary(path, tools) if index is None else {'videoIndex': index}
    if info.get('videoIndex') is None:
        return []
    data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-select_streams', str(info['videoIndex']),
                            '-show_entries', 'stream=time_base:packet=pts', '-of', 'json', path]))
    base = Fraction(data['streams'][0]['time_base'])
    return sorted(Fraction(packet['pts']) * base for packet in data.get('packets', []) if packet.get('pts') not in
                  (None, 'N/A'))


# ---------------------------------------------------------------- MP4, M4A, M4V and MOV

def _children(payload):
    return dict(library.atoms(payload))


def _mdhd(track):
    header = _children(track[b'mdia'])[b'mdhd']
    if header[0] == 1:
        scale, duration = struct.unpack_from('>IQ', header, 20)
        packed = header[32:34]
    else:
        scale, duration = struct.unpack_from('>II', header, 12)
        packed = header[20:22]
    return scale, duration, packed


def _text_of(sample):
    if len(sample) < 2:
        return ''
    length = struct.unpack_from('>H', sample)[0]
    body = sample[2:2 + length]
    if body[:2] in (b'\xfe\xff', b'\xff\xfe'):
        return body.decode('utf-16', errors='replace')
    return body.decode('utf-8', errors='replace')


def mp4_chapter_tracks(file, movie):
    """[(track number, language tag, [(start ns, text)])] for every chapter track, the track named last in a
    `chap` reference first (D-121: it is the main language, the one FFmpeg reads)."""
    tracks = [(mp4_edits._track_number(_children(payload)), _children(payload))
              for kind, payload in movie if kind == b'trak']
    named = []
    for _, boxes in tracks:
        for kind, value in library.atoms(boxes.get(b'tref', b'')):
            if kind == b'chap':
                named.extend(struct.unpack(f'>{len(value) // 4}I', value[:len(value) // 4 * 4]))
    by_number = dict(tracks)
    order = []
    for number in reversed(named):
        if number in by_number and number not in order:
            order.append(number)
    result = []
    for number in order:
        track = by_number[number]
        if not mp4_edits._is_text(chapter_mp4._handler(track), track):
            continue  # chapter pictures are not names; the editor does not show them
        scale, _, packed = _mdhd(track)
        if scale <= 0:
            raise ValueError('A chapter track has no time scale.')
        rows = []
        for decode, _, offset, size, _ in mp4_edits.text_samples(track):
            if size > 1 << 20:
                raise ValueError('A chapter name is too long to be real.')
            file.seek(offset)
            sample = file.read(size)
            if len(sample) != size:
                raise ValueError('The file ends inside a chapter name.')
            rows.append((chapters.seconds_to_ns(Fraction(decode, scale)), _text_of(sample)))
        language = library_language(packed)
        extended = _children(track[b'mdia']).get(b'elng')
        if extended and len(extended) > 5 and extended[:4] == bytes(4):
            # The full tag of a track (D-124) takes the place of the three-letter code, when it is a valid tag.
            text = extended[4:].split(b'\0')[0].decode('ascii', 'replace')
            if chapters.valid_language(text):
                language = chapters.case_tag(text)
        result.append((number, language, rows))
    return result


def _matches_main(main, other):
    return len(other) == len(main) and all(abs(a[0] - b[0]) <= 1_000_000 for a, b in zip(other, main))


def unmatched_chapter_tracks(path):
    """The languages of chapter tracks that do not line up with the main one. The editor cannot show or keep them, so
    a save that rewrites the chapter tracks must refuse rather than delete them (D-113)."""
    with open(path, 'rb') as file:
        chapter_mp4.layout_or_refuse(path)
        _, _, movie = library.mp4_movie_index(file)
        found = mp4_chapter_tracks(file, movie)
    return [language for _, language, rows in found[1:] if not _matches_main(found[0][2], rows)] if found else []


def library_language(packed):
    import recording_details
    code = recording_details._language(packed)
    return chapters.tag_from_iso(code) if code else 'und'


def mp4_chapter_pictures(file, movie):
    """The chapter pictures of the hidden picture track, one entry for each chapter in time order (the picture bytes as stored, JPEG
    or PNG), or [] when the file has none."""
    _, images, _, tracks = chapter_mp4.plan_all(movie)
    if not images:
        return []
    result = []
    for decode, _, offset, size, _ in mp4_edits.text_samples(tracks[images[0]]):
        import chapter_pictures
        if size > chapter_pictures.MAX_KEPT_BYTES:
            raise ValueError('A chapter picture in this file is too large to be real.')
        file.seek(offset)
        data = file.read(size)
        if len(data) != size:
            raise ValueError('The file ends inside a chapter picture.')
        result.append(data)
    return result


def _keep_pictures(rows, pictures, folder, notes):
    """Give each chapter the picture the file holds for it (origin 'kept'), stored in the picture folder."""
    import chapter_pictures
    for chapter, data in zip(rows, pictures):
        if data is None:
            continue
        try:
            chapter['picture'] = chapter_pictures.store(folder, data, 'kept', 'from the file')
        except ValueError as error:
            notes.append(f'A chapter picture of the file was not read: {error}')


@plain_damage('movie index of this file')
def read_mp4(path, picture_folder=None):
    """A document from an MP4, M4A, M4V or MOV file, and notes about anything odd. The file's chapter pictures are
    stored in `picture_folder` and described in each chapter's `picture`."""
    notes = []
    with open(path, 'rb') as file:
        header = file.read(8)
        if len(header) < 8 or header[4:8] not in mp4_edits.FIRST_BOXES:
            raise ValueError('This file is not an MP4 or MOV file.')
        chapter_mp4.layout_or_refuse(path)  # refuses fragmented files and files with two indexes
        _, _, movie = library.mp4_movie_index(file)
        found = mp4_chapter_tracks(file, movie)
        if found:
            main = found[0][2]
            rows = [chapters.new_chapter(start, [{'name': text, 'language': found[0][1]}]) for start, text in main]
            starts = {chapter['start']: chapter for chapter in rows}
            for _, language, other in found[1:]:
                if not _matches_main(main, other):
                    notes.append(f'A chapter track in {language} does not match the main one, so it was not read. '
                                 'Saving chapters in this file is refused, because the track would be deleted.')
                    continue
                for chapter, (_, text) in zip(rows, other):
                    chapter['names'].append({'name': text, 'language': language})
            del starts
            pictures = mp4_chapter_pictures(file, movie)
            if pictures:
                _keep_pictures(rows, pictures, picture_folder, notes)   # no folder: described only, nothing is left behind
        else:
            rows = []
            udta = _children(dict(movie).get(b'udta', b''))
            if b'chpl' in udta:
                _, entries = mp4_edits.nero_chapters(udta[b'chpl'])
                rows = [chapters.new_chapter(chapters.seconds_to_ns(Fraction(start, 10_000_000)),
                                             [{'name': title[1:].decode('utf-8', errors='replace'), 'language': 'und'}])
                        for start, title in entries]
    rows.sort(key=lambda chapter: chapter['start'])
    editions = [chapters.new_edition(rows, default=True)] if rows else []
    document = {'origin': 'mp4', 'editions': editions}
    return chapters.fill_uids(document), notes


# ---------------------------------------------------------------- FLAC and Ogg (Vorbis comments)

def _comment_list(data):
    try:
        (vendor,) = struct.unpack_from('<I', data)
        at = 4 + vendor
        (count,) = struct.unpack_from('<I', data, at)
        at += 4
        entries = []
        for _ in range(min(count, 100_000)):
            (length,) = struct.unpack_from('<I', data, at)
            at += 4
            if length > len(data) - at:
                raise ValueError('A comment in this file is damaged.')
            entries.append(data[at:at + length].decode('utf-8', errors='replace'))
            at += length
        return entries
    except struct.error:
        raise ValueError('The comments in this file are damaged.') from None


def vorbis_comments(path):
    """The 'NAME=value' comments of a FLAC, Ogg Vorbis or Ogg Opus file."""
    with open(path, 'rb') as file:
        head = file.read(4)
        if head[:3] == b'ID3':   # some FLAC files start with an ID3 tag; the FLAC data follows it
            more = file.read(6)
            if len(more) == 6 and head[3] in (2, 3, 4) and not any(byte & 0x80 for byte in more[2:6]):
                size = (more[2] << 21) | (more[3] << 14) | (more[4] << 7) | more[5]
                file.seek(10 + size + (10 if head[3] == 4 and more[1] & 0x10 else 0))
                head = file.read(4)
        if head == b'fLaC':
            while True:
                block = file.read(4)
                if len(block) < 4:
                    return []
                kind, size = block[0] & 0x7F, int.from_bytes(block[1:4], 'big')
                if kind == 4:
                    if size > LARGEST_COMMENT:
                        raise ValueError('The comment block of this file is too large.')
                    return _comment_list(file.read(size))
                file.seek(size, 1)
                if block[0] & 0x80:
                    return []
        if head != b'OggS':
            raise ValueError('This file is not FLAC or Ogg.')
        file.seek(0)
        packets, current, read = [], b'', 0
        while len(packets) < 2:
            page = file.read(27)
            if len(page) < 27 or page[:4] != b'OggS':
                raise ValueError('This Ogg file is damaged.')
            table = file.read(page[26])
            body = file.read(sum(table))
            read += 27 + len(table) + len(body)
            if read > LARGEST_COMMENT:
                raise ValueError('The comment block of this file is too large.')
            at = 0
            for lace in table:
                current += body[at:at + lace]
                at += lace
                if lace < 255:
                    packets.append(current)
                    current = b''
        packet = packets[1]
        for marker in (b'OpusTags', b'\x03vorbis'):
            if packet.startswith(marker):
                return _comment_list(packet[len(marker):])
        return []


@plain_damage('comment block of this file')
def read_vorbis(path):
    entries = {}
    for line in vorbis_comments(path):
        name, _, value = line.partition('=')
        found = re.fullmatch(r'(?i)CHAPTER(\d+)(NAME)?', name)
        if found:
            entries.setdefault(int(found[1]), {})['name' if found[2] else 'time'] = value
    rows = []
    for number in sorted(entries):
        item = entries[number]
        if 'time' not in item:
            raise ValueError(f'Chapter {number} has a name but no time.')
        rows.append(chapters.new_chapter(chapters.parse_time(item['time']),
                                         [{'name': item.get('name', ''), 'language': 'und'}]))
    rows.sort(key=lambda chapter: chapter['start'])
    document = {'origin': 'vorbis', 'editions': [chapters.new_edition(rows, default=True)] if rows else []}
    return chapters.fill_uids(document)


# ---------------------------------------------------------------- MP3 and Matroska

def read_mp3(path, tools, picture_folder=None):
    """The chapters of an MP3, read from its ID3 tag by this app's own reader (FFmpeg reads none of a version 2.4 tag
    once a chapter sub-frame is 128 bytes or longer); a tag that reader will not take falls back to FFprobe. A chapter
    picture (a JPEG in an APIC sub-frame) is stored in `picture_folder` and described in the chapter's `picture`."""
    head = chapter_sound.tag_head(path)
    try:
        found = chapter_sound.read_chapters(head) if head else None
    except (ValueError, struct.error):
        found = None
    rows = []
    if found is not None:
        folder = picture_folder   # no folder: pictures are described only, nothing is left behind
        for item in found:
            chapter = chapters.new_chapter(item['start'] * 1_000_000, [{'name': item['title'], 'language': 'und'}],
                                           end=item['end'] * 1_000_000)
            chapter['id3Element'] = item['key']
            if item['parts']:
                chapter['id3'] = sorted(set(item['parts']))
            if item['picture']:
                import chapter_pictures
                try:
                    chapter['picture'] = chapter_pictures.store(folder, item['picture'], 'kept', 'from the file')
                except ValueError:
                    chapter['id3'] = sorted(set(chapter.get('id3', []) + ['APIC']))
            rows.append(chapter)
    else:
        data = json.loads(_run([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]))
        for item in data.get('chapters', []):
            title = (item.get('tags') or {}).get('title', '')
            rows.append(chapters.new_chapter(chapters.seconds_to_ns(Fraction(item['start_time'])),
                                             [{'name': title, 'language': 'und'}],
                                             end=chapters.seconds_to_ns(Fraction(item['end_time']))))
        # Tell each chapter which CHAP frame it came from and what else that frame holds (a picture, a link), so that a
        # save can give the same chapter the same frame wherever it moves to.
        details = chapter_sound.chap_details(head)
        for chapter in rows:
            start_ms, end_ms = round(chapter['start'] / 1e6), round((chapter['end'] or 0) / 1e6)
            hit = next((d for d in details if d[1] == start_ms and abs(d[2] - end_ms) <= 1), None)
            if hit is None:
                hit = next((d for d in details if d[1] == start_ms), None)
            if hit is not None:
                details.remove(hit)
                chapter['id3Element'] = hit[0]
                if hit[3]:
                    chapter['id3'] = sorted(set(hit[3]))
    rows.sort(key=lambda chapter: chapter['start'])
    document = {'origin': 'mp3', 'editions': [chapters.new_edition(rows, default=True)] if rows else []}
    return chapters.fill_uids(document)


def read_matroska(path, tools):
    data = _run([tools['mkvextract'], path, 'chapters', '-'])
    return chapters.from_matroska_xml(data, 'webm' if str(path).lower().endswith('.webm') else 'mkv')


def read_document(path, tools, picture_folder=None):
    """(document, info) for a file. info: format, duration, frameRate, frameNs, hasVideo, notes, size. The chapter
    pictures the file holds are stored in `picture_folder` (none given: they are described only, and nothing is stored or left behind)."""
    path = Path(path).expanduser().absolute()   # never a bare name a tool could read as an option
    if not path.is_file():
        raise ValueError('The file does not exist.')
    kind, notes = family(path), []
    suffix = path.suffix.lower()
    if suffix in MATROSKA:
        document = read_matroska(path, tools)
    elif suffix in QUICKTIME:
        document, notes = read_mp4(path, picture_folder)
    elif suffix in MP3:
        document = read_mp3(path, tools, picture_folder)
    else:
        document = read_vorbis(path)
    info = probe_summary(path, tools)
    # F5 of #392: FFprobe states the length to the microsecond, but a Matroska file holds whole nanoseconds, and a
    # chapter end worked out from the end of the file must be exact. mkvmerge -J gives it; no answer keeps FFprobe's.
    if suffix in MATROSKA:
        info['duration'] = exact_duration(path, tools) or info['duration']
    info.update(format=kind, notes=notes, size=path.stat().st_size, revision=revision(path))
    return document, info


# ---------------------------------------------------------------- the worker's commands (JSON in, JSON out)

def _loss_items(phrases, output):
    import loss_items
    return loss_items.items_from_phrases(phrases, container=output.upper())


def _resolver(path, tools, info):
    cache = {}

    def frames(number):
        if 'times' not in cache:
            if not info['hasVideo']:
                raise ValueError('This file has no pictures, so a time cannot be given as a picture number.')
            cache['times'] = frame_times(path, tools, info['videoIndex'])
        return chapters.frame_time(cache['times'], number)

    return frames, cache


def inspect_job(path, tools):
    """`--read-chapters`: {'document', 'info', 'problems', 'losses', 'notes'} for the file's own format. The argument
    is a path, or a JSON object {'path', 'pictureFolder'} when the app wants the file's chapter pictures stored."""
    folder = None
    if isinstance(path, str) and path.startswith('{'):
        job = json.loads(path)
        if not isinstance(job, dict) or not isinstance(job.get('path'), str):
            raise ValueError('The read job is not in the expected form.')
        path, folder = job['path'], job.get('pictureFolder') or None
    document, info = read_document(path, tools, folder)
    output = info['format']
    problems = chapters.check(document, output, info['duration'], info['frameNs'])
    phrases, notes = chapters.losses_for(document, output)
    info['notes'] = info['notes'] + notes
    info['readOnly'] = any(edition['readOnly'] for edition in document['editions'])
    return {'document': document, 'info': info, 'problems': problems, 'losses': _loss_items(phrases, output)}


def check_job(job, tools):
    """`--check-chapters`: resolve frame and millisecond times, then check the document against an output.

    job: {'source': path, 'document': document, 'output': format name (default the source's own),
    'checkFrames': bool (warn about starts that are not on a picture)}. Returns the document with every time in
    nanoseconds, the problems, the loss items and the Run Log notes for that output.
    """
    path = Path(job['source']).expanduser().absolute()
    info = probe_summary(path, tools)
    output = job.get('output') or family(path)
    if output not in ('mkv', 'webm', 'mp4', 'm4a', 'mov', 'mp3', 'ogg', 'flac'):
        raise ValueError('The output format must be mkv, webm, mp4, m4a, mov, mp3, ogg or flac.')
    document = job['document']
    validate_shape(document)
    frames, cache = _resolver(path, tools, info)
    chapters.resolve_times(document, frames)
    grid = None
    if job.get('checkFrames') and info['hasVideo']:
        frames(0)
        grid = [chapters.seconds_to_ns(time) for time in cache['times']]
    problems = chapters.check(document, output, info['duration'], info['frameNs'], grid)
    phrases, notes = chapters.losses_for(document, output)
    problems, notes = _picture_checks(job, document, output, info, problems, notes, tools)
    plan = _tag_plan(path, document, output)
    phrases = phrases + _tag_phrases(plan)
    return {'document': document, 'problems': problems, 'losses': _loss_items(phrases, output), 'notes': notes,
            'hasErrors': bool(chapters.blocking(problems)), 'tagLost': list(plan['lost']) if plan else [], 'info': {k: info[k] for k in ('duration', 'frameNs')}}


def _tag_plan(path, document, output):
    """The plan (`chapter_sound.tag_plan`) for saving these chapters into this MP3, or None. The rows are the ones the save
    makes (`chapter_save.sound_rows`: the main language's name), so the check and the save agree."""
    if output != 'mp3' or family(path) != 'mp3':
        return None
    try:
        import chapter_save
        rows = chapter_save.sound_rows(document, 'mp3')
        pictures = [b'1' if c.get('picture') else None for c in chapters.plain_chapters(document)]
        return chapter_sound.tag_plan(path, rows, pictures)
    except (ValueError, struct.error):
        return None


def _tag_phrases(plan):
    """One phrase for each frame (or part of one) of a version 2.4 MP3 tag that cannot be written in version 2.3, when saving
    these chapters into this MP3 makes the tag version 2.3 (D-127)."""
    if not plan:
        return []
    return [f'tag frame: {name} has no version 2.3 form and is left out' if '(' not in name
            else f'tag frame: {name} cannot be held in version 2.3 and is left out' for name in plan['lost']]


def _picture_checks(job, document, output, info, problems, notes, tools):
    """The checks that need the picture folder (a stored picture missing or changed), and the automatic pictures the
    save will add when the setting is on (not a loss: the person is told what is added)."""
    import chapter_pictures
    folder = job.get('pictureFolder') or ''
    for number, path, chapter, _ in chapters.every_chapter(document):
        if chapter.get('picture'):
            try:
                chapter_pictures.load(folder, chapter['picture'])
            except ValueError as error:
                problems.append(chapters._problem('error', 'picture-missing', f'{chapters._label(chapter, path)}: {error}',
                                                  path, fix='remove-picture', edition=number))
    if output in chapters.MP4_FAMILY:
        convert, mixed = chapter_pictures.format_plan(document)   # the save asks the same, so it does what is said here
        if mixed:
            problems.append(chapters._problem('error', 'picture-formats-mixed', mixed))
        elif convert:
            notes = notes + [f'{len(convert)} chapter picture(s) will be made PNG to match the PNG pictures the file '
                             'keeps (a picture track holds one kind).']
    automatic = job.get('automaticPictures') is True and info.get('hasVideo') and output in chapters.MP4_FAMILY \
        and output != 'm4a'
    if automatic:
        cannot = chapter_pictures.automatic_unavailable(job['source'], tools, info)
        missing = sum(1 for chapter in chapters.plain_chapters(document) if not chapter.get('picture'))
        if cannot:
            # The save will not add them (it asks the same question), so the check promises nothing.
            if missing:
                problems = problems + [chapters._problem('warning', 'automatic-pictures-hdr', cannot)]
                notes = notes + [cannot]
        else:
            failed = _predict_automatic(job, document, tools) if missing else []
            if missing > PREDICT_LIMIT and not failed:
                notes = notes + [f'With more than {PREDICT_LIMIT} chapters without a picture, this check does not try every '
                                 'frame. Any frame the save cannot take is listed when it saves, and the save carries on '
                                 'without that picture.']
            if failed:
                # The save asks the same function and saves without these pictures, listing them.
                import chapter_save
                text = chapter_save.AUTOMATIC_SKIPPED + ' ' + ' '.join(failed)
                if chapter_pictures.pictured(document):
                    problems = problems + [chapters._problem('error', 'automatic-pictures-partial', text + ' The chapters '
                                           'that have pictures need one for every chapter, so this cannot be saved.')]
                else:
                    problems = [p for p in problems if p['code'] != 'mixed-pictures'] + [
                        chapters._problem('warning', 'automatic-pictures-skipped', text)]
                    notes = notes + [text]
                return problems, notes
            problems = [problem for problem in problems if problem['code'] != 'mixed-pictures']
            if missing:
                notes = notes + [f'{missing} chapter picture(s) will be added (the frame at the start of each chapter '
                                 f'without one), about {missing * 0.3:.0f} MB.'
                         + (' They are PNG, like the pictures the file keeps.'
                            if chapter_pictures.document_format(document) == 'png' else '')]
    return problems, notes


PREDICT_LIMIT = 40   # the most chapters whose frames the check takes to be sure (each takes a moment); more are not tried


def _predict_automatic(job, document, tools):
    """The frames the save could not take, found by taking them into a scratch folder for a copy of the document."""
    import copy
    import tempfile
    import chapter_pictures
    if sum(1 for c in chapters.plain_chapters(document) if not c.get('picture')) > PREDICT_LIMIT:
        return []
    with tempfile.TemporaryDirectory(prefix='.chapter-check-') as scratch:
        try:
            return chapter_pictures.automatic_first_frames(copy.deepcopy(document), job['source'], scratch, tools)[1]
        except ValueError:
            return []


def _valid_uid(value):
    """A UID is a whole number from 0 (none yet) to 2^64 - 1; anything else would not be held by the app or by Matroska."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2 ** 64 - 1:
        raise ValueError('A chapter or chapter set has a UID that is not a whole number from 0 to 18446744073709551615.')


def validate_shape(document):
    """Refuse a document that is not shaped like the model, before anything reads its fields (ValueError)."""
    if not isinstance(document, dict) or not isinstance(document.get('editions'), list):
        raise ValueError('The chapter document is not in the expected form.')
    for edition in document['editions']:
        if not isinstance(edition, dict) or not isinstance(edition.get('chapters'), list):
            raise ValueError('A chapter set is not in the expected form.')
        edition.setdefault('names', [])
        edition.setdefault('extra', [])
        _valid_uid(edition.get('uid', 0))
        _validate_list(edition['chapters'], 1)


def _validate_list(items, depth):
    if depth > chapters.MAX_DEPTH + 8:
        raise ValueError('The chapters are nested too deeply.')
    for chapter in items:
        if not isinstance(chapter, dict) or not isinstance(chapter.get('children', []), list):
            raise ValueError('A chapter is not in the expected form.')
        chapter.setdefault('children', [])
        chapter.setdefault('names', [])
        chapter.setdefault('extra', [])
        chapter.setdefault('enabled', True)
        chapter.setdefault('hidden', False)
        chapter.setdefault('uid', 0)
        _valid_uid(chapter['uid'])
        if chapter.get('segmentEditionUid') is not None:
            _valid_uid(chapter['segmentEditionUid'])
        chapter.setdefault('end', None)
        if 'start' not in chapter:
            raise ValueError('A chapter has no start time.')
        for entry in chapter['names']:
            if not isinstance(entry, dict) or not isinstance(entry.get('name', ''), str):
                raise ValueError('A chapter name is not in the expected form.')
        if chapter.get('picture') is None:
            chapter.pop('picture', None)
        else:
            import chapter_pictures
            chapter_pictures.check_picture(chapter['picture'])
        _validate_list(chapter['children'], depth + 1)


def import_job(job):
    """`--import-chapters`: job {'path', 'kind' (optional: xml, ogm, cue or plain), 'language'} -> a document."""
    path = Path(job['path'])
    if not path.is_file() or path.stat().st_size > chapters.MAX_TEXT:
        raise ValueError('Choose an existing chapter file of under 10 MB.')
    data = path.read_bytes()
    kind = job.get('kind') or chapters.guess_kind(data)
    language = job.get('language') or 'und'
    if not chapters.valid_language(language):
        raise ValueError(f'"{language}" is not a language in the list.')
    document = chapters.import_text(data, kind, language)
    chapters.fill_uids(document)
    return {'document': document, 'kind': kind}


def export_job(job):
    """`--export-chapters`: job {'document', 'kind' (xml, ogm or plain), 'path'}. Writes a new file, never replaces."""
    validate_shape(job['document'])
    exporters = {'xml': chapters.export_xml, 'ogm': chapters.export_ogm, 'plain': chapters.export_plain}
    if job.get('kind') not in exporters:
        raise ValueError('The export format must be xml, ogm or plain.')
    path = Path(job['path'])
    if not path.parent.is_dir():
        raise ValueError('Choose an existing folder to save the chapters in.')
    text = exporters[job['kind']](job['document'])
    with open(path, 'x', encoding='utf-8', newline='\n') as file:
        file.write(text)
    return {'path': str(path), 'bytes': len(text.encode('utf-8')),
            'notes': chapters.export_notes(job['document'], job['kind'])}


def _exact(value, what):
    """A number from a job as a Fraction: a whole or decimal number, or 'n/d'. Refused in plain words when it is missing,
    not a number, infinite, not a number at all (NaN), a fraction with nothing to divide by, or past a trillion."""
    try:
        if isinstance(value, bool) or value is None:
            raise ValueError
        if isinstance(value, float) and (value != value or value in (float('inf'), float('-inf'))):
            raise ValueError
        result = Fraction(value.strip() if isinstance(value, str) else repr(value) if isinstance(value, float) else value)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        raise ValueError(f'{what} must be a number (or a fraction such as 25/24 whose bottom part is not zero).') from None
    if abs(result) > 10 ** 12:
        raise ValueError(f'{what} is too large.')
    return result


def _tools(job):
    """The tools a job that reads the media file needs; the worker passes them in `job['tools']`."""
    tools = job.get('tools')
    if not isinstance(tools, dict) or not tools.get('ffmpeg') or not tools.get('ffprobe'):
        raise ValueError('The media tools were not given to the job.')
    return tools


def picture_job(job, tools):
    """`--chapter-picture`: store a chapter picture from a frame of the file or from a picture file.

    job: {'path', 'frame' (a picture number from 0) or 'image' (a picture file), 'pictureFolder', 'hasVideo'}.
    Returns {'picture': {...}}."""
    import chapter_pictures
    folder = job.get('pictureFolder')
    if not isinstance(folder, str) or not folder:
        raise ValueError('The picture folder is needed.')
    if job.get('frame') is not None:
        return {'picture': chapter_pictures.grab_frame(
            job.get('path') or '', job['frame'], folder, tools, kind='png' if job.get('format') == 'png' else 'jpeg')}
    if isinstance(job.get('image'), str) and job['image']:
        picture, details = chapter_pictures.choose_image(job['image'], folder)
        return {'picture': picture, 'details': details}
    raise ValueError('Give a picture number (frame) or a picture file (image).')


def bars_job(job):
    """`--chapter-bars`: look for black bars on a stored chapter picture and, when there are some to offer, make the cropped
    picture so that the person can see both. job: {'pictureFolder', 'picture'}. Changes nothing in the chapters."""
    import chapter_pictures
    folder = job.get('pictureFolder')
    if not isinstance(folder, str) or not folder:
        raise ValueError('The picture folder is needed.')
    chapter_pictures.check_picture(job.get('picture'))
    return chapter_pictures.bars_preview(folder, job['picture'])


# The UIDs a job says tags point at (the app or worker read them with `tag_targets_of`); only whole numbers are kept.
def _target_list(job):
    """The `tagTargets` of a job as a list of whole numbers (a missing or malformed value gives an empty list)."""
    # A job without the field, or with something that is not a list, has no targets to avoid.
    values = job.get('tagTargets') if isinstance(job, dict) else None
    # Keep whole numbers only (bool is an int in Python, so it is named and refused).
    return [value for value in values if isinstance(value, int) and not isinstance(value, bool)] \
        if isinstance(values, list) else []


def exact_duration(path, tools):
    """The exact length of a Matroska file in whole nanoseconds from `mkvmerge -J`, or None when it cannot be read.

    FFprobe prints the length to six decimals (microseconds), so a chapter end worked out from the end of the file
    would be off by up to 999 ns (F5 of #392). MKVToolNix states the length as a whole number of nanoseconds
    (container.properties.duration). Needs tools['mkvmerge']; any failure gives None so the caller can fall back."""
    # Without mkvmerge there is no exact value.
    if not tools.get('mkvmerge'):
        # The caller falls back to the FFprobe length.
        return None
    # Any failure to run or read the tool is "not known", never a crash.
    try:
        # -J prints the identification of the file as JSON; the path is absolute so it is never read as an option.
        data = json.loads(_run([tools['mkvmerge'], '-J', str(Path(path).expanduser().absolute())]))
        # The length in nanoseconds, as a JSON whole number.
        value = data['container']['properties']['duration']
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        # Unknown, not wrong.
        return None
    # Only a positive whole number is a length.
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def tag_targets_of(path, tools):
    """The chapter and edition UIDs the tags of a Matroska file point at (a sorted list; empty when none or unreadable).

    Used so that a new UID never equals one a tag already aims at (F4 of #392). Needs tools['mkvextract']."""
    # No MKVToolNix, or not a Matroska file: nothing can be read, so nothing is avoided.
    if not tools.get('mkvextract') or Path(path).suffix.lower() not in MATROSKA:
        # An empty list is the safe answer.
        return []
    # A failure to read the tags must not stop the job; the random 64-bit UIDs make a clash very unlikely anyway.
    try:
        # `mkvextract <file> tags -` prints the tags as XML on standard output.
        data = _run([tools['mkvextract'], str(Path(path).expanduser().absolute()), 'tags', '-'])
    except (ValueError, OSError, subprocess.SubprocessError):
        # Nothing read.
        return []
    # The parser lives with the model so that every reader of tags agrees.
    return sorted(chapters.tag_target_uids(data))


def generate_job(job):
    """`--generate-edition`: build an ordered chapter set from a filter and say what it would be (D-239, D-240).

    job: {'document', 'request' (see edition_filter), 'source' (the media file; optional), 'duration' (ns; optional)}.
    Returns {'edition', 'preview', 'problems'} and changes nothing on disk or in the document: the app adds the set
    only when the person presses Add. A WebM document is refused because WebM does not keep the ordered flag.
    When 'source' is a Matroska file the exact length (`exact_duration`) and the tag targets are read from it."""
    # The editing code that holds the rules lives in its own module.
    import edition_filter
    # The document is the app's JSON; refuse a shape the model cannot read before anything uses it.
    document = job['document']
    # Same validation as every other chapter job.
    validate_shape(document)
    # WebM drops EditionFlagOrdered (see matroska_keep WEBM_DROPPED), so a generated set could not be kept.
    source = job.get('source')
    if document.get('origin') == 'webm' or (isinstance(source, str) and source.lower().endswith('.webm')):
        # A plain reason, as the plan for #392 requires.
        raise ValueError('A WebM file does not keep ordered chapter sets, so one cannot be made for it.')
    # The file's length and tag targets, when the file and the tools are there.
    duration, targets = job.get('duration'), _target_list(job)
    # Only a real file is read; anything else leaves the values from the job.
    if isinstance(source, str) and source and Path(source).is_file():
        # The tools the worker found itself (never the caller's).
        tools = job.get('tools') or {}
        # The exact length wins over a rounded one from the app.
        duration = exact_duration(source, tools) or duration
        # Add the UIDs tags point at to any the job already named.
        targets = sorted(set(targets) | set(tag_targets_of(source, tools)))
    # The length must be a whole number or absent.
    if isinstance(duration, bool) or not (duration is None or isinstance(duration, int)):
        # Refuse text, floats and the like rather than do inexact sums with them.
        raise ValueError('The length of the file must be a whole number of nanoseconds.')
    # The generator is pure: it returns the set, a preview and the problems.
    return edition_filter.generate(document, job.get('request') or {}, duration, targets)


def modify_job(job):
    """`--modify-chapters`: one bulk change of the editor's menu, done here so the app and the worker agree on it.

    job: {'document', 'action', 'edition', 'path' (the chapter, or [] for the whole set), ...}. Actions: shift
    (offsetMs), stretch (factor as 'n/d' or a number), language (language), renumber (pattern), sort, generate (step
    in ms, or parts, and pattern, language), duplicate-edition, duplicate-chapter, new-uid.
    """
    document = job['document']
    validate_shape(document)
    action = job.get('action')
    editions = document['editions']
    number = job.get('edition', 0)
    if not isinstance(number, int) or not 0 <= number < len(editions):
        raise ValueError('That chapter set does not exist.')
    edition = editions[number]
    if edition.get('readOnly'):
        raise ValueError(chapters.READ_ONLY_REASON)
    target = edition['chapters']
    path = job.get('path') or []
    node = None
    for position in path:
        if not isinstance(position, int) or not 0 <= position < len(target):
            raise ValueError('That chapter does not exist.')
        node = target[position]
        target = node['children']
    if action == 'shift':
        chapters.shift_times(target, round(_exact(job.get('offsetMs'), 'The shift') * 1_000_000))
    elif action == 'stretch':
        chapters.stretch_times(target, _exact(job.get('factor'), 'The factor'))
    elif action == 'language':
        chapters.set_language(target, job['language'])
    elif action == 'renumber':
        chapters.renumber(target, job.get('pattern', 'Chapter {n}'))
    elif action == 'sort':
        # An ordered set plays in the order it is stored, so sorting it by time would change what plays (D-238).
        if edition.get('ordered'):
            raise ValueError('This chapter set plays its chapters in the order they are stored, so it is not sorted by '
                             'time. Use Move Up and Move Down to change the order.')
        chapters.sort_chapters(target)
    elif action == 'generate':
        if node is None:
            raise ValueError('Choose the chapter to add sub-chapters to.')
        step = round(_exact(job['stepMs'], 'The step') * 1_000_000) if job.get('stepMs') else None
        chapters.generate_sub_chapters(node, step, job.get('parts'), job.get('pattern', 'Chapter {n}'),
                                       job.get('language', 'und'), chapters.used_uids(document, _target_list(job)))
    elif action == 'remove-pictures':
        chapters.apply_fix(document, {'fix': 'remove-pictures', 'path': [], 'edition': number})
    elif action == 'first-frames':
        import chapter_pictures
        source = Path(job.get('source') or '').expanduser().absolute()
        if not source.is_file() or not job.get('pictureFolder'):
            raise ValueError('The file and the picture folder are needed to take first frames.')
        if not chapters.plain_chapters(document):
            raise ValueError('There are no chapters to take pictures for.')
        chapter_pictures.first_frames(document, source, job['pictureFolder'], _tools(job), origin='frame')
    elif action == 'duplicate-edition':
        editions.insert(number + 1, chapters.duplicate(edition, chapters.used_uids(document, _target_list(job))))
        editions[number + 1]['default'] = False
    elif action == 'duplicate-chapter':
        if node is None:
            raise ValueError('Choose the chapter to duplicate.')
        siblings = edition['chapters']
        for position in path[:-1]:
            siblings = siblings[position]['children']
        siblings.insert(path[-1] + 1, chapters.duplicate(node, chapters.used_uids(document, _target_list(job))))
    else:
        raise ValueError('Unknown chapter action.')
    return {'document': document}
