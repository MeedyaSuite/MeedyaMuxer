#!/usr/bin/python3
# Run media inspection, remuxing, joining and metadata workflows for the macOS app.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://ffmpeg.org/ffmpeg-codecs.html

"""Local macOS GUI for verified remuxing and audio companions."""
from collections import Counter
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import timezone
from fractions import Fraction
from functools import lru_cache
import ctypes
import faulthandler
import filecmp
from html import escape
import hashlib
from itertools import zip_longest
import json
import mmap
import logging
import math
import os
import re
import shlex
import secrets
import shutil
import signal
import struct
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

import audio_export
import auro_detect
import caption_tracks
import chapter_files
import chapter_mp4
import chapter_save
import chapters
import embedded_captions
import flac_removal
import inventory
import job_progress
import leftovers
import join_space
import exact_sections
import exact_starts
import lead_in_checks
import loss_items
import flac_streaminfo
import pgs_sets
import trim_attachments
import mp4_audio_boxes
import audio_flags
import remux_trim
import lossless
import hdr_metadata
import job_control
import library_metadata as library
import matroska_details
import matroska_keep
import mp4_edits
import output_names
import picture_shapes
import plain_copy
import properties_ours
import properties_read
import web_optimised
import safe_xml
import ts_segments
import recording_details
import ffmpeg_choice
import trickplay
import video_preservation as stereo_video

LOG = logging.getLogger('MacRemuxHelper')


# Open a log for one job and direct crash traces to the same file.
def start_run_log():
    folder = Path.home() / 'Library' / 'Logs' / 'MacRemuxHelper'
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix='remux-', suffix='.log', dir=folder)
    except OSError:
        descriptor, name = tempfile.mkstemp(prefix='MacRemuxHelper-', suffix='.log')
    handler = logging.StreamHandler(os.fdopen(descriptor, 'a', encoding='utf-8'))
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    LOG.setLevel(logging.INFO)
    LOG.addHandler(handler)
    faulthandler.enable(file=handler.stream)
    if version := os.getenv('MEEDYA_APP_VERSION'):
        LOG.info('App version: %s', version)
    return Path(name), handler


# Detach and close the job handler so later jobs get independent logs.
def close_run_log(handler):
    faulthandler.disable()
    LOG.removeHandler(handler)
    handler.stream.close()
    handler.close()


# Keep the traceback in the run log and expose the failing stage to the caller.
def report_failure(stage, error):
    if isinstance(error, UnagreedLosses):
        # The app reads this line and offers the details to the user, who can then run the job again (D-113).
        items = loss_items.items_from_phrases(error.names, detail_approval.get('movie'),
                                              detail_approval.get('container') or '')
        # A loss of the video's own messages or setup data can never be agreed to; the app must not offer to (#220 S1).
        for item in items:
            item['approvable'] = item['kind'] not in loss_items.NEVER_APPROVED
        print('MEEDYA_UNAGREED_LOSSES=' + (f'{RUN_TOKEN}:' if RUN_TOKEN else '') + json.dumps(items), flush=True)
    LOG.error('%s failed', stage, exc_info=(type(error), error, error.__traceback__))
    # The message and the traceback can carry text from a file, so they are cleaned like any progress line.
    print(defang(f'{stage} failed: {type(error).__name__}: {error}'), file=sys.stderr, flush=True)
    print(defang(''.join(traceback.format_exception(type(error), error, error.__traceback__)).rstrip('\n')),
          file=sys.stderr, flush=True)


# Format a tool exit status and its stderr without treating a signal as a normal exit.
def command_failure(executable, status, stderr):
    if status < 0:
        try:
            name = signal.Signals(-status).name
        except ValueError:
            name = str(-status)
        result = f'terminated by signal {name} ({-status})' if name != str(-status) else f'terminated by signal {-status}'
    else:
        result = f'exited with status {status}'
    detail = stderr.strip()
    return RuntimeError(f'{Path(executable).name} {result}.' + (f'\n{detail}' if detail else ''))


# The token the app passed for this run, which the stopped-job line must carry (R9). None for an older app.
RUN_TOKEN = None


# Text that came from a file (a channel name, a tag, a file name) must not be able to pose as one of the worker's
# own lines to the app. Control characters other than line breaks and tabs are written as visible escapes, direction
# controls are dropped, and a line that starts with the worker's protocol prefix is stopped from doing so. U+2028 and
# U+2029 (and U+0085) also end a line for the app's line splitting, so they are written as escapes too.
def defang(message):
    text = ''.join('' if character in loss_items.BIDI_CONTROLS else
                   (character.encode('unicode_escape').decode('ascii')
                    if (unicodedata.category(character) == 'Cc' and character not in '\n\t')
                    or character in '\u2028\u2029' else character)
                   for character in str(message))
    return '\n'.join(('| ' + line if line.lstrip().upper().startswith('MEEDYA_') else line)
                      for line in text.split('\n'))


# Send a user-facing status line to both the job log and the app transcript.
def progress(message):
    message = defang(message)
    LOG.info('%s', message)
    print(message, flush=True)


# Find an executable in the ordered trusted directories, or return no match.
def find_tool(name, directories):
    for directory in directories:
        path = Path(directory, name)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


# The MKVToolNix programs the app uses. A copy is bundled in the app (D-059).
MKV_TOOLS = ('mkvmerge', 'mkvpropedit', 'mkvextract', 'mkvinfo')
# Where a copy the user installed themselves can be. The official MKVToolNix app is listed last.
MKV_INSTALLED_DIRECTORIES = ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin',
                             '/Applications/MKVToolNix.app/Contents/MacOS')


# The folder holding the bundled MKVToolNix programs (beside the worker's own folder: Contents/MacOS/mkvtoolnix).
def bundled_mkv_directory():
    return Path(__file__).resolve().parent.parent / 'MacOS' / 'mkvtoolnix'


# The version a MKVToolNix program reports, such as (103, 0), or None when it cannot say. Asked once per path.
@lru_cache(maxsize=None)
def mkv_tool_version(path):
    try:
        result = subprocess.run((path, '--version'), capture_output=True, text=True, timeout=30,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'\bv(\d+(?:\.\d+)*)', result.stdout) if result.returncode == 0 else None
    return tuple(int(part) for part in found.group(1).split('.')) if found else None


# Choose the MKVToolNix program to run (D-059): the bundled one, unless a copy the user installed reports a newer
# version. The user's own copy is only ever read and run, never changed. Returns (path, 'bundled' or 'installed',
# version) or None when neither exists.
def choose_mkv_tool(name):
    bundled = find_tool(name, (str(bundled_mkv_directory()),))
    # Every folder that has the program is asked, and the newest copy wins; on a tie the earlier folder does (#183).
    found = [path for directory in MKV_INSTALLED_DIRECTORIES if (path := find_tool(name, (directory,)))]
    installed = max(found, key=lambda path: mkv_tool_version(path) or (), default=None) if len(found) > 1 else (
        found[0] if found else None)
    if bundled and installed:
        # The same file reached twice is not a newer copy.
        if Path(bundled).resolve() == Path(installed).resolve():
            installed = None
    if bundled and installed:
        have, other = mkv_tool_version(bundled), mkv_tool_version(installed)
        if have is not None and other is not None and other > have:
            return installed, 'installed', other
        return bundled, 'bundled', have
    if bundled:
        return bundled, 'bundled', mkv_tool_version(bundled)
    if installed:
        return installed, 'installed', mkv_tool_version(installed)
    return None


# The path of a MKVToolNix program, or None when there is none. Use this where the program is optional.
def mkv_tool_path(name):
    chosen = choose_mkv_tool(name)
    if chosen and name == 'mkvmerge' and chosen not in MKV_LOGGED:
        # The Run Log says which copy is in use, once for each choice.
        MKV_LOGGED.append(chosen)
        LOG.info('MKVToolNix %s (%s copy) at %s', '.'.join(map(str, chosen[2] or ())) or 'unknown version',
                 chosen[1], chosen[0])
    return chosen[0] if chosen else None


MKV_LOGGED = []


# Resolve a required tool and fail early when it is missing. Prefer bundled MediaInfo.
def tool(name):
    if name in MKV_TOOLS:
        path = mkv_tool_path(name)
        if path is None:
            raise RuntimeError(f'{name} was not found.')
        return path
    directories = ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin')
    if name in ffmpeg_choice.PROGRAMS and (chosen := ffmpeg_choice.override_directory()):
        # A folder named by MEEDYA_FFMPEG_DIR (D-200) is looked at first; the installed copy is the fallback.
        if found := find_tool(name, (chosen,)):
            return found
    if name == 'mediainfo':
        bundled = Path(__file__).resolve().parent.parent / 'MacOS' / name
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
    if name in {'ffmpeg', 'ffprobe', 'qt-faststart'}:
        directories = ('/opt/homebrew/opt/ffmpeg-full/bin', '/usr/local/opt/ffmpeg-full/bin',
                       *directories, '/opt/homebrew/opt/ffmpeg/bin', '/usr/local/opt/ffmpeg/bin')
    path = find_tool(name, directories)
    if path is None:
        raise RuntimeError(f'{name} was not found.')
    return path


recording_details.find_ffprobe_with(lambda: tool('ffprobe'))


# Find the FDK-enabled FFmpeg independently of the general remux binary.
def fdk_ffmpeg():
    script = Path(__file__).resolve()
    bundled = script.parent.parent / 'MacOS' / 'ffmpeg-fdk'
    if bundled.is_file():
        return str(bundled)
    for app in ('MeedyaMuxer.app', 'Meedya Remux Helper.app'):
        local_build = script.parent.parent / 'build' / app / 'Contents' / 'MacOS' / 'ffmpeg-fdk'
        if local_build.is_file():
            return str(local_build)
    return tool('ffmpeg')


# Clamp saved FDK VBR settings to the range the encoder accepts.
def fdk_vbr_mode():
    mode = os.environ.get('MEEDYA_FDK_VBR', '3')
    return mode if mode in ('1', '2', '3', '4', '5') else '3'


# Capture tool output and turn a failed exit into an exception containing its diagnostics.
def run(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise command_failure(args[0], result.returncode, result.stderr)
    return result.stdout


# The same, with the output as bytes.
def run_bytes(*args):
    result = subprocess.run(args, capture_output=True)
    if result.returncode:
        raise command_failure(args[0], result.returncode, result.stderr.decode(errors='replace'))
    return result.stdout


# Read FFprobe JSON and restore QuickTime characteristics that it does not expose directly.
def probe(path, timeout=None):
    command = (tool('ffprobe'), '-v', 'error', '-show_streams', '-show_stream_groups', '-show_chapters', '-show_format',
               '-show_data_hash', 'sha256', '-of', 'json', str(path))
    try:
        media = json.loads(run(*command) if timeout is None else run_with_timeout(*command, timeout=timeout))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'The file could not be listed within {timeout} seconds.') from None
    return finish_probe(path, media)


# What `probe` adds to FFprobe's own JSON: QuickTime characteristics, hidden chapter picture tracks taken out. Also used by
# the Properties command, which runs FFprobe itself under a time limit and then finishes the output here.
def finish_probe(path, media):
    if 'mp4' in media.get('format', {}).get('format_name', '').split(','):
        tags = library.mp4_characteristic_ids(
            path, prefixes=(b'public.', library.LEGACY_ORIGINAL_TRACK_TAG, library.TRACK_METADATA_TAG_PREFIX))
        characteristics = {}
        for value, ids in tags.items():
            if value.startswith(b'public.') or value == library.LEGACY_ORIGINAL_TRACK_TAG:
                for track_id in ids:
                    characteristics.setdefault(track_id, set()).add(value)
        track_metadata = {}
        for value, ids in tags.items():
            if value.startswith(library.TRACK_METADATA_TAG_PREFIX):
                entry = value[len(library.TRACK_METADATA_TAG_PREFIX):].decode('utf-8')
                key, _, text = entry.partition(':')
                if key in library.TRACK_METADATA_KEYS:
                    for track_id in ids:
                        track_metadata.setdefault(track_id, {})[key] = text
        for track in media['streams']:
            if not track.get('id'):
                continue
            track_id = int(track['id'], 0)
            flags = track['disposition']
            values = characteristics.get(track_id, set())
            if track['codec_type'] == 'audio' and library.AUDIO_DESCRIPTION_TAG in values:
                flags.update(visual_impaired=1, descriptions=0)
            if values & {library.ORIGINAL_TRACK_TAG, library.LEGACY_ORIGINAL_TRACK_TAG}:
                flags['original'] = 1
            if track['codec_type'] == 'audio' and library.DUBBED_TAG in values:
                flags['dub'] = 1
            if track['codec_type'] == 'subtitle':
                if library.FORCED_SUBTITLES_TAG in values:
                    flags['forced'] = 1
                if {library.TRANSCRIBES_DIALOG_TAG, library.DESCRIBES_SOUND_TAG} <= values:
                    flags['hearing_impaired'] = 1
            if track_id in track_metadata:
                track.setdefault('tags', {}).update(track_metadata[track_id])
        restore_cover_details(path, media)
    # The hidden picture track of chapter pictures (FFmpeg lists it as a picture stream marked timed_thumbnails) is not a
    # cover picture or a video: it is carried by the chapter writer (D-125). It is found by the `chap` reference that
    # names it, wherever it sits among the tracks, and taken out of the list; every other stream keeps its own index,
    # which the remux uses to find it. Where the reference cannot be read, a marked picture stream at the end goes.
    streams = media.get('streams', [])
    hidden = hidden_picture_track_ids(path) if 'mp4' in media.get('format', {}).get('format_name', '').split(',') else set()
    if hidden:
        streams[:] = [stream for stream in streams
                      if not (stream.get('disposition', {}).get('timed_thumbnails') and stream.get('id')
                              and int(stream['id'], 0) in hidden)]
    while streams and streams[-1].get('disposition', {}).get('timed_thumbnails'):
        streams.pop()
    return media


# The properties of one file for the Properties tab: tools in parallel with limits, revisions through files (D-192).
PROPERTIES_PROBE_OPTIONS = ('-v', 'error', '-show_streams', '-show_stream_groups', '-show_chapters', '-show_format',
                            '-show_data_hash', 'sha256', '-of', 'json')


def first_line(*command):
    result = properties_read.run_tool(command, 5, 65536, None, 'The program')
    lines = result.out.decode('utf-8', 'replace').strip().splitlines() if result.state == 'done' else []
    return lines[-1].strip() if command[-1] == '--Version' and lines else (lines[0].strip() if lines else '')


def read_chapter_document(path):
    """The chapters of a file for the Properties read, whose programs have a time limit and an output cap."""
    with chapter_files.bounded():
        return chapter_files.read_document(path, chapter_tools())


def properties_plan(path):
    """What `properties_read.read_properties` needs: the programs to run and the checks to make for this file."""
    try:
        ffprobe = tool('ffprobe')
    except RuntimeError:
        ffprobe = None
    mediainfo = os.environ.get('MEEDYA_MEDIAINFO') or None
    if mediainfo and not os.access(mediainfo, os.X_OK):
        mediainfo = None
    if not mediainfo:
        try:
            mediainfo = tool('mediainfo')
        except RuntimeError:
            mediainfo = None
    versions = {}
    if ffprobe:
        versions['ffprobe'] = first_line(ffprobe, '-version').replace('ffprobe version ', '').split(' Copyright')[0]
    if mediainfo:
        versions['mediainfo'] = first_line(mediainfo, '--Version').replace('MediaInfoLib - ', '')
    versions['ours'] = os.environ.get('MEEDYA_APP_BUILD', '')
    cache = os.environ.get('MEEDYA_PROPERTIES_CACHE') or None
    return {
        'ffprobe': [ffprobe, *PROPERTIES_PROBE_OPTIONS, path] if ffprobe else None,
        'mediainfo': [mediainfo, '--Output=JSON', '--Full', path] if mediainfo else None,
        'mediainfo_text': [mediainfo, path] if mediainfo else None,
        'mediainfo_full': [mediainfo, '--Full', path] if mediainfo else None,
        'versions': versions, 'cache': cache, 'build': os.environ.get('MEEDYA_APP_BUILD', ''),
        'after_ffprobe': lambda media: finish_probe(path, media),
        'make_checks': lambda movie, info: properties_ours.make_checks(sys.modules[__name__], properties_read.run_tool,
                                                                       path, movie, info)}


def run_properties(path):
    """`--properties <path>`: print MEEDYA_PROPERTIES_FILE=<json file> for each revision and MEEDYA_PROPERTIES_STATUS=<text>."""
    try:
        properties_read.regular_file(path)
    except ValueError as error:
        print(f'MEEDYA_PROPERTIES_ERROR={error}', flush=True)
        raise SystemExit(2)
    try:   # the words and the file names are UTF-8 whatever the person's locale says (a non-UTF-8 LANG would break printing)
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    signal.signal(signal.SIGTERM, lambda *_: (properties_read.stop_all(), os._exit(properties_read.STOPPED)))
    properties_read.worker_mode()
    properties_read.read_properties(
        path, properties_plan(path), lambda name: print(f'MEEDYA_PROPERTIES_FILE={name}', flush=True),
        lambda text: print(f'MEEDYA_PROPERTIES_STATUS={text}', flush=True))
    sys.stdout.flush()
    # A check that was stopped may still be running in a thread; the program ends here whatever it is doing, after any
    # program such a thread started in the meantime has been stopped too.
    properties_read.stop_all()
    os._exit(0)


# The track numbers of the hidden picture tracks of chapter pictures in an MP4, M4A or MOV file: the tracks that a `chap`
# reference names and that hold one picture for each chapter (D-125). An empty set when the file has none or cannot be read.
def hidden_picture_track_ids(path):
    try:
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
        return set(chapter_mp4.plan_all(movie)[1])
    except (OSError, ValueError, KeyError, struct.error, IndexError):
        return set()


# Give MP4 and MOV cover pictures back the names and descriptions kept beside them.
def restore_cover_details(path, media):
    pictures = [track for track in media['streams'] if track.get('disposition', {}).get('attached_pic')]
    if not pictures:
        return
    try:
        details = library.mp4_cover_details(path)
    except (OSError, KeyError, ValueError, struct.error):
        LOG.info('Could not read cover picture names.', exc_info=True)
        return
    if len(details) != len(pictures):
        return
    for track, entry in zip(pictures, details):
        track.setdefault('tags', {}).update({key: value for key, value in entry.items() if isinstance(value, str)})
    tags = media.get('format', {}).get('tags', {})
    for key in [key for key in tags if key.casefold() == library.COVER_DETAILS_LABEL.casefold()]:
        del tags[key]


PICTURE_TYPES = {'mjpeg': ('image/jpeg', '.jpg'), 'png': ('image/png', '.png'), 'gif': ('image/gif', '.gif'),
                 'bmp': ('image/bmp', '.bmp'), 'webp': ('image/webp', '.webp'), 'tiff': ('image/tiff', '.tif')}
QUICKTIME_PICTURES = {'mjpeg', 'png', 'bmp'}
# Pictures MKV holds as plain attachments that FFmpeg does not report as cover pictures (measured: WebP). To MP4 and MOV they are
# carried as covers after conversion to JPEG (D-131).
CONVERTIBLE_COVER_MIMES = {'image/webp', 'image/tiff', 'image/avif', 'image/heic', 'image/jxl'}
COVER_ADVICE = 'Agree to the cover picture being converted, or choose MKV, which keeps it as it is.'


def converts_cover(stream, extension):
    """True when `stream` is a cover picture (or an image attachment taken as one) that an MP4 or MOV cannot hold as it is, and
    so is converted to JPEG at most 5000 pixels (D-131). MKV keeps carried covers as they are."""
    if extension not in QUICKTIME_EXTENSIONS:
        return False
    if stream.get('disposition', {}).get('attached_pic'):
        return stream.get('codec_name') not in QUICKTIME_PICTURES
    return (stream.get('codec_type') == 'attachment'
            and str(stream.get('tags', {}).get('mimetype', '')).lower() in CONVERTIBLE_COVER_MIMES)


def cover_bytes(source, stream):
    """The bytes of a carried cover: a picture track is copied out, an attachment is dumped."""
    if stream.get('codec_type') != 'attachment':
        return picture_bytes(source, stream['index'])
    with tempfile.TemporaryDirectory(prefix='.cover-') as scratch:
        target = Path(scratch) / 'attachment'
        subprocess.run((tool('ffmpeg'), '-v', 'error', '-nostdin', '-y', f'-dump_attachment:{stream["index"]}', str(target),
                        '-i', str(source)), capture_output=True)   # FFmpeg exits 1 here: it has no output file
        try:
            return target.read_bytes()
        except OSError:
            raise RuntimeError(f'The picture on track {stream["index"] + 1} could not be read.') from None


def cover_conversion_name(stream):
    kind = stream.get('codec_name') if stream.get('codec_name') not in (None, 'unknown') else \
        str(stream.get('tags', {}).get('mimetype', 'image/picture')).split('/')[-1]
    return {'mjpeg': 'JPEG', 'webp': 'WebP', 'gif': 'GIF', 'tiff': 'TIFF', 'png': 'PNG', 'bmp': 'BMP'}.get(kind, kind.upper())


def cover_conversion_phrase(stream, container, before, after):
    """One loss phrase for a converted cover. Its detail in brackets (the sizes) is left out of its approval name, so the
    phrase the person approved before the job and the one made at the job are the same item."""
    return (f'cover picture converted: the cover picture on track {stream["index"] + 1} is converted from '
            f'{cover_conversion_name(stream)} to JPEG, because {container} files hold JPEG, PNG and BMP cover pictures '
            f'({before[0]} x {before[1]} to {after[0]} x {after[1]})')


def predicted_cover_conversions(path, errors):
    """{container: [phrase]} for the cover pictures an offered MP4 or MOV would have to convert, from the headers only."""
    import image_rules
    try:
        movie = probe(path)
    except (RuntimeError, ValueError, OSError):
        return {}
    result = {}
    for container, blockers in errors.items():
        extension = f'.{container.lower()}'
        if extension in AUDIO_COVER_HOLDS and not (blockers and 'omit' in blockers):
            covers = audio_export.cover_pictures(movie)[:1]
            if covers and not audio_export.has_apac(movie):
                try:
                    data = picture_bytes(path, covers[0]['index'])
                except (RuntimeError, OSError):
                    LOG.warning('A cover picture could not be read for the prediction.', exc_info=True)
                    continue
                kind, before, after = audio_cover_decision(data, covers[0], extension)
                if kind == 'convert':
                    result[container] = [audio_cover_phrase(covers[0], extension, before, after)]
            continue
        if extension not in QUICKTIME_EXTENSIONS or (blockers and 'omit' in blockers):
            continue
        phrases = []
        for stream in movie['streams']:
            if not converts_cover(stream, extension):
                continue
            try:
                _, before, after = image_rules.predict_carried_cover(cover_bytes(path, stream))
            except (image_rules.PictureRefused, RuntimeError, OSError):
                LOG.warning('A cover picture could not be read for the prediction.', exc_info=True)
                continue
            phrases.append(cover_conversion_phrase(stream, container, before, after))
        if phrases:
            result[container] = phrases
    return result


# What an audio output holds as a cover picture without changing it (D-131). FLAC and OGG hold JPEG and PNG, M4A also BMP.
AUDIO_COVER_HOLDS = {'.flac': ('mjpeg', 'png'), '.ogg': ('mjpeg', 'png'), '.m4a': ('mjpeg', 'png', 'bmp')}


def audio_cover_limit(extension):
    """The most bytes the output's cover picture may have (FLAC: 8 MB; OGG: 1 MB, because a large comment header can stop
    hardware players), or None for no limit of its own (M4A)."""
    import image_rules
    return {'.ogg': image_rules.BYTE_LIMIT['ogg-cover'], '.flac': image_rules.BYTE_LIMIT['cover']}.get(extension)


def audio_cover_decision(data, stream, extension):
    """What an audio output does with the cover picture `data` of track `stream`, decided the same way before the job (the
    lists) and at the job: ('keep', info) when it is stored as it is, ('convert', size before, size after) when it must be made
    a JPEG first (an item the person approves), ('lost', None, None) when it cannot be read, so it is left out."""
    import chapter_pictures
    import image_rules
    limit = audio_cover_limit(extension)
    codec = stream.get('codec_name')
    try:
        if codec in AUDIO_COVER_HOLDS[extension] and (limit is None or len(data) <= limit):
            info = None
            if extension != '.m4a':
                info = chapter_pictures.jpeg_info(data) if codec == 'mjpeg' else chapter_pictures.png_info(data)
            return 'keep', info, None
        _, before, after = image_rules.predict_carried_cover(data)
        return 'convert', before, after
    except (image_rules.PictureRefused, ValueError):
        return 'lost', None, None


def audio_cover_phrase(stream, extension, before, after):
    """The loss phrase for a cover picture an audio output converts (the same words before and during the job)."""
    container = extension[1:].upper()
    limit = audio_cover_limit(extension)
    names = [{'mjpeg': 'JPEG', 'png': 'PNG', 'bmp': 'BMP'}[codec] for codec in AUDIO_COVER_HOLDS[extension]]
    held = ', '.join(names[:-1]) + ' and ' + names[-1]
    why = (f'{container} files hold {held} cover pictures' if stream.get('codec_name') not in AUDIO_COVER_HOLDS[extension]
           else f'{"an" if extension in (".ogg", ".m4a") else "a"} {container} file holds a cover picture of at most '
                f'{limit // 1_000_000} MB')
    return (f'cover picture converted: the cover picture on track {stream["index"] + 1} is converted from '
            f'{cover_conversion_name(stream)} to JPEG, because {why} ({before[0]} x {before[1]} to {after[0]} x {after[1]})')


def audio_cover_left_out(source, extension, movie):
    """['the cover picture on track N (it could not be read)'], or [] : the cover picture that an audio output leaves out
    because it cannot be read. The lists before the job and the job itself both ask this."""
    covers = audio_export.cover_pictures(movie)[:1]
    if not covers or extension not in AUDIO_COVER_HOLDS or audio_export.has_apac(movie):
        return []
    try:
        data = picture_bytes(source, covers[0]['index'])
    except (RuntimeError, OSError):
        return [f'the cover picture on track {covers[0]["index"] + 1} (it could not be read)']
    if audio_cover_decision(data, covers[0], extension)[0] == 'lost':
        return [f'the cover picture on track {covers[0]["index"] + 1} (it could not be read)']
    return []


def plan_audio_cover(source, movie, extension, stage, report):
    """The first cover picture of a file saved as FLAC, OGG or M4A (D-131): None for other outputs, for a file with no cover and
    for a cover the output stores as it is (M4A), else {'data', 'width', 'height', 'mime', 'path'?, 'comment'?}, or
    {'omit': True} for a cover that cannot be read: it is left out and the file is still saved (it was listed as left out
    before the job). A cover that is not held as it is, or is too big for the output, is converted to JPEG and the change is
    an item the person approves first."""
    import image_rules
    covers = audio_export.cover_pictures(movie)[:1]
    if not covers or extension not in AUDIO_COVER_HOLDS:
        return None
    stream = covers[0]
    lost = {'omit': True}
    try:
        data = picture_bytes(source, stream['index'])
    except (RuntimeError, OSError):
        return lost   # the picture cannot even be taken out of the file: it is left out, and was listed as left out
    kind, first, second = audio_cover_decision(data, stream, extension)
    if kind == 'lost':
        return lost
    if kind == 'keep':
        if extension == '.m4a':
            return None
        mime = 'image/jpeg' if stream.get('codec_name') == 'mjpeg' else 'image/png'
        result = {'data': data, 'width': first['width'], 'height': first['height'], 'mime': mime}
    else:
        phrase = audio_cover_phrase(stream, extension, first, second)
        agree_to_losses([phrase], report, COVER_ADVICE)
        try:
            done = image_rules.convert_carried_cover(data, max_bytes=audio_cover_limit(extension))
        except image_rules.PictureRefused:
            report(f'The cover picture on track {stream["index"] + 1} could not be converted, so it is left out. '
                   'The audio was copied as it is.')
            return lost
        result = {'data': done['data'], 'width': done['width'], 'height': done['height'], 'mime': 'image/jpeg'}
    if extension in ('.flac', '.m4a') and result['data'] is not data:
        path = Path(stage) / 'cover.jpg'
        path.write_bytes(result['data'])
        result['path'] = path
    if extension == '.ogg':
        result['comment'] = Path(stage) / 'cover.ffmeta'
        audio_export.comment_file(result['comment'], result['data'], result['width'], result['height'], result['mime'],
                                  audio_export.picture_type(stream))
    return result


def plan_cover_conversions(source, covers, extension):
    """{stream index: {'data', 'phrase', 'width', 'height'}} for the carried covers an MP4 or MOV output converts. Raises
    RuntimeError with a plain sentence when a cover cannot be read."""
    import image_rules
    changes = {}
    for stream in covers:
        if not converts_cover(stream, extension):
            continue
        try:
            done = image_rules.convert_carried_cover(cover_bytes(source, stream))
        except image_rules.PictureRefused as refused:
            raise RuntimeError(str(refused)) from None
        phrase = cover_conversion_phrase(stream, extension[1:].upper(), done['source_size'], (done['width'], done['height']))
        changes[stream['index']] = {'data': done['data'], 'phrase': phrase, 'width': done['width'],
                                    'height': done['height']}
    return changes


# Read one attached picture exactly as it is stored.
def picture_bytes(source, index):
    ffmpeg = tool('ffmpeg')
    result = subprocess.run((ffmpeg, '-v', 'error', '-nostdin', '-i', str(source), '-map', f'0:{index}',
                             '-frames:v', '1', '-c', 'copy', '-f', 'image2pipe', '-'), capture_output=True)
    if result.returncode:
        raise command_failure(ffmpeg, result.returncode, result.stderr.decode(errors='replace'))
    return result.stdout


# Hash encoded packets by stream to check copied media without decoding it.
def packet_hashes(path):
    command = [tool('ffprobe'), '-v', 'error', '-show_packets',
               '-show_entries', 'packet=stream_index,data_hash',
               '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path)]
    hashes = {}
    with tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            for line in process.stdout:
                fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
                if 'stream_index' in fields and 'data_hash' in fields:
                    digest = hashes.setdefault(int(fields['stream_index']), hashlib.sha256())
                    digest.update(bytes.fromhex(fields['data_hash'].split(':', 1)[1]))
            if status := process.wait():
                errors.seek(0)
                raise command_failure(command[0], status, errors.read())
    return {index: digest.hexdigest() for index, digest in hashes.items()}


# Hash a stream's copied bytes without regard to where its packets are divided.
def copied_stream_hash(path, index):
    return run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-i', str(path),
               '-map', f'0:{index}', '-c', 'copy', '-f', 'md5', 'pipe:1').strip()


# Hash decoded PCM so equivalent lossless encodings can be compared.
def decoded_pcm_hash(path, index, codec='pcm_s32le', audio_filter=None, decoder=None):
    filters = ('-af', audio_filter) if audio_filter else ()
    decoder_option = (f'-c:{index}', decoder) if decoder else ()
    digest = run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', *decoder_option, '-i', str(path),
                 '-map', f'0:{index}', *filters, '-c:a', codec, '-f', 'hash', '-hash', 'sha256', '-').strip()
    if not digest.startswith('SHA256=') or digest == f'SHA256={hashlib.sha256().hexdigest()}':
        raise ValueError(f'No decoded PCM could be verified for track {index + 1}.')
    return digest


# MakeMKV and MKVToolNix write track statistics with a language suffix, such as BPS-eng.
LOCALISED_STATISTIC = re.compile(
    r'(?:bps|duration|number_of_frames|number_of_bytes|_statistics_\w+)-[a-z]{3}', re.I)
STATISTIC_TAG = re.compile(
    r'(?:bps|duration|number_of_frames|number_of_bytes|_statistics_\w+?)(?:-[a-z]{3})?', re.I)


# Normalize tag keys while excluding values that muxers regenerate.
def user_tags(data):
    generated = {'encoder', 'duration', 'bps', 'number_of_frames', 'number_of_bytes',
                 '_statistics_writing_app', '_statistics_writing_date_utc', '_statistics_tags',
                 'major_brand', 'minor_version', 'compatible_brands'}
    # MakeMKV's SOURCE_ID-eng is the same disc track identifier that QuickTime output keeps as source_id.
    return {re.sub(r'^source_id-[a-z]{3}$', 'source_id', k.lower()): v for k, v in data.get('tags', {}).items()
            if k.lower() not in generated and not LOCALISED_STATISTIC.fullmatch(k)}


# Drop routine default service information before comparing playback metadata.
def significant_side_data(stream):
    return [item for item in stream.get('side_data_list', [])
            if item != {'side_data_type': 'Audio Service Type', 'service_type': 0}]


# Normalize representation differences before comparing HDR or other side data.
def comparable_side_data(item, quantize_mastering=False):
    if item.get('side_data_type') != 'Mastering display metadata':
        return item
    result = dict(item)
    for field in ('red_x', 'red_y', 'green_x', 'green_y', 'blue_x', 'blue_y',
                  'white_point_x', 'white_point_y', 'min_luminance', 'max_luminance'):
        if field in result:
            try:
                value = Fraction(result[field])
                if quantize_mastering and value >= 0:
                    scale = 10000 if field.endswith('_luminance') else 50000
                    value = Fraction(int(value * scale + Fraction(1, 2)), scale)
                result[field] = str(value)
            except (TypeError, ValueError, ZeroDivisionError):
                pass
    return result


# Resolve QuickTime chapter references so their internal streams are not treated as captions.
def chapter_index_streams(path, movie):
    if not movie.get('chapters') or 'mov' not in movie['format']['format_name'].split(','):
        return set()
    candidates = {int(stream['id'], 0): stream['index'] for stream in movie['streams']
                  if stream['codec_type'] == 'data' and stream.get('codec_tag_string') == 'text'
                  and stream.get('id')}
    if not candidates:
        return set()
    chapter_ids = set()
    with Path(path).open('rb') as file:
        for kind, offset, size, header in library.find_boxes(file, 0, os.fstat(file.fileno()).st_size):
            if kind != b'moov':
                continue
            file.seek(offset + header)
            for track_kind, track in library.atoms(file.read(size - header)):
                if track_kind != b'trak':
                    continue
                for reference_kind, reference in library.atoms(track):
                    if reference_kind != b'tref':
                        continue
                    for subtype, ids in library.atoms(reference):
                        if subtype == b'chap' and len(ids) % 4 == 0:
                            chapter_ids.update(int.from_bytes(ids[i:i+4], 'big') for i in range(0, len(ids), 4))
    return {candidates[track_id] for track_id in chapter_ids if track_id in candidates}


def side_data_key(items):
    """Order-independent comparison key: container hops can reorder side data, values must still match."""
    return sorted(json.dumps(item, sort_keys=True, default=str) for item in items)


# MP4's one "caption" role is read back as both hearing impaired and captions, while MKV and MOV
# record only hearing impaired. On a subtitle already marked hearing impaired the two say the same.
def comparable_disposition(source, output, after_format):
    old, new = source.get('disposition'), output.get('disposition')
    if (source.get('codec_type') != 'subtitle' or not old or not new
            or not old.get('hearing_impaired') or not new.get('hearing_impaired')):
        return old, new
    names = after_format.get('format_name', '').split(',')
    quicktime = after_format.get('tags', {}).get('major_brand', '').strip() == 'qt'
    gained = new.get('captions') and not old.get('captions') and 'mp4' in names and not quicktime
    lost = old.get('captions') and not new.get('captions') and ('matroska' in names or quicktime)
    if gained or lost:
        return dict(old, captions=0), dict(new, captions=0)
    return old, new


# The colour value a video states inside itself, read from its first decoded picture, or None when it cannot be read.
def video_own_colour(movie, stream, field):
    path = movie.get('format', {}).get('filename')
    if not path or not Path(path).is_file() or stream.get('codec_type') != 'video':
        return None
    try:
        output = run_with_timeout(
            tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']), '-read_intervals', '%+#1',
            '-show_frames', '-show_entries', f'frame={field}', '-of', 'json', str(path), timeout=120)
        return (json.loads(output).get('frames') or [{}])[0].get(field)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return None


# Compare expected and written tracks before publication, including playback-affecting fields.
def verify_metadata(before, after, verify_fallbacks_separately=False, quantize_both=False, shape_tracks=()):
    old, new = before['streams'], after['streams']
    if len(old) != len(new):
        raise RuntimeError(f'Track count changed. Expected {len(old)} media tracks and found {len(new)}.')
    properties = ('codec_name', 'codec_type', 'width', 'height', 'sample_aspect_ratio',
                  'pix_fmt', 'sample_rate', 'channels', 'channel_layout', 'bits_per_raw_sample',
                  'color_space', 'color_transfer', 'color_primaries', 'color_range')
    mastering_to_quicktime = (
        'matroska' in before['format'].get('format_name', '').split(',')
        and 'mov' in after['format'].get('format_name', '').split(','))
    for source, output in zip(old, new):
        prefix = f'Track {source["index"] + 1}'
        # Extract native signaling used by the output verification step.
        def side_data(stream, quantize=False):
            items = [comparable_side_data(item, quantize) for item in significant_side_data(stream) if not (
                verify_fallbacks_separately and item.get('side_data_type', '').casefold() == 'fallback track')]
            return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
        original_side_data = side_data(source, mastering_to_quicktime or quantize_both)
        written_side_data = side_data(output, quantize_both)
        if original_side_data != written_side_data:
            raise RuntimeError(f'{prefix} changed its side data list. '
                               f'Expected {original_side_data!r}, found {written_side_data!r}.')
        for field in properties + ('disposition',):
            # A track written with one description for each picture shape shows FFprobe only one of them (#215).
            if field in ('sample_aspect_ratio', 'display_aspect_ratio') and source['index'] in shape_tracks:
                continue
            if field == 'channel_layout' and source.get(field) in (None, 'unknown'):
                # Matroska PCM often records only a channel count. Naming plain mono or stereo changes nothing.
                if output.get(field) == {1: 'mono', 2: 'stereo'}.get(source.get('channels')):
                    continue
                # MP4 and MOV must name surround PCM. The standard name keeps every channel in order.
                if (str(source.get('codec_name', '')).startswith('pcm_')
                        and output.get(field) == {6: '5.1', 8: '7.1'}.get(source.get('channels'))):
                    continue
            # The reverse: Matroska holds only the channel count of PCM, where one channel already means
            # mono and two mean left and right. Any other name would be lost, so it still stops the job.
            if (field == 'channel_layout' and {'matroska', 'mov'} & set(after['format'].get('format_name', '').split(','))
                    and str(source.get('codec_name', '')).startswith('pcm_')
                    and output.get(field) in (None, 'unknown')
                    and source.get(field) == {1: 'mono', 2: 'stereo'}.get(output.get('channels'))):
                continue
            expected_value, found_value = source.get(field), output.get(field)
            # An MP4 or MOV records no colour range when none is tagged, which a player reads as limited (tv), the
            # same as Matroska's default. An unspecified range is therefore equal to limited there (#17). Full
            # range (pc) turning unspecified is still a change.
            if (field == 'color_range' and expected_value == 'tv' and found_value in (None, 'unknown', 'unspecified')
                    and 'mov' in after['format'].get('format_name', '').split(',')):
                continue
            # A container that states no colour (FFmpeg's libx265 MKV states only the matrix) leaves the value to the video
            # itself, and an MP4 or MOV reads it from there. When the video's own value is the one now stated, nothing
            # changed (R9). A different value still fails.
            if (field in ('color_transfer', 'color_primaries', 'color_space')
                    and expected_value in (None, 'unknown', 'unspecified')
                    and found_value not in (None, 'unknown', 'unspecified')
                    and video_own_colour(before, source, field) == found_value):
                continue
            if field == 'disposition':
                expected_value, found_value = comparable_disposition(source, output, after['format'])
            if expected_value != found_value:
                raise RuntimeError(f'{prefix} changed its {field.replace("_", " ")}.')
        tags = user_tags(output)
        for name, value in user_tags(source).items():
            # MP4 and MOV hold a track's title as its handler name or as the 'name' entry FFmpeg reads back (#175).
            if tags.get(name) == value or (name == 'title' and value in (tags.get('handler_name'), tags.get('name'))):
                continue
            if (name == 'creation_time' and tags.get('source_creation_time') == value
                    and 'matroska' in after['format']['format_name'].split(',')):
                continue
            if name == 'language' and value == 'und' and name not in tags:
                continue
            # A blank vendor code records nothing, so FFmpeg stamping its own loses nothing.
            if name == 'vendor_id' and value == '[0][0][0][0]':
                continue
            # The vendor code belongs to QuickTime. MP4 records none.
            if (name == 'vendor_id' and tags.get(name) in (None, '[0][0][0][0]')
                    and after['format'].get('tags', {}).get('major_brand', '').strip() not in ('', 'qt')):
                continue
            raise RuntimeError(f'{prefix} lost or changed its {name} tag.')
    output_tags = user_tags(after['format'])
    matroska = 'matroska' in after.get('format', {}).get('format_name', '').split(',')
    for key, value in user_tags(before['format']).items():
        written = output_tags.get(key)
        # Matroska tag names hold no spaces, so FFmpeg writes an underscore for each.
        if written is None and matroska:
            written = output_tags.get(key.replace(' ', '_'))
        # MP4 may report the same creation time from both the movie header and mdta. MKV holds it once.
        if key == 'creation_time' and recording_details.dates_kept(
                value, written, output_tags.get(recording_details.OTHER_DATES)):
            continue
        if written != value:
            raise RuntimeError(f'File metadata field {key} did not survive.')
    chapters = before.get('chapters', []), after.get('chapters', [])
    if len(chapters[0]) != len(chapters[1]):
        raise RuntimeError('Chapter count changed.')
    for number, (source, output) in enumerate(zip(*chapters), 1):
        if user_tags(source) != user_tags(output) or any(
                abs(float(source[k]) - float(output[k])) > 0.002 for k in ('start_time', 'end_time')):
            raise RuntimeError(
                f'Chapter {number} timing or metadata changed. '
                f'Expected {source["start_time"]}–{source["end_time"]} s {user_tags(source)!r}, '
                f'found {output["start_time"]}–{output["end_time"]} s {user_tags(output)!r}.')
    return new


def close_chapter_gaps(chapters):
    """End each chapter where the next one starts, as an MP4 or MOV file does.

    Changes chapters in place. Starts, names and the last chapter's end stay, and so does an end that runs past
    the next start. Returns (chapter number, name, seconds added) for each change longer than the checks' own 2 ms allowance.
    """
    changed = []
    for number, (chapter, following) in enumerate(zip(chapters, chapters[1:]), 1):
        start, end, next_start = (Fraction(value) for value in
                                  (chapter['start_time'], chapter['end_time'], following['start_time']))
        if start < end < next_start:
            chapter['end_time'] = following['start_time']
            if next_start - end > Fraction(2, 1000):
                changed.append((number, user_tags(chapter).get('title', ''), next_start - end))
    return changed


# Find timestamp-only chapter labels that can be replaced with readable chapter names.
def timestamp_chapter_titles(movie):
    names = {}
    for index, chapter in enumerate(movie.get('chapters', [])):
        title = user_tags(chapter).get('title', '')
        timestamp = re.fullmatch(
            r'\s*(?:\(\d+\)\s*)?(\d+):([0-5]\d):([0-5]\d)(?:[:.,](\d{3}))?\s*', title)
        if not timestamp:
            continue
        hours, minutes, seconds, millis = timestamp.groups()
        milliseconds = (int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000 + int(millis or 0)
        start = Fraction(chapter['start']) * Fraction(chapter['time_base'])
        if abs(start * 1000 - milliseconds) <= Fraction(1, 2):
            names[index] = f'Chapter {index + 1:02d}'
    return names


# Check track start and duration within the destination clock’s precision.
def verify_track_offset(source, output):
    if (source['codec_type'] not in {'audio', 'video', 'subtitle'}
            or source.get('disposition', {}).get('attached_pic')):
        return
    start, written = source.get('start_time'), output.get('start_time')
    if start is None and written is None:
        raise RuntimeError(f'Track {source["index"] + 1} has no reported start offset to verify.')
    if start is None or written is None:
        raise RuntimeError(f'Track {source["index"] + 1} lost or gained a reported start offset.')
    # FFprobe prints six decimal places. Allow a timestamp tick for container rounding.
    tolerance = max(Fraction(source['time_base']), Fraction(output['time_base'])) + Fraction(1, 1000000)
    if abs(Fraction(start) - Fraction(written)) > tolerance:
        raise RuntimeError(f'Track {source["index"] + 1} start offset changed from {start} to {written} seconds.')


# Read the earliest displayed time from the opening packets. Reordered pictures can be
# stored after the first one, and containers differ in which of the two they report as the start.
def earliest_presentation_time(path, index):
    output = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-read_intervals', '%+#64',
                 '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', str(path))
    times = [Fraction(value) for value in re.findall(r'^-?\d+\.\d+', output, re.M)]
    return str(min(times)) if times else None


# Check a video start offset by displayed time when the two containers report it differently.
def verify_video_offset(source_path, source, output_path, output):
    try:
        verify_track_offset(source, output)
    except RuntimeError as error:
        starts = (earliest_presentation_time(source_path, source['index']),
                  earliest_presentation_time(output_path, output['index']))
        if None in starts:
            raise error
        verify_track_offset(dict(source, start_time=starts[0]), dict(output, start_time=starts[1]))


QUICKTIME_EXTENSIONS = {'.mp4', '.mov'}
WEB_OPTIMISED_EXTENSIONS = {'.mp4', '.m4v', '.mov', '.m4a'}


def optimise_layout(path, report, update_progress=None):
    """The one fast-start step (D-116): last on every MP4, M4V, MOV and M4A output, after every in-place index edit.
    With the setting off, or for another file type, it does nothing."""
    if Path(path).suffix.lower() not in WEB_OPTIMISED_EXTENSIONS:
        return 'off'
    return web_optimised.optimise(path, say=report, update_progress=update_progress)


def layout_step(keep_fast_start=False):
    """The fast-start step a library package runs on its tagged copy: the function takes (path, update_progress).
    With keep_fast_start (kept for a FLAC removal, which rewrites the index) the step runs even with the setting off,
    so that edit never turns a fast-start file into another layout. Otherwise the setting decides (D-122): an edit of
    an existing file is web-optimised when the setting is on, and keeps its layout when it is off."""
    def step(path, update_progress=None):
        return web_optimised.optimise(path, say=progress, update_progress=update_progress,
                                      setting=True if keep_fast_start else None)
    return step

MEDIA_MUXERS = {'.mkv': 'matroska', '.mp4': 'mp4', '.mov': 'mov'}
# Video files with the full workflow. M4V is MP4 under Apple's name for video.
VIDEO_INPUTS = plain_copy.FULL_INPUTS
# What Joining takes: those, and television recordings, which it copies into a temporary MKV first (P37).
JOIN_INPUTS = plain_copy.FULL_INPUTS | plain_copy.TELEVISION
# What Joining alone takes: those, and DVD and camcorder files (program streams), staged the same way (#192, D-096).
# Metadata keeps JOIN_INPUTS.
JOIN_FILES = JOIN_INPUTS | plain_copy.PROGRAM_STREAMS
# Audio-only inputs the queue also accepts.
AUDIO_INPUTS = plain_copy.AUDIO_FILES


BITMAP_SUBTITLE_CODECS = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle'}


# Explain which native stereoscopic signals cannot survive the chosen container.
def stereo_export_blockers(movie, extension):
    if extension not in QUICKTIME_EXTENSIONS or any(same_container(movie, ext) for ext in QUICKTIME_EXTENSIONS):
        return []
    blockers = []
    for stream in movie['streams']:
        if not is_motion_video(stream):
            continue
        mode = stereo_video.stereo_mode(stream)
        stereo = stereo_video.stereo_data(stream)
        if (stereo_video.is_multiview(stream) or stream.get('disposition', {}).get('dependent')
                or (mode and mode not in (*stereo_video.PACKED_MP4_MODES, 'mono'))
                or (stereo and (mode not in stereo_video.PACKED_MP4_MODES or stereo.get('inverted')))):
            blockers.append(str(stream['index'] + 1))
    return blockers


# Reject exports that would silently lose native video relationships.
def check_native_video_compatibility(path, movie, extension):
    if extension in QUICKTIME_EXTENSIONS and same_container(movie, '.mkv'):
        # A projection that only turns or mirrors the picture is carried across and checked as orientation.
        if any(relationships or 0x53b9 in fields
               or (0x7670 in fields and not stereo_video.only_orientation(fields[0x7670]))
               for fields, relationships in stereo_video.mkv_video_signals(path)):
            raise RuntimeError('The source has Matroska video relationships or projection metadata. Use MKV to retain them.')
    elif extension == '.mkv' and any(same_container(movie, ext) for ext in QUICKTIME_EXTENSIONS):
        if any((any(entries) or refs) and not stereo_video.plain_mp4_stereo_mode((entries, refs))
               for entries, refs in stereo_video.mp4_video_signals(path).values()):
            raise RuntimeError('This MP4 has native stereoscopic metadata that cannot be mapped losslessly to MKV.')


# Retrieve the decoder’s configuration bytes independently of picture packets.
def video_extradata(path, index):
    value = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index),
                           '-show_data', '-show_entries', 'stream=extradata', '-of', 'json', str(path)))
    dump = value['streams'][0].get('extradata', '')
    return bytes.fromhex(' '.join(line.split(':', 1)[1].split('  ', 1)[0]
                                  for line in dump.splitlines() if ':' in line))


# Group Matroska laces when one source container exposes packets differently.
def laced_packet_groups(path, indices):
    groups = {index: [] for index in indices}
    previous = {}
    counts = dict.fromkeys(indices, 0)
    with tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen((tool('ffprobe'), '-v', 'error', '-select_streams', 'v',
                               '-show_packets', '-show_entries', 'packet=stream_index,pos', '-of', 'compact=p=0',
                               str(path)), stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            for line in process.stdout:
                fields = dict(token.split('=', 1) for token in line.strip().split('|') if '=' in token)
                if 'stream_index' not in fields:
                    continue
                index = int(fields['stream_index'])
                if index not in groups:
                    continue
                location = fields.get('pos', 'N/A')
                if location == 'N/A':
                    raise RuntimeError('Could not verify the original stereoscopic block structure.')
                counts[index] += 1
                if previous.get(index) == location:
                    groups[index].append(counts[index])
                previous[index] = location
            if process.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().strip() or 'Stereoscopic block verification failed.')
    if not all(counts.values()):
        raise RuntimeError('No packets were available to verify stereoscopic block structure.')
    return groups


# The streams a container stores as video tracks, which leaves out cover pictures.
def video_track_streams(movie):
    return [stream for stream in movie['streams'] if stream['codec_type'] == 'video'
            and not stream.get('disposition', {}).get('attached_pic')]


# Compare decoder configuration and presentation signals for copied video tracks.
def verify_video_signals(source, destination, before, after, planned, expected, shape_tracks=()):
    pairs = [(original, written) for (original, _, _), written in zip(planned, after['streams'])
             if is_motion_video(original)]
    for original, written in pairs:
        for key in ('view_ids_available', 'view_pos_available', 'profile', 'level'):
            if original.get(key) != written.get(key):
                raise RuntimeError(f'Video track {original["index"] + 1} changed its {key}.')
        if (stereo_video.is_multiview(original) or stereo_video.stereo_data(original) or stereo_video.stereo_mode(original)):
            if original.get('extradata_hash') != written.get('extradata_hash'):
                old, new = (video_extradata(path, track['index'])
                            for path, track in ((source, original), (destination, written)))
                if (original.get('codec_name') != 'hevc' or
                        stereo_video.normalized_hevc_configuration(old) != stereo_video.normalized_hevc_configuration(new)):
                    raise RuntimeError(f'Video track {original["index"] + 1} changed its stereoscopic codec configuration.')
    source_mkv, dest_mkv = same_container(before, '.mkv'), same_container(after, '.mkv')
    if source_mkv and dest_mkv:
        old_signals = stereo_video.mkv_video_signals(source)
        new_signals = stereo_video.mkv_video_signals(destination)
        # Cover pictures are attachments in Matroska, not video tracks.
        source_video = video_track_streams(before)
        dest_video = video_track_streams(after)
        old_by_index = {stream['index']: signal for stream, signal in zip(source_video, old_signals)}
        new_by_index = {stream['index']: signal for stream, signal in zip(dest_video, new_signals)}
        if len(old_signals) != len(source_video) or len(new_signals) != len(dest_video):
            raise RuntimeError('Could not match the Matroska video metadata to all video tracks.')
        for original, written in pairs:
            old_signal = old_by_index[original['index']]
            new_signal = new_by_index[written['index']]
            if stereo_video.comparable_signals(old_signal) != stereo_video.comparable_signals(new_signal):
                raise RuntimeError(f'Video track {original["index"] + 1} changed its Matroska stereo or projection metadata.')
        laced = [(a['index'], b['index']) for a, b in pairs
                 if old_by_index[a['index']][0].get(0x53b8) in (13, 14)]
        if laced:
            old = laced_packet_groups(source, [a for a, _ in laced])
            new = laced_packet_groups(destination, [b for _, b in laced])
            if any(old[a] != new[b] for a, b in laced):
                raise RuntimeError('The muxer changed the grouping of laced stereoscopic video blocks.')
    source_mp4, dest_mp4 = (any(same_container(movie, ext) for ext in QUICKTIME_EXTENSIONS)
                            for movie in (before, after))
    if source_mp4 or dest_mp4:
        old = stereo_video.mp4_video_signals(source) if source_mp4 else {}
        new = stereo_video.mp4_video_signals(destination) if dest_mp4 else {}
        # MP4 track references contain IDs. Match their targets by the actual output mapping.
        mapped_ids = {int(a['id'], 0): int(b['id'], 0) for a, b in pairs} if source_mp4 and dest_mp4 else {}
        for original, written in pairs:
            source_signal = old.get(int(original.get('id', '0'), 0), ([], ()))
            dest_signal = new.get(int(written.get('id', '0'), 0), ([], ()))
            original_boxes, original_refs = source_signal
            written_boxes, written_refs = dest_signal
            if source_mp4 and dest_mp4:
                refs = stereo_video.mapped_references(original_refs, mapped_ids)
                # A track given one description per picture shape (keep_picture_shapes) has more descriptions than its
                # source; each one must carry what the source's single description carried (R19-A S1).
                if original['index'] in shape_tracks and len(original_boxes) == 1 and written_boxes:
                    original_boxes = original_boxes * len(written_boxes)
                if (original_boxes, refs) != dest_signal:
                    raise RuntimeError(f'Video track {original["index"] + 1} changed its MP4 stereoscopic boxes or references.')
            elif source_mp4 and (any(original_boxes) or original_refs):
                mode = stereo_video.plain_mp4_stereo_mode(source_signal)
                if not mode or stereo_video.stereo_mode(written) != mode:
                    raise RuntimeError('This MP4 has native stereoscopic metadata that cannot be mapped losslessly to MKV.')
                predicted = expected['streams'][written['index']]
                predicted.setdefault('tags', {})['stereo_mode'] = mode
                side = stereo_video.stereo_data(predicted)
                actual_side = stereo_video.stereo_data(written)
                if side and actual_side and side.get('type') == 'unspecified':
                    side['type'] = actual_side['type']
            elif dest_mp4 and stereo_video.stereo_mode(original) in stereo_video.PACKED_MP4_MODES:
                mode = stereo_video.PACKED_MP4_MODES[stereo_video.stereo_mode(original)]
                if not written_boxes or any((b'st3d', bytes([0, 0, 0, 0, mode])) not in entry
                                            for entry in written_boxes):
                    raise RuntimeError(f'Video track {original["index"] + 1} lost its MP4 stereo layout box.')
                predicted = expected['streams'][written['index']]
                predicted['tags'] = {key: value for key, value in predicted.get('tags', {}).items()
                                     if key.casefold() != 'stereo_mode'}
                # FFprobe can report the st3d layout as unspecified when it also sees vexu.
                # The exact edition of st3d was checked above; compare the remaining attributes.
                side = stereo_video.stereo_data(written)
                old_side = stereo_video.stereo_data(predicted)
                if side and old_side and side.get('type') == 'unspecified':
                    side['type'] = old_side['type']


# Reject unsupported track and container combinations before staging the export.
def check_mux_compatibility(movie, extension, pgs_sidecars=False):
    library.refuse_apac(movie)
    if extension == '.mkv' and any(stream.get('codec_tag_string') in {'c608', 'c708'}
                                  for stream in movie['streams']):
        raise RuntimeError('Separate CEA tracks require MP4 or MOV. To make an MKV without those tracks, turn off separate subtitles and captions in the queue.')
    if extension in QUICKTIME_EXTENSIONS:
        container = extension[1:].upper()
        stereo = stereo_export_blockers(movie, extension)
        if stereo:
            raise RuntimeError(f'{container} cannot preserve the verified stereoscopic layout for video track(s) {", ".join(stereo)}. Use MKV.')
        unsupported = BITMAP_SUBTITLE_CODECS | {'dvb_teletext'}
        blockers = [s for s in movie['streams'] if (
            s.get('codec_name') in unsupported and not (
                pgs_sidecars and s.get('codec_name') in BITMAP_SUBTITLE_CODECS))
            or (s['codec_type'] == 'attachment' or (s.get('disposition', {}).get('attached_pic')
                                                    and s.get('codec_name') not in QUICKTIME_PICTURES))
            and not converts_cover(s, extension)]
        if blockers:
            names = ', '.join(f'{s["index"]+1} ({s.get("codec_name", s["codec_type"])})' for s in blockers)
            raise RuntimeError(f'These tracks cannot be kept in {container}: {names}. Use MKV to retain them.')
        if any(s.get('codec_name') == 'mlp' for s in movie['streams']):
            raise RuntimeError('This file contains MLP. Use MKV to retain it.')
        if extension == '.mov':
            mp4_only = {'flac': 'FLAC', 'truehd': 'Dolby TrueHD', 'opus': 'Opus'}
            blocked = sorted({mp4_only[s['codec_name']] for s in movie['streams']
                              if s.get('codec_name') in mp4_only})
            if blocked:
                raise RuntimeError(f'MOV cannot copy {" or ".join(blocked)} with FFmpeg. Use MP4 or MKV.')


# Recover a final ALAC packet duration from sample count when the muxer omits it.
def alac_final_packet_duration(source, stream):
    # Matroska can omit ALAC packet durations. MP4 needs the final
    # sample's true duration or its edit list may hide that sample.
    frames = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
                 '-show_frames', '-show_entries', 'frame=pts,nb_samples', '-of', 'compact=p=0', str(source))
    for line in reversed(frames.splitlines()):
        match = re.search(r'\bpts=(-?\d+)\|nb_samples=([1-9]\d*)', line)
        if match:
            pts, samples = map(int, match.groups())
            duration = Fraction(samples, int(stream['sample_rate'])) / Fraction(stream['time_base'])
            return f'setts=duration=if(eq(PTS\\,{pts})*lte(DURATION\\,0)\\,{round(duration)}\\,DURATION)'
    raise ValueError('Could not determine the copied ALAC track’s final sample duration.')


# Find the edit needed to preserve both encoder priming and a positive audio start offset.
def delayed_aac_start(source, stream):
    if Fraction(stream.get('start_time') or '0') <= 0:
        return None
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
                          '-read_intervals', '%+#1', '-show_packets',
                          '-show_entries', 'packet=pts_time:packet_side_data=skip_samples',
                          '-of', 'json', str(source)))
    packets = data.get('packets', [])
    if not packets or Fraction(packets[0].get('pts_time') or '0') >= 0:
        return None
    skipped = next((item['skip_samples'] for item in packets[0].get('side_data_list', ())
                    if item.get('skip_samples')), None)
    if skipped:
        return Fraction(stream['start_time']), Fraction(skipped, int(stream['sample_rate']))
    return None


# Dolby audio in MKV can open with lead-in samples that players skip, which makes the track
# start a few milliseconds in. Return what MP4 and MOV need to keep that skip.
def delayed_dolby_start(source, stream):
    start = Fraction(stream.get('start_time') or '0')
    if start <= 0:
        return None
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
                          '-read_intervals', '%+#1', '-show_packets',
                          '-show_entries', 'packet=pts_time:packet_side_data=skip_samples',
                          '-of', 'json', str(source)))
    packets = data.get('packets', [])
    if not packets:
        return None
    skipped = next((item['skip_samples'] for item in packets[0].get('side_data_list', ())
                    if item.get('skip_samples')), None)
    if not skipped:
        return None
    priming = Fraction(skipped, int(stream['sample_rate']))
    # The skip must account for the whole offset. Any other delay is left for verification to report.
    if abs(Fraction(packets[0].get('pts_time') or '0') + priming - start) > Fraction(2, 1000):
        return None
    return start, priming


# Verify timing and boundaries of re-encoded audio before accepting a companion.
def verify_contiguous_audio(path, stream):
    command = (tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
               '-show_frames', '-show_entries', 'frame=best_effort_timestamp_time,nb_samples',
               '-of', 'compact=p=0', str(path))
    # Frames are checked against the exact running sample count from the first frame, not against the previous frame's
    # rounded time: MKVToolNix packs several FLAC frames in one block, and FFmpeg then times them in whole-millisecond
    # steps with a jump of up to 1.67 ms at the next block (R9). A real hole (tens of milliseconds) is still refused.
    tolerance = 3 * Fraction(stream['time_base']) + Fraction(1, 1000000)
    rate = int(stream['sample_rate'])
    origin, counted = None, 0
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            expected = None
            try:
                for line in process.stdout:
                    fields = dict(item.split('=', 1) for item in line.strip().split('|') if '=' in item)
                    if 'nb_samples' not in fields:
                        continue
                    timestamp = fields.get('best_effort_timestamp_time')
                    if timestamp in (None, 'N/A'):
                        raise ValueError('Apple ALAC staging requires an audio timeline with timestamps.')
                    start = Fraction(timestamp)
                    if origin is None:
                        origin = start
                    elif abs(start - expected) > tolerance:
                        raise ValueError('Apple ALAC staging would change an audio gap or discontinuity.')
                    counted += int(fields['nb_samples'])
                    expected = origin + Fraction(counted, rate)
                if process.wait() or errors.tell() or expected is None:
                    raise ValueError('The audio timeline could not be verified for Apple ALAC staging.')
                return expected
            finally:
                if process.poll() is None:
                    process.terminate()


# MP4 and MOV store PCM as one unbroken run of samples, so a gap or overlap would move later audio.
def require_continuous_pcm(path, stream):
    try:
        return verify_contiguous_audio(path, stream)
    except ValueError as error:
        if any(track['track'] == stream['index'] and track['kind'] == 'sound' for track in uneven_edits(path)):
            # Neither MKV nor MP4 and MOV can take it: say that, rather than send the user in a circle (#167).
            raise ValueError(f'Track {stream["index"] + 1} plays its PCM sound in several separate stretches (an '
                             'edit list), which this app cannot yet copy into MP4, MOV or MKV. Nothing was saved.'
                             ) from error
        raise ValueError(f'Track {stream["index"] + 1} PCM audio has a gap or overlap that MP4 and MOV '
                         'cannot keep. Choose MKV output.') from error


# A join into MP4 or MOV keeps each clip's sound as one unbroken run, so a hole inside a clip's own PCM sound would
# slide everything after it earlier, while the join's checks still said the sound was in step (#185). The check is
# made on each clip's own track, not on the joined intermediate file, where the few milliseconds by which a clip's
# sound may stop short of its picture (#118) look like holes. A PCM track may stop up to 20 ms early; more, or any
# hole inside the clip, is refused. The compressed formats are checked by their packets, below (#197).
SOUND_SHORT_AT_END = Fraction(1, 50)


# The other sound formats the layout can place, and AAC (#186, #197), are kept as packets, so a hole inside a clip is
# found from the packets' own times: a gap of more than one sound frame, plus this much, between two packets. The
# first packets are left out because AAC's start-up (priming) makes them look uneven in ordinary files.
SOUND_HOLE_TOLERANCE = Fraction(3, 1000)
SOUND_PACKETS_SKIPPED = 2


def packet_sound_hole(path, stream):
    """(where, how long) of the first hole of more than a sound frame between packets of a clip's track, else None."""
    text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
               '-show_entries', 'packet=pts_time,duration_time', '-of', 'compact=p=0', str(path))
    packets = []
    for line in text.splitlines():
        fields = packet_fields(line)
        if fields.get('pts_time') not in (None, 'N/A', ''):
            length = fields.get('duration_time')
            packets.append((Fraction(fields['pts_time']),
                            Fraction(length) if length not in (None, 'N/A', '') else None))
    packets.sort(key=lambda packet: packet[0])
    steps = sorted(later[0] - earlier[0] for earlier, later in zip(packets, packets[1:]))
    if not steps:
        return None
    usual = steps[len(steps) // 2]
    for earlier, later in zip(packets[SOUND_PACKETS_SKIPPED:], packets[SOUND_PACKETS_SKIPPED + 1:]):
        frame = max(earlier[1] or 0, usual)
        if later[0] - earlier[0] - frame > frame + SOUND_HOLE_TOLERANCE:
            return later[0], later[0] - earlier[0] - frame
    return None


def require_unbroken_join_sound(path, movie, stream):
    if stream.get('codec_type') != 'audio':
        return
    codec = str(stream.get('codec_name', ''))
    if codec in FIXED_FRAME_SOUND:
        if hole := packet_sound_hole(path, stream):
            raise ValueError(f'{path.name}: track {stream["index"] + 1} {sound_name(stream)} sound has a hole of '
                             f'{float(hole[1]):.3f} s at {float(hole[0]):.3f} s, which MP4 and MOV cannot keep in '
                             'step. Choose MKV output.')
        return
    if not codec.startswith('pcm_'):
        return
    try:
        end = require_continuous_pcm(path, stream)
    except ValueError as error:
        raise ValueError(f'{path.name}: {error}') from error
    clip_end = Fraction(movie['format'].get('start_time') or 0) + Fraction(movie['format'].get('duration') or 0)
    if clip_end and end + SOUND_SHORT_AT_END < clip_end:
        raise ValueError(f'{path.name}: track {stream["index"] + 1} PCM audio stops {float(clip_end - end):.3f} s '
                         'before the clip ends, which MP4 and MOV cannot keep in step. Choose MKV output.')


# Write Apple-encoded ALAC into a temporary file for separate PCM verification.
def stage_apple_alac(source, stream, target, stage):
    verify_contiguous_audio(source, stream)
    pcm = stage / f'pcm-{stream["index"]}.caf'
    encoded = stage / f'alac-{stream["index"]}.m4a'
    filters = ('-af', target['filter']) if target['filter'] else ()
    run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-i', str(source),
        '-map', f'0:{stream["index"]}', *filters, '-c:a', 'pcm_s32le', str(pcm))
    flag = {20: 2, 32: 4}[target['depth']]
    run(target['apple_encoder'], '-f', 'm4af', '-d', f'alac/{flag}', str(pcm), str(encoded))
    pcm.unlink()
    return encoded


# Check the actual container reported by FFprobe rather than relying on the extension.
def verify_container(movie, extension, label='Output'):
    if not same_container(movie, extension):
        reported = movie['format']['format_name']
        raise RuntimeError(f'{label} container does not match {extension}. FFprobe reported {reported}.')


TRACK_TITLE_TYPES = {'video': 'Video', 'audio': 'Audio', 'subtitle': 'Subtitles and Captions'}


# Read both legacy all-or-none presets and individual track categories.
def title_types(value):
    if isinstance(value, bool):
        return set(TRACK_TITLE_TYPES) if value else set()
    return {kind for kind in value if kind in TRACK_TITLE_TYPES}


# Offer only track types in the input, with application defaults preselected.
def choose_title_types(movie):
    available = {track['codec_type'] for track in movie['streams'] if
                 is_motion_video(track) or track['codec_type'] in {'audio', 'subtitle'}}
    labels = {kind: label for kind, label in TRACK_TITLE_TYPES.items() if kind in available}
    if not labels:
        return set()
    defaults = title_types(os.getenv('MEEDYA_TITLE_DEFAULTS', '').split(','))
    answer = dialog(
        'set AppleScript\'s text item delimiters to ","\n'
        'set choices to text items of (item 1 of argv)\n'
        'set defaults to {}\n'
        'if item 2 of argv is not "" then set defaults to text items of (item 2 of argv)\n'
        'set picked to choose from list choices '
        'with prompt "Choose which track types to rename. Clear the selection to keep all titles." '
        'default items defaults with multiple selections allowed and empty selection allowed\n'
        'if picked is false then return "CANCEL"\n'
        'return picked as text',
        ','.join(labels.values()), ','.join(label for kind, label in labels.items() if kind in defaults))
    if answer is None or answer == 'CANCEL':
        return None
    return {kind for kind, label in labels.items() if label in answer.split(',')}


# Offer separate caption formats and distinguish cancellation from choosing neither.
def choose_cea_formats(embedded):
    labels = {'608': 'CEA-608', '708': 'CEA-708'}
    defaults = set(os.getenv('MEEDYA_CEA_DEFAULTS', '').split(','))
    prompt = ('Embed CEA in compatible video? Existing embedded CEA is checked across the full video.'
              if embedded else 'Create separate CEA tracks from timed text? This requires GStreamer. '
              'CEA uses standard placement and does not carry bitmap cue positions or colours.')
    answer = dialog(
        'set AppleScript\'s text item delimiters to ","\n'
        'set choices to text items of (item 1 of argv)\n'
        'set defaults to {}\n'
        'if item 2 of argv is not "" then set defaults to text items of (item 2 of argv)\n'
        'set picked to choose from list choices with prompt (item 3 of argv) '
        'OK button name "Continue" default items defaults with multiple selections allowed and empty selection allowed\n'
        'if picked is false then return "CANCEL"\n'
        'return picked as text',
        ','.join(labels.values()), ','.join(label for number, label in labels.items() if number in defaults),
        prompt + ' Clear both selections to skip CEA generation.')
    if answer is None or answer == 'CANCEL':
        return None
    return [int(number) for number, label in labels.items() if label in answer.split(',')]


# Translate FFmpeg progress records into a bounded job fraction and phase-specific statistics.
def read_mux_progress(lines, duration, hdr_share, update_progress, report_statistics):
    fields = {}
    for line in lines:
        key, _, value = line.strip().partition('=')
        if key in {'speed', 'total_size', 'out_time_us'}:
            fields[key] = value.strip()
        if key == 'out_time_us' and duration > 0 and value.lstrip('-').isdigit():
            fraction = max(0, int(value) / 1_000_000 / duration)
            update_progress(min(0.75, hdr_share + fraction * (0.75 - hdr_share)))
        if key == 'progress':
            if report_statistics and fields:
                report_statistics('Copying and encoding tracks', fields)
            fields = {}


# FFmpeg writes the audio description flag to MP4 but not to MOV or M4A, which get it as a track characteristic.
# Write into an M4A the details FFmpeg left out of a copy from another kind of file (F14, #88): tags it did not
# carry, as iTunes-style tags (the date also as the release date), and the "original" mark of an audio track. They
# are read back, and anything still missing is left for the user to agree to lose.
def write_back_m4a_details(source, partial, tracks, report):
    items, names = [], []
    lost = recording_details.lost_text_tags(source, partial)
    for key, values in lost.items():
        value = '; '.join(values)
        if key == 'date_recorded' and 'date' not in recording_details.text_tags(partial):
            items.append((b'\xa9day', library.data(value)))
        items.append((b'----', library.freeform(key.upper(), value, b'com.apple.iTunes')))
        names.append(key)
    if items:
        library.write_mp4_tags(partial, items)
    originals = {int(new['id'], 0) for old, new in zip(tracks, plain_copy.media_tracks(probe(partial)))
                 if old['codec_type'] == 'audio' and 'original' in plain_copy.roles(old)}
    if originals:
        library.write_mp4_characteristics(partial, {library.ORIGINAL_TRACK_TAG: originals})
    if names or originals:
        report(f'Putting back {len(names)} tag(s)' + (' and the original mark' if originals else '') + '…')


def mark_described_audio(partial, tracks):
    ids = {int(new['id'], 0) for old, new in zip(tracks, plain_copy.media_tracks(probe(partial)))
           if old['codec_type'] == 'audio' and 'visual_impaired' in plain_copy.roles(old)}
    if ids:
        library.write_mp4_characteristics(partial, {library.AUDIO_DESCRIPTION_TAG: ids})


# Find the bundled helper that copies audio with Apple's frameworks.
def apple_audio_copy():
    helper = Path(__file__).resolve().parent.parent / 'MacOS' / 'AppleAudioCopy'
    helper = Path(os.getenv('MEEDYA_APPLE_COPY') or helper)
    if not helper.is_file():
        raise RuntimeError('The app bundle is missing its Apple audio copy helper.')
    return str(helper)


UNREADABLE_DETAILS = 'recording details that could not be read'
# Recording details the user agreed may be left behind, and how to ask in the interactive workflow.
detail_approval = {'accepted': set(), 'confirm': None, 'shown': False, 'named': False, 'movie': None}


# The title a library package deliberately put in place of the source's own, or None when it kept it.
def new_title(source, record):
    if not recording_details.applies(source):
        return None
    try:
        with Path(source).open('rb') as file:
            titles = library.movie_titles(library.mp4_movie_index(file)[2])
    except (OSError, ValueError, KeyError, struct.error):
        return None
    return record['title'] if titles and record['title'] not in titles else None


# The cover picture details an MKV copy of an MP4 or MOV file holds as attachments, with their names.
def covers_held_as_attachments(source, output):
    if Path(output).suffix.lower() != '.mkv':
        return set()
    names, count = recording_details.cover_names(source)
    if not count:
        return set()
    held = [stream for stream in probe(output)['streams'] if stream.get('disposition', {}).get('attached_pic')]
    pictures = recording_details.cover_pictures(source)
    if [picture_bytes(output, stream['index']) for stream in held] != pictures:
        return set()
    record = recording_details.cover_record(source)
    if any(user_tags(stream).get(key) != value for stream, entry in zip(held, record)
           for key, value in entry.items() if isinstance(value, str)):
        return set()
    return names


# Put a recording's device, place, camera and date details back, and never drop one without agreement.
def keep_recording_details(source, output, report, also_lost=(), title=None, cover=None, packaged=None):
    if not recording_details.checked(source) and not also_lost:
        return
    try:
        recording_details.restore(source, output, title, cover, packaged)
        lost = recording_details.lost(source, output, title, cover, packaged)
        # Matroska holds MP4 and MOV cover pictures as attachments, which count only once they are compared.
        if kept := covers_held_as_attachments(source, output):
            lost = [name for name in lost if name not in kept]
    except (KeyError, IndexError, struct.error, ValueError, subprocess.CalledProcessError) as error:
        LOG.warning('Recording details could not be read.', exc_info=True)
        lost = [UNREADABLE_DETAILS]
        report(f'Recording details could not be checked: {error}')
    # A detail written twice is a fault in the new file, not a loss the user could agree to.
    if twice := [name for name in lost if name.startswith(recording_details.REPEATED)]:
        raise RuntimeError(f'This output would hold {", ".join(twice)}. That happens when a file states one detail in two '
                           'places that a reader treats as one (for example a \'location\' key beside a location in its '
                           'user data, as FFmpeg writes them), and the new file would then repeat it. Nothing was '
                           'saved. Choose MKV, or make the file again so that it states the detail once.')
    # The advice never offers the format that was just chosen (#218 item 7).
    others = [name for name in ('MOV', 'MP4') if '.' + name.lower() != Path(output).suffix.lower()]
    advice = (f'Choose {" or ".join(others)}, or agree to leave these out.' if others
              else 'Agree to leave these out.')
    agree_to_losses([*lost, *also_lost], report, advice)


# A loss named without the detail in brackets at its end, which is how a prediction names it (#195).
predicted_name = loss_items.predicted_name


class UnagreedLosses(RuntimeError):
    """The copy would not keep details that were not on the list the user agreed to. Nothing was saved (D-113)."""

    def __init__(self, message, names):
        super().__init__(message)
        self.names = list(names)


# Go on without some details only when the user has agreed to lose each of them. What was shown is exactly what is
# approved (D-113): a loss is approved when its id is on the approved list, where the id is the phrase without the
# detail in brackets at its end. There is no approval by class. A loss of the video's own messages or setup data is
# never approved by an id. A join sent without the new list is still approved by the forecast of the old way.
def agree_to_losses(lost, report, advice, inventory=False):
    accepted = detail_approval['accepted']
    forecast = detail_approval.get('predicted')
    # The video's own messages and setup data are named only by their full phrase, which no list the app builds holds.
    # The never-approved test comes first: two of these phrases have no bracket at their end, so their id is the whole
    # phrase, and an id matched before the test would approve them (#220 S1).
    unapproved = [name for name in lost
                  if loss_items.never_approved(name)
                  or not (name in accepted
                          or predicted_name(name) in accepted
                          or inventory and forecast is not None and predicted_name(name) in forecast)]
    if unapproved and not (detail_approval['confirm'] and detail_approval['confirm'](unapproved)):
        # A join's own copy checks must not offer to go on without them either: the answer for a join is MKV (#218).
        if detail_approval.get('join') and advice == INVENTORY_ADVICE:
            advice = JOIN_INVENTORY_ADVICE if detail_approval.get('container') != 'MKV' else JOIN_INVENTORY_ADVICE_FOR_MKV
        shown = forecast is not None or detail_approval.get('shown')
        extra = ' These were not among the details you agreed to leave out.' if shown else ''
        named = ', '.join(loss_items.clean(name) for name in unapproved)
        raise UnagreedLosses(f'This output would not keep: {named}. Nothing was saved.{extra} {advice}', unapproved)
    if lost:
        detail_approval['named'] = True
        line = f'Not kept, as agreed: {", ".join(loss_items.clean(name) for name in lost)}.'
        # A join checks the clips it copies and then the joined file: the same line is said once.
        if detail_approval.get('last_line') != line:
            report(line)
        detail_approval['last_line'] = line


def is_attached(stream):
    return stream.get('codec_type') == 'attachment' or bool(stream.get('disposition', {}).get('attached_pic'))


# Put a Matroska output's attached files in the order the job expects. Matroska lists them after every track,
# in the source's own order, which need not be the order they were asked for.
def match_attachments(expected, actual):
    def key(stream):
        return stream.get('codec_type'), user_tags(stream).get('filename')

    held = [stream for stream in actual if is_attached(stream)]
    tracks = iter([stream for stream in actual if not is_attached(stream)])
    ordered = []
    for stream in expected:
        if is_attached(stream):
            found = next((other for other in held if key(other) == key(stream)), held[0] if held else None)
            if found is None:
                return actual
            held.remove(found)
        else:
            found = next(tracks, None)
            if found is None:
                return actual
        ordered.append(found)
    rest = [*tracks, *held]
    return actual if rest else ordered


# Say, for each track of an MKV made from an MKV, which source track it holds and what changed on purpose.
def matroska_track_plan(before, planned, written, origins, changed=(), excluded=(), colour_written=()):
    positions = {stream['index']: position for position, stream in enumerate(
        stream for stream in before['streams'] if not is_attached(stream))}
    plan = []
    for number, stream in enumerate(written):
        if is_attached(stream):
            continue
        if number < len(planned):
            original, codec, replace = planned[number]
            kind = ('converted' if replace or not codec and original['index'] in changed
                    else 'companion' if codec else 'copy')
        elif number in origins:
            original, kind = origins[number], 'companion'
        else:
            plan.append(matroska_keep.Track())
            continue
        flags, name = {}, None
        if kind != 'companion':
            wanted, held = stream.get('disposition', {}), original.get('disposition', {})
            flags = {flag: wanted.get(flag, 0) for flag in matroska_keep.FLAGS
                     if wanted.get(flag, 0) != held.get(flag, 0)}
            if (title := user_tags(stream).get('title')) != user_tags(original).get('title'):
                name = title
        plan.append(matroska_keep.Track(positions[original['index']], kind, flags, name,
                                        {'Colour'} if number in colour_written else ()))
    return plan, {positions[index] for index in excluded if index in positions}


# Write back the Matroska details FFmpeg drops from a copy. Without MKVToolNix they cannot be written, and the
# check before publication then names each one.
def keep_matroska_details(source, output, plan, before, scratch, report, renamed=None):
    if len(matroska_details.tracks(matroska_details.read(source))) != len(
            [stream for stream in before['streams'] if not is_attached(stream)]):
        raise RuntimeError('FFmpeg cannot read every track of this MKV, so a copy would drop one. Nothing was saved.')
    if tools := matroska_chapter_tools():
        report('Putting back chapters, tags, attachments, file links and track details…')
        matroska_keep.restore(source, output, plan, tools, scratch, run, renamed)
        return
    wanted = stereo_video.mkv_segment_title(source)
    shown = user_tags(before['format']).get('title')
    if wanted is not None and wanted != shown:
        raise RuntimeError('This file has a segment title and a different TITLE tag. MKVToolNix is needed to '
                           'keep both. Use Set Up Tools, then try again.')
    report('MKVToolNix is not installed, so Matroska details cannot be put back. Use Set Up Tools to install it.')


# Compare the new MKV with its source element by element. Anything not kept stops the job unless agreed.
def verify_matroska_details(source, output, plan, left_out, report, renamed=None):
    report('Comparing every Matroska element with the source…')
    lost = matroska_keep.differences(source, output, plan, left_out=left_out, renamed=renamed)
    advice = 'Agree to leave these out, or keep the original file.'
    if lost and not matroska_chapter_tools():
        advice = 'Use Set Up Tools to install MKVToolNix, which keeps them.'
    agree_to_losses(lost, report, advice)


# Files that only a complete copy keeps whole: Apple spatial audio, or data recorded moment by moment.
def needs_whole_copy(source, movie):
    if audio_export.has_apac(movie):
        return True
    return Path(source).suffix.lower() in audio_export.APPLE_SOURCES and any(
        stream.get('codec_tag_string') == 'mebx' for stream in movie['streams'])


# Stored pieces per track, including any that fall outside the played range.
def stored_pieces(path):
    return [count for _, count in library.sample_counts(path)]


def is_quicktime_file(path):
    with Path(path).open('rb') as file:
        header = file.read(12)
    return header[4:8] == b'ftyp' and header[8:12] == b'qt  '


# Files that hide pictures (#151, docs/plans/hidden-pictures.md): an edit list that players follow, left by a trim or
# by an exact start. Nothing here may show a picture that the source hid.
def picture_edits(path):
    """mp4_edits.hidden_pictures, or None when the file's index cannot be read; such a file is handled as before."""
    try:
        return mp4_edits.hidden_pictures(path)
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        LOG.warning('The edit lists of %s could not be read, so they were not checked.', path, exc_info=True)
        return None


def uneven_edits(path):
    """mp4_edits.uneven_tracks: sound and other tracks that play several stretches or another speed (#160). Empty
    when the file's index cannot be read; such a file is handled as before.
    """
    try:
        return mp4_edits.uneven_tracks(path)
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        LOG.warning('The edit lists of %s could not be read, so they were not checked.', path, exc_info=True)
        return []


def hidden_summary(tracks):
    """What a file whose edit lists need keeping does, in words that follow its name. Video is described where it is
    among the tracks, and otherwise the sound or other track."""
    if not any(track['kind'] == 'video' for track in tracks):
        kinds = {track['kind'] for track in tracks}
        what = next((words for kind, words in (('sound', 'sound'), ('subtitle', 'subtitles')) if kind in kinds),
                    'a data track')
        what = what if what == 'a data track' else f'its {what}'
        if any(track['unknown'] for track in tracks):
            return f'stores its media in fragments, with an edit list for {what} that this app cannot follow'
        if any(track['speed_change'] for track in tracks):
            return f'plays {what} at another speed'
        return f'plays {what} in several separate stretches'
    tracks = [track for track in tracks if track['kind'] == 'video']
    if hidden := sum(track['hidden'] for track in tracks):
        return f'keeps {hidden} picture{"" if hidden == 1 else "s"} hidden, which players skip'
    if any(track['unknown'] for track in tracks):
        return ('stores its video in fragments with an edit list that leaves some of it out, so players may skip '
                'pictures in it')
    if any(track['speed_change'] for track in tracks):
        return 'plays some parts of its video at another speed'
    return 'plays chosen stretches of its stored video one after another'


HIDDEN_CAUSE = ('(an edit list, left by an earlier cut: an exact start made by this app, or a trim in QuickTime '
                'Player, Photos or another app)')
UNEVEN_CAUSE = '(an edit list, as some joins made by this app and some files edited in other apps have)'


def hidden_cause(tracks):
    return HIDDEN_CAUSE if any(track['kind'] == 'video' for track in tracks) else UNEVEN_CAUSE


def refuse_matroska_for_hidden(name, tracks, extension, pcm_stuck=False):
    label = 'WebM' if extension == '.webm' else 'MKV'
    # A file whose video is stored in fragments, or plays at another speed, cannot go to MP4 or MOV either.
    stuck = any(track['unknown'] or track['speed_change'] and track['kind'] == 'video' for track in tracks)
    if any(track['hidden'] for track in tracks):
        why = (f'{label} cannot hide pictures in a way players follow, so they would be shown. Choose MP4 or MOV, '
               'which keep them hidden.')
    else:
        why = (f'{label} cannot hold that in a way players follow. Choose MP4 or MOV, which keep the file playing as '
               'it does now.')
    if stuck:
        why = f'{label} cannot hold that in a way players follow, and this app cannot yet remux such a file.'
    elif pcm_stuck:
        why = (f'{label} cannot hold that in a way players follow, and this app cannot yet copy PCM sound that plays '
               'in separate stretches, with gaps, into MP4 or MOV either.')
    raise RuntimeError(f'{name} {hidden_summary(tracks)} {hidden_cause(tracks)}. {why} Nothing was saved.')


def hidden_route(name, tracks, changes):
    """How a file whose edit lists need keeping goes into MP4 or MOV: one that hides pictures, or whose sound or
    other tracks play several stretches or another speed. True: copy the tracks without the edit lists and then
    write the source's own into the copy. False: FFmpeg's ordinary copy, which is right only where every such track
    plays one stretch at normal speed. changes names what the export would convert or add; raises where neither way
    can be used.
    """
    reason = None
    if any(track['speed_change'] and track['kind'] == 'video' for track in tracks):
        reason = 'it plays some parts at another speed, which this app cannot copy yet'
    elif any(track['unknown'] for track in tracks):
        reason = ('its video is stored in fragments, which this app cannot yet copy with those pictures kept hidden'
                  if any(track['kind'] == 'video' for track in tracks) else
                  'this app cannot yet copy such a file')
    elif not changes:
        return True
    elif all(track['stretches'] == 1 and not track['speed_change'] for track in tracks if mp4_edits.hides(track)):
        return False
    if reason is None:
        reason = (f'{" and ".join(changes)} cannot be done to such a file yet. Remux it without conversions or added '
                  'tracks, or convert it first in another app')
    raise RuntimeError(f'{name} {hidden_summary(tracks)} {hidden_cause(tracks)}, and {reason}. Nothing was saved.')


def check_hidden_output(source_tracks, output, videos, advice=''):
    """Raise unless an MP4 or MOV output keeps from view exactly what its source did, read from its own index.

    source_tracks is picture_edits of the source; videos lists, for each video track of the output in order, the
    number of the source track it holds. A source that hides nothing (any MKV among them) must give an output that
    hides nothing. advice says what the user can do where a source that hides pictures cannot be copied this way.
    Does nothing when the source's index could not be read.
    """
    if source_tracks is None:
        return
    written = mp4_edits.hidden_pictures(output)
    if len(written) != len(videos):
        raise RuntimeError('The video tracks of the new file could not be checked for hidden pictures.')
    held = {track['track']: track for track in source_tracks}
    for number, (new, origin) in enumerate(zip(written, videos), 1):
        old = held.get(origin)
        if old is None or not mp4_edits.hides(old):
            if mp4_edits.hides(new):
                raise RuntimeError(f'Video track {number} of the new file would hide pictures that the source shows. '
                                   'Nothing was saved.')
        elif (new['pictures'] - new['hidden'] != old['pictures'] - old['hidden']
              or new['stretches'] != old['stretches'] or new['speed_change'] != old['speed_change']
              or new['unknown']):
            raise RuntimeError(f'Video track {number} of the new file would not show the same pictures as the source, '
                               f'which hides some. {advice}Nothing was saved.')


class NotCarried(RuntimeError):
    """The source's edit lists could not be written into a copy made without them."""


def carry_hidden_pictures(source, partial, sources):
    """Write the source's edit lists into a copy made without them. sources maps output tracks to source tracks."""
    try:
        mp4_edits.carry_edits(source, partial, sources)
    except (ValueError, KeyError, IndexError, struct.error) as error:
        raise NotCarried(f'The edit lists could not be copied into the new file: {error}. Nothing was '
                         'saved.') from error


def verify_hidden_pictures(source, output, track_ids):
    """Raise unless every carried track, found by its ID in the finished file, holds the source's samples and edits."""
    movie = mp4_edits.read_movie(output)
    numbers = {mp4_edits._track_number(boxes): number
               for number, (_, _, boxes) in enumerate(mp4_edits._tracks(movie))}
    try:
        mp4_edits.verify_carried(source, output, {numbers[track_id]: origin for track_id, origin in track_ids.items()},
                                 tool('ffprobe'), tool('ffmpeg'))
    except (ValueError, KeyError, IndexError, struct.error) as error:
        raise RuntimeError(f'The copied edit lists could not be verified: {error}. Nothing was saved.') from error


def track_ids_of(path, sources):
    """{track ID in the file: source track} for a map from track numbers to source tracks."""
    tracks = mp4_edits._tracks(mp4_edits.read_movie(path))
    return {mp4_edits._track_number(tracks[number][2]): origin for number, origin in sources.items()}


def last_end_padding(path, index):
    """(codec name, end padding in samples) of one stream: the padding that its last packet carries, 0 when it carries
    none. Reads only that stream, and only its last seconds when its length is stated, so a cover picture or any other
    stream without times cannot upset it and a large file is not read through."""
    head = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-show_entries',
               'stream=codec_name,duration', '-of', 'compact=p=0', str(path))
    fields = packet_fields(head.splitlines()[0]) if head.strip() else {}
    codec = fields.get('codec_name')
    try:
        window = ('-read_intervals', f'{max(float(fields["duration"]) - 3, 0):.3f}%')
    except (KeyError, ValueError):
        window = ()
    text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index), *window, '-show_entries',
               'packet=pts_time:packet_side_data=discard_padding', '-of', 'compact=p=0', str(path))
    padding = 0
    for line in text.splitlines():
        if 'pts_time' in packet_fields(line):
            found = re.search(r'discard_padding=(\d+)', line)
            padding = int(found[1]) if found else 0
    return codec, padding


def restore_end_trims(source, partial, planned, report):
    """After FFmpeg's ordinary copy into MP4 or MOV: say, and where it is safe put back, an end trim FFmpeg dropped (A7).

    A sound track's last packet may be marked to play only part of itself (its end padding). FFmpeg's MP4 writer keeps
    that mark for AAC but, measured on FFmpeg 9.0.2 and 9.1, drops it for AC-3 in a stream copy, so the new file would
    play the padding too (1,280 samples, 27 ms, in the measured case). The source's own edit list for such a track is
    written into the copy by mp4_edits.carry_edits and then verified (the same code that keeps hidden pictures, D-130's
    family). A source that is not MP4 or MOV is not examined (that would read the whole file for every remux). An edit
    list that cannot be carried exactly is only reported: the file is still saved, as before, with the difference said
    in the Run Log (#365). Raises RuntimeError, so nothing is saved, only when the verification of the written edit
    list fails.
    """
    if source.suffix.lower() not in {'.mp4', '.m4v', '.mov'}:
        # Only an MP4 or MOV source is examined: its sound is found without reading the whole file, and its own edit
        # list is what is written back. An MKV or other source would need a full read of the file for each remux.
        return
    lost = {}
    for number, (stream, codec, _) in enumerate(planned):
        if codec is None and stream.get('codec_type') == 'audio':
            try:
                (name, before), (written, after) = last_end_padding(source, stream['index']), last_end_padding(partial, number)
            except (RuntimeError, ValueError, OSError):
                # Not being able to look must not stop a remux that was fine before: it is saved, as it always was.
                LOG.warning('The end trim of track %d could not be compared.', stream['index'] + 1, exc_info=True)
                continue
            # The source's number and the copy's are compared only when both name the same codec.
            if name == written == stream.get('codec_name') and before > after:
                lost[number] = (stream, before - after)
    if not lost:
        return
    rates = {number: int(stream.get('sample_rate') or 0) for number, (stream, _) in lost.items()}

    def say(number, ending):
        stream, samples = lost[number]
        rate = rates[number]
        return (f'Sound track {stream["index"] + 1} ({stream.get("codec_name")}): FFmpeg did not keep its end trim '
                f'({samples} samples{f", about {samples * 1000 / rate:.0f} ms" if rate else ""} of padding sound at the '
                f'very end). {ending}')

    try:
        mapping = {number: stream['index'] for number, (stream, _) in lost.items()}
        carry_hidden_pictures(source, partial, mapping)
        verify_hidden_pictures(source, partial, track_ids_of(partial, mapping))
    except NotCarried:
        LOG.warning('The end trim could not be carried.', exc_info=True)
        for number in lost:
            report(say(number, 'It could not be written back, so the new file plays that padding sound at its end. '
                               'The sound is otherwise copied exactly.'))
        return
    for number in lost:
        report(say(number, 'The source\'s own edit list for that track was written back and checked.'))


def check_uneven_output(source_tracks, output):
    """Raise unless each sound and subtitle track of uneven_edits(source) plays the same stretches in a copy that
    holds the same tracks in the same order. macOS may count the same edits in another movie clock, so times may
    differ by up to 2 ms.
    """
    source_tracks = [track for track in source_tracks if track['kind'] != 'other']
    if not source_tracks:
        return
    written = {track['track']: track['edits'] for track in mp4_edits.uneven_tracks(output)}
    near = Fraction(2, 1000)
    for track in source_tracks:
        found = written.get(track['track'], [])
        if len(found) != len(track['edits']) or any(
                rate != speed or abs(length - duration) > near
                or (start != media if -1 in (start, media) else abs(start - media) > near)
                for (length, start, speed), (duration, media, rate) in zip(found, track['edits'])):
            raise RuntimeError(f'Track {track["track"] + 1} of the new file would not play the same stretches as in '
                               'the source. Nothing was saved.')


# What Apple's copy of a file with spatial audio did not carry over: each audio track's language (the three-letter
# code and a regional one such as en-GB) and the chapter list. Measured on generated files, it keeps both (P18); this
# proves it for each file and names anything missing, so that D-032 can ask the user.
def apple_copy_losses(source, before, partial, after):
    lost = []
    old_audio = [stream for stream in before['streams'] if stream['codec_type'] == 'audio']
    new_audio = [stream for stream in after['streams'] if stream['codec_type'] == 'audio']
    old_regional, new_regional = source_title_languages(source, before), source_title_languages(partial, after)
    for number, (old, new) in enumerate(zip(old_audio, new_audio), 1):
        if user_tags(old).get('language', 'und') != user_tags(new).get('language', 'und'):
            lost.append(f'the language of audio track {number}')
        elif old_regional.get(old['index']) != new_regional.get(new['index']):
            lost.append(f'the regional language of audio track {number}')

    def chapter_list(movie):
        return [(round(Fraction(chapter['start_time']), 2), user_tags(chapter).get('title', ''))
                for chapter in movie.get('chapters', [])]

    if chapter_list(before) != chapter_list(after):
        lost.append('the chapters')
    return lost


# Copy every track of a file with Apple spatial audio into MOV or MP4 using macOS, then prove nothing changed.
def copy_spatial_movie(source, destination, report, update_progress=None):
    source, destination = Path(source).resolve(), Path(destination)
    if source.suffix.lower() not in audio_export.APPLE_SOURCES or destination.suffix.lower() not in QUICKTIME_EXTENSIONS:
        raise RuntimeError('Apple spatial audio is copied to MOV or MP4, from M4V, MP4 or MOV.')
    if os.path.lexists(destination):
        raise RuntimeError('That output already exists. Choose a new name.')
    before = probe(source)
    pictures = picture_edits(source)
    uneven = uneven_edits(source)
    with job_control.staging('.meedya-apple-', destination.parent) as stage:
        partial = Path(stage, f'copy{destination.suffix.lower()}')
        if partial.suffix == '.mov' and is_quicktime_file(source):
            # The source already is a QuickTime movie, so an exact copy keeps absolutely everything.
            report('Copying the whole file exactly, as it is already a QuickTime movie…')
            shutil.copyfile(source, partial)
            if not filecmp.cmp(source, partial, shallow=False):
                raise RuntimeError('The copy differs from the source.')
        else:
            report('Copying every track with macOS, which keeps Apple spatial audio and timed data…')
            run(apple_audio_copy(), 'copy', str(source), str(partial), 'all')
        keep_recording_details(source, partial, report)
        agree_to_losses(apple_copy_losses(source, before, partial, probe(partial)), report,
                        'Choose another output, or agree to leave these out.')
        optimise_layout(partial, report)
        if update_progress:
            update_progress(0.6)
        report('Verifying every track, link and packet…')
        run(apple_audio_copy(), 'decode', str(partial))
        written = probe(partial)
        kinds = [[(stream['codec_type'], stream.get('codec_tag_string')) for stream in movie['streams']]
                 for movie in (before, written)]
        if kinds[0] != kinds[1]:
            raise RuntimeError('The copy does not have the same tracks.')
        if packet_hashes(source) != packet_hashes(partial):
            raise RuntimeError('The copy does not hold the same compressed data.')
        if library.track_links(source) != library.track_links(partial):
            raise RuntimeError('The copy changed how the tracks are linked or which ones play.')
        check_hidden_output(pictures, partial, [track['track'] for track in pictures or ()])
        check_uneven_output(uneven, partial)
        short = sum(old - new for old, new in zip(stored_pieces(source), stored_pieces(partial)) if old > new)
        if short:
            report(f'{short} stored piece(s) after the end of playback were not carried over. Choose MOV to keep '
                   'them.')
        with job_control.unstoppable():
            library.publish_file(partial, destination)
    return f'Saved and verified {len(before["streams"])} tracks without re-encoding.\n{destination}'


# Hash one track's copied data in a form that does not depend on the container.
def track_digest(path, stream):
    command = (tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy',
               *plain_copy.COMMON_FORM.get(stream.get('codec_name'), ()), '-f', 'md5', 'pipe:1')
    return run(*command).strip()


# Hash a track's decoded samples as 32-bit PCM, for sound that is reformatted rather than copied byte for byte.
def decoded_digest(path, stream):
    return run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream["index"]}',
               '-c:a', 'pcm_s32le', '-f', 'hash', '-hash', 'sha256', 'pipe:1').strip()


def track_digests(path, tracks, decoded=None):
    return {stream['index']: decoded_digest(path, stream) if decoded and stream['index'] in decoded
            else track_digest(path, stream) for stream in tracks}


# First and last time, number of pieces and number without a time, for every track.
def track_times(path, generate=False):
    command = [tool('ffprobe'), '-v', 'error', *(('-fflags', '+genpts') if generate else ()), '-show_packets',
               '-show_entries', 'packet=stream_index,pts_time', '-of', 'compact=p=0', str(path)]
    times = {}
    with tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            for line in process.stdout:
                fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
                if 'stream_index' not in fields:
                    continue
                entry = times.setdefault(int(fields['stream_index']), [None, None, 0, 0])
                entry[2] += 1
                if fields.get('pts_time', 'N/A') == 'N/A':
                    entry[3] += 1
                    continue
                when = Fraction(fields['pts_time'])
                entry[0] = when if entry[0] is None else min(entry[0], when)
                entry[1] = when if entry[1] is None else max(entry[1], when)
            if status := process.wait():
                errors.seek(0)
                raise command_failure(command[0], status, errors.read())
    return {index: tuple(entry) for index, entry in times.items()}


# What to say when the check after a copy names a detail that was not on the list the user agreed to (D-113).
INVENTORY_ADVICE = 'Choose another format that can hold them, or agree to go on without them.'
# A join's refusal points to the output that can hold them. It does not offer to go on without them (#218 item 1).
JOIN_INVENTORY_ADVICE = 'Choose MKV as the output, which can hold them.'
JOIN_INVENTORY_ADVICE_FOR_MKV = 'Join the clips again, or make them again so that the output does not lose them.'


HDR_STREAM_ITEMS = ('Mastering display metadata', 'Content light level metadata')
# The values each of those items must state.
HDR_ITEM_VALUES = {'Mastering display metadata': ('red_x', 'red_y', 'green_x', 'green_y', 'blue_x', 'blue_y',
                                                   'white_point_x', 'white_point_y', 'max_luminance', 'min_luminance'),
                   'Content light level metadata': ('max_content', 'max_average')}


# HDR10 messages (mastering display, content light level) that an HEVC stream states in its first picture and its
# container does not, as FFprobe's side data items (F9, #83, P27).
def in_stream_hdr(path, stream):
    if stream.get('codec_name') not in {'hevc', 'h264'} or not is_motion_video(stream):
        return []
    missing = set(HDR_STREAM_ITEMS) - {item.get('side_data_type') for item in stream.get('side_data_list', [])}
    if not missing:
        return []
    frames = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
                            '-read_intervals', '%+#1', '-show_frames', '-show_entries', 'frame=side_data_list',
                            '-of', 'json', str(path))).get('frames', [])
    # An item that does not state every value is left alone: half a description is not written as a whole one.
    needed = HDR_ITEM_VALUES
    # A content light level of 0 and 0 means "unknown" (x265 writes it with HDR10 and no maximum). Matroska readers
    # drop it and it says nothing, so it is neither written nor predicted (#177).
    return [item for frame in frames[:1] for item in frame.get('side_data_list', [])
            if item.get('side_data_type') in missing
            and all(key in item for key in needed[item['side_data_type']])
            and not (item['side_data_type'] == 'Content light level metadata'
                     and not int(item['max_content']) and not int(item['max_average']))]


# The HDR10 messages of a whole video track, read from its SEI units: {'mastering': {bytes}, 'light': {bytes}} (the
# distinct payloads of SEI type 137, mastering display, and 144, content light level). More than one in either means
# the details change during the file (#193, D-097). FFmpeg writes only the SEI units to a pipe, in pieces; a damaged or
# unreadable stream gives what could be read.
HDR_SEI_TYPES = {137: 'mastering', 144: 'light'}
SEI_UNIT = {'h264': (6, 1), 'hevc': (39, 2)}


def sei_hdr_payloads(unit, header):
    """The HDR10 payloads in one SEI NAL unit (header bytes included): [(kind, bytes)]. Reads at most the unit."""
    body = bytearray()
    zeros = 0
    for byte in unit[header:]:
        # An emulation prevention byte (00 00 03) is not part of the data.
        if zeros >= 2 and byte == 3:
            zeros = 0
            continue
        body.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    found, position = [], 0
    while position < len(body) and not (body[position] == 0x80 and position == len(body) - 1):
        kind = size = 0
        while position < len(body) and body[position] == 0xFF:
            kind += 255
            position += 1
        if position >= len(body):
            break
        kind += body[position]
        position += 1
        while position < len(body) and body[position] == 0xFF:
            size += 255
            position += 1
        if position >= len(body):
            break
        size += body[position]
        position += 1
        if position + size > len(body):
            break
        if kind in HDR_SEI_TYPES:
            found.append((HDR_SEI_TYPES[kind], bytes(body[position:position + size])))
        position += size
    return found


def stream_hdr_sets(path, stream):
    """The distinct HDR10 messages in the video track, read from every SEI unit of it (D-097)."""
    codec = stream.get('codec_name')
    if codec not in SEI_UNIT:
        return {'mastering': set(), 'light': set()}
    unit_type, header = SEI_UNIT[codec]
    sets = {'mastering': set(), 'light': set()}
    command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy',
               '-bsf:v', f'{codec}_mp4toannexb,filter_units=pass_types={unit_type}', '-f', codec, '-']
    pending = b''

    def take(buffer, last):
        # Units are cut at start codes. The last one may continue in the next piece unless this is the end.
        starts = [found.start() for found in re.finditer(b'\x00\x00\x01', buffer)]
        for begin, end in zip(starts, starts[1:] + ([len(buffer)] if last else [])):
            unit = buffer[begin + 3:end].rstrip(b'\x00')
            kind = None if not unit else ((unit[0] & 31) if header == 1 else ((unit[0] >> 1) & 63))
            if kind == unit_type:
                for name, payload in sei_hdr_payloads(unit, header):
                    sets[name].add(payload)
        return b'' if last else buffer[starts[-1]:] if starts else buffer[-2:]

    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
            while piece := process.stdout.read(1 << 20):
                pending = take(pending + piece, False)
            take(pending, True)
            status = process.wait()
        if status:
            # A read that stopped early could have missed a later change, so what it found is not used (#208).
            errors.seek(0)
            raise command_failure(command[0], status, errors.read().decode(errors='replace'))
    return sets


def hdr_changes(sets):
    """How many different sets of details the video states in all: 0 or 1 means they never change."""
    return max(len(sets['mastering']), len(sets['light']))


# A clip's HDR10 details as they count in a join: what its file's tags state, otherwise what its video states inside
# (first picture). Two clips whose counted details really differ cannot share one file when at least one states them in
# its tags: the file can state only one set (D-097, #206). Clips that state them only inside the video are handled by
# join_hdr, which writes none and says so.
def refuse_conflicting_hdr(held, inside, label):
    if not any(held):
        return
    effective = [tags or video for tags, video in zip(held, inside)]
    differing = [number for number, other in enumerate(effective, 1) if other != effective[0]]
    if differing:
        raise ValueError(f'The {label} of clip 1 and of clip {differing[0]} state different HDR10 details. A joined '
                         'file can state only one set, so nothing was joined. Join clips that state the same details, '
                         'or remove them from one first.')


# The same check before anything is built, from the clips as they are (D-097, #206).
def check_join_hdr(sources, movies):
    for slot, track in enumerate(movies[0]['streams']):
        if not is_motion_video(track) or track.get('codec_name') not in {'hevc', 'h264'}:
            continue
        streams = [movie['streams'][slot] if slot < len(movie['streams']) else None for movie in movies]
        if any(stream is None or not is_motion_video(stream) for stream in streams):
            return
        held = [hdr_key(item for item in stream.get('side_data_list', [])
                        if item.get('side_data_type') in HDR_STREAM_ITEMS) for stream in streams]
        if not any(held):
            continue
        # Only a clip whose tags state nothing needs its video read.
        inside = [{} if tags else hdr_key(in_stream_hdr(source, stream))
                  for source, stream, tags in zip(sources, streams, held)]
        refuse_conflicting_hdr(held, inside, f'video track {slot + 1}')


# What the HDR10 details of a join are (#193, D-097). Each part's details are what its container states, with what its
# video states inside added where the container says nothing. Returns (writes, refuse_writing): the details to write
# as the file's own for each video track slot, and whether remux must not write any (the parts differ, or a part's
# details change during it). Parts whose containers state different details are refused: the joined file could state
# only one set, and the first clip's would be written for all of them.
def join_hdr(parts, movies, report):
    writes, skip = {}, False
    for slot, track in enumerate(movies[0]['streams']):
        if not is_motion_video(track) or track.get('codec_name') not in {'hevc', 'h264'}:
            continue
        held, inside, changing = [], [], []
        for number, (part, movie) in enumerate(zip(parts, movies), 1):
            stream = movie['streams'][slot]
            held.append(hdr_key(item for item in stream.get('side_data_list', [])
                                if item.get('side_data_type') in HDR_STREAM_ITEMS))
            found = in_stream_hdr(part, stream)
            inside.append(hdr_key(found))
            if found and hdr_changes(stream_hdr_sets(part, stream)) > 1:
                changing.append(number)
        label = f'video track {slot + 1}'
        refuse_conflicting_hdr(held, inside, label)
        if changing:
            report(f'The HDR10 details inside the {label} of clip {changing[0]} change during the clip, so none is '
                   'written as the file\'s own. The video keeps its own.')
            skip = True
        elif any(other != inside[0] for other in inside[1:]):
            differing = [number for number, other in enumerate(inside, 1) if other != inside[0]]
            report(f'Clip 1 and clip {differing[0]} state different HDR10 details inside their {label}, so none is '
                   'written as the file\'s own. The video of each clip keeps its own.')
            skip = True
        elif inside[0]:
            writes[slot] = in_stream_hdr(parts[0], movies[0]['streams'][slot])
    return writes, skip


# Items as comparable values: {kind: the values it states, as text}. Mastering values are rounded to the steps the
# standard states them in, since MKV stores them as decimals and MP4 as whole steps.
def hdr_key(items):
    return {item['side_data_type']: tuple(str(comparable_side_data(item, True).get(name))
                                          for name in HDR_ITEM_VALUES[item['side_data_type']])
            for item in items}


# Write the details found in a join's video as the MKV's own, and check them (#193).
def write_join_mkv_hdr(output, writes, movies, report):
    if not mkv_tool_path('mkvpropedit'):
        report('MKVToolNix is not installed, so the HDR10 details found inside the video are not written as the '
               'file\'s own. The video itself is unchanged.')
        return
    first = movies[0]['streams']
    ranks = {slot: sum(1 for earlier in first[:slot] if is_motion_video(earlier)) + 1 for slot in writes}
    write_mkv_hdr(output, {ranks[slot]: items for slot, items in writes.items()}, report)
    written = [stream for stream in probe(output)['streams'] if stream['codec_type'] == 'video'
               and not is_attached(stream)]
    for slot, items in writes.items():
        held = hdr_key(item for item in written[ranks[slot] - 1].get('side_data_list', [])
                       if item.get('side_data_type') in HDR_STREAM_ITEMS)
        if any(held.get(kind) != value for kind, value in hdr_key(items).items()):
            raise RuntimeError('The HDR10 details written into the joined MKV are not what was written. Nothing was '
                               'saved.')


def decimal(value):
    return f'{float(Fraction(value)):.6f}'.rstrip('0').rstrip('.') or '0'


# Write those messages as the container's own HDR10 metadata in an MKV: {position among the video tracks: items}.
def write_mkv_hdr(path, writes, report):
    for position, items in sorted(writes.items()):
        edits = []
        for item in items:
            if item['side_data_type'] == 'Mastering display metadata':
                for colour, name in (('red', 'red'), ('green', 'green'), ('blue', 'blue')):
                    edits += [f'chromaticity-coordinates-{name}-x={decimal(item[f"{colour}_x"])}',
                              f'chromaticity-coordinates-{name}-y={decimal(item[f"{colour}_y"])}']
                edits += [f'white-coordinates-x={decimal(item["white_point_x"])}',
                          f'white-coordinates-y={decimal(item["white_point_y"])}',
                          f'max-luminance={decimal(item["max_luminance"])}',
                          f'min-luminance={decimal(item["min_luminance"])}']
            else:
                edits += [f'max-content-light={int(item["max_content"])}', f'max-frame-light={int(item["max_average"])}']
        run(tool('mkvpropedit'), str(path), '--edit', f'track:v{position}',
            *[part for edit in edits for part in ('--set', edit)])
    report(f'Wrote the HDR10 details found inside {len(writes)} video track(s) as the file\'s own.')


# The start time code a track states, such as 01:02:03:04, whatever the capitals of its tag.
def timecode_of(stream):
    return next((value for key, value in stream.get('tags', {}).items() if key.lower() == 'timecode'), None)


# QuickTime time code tracks whose time code the video track also states as its tag. Only those can be left out
# of the copy without losing the time code.
def timecode_track_indices(movie):
    stated = {timecode_of(stream) for stream in movie['streams'] if stream['codec_type'] == 'video'} - {None}
    return {stream['index'] for stream in movie['streams']
            if stream['codec_type'] == 'data' and stream.get('codec_tag_string') == 'tmcd'
            and timecode_of(stream) in stated}


# What a time code track states besides the time code, the language and the handler's name. The reel name is carried
# (MOV writes it into the track again, MKV keeps it as a tag of the video; MP4 has no place for it); any other tag
# is named as a loss (D-032, #177 point 3).
TIMECODE_PLAIN_TAGS = {'timecode', 'language', 'handler_name', 'reel_name'}


def timecode_reels(movie):
    """{video track index: reel name} from the time code tracks that go back to the video."""
    reels = {}
    for stream in movie['streams']:
        if stream['index'] in timecode_track_indices(movie):
            reel = {key.lower(): value for key, value in stream.get('tags', {}).items()}.get('reel_name')
            for video in movie['streams']:
                if reel and video['codec_type'] == 'video' and timecode_of(video) == timecode_of(stream):
                    reels.setdefault(video['index'], reel)
    return reels


def timecode_losses(movie, extension):
    lost = []
    for stream in movie['streams']:
        if stream['index'] not in timecode_track_indices(movie):
            continue
        tags = {key.lower(): value for key, value in stream.get('tags', {}).items()}
        lost += [f'time code track {stream["index"] + 1}: {key}' for key in sorted(tags.keys() - TIMECODE_PLAIN_TAGS)]
        if extension == '.mp4' and tags.get('reel_name'):
            lost.append(f'time code track {stream["index"] + 1}: reel name ({tags["reel_name"]})')
    return lost


# The SEI messages and parameter sets of one video track, read with FFmpeg.
def video_units(path, stream):
    return inventory.unit_digests(run_bytes, run, tool('ffmpeg'), path, stream['index'], stream['codec_name'])


# What the written file no longer holds of the source's tracks, in words (metadata-and-formats E.1 step 1, #70,
# #96). `pairs` are (source stream, written stream) for the tracks that were copied, not converted. The caller puts
# the answer through `agree_to_losses`, so that nothing is lost without the user agreeing (D-032).
def inventory_check(source, output, pairs, before, after, names=False, skip_units=(), extra_sets=None):
    numbered = [(old, new, old['index'] + 1) for old, new in pairs]
    lost = inventory.losses(numbered, before, after, user_tags if names else None)
    for old, new, number in numbered:
        if (old.get('codec_type') == 'video' and old.get('codec_name') in inventory.UNIT_TYPES
                and old['index'] not in skip_units):
            written = video_units(output, new)
            if extra_sets and old['index'] in extra_sets:
                written = (written[0], written[1] | extra_sets[old['index']])
            lost += [f'video track {number}: {item}' for item in inventory.unit_losses(video_units(source, old), written)]
    return lost


# What a joined file no longer holds of the first clip's video (E.1 step 1, P25, #70). The first clip stands for the
# rest: every clip must already match it in what the join compares (join_track_signature). Sound is not compared
# here: a join cuts and re-places it, so its start delay legitimately differs from the first clip's (measured: 1024
# became 1136 to 2176 samples in trimmed joins), and check_join_sound checks it. SEI messages are not compared,
# because a cut may remove them with the pictures they belong to; the parameter sets must all still be there.
# part and part_movie, when given, are the first clip as it was joined (its cut section, or the clip itself): its
# parameter sets are read from there instead of from the whole source, which is the same packets as were copied but
# a far smaller read (#188).
def join_inventory_check(source, first, output, part=None, part_movie=None):
    after = probe(output)
    old = [s for s in first['streams'] if s['codec_type'] == 'video' and not is_attached(s)]
    new = [s for s in after['streams'] if s['codec_type'] == 'video' and not is_attached(s)]
    if len(old) != len(new):
        return [f'{len(old)} video track(s) of the first clip became {len(new)} in the joined file']
    lost = inventory.losses([(a, b, a['index'] + 1) for a, b in zip(old, new)], first, after)
    held = [s for s in part_movie['streams'] if s['codec_type'] == 'video' and not is_attached(s)] \
        if part is not None and part_movie is not None else None
    if held is not None and len(held) != len(old):
        held, part = None, None
    for position, (a, b) in enumerate(zip(old, new)):
        if a.get('codec_name') in inventory.UNIT_TYPES:
            wanted, found = (video_units(part, held[position]) if held is not None else video_units(source, a),
                             video_units(output, b))
            lost += [f'video track {a["index"] + 1}: {item}'
                     for item in inventory.unit_losses((found[0], wanted[1]), found)]
    return lost


# Every packet's time and length, in the stream's own clock, for the listed streams (None when unstated).
def packet_clock(path, indexes):
    text = run(tool('ffprobe'), '-v', 'error', '-fflags', '+genpts', '-show_packets', '-show_entries',
               'packet=stream_index,pts,duration', '-of', 'compact=p=0', str(path))
    found = {index: [] for index in indexes}
    for line in text.splitlines():
        fields = dict(piece.split('=', 1) for piece in line.split('|') if '=' in piece)
        if int(fields.get('stream_index', -1)) in found:
            number = lambda value: int(value) if value and value.lstrip('-').isdigit() else None
            found[int(fields['stream_index'])].append((number(fields.get('pts')), number(fields.get('duration'))))
    return found


# Sound tracks of a program stream whose frames share a time, with the repaired times that were predicted (C.2).
def plan_timing_repairs(source, before, tracks, report):
    if not plain_copy.is_program_stream(before):
        return {}
    candidates = [track for track in tracks if track['codec_type'] == 'audio'
                  and track.get('codec_name') in plain_copy.FIXED_FRAME_SOUND]
    clock, repairs = packet_clock(source, [track['index'] for track in candidates]), {}
    for track in candidates:
        try:
            predicted = plain_copy.timing_repair(clock[track['index']])
        except ValueError as problem:
            if str(problem) == 'a frame has no time':
                report(f'Sound track {track["index"] + 1} has a frame with no time of its own, so its times could not be '
                       'checked against the frame grid. Its times are copied as they are.')
            else:
                report(f'Sound track {track["index"] + 1} has frames that share a time, and that could not be proved '
                       f'to be a slip in the file ({problem}). Its times are copied as they are.')
            continue
        if predicted:
            repairs[track['index']] = predicted
            report(f'Sound track {track["index"] + 1}: {len(predicted[1])} frame(s) shared the time of the next '
                   'one. Their times are corrected to the frame grid; the sound data is not changed.')
    return repairs


# The written sound must follow the predicted times (up to the output clock's rounding, 1.5 ms).
def check_timing_repairs(partial, pairs, repairs):
    for old, new in pairs:
        if old['index'] not in repairs:
            continue
        text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(new['index']), '-show_entries',
                   'packet=pts_time', '-of', 'csv=p=0', str(partial))
        written = [Fraction(line) for line in text.split()]
        predicted = repairs[old['index']][0]
        if len(written) != len(predicted):
            raise RuntimeError(f'Sound track {old["index"] + 1} has {len(written)} frames instead of {len(predicted)}.')
        for number, (got, wanted) in enumerate(zip(written, predicted)):
            if abs((got - written[0]) - Fraction(wanted - predicted[0], plain_copy.TRANSPORT_CLOCK)) > Fraction(3, 2000):
                raise RuntimeError(f'Sound track {old["index"] + 1}: frame {number + 1} is not at its predicted time.')


# Copy a transport stream as received. FFmpeg flags damaged packets but still delivers them, so its messages are
# read instead of stopping at the first one: the damage is reported, and any other error still stops the copy.
def copy_damaged(command, report):
    result = subprocess.run(command, capture_output=True, text=True)
    damaged, stopping = plain_copy.read_messages(result.stderr)
    if result.returncode or stopping:
        raise command_failure(command[0], result.returncode, '\n'.join(stopping) or result.stderr)
    if damaged:
        report(plain_copy.say_damage(damaged))


# How the recordings of a spliced transport stream differ in what a join needs to be equal (picture shape, tracks).
def part_differences(first, other, allow_shape=False):
    old, new = plain_copy.media_tracks(first), plain_copy.media_tracks(other)
    if [(t['codec_type'], t.get('codec_name')) for t in old] != [(t['codec_type'], t.get('codec_name')) for t in new]:
        return ['the tracks differ: ' + ', '.join(t.get('codec_name', '?') for t in old) + ' then '
                + ', '.join(t.get('codec_name', '?') for t in new)]
    found = []
    for number, (a, b) in enumerate(zip(old, new), 1):
        fields = (('field_order',) if allow_shape else
                  ('width', 'height', 'sample_aspect_ratio', 'display_aspect_ratio', 'field_order')) \
            if a['codec_type'] == 'video' else ('sample_rate', 'channels')
        found += [f'track {number} {field.replace("_", " ")} {a.get(field)} then {b.get(field)}'
                  for field in fields if a.get(field) != b.get(field)]
    return found


# The programmes (channels) of a transport stream: [{'number', 'name', 'tags', 'streams'}], in file order.
def programme_list(path):
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-show_programs', '-of', 'json', str(path)))
    found = []
    for position, item in enumerate(data.get('programs', []), 1):
        tags = item.get('tags') or {}
        found.append({'number': item.get('program_num', position), 'tags': tags,
                      'name': tags.get('service_name') or f'Programme {item.get("program_num", position)}',
                      'streams': [stream['index'] for stream in item.get('streams', [])]})
    return found


# The programmes of a transport stream that hold at least one picture or sound track. A recorder may keep the whole
# multiplex's programme list, with programmes whose tracks were never recorded (#178 S1).
def usable_programmes(path, movie):
    kinds = {stream['index']: stream['codec_type'] for stream in movie['streams']}
    return [item for item in programme_list(path) if any(kinds.get(index) in ('audio', 'video')
                                                         for index in item['streams'])]


# The programme number of a transport stream that holds exactly one programme with tracks, else None.
def only_programme_number(path, movie):
    try:
        listing = usable_programmes(path, movie)
    except (OSError, RuntimeError, ValueError, KeyError):
        return None
    return listing[0]['number'] if len(listing) == 1 and isinstance(listing[0]['number'], int) else None


# Every programme of a file that holds several, each into its own file (E.1 step 9, F19). The first one chosen is
# written to the destination itself, the others beside it as "name - programme name". Every file is made and checked
# in a staging folder first and put in place at the end, so a failure leaves none of them (#178 S1).
def copy_programmes(source, destination, report, listing, chosen, **options):
    suffix = destination.suffix
    targets = []
    for position, item in enumerate(chosen):
        if position == 0:
            targets.append(destination)
            continue
        safe = re.sub(r'[/:\\]', '-', item['name']).strip() or f'Programme {item["number"]}'
        targets.append(destination.with_name(f'{destination.stem} - {safe}{suffix}'))
    taken = [target for target in targets if os.path.lexists(target)]
    # A disk that ignores capitals, and names longer than a file name may be, would make two files one, or fail late.
    if taken or len({target.name.casefold() for target in targets}) != len(targets):
        raise RuntimeError('An output for one of the programmes already exists or would share a name: '
                           + ', '.join(path.name for path in taken or targets) + '. Choose a new name.')
    if any(len(target.name.encode()) > 255 for target in targets):
        raise RuntimeError('A channel name makes a file name that is too long. Choose a shorter name for the file.')
    report(f'This file holds {len(listing)} programmes. Each chosen programme is saved as its own file, with only '
           'its own tracks and its own channel name: ' + ', '.join(f'{item["name"]} to {target.name}'
                                                                     for item, target in zip(chosen, targets)) + '.')
    published = []
    keep = options.pop('data_sidecar', True)
    with job_control.staging('.meedya-programmes-', destination.parent) as folder:
        staged = [Path(folder, f'{number}{suffix}') for number in range(len(chosen))]
        # The data the copies cannot hold is kept once, from the whole recording, beside the first file (#181).
        side = keep_data_sidecar(source, destination, probe(source), keep, report, folder)
        for number, (item, stage) in enumerate(zip(chosen, staged), 1):
            report(f'Programme {number} of {len(chosen)}: {item["name"]}…')
            copy_plain(source, stage, report, splice=False, only=item, data_sidecar=None, **options)
        try:
            with job_control.unstoppable():
                for stage, target in zip(staged, targets):
                    library.publish_file(stage, target)
                    published.append(target)
                if side and side[0]:
                    library.publish_file(side[0], side[1])
                    published.append(side[1])
        except BaseException:
            for target in published:
                target.unlink()
            raise
    refuse_incomplete_sidecar(side)
    return (f'Saved and verified {len(chosen)} programme(s).\n' + '\n'.join(str(target) for target in targets)
            + (f'\nData the files cannot hold is kept in {side[1]}' if side else ''))


# A recording that changes picture shape (4:3 to 16:9 and back) inside one stream (E.1 step 10, P32, D-049, D-087).
# MP4 and MOV get one sample description for each shape, which Apple's players follow. MKV can declare one shape only:
# the one the job's choice names, 'longest' by default, with a notice naming where the other is shown.
# How shapes are read from a file: a television or program stream already shows them picture by picture; an MKV, MP4
# or MOV shows the container's one value, so its video is read as a raw stream (#215). None where that is not needed.
def raw_shape_read(movie, track):
    if plain_copy.is_transport_stream(movie) or plain_copy.is_program_stream(movie):
        return None
    return (tool('ffmpeg'), track['codec_name']) if track.get('codec_name') in picture_shapes.CODECS else None


def picture_descriptions_in(path):
    """The most picture descriptions that any video track of an MP4 or MOV holds, or None when it holds one each (or
    they cannot be counted)."""
    try:
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
        found = []
        for number in range(sum(1 for kind, _ in movie if kind == b'trak')):
            _, track = picture_shapes._track_of(movie, number)
            handler = dict(library.atoms(dict(track)[b'mdia'])).get(b'hdlr', b'')
            if handler[8:12] != b'vide':
                continue
            entries = picture_shapes.sample_table(picture_shapes._tables(track)[1])[3]
            if len(entries) > 1:
                found.append(len(entries))
    except Exception:
        LOG.info('Picture descriptions of %s could not be counted.', path, exc_info=True)
        return None
    return max(found) if found else None


def several_descriptions_note(path):
    found = picture_descriptions_in(path)
    if not found:
        return None
    return (f'This file holds {found} picture descriptions, one for each shape of its picture. Saving it again can '
            'lose what tells them apart (each one\'s picture shape or setup data), so check the new file in a player '
            'that follows them. The pictures themselves are unchanged. Keep the original file if you need each shape.')


def refuse_several_descriptions(name, found, extension):
    """MP4 and MOV output of a file whose video holds several picture descriptions (R19-A S3). FFmpeg
    writes the first description only, and Apple players then show every picture in the LAST shape, yet the file
    reads as saved and checked. Refused until each description is carried across (#215; D-110)."""
    if found:
        raise ValueError(f'{name} holds {found} picture shapes as separate descriptions. Saving it again as '
                         f'{extension[1:].upper()} would show every part in the last shape. Save it as MKV, or keep the '
                         'original file.')


def keep_picture_shapes(source, partial, extension, tracks, before, choice, report, stage):
    # The parameter sets that MP4 and MOV now hold in the other sample descriptions, by source track, for the check
    # that the copy lost none (FFmpeg shows only the first description).
    extra = {}
    ffprobe = tool('ffprobe')
    duration = Fraction(before['format'].get('start_time') or 0) + Fraction(before['format'].get('duration') or 0)
    videos = [(position, track) for position, track in enumerate(tracks)
              if track['codec_type'] == 'video' and not is_attached(track)]
    for number, (position, track) in enumerate(videos):
        raw = raw_shape_read(before, track)
        try:
            runs = picture_shapes.runs_of(ffprobe, source, track['index'], duration, raw=raw)
        except RuntimeError:
            if raw is None:
                raise
            # A file whose container and video do not list the same key pictures (for example one that hides pictures
            # with an edit list) cannot have its shapes placed this way; it is saved as before (#215).
            LOG.info('Picture shapes of video track %s could not be read from its video.', number + 1, exc_info=True)
            report(f'Video track {number + 1}: where its picture shape changes (if it does) could not be placed, because '
                   'its video and its file do not list the same key pictures. It is saved as before, so any change of '
                   'shape inside it is not carried across as separate descriptions.')
            continue
        shapes = picture_shapes.distinct(runs)
        if len(shapes) < 2:
            continue
        label = f'Video track {number + 1}'
        if any(shape['shape'][2] is None for shape in shapes):
            report(f'{label} changes picture shape, but the file does not say what its pixels are shaped like in '
                   'every part, so the change is not kept.')
            continue
        report(f'{label} changes picture shape: ' + '; '.join(
            f'{picture_shapes.name_shape(shape["shape"])} at {picture_shapes.times(shape["runs"], shape["shape"])}'
            for shape in shapes) + '.')
        if extension in QUICKTIME_EXTENSIONS:
            starts, _ = picture_shapes.switch_samples(ffprobe, source, track['index'], runs)
            try:
                entries = picture_shapes.write_entries(tool('ffmpeg'), ffprobe, source, track['index'], partial,
                                                       extension, position, runs, starts, stage)
            except RuntimeError as error:
                raise RuntimeError(f'{label} changes picture shape, and {extension[1:].upper()} could not keep the '
                                   f'change: {error} Nothing was saved. MKV declares one shape and can be used '
                                   'instead.') from None
            report(f'{label} now has {entries} sample descriptions, one for each shape, so players that follow the '
                   'change show each part in its own shape.')
            extra[track['index']] = picture_shapes.entry_sets(partial, position)
            continue
        kept = picture_shapes.pick(shapes, choice)
        width, height, sar = shapes[kept]['shape']
        written = probe(partial)
        pixel_height = plain_copy.media_tracks(written)[position]['height']
        wide = round(pixel_height * Fraction(width, height) * sar)
        run(tool('mkvpropedit'), str(partial), '--edit', f'track:v{number + 1}',
            '--set', f'display-width={wide}', '--set', f'display-height={pixel_height}')
        report(picture_shapes.notice(shapes, kept))
    return extra


# The programme guide is carried on this PID. Its content goes into the new file's tags, so it is not kept as data.
GUIDE_PID = 0x12


# The packets of a transport stream, raw as they are in the file (188 bytes, or 192 with the 4-byte time stamp a Blu-ray
# file puts in front), as (pid, bytes, offset of the sync byte), in file order. Reads the file in pieces.
def transport_start(path):
    """(packet size, offset of the sync byte in a packet, where the first packet begins) of a transport stream whose
    first bytes may be junk, or None. Four packets in a row must agree (#183 S4)."""
    with open(path, 'rb') as stream:
        head = stream.read(1 << 20)
    for size, offset in ((188, 0), (192, 4)):
        for at in range(0, len(head) - offset - 4 * size):
            if all(head[at + offset + size * n] == ts_segments.SYNC for n in range(4)):
                return size, offset, at
    return None


def raw_packets(path, skipped=None):
    """Every packet of a transport stream as (PID, its bytes, offset of its sync byte), in order. A byte or a piece of
    a packet that does not fit the layout (junk at the start, a stray byte, a cut packet) is stepped over: the reader
    looks for the next sync byte that has another one a packet later, and adds what it passed to skipped[0] (#183 S4)."""
    found = transport_start(path)
    if found is None:
        raise RuntimeError(f'{Path(path).name} is not laid out as a transport stream.')
    size, offset, start = found
    sync = ts_segments.SYNC
    if skipped is not None:
        skipped[0] += start
    with open(path, 'rb') as stream:
        stream.seek(start)
        buffer, at, last = bytearray(), 0, False
        while True:
            if len(buffer) - at < size * 3 and not last:
                more = stream.read(size * 8192)
                last = not more
                buffer = buffer[at:] + more
                at = 0
            if len(buffer) - at < size:
                if skipped is not None:
                    skipped[0] += len(buffer) - at
                return
            if buffer[at + offset] == sync:
                yield (buffer[at + offset + 1] & 0x1F) << 8 | buffer[at + offset + 2], bytes(buffer[at:at + size]), offset
                at += size
                continue
            limit = len(buffer) if last else len(buffer) - size * 2
            where, resumed = at + offset + 1, -1
            while 0 <= (where := buffer.find(sync, where, limit + offset)):
                first, following = where - offset, where + size
                if (following < len(buffer) and buffer[following] == sync) or (
                        following >= len(buffer) and last and first + size <= len(buffer)):
                    resumed = first
                    break
                where += 1
            if resumed >= 0:
                new_at = resumed
            elif last:
                new_at = len(buffer)
            else:
                new_at = max(at + 1, limit)
            if skipped is not None:
                skipped[0] += new_at - at
            at = new_at
            if last and at >= len(buffer):
                return


# The PIDs that carry the programme maps, from the first PAT in the file.
def pmt_pids(path):
    section = None
    for count, (pid, packet, offset) in enumerate(raw_packets(path)):
        if count >= 200000:
            break
        if pid != 0 or not packet[offset + 3] & 0x10:
            continue
        # The payload follows the adaptation field, when the packet has one (#195).
        start = offset + 4
        if packet[offset + 3] & 0x20:
            start += 1 + packet[offset + 4]
        body = packet[start:offset + 188]
        if packet[offset + 1] & 0x40:
            if not body:
                continue
            body = body[1 + body[0]:]
            if len(body) < 8:
                raise ValueError('The programme table of the transport stream is damaged (its first packet is too short).')
            section = bytearray(body)
        elif section is not None:
            section += body
        else:
            continue
        # The table may run over several packets: read on until all of its length has arrived.
        length = (section[1] & 0x0F) << 8 | section[2]
        if len(section) < 3 + length:
            continue
        entries = bytes(section[8:3 + length - 4])
        return {(entries[at + 2] & 0x1F) << 8 | entries[at + 3] for at in range(0, len(entries) - 3, 4)
                if entries[at] << 8 | entries[at + 1]}
    return set()


# A second reader of the same packets, built differently from raw_packets (it searches for the sync bytes instead of
# stepping by the packet size): how many packets each of some PIDs has (#183 S4).
def counts_by_search(path, pids):
    found = transport_start(path)
    counts = {pid: 0 for pid in pids}
    if found is None:
        return counts
    size, offset, start = found
    with open(path, 'rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        where = start + offset
        while 0 <= (where := data.find(b'\x47', where)):
            ahead = where + size
            if (ahead < len(data) and data[ahead] == 0x47) or (ahead >= len(data) and where - offset + size <= len(data)):
                pid = (data[where + 1] & 0x1F) << 8 | data[where + 2]
                if pid in counts:
                    counts[pid] += 1
                where = ahead
            else:
                where += 1
    return counts


# What the packets of some PIDs of a file add up to: {pid: (packets, sha256 of them in order)}.
def packet_sums(path, pids):
    sums = {pid: [0, hashlib.sha256()] for pid in pids}
    for pid, packet, _ in raw_packets(path):
        if pid in sums:
            sums[pid][0] += 1
            sums[pid][1].update(packet)
    return {pid: (count, digest.hexdigest()) for pid, (count, digest) in sums.items()}


# Teletext, ad markers (SCTE-35), timed ID3, KLV and other data tracks that MKV, MP4 and MOV cannot hold are kept in a
# transport stream file beside the new file, named "<name> - data.ts" (E.1 step 12, P35, F13, #181). The packets of those
# PIDs are copied raw from the source, with the tables that describe them (PAT and PMT), so they are the source's own
# bytes and each keeps its PID. The programme guide (PID 0x12) is not kept this way: its details are written as tags.
# With the setting off the data is left out, and the log says so. A data track with no readable PID is left out too,
# and said. Returns (staged file, final name) or None; the staged file is None when an identical file is already there
# (the same recording saved in another format in the same folder).
def keep_data_sidecar(source, destination, before, keep, report, stage):
    data = [stream for stream in before['streams'] if stream['codec_type'] == 'data']
    if not data:
        return None
    names = ', '.join(f'{stream["index"] + 1} ({stream.get("codec_name", "data")})' for stream in data)
    if keep is None:
        # Another part of the job keeps the data of the whole recording.
        return None
    if not keep:
        report(f'Data tracks left out, as set: {names}.')
        return None
    pids, unreadable = {}, []
    for stream in data:
        try:
            pid = int(str(stream.get('id')), 0)
        except ValueError:
            unreadable.append(stream)
            continue
        if pid == GUIDE_PID:
            report('The programme guide (PID 0x12) is not kept as data: what it says about the programme is written '
                   'as tags where the new file can hold them.')
        else:
            pids[pid] = stream
    if unreadable:
        report('Left out, because the track has no readable PID to copy it by: '
               + ', '.join(f'{stream["index"] + 1} ({stream.get("codec_name", "data")})' for stream in unreadable) + '.')
    if not pids:
        return None
    layout = transport_start(source)
    suffix = '.m2ts' if layout and layout[:2] == (192, 4) else '.ts'
    target = destination.with_name(f'{destination.stem} - data{suffix}')
    staged = Path(stage, f'data{suffix}')
    wanted = set(pids) | {0} | pmt_pids(source)
    passed = [0]
    with open(staged, 'wb') as out:
        for pid, packet, _ in raw_packets(source, passed):
            if pid in wanted:
                out.write(packet)
    sums = packet_sums(staged, wanted)
    if packet_sums(source, wanted) != sums or {pid: count for pid, (count, _) in sums.items()
                                               } != counts_by_search(source, wanted):
        raise RuntimeError('The data tracks in the file beside the copy do not hold the same packets as the original, '
                           'so nothing was saved.')
    incomplete = passed[0]
    if incomplete:
        report(f'{incomplete} byte(s) of the recording did not fit the transport stream\'s packet layout (damage or '
               'extra bytes) and were stepped over. The data tracks beside the copy may be missing packets from '
               'those places.')
    if os.path.lexists(target):
        if target.is_file() and digest_of_file(target) == digest_of_file(staged):
            report(f'The data this copy cannot hold is already kept in {target.name}, from another copy of the '
                   'same recording.')
            return None, target, incomplete
        raise RuntimeError(f'{target.name} already exists, with other contents, and the data that the copy cannot '
                           'hold would be kept there. Choose a new name.')
    report(f'Data tracks the new file cannot hold ({", ".join(str(stream["index"] + 1) for stream in pids.values())}) '
           f'are kept in {target.name}: the source\'s own packets, each on the PID it had, with the tables that '
           'describe them. They are not decoded or played.')
    return staged, target, incomplete


# The SHA-256 of a file's bytes.
def digest_of_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# Television recordings (transport streams) in Joining (P37, D-045): each is first copied, without re-encoding and
# checked, into a temporary MKV with its own name, and the join then works on that copy, so cutting and appending are
# those of MKV clips. Returns the list of clips to join, with the temporary copies in place of the recordings. The
# stack closes the temporary folders. The recording itself is never touched. A recording with several programmes
# (channels) is refused: only one could be joined, and the others would be left out without a word.
def stage_television_clips(sources, stack, folder, report, extension=None):
    staged_names = plain_copy.TELEVISION | plain_copy.PROGRAM_STREAMS
    chosen = [number for number, source in enumerate(sources) if source.suffix.lower() in staged_names]
    if not chosen:
        return list(sources)
    refuse_dvd_pieces(sources)
    needed = sum(sources[number].stat().st_size for number in chosen)
    if shutil.disk_usage(folder).free < needed * 1.1:
        raise RuntimeError('Not enough free space beside the destination to copy the television recordings and DVD '
                           f'or camcorder files into temporary MKV files first. About {needed // 1_000_000_000 + 1} '
                           'GB is needed for them alone, before the join itself.')
    staged = list(sources)
    for number in chosen:
        source = sources[number]
        movie = probe(source)
        # What the file holds decides, not its name (#192): a transport stream is a television recording, a program
        # stream is a DVD or camcorder file, and nothing else is staged.
        transport = plain_copy.is_transport_stream(movie)
        if not (transport or plain_copy.is_program_stream(movie)):
            raise ValueError(f'Clip {number + 1} ({source.name}) does not hold a program stream or a television '
                             'recording, so it cannot be joined.')
        if transport and len(usable_programmes(source, movie)) > 1:
            raise ValueError(f'Clip {number + 1} ({source.name}) holds several programmes (channels). Joining can '
                             'take only one, so nothing was joined. Save the recording as MKV first, which writes one '
                             'file for each programme, and join the file you want.')
        if not transport and int(movie.get('format', {}).get('nb_programs') or 0) > 1:
            raise ValueError(f'Clip {number + 1} ({source.name}) holds several programmes. Joining can take only '
                             'one, so nothing was joined.')
        if extension in QUICKTIME_EXTENSIONS:
            # The temporary MKV declares one picture shape, so a recording that changes shape partway would be shown
            # in the wrong shape in MP4 or MOV (#183 S3).
            video = next((track for track in movie['streams'] if track['codec_type'] == 'video'
                          and not is_attached(track)), None)
            if video is not None:
                shown = picture_shapes.distinct(picture_shapes.runs_of(
                    tool('ffprobe'), source, video['index'],
                    Fraction(movie['format'].get('start_time') or 0) + Fraction(movie['format'].get('duration') or 0)))
                if len(shown) > 1:
                    raise ValueError(f'Clip {number + 1} ({source.name}) changes its picture shape partway ('
                                     + ' then '.join(picture_shapes.name_shape(item['shape']) for item in shown)
                                     + '). A joined '
                                     f'{extension[1:].upper()} would show every part in one shape, so nothing was '
                                     'joined. Save the recording on its own as MP4 or MOV, which keeps each shape, '
                                     'or choose MKV for the join.')
        kind = 'a television recording' if transport else 'a DVD or camcorder file (a program stream)'
        report(f'Clip {number + 1} ({source.name}) is {kind}. It is first copied, without '
               're-encoding, into a temporary MKV, and the copy is checked.')
        target = Path(stack.enter_context(job_control.staging('.meedya-tv-', folder)), f'{source.stem}.mkv')
        # Data tracks (teletext, ad markers) cannot go into a join; copy_plain says which are left out.
        try:
            report(copy_plain(source, target, report, data_sidecar=False).split('\n')[0])
        except (RuntimeError, ValueError):
            # A later piece of a DVD title starts partway through a picture group, so the copy's own checks stop at
            # its first pictures. Say what it looks like (D-096) instead of the copy check's count.
            if not transport and is_later_dvd_piece(source):
                raise ValueError(later_piece_message(number, source)) from None
            raise
        if not transport:
            refuse_later_dvd_piece(source, number, target)
        staged[number] = target
    return staged


# A DVD title is split into files of about 1 GB at any byte, named VTS_01_1.VOB, VTS_01_2.VOB and so on (#192).
DVD_PIECE = re.compile(r'^VTS_(\d\d)_([1-9])\.VOB$', re.IGNORECASE)


# Refuse a piece of a DVD title placed straight after the piece before it, from the same folder: the pieces are one
# recording, not clips to join, and nothing is written.
def refuse_dvd_pieces(sources):
    for earlier, later in zip(sources, sources[1:]):
        before, after = DVD_PIECE.match(earlier.name), DVD_PIECE.match(later.name)
        if (before and after and before.group(1) == after.group(1) and int(after.group(2)) >= 2
                and int(after.group(2)) == int(before.group(2)) + 1 and earlier.parent == later.parent):
            raise ValueError(f'{later.name} continues {earlier.name}. A DVD splits one title into pieces of about '
                             '1 GB at any point, so the pieces are one recording, not clips to join. Joining a DVD '
                             'title needs its IFO files, which is not supported yet. Nothing was joined.')


def is_later_dvd_piece(source):
    found = DVD_PIECE.match(source.name)
    return bool(found) and int(found.group(2)) >= 2


def later_piece_message(number, source):
    return (f'Clip {number + 1} ({source.name}) does not begin on a video keyframe, so it cannot be joined. This '
            'looks like a later piece of a DVD title. Nothing was joined.')


# A later piece of a DVD title on its own does not begin on a picture that stands alone, which a join needs.
def refuse_later_dvd_piece(source, number, copy):
    if not is_later_dvd_piece(source):
        return
    movie = probe(copy)
    video = next((track for track in movie['streams'] if track['codec_type'] == 'video'
                  and not is_attached(track)), None)
    if video is None:
        return
    first = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(video['index']),
                           '-read_intervals', '%+#1', '-show_entries', 'packet=flags', '-of', 'json',
                           str(copy)) or '{}').get('packets') or [{}]
    if 'K' not in first[0].get('flags', ''):
        raise ValueError(later_piece_message(number, source))


# A transport stream that holds several recordings: copy each part, checked, then join the parts (E.1 step 8, C.1).
def copy_spliced(source, destination, report, found, picture_shape=None, data_sidecar=True):
    size, _, cuts, _ = found
    needed = 4 * source.stat().st_size
    if shutil.disk_usage(destination.parent).free < needed:
        raise RuntimeError(f'Not enough free space beside the destination. About {needed // 1_000_000_000 + 1} GB is '
                           'needed to cut this file into its recordings, copy and join them.')
    with job_control.staging('.meedya-splice-', destination.parent) as folder:
        parts = ts_segments.write_parts(source, folder, found)
        probes = [probe(part) for part in parts]
        for number, other in enumerate(probes[1:], 2):
            if differences := part_differences(probes[0], other, allow_shape=True):
                raise RuntimeError(
                    f'This file holds {len(parts)} recordings one after another, and recording {number} differs from '
                    'the first in what a join needs to be equal: ' + '; '.join(differences) + '. Joining them across '
                    'such a change is not built yet, so nothing was saved.')
        shapes_differ = any(part_differences(probes[0], other) for other in probes[1:])
        report(f'This file holds {len(parts)} recordings one after another ('
               + '; '.join(f'part {number + 2} starts where {reason}' for number, (_, reason) in enumerate(cuts))
               + '). Every packet is kept once. Each recording is copied and checked on its own, then they are joined.')
        # The data the copies cannot hold is kept once, from the whole recording, and put in place after the copy (#181).
        side = keep_data_sidecar(source, destination, probe(source), data_sidecar, report, folder)
        if shapes_differ:
            return copy_spliced_shapes(source, destination, report, parts, folder, picture_shape, side)
        copies = []
        for number, part in enumerate(parts, 1):
            report(f'Recording {number} of {len(parts)}…')
            copies.append(Path(folder, f'{source.stem}-part{number:02d}.mkv'))
            copy_plain(part, copies[-1], report, splice=False, data_sidecar=None, tags_from=source)
            part.unlink()
        try:
            run_join_job({'sources': [str(path) for path in copies], 'destination': str(destination),
                          'trims': [{} for _ in copies]}, nested=True)
        except SystemExit:
            raise RuntimeError('The recordings were copied, but joining them failed. The reason is above.') from None
        note = publish_data_sidecar(side)
    return f'Saved and verified {len(parts)} joined recordings.\n{destination}{note}'


# Recordings of one kind of track that differ in picture shape (4:3 then 16:9): the parts are put end to end, with
# every packet kept once, as one stream, which then goes through the ordinary copy, where each shape is kept in MP4 and
# MOV or declared in MKV (P30, P32, D-049, D-087). The join of the parts cannot be used, because it needs equal shapes.
def copy_spliced_shapes(source, destination, report, parts, folder, picture_shape, side=None, join_name=False):
    # The parts are renamed first: their names hold the source's name, and a quote or backslash in it would break the
    # concat list's quoting for good (R9).
    parts = [part.rename(Path(folder, f'part{number:02d}.ts')) for number, part in enumerate(parts, 1)]
    listing = Path(folder, 'parts.txt')
    listing.write_text(''.join(f"file '{part.name}'\n" for part in parts), encoding='utf-8')
    staged = Path(folder, f'{source.stem}-continuous.ts')
    run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-f', 'concat', '-safe', '0', '-i', str(listing), '-map', '0',
        '-c', 'copy', '-map_metadata', '0', '-f', 'mpegts', str(staged))
    counts = [packet_counts(part) for part in parts]
    joined = packet_counts(staged)
    if [sum(count) for count in zip(*counts)] != joined:
        raise RuntimeError('The recordings were put end to end, but the result does not hold every packet once, so '
                           'nothing was saved.')
    for part in parts:
        part.unlink()
    report('The recordings are one stream now, with every packet present once. It is copied and checked next.')
    # The channel names and the guide are the original recording's, not the placeholders of the temporary stream.
    copy_plain(staged, destination, report, splice=False, picture_shape=picture_shape, data_sidecar=None,
               tags_from=source)
    note = publish_data_sidecar(side)
    what = 'clips' if join_name else 'recordings'
    return f'Saved and verified {len(parts)} {what} joined, with their picture shapes kept.\n{destination}{note}'


# Put the prepared data sidecar in place after the file it belongs to is saved. Returns a line to add to the result.
# A failure here is said plainly: the saved file is complete, but the data is not kept.
# A recording with damaged or extra bytes may have lost data packets: the original must stay, so the job ends with
# this error after the files are saved, which also stops a move to the Trash (#183 S4).
def refuse_incomplete_sidecar(side):
    if side and len(side) > 2 and side[2]:
        raise RuntimeError(f'The file is saved and the data it cannot hold is in {side[1].name}, but {side[2]} byte(s) '
                           'of the recording did not fit its packet layout, so that data may be incomplete. Do not '
                           'delete the original; it was not moved to the Trash.')


def publish_data_sidecar(side):
    if not side:
        return ''
    if side[0] is not None:
        try:
            with job_control.unstoppable():
                library.publish_file(side[0], side[1])
        except OSError as error:
            raise RuntimeError(f'The file is saved, but the data it cannot hold could NOT be kept in {side[1].name}: '
                               f'{error}. Do not delete the original.') from None
    refuse_incomplete_sidecar(side)
    if side[0] is None:
        return f'\nData the file cannot hold is already kept in {side[1]}'
    return f'\nData the file cannot hold is kept in {side[1]}'


# Joining clips of different picture shapes into MP4 or MOV (E.1 step 14, P38, B6, D-049, D-087, D-101). MP4 and MOV can
# hold each shape as its own sample description; MKV can declare only one. When the clips have the same tracks and differ
# only in the picture shape, they go through the ordinary join (trims, chapters, subtitles, other tracks and the sound
# layout all work as for any join), and the joined file then gets one sample description for each section whose shape
# differs from the one before (keep_section_shapes). The transport-stream route of P38 (D-089) is gone from joins; it
# stays for television recordings that change shape inside one recording (copy_spliced_shapes).
SHAPE_FIELDS = ('width', 'height', 'sample_aspect_ratio', 'display_aspect_ratio', 'extradata_hash')
# What a join across picture shapes does not compare: the pixel and display shape and the setup data, which carries the
# shape. Set while such a join is being made (see run_join_job).
SHAPE_BLIND_FIELDS = ('sample_aspect_ratio', 'display_aspect_ratio', 'extradata_hash')
SHAPE_JOIN = False


def set_shape_join(on):
    global SHAPE_JOIN
    SHAPE_JOIN = on


SHAPE_JOIN_INFORMATION = ('These clips differ in picture shape. MP4 and MOV keep each shape, so each clip is shown in '
                          'its own shape.')


# MKV can declare only one shape (D-089, which stands).
def refuse_shape_join_for(extension):
    if extension not in QUICKTIME_EXTENSIONS:
        raise ValueError('MKV can declare only one picture shape, so these clips, which differ in picture shape, cannot be joined into it without showing one of them in the wrong shape. Choose MP4 or MOV, which keep each shape.')


# Whether the clips differ only in picture shape (some video fields) and in nothing else a join compares. Returns
# True when they do, or None when they differ in anything else or not at all.
def shape_only_differences(movies):
    if len(movies) < 2:
        return None
    # Other tracks, chapters and start and end times are carried by the ordinary join (B6, D-101); a track that is not
    # the same in every clip is not a shape change and is refused as before.
    lists = [[join_track_signature(track) for track in movie['streams']] for movie in movies]
    found = False
    for other in lists[1:]:
        if len(other) != len(lists[0]):
            return None
        for first, then in zip(lists[0], other):
            if first == then:
                continue
            if first['codec_type'] != 'video' or first['codec_name'] not in picture_shapes.CODECS:
                return None
            if any(first[key] != then[key] for key in first if key not in SHAPE_FIELDS):
                return None
            # Only a change of the pictures' shape on screen: the stored size is the same (#183 S2). Clips of
            # another size go to the ordinary join, which refuses or joins them as before.
            if (first['width'], first['height']) != (then['width'], then['height']):
                return None
            # Setup data that differs while the shape is the same (for example different HDR10 or encoder messages
            # inside it) is not a change of picture shape (#204): the ordinary join decides what to do with it.
            if any(first[key] != then[key] for key in SHAPE_FIELDS if key != 'extradata_hash'):
                found = True
    if found:
        refuse_unequal_setup_in_a_shape(lists)
    # A turned picture (a portrait phone clip) keeps its turn in the container, which this route does not carry.
    if found and any(item.get('rotation') for movie in movies for track in movie['streams']
                     for item in track.get('side_data_list', ())):
        return None
    return found or None


# Clips of one picture shape share one description in the joined file, so their setup data (the encoder settings the
# pictures need to be decoded) must be the same. Where it differs, the later clip would not decode (#191, R18 S1).
def refuse_unequal_setup_in_a_shape(lists):
    for position in range(len(lists[0])):
        first = lists[0][position]
        if first['codec_type'] != 'video':
            continue
        groups = {}
        for clip, signature in enumerate(lists[number][position] for number in range(len(lists))):
            key = (signature['width'], signature['height'], signature['sample_aspect_ratio'],
                   signature['display_aspect_ratio'])
            groups.setdefault(key, []).append((clip + 1, signature['extradata_hash']))
        for members in groups.values():
            if len({hash_ for _, hash_ in members}) > 1:
                numbers = ' and '.join(f'clip {clip}' for clip, _ in members[:2])
                raise ValueError(f'The clips differ in picture shape, and {numbers} have the same shape but were '
                                 'made with different encoder settings, which one joined file cannot hold for both. '
                                 'Nothing was joined. Join clips of one shape first, or re-encode one of them.')


# A join across picture shapes lifts each shape from the video itself. A clip whose shape is stated only by its file
# wrapper (an aspect set while copying) has no such picture, so it is refused early with the reason (R18).
def refuse_container_only_shapes(sources, movies):
    for number, (source, movie) in enumerate(zip(sources, movies), 1):
        video = next((track for track in movie['streams'] if is_motion_video(track)), None)
        codec = video.get('codec_name') if video else None
        if codec not in picture_shapes.CODECS:
            continue
        writer, reader = picture_shapes.STREAM_FORMS[codec]
        result = subprocess.run((tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(source), '-map', f'0:{video["index"]}',
                                 '-c', 'copy', '-frames:v', '1', *picture_shapes.stream_conversion(codec),
                                 '-f', writer, '-'), capture_output=True)
        if result.returncode or not result.stdout:
            continue
        probed = subprocess.run((tool('ffprobe'), '-v', 'error', '-f', reader, '-show_entries', 'stream=sample_aspect_ratio',
                                 '-of', 'csv=p=0', '-'), input=result.stdout, capture_output=True)
        said = picture_shapes.ratio(probed.stdout.decode(errors='replace').strip().split(',')[0])
        inside = said or Fraction(1)
        stated = picture_shapes.ratio(video.get('sample_aspect_ratio')) or Fraction(1)
        # A wrapper states a display size in whole pixels (NTSC 16:9 as 853x480), so 853:720 and 32:27 are one shape.
        if inside != stated and abs(inside - stated) > Fraction(5, 1000) * inside:
            label = f'Clip {number} ({source.name})'
            if said is None:
                raise ValueError(f'{label} states its picture shape only in its file wrapper ({stated.numerator}:'
                                 f'{stated.denominator}), not inside the video, so a join cannot give it a shape of '
                                 'its own. Nothing was joined.')
            raise ValueError(f'{label} states one picture shape in its file wrapper ({stated.numerator}:'
                             f'{stated.denominator}) and a different one inside the video ({inside.numerator}:'
                             f'{inside.denominator}), so a join cannot tell which to give it. Nothing was joined.')


# The number of packets of each track of a file, in track order.
def packet_counts(path):
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-count_packets', '-show_entries',
                          'stream=index,nb_read_packets', '-of', 'json', str(path)))
    return [int(stream.get('nb_read_packets') or 0) for stream in sorted(data['streams'], key=lambda item: item['index'])]


# Copy a file without the full workflow into MKV, MP4, MOV or WebM, and prove each track unchanged.
def copy_plain(source, destination, report, update_progress=None, splice=True, programmes=None, only=None,
               picture_shape=None, data_sidecar=True, tags_from=None):
    source, destination = Path(source).resolve(), Path(destination)
    extension = destination.suffix.lower()
    if os.path.lexists(destination):
        raise RuntimeError('That output already exists. Choose a new name.')
    # The recording whose channel names and guide are written (a temporary stream made from it has FFmpeg's own).
    tag_source = Path(tags_from).resolve() if tags_from else source
    before = probe(source)
    library.refuse_apac(before)
    whole_file = only is None
    if only is not None:
        # One programme of a file that holds several: its own tracks, and its channel name (F19).
        before = dict(before, streams=[s for s in before['streams'] if s['index'] in only['streams']],
                      format=dict(before['format'], nb_programs=1))
    elif plain_copy.is_transport_stream(before) and int(before.get('format', {}).get('nb_programs') or 0) > 1:
        listing = usable_programmes(source, before)
        if len(listing) > 1:
            chosen = [item for item in listing if programmes is None or item['number'] in programmes]
            if not chosen:
                raise RuntimeError('None of the chosen programmes is in this file.')
            return copy_programmes(source, destination, report, listing, chosen, update_progress=update_progress,
                                   picture_shape=picture_shape, data_sidecar=data_sidecar)
        # Programmes listed with no tracks do not count: what is left is one programme, or none (#178 S1).
        before['format'] = dict(before['format'], nb_programs=len(listing))
        if listing:
            only = listing[0]
            before = dict(before, streams=[s for s in before['streams'] if s['index'] in only['streams']])
    if whole_file and splice and plain_copy.is_transport_stream(before) and extension in {'.mkv', '.mp4', '.mov'}:
        found = ts_segments.find_cuts(source)
        if found and found[2]:
            return copy_spliced(source, destination, report, found, picture_shape, data_sidecar)
    tracks, subtitles, left_out = plain_copy.plan(before, extension)
    tolerant = plain_copy.is_transport_stream(before)
    repairs = plan_timing_repairs(source, before, tracks, report)
    pictures = picture_edits(source)
    copying = {stream['index'] for stream in tracks + [stream for stream, _ in subtitles]}
    hiding = [track for track in pictures or () if mp4_edits.hides(track)]
    hiding += [track for track in uneven_edits(source) if track['track'] in copying]
    carry = False
    if hiding:
        if extension not in QUICKTIME_EXTENSIONS:
            refuse_matroska_for_hidden(source.name, hiding, extension)
        carry = hidden_route(source.name, hiding, ['adding subtitles'] if subtitles else [])
    # A Matroska file copied into MKV keeps everything it holds, its attached files included.
    matroska = extension == '.mkv' and same_container(before, '.mkv')
    if left_out:
        later = ' Data tracks are kept in a file beside the new one, as set.' if data_sidecar else ''
        report(f'Left out of {extension[1:].upper()}: {", ".join(left_out)}.'
               + (later if any(item.startswith('data track') for item in left_out) else ''))
    for track in tracks:
        if extension == '.mkv' and plain_copy.layout_label_changes(track):
            report(plain_copy.LABEL_NOTE.format(number=track['index'] + 1, layout=track['channel_layout'],
                                         usual=plain_copy.USUAL_LAYOUTS[track['channel_layout']]))
    with job_control.staging('.meedya-copy-', destination.parent) as stage:
        origin, working = source, before
        if source.suffix.lower() in plain_copy.RAW_VIDEO:
            # A raw video stream has no times. MKVToolNix reads its frame rate from the stream.
            merge = mkv_tool_path('mkvmerge')
            if not merge:
                raise RuntimeError('MKVToolNix is needed to time a raw video stream. Use Set Up Tools first.')
            origin = Path(stage, 'timed.mkv')
            run(merge, '--quiet', '-o', str(origin), str(source))
            working = probe(origin)
            report('A raw video stream carries no times. They follow the frame rate it declares, or 25 per second '
                   'when it declares none. Check the speed of the result.')
        if 'nut' in before.get('format', {}).get('format_name', '').split(',') and extension in {'.mp4', '.mov'}:
            # NUT ends its sound with an empty packet, which makes FFmpeg's MP4 writer drop the last real packet (F12,
            # #86). Through a temporary MKV every packet arrives: the temporary copy is proved equal to the source by
            # the digest of every track before it is used.
            origin = Path(stage, 'from-nut.mkv')
            run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(source), '-map', '0', '-c', 'copy', str(origin))
            working = probe(origin)
            for old_track, new_track in zip(plain_copy.media_tracks(before), plain_copy.media_tracks(working)):
                if track_digest(source, old_track) != track_digest(origin, new_track):
                    raise RuntimeError('The NUT file could not be copied into a temporary MKV without a change, so '
                                       'nothing was saved.')
            report('This NUT file is first copied into a temporary MKV, because writing MP4 straight from NUT drops '
                   'the last piece of sound.')
        partial = Path(stage, f'copy{extension}')
        report('Copying every track without re-encoding…')
        for track in tracks:
            if plain_copy.is_reformatted(track, extension):
                report(f'Track {track["index"] + 1} is disc PCM ({track["codec_name"]}), which {extension[1:].upper()} '
                       f'cannot hold as it is. Its samples are written as plain {plain_copy.disc_pcm_codec(track)} '
                       'and checked to decode to the same samples.')
        programme_tags = recording_details.program_tags(tag_source) if only is None else only['tags']
        guide = {}
        if tolerant:
            # A recording of one programme names it, so that a service table listing several channels still gives its
            # guide (#195).
            number = only['number'] if only is not None else only_programme_number(tag_source, before)
            guide = recording_details.guide_tags(tag_source, programme_tags, number)
            if guide:
                report('Added from the broadcast guide: ' + ', '.join(guide) + '.')
        command = recording_details.with_program_tags(
            plain_copy.command(tool('ffmpeg'), origin, partial, working, extension, tolerant, set(repairs)),
            source, extension, {**programme_tags, **guide})
        if carry:
            at = command.index('-i')
            command = [*command[:at], '-copyts', '-ignore_editlist', '1', *command[at:at + 2], '-avoid_negative_ts',
                       'disabled', *command[at + 2:]]
        if tolerant:
            copy_damaged(command, report)
        else:
            run(*command)
        if carry:
            report('Copying the source\'s edit lists…')
            copied = {new: old['index'] for new, old in enumerate(tracks)}
            carry_hidden_pictures(source, partial, copied)
            carried = track_ids_of(partial, copied)
        shape_sets = {}
        if plain_copy.is_transport_stream(before) or plain_copy.is_program_stream(before):
            shape_sets = keep_picture_shapes(source, partial, extension, tracks, before, picture_shape, report, stage)
        if extension == '.mov':
            mark_described_audio(partial, tracks)
        if matroska:
            positions = {stream['index']: position for position, stream in enumerate(
                stream for stream in before['streams'] if not is_attached(stream))}
            matroska_plan = [matroska_keep.Track(positions[stream['index']], 'copy')
                             for stream in tracks + [stream for stream, _ in subtitles]]
            keep_matroska_details(source, partial, matroska_plan, before, stage, report)
        keep_recording_details(source, partial, report,
                               plain_copy.lost_roles(working, probe(partial), extension))
        optimise_layout(partial, report)
        if update_progress:
            update_progress(0.6)
        report('Verifying every track…')
        written = probe(partial)
        if missing := [key for key in guide if key not in {name.lower() for name in written['format'].get('tags', {})}]:
            report('The broadcast guide gave ' + ', '.join(missing) + ', which this format could not hold.')
        kept = plain_copy.plan(working, extension)[0]
        reformatted = {track['index'] for track in tracks if plain_copy.is_reformatted(track, extension)}
        original = track_digests(source, tracks, reformatted)
        # The digests of a raw source are compared with the output directly, so the timing step is checked too.
        digests = {new['index']: original[old['index']] for old, new in zip(tracks, kept)} if origin != source else original
        decoded = {new['index'] for old, new in zip(kept, plain_copy.media_tracks(written)) if old['index'] in reformatted}
        plain_copy.verify(working, written, extension, digests,
                          track_digests(partial, plain_copy.media_tracks(written), decoded),
                          track_times(origin, generate=True), track_times(partial))
        check_timing_repairs(partial, list(zip(kept, plain_copy.media_tracks(written))), repairs)
        # A raw source is read through the timed file made above, which is what the copy came from.
        agree_to_losses(inventory_check(origin, partial, list(zip(kept, plain_copy.media_tracks(written))),
                                        working, written, names=True, extra_sets=shape_sets),
                        report, INVENTORY_ADVICE, inventory=True)
        if matroska:
            verify_matroska_details(source, partial, matroska_plan, (), report)
        if extension in QUICKTIME_EXTENSIONS:
            check_hidden_output(pictures, partial, [track['index'] for track in tracks
                                                    if track['codec_type'] == 'video'])
            if carry:
                verify_hidden_pictures(source, partial, carried)
        side = keep_data_sidecar(source, destination, before, data_sidecar, report, stage) if (
            plain_copy.is_transport_stream(before)) else None
        with job_control.unstoppable():
            library.publish_file(partial, destination)
            if side and side[0]:
                try:
                    library.publish_file(side[0], side[1])
                except BaseException:
                    destination.unlink()
                    raise
    refuse_incomplete_sidecar(side)
    return (f'Saved and verified {len(tracks)} track(s) and {len(subtitles)} subtitle track(s).\n{destination}'
            + (f'\nData the file cannot hold is kept in {side[1]}' if side else ''))


# Copy the audio into an M4A, MP3 or OGG file and verify it before publishing.
def export_audio(source, destination, report, update_progress=None):
    source, destination = Path(source).resolve(), Path(destination)
    extension = destination.suffix.lower()
    if os.path.lexists(destination):
        raise RuntimeError('That output already exists. Choose a new name.')
    before = probe(source)
    source_type = source.suffix.lower()
    kept, left_out = audio_export.plan(before, extension, source_type)
    left_out += audio_chapter_picture_left_out(source, extension, before)
    left_out += audio_cover_left_out(source, extension, before)
    # Sound that plays several stretches or at another speed is not copied as the file plays it (#164, #160).
    if not audio_export.has_apac(before):
        kept_indices = {stream['index'] for stream in kept}
        if any(track['kind'] == 'sound' and track['track'] in kept_indices for track in uneven_edits(source)):
            raise RuntimeError(f'{source.name} plays its sound in several separate stretches or at another speed, '
                               'and this app cannot yet save that sound on its own. Remux the file to MP4 or MOV '
                               'instead, which keeps it playing as it does now. Nothing was saved.')
    if left_out:
        report(f'{extension[1:].upper()} keeps {len(kept)} audio track(s). Left out: {", ".join(left_out)}.')
    with job_control.staging('.meedya-audio-', destination.parent) as stage:
        partial = Path(stage, f'audio{extension}')
        report('Copying audio without re-encoding…')
        spatial = audio_export.has_apac(before)
        cover = None
        if spatial:
            report('Copying Apple spatial audio with macOS…')
            run(apple_audio_copy(), 'copy', str(source), str(partial), 'audio')
            run(apple_audio_copy(), 'decode', str(partial))
        else:
            cover = plan_audio_cover(source, before, extension, stage, report)
            run(*recording_details.with_program_tags(
                audio_export.command(tool('ffmpeg'), source, partial, before, extension, cover), source, extension))
        if extension == '.m4a' and not spatial:
            # FFmpeg copies the first cover picture without the name kept for it in MP4 and MOV.
            covers = [] if cover and cover.get('omit') else audio_export.cover_pictures(before)[:1]
            # Beside keyed tags FFmpeg writes no cover at all, so it is written here, named or not.
            if covers and (source_type in audio_export.APPLE_SOURCES and user_tags(covers[0])
                           or recording_details.has_keyed_tags(source)):
                held = cover['data'] if cover and cover.get('data') else picture_bytes(source, covers[0]['index'])
                library.write_mp4_covers(partial, [held], [user_tags(covers[0])])
            mark_described_audio(partial, kept)
            if not recording_details.applies(source):
                write_back_m4a_details(source, partial, kept, report)
            # FFmpeg leaves out the hidden picture track of chapter pictures; M4A holds it, so it is put back (D-125).
            if source_type in CHAPTER_PICTURE_SOURCES:
                carry_chapter_pictures(source, partial, report)
        written_roles = plain_copy.media_tracks(probe(partial))
        keep_recording_details(source, partial, report, [
            f'{role.replace("_", " ")} flag on audio track {number}'
            for number, (old, new) in enumerate(zip(kept, written_roles), 1)
            for role in sorted(plain_copy.roles(old) - plain_copy.roles(new) - {'default'})])
        optimise_layout(partial, report)
        if update_progress:
            update_progress(0.7)
        report('Verifying the copied audio…')
        written = probe(partial)
        audio_export.verify(before, written, extension, track_digests(source, audio_export.audio_tracks(before)),
                            track_digests(partial, audio_export.audio_tracks(written)), source_type)
        if lost := audio_export.lost_tags(before, written, extension, source_type):
            report(f'These tags are not in the new file: {", ".join(lost)}.')
        if not spatial:
            # What else the new sound no longer holds, such as its start delay (E.1 step 1, P25, #70).
            agree_to_losses(inventory_check(source, partial, list(zip(kept, audio_export.audio_tracks(written))),
                                            before, written), report, INVENTORY_ADVICE, inventory=True)
        if spatial:
            lost = apple_copy_losses(source, before, partial, written)
            agree_to_losses(lost, report, 'Choose MOV or MP4 to keep a complete copy.')
            if not lost:
                report('Track languages and chapters were checked in the new file.')
        with job_control.unstoppable():
            library.publish_file(partial, destination)
    return f'Saved and verified {len(kept)} audio track(s) without re-encoding.\n{destination}'


# Plan, stage and verify a same- or cross-container export before publishing it.
# MOV can only say "colour range not stated" for a picture (its colour box has no range), and a reader takes motion JPEG
# with no range to be full range. A limited-range motion JPEG track in MKV would so be shown with wrong levels, which
# FFmpeg cannot prevent, so it is refused with the reason (#195, #175).
def refuse_limited_range_mjpeg_for_mov(name, movie, extension):
    if extension != '.mov':
        return
    for track in movie['streams']:
        if (is_motion_video(track) and track.get('codec_name') == 'mjpeg' and track.get('color_range') == 'tv'
                and not str(track.get('pix_fmt', '')).startswith('yuvj')):
            raise ValueError(f'{name} has motion JPEG video stated as limited range, which MOV cannot say, so a player '
                             'would show it as full range with the wrong blacks and whites. Choose MKV, which keeps it. '
                             'Nothing was saved.')


def remux(source, destination, report, aac_actions=None, alac_tracks=None, approved_audio_changes=None,
          auto_titles=False, confirm_fallbacks=None, replace_revision=None, pgs_sidecars=False,
          pgs_ocr=False, reviewed_subtitles=None, subtitle_positions=None, subtitle_crop=None,
          cea_companions=False, mkv_subtitle_codec=None, flac_tracks=None, track_order=None,
          alac_replacements=None, matrix_tracks=None, bitmap_crop=None, positioned_ass=None, lyrics=None, exclude_subtitles=False, update_progress=None, bitmap_ocr_results=None, sort_tracks=False,
          confirm_text_sidecars=None, confirm_standard_placement=None,
          hdr_conversions=None, report_statistics=None, apple_hevc=False, remove_added_setup=False,
          remove_added_sei=False, sound_placed_later=False, stream_hdr=None, speaker_fallback=None,
          edited_chapters=None):
    if replace_revision is not None:
        source = Path(source)
        if source.is_symlink() or not can_replace_source(source) or file_revision(source) != replace_revision:
            raise RuntimeError('The source is no longer safe to replace. Open it again or save a new copy.')
        if Path(destination).absolute() != source.absolute():
            raise RuntimeError('Replacement requires the original path.')
        destination = source.resolve()
    source, destination = Path(source).resolve(), Path(destination)
    if not source.is_file() or source.suffix.lower() not in VIDEO_INPUTS:
        raise RuntimeError('Choose an MKV, MP4, M4V or MOV source file.')
    extension = destination.suffix.lower()
    muxer = MEDIA_MUXERS.get(extension)
    if not muxer:
        raise RuntimeError('Choose an .mkv, .mp4 or .mov destination.')
    if replace_revision is None and (destination.exists() or destination.is_symlink()):
        raise RuntimeError('That output already exists. Choose a new name.')
    before = probe(source)
    library.refuse_apac(before)
    pictures = picture_edits(source)
    hiding = [track for track in pictures or () if mp4_edits.hides(track)]
    uneven = uneven_edits(source)
    if extension == '.mkv':
        # Sound and subtitles that this export writes. Data tracks are not written to MKV.
        kinds = {stream['index']: stream['codec_type'] for stream in before['streams']}
        written_uneven = [track for track in uneven if kinds.get(track['track']) == 'audio'
                          or kinds.get(track['track']) == 'subtitle' and not exclude_subtitles]
        if hiding or written_uneven:
            pcm = [stream for stream in before['streams'] if str(stream.get('codec_name', '')).startswith('pcm_')
                   and any(track['track'] == stream['index'] and track['kind'] == 'sound' for track in written_uneven)]
            gapped = False
            for stream in pcm:
                try:
                    verify_contiguous_audio(source, stream)
                except ValueError:
                    gapped = True
            refuse_matroska_for_hidden(source.name, hiding + written_uneven, extension, gapped)
    refuse_limited_range_mjpeg_for_mov(source.name, before, extension)
    if extension in QUICKTIME_EXTENSIONS and not SHAPE_JOIN and (
            same_container(before, '.mp4') or same_container(before, '.mov')):
        refuse_several_descriptions(source.name, picture_descriptions_in(source), extension)
    plain_chapters = None
    # With edited chapters the person has already been shown what the format leaves out, and the source's chapters are
    # replaced after the copy, so the older question about the source's own list is not asked.
    if extension in QUICKTIME_EXTENSIONS and same_container(before, '.mkv') and edited_chapters is None:
        # Said before anything is written (#197): FFmpeg would lose a chapter stored out of order or at the same time
        # as another, and a file whose chapters cannot be read by MKVToolNix cannot be checked.
        listed = len(before.get('chapters', []))
        tree = readable_matroska_chapters(source, listed)
        lines = left_out_of_plain_list(tree)
        if reason := matroska_chapter_loss(source.name, tree, listed, plain=bool(lines)):
            raise ValueError(reason + ' Choose MKV output, or put the chapters in order first.')
        if lines:
            if not confirm_plain_chapters(lines, extension):
                raise RuntimeError('Cancelled. MP4 and MOV would leave out ' + ', '.join(lines)
                                   + '. Choose MKV to keep them.')
            plain_chapters = plain_chapter_list(tree, Fraction(before['format'].get('duration') or 0))
            before['chapters'] = plain_chapters
            report('Keeping the main chapter list only. Left out: ' + ', '.join(lines) + '.')
    if replace_revision is not None and not same_container(before, extension):
        raise RuntimeError('Replacement requires the same input and output container.')
    cea_formats = (708, 608) if cea_companions is True else tuple(cea_companions or ())
    if any(kind not in (608, 708) for kind in cea_formats) or len(set(cea_formats)) != len(cea_formats):
        raise ValueError('Select CEA-608, CEA-708, or both.')
    if cea_companions and replace_revision is not None:
        raise RuntimeError('Adding CEA captions requires a staged export.')
    if mkv_subtitle_codec and (extension != '.mkv' or mkv_subtitle_codec not in {'subrip', 'ass'}):
        raise RuntimeError('Choose MKV for SRT or ASS subtitle companions.')
    auto_titles = title_types(auto_titles)
    title_languages = source_title_languages(source, before) if (
        auto_titles & {'audio', 'subtitle'} or reviewed_subtitles or sort_tracks or confirm_fallbacks) else {}
    video_titles = video_track_titles(source, before) if 'video' in auto_titles else {}
    aac_actions = aac_actions or {}
    approved_audio_changes = approved_audio_changes or {}
    alac_tracks = set(alac_tracks or ())
    flac_tracks = set(flac_tracks or ())
    matrix_tracks = set(matrix_tracks or ())
    LOG.info('Remux source: %s. Destination: %s. AAC choices: %s. ALAC tracks: %s.',
             source, destination, aac_actions, sorted(alac_tracks))
    LOG.info('Source container: %s. Tracks (index, type, codec): %s. Chapters: %d.',
             before['format']['format_name'],
             [(s['index'], s['codec_type'], s.get('codec_name')) for s in before['streams']],
             len(before.get('chapters', [])))
    check_native_video_compatibility(source, before, extension)
    native_stereo = stereo_video.mp4_video_signals(source) if any(same_container(before, ext) for ext in QUICKTIME_EXTENSIONS) else {}
    restore_stereo = extension in QUICKTIME_EXTENSIONS and any(any(entries) or refs for entries, refs in native_stereo.values())
    mkv_modes = {}
    if extension == '.mkv':
        for track_id, signal in native_stereo.items():
            if not (any(signal[0]) or signal[1]):
                continue
            mode = stereo_video.plain_mp4_stereo_mode(signal)
            if not mode:
                raise RuntimeError('This MP4 has native stereoscopic metadata that cannot be mapped losslessly to MKV.')
            mkv_modes[track_id] = mode
    chapter_indices = chapter_index_streams(source, before)
    if chapter_indices:
        report(f'Rebuilding the QuickTime chapter index from {len(before["chapters"])} chapters.')
    if extension in QUICKTIME_EXTENSIONS:
        for stream in before['streams']:
            if (str(stream.get('codec_name', '')).startswith('pcm_') and (stream.get('channels') or 0) in (6, 8)
                    and stream.get('channel_layout') in (None, 'unknown')):
                report(f'Track {stream["index"] + 1} does not name its speakers. It will be labelled as standard '
                       f'{"5.1" if stream["channels"] == 6 else "7.1"} with the channel order unchanged.')
    excluded = {stream['index'] for stream in before['streams']
                if exclude_subtitles and (stream['codec_type'] == 'subtitle'
                                          or stream.get('codec_tag_string') in {'c608', 'c708'})}
    # A time code track is not copied as a track: its start time is the video's own TIMECODE tag, which MKV keeps as
    # a tag and MP4 and MOV turn back into the track (F3, #77, P26).
    excluded |= timecode_track_indices(before)
    reels = timecode_reels(before)
    agree_to_losses(timecode_losses(before, extension), report, 'Choose MOV, which keeps the reel name, or agree to go on without it.', inventory=True)
    iamf_tracks = iamf_track_indices(before)
    preserved_captions = [stream for stream in before['streams']
                          if not exclude_subtitles and extension in QUICKTIME_EXTENSIONS and any(same_container(before, ext) for ext in QUICKTIME_EXTENSIONS)
                          and stream.get('codec_tag_string') in {'c608', 'c708'}]
    caption_indices = {stream['index'] for stream in preserved_captions}
    pgs_tracks = [stream for stream in before['streams'] if
                  not exclude_subtitles and extension in QUICKTIME_EXTENSIONS and pgs_sidecars and stream.get('codec_name') in BITMAP_SUBTITLE_CODECS]
    if pgs_tracks and replace_revision is not None:
        raise RuntimeError('An export with bitmap subtitle sidecars requires a new destination.')
    if pgs_tracks and os.path.lexists(destination.with_name(destination.name + '.subtitles')):
        raise RuntimeError('The subtitle sidecar folder already exists. Choose a new destination.')
    pgs_indices = {stream['index'] for stream in pgs_tracks}
    reviewed_subtitles = reviewed_subtitles or {}
    original_reviewed_subtitles = reviewed_subtitles
    original_subtitle_positions = subtitle_positions = subtitle_positions or {}
    if subtitle_positions.keys() - reviewed_subtitles.keys():
        raise RuntimeError('Position data must be paired with a reviewed SRT.')
    if reviewed_subtitles.keys() - pgs_indices:
        raise RuntimeError('Reviewed subtitles must be matched to a bitmap track being exported.')
    # A track replaced by an AAC copy is not written, so the output does not have to hold its format.
    replaced = {index for index, action in aac_actions.items() if action == 'replace'}
    check_mux_compatibility(dict(before, streams=[stream for stream in before['streams']
                                                  if stream['index'] not in excluded | replaced]),
                            extension, pgs_sidecars)
    source_streams = {stream['index']: stream for stream in before['streams']}
    # Cover pictures are written separately: FFmpeg turns them into video tracks in MKV and drops them from MP4.
    covers = [stream for stream in before['streams'] if (stream.get('disposition', {}).get('attached_pic')
                                                         or converts_cover(stream, extension))
              and stream['index'] not in excluded]
    cover_indices = {stream['index'] for stream in covers}
    # A cover the output cannot hold is converted once, and the change is an item the person approves first (D-131).
    cover_changes = plan_cover_conversions(source, covers, extension)
    if cover_changes:
        agree_to_losses([change['phrase'] for change in cover_changes.values()], report, COVER_ADVICE)
    alac_replacements = alac_replacements or {}
    valid_replacements = alac_replacement_pairs(before)
    for slot, donor in alac_replacements.items():
        if (slot, donor) not in valid_replacements or slot in aac_actions or slot in flac_tracks:
            raise ValueError('The ALAC replacement source and slot do not have matching audio properties.')
        old, lossless = source_streams[slot], source_streams[donor]
        verify_track_offset(old, lossless)
        tolerance = max(Fraction(old['time_base']), Fraction(lossless['time_base']))
        if abs(verify_contiguous_audio(source, old) - verify_contiguous_audio(source, lossless)) > tolerance:
            raise ValueError('The ALAC replacement and the old track have different end times.')
    if track_order is not None and (len(track_order) != len(source_streams) or set(track_order) != source_streams.keys()):
        raise ValueError('Track order must list each original track exactly once.')
    if (set(aac_actions) | alac_tracks | flac_tracks | matrix_tracks) - (source_streams.keys() - chapter_indices):
        raise ValueError('An audio conversion refers to an unknown track.')
    # Auro-3D (D-012, D-051): examine every track this export would make a copy from or replace.
    copied_from = ({index for index, action in aac_actions.items() if action} | alac_tracks | flac_tracks
                   | matrix_tracks | set(alac_replacements) | set(alac_replacements.values()))
    detect_auro(source.name, source, before, [source_streams[index] for index in sorted(copied_from)], report)
    for slot in alac_replacements:
        if auro_protection(source_streams[slot]):
            raise ValueError(auro_replacement_refusal(source_streams[slot]))
    layouts = {}
    if alac_tracks or alac_replacements:
        layouts['alac'] = encoder_layouts('alac')
    if flac_tracks:
        layouts['flac'] = encoder_layouts('flac')
    if any(aac_actions.values()):
        layouts['aac'] = selected_aac_encoder()[2]
    planned = []
    targets = {}
    for stream in (source_streams[index] for index in track_order or source_streams):
        stream_index = stream['index']
        if stream_index in chapter_indices | pgs_indices | caption_indices | excluded | cover_indices:
            continue
        action = aac_actions.get(stream_index)
        add_alac = stream_index in alac_tracks
        add_flac = stream_index in flac_tracks
        if stream_index in alac_replacements:
            if stream_index in matrix_tracks:
                raise ValueError('Choose either ALAC replacement or a matrix companion for this track.')
            donor = source_streams[alac_replacements[stream_index]]
            target, reason = companion_parameters(donor, 'alac', layouts['alac'])
            if reason or target['changes']:
                raise ValueError(reason or 'ALAC replacement requires exact sample parameters.')
            if target['depth'] < int(stream.get('bits_per_raw_sample') or 0):
                raise ValueError('The replacement would reduce the existing ALAC bit depth.')
            if holds_auro(donor) and (blocker := auro_copy_blocker(donor, 'alac', target)):
                raise ValueError(blocker)
            targets[len(planned)] = target
            planned.append((stream, 'alac', True))
            continue
        if action not in (None, 'add', 'replace') or (action and
                (stream['codec_type'] != 'audio' or stream.get('codec_name') == 'aac')):
            raise ValueError('Invalid AAC action.')
        if action == 'replace' and (stream['index'] in iamf_tracks
                                    or is_lossless_source(stream)
                                    or audio_preservation_status(source, stream) != 'plain'):
            raise ValueError('Replacement requires verified plain stereo without detected playback metadata.')
        if ((add_alac or add_flac) and not is_lossless_source(stream)
                or add_alac and stream.get('codec_name') == 'alac'
                or add_flac and stream.get('codec_name') == 'flac'):
            raise ValueError('Lossless companions require a supported lossless audio source.')
        if (action or add_alac or add_flac) and needs_spatial_render(stream, iamf_tracks):
            raise ValueError('This spatial audio needs a rendered mix before a companion can be created.')
        if action != 'replace':
            planned.append((stream, None, False))
        # FLAC goes before ALAC, so a track's exact copy sits before its relabelled one (D-109).
        for codec, selected in (('aac', action), ('flac', add_flac), ('alac', add_alac)):
            if not selected:
                continue
            target, reason = companion_parameters(stream, codec, layouts[codec], speaker_fallback)
            if reason:
                raise ValueError(f'Track {stream_index + 1}: {reason}')
            if holds_auro(stream) and (blocker := auro_copy_blocker(stream, codec, target)):
                raise ValueError(blocker)
            if target['changes'] and approved_audio_changes.get((stream_index, codec)) != target:
                raise ValueError(f'Track {stream_index + 1}: Confirm the {codec.upper()} parameter changes first.')
            if action == 'replace' and target['changes']:
                raise ValueError('A conversion with changed audio parameters must keep the original track.')
            targets[len(planned)] = target
            planned.append((stream, codec, codec == 'aac' and action == 'replace'))
        if stream_index in matrix_tracks:
            if holds_auro(stream) and (blocker := auro_copy_blocker(stream, 'ac3', {})):
                raise ValueError(blocker)
            if action or not matrix_source(stream, iamf_tracks):
                raise ValueError('Matrix companions need a supported multichannel source without another AAC conversion.')
            rate = int(stream['sample_rate'])
            if aac_rate(rate, 'stereo', 's16') != rate:
                raise ValueError('The selected AAC encoder cannot encode this stereo matrix at the source sample rate.')
            for codec, sample_format in (('ac3', 'fltp'), ('aac', 's16')):
                targets[len(planned)] = {'layout': 'stereo', 'channels': 2, 'rate': rate,
                                         'sample_format': sample_format,
                                         'filter': 'aresample=out_chlayout=stereo:matrix_encoding=dplii',
                                         'matrix': True}
                planned.append((stream, codec, False))
    subtitle_order = sort_tracks and track_order is None
    original_language = original_audio_language(before, title_languages) if subtitle_order else 'und'
    if subtitle_order:
        planned, targets = sort_planned_audio(planned, targets)
        if extension == '.mkv':
            indices = [index for index, (track, _, _) in enumerate(planned) if track['codec_type'] == 'subtitle']
            sorted_subtitles = sorted((planned[index] for index in indices),
                                      key=lambda item: subtitle_priority(item[0], original_language, title_languages))
            for index, item in zip(indices, sorted_subtitles):
                planned[index] = item
    # Lossless copies can be large. Nothing is written when the destination cannot hold the file and them (#219).
    refuse_without_space_for_companions(source, destination, before, planned, targets)
    hdr_conversions = {index: ops for index, ops in (hdr_conversions or {}).items() if hdr_metadata.ops_active(ops)}
    hdr_analysis, hdr_tools = {}, {}
    if hdr_conversions:
        hdr_analysis = analyze_movie_hdr(source, before)
        planned_video = {stream['index'] for stream, _, _ in planned if is_motion_video(stream)}
        for index, ops in sorted(hdr_conversions.items()):
            if index not in planned_video or index not in hdr_analysis:
                raise ValueError(f'Track {index + 1} is not a video track in this output.')
            hdr_metadata.validate_ops(hdr_analysis[index], ops, hdr_analysis[index]['blocker'])
        if cea_companions and extension == '.mkv':
            raise ValueError('Embedded MKV CEA cannot be combined with HDR conversion yet.')
        needed_space = (len(hdr_conversions) + 2) * source.stat().st_size
        if shutil.disk_usage(destination.parent).free < needed_space:
            raise RuntimeError('Not enough free space for HDR staging. '
                               f'About {needed_space // 1_000_000} MB is needed beside the destination.')
        hdr_tools = find_hdr_tools()
        missing = set().union(*(hdr_metadata.required_tools(ops) for ops in hdr_conversions.values())) - hdr_tools.keys()
        if missing:
            raise RuntimeError(f'{", ".join(sorted(missing))} is required for the selected HDR conversion.')
        for index in sorted(hdr_conversions):
            report(f'Video track {index + 1} HDR: {hdr_analysis[index]["summary"]}')
    # A file that hides pictures is copied without its edit lists, which are then written into the copy.
    carry, changes = False, []
    copying = {stream['index'] for stream, _, _ in planned}
    hiding += [track for track in uneven if track['track'] in copying]
    if hiding:
        changes = [words for words, asked in (
            ('converting or adding sound', any(codec for _, codec, _ in planned)),
            ('HDR conversion', hdr_conversions), ('adding CEA captions', cea_companions),
            ('adding subtitles or lyrics', reviewed_subtitles or lyrics or pgs_tracks),
            ('converting subtitles', any(stream.get('codec_name') in {'subrip', 'ass', 'ssa'}
                                         for stream, _, _ in planned)),
            ('keeping closed-caption tracks', preserved_captions)) if asked]
        carry = hidden_route(source.name, hiding, changes)
        if any(track['kind'] == 'video' for track in hiding):
            kept = ('They stay hidden: its edit lists are written into the new file.' if carry
                    else 'The new file keeps them hidden.')
        else:
            kept = 'Its edit lists are written into the new file, so that it plays as it does now.'
        report(f'{source.name} {hidden_summary(hiding)}. {kept}')
    selections = {
        'Destination': str(destination),
        'Output': f'{extension[1:].upper()} · {"update existing" if replace_revision else "new copy"}',
        'Rename track types': [TRACK_TITLE_TYPES[kind] for kind in sorted(auto_titles)],
        'AAC choices': {index + 1: action for index, action in aac_actions.items()},
        'ALAC tracks': sorted(index + 1 for index in alac_tracks),
        'FLAC tracks': sorted(index + 1 for index in flac_tracks),
        'ALAC replacements': {index + 1: donor + 1 for index, donor in alac_replacements.items()},
        'Stereo matrix tracks': sorted(index + 1 for index in matrix_tracks),
        'Approved audio changes': {f'{index + 1} {codec.upper()}': target.get('changes')
                                   for (index, codec), target in approved_audio_changes.items()},
        'Track order': ([index + 1 for index in track_order] if track_order
                        else 'audio by losslessness and channel count' if sort_tracks else 'source order'),
        'Timed text conversion': sorted(stream['index'] + 1 for stream in before['streams']
                                           if not exclude_subtitles and extension in QUICKTIME_EXTENSIONS
                                           and stream.get('codec_name') in {'subrip', 'ass', 'ssa'}),
        'Exclude subtitles and captions': exclude_subtitles,
        'CEA captions': list(cea_formats),
        'Bitmap sidecars and OCR': {'sidecars': bool(pgs_sidecars), 'OCR drafts': bool(pgs_ocr)},
        'Reviewed SRT': {index + 1: str(path) for index, path in reviewed_subtitles.items()},
        'Cue position files': {index + 1: str(path) for index, path in subtitle_positions.items()},
        'Text crop margins': subtitle_crop,
        'PGS crop margins': bitmap_crop,
        'MKV text companion': mkv_subtitle_codec,
        'Positioned ASS': {index + 1: str(path) for index, path in (positioned_ass or {}).items()},
        'LRC lyrics': [str(lyrics[0]), lyrics[1]] if lyrics else None,
        'HDR conversions': {index + 1: hdr_metadata.describe_ops(ops, hdr_analysis[index]) for index, ops in sorted(hdr_conversions.items())},
    }
    report('Selected remux options\n' + '\n'.join(
        f'  {label}: {json.dumps(value, ensure_ascii=False)}' for label, value in selections.items()))
    with job_control.staging('.meedya-remux-', destination.parent) as stage:
        partial = Path(stage, f'media{extension}')
        prepared_text, text_sidecars = {}, []
        placement_review_sidecars = set()
        if extension in QUICKTIME_EXTENSIONS:
            video = next((stream for stream, _, _ in planned if is_motion_video(stream)), None)
            video_size = (video['width'], video['height']) if video else None
            text_sources = [stream for stream, _, _ in planned
                            if stream.get('codec_name') in {'subrip', 'ass', 'ssa'}]
            if text_sources:
                report('Checking subtitle conversion before copying video and audio…')
                prepared_text, text_sidecars = preflight_text_tracks(
                    source, text_sources, Path(stage), report, video_size, muxer,
                    confirm_standard_placement if replace_revision is None else None)
            if text_sidecars:
                if replace_revision is not None or os.path.lexists(destination.with_name(destination.name + '.subtitles')):
                    raise RuntimeError('Subtitle sidecars require a new output and sidecar folder.')
                fallback_entries = [entry for _, entry in text_sidecars
                                    if entry['source_stream_index'] not in prepared_text]
                if fallback_entries and confirm_text_sidecars and not confirm_text_sidecars(fallback_entries):
                    return None
                sidecar_indices = {entry['source_stream_index'] for entry in fallback_entries}
                retained = [(index, item) for index, item in enumerate(planned)
                            if item[0]['index'] not in sidecar_indices]
                targets = {new: targets[old] for new, (old, _) in enumerate(retained) if old in targets}
                planned = [item for _, item in retained]
            for source_index, path in list(reviewed_subtitles.items()):
                cues = ''
                try:
                    cues = subtitle_cues(path, 0)
                    positions = {0: subtitle_positions[source_index]} if source_index in subtitle_positions else {}
                    verify_timed_text_preview(path, cues, Path(stage), muxer, video_size, positions,
                                              subtitle_crop, reviewed_text_colors(cues))
                except (RuntimeError, ValueError) as error:
                    can_drop_placement = (source_index in subtitle_positions and confirm_standard_placement
                                          and standard_placement_verifies(path, cues, Path(stage), muxer, video_size))
                    if can_drop_placement:
                        placement_review_sidecars.add(source_index)
                    subtitle_positions = {index: review for index, review in subtitle_positions.items()
                                          if index != source_index}
                    if can_drop_placement and confirm_standard_placement(source_streams[source_index]):
                        report(f'Embedding bitmap track {source_index + 1} as text with standard placement.')
                        continue
                    if bitmap_ocr_results is None and not can_drop_placement:
                        raise RuntimeError(f'Track {source_index + 1} reviewed SRT cannot be embedded. {error}') from error
                    report(f'Keeping bitmap track {source_index + 1} and its subtitle text as sidecars. {error}')
                    reviewed_subtitles = {index: draft for index, draft in reviewed_subtitles.items()
                                          if index != source_index}
        report('Copying tracks and encoding selected audio companions…')
        encode_aac = any(codec == 'aac' for _, codec, _ in planned)
        ffmpeg = tool('ffmpeg')
        if encode_aac:
            ffmpeg, aac_encoder, _ = selected_aac_encoder()
            preference = preferred_aac_encoder()
            if aac_encoder != preference:
                report(f'{AAC_ENCODER_NAMES[preference]} is unavailable. Using {AAC_ENCODER_NAMES[aac_encoder]}.')
            mode = f' mode {fdk_vbr_mode()} of 5' if aac_encoder == 'libfdk_aac' else ''
            report(f'Encoding AAC-LC with {AAC_ENCODER_NAMES[aac_encoder]} VBR{mode}.')
        command = [ffmpeg, '-v', 'error', '-nostdin', '-copyts',
                   *(('-ignore_editlist', '1') if carry else ()), '-i', str(source)]
        apple_inputs = {}
        for index, (stream, codec, _) in enumerate(planned):
            if codec != 'alac' or not targets[index]['apple_encoder']:
                continue
            encode_source = source_streams[alac_replacements.get(stream['index'], stream['index'])]
            if encode_source.get('start_time') is None:
                raise ValueError(f'Track {stream["index"] + 1} has no offset for staging Apple ALAC.')
            report(f'Encoding track {stream["index"] + 1} at {targets[index]["depth"]} bits with Apple ALAC…')
            encoded = stage_apple_alac(source, encode_source, targets[index], Path(stage))
            apple_inputs[index] = len(apple_inputs) + 1
            command.extend(('-itsoffset', stream['start_time'], '-i', str(encoded)))
        reviewed_inputs = []
        for stream in pgs_tracks:
            path = reviewed_subtitles.get(stream['index'])
            if path is None:
                continue
            from_file = probe(path)['streams']
            if len(from_file) != 1 or from_file[0].get('codec_name') != 'subrip':
                raise RuntimeError(f'{Path(path).name} must contain one SubRip subtitle track.')
            reviewed_inputs.append((path, stream))
            command.extend(('-i', str(path)))
        cropped_inputs = []
        ass_inputs = {}
        for source_index, path in (positioned_ass or {}).items():
            original = source_streams.get(source_index, {})
            if extension != '.mkv' or original.get('codec_name') not in BITMAP_SUBTITLE_CODECS:
                raise ValueError('A positioned ASS companion requires MKV and a matching bitmap track.')
            streams = probe(path)['streams']
            if len(streams) != 1 or streams[0].get('codec_name') != 'ass':
                raise ValueError(f'{Path(path).name} must contain one ASS subtitle track.')
            ass_inputs[source_index] = (Path(path), original)
        if extension == '.mkv' and bitmap_crop:
            originals = [stream for stream in before['streams'] if stream.get('codec_name') == 'hdmv_pgs_subtitle']
            crop_folder = Path(stage) / 'pgs-crop'
            crop_folder.mkdir()
            manifest = extract_pgs_sidecars(source, before, originals, crop_folder) if originals else []
            video = next((stream for stream, _, _ in planned if is_motion_video(stream)), None)
            for entry in manifest:
                if prepare_cropped_pgs(crop_folder, entry, bitmap_crop, video, report):
                    path = crop_folder / entry['crop_adjusted']
                    stream = source_streams[entry['source_stream_index']]
                    cropped_inputs.append((path, stream))
                    command.extend(('-i', str(path)))
        for path, _ in ass_inputs.values():
            command.extend(('-i', str(path)))
        if lyrics:
            lrc, language = lyrics
            if not re.fullmatch(r'[a-z]{3}', language):
                raise ValueError('Use a three-letter ISO 639-2 language code for lyrics.')
            duration = before['format'].get('duration')
            if duration is None:
                raise ValueError('The source has no duration for placing lyrics.')
            lyric_srt = Path(stage) / 'lyrics.srt'
            lyric_srt.write_text(caption_tracks.lrc_subrip(lrc, round(Fraction(duration) * 1000)),
                                 encoding='utf-8')
            command.extend(('-i', str(lyric_srt)))
        text_inputs = {}
        next_input = 1 + len(apple_inputs) + len(reviewed_inputs) + len(cropped_inputs) + len(ass_inputs) + bool(lyrics)
        for source_index, (path, _) in prepared_text.items():
            text_inputs[source_index] = next_input
            next_input += 1
            command.extend(('-i', str(path)))
        hdr_staged, hdr_inputs = {}, {}
        hdr_share = 0.3 if hdr_conversions else 0
        if hdr_conversions and report_statistics:
            report_statistics('Preparing HDR video tracks')
        for position, (index, ops) in enumerate(sorted(hdr_conversions.items())):
            # Map one video track’s staging progress into the shared job fraction.
            def hdr_update(value, position=position):
                if update_progress:
                    update_progress(hdr_share * (position + value) / len(hdr_conversions))
            hdr_staged[index] = stage_hdr_video(source, source_streams[index], hdr_analysis[index], ops,
                                                Path(stage, 'hdr', f'track-{index + 1}'), hdr_tools, report, hdr_update)
            hdr_inputs[index] = next_input + position
            command.extend(('-i', str(hdr_staged[index]['path'])))
        # FFmpeg's MOV writer leaves out the Dolby Vision configuration box that its MP4 writer keeps (#74), so for MOV
        # the box is written from the source's own record afterwards. Tracks converted above carry their own.
        dovi_records = {}
        if extension == '.mov':
            for stream in before['streams']:
                for item in stream.get('side_data_list', []) if is_motion_video(stream) else ():
                    if item.get('side_data_type') == DOVI_SIDE_DATA and stream['index'] not in hdr_staged:
                        dovi_records[stream['index']] = hdr_metadata.record_from_side_data(item)
        dovi_records.update({index: staged['record'] for index, staged in hdr_staged.items()})
        restore_dovi = extension in QUICKTIME_EXTENSIONS and bool(dovi_records)
        chapter_input = '0'
        listed_chapters = plain_chapters
        if carry and listed_chapters is None and before.get('chapters'):
            # Read without the edit lists, FFmpeg would give the chapters other times.
            listed_chapters = before['chapters']
        if listed_chapters is not None:
            listing = Path(stage) / 'plain-chapters.ffmeta'
            write_chapter_metadata(listing, [(chapter, Fraction(0)) for chapter in listed_chapters])
            chapter_input = str(command.count('-i'))
            command.extend(('-f', 'ffmetadata', '-i', str(listing)))
        command.extend(('-avoid_negative_ts', 'disabled', '-map_chapters', chapter_input,
                        '-map_metadata', '0', '-c', 'copy'))
        command.extend(recording_details.tag_options(source, extension))
        if extension == '.mkv':
            command.extend(recording_details.date_options(user_tags(before['format']).get('creation_time')))
        command.extend(recording_details.without_cover_record(source))
        if extension in QUICKTIME_EXTENSIONS:
            # The selected muxer writes ftyp. Do not duplicate the source brand in mdta.
            for key in ('major_brand', 'minor_version', 'compatible_brands'):
                command.extend(('-metadata', f'{key}='))
            dates = set(user_tags(before['format']).get('creation_time', '').split(';'))
            if len(dates) == 1 and (creation_time := next(iter(dates))):
                command.extend(('-metadata', f'creation_time={creation_time}'))
        expected = deepcopy(before)
        expected['streams'] = []
        audio_start_edits = {}
        track_dates = {}
        if extension in QUICKTIME_EXTENSIONS and same_container(before, '.mkv'):
            segment_title = stereo_video.mkv_segment_title(source)
            if segment_title and segment_title != user_tags(before['format']).get('title'):
                # MP4 and MOV have one title, which the TITLE tag takes. Keep the other under its own name.
                report('Keeping the segment title as a second tag named segment_title.')
                command.extend(('-metadata', f'segment_title={segment_title}'))
                expected['format'].setdefault('tags', {})['segment_title'] = segment_title
        chapter_titles = timestamp_chapter_titles(before)
        if chapter_titles:
            report(f'Naming {len(chapter_titles)} timestamp-only chapters…')
        for index, title in chapter_titles.items():
            chapter = expected['chapters'][index]
            chapter['tags'] = {key: value for key, value in chapter['tags'].items()
                               if key.lower() != 'title'}
            chapter['tags']['title'] = title
            command.extend((f'-metadata:c:{index}', f'title={title}'))
        # The best sound track is marked as default, in an MKV made from an MKV too (D-061). Such a copy keeps
        # every other flag of every track (D-058).
        default_index = default_audio_index(planned, iamf_tracks)
        hdr_writes = {}
        for index, (stream, codec, replace) in enumerate(planned):
            if index in apple_inputs:
                command.extend(('-map', f'{apple_inputs[index]}:a:0'))
            elif stream['index'] in text_inputs:
                command.extend(('-map', f'{text_inputs[stream["index"]]}:s:0'))
            elif stream['index'] in hdr_inputs:
                command.extend(('-map', f'{hdr_inputs[stream["index"]]}:v:0'))
            else:
                command.extend(('-map', f'0:{alac_replacements.get(stream["index"], stream["index"])}'))
            command.extend((f'-map_metadata:s:{index}', f'0:s:{stream["index"]}'))
            predicted = deepcopy(stream)
            if stream['index'] in hdr_staged:
                predicted['side_data_list'] = deepcopy(hdr_staged[stream['index']]['side_data_list'])
            if is_motion_video(stream) and stream.get('id'):
                mode = mkv_modes.get(int(stream['id'], 0))
                if mode:
                    command.extend((f'-metadata:s:{index}', f'stereo_mode={mode}'))
            predicted['index'] = index
            if is_motion_video(stream) and stream['index'] in reels and extension != '.mp4':
                command.extend((f'-metadata:s:{index}', f'reel_name={reels[stream["index"]]}'))
                if extension == '.mkv':
                    predicted['tags'] = dict(predicted.get('tags', {}), reel_name=reels[stream['index']])
            if codec is None and stream['index'] not in hdr_staged and (found := in_stream_hdr(source, stream)):
                if extension == '.mkv' and not mkv_tool_path('mkvpropedit'):
                    report('MKVToolNix is not installed, so the HDR10 details found inside the video are not written '
                           'as the file\'s own. The video itself is unchanged.')
                    found = []
                elif stream_hdr is False:
                    # A join that found its clips state different details has already said so (#193, D-097).
                    found = []
                elif hdr_changes(sets := stream_hdr_sets(source, stream)) > 1:
                    report(f'The HDR10 details inside video track {stream["index"] + 1} change during the file '
                           f'({hdr_changes(sets)} different sets), so none is written as the file\'s own. The video '
                           'keeps its own.')
                    found = []
            if codec is None and stream['index'] not in hdr_staged and found:
                # The video states its HDR10 details inside, and the container does not: they are written there too.
                hdr_writes[index] = found
                predicted['side_data_list'] = [*predicted.get('side_data_list', []), *deepcopy(found)]
            if extension in QUICKTIME_EXTENSIONS and same_container(before, '.mkv'):
                # A track's creation date, which MKV could only hold as an ordinary tag, goes back to its place.
                tags = user_tags(predicted)
                kept = tags.get('source_creation_time')
                if kept and tags.get('creation_time', kept) == kept and library.mp4_time(kept) is not None:
                    track_dates[index] = library.mp4_time(kept)
                    del tags['source_creation_time']
                    predicted['tags'] = dict(tags, creation_time=kept)
            if extension in QUICKTIME_EXTENSIONS and stream.get('codec_name') in {'subrip', 'ass', 'ssa'}:
                predicted['codec_name'] = 'mov_text'
                command.extend((f'-c:{index}', 'mov_text'))
            if codec is None and extension in QUICKTIME_EXTENSIONS and same_container(before, '.mkv'):
                if stream.get('codec_name') == 'alac':
                    command.extend((f'-bsf:{index}', alac_final_packet_duration(source, stream)))
                elif stream.get('codec_name') in {'aac', 'ac3', 'eac3'}:
                    find = delayed_aac_start if stream['codec_name'] == 'aac' else delayed_dolby_start
                    if start_edit := find(source, stream):
                        audio_start_edits[index] = start_edit
            if codec == 'aac' and extension in QUICKTIME_EXTENSIONS and not carry:
                delay = Fraction(stream.get('start_time') or '0')
                if delay > 0:
                    audio_start_edits[index] = delay, None
            source_tags = user_tags(stream)
            title = source_tags.get('title')
            handler_name = source_tags.get('handler_name')
            if stream['codec_type'] == 'audio':
                predicted.setdefault('disposition', {})['default'] = int(index == default_index)
            if codec:
                target = targets[index]
                predicted['codec_name'] = codec
                predicted.pop('bits_per_raw_sample', None)
                predicted.pop('side_data_list', None)
                predicted['channel_layout'] = target['layout']
                predicted['channels'] = target['channels']
                predicted['sample_rate'] = str(target['rate'])
                if codec in {'alac', 'flac'}:
                    predicted['bits_per_raw_sample'] = str(target['depth'])
                if not replace:
                    predicted['disposition'].update(default=0, original=0)
                layout = audio_title_layout(predicted)
                if not replace:
                    title = handler_name = None
                # The sound being copied: for a replacement, the donor's.
                encoded_from = source_streams[alac_replacements.get(stream['index'], stream['index'])]
                if not title:
                    label = f'{codec.upper()} ({layout})' if layout else codec.upper()
                    title = handler_name or title_case_track_label(label)
                if keeps_auro_name(encoded_from, codec) and not AURO_NAME.search(title):
                    title = f'{title} · {AURO_LABEL}'
                if target.get('matrix'):
                    title = ('Dolby Digital' if codec == 'ac3' else 'AAC') + ' with Dolby Pro Logic II'
                elif target['channels'] < stream['channels']:
                    title += ' Downmix'
                if not replace and (plain := companion_title(encoded_from, codec, target,
                                                             title_languages.get(stream['index']))):
                    title = plain
                tags = predicted['tags'] = source_tags.copy()
                tags['title'] = title
                if not replace:
                    tags.pop('handler_name', None)
                    tags.pop('name', None)
                if index not in apple_inputs:
                    if codec == 'aac':
                        command.extend(aac_encoder_args(aac_encoder, str(index), fdk_vbr_mode()))
                    else:
                        command.extend((f'-c:{index}', codec))
                        if codec == 'ac3' and target.get('matrix'):
                            command.extend((f'-dsur_mode:{index}', 'on', f'-b:{index}', '448k'))
                        if codec == 'flac':
                            command.extend((f'-bits_per_raw_sample:{index}', str(target['depth'])))
                    command.extend((f'-ar:{index}', str(target['rate']), f'-sample_fmt:{index}', target['sample_format']))
                    if target['filter']:
                        command.extend((f'-filter:{index}', target['filter']))
            flags = '+'.join(k for k, v in predicted.get('disposition', {}).items() if v)
            command.extend((f'-disposition:{index}', flags or '0'))
            if extension in QUICKTIME_EXTENSIONS:
                if handler_name or title:
                    command.extend((f'-metadata:s:{index}', f'handler_name={handler_name or title}'))
                mp4_title = title if codec and not replace else (source_tags.get('name') or title)
                if mp4_title:
                    command.extend((f'-metadata:s:{index}', f'title={mp4_title}'))
            elif codec:
                command.extend((f'-metadata:s:{index}', f'title={title}'))
                if not replace:
                    command.extend((f'-metadata:s:{index}', 'handler_name='))
            if extension == '.mkv' and 'creation_time' in source_tags and 'source_creation_time' not in source_tags:
                # FFmpeg's Matroska muxer drops per-track creation_time; keep the original value as a tag.
                command.extend((f'-metadata:s:{index}', f'source_creation_time={source_tags["creation_time"]}'))
            renamed = video_titles.get(stream['index'])
            if stream['index'] in hdr_staged:
                # Converted video is always named after what it now carries, with format names only.
                variants = hdr_metadata.title_variants(hdr_staged[stream['index']]['result'])
                label = video_resolution_label(stream['width'], stream['height'])
                renamed = f'{label} ({" / ".join(variants)})' if variants else label
            if stream['codec_type'] in (auto_titles & {'audio', 'subtitle'}) and not (
                    stream['codec_type'] == 'audio' and replace and audio_language_and_role(stream)[1]):
                renamed = auto_track_title(stream, predicted, codec, title_languages.get(stream['index']))
                donor = source_streams.get(alac_replacements.get(stream['index']))
                if renamed and codec and donor and keeps_auro_name(donor, codec) and not AURO_NAME.search(renamed):
                    renamed = f'{renamed} · {AURO_LABEL}'
                if codec and not replace and (plain := companion_title(stream, codec, targets[index],
                                                                       title_languages.get(stream['index']))):
                    renamed = plain
                if codec and targets[index].get('matrix'):
                    language, _ = audio_language_and_role(stream)
                    label = language_display_name(title_languages.get(stream['index']) or language)
                    renamed = f'{title_case_track_label(label)} · {title}'
            if renamed:
                tags = predicted['tags'] = user_tags(predicted)
                tags['title'] = renamed
                command.extend((f'-metadata:s:{index}', f'title={renamed}'))
                if extension in QUICKTIME_EXTENSIONS:
                    tags['handler_name'] = renamed
                    if 'name' in tags:
                        tags['name'] = renamed
                    command.extend((f'-metadata:s:{index}', f'handler_name={renamed}'))
            expected['streams'].append(predicted)
        for position, (_, original) in enumerate(reviewed_inputs):
            index = len(expected['streams'])
            source_input = 1 + len(apple_inputs) + position
            language = user_tags(original).get('language', 'und')
            title = auto_track_title(original, original, None, title_languages.get(original['index']))
            disposition = {flag: value if flag in {'default', 'forced', 'hearing_impaired'} else 0
                           for flag, value in original['disposition'].items()}
            flags = '+'.join(k for k, v in disposition.items() if v)
            command.extend(('-map', f'{source_input}:s:0', f'-c:{index}', 'mov_text',
                            f'-metadata:s:{index}', f'language={language}',
                            f'-metadata:s:{index}', f'title={title}',
                            f'-metadata:s:{index}', f'handler_name={title}',
                            f'-disposition:{index}', flags or '0'))
            expected['streams'].append({'index': index, 'codec_name': 'mov_text',
                                        'codec_type': 'subtitle', 'disposition': disposition,
                                        'tags': {'language': language, 'title': title}})
        mkv_subtitle_inputs = []
        if mkv_subtitle_codec:
            for original in before['streams']:
                if original.get('codec_name') not in {'subrip', 'ass', 'ssa', 'mov_text'} - {mkv_subtitle_codec}:
                    continue
                index = len(expected['streams'])
                disposition = {flag: value if flag != 'default' else 0
                               for flag, value in original['disposition'].items()}
                flags = '+'.join(key for key, value in disposition.items() if value)
                tags = user_tags(original)
                format_name = {'subrip': 'SRT', 'ass': 'ASS'}[mkv_subtitle_codec]
                title = auto_track_title(original, original, None, title_languages.get(original['index']))
                tags['title'] = f'{title} · {format_name}'
                command.extend(('-map', f'0:{original["index"]}', f'-c:{index}', mkv_subtitle_codec,
                                f'-map_metadata:s:{index}', f'0:s:{original["index"]}',
                                f'-metadata:s:{index}', f'title={tags["title"]}',
                                f'-disposition:{index}', flags or '0'))
                expected['streams'].append({'index': index, 'codec_name': mkv_subtitle_codec,
                                            'codec_type': 'subtitle', 'disposition': disposition, 'tags': tags})
                mkv_subtitle_inputs.append((original, index))
        cropped_outputs, ass_outputs = [], []
        for position, (path, original) in enumerate(cropped_inputs + list(ass_inputs.values())):
            index = len(expected['streams'])
            source_input = 1 + len(apple_inputs) + len(reviewed_inputs) + position
            predicted, = probe(path)['streams']
            predicted['index'] = index
            disposition = dict(original['disposition'], default=0, forced=0)
            predicted['disposition'] = disposition
            flags = '+'.join(flag for flag, enabled in disposition.items() if enabled)
            tags = user_tags(original)
            title = auto_track_title(original, original, None, title_languages.get(original['index']))
            ass = position >= len(cropped_inputs)
            label = 'Positioned ASS' if ass else 'Crop-Adjusted PGS'
            tags['title'] = f'{title} · {label}'
            predicted['tags'] = tags
            command.extend(('-map', f'{source_input}:s:0', f'-map_metadata:s:{index}', f'0:s:{original["index"]}',
                            f'-metadata:s:{index}', f'title={tags["title"]}', f'-disposition:{index}', flags or '0'))
            expected['streams'].append(predicted)
            (ass_outputs if ass else cropped_outputs).append((path, index))
        if lyrics:
            lyric_index = len(expected['streams'])
            lyric_input = 1 + len(apple_inputs) + len(reviewed_inputs) + len(cropped_inputs) + len(ass_inputs)
            subtitle_codec = 'mov_text' if extension in QUICKTIME_EXTENSIONS else 'subrip'
            predicted, = probe(lyric_srt)['streams']
            title = f'{title_case_track_label(language_display_name(language))} · Lyrics'
            predicted.update(index=lyric_index, codec_name=subtitle_codec,
                             tags={'language': language, 'title': title})
            command.extend(('-map', f'{lyric_input}:s:0', f'-c:{lyric_index}', subtitle_codec,
                            f'-metadata:s:{lyric_index}', f'language={language}',
                            f'-metadata:s:{lyric_index}', f'title={title}', f'-disposition:{lyric_index}', '0'))
            if extension in QUICKTIME_EXTENSIONS:
                command.extend((f'-metadata:s:{lyric_index}', f'handler_name={title}'))
            expected['streams'].append(predicted)
        links = {}
        rewrite_fallbacks = False
        track_characteristics = {}
        track_metadata = {}
        if extension in QUICKTIME_EXTENSIONS:
            # A QuickTime source keeps its own name for the video. Anything else, including the MKV a join
            # passes through, gets the one Apple players can decode.
            if apple_hevc or 'mp4' not in before['format']['format_name'].split(','):
                for stream in expected['streams']:
                    if tag := apple_hevc_tag(stream):
                        command.extend((f'-tag:{stream["index"]}', tag))
                        stream['codec_tag_string'] = tag
            if extension == '.mov':
                for stream in expected['streams']:
                    if stream['codec_name'] == 'mov_text':
                        # Keep native QuickTime text as-is. New timed text uses tx3g
                        # so the positioning and style writer can verify it.
                        tag = 'text' if stream.get('codec_tag_string') == 'text' else 'tx3g'
                        command.extend((f'-tag:{stream["index"]}', tag))
            links, rewrite_fallbacks = plan_mp4_fallbacks(
                source, before, planned, expected['streams'], confirm_fallbacks, title_languages)
            if links:
                report(f'{extension[1:].upper()} fallback links by output track number: {[(owner + 1, target + 1) for owner, target in links.items()]}')
            authored = {}
            if 'mov' in before['format']['format_name'].split(','):
                for tag, ids in library.mp4_characteristic_ids(source, prefixes=(b'public.',)).items():
                    for track_id in ids:
                        authored.setdefault(track_id, set()).add(tag)
            for stream in expected['streams']:
                index = stream['index']
                original, encoded, replaced = planned[index] if index < len(planned) else (stream, None, False)
                track_id = int(original.get('id') or '0', 0)
                previous = authored.get(track_id, set())
                if encoded and not replaced:
                    previous = previous - {library.ORIGINAL_TRACK_TAG}
                values = quicktime_track_characteristics(stream, previous)
                if values:
                    track_characteristics[index] = values
                flags = stream['disposition']
                if library.AUDIO_DESCRIPTION_TAG in values:
                    flags.update(visual_impaired=1, descriptions=0)
                metadata = {key: value for key, value in user_tags(stream).items()
                            if key in library.TRACK_METADATA_KEYS}
                if metadata:
                    track_metadata[index] = metadata
            # Edit lists are written into an index at the end of the file, which is moved to the front afterwards.
            rewrite_index = (rewrite_fallbacks or track_characteristics or track_metadata or restore_stereo
                             or audio_start_edits or restore_dovi or covers or carry)
            # The index is moved to the front, with a reserve, by optimise_layout after the last edit (D-116).
            command.extend(('-movflags', '+use_metadata_tags'))
            if before.get('chapters') and same_container(before, '.mkv'):
                # Avoid FFmpeg's automatic timescale overflowing signed chapter
                # sample deltas when audio and video use different clocks.
                command.extend(('-movie_timescale', '48000'))
            if any(stream.get('codec_name') == 'truehd' for stream in before['streams']):
                command.extend(('-strict', 'experimental'))
            elif any(is_motion_video(stream) and (
                         stereo_video.stereo_data(stream) or stereo_video.stereo_mode(stream)
                         or any(item.get('side_data_type') == 'DOVI configuration record'
                                for item in stream.get('side_data_list', [])))
                     for stream in before['streams']):
                command.extend(('-strict', 'unofficial'))
        removal = HEVC_SETUP_AND_SEI_REMOVAL if remove_added_sei else HEVC_SETUP_REMOVAL
        if remove_added_setup:
            for stream in expected['streams']:
                if stream.get('codec_name') == 'hevc':
                    command.extend((f'-bsf:{stream["index"]}', removal))
                elif stream.get('codec_name') == 'h264':
                    command.extend((f'-bsf:{stream["index"]}', H264_SETUP_REMOVAL))
        cover_pictures = []
        if extension in QUICKTIME_EXTENSIONS:
            # FFmpeg writes a time code track again for each video track that carries a TIMECODE tag.
            for stream in list(expected['streams']):
                if stream['codec_type'] == 'video' and (code := timecode_of(stream)):
                    quiet = {name: 0 for name in stream.get('disposition', {})}
                    expected['streams'].append({'index': len(expected['streams']), 'codec_type': 'data',
                                                'codec_tag_string': 'tmcd', 'disposition': quiet,
                                                'tags': {'timecode': code, **(
                                                    {'reel_name': stream['tags']['reel_name']}
                                                    if extension == '.mov' and 'reel_name' in stream.get('tags', {})
                                                    else {})}})
        for number, stream in enumerate(covers):
            # They come last in the output, after every mapped track.
            index = len(expected['streams'])
            picture = cover_bytes(source, stream)
            tags = user_tags(stream)
            if stream['index'] in cover_changes:
                change = cover_changes[stream['index']]
                picture = change['data']
                stream = dict(stream, codec_type='video', codec_name='mjpeg', width=change['width'], height=change['height'],
                              disposition=dict(stream.get('disposition', {}), attached_pic=1))
                tags = {key: value for key, value in tags.items() if key.lower() not in ('filename', 'mimetype')}
            if extension == '.mkv':
                mimetype, suffix = PICTURE_TYPES.get(stream.get('codec_name'), ('application/octet-stream', ''))
                tags.setdefault('filename', f'cover{f"-{number + 1}" if number else ""}{suffix}')
                tags.setdefault('mimetype', mimetype)
                attached = Path(stage) / f'cover-{number}'
                attached.write_bytes(picture)
                command.extend(('-attach', str(attached)))
                for key, value in tags.items():
                    command.extend((f'-metadata:s:{index}', f'{key}={value}'))
            cover_pictures.append((picture, tags))
            expected['streams'].append(dict(deepcopy(stream), index=index, tags=tags))
        def mux(command):
            if not update_progress:
                run(*command, '-f', muxer, '-n', str(partial))
                return
            duration = float(before['format'].get('duration') or 0)
            if report_statistics:
                report_statistics('Copying and encoding tracks')
            with tempfile.TemporaryFile(mode='w+t') as errors:
                with subprocess.Popen((*command, '-progress', 'pipe:1', '-nostats', '-f', muxer, '-n', str(partial)),
                                      stdout=subprocess.PIPE, stderr=errors, text=True) as process:
                    read_mux_progress(process.stdout, duration, hdr_share, update_progress, report_statistics)
                    if status := process.wait():
                        errors.seek(0)
                        raise command_failure(command[0], status, errors.read())
            if report_statistics:
                report_statistics('Verifying tracks and preparing output')
            update_progress(0.75)

        mux(command)
        if carry:
            report('Copying the source\'s edit lists…')
            copied = {index: stream['index'] for index, (stream, _, _) in enumerate(planned)}
            try:
                carry_hidden_pictures(source, partial, copied)
                carried = track_ids_of(partial, copied)
            except NotCarried:
                if any(track['stretches'] > 1 or track['speed_change'] for track in hiding):
                    raise
                # FFmpeg's own copy is right for a file that plays one stretch, and is checked like any other.
                LOG.warning('The edit lists could not be carried.', exc_info=True)
                report('The edit lists could not be copied as they are. Copying with FFmpeg\'s own, which keeps the '
                       'same pictures hidden.')
                carry = False
                partial.unlink()
                at = command.index('-ignore_editlist')
                mux(command[:at] + command[at + 2:])
        if extension in QUICKTIME_EXTENSIONS and not carry:
            restore_end_trims(source, partial, planned, report)
        renamed = {before['chapters'][index].get('id', 0) & (2 ** 64 - 1): title
                   for index, title in chapter_titles.items()}
        matroska_copy = extension == '.mkv' and same_container(before, '.mkv')
        if matroska_copy:
            origins = {index: original for original, index in mkv_subtitle_inputs}
            origins.update({index: original for (_, index), (_, original)
                            in zip(cropped_outputs + ass_outputs, cropped_inputs + list(ass_inputs.values()))})
            matroska_plan, left_out = matroska_track_plan(
                before, planned, expected['streams'], origins,
                changed=set(hdr_staged) | {stream['index'] for stream, _, _ in planned
                                           if remove_added_setup and stream.get('codec_name') in {'hevc', 'h264'}},
                excluded=excluded, colour_written=set(hdr_writes))

            def keep_matroska(output):
                keep_matroska_details(source, output, matroska_plan, before, stage, report, renamed)

            keep_matroska(partial)
        first_chapter_moved = None
        if extension in QUICKTIME_EXTENSIONS and expected.get('chapters'):
            # MP4 and MOV chapters begin at zero. A first chapter starting later is moved there (#127), and a move
            # of more than a tenth of a second is said in the Run Log.
            first = expected['chapters'][0]
            if Fraction(first['start_time']) > 0:
                if Fraction(first['start_time']) > Fraction(1, 10):
                    first_chapter_moved = (user_tags(first).get('title', ''), Fraction(first['start_time']))
                first.update(start_time='0.000000', start=0)
        chapter_gaps = (close_chapter_gaps(expected.get('chapters', []))
                        if extension in QUICKTIME_EXTENSIONS else [])
        videos = [stream for stream in expected['streams'] if is_motion_video(stream)]
        # The MP4 muxer enables the first video track when none is marked default. A disabled
        # video track would not play, so that change is expected.
        if extension in QUICKTIME_EXTENSIONS and videos and not any(s['disposition']['default'] for s in videos):
            videos[0]['disposition']['default'] = 1
        subtitles = [stream for stream in expected['streams'] if stream['codec_type'] == 'subtitle']
        # The MP4 muxer enables the first subtitle when none is explicitly enabled.
        if extension in QUICKTIME_EXTENSIONS and subtitles and not any(s['disposition']['default'] for s in subtitles):
            subtitles[0]['disposition']['default'] = 1
        if track_dates:
            staged = probe(partial)['streams']
            library.write_mp4_track_dates(partial, {int(staged[index]['id'], 0): when
                                                    for index, when in track_dates.items()})
        if restore_stereo:
            staged = probe(partial)['streams']
            ids = {int(original['id'], 0): int(staged[index]['id'], 0)
                   for index, (original, _, _) in enumerate(planned)
                   if is_motion_video(original) and original.get('id')}
            stereo_video.restore_mp4_video_signals(partial, native_stereo, ids)
        if audio_start_edits:
            staged = probe(partial)
            edits = {}
            for index, (delay, priming) in audio_start_edits.items():
                written = Fraction(staged['streams'][index].get('start_time') or '0')
                # A lead-in that was already skipped needs no repair.
                if written == 0 or priming is not None and abs(written - delay) > Fraction(2, 1000):
                    edits[int(staged['streams'][index]['id'], 0)] = delay, priming
            if edits:
                report('Preserving positive audio start offsets and encoder lead-in…')
                library.write_delayed_aac_edits(partial, edits)
        if extension in QUICKTIME_EXTENSIONS and not audio_start_edits:
            repair_aac_start_skips(source, partial, planned, report)
        # An MP4 or MOV that holds several picture descriptions is refused for MP4 and MOV output at the start (R19-A S3),
        # so only an MKV save gets here with one; it is said plainly (#215 point 2).
        said = None
        if same_container(before, '.mp4') or same_container(before, '.mov'):
            said = several_descriptions_note(source)
            if said:
                report(said)
        several = bool(said) if same_container(before, '.mp4') or same_container(before, '.mov') else False
        shapes_kept = {}
        # A join across picture shapes gives each section its description itself (keep_section_shapes).
        if extension in QUICKTIME_EXTENSIONS and not SHAPE_JOIN and not several:
            shapes_kept = keep_picture_shapes(source, partial, extension, [item[0] for item in planned], before, None,
                                              report, stage)
        if hdr_writes:
            staged = probe(partial)['streams']
            if extension == '.mkv':
                videos = [stream for stream in staged if stream['codec_type'] == 'video' and not is_attached(stream)]
                write_mkv_hdr(partial, {videos.index(staged[index]) + 1: items for index, items in hdr_writes.items()},
                              report)
            else:
                hdr_metadata.set_mp4_hdr_boxes(partial, {int(staged[index]['id'], 0): items
                                                         for index, items in hdr_writes.items()})
                report(f'Wrote the HDR10 details found inside {len(hdr_writes)} video track(s) as the file\'s own.')
        if restore_dovi:
            staged = probe(partial)['streams']
            records = {int(staged[position]['id'], 0): dovi_records[original['index']]
                       for position, (original, _, _) in enumerate(planned) if original['index'] in dovi_records}
            hdr_metadata.set_mp4_dovi_boxes(partial, records)
        if extension in QUICKTIME_EXTENSIONS and cover_pictures:
            report(f'Writing {len(cover_pictures)} cover picture(s)…')
            library.write_mp4_covers(partial, *map(list, zip(*cover_pictures)))
        if extension in QUICKTIME_EXTENSIONS and rewrite_index:
            report(f'Writing {len(links)} {extension[1:].upper()} fallback links and track characteristics…')
            finish_mp4_fallbacks(partial, links, track_characteristics,
                                 (lambda value: update_progress(0.75 + 0.05 * value)) if update_progress else None,
                                 track_metadata=track_metadata, commentary=[
                                     stream['index'] for stream in expected['streams']
                                     if extension == '.mov' and stream['disposition'].get('comment')],
                                 languages={stream['index']: user_tags(stream).get('language', 'und')
                                            for stream in expected['streams']
                                            if extension == '.mov' and stream['codec_type'] != 'video'})
        # FFmpeg keeps only the three-letter language of a track, so a regional one (en-GB) is put back (F15, #89).
        regional = {index: code for index, code in
                    (title_languages or source_title_languages(source, before)).items() if '-' in code}
        if regional and not (extension == '.mkv' and same_container(before, '.mkv')):
            put_back_regional_languages(partial, extension, planned, regional, report)
        colors = {len(planned) + i: ranges for i, (srt, _) in enumerate(reviewed_inputs)
                  if (ranges := reviewed_text_colors(subtitle_cues(srt, 0)))}
        converted_subrip = {index: prepared_text[stream['index']][1]
                            for index, (stream, _, _) in enumerate(planned)
                            if stream['index'] in prepared_text}
        top_positions = {}
        if extension in QUICKTIME_EXTENSIONS:
            for index, (stream, _, _) in enumerate(planned):
                if stream.get('codec_name') == 'subrip' and expected['streams'][index].get('codec_name') == 'mov_text':
                    cues = converted_subrip[index]
                    if ranges := reviewed_text_colors(cues):
                        colors[index] = ranges
                    if positions := top_subtitle_timings(cues):
                        top_positions[index] = positions
        if subtitle_positions or colors or top_positions:
            report('Writing and verifying positioned timed text…')
            positioned = {len(planned) + i: subtitle_positions[stream['index']]
                          for i, (_, stream) in enumerate(reviewed_inputs)
                          if stream['index'] in subtitle_positions}
            width, height = position_reviewed_subtitles(partial, positioned, subtitle_crop, colors, top_positions)
            for index in positioned.keys() | top_positions.keys():
                expected['streams'][index].update(width=width, height=height)
        # Put the recording's own details and times back before checking, since the muxer rewrites them.
        if recording_details.applies(source):
            try:
                recording_details.restore(source, partial)
            except (KeyError, IndexError, struct.error, ValueError, OSError, subprocess.CalledProcessError):
                LOG.warning('Recording details could not be put back before verification.', exc_info=True)
        report('Checking track offsets, chapters and compressed packets…')
        after = probe(partial)
        verify_container(after, extension)
        if iamf_groups(before) != iamf_groups(after):
            raise RuntimeError('The IAMF audio groups did not survive the remux.')
        alac_indices = {index for index, (_, codec, _) in enumerate(planned) if codec == 'alac'}
        output_chapters = chapter_index_streams(partial, after)
        actual = dict(after, streams=[stream for stream in after['streams'] if stream['index'] not in output_chapters])
        if extension == '.mkv':
            actual['streams'] = match_attachments(expected['streams'], actual['streams'])
        LOG.info('Staged tracks (index, type, codec): %s. Chapter index tracks: %s.',
                 [(s['index'], s['codec_type'], s.get('codec_name')) for s in after['streams']], sorted(output_chapters))
        # A cover picture converted for this output is not the source's picture, so it takes the written track's own properties
        # here, and is checked by its bytes and its codec below instead (D-131).
        if cover_changes and len(actual['streams']) >= len(covers):
            for number, stream in enumerate(covers):
                position = len(actual['streams']) - len(covers) + number
                if stream['index'] in cover_changes and position < len(expected['streams']):
                    if actual['streams'][position].get('codec_name') != 'mjpeg':
                        raise RuntimeError(f'The converted cover picture of track {stream["index"] + 1} was not written as JPEG.')
                    keep = {key: expected['streams'][position][key] for key in ('index', 'tags', 'disposition')
                            if key in expected['streams'][position]}
                    expected['streams'][position] = dict(actual['streams'][position], **keep)
        if len(expected['streams']) == len(actual['streams']):
            verify_video_signals(source, partial, before, actual, planned, expected, shape_tracks=set(shapes_kept))
        tracks = verify_metadata(expected, actual, verify_fallbacks_separately=rewrite_fallbacks,
                                 quantize_both=bool(hdr_writes), shape_tracks=set(shapes_kept))
        # The inventory check (E.1 step 1): what else the new file no longer holds, named, never passed. Converted
        # tracks are left out. So are the SEI messages and parameter sets of video that this export rewrites itself
        # (an HDR conversion, or setup data added for a join and removed again). A join places its sound afterwards
        # (sound_placed_later) and may be cut, so a join's sound is compared by the join's own sound checks (check_join_sound).
        copied = [(original, written) for (original, codec, _), written in zip(planned, tracks)
                  if codec is None and original['codec_type'] in ({'video'} if sound_placed_later or apple_hevc else {'video', 'audio'})]
        rewritten = {original['index'] for original, _ in copied} if remove_added_setup else set(hdr_conversions)
        agree_to_losses(inventory_check(source, partial, copied, before, actual, skip_units=rewritten), report,
                        INVENTORY_ADVICE, inventory=True)
        if first_chapter_moved:
            name, late = first_chapter_moved
            report(f'{extension[1:].upper()} chapters begin at the start of the file, so the first chapter “{name}” '
                   f'now starts at 0 instead of {float(late):.3f} s. Its name and end are kept. Choose MKV to keep its start.')
        if chapter_gaps:
            report(f'{extension[1:].upper()} cannot hold a gap between chapters, so {len(chapter_gaps)} chapter(s) '
                   'now end where the next one starts: '
                   + '; '.join(f'chapter {number} “{name}” (a gap of {float(gap):.3f} s closed)'
                               for number, name, gap in chapter_gaps)
                   + '. Chapter names and starts are kept. Choose MKV to keep the gaps.')
        source_hash, output_hash = packet_hashes(source), packet_hashes(partial)
        reviewed_indices = [written['index'] for written in tracks[len(planned):len(planned) + len(reviewed_inputs)]]
        converted_indices = [tracks[index]['index'] for index in converted_subrip]
        written_text = read_subtitle_tracks(partial, converted_indices + reviewed_indices, Path(stage))
        text_packets = None
        for index, ((original, codec, _), written) in enumerate(zip(planned, tracks)):
            if original.get('codec_name') in {'subrip', 'ass', 'ssa'} and written.get('codec_name') == 'mov_text':
                source_cues = converted_subrip.get(index)
                if source_cues is None:
                    source_cues = subtitle_cues(source, original['index'])
                written_cues = written_text[written['index']]
                if index in top_positions:
                    # FFmpeg's SRT decoder does not expose the tx3g boxes. Those
                    # were read back and verified separately against the cue times.
                    source_cues = TOP_SUBTITLE_CUE.sub(r'\1', source_cues)
                    written_cues = TOP_SUBTITLE_CUE.sub(r'\1', written_cues)
                if not subtitle_cues_match(source_cues, written_cues):
                    raise RuntimeError(f'Track {original["index"] + 1} changed subtitle text or cue timing.')
                continue
            if (extension in QUICKTIME_EXTENSIONS and not codec and not sound_placed_later
                    and str(original.get('codec_name', '')).startswith('pcm_')):
                require_continuous_pcm(source, original)
            if is_motion_video(original):
                verify_video_offset(source, original, partial, written)
            elif not (sound_placed_later and original['codec_type'] == 'audio'):
                # A join into MP4 or MOV places each sound track from the sources' own facts afterwards, and
                # checks that place there.
                verify_track_offset(original, written)
            if codec and targets[index].get('matrix'):
                frame_samples = 1536 if codec == 'ac3' else 1024
                duration_error = abs(verify_contiguous_audio(source, original) -
                                     verify_contiguous_audio(partial, written))
                if duration_error > Fraction(frame_samples, int(written['sample_rate'])):
                    raise ValueError('The stereo matrix changed the audio end time by more than one codec frame.')
            if codec == 'aac':
                if written.get('profile') != 'LC' or not output_hash.get(written['index']):
                    raise ValueError('AAC-LC encoding could not be verified.')
            elif codec == 'ac3' and targets[index].get('matrix'):
                if scan_stereo_bitstream(partial, written) != 'matrix':
                    raise ValueError('The AC-3 stereo matrix flag could not be verified.')
            elif codec in {'alac', 'flac'}:
                report(f'Comparing decoded PCM for the {codec.upper()} companion to track {original["index"] + 1}…')
                target = targets[index]
                pcm_codec = (f'pcm_s{target["depth"]}le' if target['depth_reduced'] and not target['apple_encoder']
                             else 'pcm_s32le')
                donor_index = alac_replacements.get(original['index'], original['index'])
                if (not output_hash.get(written['index']) or
                        decoded_pcm_hash(source, donor_index, pcm_codec, target['filter']) !=
                        decoded_pcm_hash(partial, written['index'], pcm_codec,
                                         decoder='alac_at' if index in apple_inputs else None)):
                    raise ValueError(f'{codec.upper()} PCM differs from source track {original["index"] + 1}.')
                how = ' through the same relabelling' if target['layout'] != original.get('channel_layout') \
                    and target['channels'] == original.get('channels') else (
                    ' through the same mix' if target['filter'] else '')
                shown = '7.1 wide' if target['layout'] == '7.1(wide)' else target['layout']
                report(f'Track {original["index"] + 1} → {codec.upper()} companion, {shown}, '
                       f'{target["rate"] / 1000:g} kHz, {target["depth"]}-bit. Encoder: '
                       f'{companion_encoder(codec, target)}. Decoded samples match the source{how}.')
            elif remove_added_setup and original.get('codec_name') == 'h264':
                # The same for H.264: both sides go through the filter, and the output holds none of the units.
                if (packet_framehashes(source, original['index'], H264_SETUP_REMOVAL)
                        != packet_framehashes(partial, written['index'], H264_SETUP_REMOVAL)):
                    raise RuntimeError(f'Track {original["index"] + 1} packet payload changed.')
                coverage = h264_setup_coverage(partial, written['index'])
                if coverage['sps'] or coverage['pps']:
                    raise RuntimeError(f'Track {original["index"] + 1} still carries the setup data added for '
                                       'joining.')
            elif remove_added_setup and original.get('codec_name') == 'hevc':
                # The filter also reframes packets, so both sides go through it. The count below then shows
                # that the output itself carries none of the removed units.
                if (packet_framehashes(source, original['index'], removal)
                        != packet_framehashes(partial, written['index'], removal)):
                    raise RuntimeError(f'Track {original["index"] + 1} packet payload changed.')
                coverage = setup_coverage(partial, written['index'])
                if coverage['vps'] or coverage['sps'] or coverage['pps']:
                    raise RuntimeError(f'Track {original["index"] + 1} still carries the setup data added for '
                                       'joining.')
                if remove_added_sei and sei_packet_count(partial, written['index']):
                    raise RuntimeError(f'Track {original["index"] + 1} still carries the messages copied from the '
                                       'setup data for joining.')
            elif original['index'] in hdr_staged:
                if hdr_staged[original['index']]['digest'] != output_hash.get(written['index']):
                    raise RuntimeError(f'Video track {original["index"] + 1} changed after verified HDR staging.')
            elif source_hash.get(original['index']) != output_hash.get(written['index']):
                # MP4 and MOV regroup PCM into different packets. The sample bytes must still match.
                if (str(original.get('codec_name', '')).startswith('pcm_')
                        and copied_stream_hash(source, original['index']) == copied_stream_hash(partial, written['index'])):
                    continue
                if original.get('codec_name') != 'mov_text' or written.get('codec_name') != 'mov_text':
                    raise RuntimeError(f'Track {original["index"] + 1} packet payload changed.')
                if text_packets is None:
                    text_packets = pgs_packet_info(source), pgs_packet_info(partial)
                old = text_packets[0].get(original['index'], [])
                new = text_packets[1].get(written['index'], [])
                if not old or not new or timed_text_samples(old) != timed_text_samples(new):
                    raise RuntimeError(f'Track {original["index"] + 1} changed its timed text samples or timing.')
                report(f'Verified track {original["index"] + 1} after the muxer rebuilt empty timed-text samples.')
            elif original['codec_type'] == 'audio' and (is_spatial_audio(original) or original['index'] in iamf_tracks):
                if any(original.get(field) != written.get(field) for field in ('profile', 'extradata_hash')):
                    raise RuntimeError(f'Track {original["index"] + 1} changed its spatial codec configuration.')
        for stream, written in zip(covers, tracks[len(tracks) - len(covers):]):
            if stream['index'] in cover_changes:
                if picture_bytes(partial, written['index']) != cover_changes[stream['index']]['data']:
                    raise RuntimeError(f'The converted cover picture of track {stream["index"] + 1} was not written as made.')
                continue
            if not source_hash.get(stream['index']) or source_hash[stream['index']] != output_hash.get(written['index']):
                raise RuntimeError(f'Cover picture on track {stream["index"] + 1} changed.')
        if not source_hash:
            raise RuntimeError('No input packets could be verified.')
        for (original, _, _), written in zip(planned, tracks):
            staged_video = hdr_staged.get(original['index'])
            if not staged_video:
                continue
            number = original['index'] + 1
            if not same_presentation_times(staged_video['source_times'], packet_times(partial, written['index'])):
                raise RuntimeError(f'Video track {number} changed video timing.')
            found = hdr_metadata.analyze_stream(
                written, sample_video_frames(partial, written['index'], hdr_metadata.HDR_SAMPLE_FRAMES), True)
            expected_result = staged_video['result']
            expected_dv, found_dv = expected_result['dolby_vision'], found['dolby_vision']
            if (set(found['formats']) != set(expected_result['formats'])
                    or (expected_dv is None) != (found_dv is None)
                    or (expected_dv and found_dv and expected_dv.get('profile') is not None
                        and (expected_dv['profile'], expected_dv['compatibility'])
                        != (found_dv['profile'], found_dv['compatibility']))):
                raise RuntimeError(f'HDR signalling of video track {number} could not be verified: '
                                   f'expected {expected_result["formats"]}, found {found["formats"]}.')
            report(f'Verified video track {number}: {found["summary"]}.')
        for (path, _), written in zip(reviewed_inputs, tracks[len(planned):]):
            cues = subtitle_cues(path, 0)
            if not cues or not subtitle_cues_match(cues, written_text[written['index']]):
                raise RuntimeError(f'{Path(path).name} changed subtitle text or cue timing.')
        for original, index in mkv_subtitle_inputs:
            cues = subtitle_cues(source, original['index'])
            if not cues or cues != subtitle_cues(partial, tracks[index]['index']):
                raise RuntimeError(f'Track {original["index"] + 1} changed text or timing in its subtitle companion.')
        if lyrics and subtitle_cues(lyric_srt, 0) != subtitle_cues(partial, tracks[lyric_index]['index']):
            raise RuntimeError('Lyric text, timing or emphasis changed during muxing.')
        if ass_outputs:
            muxed_subtitle_packets = pgs_packet_info(partial)
        for path, index in ass_outputs:
            written = tracks[index]
            original, = probe(path)['streams']
            source_packets = pgs_packet_info(path).get(original['index'], [])
            output_packets = muxed_subtitle_packets.get(written['index'], [])
            # Reduce media packets to the fields needed for the preservation comparison.
            def payload(packets):
                return [tuple(packet.get(key) for key in ('pts_time', 'duration_time', 'data_hash'))
                        for packet in packets]
            if (not source_packets or payload(source_packets) != payload(output_packets)
                    or original.get('extradata_hash') != written.get('extradata_hash')):
                raise RuntimeError(f'{path.name} changed timing, placement or style during MKV muxing.')
        if cropped_outputs:
            written_folder = Path(stage) / 'verified-pgs'
            written_folder.mkdir()
            entries = extract_pgs_sidecars(partial, after, [tracks[index] for _, index in cropped_outputs],
                                           written_folder)
            for (path, _), entry in zip(cropped_outputs, entries):
                if not filecmp.cmp(path, written_folder / entry['file'], shallow=False):
                    raise RuntimeError('Crop-adjusted PGS packets or timestamps changed during muxing.')
        subtitle_origins = None
        if subtitle_order and extension in QUICKTIME_EXTENSIONS:
            subtitle_origins = {
                int(written['id'], 0): original
                for original, written in zip(
                    [track for track, _, _ in planned] + [track for _, track in reviewed_inputs], tracks)
                if written['codec_type'] == 'subtitle'
            }
        if preserved_captions:
            report('Preserving the existing closed-caption tracks and their video references…')
            restored = restore_caption_tracks(source, partial, planned, tracks, preserved_captions, source_hash,
                                              title_languages if 'subtitle' in auto_titles else None)
            if subtitle_origins is not None:
                subtitle_origins.update(restored)
        if cea_companions and extension == '.mkv':
            if matroska_copy:
                # The captions are added inside the video, so that track no longer matches the source's data.
                for plan, stream in zip(matroska_plan, [s for s in expected['streams'] if not is_attached(s)]):
                    if is_motion_video(stream) and plan.kind == 'copy':
                        plan.kind = 'converted'
            embed_mkv_captions(partial, tracks, Path(stage), cea_formats, report,
                               keep_matroska if matroska_copy else None)
        elif cea_companions:
            report('Encoding ' + ' and '.join(f'CEA-{kind}' for kind in cea_formats) + ' from timed text…')
            inputs, languages, caption_sources = [], {}, {}
            for stream in tracks:
                if stream.get('codec_name') != 'mov_text' or (lyrics and stream['index'] == lyric_index):
                    continue
                index = stream['index']
                cues = written_text[index] if index in written_text else subtitle_cues(partial, index)
                if cues.strip():
                    srt = Path(stage) / f'caption-{index}.srt'
                    srt.write_text(cues, encoding='utf-8')
                    inputs.append(srt)
                    languages[str(srt)] = user_tags(stream).get('language', 'und')
                    caption_sources[str(srt)] = stream
                    if index < len(planned):
                        caption_sources[str(srt)] = planned[index][0]
                    elif index - len(planned) < len(reviewed_inputs):
                        caption_sources[str(srt)] = reviewed_inputs[index - len(planned)][1]
            if inputs:
                captioned = Path(stage) / f'with-captions{extension}'
                attach_caption_files(partial, captioned, inputs, languages, caption_sources, cea_formats,
                                     subtitle_origins=subtitle_origins)
                finish_caption_faststart(captioned, partial)
            else:
                report('Skipping CEA generation because no timed-text tracks could be embedded.')
        if subtitle_origins is not None:
            order_quicktime_subtitles(partial, original_language, title_languages, subtitle_origins, report)
        keep_recording_details(source, partial, report)
        if matroska_copy:
            verify_matroska_details(source, partial, matroska_plan, left_out, report, renamed)
        # Last of all the edits to the file: the index goes to the front, with a reserve (D-116).
        optimise_layout(partial, report, (lambda value: update_progress(0.95 + 0.04 * value)) if update_progress else None)
        if pgs_tracks or text_sidecars:
            sidecars = Path(stage) / 'subtitles'
            sidecars.mkdir()
            manifest = []
            if pgs_tracks:
                report('Extracting and verifying original bitmap subtitle sidecars…')
                manifest = extract_pgs_sidecars(source, before, pgs_tracks, sidecars)
            if bitmap_crop:
                video = next((track for track in tracks if is_motion_video(track)), None)
                for entry in manifest:
                    if entry['codec'] != 'hdmv_pgs_subtitle':
                        continue
                    prepare_cropped_pgs(sidecars, entry, bitmap_crop, video, report)
            for entry in manifest:
                source_index = entry['source_stream_index']
                if source_index in subtitle_positions and not bitmap_ocr_results:
                    positioned_ttml_from_review(entry, sidecars, reviewed_subtitles[source_index],
                                                subtitle_positions[source_index], subtitle_crop)
                if source_index in placement_review_sidecars:
                    if source_index in reviewed_subtitles:
                        entry['embedded_placement'] = 'standard'
                    if not bitmap_ocr_results:
                        for key, inputs, suffix in (
                            ('reviewed_srt', original_reviewed_subtitles, '.reviewed.srt'),
                            ('position_review', original_subtitle_positions, '.reviewed.json'),
                        ):
                            output = (sidecars / entry['file']).with_suffix(suffix)
                            shutil.copyfile(inputs[source_index], output)
                            entry[key] = output.name
            if pgs_ocr:
                report('Generating PGS OCR drafts for review…')
                draft_pgs_subtitles(sidecars, manifest, Path(stage))
            if bitmap_ocr_results:
                ocr_folder, entries = bitmap_ocr_results
                for entry in manifest:
                    result = entries.get(entry['source_stream_index'], {})
                    for key in ('ocr_review', 'ocr_draft', 'positioned_draft'):
                        if result.get(key):
                            name = result[key]
                            (sidecars / name).write_bytes((ocr_folder / name).read_bytes())
                            entry[key] = name
                    for key in ('ocr_unresolved', 'positioned_cues'):
                        if key in result:
                            entry[key] = result[key]
            for path, entry in text_sidecars:
                path.rename(sidecars / path.name)
                manifest.append(entry)
            (sidecars / 'manifest.json').write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if edited_chapters is not None:
            # Remuxing, Chapters…: the output carries the edited chapters in place of the source's (plan section 6.4).
            written = chapter_save.apply_to_output(partial, edited_chapters, chapter_tools(), report)
            report(f'Wrote {written} edited chapters into the new file and checked them.')
        elif extension in QUICKTIME_EXTENSIONS and source.suffix.lower() in CHAPTER_PICTURE_SOURCES:
            carry_chapter_pictures(source, partial, report)
        elif source.suffix.lower() in CHAPTER_PICTURE_SOURCES and (kept := chapter_picture_losses(source)):
            report(f'{len(kept)} chapter picture(s) of the source are not kept in {extension.upper().lstrip(".")} files.')
        if extension in QUICKTIME_EXTENSIONS:
            # Read last, from the finished index, whatever the source: FFmpeg's reading of both files can agree
            # while players see something else (#151).
            check_hidden_output(pictures, partial, [stream['index'] for stream, _, _ in planned
                                                    if is_motion_video(stream)],
                                f'To keep the pictures of {source.name} exactly, remux it without adding or '
                                'converting any track. ' if hiding and not carry and changes else '')
            if carry:
                verify_hidden_pictures(source, partial, carried)
        if pgs_tracks or text_sidecars:
            with job_control.unstoppable():
                publish_pgs_export(partial, destination, sidecars)
        elif replace_revision is None:
            with job_control.unstoppable():
                library.publish_file(partial, destination)
        else:
            partial.chmod(stat.S_IMODE(source.stat().st_mode))
            with job_control.unstoppable():
                replace_verified_source(partial, source, replace_revision)
    added_aac = sum(codec == 'aac' for _, codec, _ in planned)
    added_flac = sum(codec == 'flac' for _, codec, _ in planned)
    default_summary = f'\nDefault audio track: {default_index + 1}.' if default_index is not None else ''
    fallback_summary = f'\n{extension[1:].upper()} fallback links verified: {len(links)}.' if links else ''
    subtitle_summary = f'\nVerified bitmap subtitle sidecars: {len(pgs_tracks)}.' if pgs_tracks else ''
    if text_sidecars:
        subtitle_summary += f'\nOriginal text tracks kept as verified Matroska subtitle sidecars: {len(text_sidecars)}.'
    if cropped_outputs:
        subtitle_summary += f'\nVerified crop-adjusted PGS tracks: {len(cropped_outputs)}.'
    if ass_outputs:
        subtitle_summary += f'\nVerified positioned ASS companions: {len(ass_outputs)}.'
    caption_count = len(preserved_captions) + (len(cea_formats) * len(inputs) if cea_companions and extension in QUICKTIME_EXTENSIONS else 0)
    flac_summary = f'\nVerified FLAC companions: {added_flac}.' if added_flac else ''
    if caption_count:
        subtitle_summary += f'\nVerified CEA caption tracks: {caption_count}.'
    return (f'Saved and verified {len(tracks) + caption_count} tracks, including {added_aac} new AAC tracks '
            f'and {len(alac_indices)} new ALAC tracks.{default_summary}{fallback_summary}'
            f'{flac_summary}{subtitle_summary}\n{destination}')


# Decode one subtitle stream to SRT for text and timing comparison.
def subtitle_cues(path, index):
    # Decode both codecs to the same representation, retaining the source timeline.
    return run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-copyts',
               '-i', str(path), '-map', f'0:{index}', '-c:s', 'srt', '-f', 'srt', '-')


# Read several subtitle tracks without changing their original order.
def read_subtitle_tracks(path, indices, stage):
    if not indices:
        return {}
    with tempfile.TemporaryDirectory(dir=stage) as folder:
        outputs = {index: Path(folder) / f'{index}.srt' for index in indices}
        command = [tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-copyts', '-i', str(path)]
        for index, output in outputs.items():
            command.extend(('-map', f'0:{index}', '-c:s', 'srt', str(output)))
        run(*command)
        return {index: output.read_text(encoding='utf-8') for index, output in outputs.items()}


def serialize_subrip_overlaps(cues):
    """Write one cue for each interval where the same source text is visible."""
    events = {}
    for order, block in enumerate(cues.strip('\n').split('\n\n')):
        _, timing, text = block.split('\n', 2)
        start, end = map(subtitle_millis, timing.split(' --> '))
        if start >= end:
            raise ValueError('A subtitle cue has a nonpositive duration.')
        events.setdefault(start, ([], []))[0].append((order, text))
        events.setdefault(end, ([], []))[1].append(order)
    active, intervals = {}, []
    has_overlap = False
    prior = None
    for time, (starting, ending) in sorted(events.items()):
        if active:
            texts = [active[order] for order in sorted(active)]
            has_overlap |= len(texts) > 1
            if len(texts) > 1 and any(r'{\an' in text for text in texts):
                raise ValueError('Overlapping cues include explicit subtitle placement.')
            intervals.append((prior, time, '\n'.join(texts)))
        for order in ending:
            del active[order]
        active.update(starting)
        prior = time
    if not has_overlap:
        return cues

    # Normalize timestamp values for this pass so arithmetic uses consistent units.
    def timestamp(value):
        seconds, millis = divmod(value, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'

    return '\n\n'.join(f'{index}\n{timestamp(start)} --> {timestamp(end)}\n{text}'
                       for index, (start, end, text) in enumerate(intervals, 1)) + '\n\n'


# The messages of a recording that goes through a temporary MKV count the copy's tracks. Where a data track the copy
# left out had come before another track, those numbers differ from the recording's, so the log says how they map (#195).
def staged_numbering_note(original, staged):
    kept = [stream for stream in original['streams']
            if stream['codec_type'] in {'video', 'audio', 'subtitle'} and not is_attached(stream)]
    written = [stream for stream in staged['streams'] if not is_attached(stream)]
    if len(kept) != len(written) or any(a.get('codec_type') != b.get('codec_type') for a, b in zip(kept, written)):
        return None
    moved = [(a['index'] + 1, b['index'] + 1) for a, b in zip(kept, written) if a['index'] != b['index']]
    if not moved:
        return None
    return ('Track numbers in the messages that follow count the temporary copy: ' + ', '.join(
        f'its track {copy} is track {old} of the recording' for old, copy in moved) + '.')


# Check timed-text conversion on a small subtitle-only stage before copying media.
def preflight_text_tracks(source, streams, stage, report, video_size, muxer, confirm_standard_placement=None):
    # Extract in one read of the movie and retain the original packets for fallback.
    ffmpeg = tool('ffmpeg')
    # A subtitle track with no cue at all (every cue lies outside the chosen sections) cannot be written to MP4 or
    # MOV, and FFmpeg's empty file for it cannot be read back (#175).
    counts = packet_counts(source)
    for stream in streams:
        if stream['index'] < len(counts) and counts[stream['index']] == 0:
            raise RuntimeError(f'Subtitle track {stream["index"] + 1} has no cues in what is being saved, and '
                               'MP4 and MOV cannot hold an empty subtitle '
                               'track. Choose MKV, leave the track out, or include a part that has a cue. Nothing '
                               'was saved.')
    extracted = stage / 'original-text.mks'
    command = (ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-copyts')
    mapping = [item for stream in streams for item in ('-map', f'0:{stream["index"]}')]
    run(*command, '-i', str(source), *mapping, '-c', 'copy', '-default_mode',
        'passthrough', '-avoid_negative_ts', 'disabled', '-f', 'matroska', str(extracted))
    originals = pgs_packet_info(source)
    prepared, sidecars = {}, []

    # Compare subtitle packet timestamps, durations and payload hashes before allowing a sidecar.
    def packet_contents(packets):
        return [(packet.get('pts_time'), packet.get('duration_time'), packet.get('data_hash'))
                for packet in packets]

    for index, stream in enumerate(streams):
        source_index = stream['index']
        number = source_index + 1
        original = stage / f'track-{number}.mks'
        flags = '+'.join(flag for flag, enabled in stream['disposition'].items() if enabled)
        run(*command, '-i', str(extracted), '-map', f'0:{index}', '-c', 'copy',
            '-disposition:s:0', flags or '0', '-default_mode', 'passthrough',
            '-avoid_negative_ts', 'disabled', '-f', 'matroska', str(original))
        written = probe(original)['streams'][0]
        if (packet_contents(originals.get(source_index, [])) != packet_contents(pgs_packet_info(original).get(0, []))
                or any(stream.get(key) != written.get(key) for key in ('codec_name', 'extradata_hash', 'disposition'))
                or any(user_tags(stream).get(key) != user_tags(written).get(key) for key in ('title', 'language'))):
            raise RuntimeError(f'Could not verify the original packets and metadata for subtitle track {number}.')
        cues = ''
        try:
            cues = subtitle_cues(original, 0)
            if not cues.strip():
                raise ValueError('The source has no decodable subtitle cues.')
            text_input = original
            colors, top = {}, set()
            if stream['codec_name'] == 'subrip':
                normalized = serialize_subrip_overlaps(cues)
                if normalized != cues:
                    text_input = stage / f'prepared-{number}.srt'
                    text_input.write_text(normalized, encoding='utf-8')
                    cues = normalized
                colors, top = reviewed_text_colors(cues), top_subtitle_timings(cues)
            verify_timed_text_preview(text_input, cues, stage, muxer, video_size, {}, None, colors, top)
        except (RuntimeError, ValueError) as error:
            entry = {'source_stream_index': source_index, 'file': original.name, 'codec': stream['codec_name'],
                     'language': user_tags(stream).get('language', 'und'),
                     'title': user_tags(stream).get('title', ''),
                     'disposition': stream['disposition'], 'timed_text_error': str(error)}
            if confirm_standard_placement and stream['codec_name'] == 'subrip' and TOP_SUBTITLE_CUE.search(cues):
                try:
                    standard = serialize_subrip_overlaps(TOP_SUBTITLE_CUE.sub(r'\1', cues))
                    standard_input = stage / f'standard-{number}.srt'
                    standard_input.write_text(standard, encoding='utf-8')
                    if (standard_placement_verifies(standard_input, standard, stage, muxer, video_size)
                            and confirm_standard_placement(stream)):
                        prepared[source_index] = standard_input, standard
                        entry['embedded_placement'] = 'standard'
                except ValueError:
                    pass
            if source_index in prepared:
                report(f'Embedding text track {number} with standard placement and keeping its original as a sidecar.')
            else:
                report(f'Keeping text track {number} as a Matroska subtitle sidecar. {error}')
            sidecars.append((original, entry))
        else:
            prepared[source_index] = text_input, cues
    return prepared, sidecars


# Allow standard placement only when a second conversion check passes.
def standard_placement_verifies(path, cues, stage, muxer, video_size):
    try:
        verify_timed_text_preview(path, cues, stage, muxer, video_size, {}, None, reviewed_text_colors(cues))
    except (RuntimeError, ValueError):
        return False
    return True


# Verify decoded text, cue timing and the requested formatting from the preview.
def verify_timed_text_preview(source, cues, stage, muxer, video_size, positions, crop, colors, top=None):
    if not cues.strip():
        raise ValueError('The source has no decodable subtitle cues.')
    with tempfile.TemporaryDirectory(dir=stage) as folder:
        preview = Path(folder) / 'preview.mp4'
        run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-copyts', '-i', str(source),
            '-map', '0:s:0', '-c:s', 'mov_text', '-tag:s:0', 'tx3g',
            '-avoid_negative_ts', 'disabled', '-f', muxer, str(preview))
        if positions or colors or top:
            if video_size is None:
                raise ValueError('Styled or positioned timed text requires a video track.')
            position_reviewed_subtitles(preview, positions, crop,
                                        {0: colors} if colors else {}, {0: top} if top else {}, video_size)
        written = subtitle_cues(preview, 0)
        expected = TOP_SUBTITLE_CUE.sub(r'\1', cues) if top else cues
        if not subtitle_cues_match(expected, written):
            raise ValueError('Timed text changes subtitle text, style or timing.')


def comparable_subtitle_styles(cues):
    """Compare visible styles without depending on the nesting order of tags."""
    tags = re.compile(r'(<font color="#([0-9a-fA-F]{6})">|</font>|</?[ibu]>)')
    active = dict.fromkeys('ibu', 0)
    colors = []
    result = []
    offset = 0
    for tag in tags.finditer(cues):
        style = tuple(key for key, count in active.items() if count)
        color = colors[-1] if colors else None
        result.extend((char, style, color) for char in cues[offset:tag.start()])
        token = tag[0]
        if tag[2]:
            colors.append(tag[2].casefold())
        # S105/B105: token is a subtitle markup tag such as '</font>', not a password.
        elif token == '</font>':  # noqa: S105  # nosec B105
            if not colors:
                return None
            colors.pop()
        elif token[1] == '/':
            key = token[2]
            if not active[key]:
                return None
            active[key] -= 1
        else:
            active[token[1]] += 1
        offset = tag.end()
    if colors or any(active.values()):
        return None
    result.extend((char, (), None) for char in cues[offset:])
    return result


# Compare normalized cue text, style and timestamps.
def subtitle_cues_match(source, output):
    if source == output:
        return True
    expected = comparable_subtitle_styles(source)
    return expected is not None and expected == comparable_subtitle_styles(output)


# Read the raw timed-text samples and optional display boxes for one stream.
def timed_text_packets(path, track):
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(track),
                          '-show_packets', '-show_entries', 'packet=pos,size,pts_time,duration_time',
                          '-of', 'json', str(path)))
    visible = []
    with path.open('rb') as file:
        for packet in data.get('packets', []):
            offset = int(packet['pos'])
            file.seek(offset)
            text, boxes = caption_tracks.tx3g_layout(file.read(int(packet['size'])))
            if len(text) > 2:
                start = Fraction(packet['pts_time'])
                end = start + Fraction(packet['duration_time'])
                visible.append((offset, round(start * 1000), round(end * 1000), text, boxes))
    return visible


# Interpret one timed-text sample’s display rectangle in its subtitle canvas.
def subtitle_rectangle(canvas, box, video_size, crop=None):
    w, h = canvas
    x, y, box_width, box_height = box
    if not (0 <= x < x + box_width <= w and 0 <= y < y + box_height <= h):
        raise ValueError('The subtitle review contains an invalid bitmap rectangle.')
    width, height = video_size
    if crop:
        left, top, right, bottom = crop
        w, h = w - left - right, h - top - bottom
        if min(crop) < 0 or w <= 0 or h <= 0:
            raise ValueError('The specified crop leaves no subtitle canvas.')
        if box_width > w or box_height > h:
            raise ValueError('A subtitle rectangle is too large for the cropped canvas. Adjust its review position.')
        x = min(max(0, x - left), w - box_width)
        y = min(max(0, y - top), h - box_height)
    return (round(y * height / h), round(x * width / w),
            round((y + box_height) * height / h), round((x + box_width) * width / w))


TOP_SUBTITLE_CUE = re.compile(
    r'(?m)^(\d+:\d{2}:\d{2},\d{3} --> \d+:\d{2}:\d{2},\d{3}\n)\{\\an8\}')


# Read an SRT timestamp as an integer number of milliseconds.
def subtitle_millis(value):
    hours, minutes, rest = value.split(':')
    seconds, fraction = rest.split(',')
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction)


# Trim generated caption inputs to the movie boundary without editing the source subtitles.
def clip_generated_caption_cues(cues, limit):
    # Format milliseconds in SRT syntax for each clipped cue.
    def clock(value):
        seconds, millis = divmod(value, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'

    blocks = []
    for block in cues.strip().split('\n\n'):
        if not block:
            continue
        number, timing, text = block.split('\n', 2)
        start, end = map(subtitle_millis, timing.split(' --> '))
        if start < limit:
            blocks.append(f'{number}\n{clock(start)} --> {clock(min(end, limit))}\n{text}')
    return '\n\n'.join(blocks) + '\n' if blocks else ''


# Identify cues that explicitly request top placement.
def top_subtitle_timings(cues):
    return {tuple(map(subtitle_millis, match[1].strip().split(' --> ')))
            for match in TOP_SUBTITLE_CUE.finditer(cues)}


# Read reviewed cue colors while leaving unsupported styling decisions to verification.
def reviewed_text_colors(cues):
    results = {}
    for block in TOP_SUBTITLE_CUE.sub(r'\1', cues).strip().split('\n\n'):
        lines = block.splitlines()
        if len(lines) < 3 or '<font color=' not in block:
            continue
        start, end = lines[1].split(' --> ')
        chunks, colors, active = [], [], []
        tags = re.compile(r'(<font color="#([0-9a-fA-F]{6})">|</font>|</?[ibu]>)')
        text = '\n'.join(lines[2:])
        offset = 0
        for tag in tags.finditer(text):
            chunk = text[offset:tag.start()]
            chunks.append(chunk)
            colors.extend([active[-1] if active else None] * len(chunk))
            if tag[2]:
                active.append(bytes.fromhex(tag[2]))
            elif tag[0] == '</font>' and active:
                active.pop()
            offset = tag.end()
        chunk = text[offset:]
        chunks.append(chunk)
        colors.extend([active[-1] if active else None] * len(chunk))
        results[(subtitle_millis(start), subtitle_millis(end))] = ''.join(chunks), colors
    return results


# Write reviewed cue positions and colors and check the resulting samples.
def position_reviewed_subtitles(path, positions, crop=None, colors=None, top_positions=None,
                                video_size=None):
    movie = probe(path)
    if video_size is None:
        video = next((stream for stream in movie['streams'] if is_motion_video(stream)), None)
        if video is None:
            raise RuntimeError('Positioned timed text requires a video track.')
        video_size = video['width'], video['height']
    width, height = video_size
    if not (0 < width < 32768 and 0 < height < 32768):
        raise RuntimeError('The video dimensions are outside the timed-text coordinate range.')
    tracks, expected = {}, {}
    colors = colors or {}
    top_positions = top_positions or {}
    for index in positions.keys() | colors.keys() | top_positions.keys():
        top_cues = set(top_positions.get(index, ()))
        top_box = (0, 0, max(1, height * 15 // 100), width)
        geometry = {}
        review = json.loads(Path(positions[index]).read_text(encoding='utf-8')) if index in positions else []
        for cue in review:
            if cue['end_90khz'] is None or len(cue['bounding_box']) != 4:
                continue
            timing = tuple(round(Fraction(cue[key], 90)) for key in ('start_90khz', 'end_90khz'))
            rectangle = subtitle_rectangle(cue['canvas'], cue['bounding_box'], (width, height), crop)
            if timing in geometry and geometry[timing] != rectangle:
                raise ValueError('The subtitle review has ambiguous cue positions.')
            geometry[timing] = rectangle
        samples = {}
        expected[index] = []
        remaining_colors = dict(colors.get(index, {}))
        for offset, start, end, text, boxes in timed_text_packets(path, index):
            rectangle = geometry.get((start, end))
            if (start, end) in top_cues:
                rectangle = top_box
                top_cues.remove((start, end))
            if index in positions and (
                    rectangle is None or rectangle[0] >= rectangle[2] or rectangle[1] >= rectangle[3]):
                raise ValueError(f'No usable reviewed position for subtitle cue {start}–{end} ms.')
            styled_text, rgb = remaining_colors.pop((start, end), (None, None))
            if rgb is not None and text[2:].decode('utf-8') != styled_text:
                raise ValueError('Cannot match the reviewed colour spans to the encoded text.')
            if rectangle or rgb:
                samples[offset] = rectangle, rgb
            untouched = [(key, data) for key, data in boxes if key != b'tbox' and (not rgb or key != b'styl')]
            expected[index].append((start, end, text, untouched, rectangle))
        if not samples or remaining_colors or top_cues:
            raise ValueError('Some reviewed subtitle positions or colours could not be matched to the output.')
        dimensions = (width, height) if index in positions or index in top_positions else (None, None)
        default_box = (height - top_box[2], 0, height, width) if index in top_positions else None
        tracks[int(movie['streams'][index]['id'], 0)] = *dimensions, samples, default_box
    caption_tracks.position_timed_text(path, tracks)
    # The layout is set once, last, by optimise_layout (D-116).
    optimized = path
    for index, records in expected.items():
        actual = []
        for _, start, end, text, boxes in timed_text_packets(optimized, index):
            rectangles = [payload for key, payload in boxes if key == b'tbox']
            if index in positions and len(rectangles) != 1:
                raise RuntimeError('Positioned subtitle box could not be read back.')
            rectangle = tuple(int.from_bytes(rectangles[0][i:i+2], 'big', signed=True)
                              for i in range(0, len(rectangles[0]), 2)) if rectangles else None
            rgb = colors.get(index, {}).get((start, end))
            actual.append((start, end, text, [(key, data) for key, data in boxes
                                             if key != b'tbox' and (not rgb or key != b'styl')], rectangle))
        if actual != records:
            raise RuntimeError('Positioned subtitle text, timing, style or coordinates changed.')
    return width, height


# Read timed-text payloads in presentation order for post-write comparison.
def timed_text_samples(packets):
    # A two-byte zero-length sample has no text, position or style payload.
    # QuickTime muxers may regenerate these samples between nonempty cues.
    empty = 'SHA256:' + hashlib.sha256(bytes(2)).hexdigest()
    return [tuple(packet.get(key) for key in ('pts_time', 'duration_time', 'size', 'data_hash'))
            for packet in packets if packet.get('data_hash') != empty]


# Collect PGS packet boundaries and hashes for sidecar verification.
def pgs_packet_info(path):
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', 's',
                          '-show_packets', '-show_data_hash', 'sha256',
                          '-show_entries', 'packet=stream_index,pts_time,duration_time,size,data_hash',
                          '-of', 'json', str(path)))
    packets = {}
    for packet in data.get('packets', []):
        packets.setdefault(packet['stream_index'], []).append(packet)
    return packets


# Compare exported bitmap packets and timing with their source before publishing.
def verify_pgs_sidecar(path, packets):
    # A Matroska packet can contain several SUP segments. Verify each packet
    # after regrouping the original segment bytes and checking their PTS.
    with path.open('rb') as file:
        for packet in packets:
            remaining = int(packet['size'])
            expected_pts = round(Fraction(packet['pts_time']) * 90000)
            digest = hashlib.sha256()
            while remaining:
                header = file.read(13)
                if len(header) != 13 or header[:2] != b'PG':
                    raise RuntimeError('Invalid or truncated SUP segment header.')
                pts = int.from_bytes(header[2:6], 'big')
                size = int.from_bytes(header[11:13], 'big')
                payload = file.read(size)
                remaining -= size + 3
                if remaining < 0 or len(payload) != size or pts != expected_pts:
                    raise RuntimeError('The SUP segment size or timestamp differs from its source.')
                digest.update(header[10:13] + payload)
            if digest.hexdigest() != packet['data_hash'].split(':', 1)[1]:
                raise RuntimeError('The SUP segment payload differs from its source.')
        if file.read(1):
            raise RuntimeError('The SUP contains unexpected extra segments.')


# Export bitmap tracks separately with an index that identifies their origins and timing.
def extract_pgs_sidecars(source, movie, tracks, folder):
    command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-copyts', '-i', str(source)]
    languages = source_title_languages(source, movie)
    manifest = []
    for stream in tracks:
        index = stream['index']
        tags = user_tags(stream)
        language = languages.get(index) or tags.get('language', 'und')
        code = re.sub(r'[^A-Za-z0-9-]', '_', language)
        pgs = stream.get('codec_name') == 'hdmv_pgs_subtitle'
        extension = 'sup' if pgs else 'mks'
        name = f'{index + 1:02d}.{code}.{extension}'
        command.extend(('-map', f'0:{index}', '-c', 'copy', '-avoid_negative_ts', 'disabled',
                        '-f', 'sup' if pgs else 'matroska', '-n', str(folder / name)))
        manifest.append({'file': name, 'source_stream_index': index, 'language': language,
                         'codec': stream.get('codec_name'),
                         'title': tags.get('title'), 'disposition': stream.get('disposition', {})})
    run(*command)
    packets = pgs_packet_info(source)
    for entry in manifest:
        source_packets = packets.get(entry['source_stream_index'])
        if not source_packets:
            raise RuntimeError(f'No subtitle packets were available to verify {entry["file"]}.')
        path = folder / entry['file']
        if path.suffix == '.sup':
            verify_pgs_sidecar(path, source_packets)
        else:
            source_stream = next(track for track in tracks if track['index'] == entry['source_stream_index'])
            written, = probe(path)['streams']
            fields = ('codec_name', 'extradata_hash', 'width', 'height')
            if any(source_stream.get(key) != written.get(key) for key in fields):
                raise RuntimeError(f'{path.name} changed the bitmap subtitle configuration.')
            output_packets = pgs_packet_info(path).get(written['index'], [])
            if ([{key: value for key, value in packet.items() if key != 'stream_index'}
                 for packet in source_packets] !=
                    [{key: value for key, value in packet.items() if key != 'stream_index'}
                     for packet in output_packets]):
                raise RuntimeError(f'{path.name} changed subtitle packets or timestamps.')
    return manifest


# Collect the source crop margins without changing video geometry.
def ask_pgs_crop():
    answer = dialog(
        'return text returned of (display dialog (item 1 of argv) default answer "" '
        'buttons {"Keep Original Only", "Add Adjusted Track"} default button "Keep Original Only" '
        'cancel button "Keep Original Only")',
        'If the video was already cropped, enter the pixels removed from the original PGS canvas '
        'in left, top, right, bottom order. The original PGS track stays in the MKV.')
    if not answer or not answer.strip():
        return None
    if not re.fullmatch(r'\s*\d+\s*(?:,\s*\d+\s*){3}', answer):
        raise ValueError('Enter four nonnegative crop margins separated by commas.')
    crop = tuple(map(int, answer.split(',')))
    return crop if any(crop) else None


# Stage a bitmap companion only when its windows fit the cropped canvas.
def prepare_cropped_pgs(folder, entry, crop, video, report):
    try:
        if video is None or video.get('sample_aspect_ratio') not in (None, '0:1', '1:1'):
            raise ValueError('Bitmap crop adjustment requires square-pixel video.')
        write_cropped_pgs(folder, entry, crop, (video['width'], video['height']))
    except ValueError as error:
        entry['crop_rejected'] = str(error)
        report(f'{entry["file"]}: {error} The original PGS was kept.')
        return False
    return True


# Write adjusted bitmap placement while keeping display sets and timing intact.
def write_cropped_pgs(folder, entry, crop, size):
    if len(crop) != 4 or min(crop) < 0 or not any(crop):
        raise ValueError('Enter four nonnegative crop margins, with at least one nonzero margin.')
    original = folder / entry['file']
    target = original.with_suffix('.crop-adjusted.sup')
    width, height = size
    with tempfile.TemporaryDirectory(dir=folder) as workspace:
        partial = Path(workspace) / 'crop.sup'
        with partial.open('wb') as file:
            for header, payload in caption_tracks.reframe_pgs(original, crop):
                if header[10] == 0x16:
                    canvas_width = int.from_bytes(payload[:2], 'big')
                    canvas_height = int.from_bytes(payload[2:4], 'big')
                    if canvas_width * height != canvas_height * width:
                        raise ValueError('The adjusted bitmap canvas does not match the video aspect ratio.')
                file.write(header)
                file.write(payload)
        reverse = hashlib.sha256()
        for header, payload in caption_tracks.reframe_pgs(partial, tuple(-margin for margin in crop)):
            reverse.update(header)
            reverse.update(payload)
        original_hash = hashlib.sha256()
        with original.open('rb') as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b''):
                original_hash.update(chunk)
        if reverse.digest() != original_hash.digest():
            raise ValueError('The crop-adjusted PGS failed reversible verification.')
        partial.rename(target)
    entry.update(crop_adjusted=target.name, crop_margins=list(crop))


# Format integer milliseconds in the SRT timestamp syntax.
def srt_timestamp(ticks):
    seconds, millis = divmod(round(Fraction(ticks, 90)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02},{millis:03}'


# Turn reviewed cue geometry into timed text regions and keep the cue clock intact.
def write_positioned_ttml(path, language, review, forced=False):
    namespace = 'http://www.w3.org/ns/ttml'
    parameter = namespace + '#parameter'
    style = namespace + '#styling'
    xml = 'http://www.w3.org/XML/1998/namespace'
    imsc_style = 'http://www.w3.org/ns/ttml/profile/imsc1#styling'
    for prefix, uri in (('', namespace), ('ttp', parameter), ('tts', style), ('itts', imsc_style)):
        ElementTree.register_namespace(prefix, uri)
    tt = f'{{{namespace}}}'
    tts = f'{{{style}}}'
    root = ElementTree.Element(tt + 'tt', {f'{{{xml}}}lang': language,
                                           f'{{{parameter}}}tickRate': '90000',
                                           f'{{{parameter}}}cellResolution': '32 32'})
    layout = ElementTree.SubElement(ElementTree.SubElement(root, tt + 'head'), tt + 'layout')
    body = ElementTree.SubElement(ElementTree.SubElement(root, tt + 'body'), tt + 'div')
    regions = {}
    count = 0
    for cue in review:
        if not cue['included_in_draft']:
            continue
        width, height = cue['canvas']
        if len(cue['bounding_box']) != 4 or width <= 0 or height <= 0:
            continue
        x, y, w, h = cue['bounding_box']
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
            continue
        origin = f'{100*x/width:.6f}% {100*y/height:.6f}%'
        extent = f'{100*w/width:.6f}% {100*h/height:.6f}%'
        geometry = origin, extent
        if geometry not in regions:
            region = f'position{len(regions) + 1}'
            regions[geometry] = region
            ElementTree.SubElement(layout, tt + 'region', {
                f'{{{xml}}}id': region, tts + 'origin': origin, tts + 'extent': extent,
                tts + 'displayAlign': 'center', tts + 'textAlign': 'center',
            })
        attributes = {'region': regions[geometry], 'begin': f'{cue["start_90khz"]}t',
                      'end': f'{cue["end_90khz"]}t', tts + 'fontSize': '0.85c'}
        if forced:
            attributes[f'{{{imsc_style}}}forcedDisplay'] = 'true'
        paragraph = ElementTree.SubElement(body, tt + 'p', attributes)
        last = None
        for line in cue['lines']:
            spans = line.get('spans', [line])
            if not any(span['text'].strip() for span in spans):
                continue
            if last is not None:
                ElementTree.SubElement(paragraph, tt + 'br')
            for span in spans:
                formatting = {}
                if span.get('italic') is True:
                    formatting[tts + 'fontStyle'] = 'italic'
                if span.get('underline') is True:
                    formatting[tts + 'textDecoration'] = 'underline'
                if span.get('bold') is True:
                    formatting[tts + 'fontWeight'] = 'bold'
                if re.fullmatch(r'#[0-9A-Fa-f]{6}', span.get('color') or ''):
                    formatting[tts + 'color'] = span['color']
                last = ElementTree.SubElement(paragraph, tt + 'span', formatting)
                last.text = span['text']
        count += 1
    if count:
        ElementTree.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
    return count


# Write a Matroska-compatible positioned text companion from reviewed cues.
def write_positioned_ass(path, review):
    # Use a shared script canvas so cues from changing bitmap canvases scale alike.
    width, height = 1920, 1080
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,42,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    # Normalize timestamp values for this pass so arithmetic uses consistent units.
    def timestamp(ticks):
        seconds, centis = divmod(round(Fraction(ticks, 900)), 100)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours}:{minutes:02}:{seconds:02}.{centis:02}'

    events = []
    for cue in review:
        if not cue['included_in_draft']:
            continue
        start, end = (timestamp(cue[key]) for key in ('start_90khz', 'end_90khz'))
        if round(Fraction(cue['start_90khz'], 900)) >= round(Fraction(cue['end_90khz'], 900)):
            raise ValueError('A cue is too short to preserve at ASS centisecond precision.')
        y, x, bottom, right = subtitle_rectangle(cue['canvas'], cue['bounding_box'], (width, height))
        lines = []
        for line in cue['lines']:
            spans = []
            for span in line.get('spans', [line]):
                # Avoid interpreting literal OCR text as ASS override tags or escapes.
                content = span['text']
                if any(char in content for char in '{}\\\r\n'):
                    raise ValueError('Literal braces or backslashes cannot safely be written in ASS.')
                style = ''.join(f'\\{tag}{int(span.get(key) is True)}'
                                for tag, key in (('i', 'italic'), ('u', 'underline'), ('b', 'bold')))
                color = span.get('color') or ''
                style += ('\\1c&H' + color[5:7] + color[3:5] + color[1:3] + '&'
                          if re.fullmatch(r'#[0-9A-Fa-f]{6}', color) else '\\1c')
                spans.append('{' + style + '}' + content)
            if spans:
                lines.append(''.join(spans))
        font_size = max(1, round((bottom - y) / max(1, len(lines))))
        anchor = f'{{\\an8\\pos({(x + right) // 2},{y})\\fs{font_size}}}'
        events.append(f'Dialogue: 0,{start},{end},Default,,0,0,0,,{anchor}' + r'\N'.join(lines))
    if events:
        path.write_text(header + '\n'.join(events) + '\n', encoding='utf-8')
    return len(events)


# Use the reviewed geometry file to associate positions with OCR cues.
def positioned_ttml_from_review(entry, sidecars, srt_path, review_path, crop):
    review = json.loads(Path(review_path).read_text(encoding='utf-8'))
    cues = {}
    for block in subtitle_cues(srt_path, 0).strip().split('\n\n'):
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        parser = caption_tracks.ReviewedCaption()
        parser.feed('\n'.join(lines[2:]))
        parser.close()
        cues[lines[1]] = [{'spans': line} for line in parser.lines]
    selected = []
    for cue in review:
        start, end = cue['start_90khz'], cue['end_90khz']
        if end is None or len(cue['bounding_box']) != 4:
            continue
        lines = cues.pop(f'{srt_timestamp(start)} --> {srt_timestamp(end)}', None)
        if lines is None:
            continue
        if crop:
            left, top, right, bottom = crop
            w, h = cue['canvas']
            canvas = w - left - right, h - top - bottom
            y, x, lower, right_edge = subtitle_rectangle(cue['canvas'], cue['bounding_box'], canvas, crop)
            cue = dict(cue, canvas=canvas, bounding_box=[x, y, right_edge - x, lower - y])
        selected.append(dict(cue, lines=lines, included_in_draft=True))
    if cues:
        raise RuntimeError('Some reviewed TTML cues did not match the subtitle review.')
    output = (sidecars / entry['file']).with_suffix('.reviewed.ttml')
    count = write_positioned_ttml(output, entry['language'], selected, entry['disposition'].get('forced') == 1)
    if count != len(selected) or not count:
        raise RuntimeError('Could not export all reviewed cues as positioned TTML.')
    entry['reviewed_ttml'] = output.name
    ass = output.with_suffix('.ass')
    try:
        write_positioned_ass(ass, selected)
    except ValueError as error:
        entry['positioned_ass_skipped'] = str(error)
    else:
        entry['reviewed_ass'] = ass.name


# Run local bitmap OCR and retain review information for cues that need attention.
def draft_pgs_subtitles(sidecars, manifest, scratch):
    sources = Path(__file__).resolve().parent
    decoder = scratch / 'pgs-images'
    flags = shlex.split(run(tool('pkg-config'), '--cflags', '--libs',
                            'libavformat', 'libavcodec', 'libavutil', 'libpng'))
    run('/usr/bin/xcrun', 'clang', '-O2', str(sources / 'pgs_images.c'), '-o', str(decoder), *flags)
    recognizer = scratch / 'pgs-ocr'
    run('/usr/bin/xcrun', 'swiftc', '-module-cache-path', str(scratch / 'swift-cache'),
        str(sources / 'pgs_ocr.swift'), '-o', str(recognizer))
    for entry in manifest:
        sup = sidecars / entry['file']
        with tempfile.TemporaryDirectory(dir=scratch) as images:
            rendered = run(str(decoder), str(sup), images)
            events = [list(map(int, line.split())) for line in rendered.splitlines()]
            readback = [json.loads(line) for line in run(str(recognizer), images).splitlines()]
        recognized = {item['file']: item for item in readback}
        cues, review = [], []
        unresolved = 0
        for index, (start, frame, rectangles, width, height, declared_duration, *box) in enumerate(events):
            if not rectangles:
                continue
            end = events[index + 1][0] if index + 1 < len(events) else None
            if declared_duration > 0:
                declared_end = start + declared_duration * 90
                end = min(end, declared_end) if end is not None else declared_end
            result = recognized.get(f'{frame:08}.png', {})
            lines = sorted(result.get('lines', []), key=lambda line: (line['y'], line['x']))
            # Vision can emit Unicode noncharacters that the subtitle decoder
            # rejects. They have no text representation to preserve.
            lines = [dict(line, text=line['text'].replace('\ufffe', '').replace('\uffff', '')) for line in lines]
            text = '\n'.join(line['text'] for line in lines).strip()
            valid = bool(text and end is not None and 0 <= start < end
                         and srt_timestamp(start) != srt_timestamp(end))
            review.append({'start_90khz': start, 'end_90khz': end, 'canvas': [width, height],
                           'bounding_box': box, 'lines': lines, 'error': result.get('error'),
                           'included_in_draft': valid})
            if valid:
                styled = []
                for line in lines:
                    color = line.get('color') or ''
                    content = escape(line['text'], quote=False)
                    if re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
                        content = f'<font color="{color}">{content}</font>'
                    styled.append(content)
                text = '\n'.join(styled)
                cues.append(f'{len(cues) + 1}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{text}\n')
            else:
                unresolved += 1
        review_path = sup.with_suffix('.ocr-review.json')
        review_path.write_text(json.dumps(review, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        entry.update(ocr_review=review_path.name, ocr_unresolved=unresolved)
        if cues:
            draft = sup.with_suffix('.ocr-draft.srt')
            draft.write_text('\n'.join(cues), encoding='utf-8')
            entry['ocr_draft'] = draft.name
            positioned = sup.with_suffix('.ocr-draft.ttml')
            count = write_positioned_ttml(positioned, entry['language'], review,
                                          forced=entry['disposition'].get('forced') == 1)
            if count:
                entry.update(positioned_draft=positioned.name, positioned_cues=count)


# Publish verified bitmap companions alongside media and roll back newly staged artifacts on failure.
def publish_pgs_export(media, destination, sidecars):
    folder = destination.with_name(destination.name + '.subtitles')
    folder.mkdir()
    published = []
    try:
        for item in list(sidecars.iterdir()):
            target = folder / item.name
            library.publish_file(item, target)
            published.append(target)
        library.publish_file(media, destination)
    except BaseException:
        for target in published:
            target.unlink()
        folder.rmdir()
        raise


# Inspect an AC-3 frame for stereo playback instructions that a transcode could lose.
def ac3_stereo_frame(header):
    # ATSC A/52 sections 5.3 and 5.4.
    bitrates = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320,
                384, 448, 512, 576, 640)
    rate_code, size_code = header[4] >> 6, header[4] & 0x3f
    if (header[:2] != b'\x0b\x77' or header[5] >> 3 > 10
            or rate_code == 3 or size_code // 2 >= len(bitrates)):
        return 0, 'unknown'
    bitrate = bitrates[size_code // 2]
    frame_words = (2 * bitrate, 320 * bitrate // 147 + (size_code & 1),
                   3 * bitrate)[rate_code]
    mode = (header[6] >> 3) & 3
    status = 'unknown'
    if header[6] >> 5 == 2 and not header[6] & 4:  # 2/0, no LFE
        status = ('unknown', 'plain', 'matrix', 'unknown')[mode]
        dialnorm = ((header[6] & 3) << 3) | (header[7] >> 5)
        if status == 'plain' and (dialnorm != 31 or header[7] & 0x10):
            status = 'metadata'
    return 2 * frame_words, status


# Look for Enhanced AC-3 program metadata before classifying a stream as plain stereo.
def eac3_stereo_mode(frame):
    # ATSC A/52 Annex E. Check independent stereo presentations only.
    data = int.from_bytes(frame, 'big')
    remaining_bits = len(frame) * 8

    # Read the next field from the current bitstream position and advance the cursor.
    def read(width):
        nonlocal remaining_bits
        remaining_bits -= width
        if remaining_bits < 0:
            raise ValueError('Truncated E-AC-3 metadata')
        return (data >> remaining_bits) & ((1 << width) - 1)

    try:
        read(16)  # syncword
        stream_type, substream = read(2), read(3)
        read(11)  # frame size
        rate_code, block_code = read(2), read(2)
        blocks = 6 if rate_code == 3 else (1, 2, 3, 6)[block_code]
        layout = read(4)  # acmod and lfeon
        bitstream_id = read(5)
        if stream_type not in (0, 2) or substream or layout != 4 or not 11 <= bitstream_id <= 16:
            return 'unknown'
        dialnorm = read(5)
        compression = read(1)
        if compression:
            read(8)  # compression gain
        if read(1) and stream_type == 0:  # optional mixing metadata
            for _ in range(2):
                if read(1):
                    read(6)
            mixdef = read(2)
            read((read(5) + 2) * 8 if mixdef == 3 else (0, 5, 12)[mixdef])
            if read(1):
                for _ in range(blocks):
                    if blocks == 1 or read(1):
                        read(5)
        if read(1):  # informational metadata
            read(5)  # service mode, copyright and original flags
            surround, headphone = read(2), read(2)
            if surround == 2 or headphone == 2:
                return 'matrix'
            if surround == 1 and headphone != 3:
                return 'plain' if dialnorm == 31 and not compression else 'metadata'
    except ValueError:
        pass
    return 'unknown'


# Check the encoded stream rather than trusting a single packet or container tag.
def scan_stereo_bitstream(source, stream):
    codec = stream.get('codec_name')
    if codec not in ('ac3', 'eac3', 'dts') or (codec == 'dts' and stream.get('profile') != 'DTS'):
        return 'unknown'
    command = (tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-i', str(source),
               '-map', f'0:{stream["index"]}', '-c', 'copy', '-f', codec, 'pipe:1')
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
            try:
                seen_frame = False
                status = 'plain'
                while header := process.stdout.read(9):
                    if len(header) != 9:
                        return 'unknown'
                    if codec == 'ac3':
                        frame_size, mode = ac3_stereo_frame(header)
                    elif codec == 'eac3' and header[:2] == b'\x0b\x77':
                        frame_size = 2 * ((int.from_bytes(header[2:4], 'big') & 0x7ff) + 1)
                        mode = 'unknown'
                    elif codec == 'dts' and header[:4] == b'\x7f\xfe\x80\x01':
                        # ETSI TS 102 114. Core-only, 16-bit big-endian sync, FSIZE and AMODE.
                        fields = int.from_bytes(header[4:], 'big')
                        frame_size = ((fields >> 12) & 0x3fff) + 1
                        if frame_size < 96:
                            return 'unknown'
                        mode = {2: 'plain', 4: 'matrix'}.get((fields >> 6) & 0x3f, 'unknown')
                    else:
                        return 'unknown'
                    if frame_size < len(header):
                        return 'unknown'
                    body = process.stdout.read(frame_size - len(header))
                    if len(header) + len(body) != frame_size:
                        return 'unknown'
                    if codec == 'eac3':
                        mode = eac3_stereo_mode(header + body)
                    if mode == 'matrix':
                        return mode
                    if mode == 'metadata':
                        status = 'metadata'
                    elif mode == 'unknown' and status != 'metadata':
                        status = 'unknown'
                    seen_frame = True
                if process.wait() == 0 and errors.tell() == 0 and seen_frame:
                    return status
                return 'unknown'
            finally:
                if process.poll() is None:
                    process.terminate()


# Extract the IAMF presentation groups needed to verify spatial audio survives copying.
def iamf_groups(movie):
    return [group for group in movie.get('stream_groups', [])
            if group.get('type', '').casefold().startswith('iamf')]


# Find streams used by IAMF groups so companion selection avoids rendering them implicitly.
def iamf_track_indices(movie):
    return {stream['index'] for group in iamf_groups(movie) for stream in group.get('streams', [])}


# Recognize ambisonic channel layouts outside ordinary speaker-based audio.
def is_ambisonic(stream):
    return 'ambisonic' in stream.get('channel_layout', '').casefold()


# Identify tracks that need rendering before a conventional audio companion can be made.
def needs_spatial_render(stream, iamf_tracks):
    return (stream['index'] in iamf_tracks or stream.get('codec_name') in {'iamf', 'mpegh_3d_audio'}
            or stream.get('codec_tag_string', '').casefold() in {'mha1', 'mha2', 'mhm1', 'mhm2'}
            or is_ambisonic(stream))


# Recognize source codecs and profiles that can produce a lossless companion.
def is_lossless_source(stream):
    if stream.get('codec_type') != 'audio':
        return False
    codec = stream.get('codec_name', '')
    if codec == 'dts':
        # Any profile that begins DTS-HD MA is lossless, including names added later such as "DTS-HD MA + Auro-3D" (#161).
        return str(stream.get('profile') or '').startswith('DTS-HD MA')
    return (codec in {'truehd', 'mlp', 'alac', 'flac', 'ape', 'tta', 'tak', 'shorten', 'wmalossless',
                      'pcm_bluray', 'pcm_dvd'}
            or bool(re.fullmatch(r'pcm_[su](?:8|16|24|32)(?:le|be)?(?:_planar)?', codec)))


# Detect object-based or spatial signals that channel count alone would miss.
def is_spatial_audio(stream):
    tags = user_tags(stream)
    labels = ' '.join([tags.get('title', ''), tags.get('handler_name', ''), stream.get('profile') or ''])
    return (stream.get('codec_name') in {'apple_apac', 'iamf', 'mpegh_3d_audio'}
            or stream.get('codec_tag_string', '').casefold() in {'apac', 'mha1', 'mha2', 'mhm1', 'mhm2'}
            or is_ambisonic(stream)
            or bool(re.search(r'\b(?:asaf|apac|apple spatial audio|ambisonic|eclipsa audio|iamf|'
                              r'360 reality audio|mpeg[- ]?h(?: 3d audio)?|dolby atmos|dts\s*:\s*x)\b', labels, re.I)))


# Classify a replacement candidate by playback instructions it could lose.
def audio_preservation_status(source, stream):
    if is_spatial_audio(stream):
        return 'spatial'
    evidence = ' '.join(map(str, (stream.get('tags', {}), stream.get('side_data_list', []),
                                 stream.get('profile', ''))))
    if re.search(r'pro[\s_-]*logic|dolby[\s_-]*surround|\blt[\s/_-]*rt\b|matrix', evidence, re.I):
        return 'matrix'
    if significant_side_data(stream):
        return 'metadata'
    if any(key.startswith(('replaygain', 'r128', 'downmix', 'dialnorm'))
           for key in user_tags(stream)):
        return 'metadata'
    stereo = stream.get('channels') == 2 and stream.get('channel_layout') == 'stereo'
    status = scan_stereo_bitstream(source, stream) if stereo else 'unknown'
    if status in ('matrix', 'metadata'):
        return status

    # FFmpeg reports matrix side data only for codecs whose decoder exposes it.
    # A missing side-data entry, or "none" from an older decoder, proves nothing.
    command = (tool('ffmpeg'), '-hide_banner', '-nostats', '-v', 'info', '-xerror',
               '-nostdin', '-i', str(source), '-map', f'0:{stream["index"]}',
               '-af', 'ashowinfo', '-f', 'null', '-')
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as process:
        try:
            seen_stereo = False
            for line in process.stderr:
                if b'Parsed_ashowinfo_' not in line:
                    continue
                signal = line.lower()
                if b'matrix encoding:' in signal:
                    if signal.split(b'matrix encoding:', 1)[1].strip() != b'none':
                        return 'matrix'
                    continue
                if b'side data -' in signal and b'audio service type: main' not in signal:
                    return 'metadata'
                if b' chlayout:' in line:
                    if b' chlayout:stereo ' not in line:
                        status = 'unknown'
                    else:
                        seen_stereo = True
            return status if process.wait() == 0 and seen_stereo else 'unknown'
        finally:
            if process.poll() is None:
                process.terminate()


# Build the language and role key used to match companions without mixing separate programs.
def audio_language_and_role(track):
    roles = ('comment', 'visual_impaired', 'hearing_impaired', 'dub', 'descriptions', 'karaoke', 'clean_effects')
    tags = user_tags(track)
    track_roles = tuple(role for role in roles if track.get('disposition', {}).get(role))
    title = ' '.join(tags.get(key, '') for key in ('title', 'handler_name', 'name'))
    if not track_roles:
        if re.search(r'\bcommentary\b', title, re.I):
            track_roles = ('comment',)
        elif re.search(r'\b(?:audio description|descriptive audio|described video|visually impaired)\b', title, re.I):
            track_roles = ('descriptions',)
    return tags.get('language', 'und'), track_roles


# Read validated language aliases for titles, preserving native display names.
@lru_cache(maxsize=1)
def load_language_names(path):
    names = {}
    valid_key = re.compile(r'(?:[a-z]{1,8}(?:-[a-z0-9]{1,8})*|script:[a-z]{4}|'
                           r'region:(?:[a-z]{2}|[0-9]{3})|variant:[a-z0-9]{4,8}|extension:[a-z0-9])')
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        aliases, separator, name = line.partition('=')
        if not separator or not name.strip():
            raise ValueError(f'{path.name}, line {number}: expected language codes = display name.')
        for alias in aliases.split(','):
            code = alias.strip().casefold()
            if not valid_key.fullmatch(code) or code in names:
                raise ValueError(f'{path.name}, line {number}: invalid or duplicate language code {code!r}.')
            names[code] = name.strip()
    return names


# Resolve macOS ICU functions used to name BCP 47 subtags.
@lru_cache(maxsize=1)
def locale_display_functions():
    try:
        icu = ctypes.CDLL('/usr/lib/libicucore.A.dylib')
        functions = {'script': icu.uloc_getDisplayScript, 'region': icu.uloc_getDisplayCountry,
                     'variant': icu.uloc_getDisplayVariant}
    except (OSError, AttributeError):
        return {}
    for function in functions.values():
        function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint16),
                             ctypes.c_int32, ctypes.POINTER(ctypes.c_int32))
        function.restype = ctypes.c_int32
    return functions


# Get a local display name for one script, region or variant.
def localized_subtag(kind, value, locale):
    function = locale_display_functions().get(kind)
    if not function:
        return None
    prefix = {'script': 'und_', 'region': 'und_', 'variant': 'und__'}[kind]
    label = (prefix + value).encode('ascii')
    output = (ctypes.c_uint16 * 256)()
    status = ctypes.c_int32()
    length = function(label, locale.encode('ascii'), output, len(output), ctypes.byref(status))
    if status.value == -127 or status.value > 0 or not 0 < length < len(output):
        return None
    name = bytes(output)[:length * 2].decode('utf-16-le')
    return name if name.casefold() != value else None


# Build a human-readable track label from its known language and qualifiers.
@lru_cache(maxsize=256)
def language_display_name(language):
    code = (language or 'und').casefold().replace('_', '-')
    names = load_language_names(Path(__file__).with_name('language-names.txt'))
    overrides = Path.home() / 'Library/Application Support/MacRemuxHelper/language-names.txt'
    if overrides.is_file():
        names = {**names, **load_language_names(overrides)}
    if code in names:
        return names[code]
    if not re.fullmatch(r'[a-z]{1,8}(?:-[a-z0-9]{1,8})*', code):
        return code.upper()
    subtags = code.split('-')
    if subtags[0] == 'x':
        return f'{names.get("x", "Private use")} [{code}]'
    for length in range(len(subtags) - 1, 0, -1):
        base = '-'.join(subtags[:length])
        if base in names:
            break
    else:
        return code.upper()
    name = names[base]
    regional_position = None
    if length <= 2 and len(subtags) > 2 and len(subtags[1]) == 4 and subtags[1].isalpha():
        region = subtags[2]
        regional_name = names.get(f'{subtags[0]}-{region}') if f'region:{region}' in names else None
        if regional_name and not any(mark in regional_name for mark in '（('):
            name, length, regional_position = regional_name, 1, 2
    locale_parts = subtags[:next((i for i, item in enumerate(subtags) if i and len(item) == 1), len(subtags))]
    if (len(locale_parts) > 1 and len(locale_parts[1]) == 3 and locale_parts[1].isalpha()
            and '-'.join(locale_parts[:2]) in names):
        locale_parts = locale_parts[1:]
    locale = '_'.join(locale_parts)
    qualifiers = []
    while length < len(subtags):
        if length == regional_position:
            length += 1
            continue
        value = subtags[length]
        length += 1
        if len(value) == 1:
            start = length
            while length < len(subtags) and (value == 'x' or len(subtags[length]) > 1):
                length += 1
            extension = '-'.join([value, *subtags[start:length]])
            label = names.get(f'extension:{value}')
            qualifiers.append(f'{label} [{extension}]' if label else extension)
            continue
        kind = ('script' if len(value) == 4 and value.isalpha() else
                'region' if len(value) == 2 or (len(value) == 3 and value.isdecimal()) else 'variant')
        qualifiers.append(localized_subtag(kind, value, locale) or names.get(f'{kind}:{value}') or value.upper())
    details = ', '.join(qualifiers)
    if name.endswith(')') and '(' in name:
        return f'{name[:-1]}, {details})'
    if name.endswith('）') and '（' in name:
        return f'{name[:-1]}，{"，".join(qualifiers)}）'
    return f'{name} ({details})'


def source_title_languages(path, movie):
    """Read extended source tags that FFprobe may omit from track metadata."""
    formats = movie['format']['format_name'].split(',')
    tracks = [stream for stream in movie['streams'] if stream['codec_type'] != 'attachment'
              and not stream.get('disposition', {}).get('attached_pic')]
    try:
        if 'matroska' in formats:
            identified = json.loads(run(tool('mkvmerge'), '-J', str(path)))['tracks']
            types = {'video': 'video', 'audio': 'audio', 'subtitles': 'subtitle', 'buttons': 'data'}
            if [types.get(track['type']) for track in identified] != [stream['codec_type'] for stream in tracks]:
                LOG.warning('Could not match MKVToolNix language metadata to FFprobe tracks.')
                return {}
            return {stream['index']: track['properties']['language_ietf']
                    for stream, track in zip(tracks, identified) if track['properties'].get('language_ietf')}
        if 'mov' in formats:
            indices = {int(stream['id'], 0): stream['index'] for stream in tracks if stream.get('id')}
            with Path(path).open('rb') as file:
                _, _, index = library.mp4_movie_index(file)
            languages = {}
            for kind, payload in index:
                if kind != b'trak':
                    continue
                track = list(library.atoms(payload))
                track_id, _ = library.mp4_track_header(track)
                if track_id not in indices:
                    continue
                for child, media in track:
                    if child == b'mdia':
                        for field, value in library.atoms(media):
                            if field == b'elng' and value[:4] == b'\0\0\0\0':
                                languages[indices[track_id]] = value[4:].split(b'\0', 1)[0].decode('ascii')
            return languages
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, struct.error) as error:
        LOG.info('Using FFprobe language tags: %s', error)
    return {}


# Determine whether a title-only Matroska edit can use the native editor.
def mkv_title_edit_tools(source, movie, extension, aac_actions, alac_tracks):
    if (extension != '.mkv' or any(aac_actions.values()) or alac_tracks
            or 'matroska' not in movie['format']['format_name'].split(',')
            or not can_replace_source(source)):
        return None
    try:
        return tool('mkvmerge'), tool('mkvpropedit')
    except RuntimeError as error:
        LOG.info('Editing the existing MKV is unavailable: %s', error)
        return None


# Capture a file identity and timestamps for a last-minute replacement check.
def file_revision(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink


# Require a writable regular file without symbolic or additional hard links.
def can_replace_source(path):
    return (not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1
            and os.access(path, os.W_OK) and os.access(path.parent, os.W_OK))


# Check the source container before offering to keep the original file path.
def same_container(movie, extension):
    formats = movie['format']['format_name'].split(',')
    if extension == '.mkv':
        return 'matroska' in formats
    if 'mp4' not in formats:
        return False
    quicktime = movie['format'].get('tags', {}).get('major_brand') == 'qt  '
    return extension == ('.mov' if quicktime else '.mp4')


# Install a verified staged file only after confirming the source revision.
def replace_verified_source(staged, source, revision):
    if not can_replace_source(source) or file_revision(source) != revision:
        raise RuntimeError('The source changed during verification. The staged file was discarded.')
    # The new file takes the old one's permissions, flags, Finder tags and comments.
    library.copy_file_attributes(source, staged)
    os.replace(staged, source)


# Stage track title changes in the MP4 index and verify the media payload before swapping.
def edit_mp4_titles(source, before, revision, auto_titles=True):
    if file_revision(source) != revision:
        raise RuntimeError('The source changed after it was opened.')
    languages = source_title_languages(source, before)
    auto_titles = title_types(auto_titles)
    video_titles = video_track_titles(source, before) if 'video' in auto_titles else {}
    chapters = chapter_index_streams(source, before)
    expected = deepcopy(before)
    names = {}
    for stream in expected['streams']:
        if stream['index'] in chapters:
            continue
        title = video_titles.get(stream['index'])
        if stream['codec_type'] in (auto_titles & {'audio', 'subtitle'}):
            title = auto_track_title(stream, stream, None, languages.get(stream['index']))
        if not title:
            continue
        tags = stream.setdefault('tags', {})
        if tags.get('handler_name') == title and tags.get('name') == title:
            continue
        if not stream.get('id'):
            raise ValueError('The MP4 track ID is missing.')
        names[int(stream['id'], 0)] = title
        tags.update(handler_name=title, name=title)
    if not names:
        return f'{source.name} already has the requested titles.'
    with job_control.staging('.remux-titles-', source.parent) as folder:
        staged = Path(folder, source.name)
        run('/bin/cp', '-cp', str(source), str(staged))
        library.write_mp4_track_names(staged, names)
        # D-122: with the setting on, the staged copy is made web-optimised (room checked, the original untouched).
        optimise_layout(staged, progress)
        after = probe(staged)
        for movie in (expected, after):
            for key in ('filename', 'size', 'bit_rate'):
                movie['format'].pop(key, None)
        library.verify_media_boxes(source, staged)
        if expected != after or library.mp4_fallbacks(source) != library.mp4_fallbacks(staged):
            raise RuntimeError('The MP4 title edit failed track or metadata verification.')
        replace_verified_source(staged, source, revision)
    return f'Updated track titles in {source.name}.'


def edit_mkv_titles(source, before, revision, merge_tool, edit_tool, auto_titles=True):
    """Verify a staged metadata edit before putting it at the original path."""
    # Read Matroska container and track properties while excluding the path being probed.
    def identify(path):
        result = json.loads(run(merge_tool, '-J', str(path)))
        result.pop('file_name', None)
        return result

    if file_revision(source) != revision:
        raise RuntimeError('The source changed after it was opened. Open it again before editing.')
    identified = identify(source)
    container = identified['container']
    if container['type'] != 'Matroska' or not container['supported']:
        raise RuntimeError('MKVToolNix could not confirm a supported Matroska file.')
    streams = [stream for stream in before['streams'] if stream['codec_type'] != 'attachment'
               and not stream.get('disposition', {}).get('attached_pic')]
    tracks = identified['tracks']
    kinds = {'video': 'video', 'audio': 'audio', 'subtitles': 'subtitle', 'buttons': 'data'}
    if [kinds.get(track['type']) for track in tracks] != [stream['codec_type'] for stream in streams]:
        raise RuntimeError('Could not match MKVToolNix and FFprobe tracks safely.')
    expected = deepcopy(before)
    edits = []
    renamed_indices = set()
    renamed_uids = set()
    auto_titles = title_types(auto_titles)
    video_titles = video_track_titles(source, before) if 'video' in auto_titles else {}
    uids = [track['properties'].get('uid') for track in tracks]
    if not all(uids) or len(set(uids)) != len(uids):
        raise RuntimeError('The MKV track identifiers are missing or ambiguous.')
    for stream, track, uid in zip(streams, tracks, uids):
        props = track['properties']
        title = video_titles.get(stream['index'])
        if stream['codec_type'] in (auto_titles & {'audio', 'subtitle'}):
            title = auto_track_title(stream, stream, None, props.get('language_ietf'))
        if not title:
            continue
        title = unicodedata.normalize('NFC', title)
        if all(title == unicodedata.normalize('NFC', old or '')
               for old in (props.get('track_name'), user_tags(stream).get('title'))):
            continue
        edits.extend(('--edit', f'track:={uid}', '--set', f'name={title}'))
        renamed_indices.add(stream['index'])
        renamed_uids.add(uid)
        props['track_name'] = title
        tags = expected['streams'][stream['index']].setdefault('tags', {})
        for key in list(tags):
            if key.lower() == 'title':
                del tags[key]
        tags['title'] = title
    if not edits:
        return 'The MKV already has the requested titles.'
    progress('Updating MKV track titles in a temporary copy…')
    with job_control.staging('.remux-titles-', source.parent) as folder:
        staged = Path(folder, source.name)
        run('/bin/cp', '-cp', str(source), str(staged))
        run(edit_tool, str(staged), *edits)
        progress('Checking MKV titles, track offsets, chapters and compressed packets…')
        after = probe(staged)
        # The location, byte size and derived overall bitrate can change after editing headers.
        for movie in (expected, after):
            for key in ('filename', 'size', 'bit_rate'):
                movie['format'].pop(key, None)
            for stream in movie['streams']:
                stream['tags'] = {k.lower(): v for k, v in stream.get('tags', {}).items()}
                if stream['index'] in renamed_indices and 'title' in stream['tags']:
                    stream['tags']['title'] = unicodedata.normalize('NFC', stream['tags']['title'])
        edited = identify(staged)
        for result in (identified, edited):
            for track in result['tracks']:
                props = track['properties']
                if props.get('uid') in renamed_uids and 'track_name' in props:
                    props['track_name'] = unicodedata.normalize('NFC', props['track_name'])
        if expected != after or identified != edited or packet_hashes(source) != packet_hashes(staged):
            raise RuntimeError('The edited MKV failed verification. The source has been kept.')
        replace_verified_source(staged, source, revision)
    return f'Updated track titles in {source.name}.'


# Exclude attached still images from video operations.
def is_motion_video(stream):
    return stream['codec_type'] == 'video' and not stream.get('disposition', {}).get('attached_pic')


# Classify display resolution using both edges so ordinary cinema crops keep their tier.
def video_resolution_label(width, height):
    # Recognize widescreen crops by their width and portrait video by its short edge.
    width, height = max(width, height), min(width, height)
    for tier_width, tier_height, label in (
        (7680, 4320, '8K UHD'), (3840, 2160, '4K UHD'), (2560, 1440, '1440p QHD'),
        (1920, 1080, '1080p Full HD'), (1280, 720, '720p HD'),
    ):
        if (width >= tier_width and height >= tier_height * 0.65) or height == tier_height:
            return label
    if width <= 1024 and height <= 576:
        return 'SD'
    return f'{height}p'


# Build a title from the picture resolution and verified HDR formats.
def video_track_title(stream, frames):
    width, height = stream.get('width', 0), stream.get('height', 0)
    if not width or not height:
        return None
    sources = [stream, *frames]
    side_data = [item for source in sources for item in source.get('side_data_list', [])]
    names = [item.get('side_data_type', '').casefold() for item in side_data]
    transfers = {source.get('color_transfer') for source in sources}
    dolby_vision = any('dovi' in name or 'dolby vision' in name for name in names)
    hdr10_plus = any('hdr10+' in name or '2094-40' in name for name in names)
    hlg = 'arib-std-b67' in transfers or any(item.get('dv_bl_signal_compatibility_id') == 4 for item in side_data)
    pq = 'smpte2084' in transfers
    hdr_base = any(item.get('dv_bl_signal_compatibility_id') in {1, 6}
                   or item.get('dv_profile') == 7 for item in side_data)
    variants = []
    if dolby_vision:
        variants.append('Dolby Vision')
    if hdr10_plus:
        variants.append('HDR10+')
    elif hdr_base or (pq and not dolby_vision):
        variants.append('HDR')
    if hlg:
        variants.append('HLG')
    stereo = stereo_video.stereo_data(stream)
    mode = stereo_video.stereo_mode(stream)
    if (stereo_video.is_multiview(stream) or (mode and mode != 'mono')
            or (stereo and stereo.get('type') not in ('2D', '2d') and mode != 'mono')):
        variants.append('3D')
    resolution = video_resolution_label(width, height)
    return f'{resolution} ({" / ".join(variants)})' if variants else resolution


VIDEO_FRAME_CODECS = {'hevc', 'av1', 'vp9', 'h264'}


def sample_video_frames(path, index, count, timeout=None):
    """Return ffprobe frame data (transfer and side data) for the first frames of one video stream."""
    try:
        output = run_with_timeout(
            tool('ffprobe'), '-v', 'error', '-select_streams', str(index),
            '-read_intervals', f'%+#{count}', '-show_frames',
            '-show_entries', 'frame=color_transfer:frame_side_data',
            '-of', 'json', str(path), timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Sampling video track {index + 1} timed out.') from error
    return json.loads(output).get('frames', [])


# Limit an external probe so it cannot block inspection indefinitely.
def run_with_timeout(*args, timeout=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise command_failure(args[0], result.returncode, result.stderr)
    return result.stdout


# Inspect each playable video stream before generating its proposed title.
def video_track_titles(path, movie):
    titles = {}
    for stream in movie['streams']:
        if not is_motion_video(stream):
            continue
        frames = []
        if stream.get('codec_name') in VIDEO_FRAME_CODECS:
            try:
                frames = sample_video_frames(path, stream['index'], 120)
            except (RuntimeError, ValueError) as error:
                LOG.info('Using stream metadata for video track %s: %s', stream['index'] + 1, error)
        titles[stream['index']] = video_track_title(stream, frames)
    return titles


def analyze_movie_hdr(path, movie):
    """Analyse the HDR content of every motion video stream: {stream index: analysis dict}."""
    videos = video_track_streams(movie)
    signals = {}
    if same_container(movie, '.mkv'):
        try:
            found = stereo_video.mkv_video_signals(path)
            if len(found) == len(videos):
                signals = {stream['index']: signal for stream, signal in zip(videos, found)}
        except (OSError, ValueError) as error:
            LOG.info('Could not read Matroska video signals: %s', error)
    results = {}
    for stream in movie['streams']:
        if not is_motion_video(stream):
            continue
        frames, complete = [], False
        if stream.get('codec_name') in VIDEO_FRAME_CODECS:
            try:
                frames = sample_video_frames(path, stream['index'], hdr_metadata.HDR_SAMPLE_FRAMES, timeout=60)
                complete = True
            except (RuntimeError, ValueError, OSError) as error:
                LOG.info('HDR scan of video track %s used stream metadata only: %s', stream['index'] + 1, error)
        analysis = hdr_metadata.analyze_stream(stream, frames, complete)
        analysis['track'] = stream['index'] + 1
        blocker = hdr_metadata.stream_blocker(stream, movie, signals.get(stream['index']))
        analysis['blocker'] = blocker
        analysis['eligible'], analysis['reasons'] = hdr_metadata.eligibility(analysis, blocker)
        results[stream['index']] = analysis
    return results


# Make labels readable while preserving established codec and regional spellings.
def title_case_track_label(label):
    minor_words = {'a', 'an', 'and', 'at', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with',
                   'da', 'das', 'de', 'del', 'do', 'dos', 'du', 'et', 'y'}

    # Uppercase the first letter without changing established spellings in the rest of the label.
    def capitalize(match):
        word = match[0]
        if word.startswith('[') or not word.islower():
            return word
        if word in minor_words and match.start() > 0 and match.end() < len(label):
            return word
        return word[0].title() + word[1:]

    return re.sub(r"\[[^\]]*\]|\w[\w\u0300-\u036f’']*", capitalize, label)


# Name the speaker arrangement where the channel count alone is ambiguous.
def audio_title_layout(stream):
    layout = stream.get('channel_layout')
    if layout == 'stereo':
        return ''
    if layout == 'mono' or stream.get('channels') == 1:
        return 'Mono'
    surround = re.fullmatch(r'([57]\.[01])(?:\(([^)]+)\))?', layout or '')
    if surround:
        count, placement = surround.groups()
        return f'{count} Surround ({placement})' if placement else f'{count} Surround'
    return layout or f'{stream.get("channels", "?")} channels'


# Generate a track label while preserving the language, format and playback role.
def auto_track_title(source, stream, encoded_codec, extended_language=None):
    language, roles = audio_language_and_role(source)
    tags = user_tags(source)
    parts = [language_display_name(extended_language or tags.get('language_ietf') or language)]
    codec = stream.get('codec_name', 'unknown')
    if source['codec_type'] == 'audio':
        if roles and not encoded_codec:
            return None
        labels = {'ac3': 'Dolby Digital', 'eac3': 'Dolby Digital Plus', 'truehd': 'Dolby TrueHD'}
        profile = source.get('profile') or ''
        label = labels.get(codec, codec.upper())
        if not encoded_codec and codec == 'dts' and profile:
            label = profile
        if not encoded_codec:
            description = ' '.join((profile, tags.get('title', ''), tags.get('handler_name', '')))
            if codec in {'truehd', 'eac3'} and re.search(r'\batmos\b', description, re.I):
                label += ' with Dolby Atmos'
            elif codec in {'ac3', 'eac3'} and re.search(r'\bdolby surround ex\b', description, re.I):
                label += ' with Dolby Surround EX'
            elif codec in {'ac3', 'eac3', 'aac'}:
                matrix = re.search(r'\bdolby pro\s*logic\s*(iiz|iix|ii)\b', description, re.I)
                if matrix:
                    variant = {'ii': 'II', 'iix': 'IIx', 'iiz': 'IIz'}[matrix.group(1).lower()]
                    label += f' with Dolby Pro Logic {variant}'
        layout = '' if not encoded_codec and is_spatial_audio(source) else audio_title_layout(stream)
        parts.append(f'{label} {layout}' if layout else label)
        if encoded_codec and stream['channels'] < source['channels']:
            parts.append('Downmix')
        # A name that says Auro-3D is how the app, and others, recognise such a track.
        if keeps_auro_name(source, encoded_codec):
            parts.append(AURO_LABEL)
        for role, title in ROLE_TITLES:
            if role in roles and title not in parts:
                parts.append(title)
    else:
        flags = source.get('disposition', {})
        label = ' '.join(tags.get(key, '') for key in ('title', 'handler_name'))
        caption_format = {'c608': 'CEA-608', 'c708': 'CEA-708'}.get(stream.get('codec_tag_string'))
        caption_format = caption_format or {'eia_608': 'CEA-608', 'eia_708': 'CEA-708'}.get(codec)
        if caption_format:
            parts.append(caption_format)
        if flags.get('hearing_impaired') or re.search(r'\bSDH\b', label, re.I):
            parts.append('SDH')
        if flags.get('forced') or re.search(r'\bforced\b', label, re.I):
            parts.append('Forced')
        if re.search(r'\bsing[\s-]*along\b|\bchant\b', label, re.I):
            parts.append('Sing-Along')
    return ' · '.join(title_case_track_label(part) for part in parts)


# Classify codecs by their role in a QuickTime fallback relationship.
def audio_fallback_kind(track):
    codec = track.get('codec_name')
    profile = (track.get('profile') or '').casefold()
    if codec == 'eac3' and 'atmos' in profile:
        return 'eac3_atmos'
    if codec == 'dts' and profile.startswith('dts-hd'):
        return 'dts_hd'
    return codec


# Map verified companion choices to fallback links and retain supported existing references.
def plan_mp4_fallbacks(source, before, planned, streams, confirm, languages=None):
    audio = {i: stream for i, stream in enumerate(streams) if stream['codec_type'] == 'audio'}
    originals = {track['index']: i for i, (track, codec, replace) in enumerate(planned)
                 if i in audio and (not codec or (codec == 'alac' and replace))}
    roles = {i: audio_language_and_role(planned[i][0]) for i in audio}
    rules = {'truehd': 'eac3_atmos', 'dts_hd': 'alac', 'flac': 'alac', 'alac': 'aac',
             'ac3': 'aac', 'dts': 'aac', 'eac3': 'aac', 'eac3_atmos': 'alac'}
    links = {}
    suggestions = {}
    for index, track in audio.items():
        codec = rules.get(audio_fallback_kind(track))
        if not codec:
            continue
        candidates = [other for other, target in audio.items() if other != index and roles[other] == roles[index]
                      and audio_fallback_kind(target) == codec
                      and (not planned[other][1] or planned[other][0]['index'] == planned[index][0]['index'])]
        companions = [other for other in candidates if planned[other][1]]
        if companions:
            links[index] = companions[0]
            continue
        for field in ('channel_layout', 'channels'):
            value = track.get(field)
            matches = [other for other in candidates if value and audio[other].get(field) == value]
            if matches:
                candidates = matches
        if len(candidates) == 1 and roles[index][0] != 'und':
            suggestions[index] = candidates[0]
        if codec == 'aac' and index not in suggestions and confirm:
            group = companion_source_group(planned[index][0], languages)
            equivalent_layouts = {'5.0(side)': '5.0', '5.1(side)': '5.1'}
            layout = track.get('channel_layout')
            compatible = [other for other, target in audio.items() if planned[other][1] == 'aac'
                          and companion_source_group(planned[other][0], languages) == group and group[2] is None
                          and layout and target.get('channels') == track.get('channels')
                          and equivalent_layouts.get(layout, layout) == equivalent_layouts.get(
                              target.get('channel_layout'), target.get('channel_layout'))]
            if len(compatible) == 1:
                suggestions[index] = compatible[0]

    existing = {}
    if 'mov' in before['format']['format_name'].split(','):
        existing, _ = library.mp4_fallbacks(source)
        ids = {int(track['id'], 0): originals[track['index']] for track in before['streams']
               if track['index'] in originals and track.get('id')}
        for owner, target in existing.items():
            left, right = ids.get(owner), ids.get(target)
            if left is not None and right is not None and roles[left] == roles[right] and left != right:
                links.setdefault(left, right)
    suggestions = {left: right for left, right in suggestions.items() if left not in links}
    if suggestions and confirm and confirm(suggestions, streams):
        links.update(suggestions)

    own_aac = {originals[track['index']]: index for index, (track, codec, _) in enumerate(planned)
               if codec == 'aac' and track['index'] in originals}
    claimed = set()
    for owner, companion in own_aac.items():
        chain = {owner}
        node = owner
        while node in links:
            target = links[node]
            if target == companion:
                break
            if target in claimed or target in own_aac or target in chain:
                node, chain = owner, {owner}
                break
            node = target
            chain.add(node)
        links[node] = companion
        claimed.update(chain)
    for owner in links:
        visited = set()
        node = owner
        while node in links:
            if node in visited:
                raise ValueError('The proposed MP4 audio fallbacks contain a circular reference.')
            visited.add(node)
            node = links[node]
    return links, bool(links or existing)


# Ask the user to confirm that suggested fallback pairs contain the same mix.
def confirm_existing_fallbacks(links, streams):
    choices = '\n'.join(f'Track {left + 1} → Track {right + 1} '
                        f'({audio_fallback_kind(streams[left])} → {audio_fallback_kind(streams[right])})'
                        for left, right in links.items())
    return dialog('return button returned of (display dialog (item 1 of argv) '
                  'buttons {"Skip Suggested", "Link Suggested"} default button "Skip Suggested" '
                  'cancel button "Skip Suggested")',
                  f'Link these suggested fallback pairs only if they contain the same mix.\n\n{choices}') == 'Link Suggested'


# Translate supported stream roles into native QuickTime characteristic tags.
def quicktime_track_characteristics(track, authored=()):
    values = set(authored)
    kind = track['codec_type']
    flags = track['disposition']
    if kind not in {'audio', 'video', 'subtitle'}:
        return values
    if flags.get('original'):
        values.add(library.ORIGINAL_TRACK_TAG)
    _, roles = audio_language_and_role(track)
    if not values & {library.MAIN_CONTENT_TAG, library.AUXILIARY_CONTENT_TAG}:
        auxiliary = flags.get('attached_pic') or flags.get('timed_thumbnails') or 'comment' in roles
        values.add(library.AUXILIARY_CONTENT_TAG if auxiliary else library.MAIN_CONTENT_TAG)
    title = ' '.join(user_tags(track).get(key, '') for key in ('title', 'handler_name', 'name'))
    if kind == 'audio':
        if set(roles) & {'visual_impaired', 'descriptions'}:
            values.add(library.AUDIO_DESCRIPTION_TAG)
        if flags.get('dub'):
            values.add(library.DUBBED_TAG)
        if re.search(r'\bvoice[ -]+over translation\b', title, re.I):
            values.add(library.VOICE_OVER_TAG)
        if re.search(r'\b(?:enhances speech intelligibility|dialogue enhancement)\b', title, re.I):
            values.add(library.SPEECH_INTELLIGIBILITY_TAG)
        if re.search(r'\blanguage translation\b', title, re.I):
            values.add(library.TRANSLATION_TAG)
    elif kind == 'subtitle':
        if flags.get('forced'):
            values.add(library.FORCED_SUBTITLES_TAG)
        if flags.get('hearing_impaired'):
            values.update((library.TRANSCRIBES_DIALOG_TAG, library.DESCRIBES_SOUND_TAG))
    return values


# Write links and characteristics to a staged index, then verify the fast-start copy.
# Write regional languages (en-GB) that a remux lost, and prove they read back (F15, #89). MP4 and MOV take them in an
# `elng` box, MKV in its language-IETF field; no packet is touched. planned lists the output's tracks in order, and
# regional maps a source track number to its code. A track whose code cannot be written is said so, not skipped.
def put_back_regional_languages(path, extension, planned, regional, report):
    wanted = {position: regional[original['index']] for position, (original, _, _) in enumerate(planned)
              if regional.get(original['index'])}
    if not wanted:
        return
    streams = probe(path)['streams']
    report(f'Putting back {len(wanted)} regional language(s)…')
    if extension in QUICKTIME_EXTENSIONS:
        updates = {}
        for position, code in wanted.items():
            try:
                _, legacy = editor_language(code)
            except ValueError as error:
                # A code the app cannot map must not stop a copy that used to work: it is logged and left out.
                LOG.warning('The regional language "%s" was left out: %s', code, error)
                report(f'The language "{code}" is not one this app can write, so it was left as FFmpeg wrote it.')
                continue
            written = user_tags(streams[position]).get('language')
            updates[int(streams[position]['id'], 0)] = {
                'language': (code, written if written and len(written) == 3 and written != 'und' else legacy)}
        if not updates:
            return
        library.write_mp4_track_properties(path, updates)
        found = library.mp4_track_properties(path)
        for track_id, change in updates.items():
            held = dict(found[track_id]['language_boxes']).get(b'elng')
            if held is None or held[4:].split(b'\0', 1)[0].decode('ascii') != change['language'][0]:
                raise ValueError('A regional language did not read back after it was written.')
        # Writing the language box can move the index (moov) to the end. optimise_layout puts it at the front once,
        # after the last edit (D-116, #173 point 3).
    elif extension == '.mkv':
        edit = tool('mkvpropedit')
        identified = json.loads(run(tool('mkvmerge'), '-J', str(path)))['tracks']
        for position, code in wanted.items():
            run(edit, str(path), '--edit', f'track:{identified[position]["id"] + 1}', '--set', f'language={code}')
        identified = json.loads(run(tool('mkvmerge'), '-J', str(path)))['tracks']
        if any(identified[position]['properties'].get('language_ietf') != code for position, code in wanted.items()):
            raise ValueError('A regional language did not read back after it was written.')


# AAC copied into MP4 or MOV from another container can come out with a start skip of 1008 samples where the source
# declared 1024 (F18, #92). The edit list is set to the source's own figure and read back. Only tracks copied as they
# were are touched, and only where the edit list is a single plain one.
# The frame length of a copied AAC track and the end padding its last packet declares.
def aac_end_facts(source, track):
    lines = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(track['index']), '-show_entries',
                'packet=pts_time:packet_side_data=discard_padding', '-of', 'compact=p=0', str(source)).splitlines()
    found = re.search(r'discard_padding=(\d+)', lines[-1]) if lines else None
    return sound_frame_length(source, track), int(found[1]) if found else 0


AAC_REPAIR_REASONS = (
    ('staged tail movie index', 'the file\'s index is at the front of the file'),
    ('sample table is not one', 'its timing steps are longer than one frame'),
    ('differs too much', 'its length differs too much from the source'),
    ('edit list', 'its edit list is not a plain one'),
)


def aac_repair_reason(error):
    text = str(error)
    return next((plain for key, plain in AAC_REPAIR_REASONS if key in text), 'its timing is not of a kind that can be checked')


def plain_list(numbers):
    return ', '.join(str(n) for n in numbers)


def repair_aac_start_skips(source, path, planned, report):
    staged = probe(path)['streams']
    fixes, numbers = {}, []
    for position, (original, codec, _) in enumerate(planned):
        if codec or original.get('codec_name') != 'aac' or position >= len(staged):
            continue
        wanted = declared_skip(original, first_packet(source, original))
        written = declared_skip(staged[position], first_packet(path, staged[position]))
        if wanted and written and wanted != written:
            fixes[int(staged[position]['id'], 0)] = (wanted, *aac_end_facts(source, original))
            numbers.append(position + 1)
    if not fixes:
        return
    report(f'Setting the start skip of {len(fixes)} AAC track(s) to what the source declared…')
    try:
        library.write_aac_start_skips(path, fixes)
    except ValueError as error:
        # An edit list that is not a plain one is left as FFmpeg wrote it, and the later checks decide.
        LOG.info('AAC start skip not repaired: %s', error)
        report(f'The start-up setting of AAC track {plain_list(numbers)} was not checked '
               f'in the written file, because {aac_repair_reason(error)}; the sound is as FFmpeg wrote it.')
        return
    staged = probe(path)['streams']
    for position, (original, codec, _) in enumerate(planned):
        if not codec and original.get('codec_name') == 'aac' and int(staged[position]['id'], 0) in fixes:
            if declared_skip(staged[position], first_packet(path, staged[position])) != \
                    fixes[int(staged[position]['id'], 0)][0]:
                raise ValueError('The AAC start skip did not read back after it was written.')


def finish_mp4_fallbacks(partial, links, track_characteristics, update_progress=None,
                         track_metadata=None, commentary=(), languages=None):
    staged = probe(partial)
    ids = {stream['index']: int(stream['id'], 0) for stream in staged['streams'] if stream.get('id')}
    expected = {ids[owner]: ids[target] for owner, target in links.items()}
    library.write_mp4_fallbacks(partial, expected)
    characteristics = {}
    for index, values in track_characteristics.items():
        for value in values:
            characteristics.setdefault(value, set()).add(ids[index])
    for index, entries in (track_metadata or {}).items():
        for key, value in entries.items():
            tag = library.TRACK_METADATA_TAG_PREFIX + f'{key}:{value}'.encode('utf-8')
            characteristics.setdefault(tag, set()).add(ids[index])
    if any(characteristics.values()):
        library.write_mp4_characteristics(partial, characteristics)
    if commentary:
        library.write_commentary_roles(partial, {ids[index] for index in commentary})
    # FFmpeg stores some languages in MOV in an old form that cannot be read back.
    written = {stream['index']: user_tags(stream).get('language') for stream in staged['streams']}
    library.write_mp4_track_properties(partial, {
        ids[index]: {'language': (subtitle_language_aliases().get(code, code), code)}
        for index, code in (languages or {}).items()
        if re.fullmatch(r'[a-z]{3}', code) and code != 'und' and written.get(index) != code})
    # The layout is set once, last, by optimise_layout (D-116).
    optimized = partial
    if update_progress:
        update_progress(1.0)
    if library.mp4_characteristic_ids(optimized, *characteristics) != characteristics:
        raise RuntimeError('MP4 track characteristic tags could not be verified.')
    actual, groups = library.mp4_fallbacks(optimized)
    if actual != expected or any(not groups.get(owner) or groups[owner] != groups.get(target)
                                 for owner, target in expected.items()):
        raise RuntimeError('MP4 fallback references or alternate groups could not be verified.')
    LOG.info('Verified MP4 fallback track IDs: %s.', actual)


# Pick the highest-priority audio track within the original language and role.
def default_audio_index(planned, iamf_tracks):
    originals = [(index, stream) for index, (stream, codec, replace) in enumerate(planned)
                 if stream['codec_type'] == 'audio' and (not codec or replace)]
    if not originals:
        return None
    anchor = next((track for _, track in originals if track.get('disposition', {}).get('default')), None)
    if anchor is None:
        anchor = next((track for _, track in originals if not audio_language_and_role(track)[1]), originals[0][1])
    pool = [(index, track) for index, track in originals
            if audio_language_and_role(track) == audio_language_and_role(anchor)]
    return max(pool, key=lambda entry: (entry[1]['index'] in iamf_tracks or is_spatial_audio(entry[1]),
                                       entry[1].get('channels') or 0,
                                       entry[1].get('disposition', {}).get('default', 0)))[0]


# Return plausible same-program candidates for explicit ALAC replacement review.
def alac_replacement_pairs(movie):
    audio = [stream for stream in movie['streams'] if stream['codec_type'] == 'audio']
    spatial_groups = iamf_track_indices(movie)
    return [(old['index'], donor['index']) for old in audio
            if old.get('codec_name') == 'alac' and not significant_side_data(old)
            and old['index'] not in spatial_groups and not is_spatial_audio(old)
            for donor in audio
            if is_lossless_source(donor) and donor['index'] != old['index']
            and not needs_spatial_render(donor, spatial_groups) and old.get('channel_layout')
            and audio_language_and_role(old) == audio_language_and_role(donor)
            and all(old.get(key) == donor.get(key) for key in ('channel_layout', 'channels', 'sample_rate'))]


# Limit Pro Logic II companion creation to source tracks with known speaker layouts.
def matrix_source(stream, iamf_tracks):
    return (is_lossless_source(stream) and stream.get('channels', 0) > 2 and stream.get('channel_layout')
            and stream.get('sample_rate') in {'32000', '44100', '48000'}
            and not needs_spatial_render(stream, iamf_tracks))


# Normalize equivalent language codes so related subtitles stay together.
@lru_cache(maxsize=1)
def subtitle_language_aliases():
    names = load_language_names(Path(__file__).with_name('language-names.txt'))
    short = {name: code for code, name in names.items() if len(code) == 2}
    return {code: short[name] for code, name in names.items() if len(code) == 3 and name in short}


# Prefer an extended tag to a legacy language code when available.
def subtitle_language_code(track, extended):
    tags = user_tags(track)
    code = (extended.get(track['index']) or tags.get('language_ietf') or tags.get('language')
            or 'und').casefold().replace('_', '-')
    base, separator, suffix = code.partition('-')
    return subtitle_language_aliases().get(base, base) + separator + suffix


# Choose the original audio language used to order subtitle and caption tracks.
def original_audio_language(movie, extended):
    audio = [track for track in movie['streams'] if track['codec_type'] == 'audio']
    original = next((track for track in audio if track.get('disposition', {}).get('original')), None)
    default = next((track for track in audio if track.get('disposition', {}).get('default')), None)
    selected = original or default or next((track for track in audio if not audio_language_and_role(track)[1]), None)
    return subtitle_language_code(selected, extended).split('-')[0] if selected else 'und'


# Order subtitle tracks by language, role and format without changing their contents.
def subtitle_priority(track, original_language, extended, written=None):
    code = subtitle_language_code(track, extended)
    flags = track.get('disposition', {})
    title = ' '.join(user_tags(track).get(key, '') for key in ('title', 'handler_name', 'name'))
    forced = flags.get('forced') or re.search(r'\bforced\b', title, re.I)
    sdh = flags.get('hearing_impaired') or re.search(r'\bSDH\b', title, re.I)
    role = 2 if sdh else 1 if forced else 0
    caption = (written or track).get('codec_tag_string') in {'c608', 'c708'}
    is_original = original_language != 'und' and code.split('-')[0] == original_language
    return (not is_original, '' if is_original else code, role, caption, code)


# Reorder subtitle track headers without moving samples or rewriting track references.
def order_quicktime_subtitles(path, original_language, extended, origins, report):
    movie = probe(path)
    chapters = chapter_index_streams(path, movie)
    tracks = [track for track in movie['streams'] if track['index'] not in chapters
              and (track['codec_type'] == 'subtitle' or track.get('codec_tag_string') in {'c608', 'c708'})]
    # Generate a stable priority key while preserving order among equivalent tracks.
    def order_key(track):
        return subtitle_priority(origins.get(int(track['id'], 0), track), original_language, extended, track)
    current = [int(track['id'], 0) for track in tracks]
    ordered = [int(track['id'], 0) for track in sorted(tracks, key=order_key)]
    if current == ordered:
        return
    report('Ordering subtitle and caption tracks by language and role…')
    library.reorder_mp4_tracks(path, ordered)
    after = probe(path)
    selected = set(ordered)
    observed = [int(track['id'], 0) for track in after['streams']
                if track.get('id') and int(track['id'], 0) in selected]
    if observed != ordered:
        raise RuntimeError('Could not verify the subtitle and caption track order.')


# Order audio companions by preservation and channel count within the planned output.
def sort_planned_audio(planned, targets):
    positions = [index for index, (track, _, _) in enumerate(planned) if track['codec_type'] == 'audio']
    groups = {}
    for index in positions:
        role = audio_language_and_role(planned[index][0])
        groups.setdefault(role, len(groups))

    # Rank the eligible candidates by source quality and their suitability for this companion.
    def priority(index):
        track, encoded, _ = planned[index]
        codec = encoded or track['codec_name']
        lossless = codec in {'alac', 'flac'} if encoded else is_lossless_source(track)
        channels = targets.get(index, track).get('channels') or 0
        companion = bool(encoded) or codec == 'alac' or codec == 'aac'
        return (not lossless, -channels, groups[audio_language_and_role(track)], companion)

    order = list(range(len(planned)))
    for position, index in zip(positions, sorted(positions, key=priority)):
        order[position] = index
    return [planned[index] for index in order], {
        output: targets[index] for output, index in enumerate(order) if index in targets
    }


# Check the language, role and format parameters of a possible AAC companion.
def aac_companion_matches(track, streams, target):
    # Match the layout the encoder actually writes after a label change,
    # while keeping a lower-channel mix separate from the original.
    if target['channels'] != track.get('channels'):
        return []
    candidate = dict(track, channel_layout=target['layout'])
    return possible_audio_matches(candidate, streams, 'aac')


# Find plausible equivalent tracks for review without assuming they contain the same mix.
def possible_audio_matches(track, streams, codec):
    layout = track.get('channel_layout')
    if not layout:
        return []
    language_role = audio_language_and_role(track)
    return [str(stream['index'] + 1) for stream in streams if stream.get('codec_name') == codec
            and all(stream.get(field) == track.get(field) for field in ('channels', 'channel_layout'))
            and audio_language_and_role(stream) == language_role]


AAC_ENCODER_NAMES = {'libfdk_aac': 'Fraunhofer FDK AAC', 'aac_at': 'Apple AudioToolbox AAC'}


# Read the selected AAC backend from the app’s worker environment.
def preferred_aac_encoder():
    return 'aac_at' if os.environ.get('MEEDYA_AAC_ENCODER') == 'aac_at' else 'libfdk_aac'


# Return the preferred available AAC encoder and its supported layouts.
def selected_aac_encoder():
    return available_aac_encoder(preferred_aac_encoder(), fdk_vbr_mode())


# Locate a usable AAC backend and check its advertised encoder capabilities.
@lru_cache(maxsize=10)
def available_aac_encoder(preferred, mode):
    failures = []
    for encoder in (preferred, *(name for name in AAC_ENCODER_NAMES if name != preferred)):
        try:
            ffmpeg = fdk_ffmpeg() if encoder == 'libfdk_aac' else tool('ffmpeg')
            layouts = encoder_layouts(encoder, ffmpeg)
            if 'stereo' in layouts and highest_aac_rate(ffmpeg, encoder, 48000, 'stereo', 's16', mode):
                return ffmpeg, encoder, layouts
            reason = 'The stereo AAC-LC encoding check failed.'
        except (OSError, RuntimeError) as error:
            reason = str(error)
        failures.append(f'{AAC_ENCODER_NAMES[encoder]}: {reason}')
        LOG.info('%s', failures[-1])
    raise RuntimeError('No usable AAC encoder. ' + ' '.join(failures))


# Build arguments for the chosen AAC backend and quality mode.
def aac_encoder_args(encoder, stream, mode):
    args = (f'-c:{stream}', encoder)
    if encoder == 'libfdk_aac':
        return args + (f'-profile:{stream}', 'aac_low', f'-vbr:{stream}', mode)
    return args + (f'-aac_at_mode:{stream}', 'vbr', f'-q:{stream}', '9')


# Normalize the encoder’s published channel layout options.
def encoder_layouts(encoder, ffmpeg=None):
    help_text = run(ffmpeg or tool('ffmpeg'), '-hide_banner', '-h', f'encoder={encoder}')
    if f'Encoder {encoder} [' not in help_text:
        raise RuntimeError(f'The current FFmpeg build does not provide the {encoder} encoder.')
    match = re.search(r'^\s*Supported channel layouts:[ \t]*(.+)$', help_text, re.M)
    return set(match.group(1).split()) if match else set()


# Select the highest supported AAC sample rate within the allowed source limits.
@lru_cache(maxsize=32)
def highest_aac_rate(ffmpeg, encoder, maximum, layout, sample_format, mode):
    rates = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050,
             16000, 12000, 11025, 8000, 7350)
    for rate in rates:
        if rate > maximum:
            continue
        result = subprocess.run((ffmpeg, '-v', 'error', '-nostdin', '-f', 'lavfi',
                                 '-i', f'anullsrc=r={rate}:cl={layout}', '-t', '0.08',
                                 *aac_encoder_args(encoder, 'a', mode),
                                 '-sample_fmt', sample_format, '-ar', str(rate), '-f', 'null', '-'),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not result.returncode:
            return rate
    return None


# Check whether the current toolchain can decode a source codec.
@lru_cache(maxsize=8)
def has_ffmpeg_decoder(codec):
    decoders = run(tool('ffmpeg'), '-hide_banner', '-decoders')
    return bool(re.search(rf'^\s*A[.A-Z]+\s+{re.escape(codec)}(?:\s|$)', decoders, re.M))


# Choose a target AAC rate that respects source and encoder limits.
def aac_rate(maximum, layout, sample_format):
    ffmpeg, encoder, _ = selected_aac_encoder()
    return highest_aac_rate(ffmpeg, encoder, maximum, layout, sample_format, fdk_vbr_mode())


# What a lossless copy does when ALAC cannot hold a track's speakers (D-109, setting "When ALAC cannot hold the
# speakers"). The first is the default and is used when a job does not name one.
SPEAKER_FALLBACKS = ('flac-and-alac-wide', 'flac', 'alac-wide', 'alac-downmix', 'skip')
DEFAULT_SPEAKER_FALLBACK = SPEAKER_FALLBACKS[0]
# The choices that give an ALAC companion marked 7.1 wide, and the choices that add a FLAC copy with the same speakers.
WIDE_FALLBACKS = frozenset({'flac-and-alac-wide', 'alac-wide'})
FLAC_FALLBACKS = frozenset({'flac-and-alac-wide', 'flac'})
# ALAC's only 8-channel layout is 7.1 wide: an extra pair at the front and no rear pair. A 7.1 mix keeps all eight
# channels when its side surrounds take the two extra front places and its rear pair takes the back places.
WIDE_MAP = 'channelmap=map=FL-FL|FR-FR|FC-FC|LFE-LFE|BL-BL|BR-BR|SL-FLC|SR-FRC:channel_layout=7.1(wide)'
WIDE_CHANGE = ('Speaker labels: 7.1 → 7.1 wide. Every channel is kept; side surrounds play from the front on Apple '
               'players.')


# A size in words that never rounds a small file down to nothing: gigabytes from 1 GB, else megabytes.
def size_words(count):
    return f'{count / 1e9:.1f} GB' if count >= 1e9 else f'{max(1, round(count / 1e6))} MB'


# Refuse before writing when the free space beside the destination is below the copy plus the most its lossless
# companions can take, plus 5% (#219, D-109). Only files that get a lossless companion are checked.
def refuse_without_space_for_companions(source, destination, movie, planned, targets):
    extra = sum(companion_upper_bytes(stream, targets[index], movie)
                for index, (stream, codec, _) in enumerate(planned) if codec in {'alac', 'flac'})
    if not extra:
        return
    needed = int((Path(source).stat().st_size + extra) * 1.05)
    free = shutil.disk_usage(Path(destination).parent).free
    if free < needed:
        raise RuntimeError(f'Not enough free space beside the destination: about {size_words(needed)} is needed '
                           f'(the copy plus up to {size_words(extra)} of lossless sound); {size_words(free)} is free.')


# Plan companion rate, layout and depth and identify changes requiring approval. speaker_fallback names what an ALAC
# companion of a 7.1 track does (D-109): the choices in WIDE_FALLBACKS keep all eight channels in ALAC's 7.1 wide
# layout; any other value, or none, leaves today's rules (a downmix that needs approval).
def companion_parameters(track, codec, layouts, speaker_fallback=None):
    layout = track.get('channel_layout')
    if not layout:
        return None, 'The source channel layout is unknown. A verified companion requires a known layout.'
    rate = int(track.get('sample_rate') or 0)
    if not rate:
        return None, 'The source sample rate is unknown.'
    channels = track.get('channels') or 0
    if not channels:
        return None, 'The source channel count is unknown.'
    source_depth = int(track.get('bits_per_raw_sample') or track.get('bits_per_sample') or 0)
    if not source_depth:
        source_depth = {'u8': 8, 'u8p': 8, 's16': 16, 's16p': 16}.get(track.get('sample_fmt'), 0)
    changes = []
    filters = []
    apple_encoder = None
    original_layout, original_channels = layout, channels
    audio_toolbox = codec == 'aac' and selected_aac_encoder()[1] == 'aac_at'
    if audio_toolbox:
        # AudioToolbox can label the wide front pair as rear speakers.
        layouts = layouts - {'7.1(wide)'}
    wide = (codec == 'alac' and layout == '7.1' and channels == 8 and speaker_fallback in WIDE_FALLBACKS
            and '7.1(wide)' in layouts)
    if wide:
        filters.append(WIDE_MAP)
        layout = '7.1(wide)'
    elif layouts and layout not in layouts:
        # These pairs differ only in where the two surround channels are labelled.
        aliases = {'5.1(side)': '5.1', '5.1': '5.1(side)', '5.0(side)': '5.0', '5.0': '5.0(side)'}
        alias = aliases.get(layout)
        if alias in layouts:
            src_left, dst_left = ('SL', 'BL') if '(side)' in layout else ('BL', 'SL')
            src_right, dst_right = ('SR', 'BR') if '(side)' in layout else ('BR', 'SR')
            mapping = ['FL-FL', 'FR-FR', 'FC-FC']
            if channels == 6:
                mapping.append('LFE-LFE')
            mapping.extend((f'{src_left}-{dst_left}', f'{src_right}-{dst_right}'))
            filters.append(f'channelmap=map={"|".join(mapping)}:channel_layout={alias}')
            layout = alias
        else:
            standard = (('5.1(side)', 6), ('5.1', 6), ('5.0(side)', 5), ('5.0', 5),
                        ('4.0', 4), ('3.0', 3), ('stereo', 2), ('mono', 1))
            target = next(((name, count) for name, count in standard if count < channels and name in layouts), None)
            if target is None:
                return None, f'The installed {codec.upper()} encoder has no verified fallback for {layout}.'
            target_layout, target_channels = target
            # Explicitly select the mix so ALAC can be compared with the same rendered PCM.
            filters.append(f'aresample=out_chlayout={target_layout}:osf=s32p')
            layout, channels = target_layout, target_channels
    if codec == 'aac':
        depth = 8 if audio_toolbox and 0 < source_depth < 16 else 16
        sample_format = 'u8' if depth == 8 else 's16'
        supported_rate = aac_rate(rate, layout, sample_format)
        encoder_name = AAC_ENCODER_NAMES[selected_aac_encoder()[1]]
        if supported_rate is None:
            return None, f'{encoder_name} could not encode {layout} at a supported rate at or below {rate} Hz.'
        if audio_toolbox:
            layout = {'5.0(side)': '5.0', '5.1(side)': '5.1', '6.0': 'hexagonal',
                      '6.1': '6.1(back)'}.get(layout, layout)
        if supported_rate != rate:
            changes.append(f'Sample rate: {rate} → {supported_rate} Hz.')
            rate = supported_rate
        if source_depth > depth:
            changes.append(f'{encoder_name} input precision: {source_depth} → {depth} bits before lossy AAC encoding.')
    elif codec == 'flac':
        if source_depth not in (16, 24):
            return None, 'FLAC companions currently require a known 16- or 24-bit source.'
        if channels > 8:
            return None, 'FLAC supports at most eight channels.'
        depth = source_depth
        sample_format = 's16' if depth == 16 else 's32'
    else:
        if source_depth < 16:
            return None, 'The source bit depth is unknown or below the ALAC encoder’s minimum of 16 bits.'
        # Apple's encoder drops the rear pair of eight channels, so it is never used above six (D-109).
        if (20 <= source_depth < 24 or source_depth >= 32) and channels <= 6 and has_ffmpeg_decoder('alac_at'):
            apple_encoder = find_tool('afconvert', ('/usr/bin',))
        # A 20-bit 7.1 source goes to the wide layout as 24-bit, which holds every sample (#220); reducing it to 16 bits
        # would need an approval the queue never gives.
        depth = ((32 if source_depth >= 32 else 20) if apple_encoder
                 else (24 if source_depth >= 24 or wide and source_depth > 16 else 16))
        if depth < source_depth:
            changes.append(f'Bit depth: {source_depth} → {depth} bits. Sample precision is reduced.')
            if depth == 20:
                filters.append('aeval=exprs=floor(val(ch)*524288)/524288:channel_layout=same')
        sample_format = 's16p' if depth == 16 else 's32p'
        if channels < original_channels and depth == 24 and not apple_encoder:
            # A mix has samples finer than 24 bits, which ALAC would cut off differently from the check's own
            # reading. Cutting them here, in the filter, makes the source and the copy decode to the same samples.
            filters.append('aeval=exprs=floor(val(ch)*8388608)/8388608:channel_layout=same')
    if channels < original_channels:
        changes.insert(0, f'Downmix: {original_layout} ({original_channels} channels) → {layout} ({channels} channels).')
    elif wide:
        changes.insert(0, WIDE_CHANGE)
    elif layout != original_layout:
        changes.insert(0, f'Speaker labels: {original_layout} → {layout}. Every channel is kept.')
    return {'layout': layout, 'channels': channels, 'rate': rate, 'depth': depth, 'sample_format': sample_format,
            'filter': ','.join(filters), 'depth_reduced': bool(source_depth > depth), 'changes': tuple(changes),
            'apple_encoder': apple_encoder}, None


# Offer ALAC companions with explicit approval for any playback parameter change.
def choose_alac(source, output_extension, approved_audio_changes=None, codec='alac'):
    movie = probe(source)
    streams = [stream for stream in movie['streams'] if stream['codec_type'] == 'audio']
    iamf_tracks = iamf_track_indices(movie)
    candidates = [track for track in streams if is_lossless_source(track)
                  and track.get('codec_name') != codec
                  and not needs_spatial_render(track, iamf_tracks)]
    tracks = set()
    if not candidates:
        return tracks
    label_codec = codec.upper()
    layouts = optional_encoder_layouts(codec, label_codec)
    if layouts is None:
        return None
    if not layouts:
        return tracks
    for track in candidates:
        target, reason = companion_parameters(track, codec, layouts)
        if reason:
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Continue"} default button "Continue" cancel button "Cancel")',
                      f'Track {track["index"] + 1} · {label_codec} unavailable\n\n{reason}\n\n'
                      'The original track will be kept.') is None:
                return None
            continue
        # Only a copy that changes something needs the track examined: an exact one keeps Auro-3D.
        if auro_copy_blocker(track, codec, target):
            detect_auro(Path(source).name, source, movie, [track])
            if holds_auro(track):
                progress(auro_copy_blocker(track, codec, target))
                continue
        matches = possible_audio_matches(track, streams, codec)
        evidence = (f'Possible existing {label_codec} companions ({", ".join(matches)}). Check that the mix is the same.\n\n'
                    if matches else '')
        if target['changes']:
            evidence += '\n'.join(target['changes']) + '\n\n'
        label = track.get('profile') or track['codec_name'].upper()
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        f'buttons {{"Cancel", "Skip Track", "Add {label_codec}"}} '
                        'default button "Skip Track" cancel button "Cancel")',
                        f'Track {track["index"] + 1} · {label}\n\n{evidence}'
                        f'Add a {label_codec} companion to the new {output_extension[1:].upper()}? '
                        f'{target["layout"]}, {target["rate"]} Hz, {target["depth"]}-bit. '
                        'The original track will be kept. The companion carries decoded audio samples. '
                        'Any object or spatial metadata stays with the original.')
        if choice is None:
            return None
        if choice == f'Add {label_codec}':
            tracks.add(track['index'])
            if approved_audio_changes is not None and target['changes']:
                approved_audio_changes[(track['index'], codec)] = target
    return tracks


# Offer AAC fallback creation while retaining sources with special playback instructions.
def choose_aac(source, output_extension='.mp4', approved_audio_changes=None):
    output_format = output_extension[1:].upper()
    movie = probe(source)
    streams = [s for s in movie['streams'] if s['codec_type'] == 'audio']
    iamf_tracks = iamf_track_indices(movie)
    actions = {}
    layouts = None
    for track in streams:
        if track.get('codec_name') == 'aac':
            continue
        tags = user_tags(track)
        number = track['index'] + 1
        if needs_spatial_render(track, iamf_tracks):
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Keep Original"} default button "Keep Original" cancel button "Cancel")',
                      f'Track {number} needs a spatial render to create an AAC companion. '
                      'This workflow can only keep the original track.') is None:
                return None
            continue
        if track.get('codec_name') in {'apple_apac', 'ac4'} and not has_ffmpeg_decoder(track['codec_name']):
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Keep Original"} default button "Keep Original" cancel button "Cancel")',
                      f'Track {number} · The current FFmpeg has no {track["codec_name"]} decoder. '
                      'The original track will be kept without an AAC companion.') is None:
                return None
            continue
        spatial = is_spatial_audio(track)
        lossless = is_lossless_source(track)
        if lossless:
            detect_auro(Path(source).name, source, movie, [track])
        if holds_auro(track):
            progress(f'Track {number} {auro_reason(track)}, and no lossy copy can hold Auro-3D. The original track '
                     f'is kept without an AAC copy.{auro_setting_way(track)}')
            continue
        if layouts is None:
            layouts = optional_encoder_layouts('aac', 'AAC')
            if layouts is None:
                return None
            if not layouts:
                return actions
        target, reason = companion_parameters(track, 'aac', layouts)
        if reason:
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Continue"} default button "Continue" cancel button "Cancel")',
                      f'Track {number} · AAC unavailable\n\n{reason}\n\nThe original track will be kept.') is None:
                return None
            continue
        matches = possible_audio_matches(track, streams, 'aac') or aac_companion_matches(track, streams, target)
        evidence = ('Possible AAC equivalents: ' + ', '.join(matches) + '. Check that the mix is the same.'
                    if matches else 'No likely AAC equivalent was found.')
        if spatial:
            evidence += '\nThis spatial track will be kept alongside any AAC companion.'
        elif lossless:
            evidence += '\nThis lossless track will be kept alongside any AAC companion.'
        if target['changes']:
            evidence += '\n' + '\n'.join(target['changes']) + '\nThe original track will be kept.'
        result = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Skip Track", "Add AAC"} '
                        'default button (item 2 of argv) cancel button "Cancel")',
                        f'Track {number}: {tags.get("title") or track.get("codec_name")} · '
                        f'{track.get("channel_layout", "layout unknown")}\n{evidence}\n\n'
                        f'Add lossy AAC ({target["layout"]}, {target["rate"]} Hz) to the new {output_format}?',
                        'Add AAC' if output_format == 'MP4' and not matches and not target['changes'] else 'Skip Track')
        if result is None:
            return None
        if result == 'Skip Track':
            continue
        actions[track['index']] = 'add'
        if target['changes'] and approved_audio_changes is not None:
            approved_audio_changes[(track['index'], 'aac')] = target
        if spatial or lossless or target['changes']:
            continue
        progress(f'Checking track {number} for playback metadata…')
        status = audio_preservation_status(source, track)
        if status == 'plain':
            confirm = dialog('return button returned of (display dialog (item 1 of argv) '
                             'buttons {"Cancel", "Keep Original", "Replace"} '
                             'default button "Keep Original" cancel button "Cancel")',
                             f'Track {number} declares plain stereo. The app found no playback metadata '
                             'that would block replacement. AAC conversion is lossy.\n\n'
                             f'Replace this track only in the new {output_format}?')
            if confirm is None:
                return None
            if confirm == 'Replace':
                actions[track['index']] = 'replace'
        else:
            reasons = {'matrix': 'The track signals matrix encoding.',
                       'metadata': 'The track carries playback information that AAC may lose.',
                       'unknown': 'The app could not verify that the AAC can replace the original.'}
            dialog('display dialog (item 1 of argv) buttons {"OK"} default button "OK"',
                   f'Track {number} will be kept alongside AAC. {reasons[status]}')
    return actions



# A job that was killed or crashed can leave its hidden working folder beside the destination, and that folder may hold
# the only verified copy. It is only named, never deleted: the owner decides (R9).
def report_old_job_folders(parent, report, now=None, age=24 * 3600):
    now = time.time() if now is None else now
    try:
        entries = sorted(os.scandir(parent), key=lambda entry: entry.name)
    except OSError:
        return []
    found = []
    for entry in entries:
        try:
            # One with the app's marker is dealt with by leftovers.tidy (D-147).
            if (entry.name.startswith('.meedya-job-') and entry.is_dir(follow_symlinks=False)
                    and job_control.read_marker(entry.path) is None
                    and now - entry.stat(follow_symlinks=False).st_mtime > age):
                found.append(entry.path)
        except OSError:
            continue
    for path in found:
        report(f'Found an old working folder from an interrupted job: {path}. It may hold a verified copy; '
               'delete it yourself when you are sure.')
    return found


# Pass dialog text as arguments so filenames and metadata are never interpolated into AppleScript.
def dialog(script, *values):
    # '--' ends osascript's own options: without it a first value that starts with -e (a file name can) is read as more
    # script and runs (R9). The values then arrive only as `item N of argv`.
    command = ['/usr/bin/osascript', '-e', 'on run argv', '-e', script,
               '-e', 'end run', '--', *map(str, values)]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode:
        if '(-128)' in result.stderr:
            return None
        raise RuntimeError(result.stderr.strip())
    return result.stdout.rstrip('\n')


TERMINAL_CLOSE_SCRIPT = '''
on run argv
    set launchTTY to item 1 of argv
    set launchWindowID to missing value
    tell application "/System/Applications/Utilities/Terminal.app"
        repeat with candidate in windows
            if (count tabs of candidate) = 1 then
                if tty of tab 1 of candidate is launchTTY then
                    set launchWindowID to id of candidate
                    exit repeat
                end if
            end if
        end repeat
        if launchWindowID is missing value then return
        repeat 40 times
            if not (exists window id launchWindowID) then return
            set launchWindow to window id launchWindowID
            if (count tabs of launchWindow) is not 1 then return
            if tty of tab 1 of launchWindow is not launchTTY then return
            if not (busy of tab 1 of launchWindow) then
                close launchWindow
                return
            end if
            delay 0.25
        end repeat
    end tell
end run
'''


# Close only the Terminal window associated with this launch session.
def close_launch_terminal(log_path):
    if os.environ.get('TERM_PROGRAM') != 'Apple_Terminal' or not sys.stdout.isatty():
        return
    try:
        tty = os.ttyname(sys.stdout.fileno())
        # A detached helper closes the matching window after this process finishes.
        with log_path.open('a', encoding='utf-8') as errors:
            subprocess.Popen(('/usr/bin/osascript', '-e', TERMINAL_CLOSE_SCRIPT, tty),
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=errors)
    except (OSError, ValueError):
        LOG.exception('Unable to schedule Terminal window closure')


# Offer to reveal the verified output or continue into the library workflow.
def confirm_completion(title, message, folder, log_path, package_source=None):
    progress(message)
    buttons = '{"Done", "Open Output Folder", "Tag and Package"}' if package_source else '{"Done", "Open Output Folder"}'
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    f'with title (item 2 of argv) buttons {buttons} '
                    'default button "Open Output Folder" cancel button "Done")', message, title)
    if choice == 'Tag and Package' and package_source:
        library_ui(package_source, log_path)
    if choice == 'Open Output Folder':
        try:
            run('/usr/bin/open', str(folder.resolve()))
        except (OSError, RuntimeError) as error:
            LOG.exception('Unable to open the output folder')
            dialog('display dialog (item 1 of argv) buttons {"OK"}',
                   f'The export was saved. Finder could not open its folder.\n\n{folder}\n\n{error}')
    close_launch_terminal(log_path)


# Treat unavailable optional encoders as missing capabilities rather than fatal errors.
def optional_encoder_layouts(encoder, label):
    try:
        layouts = selected_aac_encoder()[2] if encoder == 'aac' else encoder_layouts(encoder)
        if encoder == 'flac' and not layouts:
            layouts = {'mono', 'stereo', '3.0', 'quad', '4.0', '5.0', '5.0(side)',
                       '5.1', '5.1(side)', '6.1', '7.1'}
        if layouts:
            return layouts
        message = 'The installed encoder does not report which layouts it supports.'
    except RuntimeError as error:
        message = str(error)
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", "Continue"} default button "Continue" cancel button "Cancel")',
                    f'{label} conversion is unavailable. {message}\n\nContinue without this companion?')
    return None if choice is None else set()


GST_ELEMENTS = ('qtmux', 'jpegenc', 'videotestsrc', 'subparse', 'ccconverter')
GST_DIRECTORIES = ('/opt/homebrew/bin', '/usr/local/bin',
                   '/opt/homebrew/opt/gstreamer/bin', '/usr/local/opt/gstreamer/bin',
                   '/Library/Frameworks/GStreamer.framework/Versions/1.0/bin')


# Find a GStreamer launcher with the plugins needed for the selected caption formats.
def find_cea_gstreamer(formats=(708, 608), additional=()):
    directories = dict.fromkeys((*GST_DIRECTORIES, *os.get_exec_path()))
    for directory in directories:
        launcher = find_tool('gst-launch-1.0', (directory,))
        inspector = find_tool('gst-inspect-1.0', (directory,))
        if launcher and inspector:
            try:
                if subprocess.run((launcher, '--version'), capture_output=True, timeout=15).returncode:
                    continue
                for element in (*GST_ELEMENTS, *(f'tttocea{kind}' for kind in formats), *additional):
                    result = subprocess.run((inspector, element), capture_output=True, text=True, timeout=15)
                    if result.returncode:
                        LOG.info('GStreamer at %s could not load %s: %s', directory, element, result.stderr.strip())
                        break
                else:
                    return launcher
            except (OSError, subprocess.TimeoutExpired) as error:
                LOG.info('GStreamer plugin check failed at %s: %s', directory, error)
    return None


HDR_TOOL_DIRECTORIES = ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin')
HDR_TOOL_ENVIRONMENT = {'dovi_tool': 'MEEDYA_DOVI_TOOL', 'hdr10plus_tool': 'MEEDYA_HDR10PLUS_TOOL'}


def find_hdr_tools(names=('dovi_tool', 'hdr10plus_tool')):
    """Return {name: path} for working Dolby Vision / HDR10+ metadata tools."""
    found = {}
    for name in names:
        candidates = []
        override = os.environ.get(HDR_TOOL_ENVIRONMENT[name])
        if override:
            candidates.append(override)
        candidates.append(Path(__file__).resolve().parent.parent / 'MacOS' / name)
        for directory in dict.fromkeys((*HDR_TOOL_DIRECTORIES, *os.get_exec_path())):
            path = find_tool(name, (directory,))
            if path:
                candidates.append(path)
        for path in candidates:
            if not (Path(path).is_file() and os.access(path, os.X_OK)):
                continue
            try:
                result = subprocess.run((path, '--version'), capture_output=True, text=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if result.returncode == 0:
                found[name] = str(path)
                break
    return found


# Run an approved Homebrew installation in Terminal and wait for its result.
def install_homebrew_in_terminal():
    # Homebrew's installer needs an interactive terminal for administrator authentication.
    with tempfile.TemporaryDirectory(prefix='meedya-homebrew-') as folder:
        script = Path(folder, 'install.sh')
        status = Path(folder, 'status')
        script.write_text(
            'installer="$1"\n'
            '/usr/bin/curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh '
            '-o "$installer" && /bin/bash "$installer"\n'
            'result=$?\nprintf "%s\\n" "$result" > "$2"\nexit "$result"\n',
            encoding='utf-8')
        command = shlex.join(('/bin/bash', str(script), str(Path(folder, 'homebrew.sh')), str(status)))
        dialog(
            'tell application "Terminal"\n'
            'activate\n'
            'set installerTab to do script (item 1 of argv)\n'
            'with timeout of 7200 seconds\n'
            'delay 1\n'
            'repeat while busy of installerTab\n'
            'delay 1\n'
            'end repeat\n'
            'end timeout\n'
            'end tell', command)
        if not status.is_file() or status.read_text().strip() != '0':
            raise RuntimeError('Homebrew installation did not complete. Check the installer Terminal window.')


# Verify the selected caption toolchain and offer setup when appropriate.
def ensure_cea_gstreamer(formats=(708, 608)):
    if find_cea_gstreamer(formats):
        return True
    brew = offer_homebrew('Installing the GStreamer CEA caption encoder requires Homebrew.')
    if not brew:
        return False
    installed = subprocess.run((brew, 'list', '--versions', 'gstreamer'),
                               capture_output=True, text=True)
    action = 'reinstall' if installed.returncode == 0 and installed.stdout.strip() else 'install'
    button = f'{action.capitalize()} GStreamer'
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", (item 2 of argv)} cancel button "Cancel")',
                    f'GStreamer or its CEA plugins are unavailable. {button} with Homebrew?', button)
    if choice != button:
        return False
    install_brew_formula(brew, 'gstreamer', action)
    if not find_cea_gstreamer(formats):
        raise RuntimeError('GStreamer is installed, but its required CEA encoding elements could not be loaded.')
    return True


# Ask before installing Homebrew and return its executable only when available.
def offer_homebrew(reason):
    directories = tuple(dict.fromkeys(('/opt/homebrew/bin', '/usr/local/bin', *os.get_exec_path())))
    if brew := find_tool('brew', directories):
        return brew
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", "Open Terminal", "Install in Background"} '
                    'default button "Open Terminal" cancel button "Cancel")',
                    f'{reason} Homebrew is missing. Install it using the official installer? '
                    'Background installation works only when macOS does not need interaction. '
                    'Terminal can handle administrator or developer tools prompts.')
    if choice == 'Install in Background':
        progress('Running the official Homebrew installer in the background…')
        with tempfile.TemporaryDirectory(prefix='meedya-homebrew-') as folder:
            installer = Path(folder, 'install.sh')
            run('/usr/bin/curl', '-fsSL',
                'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh', '-o', str(installer))
            result = subprocess.run(('/bin/bash', str(installer)), stdin=subprocess.DEVNULL,
                                    env=dict(os.environ, NONINTERACTIVE='1'))
        if result.returncode:
            choice = dialog('return button returned of (display dialog (item 1 of argv) '
                            'buttons {"Cancel", "Open Terminal"} cancel button "Cancel")',
                            f'Background Homebrew installation exited with status {result.returncode}. '
                            'Try the official installer in Terminal?')
    if choice == 'Open Terminal':
        install_homebrew_in_terminal()
    elif choice != 'Install in Background':
        return None
    brew = find_tool('brew', directories)
    if not brew:
        raise RuntimeError('Homebrew was not found after its installer ran.')
    return brew


# Run the requested Homebrew formula setup after user approval.
def install_brew_formula(brew, formula, action='install'):
    progress(f'Homebrew: {action} {formula}…')
    result = subprocess.run((brew, action, formula), stdin=subprocess.DEVNULL,
                            env=dict(os.environ, HOMEBREW_NO_INSTALL_CLEANUP='1'))
    if result.returncode:
        raise RuntimeError(f'Homebrew could not {action} {formula} (exit {result.returncode}). '
                           'Check the preceding output.')


# Say which FFmpeg is in use, and when it is newer than the newest tested version say that too (D-200). A notice only:
# nothing is refused, and every job is checked as always. Once for each job, and in Set Up Tools.
def report_ffmpeg_choice():
    try:
        lines = ffmpeg_choice.describe(tool('ffmpeg'))
    except RuntimeError:
        return
    for line in lines:
        progress(line)


# Say which MKVToolNix is in use and where it comes from, for the Run Log and Set Up Tools.
def report_mkv_tool_choice():
    chosen = choose_mkv_tool('mkvmerge')
    if not chosen:
        return
    path, source, version = chosen
    text = '.'.join(map(str, version)) if version else 'an unknown version'
    if source == 'bundled':
        installed = find_tool('mkvmerge', MKV_INSTALLED_DIRECTORIES)
        extra = ''
        if installed and Path(installed).resolve() != Path(path).resolve():
            other = mkv_tool_version(installed)
            extra = (f' A copy you installed ({".".join(map(str, other)) if other else "unknown version"}) '
                     'is not newer, so it is not used.')
        progress(f'MKVToolNix {text} comes with this app and is in use.{extra}')
    else:
        progress(f'MKVToolNix {text} from {Path(path).parent} is in use, because it is newer than the copy '
                 'that comes with this app.')


# Check the native Matroska tools and offer installation if missing.
def setup_mkvtoolnix():
    try:
        paths = [tool(name) for name in ('mkvmerge', 'mkvpropedit', 'mkvextract')]
    except RuntimeError:
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Skip", "Install MKVToolNix"} cancel button "Skip")',
                        'Install MKVToolNix with Homebrew? It provides native MKV tagging and an optional Joining engine.')
        if choice != 'Install MKVToolNix':
            return
        brew = offer_homebrew('Installing MKVToolNix requires Homebrew.')
        if not brew:
            return
        install_brew_formula(brew, 'mkvtoolnix')
        paths = [tool(name) for name in ('mkvmerge', 'mkvpropedit', 'mkvextract')]
    progress(f'MKVToolNix: {", ".join(paths)}')
    report_mkv_tool_choice()


# Check MediaInfo’s local version and offer installation only if needed.
def setup_mediainfo():
    try:
        path = tool('mediainfo')
    except RuntimeError:
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Skip", "Install MediaInfo"} cancel button "Skip")',
                        'Install the optional MediaInfo command-line tool with Homebrew? '
                        'It provides an additional way to inspect media stream metadata.')
        if choice != 'Install MediaInfo':
            return
        brew = offer_homebrew('Installing MediaInfo requires Homebrew.')
        if not brew:
            return
        install_brew_formula(brew, 'media-info')
        path = tool('mediainfo')
    version = run(path, '--Version').strip()
    if not version:
        raise RuntimeError('MediaInfo did not report a version.')
    progress(f'MediaInfo: {path} ({version.splitlines()[-1]})')


# Verify the required media tools and report optional tool availability.
def check_dependencies(offer_install=True):
    found = {}
    for name in ('ffmpeg', 'ffprobe'):
        try:
            found[name] = tool(name)
        except RuntimeError:
            continue
    try:
        ready = (len(found) == 2 and bool(run(found['ffmpeg'], '-version'))
                 and '-show_stream_groups' in run(found['ffprobe'], '-hide_banner', '-h'))
    except RuntimeError:
        ready = False
    if not ready and offer_install:
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Install FFmpeg Full"} default button "Install FFmpeg Full" '
                        'cancel button "Cancel")',
                        'The app needs working FFmpeg and FFprobe with stream-group support. '
                        'Set up the recommended ffmpeg-full formula with Homebrew?')
        if choice != 'Install FFmpeg Full':
            return False
        brew = offer_homebrew('Installing ffmpeg-full requires Homebrew.')
        if not brew:
            return False
        installed = subprocess.run((brew, 'list', '--versions', 'ffmpeg-full'), capture_output=True, text=True)
        action = 'reinstall' if installed.returncode == 0 and installed.stdout.strip() else 'install'
        install_brew_formula(brew, 'ffmpeg-full', action)
        return check_dependencies(offer_install=False)
    if not ready:
        raise RuntimeError('MacRemuxHelper needs working FFmpeg and FFprobe binaries with stream-group support. '
                           'Check the existing installation or install ffmpeg-full if neither package is installed.')
    audio = Path('/System/Library/Frameworks/AudioToolbox.framework').is_dir()
    video = Path('/System/Library/Frameworks/VideoToolbox.framework').is_dir()
    progress(f'FFmpeg: {found["ffmpeg"]}\nFFprobe: {found["ffprobe"]}\n'
          f'AudioToolbox: {"present" if audio else "missing"}\n'
          f'VideoToolbox: {"present" if video else "missing"} (not required for remuxing)')
    return True


# Check whether native FLAC compaction can be built for the current Mac.
def flac_removal_tools():
    try:
        run('/usr/bin/xcrun', '--find', 'clang')
        return 'Remove FLAC'
    except RuntimeError:
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Keep Both", "Install Tools"} '
                        'default button "Keep Both" cancel button "Cancel")',
                        'FLAC removal needs the Apple Command Line Tools. '
                        'Install them or continue with both audio tracks?')
        if choice == 'Install Tools':
            run('/usr/bin/xcode-select', '--install')
            dialog('display dialog (item 1 of argv) buttons {"OK"}',
                   'Run MacRemuxHelper again after the Apple Command Line Tools finish installing.')
            return None
        return choice


# Format a numbered track and chapter inventory for the app transcript.
def describe(movie):
    lines = []
    for stream in movie['streams']:
        tags = user_tags(stream)
        parts = [stream['codec_type'], stream.get('codec_name', 'unknown'),
                 tags.get('language', 'und'), tags.get('title', ''), stream.get('channel_layout', '')]
        parts.extend(k for k, value in stream.get('disposition', {}).items() if value)
        lines.append(f'{stream["index"] + 1}. ' + ' · '.join(filter(None, parts)))
    lines.append(f'\n{len(movie.get("chapters", []))} chapters')
    return '\n'.join(lines)


# Choose a compatible SDR or HDR source and generate accurate Jellyfin preview sheets.
def generate_preview(media, folder, info):
    videos = [s for s in info['streams'] if s['codec_type'] == 'video'
              and not s.get('disposition', {}).get('attached_pic')]
    if not videos:
        raise ValueError('No playable video for trickplay.')
    primary = videos[0]
    duration = float(primary.get('duration') or info['format']['duration'])
    frames = sample_video_frames(media, primary['index'], 4, timeout=15) if primary['codec_name'] == 'hevc' else []
    analysis = hdr_metadata.analyze_stream(primary, frames, False)
    dolby = analysis.get('dolby_vision')
    compatibility = dolby.get('compatibility') if dolby else None
    transfer = next((value for value in (primary.get('color_transfer'), *(f.get('color_transfer') for f in frames))
                     if value in {'smpte2084', 'arib-std-b67'}), None)
    if dolby:
        transfer = {1: 'smpte2084', 4: 'arib-std-b67', 6: 'smpte2084'}.get(compatibility, transfer)
    if not transfer and (not dolby or compatibility == 2):
        return trickplay.generate(media, primary, folder, tool('ffmpeg'), probe, duration)
    aligned = next((v for v in videos[1:] if v.get('color_transfer') == 'bt709' and not dovi_side_data(v)
                    and abs(float(v.get('duration') or 0) - duration) < 0.15
                    and abs(float(v.get('start_time') or 0) - float(primary.get('start_time') or 0)) < 0.15), None)
    if aligned:
        return trickplay.generate(media, aligned, folder, tool('ffmpeg'), probe, duration)
    if dolby and compatibility not in {1, 4, 6}:
        raise ValueError('Dolby Vision trickplay needs a verified HDR10/HLG base layer or an aligned SDR track.')
    if any(primary.get(key) in {None, '', 'unknown', 'unspecified'} for key in ('color_primaries', 'color_space')):
        raise ValueError('HDR trickplay requires identified color primaries and matrix coefficients.')
    return trickplay.generate(media, primary, folder, tool('ffmpeg'), probe, duration, hdr_transfer=transfer)


# Remove an approved FLAC track and compare hashes for all retained streams.
def remove_verified_flac(target, track_id):
    staged = target.with_name('.compacted.mp4')
    old = probe(target)
    print('Removing FLAC and verifying remaining media packets…', flush=True)
    flac_removal.remove(target, staged, int(track_id, 0), tool('clang'))
    new = probe(staged)
    remaining = [s for s in old['streams'] if s.get('id') != track_id]
    old_hashes, new_hashes = packet_hashes(target), packet_hashes(staged)
    if len(remaining) != len(new['streams']) or any(
            a.get('id') != b.get('id') or old_hashes.get(a['index']) != new_hashes.get(b['index'])
            for a, b in zip(remaining, new['streams'])):
        raise ValueError('Packet verification after FLAC removal failed.')
    staged.replace(target)


# Put a captioned copy in place of the file it was made from. The layout is set once, last, by optimise_layout (D-116),
# which checks that every sample is unchanged.
def finish_caption_faststart(captioned, destination):
    if Path(captioned) != Path(destination):
        Path(captioned).replace(destination)


# Reattach preserved caption samples and map native references to the new track IDs.
def restore_caption_tracks(source, partial, planned, tracks, captions, source_hash, title_languages=None):
    before = packet_hashes(partial)
    with source.open('rb') as media:
        _, index, _ = caption_tracks.movie_index(media)
    original_refs = caption_tracks.linked_captions(index)
    mapped = {}
    for (original, _, _), written in zip(planned, tracks):
        if is_motion_video(original) and original.get('id'):
            mapped[int(written['id'], 0)] = original_refs.get(int(original['id'], 0), [])
    donors = [(source, int(stream['id'], 0), None) for stream in captions]
    subtitle_ids = {int(track['id'], 0) for track in tracks if track['codec_type'] == 'subtitle'}
    new_ids = caption_tracks.attach(partial, donors, set(mapped), subtitle_ids, preserved_links=mapped)
    with partial.open('rb') as media:
        _, index, _ = caption_tracks.movie_index(media)
    mapping = {donor[1]: new_id for donor, new_id in zip(donors, new_ids)}
    expected_refs = {video_id: [mapping[track_id] for track_id in links]
                     for video_id, links in mapped.items() if links}
    if caption_tracks.linked_captions(index) != expected_refs:
        raise RuntimeError('The original video caption links did not survive.')
    after = packet_hashes(partial)
    if any(after.get(index) != value for index, value in before.items()):
        raise RuntimeError('Existing media packets changed during caption preservation.')
    written = {int(stream['id'], 0): stream for stream in probe(partial)['streams']}
    tolerance = Fraction(1, caption_tracks.scale(dict(index)[b'mvhd'])) + Fraction(1, 1000000)
    for original, new_id in zip(captions, new_ids):
        track = written[new_id]
        if (original['codec_tag_string'] != track['codec_tag_string']
                or user_tags(original) != user_tags(track)
                or original.get('disposition') != track.get('disposition')
                or not source_hash.get(original['index'])
                or source_hash[original['index']] != after.get(track['index'])
                or any(abs(Fraction(original.get(key, '0')) - Fraction(track.get(key, '0'))) > tolerance
                       for key in ('start_time', 'duration'))):
            raise RuntimeError('An original caption changed during preservation.')
    if title_languages is not None:
        names = {new_id: auto_track_title(stream, stream, None, title_languages.get(stream['index']))
                 for stream, new_id in zip(captions, new_ids)}
        library.write_mp4_track_names(partial, names)
        renamed = {int(stream['id'], 0): user_tags(stream) for stream in probe(partial)['streams']}
        if any(renamed[track_id].get('handler_name') != title or renamed[track_id].get('name') != title
               for track_id, title in names.items()):
            raise RuntimeError('Could not verify the renamed caption tracks.')
    finish_caption_faststart(partial, partial)
    return dict(zip(new_ids, captions))


# Keep generated captions inside the movie timeline, including encoder-generated clears.
def encode_bounded_cea(launcher, path, workspace, rate, formats, movie_end):
    cues = path.read_text(encoding='utf-8-sig')
    limit = int(movie_end * 1000)
    for attempt in range(3):
        folder = workspace / str(attempt)
        folder.mkdir()
        bounded = clip_generated_caption_cues(cues, limit)
        if not bounded:
            raise RuntimeError(f'{path.name} has no cues within the movie for CEA generation.')
        generated_input = path
        if bounded.strip() != cues.strip():
            generated_input = folder / 'bounded.srt'
            generated_input.write_text(bounded, encoding='utf-8')
        paths = caption_tracks.encode_srt(launcher, generated_input, folder, rate, formats)
        ends = [Fraction(track['start_time']) + Fraction(track['duration'])
                for donor in paths for track in probe(donor)['streams']
                if track.get('codec_tag_string') in {'c608', 'c708'}]
        overrun = max(ends, default=movie_end) - movie_end
        if overrun <= 0:
            if generated_input != path:
                progress(f'Bounded generated CEA to the movie end for {path.name}.')
            return paths
        # Pop-on encoders can emit clearing packets after the last SRT cue.
        limit -= max(1, round((overrun + 2 / rate) * 1000))
    raise RuntimeError(f'Generated CEA for {path.name} still extends beyond the movie end.')


# Validate, attach and verify authored or generated caption tracks in a staged copy.
def attach_caption_files(source, destination, inputs, languages=None, caption_sources=None,
                         cea_formats=(708, 608), subtitle_origins=None):
    source, destination = Path(source), Path(destination)
    extension = destination.suffix.lower()
    if extension not in QUICKTIME_EXTENSIONS:
        raise RuntimeError('Choose a new .mp4 or .mov destination for the caption export.')
    if os.path.lexists(destination):
        raise RuntimeError('That caption output already exists. Choose a new name.')
    languages = languages or {}
    before = probe(source)
    verify_container(before, extension, 'Source')
    video_streams = [stream for stream in before['streams'] if is_motion_video(stream)]
    videos = {int(stream['id'], 0) for stream in video_streams}
    if not videos:
        raise RuntimeError('The MP4 has no video track to link to the captions.')
    with job_control.staging('.remux-captions-', destination.parent) as folder:
        stage = Path(folder)
        output = stage / f'captioned{extension}'
        run('/bin/cp', '-cp', str(source), str(output))
        donors = []
        caption_roles = {}
        for index, path in enumerate(map(Path, inputs)):
            language = languages.get(str(path))
            if language and not re.fullmatch(r'[a-z]{3}', language):
                raise ValueError('Use a three-letter ISO 639-2 language code for captions.')
            suffix = path.suffix.lower()
            if suffix == '.srt':
                launcher = find_cea_gstreamer(cea_formats)
                if not launcher:
                    raise RuntimeError('SRT-to-CEA needs GStreamer with the closedcaption and rsclosedcaption plugins.')
                rate = Fraction(video_streams[0]['r_frame_rate'])
                encodes = stage / f'cea-{index}'
                encodes.mkdir()
                if str(path) in (caption_sources or {}):
                    paths = encode_bounded_cea(launcher, path, encodes, rate, cea_formats,
                                               Fraction(before['format']['duration']))
                else:
                    paths = caption_tracks.encode_srt(launcher, path, encodes, rate, cea_formats)
            elif suffix == '.scc':
                converted = stage / f'caption-{index}.mov'
                run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path),
                    '-map', '0:s:0', '-c', 'copy', str(converted))
                paths = [converted]
            elif suffix in {'.mp4', '.mov'}:
                paths = [path]
            else:
                raise RuntimeError('Choose a reviewed SRT, an SCC or a MOV/MP4 with one authored caption track.')
            for donor in paths:
                captions = [stream for stream in probe(donor)['streams']
                            if stream.get('codec_tag_string') in {'c608', 'c708'}]
                if len(captions) != 1:
                    raise RuntimeError(f'{donor.name} must contain one CEA-608 or CEA-708 track.')
                original = (caption_sources or {}).get(str(path))
                if original:
                    caption_roles[donor] = original
                donors.append((donor, captions[0], language))
        if not donors:
            raise RuntimeError('Select at least one caption file.')
        donors.sort(key=lambda entry: entry[1]['codec_tag_string'] != 'c708')
        chapters = chapter_index_streams(source, before)
        subtitle_ids = {int(stream['id'], 0) for stream in before['streams']
                        if stream['codec_type'] == 'subtitle' and stream['index'] not in chapters}
        new_ids = caption_tracks.attach(output, [(path, int(stream['id'], 0), language)
                                                 for path, stream, language in donors], videos, subtitle_ids)
        captions = [dict(stream, tags={**stream.get('tags', {}), 'language': language}) if language else stream
                    for _, stream, language in donors]
        library.write_mp4_track_names(output, {
            track_id: auto_track_title(
                dict(stream, disposition=caption_roles[path]['disposition'],
                     tags={**user_tags(caption_roles[path]), 'language': user_tags(stream).get('language', 'und')})
                if path in caption_roles else stream, stream, None)
            for track_id, stream, (path, _, _) in zip(new_ids, captions, donors)
        })
        after = probe(output)
        written = {int(stream['id'], 0): stream for stream in after['streams']}
        previous = {int(stream['id'], 0): stream for stream in before['streams']}
        old_hashes, new_hashes = packet_hashes(source), packet_hashes(output)
        if set(written) != previous.keys() | set(new_ids) or before.get('chapters') != after.get('chapters'):
            raise RuntimeError('Caption attachment changed the existing track or chapter inventory.')
        for track_id, stream in previous.items():
            actual = written[track_id]
            if ({k: v for k, v in stream.items() if k != 'index'} !=
                    {k: v for k, v in actual.items() if k != 'index'} or
                    old_hashes.get(stream['index']) != new_hashes.get(actual['index'])):
                raise RuntimeError(f'Existing track {track_id} changed during caption attachment.')
        with output.open('rb') as media:
            _, index, _ = caption_tracks.movie_index(media)
        with source.open('rb') as media:
            _, source_index, _ = caption_tracks.movie_index(media)
        expected_refs = caption_tracks.linked_captions(source_index)
        for video_id in videos:
            expected_refs.setdefault(video_id, []).extend(new_ids)
        if expected_refs != caption_tracks.linked_captions(index):
            raise RuntimeError('The video caption references did not survive verification.')
        tolerance = Fraction(1, caption_tracks.scale(dict(index)[b'mvhd'])) + Fraction(1, 1000000)
        for track_id, (path, stream, language) in zip(new_ids, donors):
            actual = written[track_id]
            duration = Fraction(stream.get('duration', '0'))
            if (actual.get('codec_tag_string') != stream['codec_tag_string'] or
                    (language and actual.get('tags', {}).get('language') != language) or
                    abs(Fraction(actual['start_time']) - Fraction(stream['start_time'])) > tolerance or
                    abs(Fraction(actual.get('duration', '0')) - duration) > tolerance or
                    Fraction(actual.get('start_time', '0')) + duration >
                    Fraction(before['format']['duration']) + tolerance or
                    not new_hashes.get(actual['index']) or
                    new_hashes[actual['index']] != packet_hashes(path).get(stream['index'])):
                raise RuntimeError(
                    f'{path.parent.name}/{path.name} failed caption verification. '
                    f'Donor {stream.get("codec_tag_string")} start {stream.get("start_time")} duration {duration}, '
                    f'output {actual.get("codec_tag_string")} start {actual.get("start_time")} '
                    f'duration {actual.get("duration")} language {actual.get("tags", {}).get("language")}, '
                    f'expected language {language}, movie duration {before["format"]["duration"]}, '
                    f'packet hash matches {new_hashes.get(actual["index"]) == packet_hashes(path).get(stream["index"])}.')
        original_links, original_groups = library.mp4_fallbacks(source)
        links, groups = library.mp4_fallbacks(output)
        if links != original_links or any(groups.get(key) != group for key, group in original_groups.items()):
            raise RuntimeError('The existing fallback links or alternate groups changed.')
        caption_groups = {groups[track_id] for track_id in new_ids}
        if len(caption_groups) != 1 or 0 in caption_groups:
            raise RuntimeError('The new caption tracks did not retain their alternate group.')
        optimise_layout(output, progress)
        library.publish_file(output, destination)
        if subtitle_origins is not None:
            subtitle_origins.update({track_id: caption_roles[path]
                                     for track_id, (path, _, _) in zip(new_ids, donors)
                                     if path in caption_roles})
    return f'Attached and verified {len(new_ids)} caption tracks.\n{destination}'


# Collect caption sources and languages before creating a separate captioned export.
def caption_attachment_ui(source, log_path):
    inputs = []
    languages = {}
    while True:
        path = dialog('return POSIX path of (choose file with prompt '
                      '"Choose a reviewed SRT, an SCC, or a MOV/MP4 with one authored CEA caption track")')
        if path is None:
            return
        if Path(path).suffix.lower() == '.srt' and dialog(
                'return button returned of (display dialog (item 1 of argv) '
                'buttons {"Cancel", "Encode Captions"} default button "Encode Captions" cancel button "Cancel")',
                'Create CEA-708 and CEA-608 from this reviewed SRT? Text may wrap, and unsupported '
                'characters, formatting and cue timing may change in the caption formats.') is None:
            return
        if Path(path).suffix.lower() == '.srt' and not ensure_cea_gstreamer():
            return
        if Path(path).suffix.lower() in {'.srt', '.scc'}:
            language = dialog('return text returned of (display dialog (item 1 of argv) '
                              'default answer "" buttons {"Cancel", "Continue"} '
                              'default button "Continue" cancel button "Cancel")',
                              'Enter a three-letter caption language code such as eng or spa, or leave blank.')
            if language is None:
                return
            if language.strip():
                languages[path] = language.strip().lower()
        inputs.append(path)
        choice = dialog('return button returned of (display dialog "Add another caption file?" '
                        'buttons {"Cancel", "Add Another", "Save Captions"} '
                        'default button "Save Captions" cancel button "Cancel")')
        if choice is None:
            return
        if choice == 'Save Captions':
            break
    path = dialog('return POSIX path of (choose file name with prompt "Save video with captions" '
                  'default name (item 1 of argv))', f'{source.stem} - captions{source.suffix.lower()}')
    if path is not None:
        message = attach_caption_files(source, path, inputs, languages)
        confirm_completion('Verified captions', message, Path(path).parent, log_path)


# Show numbered catalog candidates so duplicate names remain selectable.
def choose_catalog_result(prompt, rows, confirm="Use Match"):
    if not rows:
        dialog('display dialog (item 1 of argv) buttons {"OK"}', 'No matching catalog entries were found.')
        return None
    labels = [f'{index + 1}. {" ".join(label.split())}' for index, label in enumerate(rows)]
    selected = dialog(
        'set picked to choose from list (items 3 thru -1 of argv) with prompt (item 1 of argv) '
        'OK button name (item 2 of argv) cancel button name "Skip"\n'
        'if picked is false then return ""\nreturn item 1 of picked',
        prompt, confirm, *labels)
    return labels.index(selected) if selected in labels else None


# Keep the episode identity consistent with a confirmed filename match.
def apply_filename_episode(record, episode):
    if not episode:
        return
    if record['type'] != 'episode':
        record.update(episode)
    else:
        if (record.get('season'), record.get('episode')) != (episode['season'], episode['episode']):
            progress(f'Using the filename episode number S{episode["season"]:02}E{episode["episode"]:02}.')
            record.update(episode)
        else:
            record['show'] = episode['show']
            if not record.get('title'):
                record['title'] = episode['title']


# Build a provider query from the confirmed title and episode identity.
def catalog_search_phrase(prompt, default):
    answer = dialog('return text returned of (display dialog (item 1 of argv) '
                    'default answer (item 2 of argv) buttons {"Skip", "Search"} '
                    'default button "Search" cancel button "Skip")', prompt, default)
    return (answer or '').strip()


# Handle one provider failure without treating it as a verified catalog match.
def catalog_lookup_failed(provider, error, retry=False, interactive=True):
    # Catalog errors may include request or response data. Record the failure
    # class, safe status information and call sites without logging that data.
    reason = type(error).__name__
    if isinstance(error, HTTPError):
        reason += f' HTTP {error.code}'
    elif isinstance(error, URLError):
        reason += f' ({type(error.reason).__name__})'
        if isinstance(error.reason, OSError) and error.reason.errno is not None:
            reason += f' errno {error.reason.errno}'
    elif isinstance(error, OSError) and error.errno is not None:
        reason += f' errno {error.errno}'
    elif isinstance(error, json.JSONDecodeError):
        reason += f' at line {error.lineno}, column {error.colno}'
    locations = ' → '.join(f'{Path(frame.filename).name}:{frame.lineno} {frame.name}'
                           for frame in traceback.extract_tb(error.__traceback__))
    LOG.warning('%s catalog lookup failed: %s. %s', provider, reason, locations)
    print(f'{provider} catalog lookup failed: {reason}. See the saved run log.', file=sys.stderr, flush=True)
    if not interactive:
        return
    detail = f'{error} ' if isinstance(error, ValueError) and str(error).startswith('The Apple entry ') else ''
    dialog('display dialog (item 1 of argv) buttons {"OK"}',
           f'{detail}{provider} lookup could not be completed. Check the connection, dataset or credentials. '
           + ('You can retry or continue using the existing metadata.' if retry else
              'The package will use the metadata available from other sources.'))


# Merge a reviewed Apple catalog match into the library record.
def apply_apple_match(record, entry):
    episode = record['type'] == 'episode'
    for key, value in (('title', entry.get('trackName')),
                       ('show', entry.get('showName') if episode else None),
                       ('date', (entry.get('releaseDate') or '')[:10]),
                       ('plot', entry.get('longDescription') or entry.get('shortDescription')),
                       ('director', None if episode else entry.get('artistName'))):
        if value:
            record[key] = value
    if entry.get('trackId'):
        record.setdefault('ids', {})['apple'] = str(entry['trackId'])
    if entry.get('appleTVId'):
        record.setdefault('ids', {})['apple_tv'] = entry['appleTVId']
    if entry.get('trackViewUrl'):
        record.setdefault('sources', {})['apple'] = entry['trackViewUrl']
    if entry.get('trackExplicitness') == 'notExplicit':
        record['apple_advisory'] = 0
    if not episode and entry.get('contentAdvisoryRating') == 'PG-13' and not record.get('apple_classification'):
        record.update(apple_classification='mpaa|PG-13|300|', certification='PG-13')
    if entry.get('primaryGenreName') and (episode or not record.get('genres')):
        record['genres'] = [entry['primaryGenreName']]
    if episode and entry.get('seasonArtwork'):
        season = record['season']
        role = f'season{season:02d}-poster' if season else 'season-specials-poster'
        record.setdefault('catalog_artwork', {})[role] = entry['seasonArtwork']
    if entry.get('artworkUrl100'):
        artwork = record.setdefault('catalog_artwork', {})
        if episode:
            artwork['poster'] = entry['artworkUrl100']
        else:
            artwork.setdefault('poster', entry['artworkUrl100'])


# Offer Apple episode matches only after checking season and episode identity.
def choose_apple_episode(entries, show, season, number):
    selection = choose_catalog_result(f'Check the title and show against {show} S{season:02}E{number:02}.', [
        f'{entry["trackName"]} · {entry.get("showName") or entry.get("collectionName") or ""} '
        f'· S{entry["season"]:02}E{entry["episode"]:02} · {(entry.get("releaseDate") or "")[:10]} '
        f'· {entry.get("trackId") or entry["appleTVId"]}' for entry in entries])
    if selection is None:
        return None
    entry = entries[selection]
    if library.apple_episode_numbers(entry) != (season, number):
        raise ValueError('The Apple entry episode number differs from the file.')
    return entry


# The app sends the saved credentials on a private pipe at worker startup.
# The standalone Terminal launcher has no app settings.
tvdb_credentials = ('', '')
tmdb_credential = ''
imdb_directory = ''


# Read the TMDB credential already supplied to the worker.
def tmdb_token():
    return tmdb_credential or os.getenv('TMDB_READ_TOKEN', '').strip()


# Resolve the configured local IMDb datasets without contacting a remote API.
def imdb_dataset(name):
    directory = (Path(imdb_directory).expanduser() if imdb_directory else
                 Path.home() / 'Library/Application Support/MacRemuxHelper')
    candidates = (directory / f'title.{name}.tsv.gz', directory / f'title.{name}.tsv')
    return next((path for path in candidates if path.is_file()), None)


# Display TheTVDB matches and include the required attribution in the prompt.
def choose_tvdb_result(prompt, rows):
    if not rows:
        return choose_catalog_result(prompt, rows)
    credit = 'Metadata provided by TheTVDB'
    while True:
        picked = choose_catalog_result(f'{prompt}\n\n{credit}', [
            *rows, f'{credit} · Open https://thetvdb.com/',
        ])
        if picked != len(rows):
            return picked
        run('/usr/bin/open', 'https://thetvdb.com/')


# Record TheTVDB’s source attribution in the exported metadata.
def record_tvdb_credit(record):
    record.setdefault('attributions', {})['tvdb'] = {
        'label': 'Metadata provided by TheTVDB', 'url': 'https://thetvdb.com/',
    }
    progress('Metadata provided by TheTVDB · https://thetvdb.com/')


# Fill descriptive fields and IDs from the selected local IMDb record.
def apply_imdb_match(record, title, year, identifier, series=None):
    record.setdefault('ids', {})['imdb'] = identifier
    record.setdefault('sources', {})['imdb'] = f'https://www.imdb.com/title/{identifier}/'
    if series:
        record['ids']['imdb_series'] = series
    if not any(key in record['ids'] for key in ('apple', 'apple_tv')):
        record['title'] = title
        if not record.get('date') and re.fullmatch(r'\d{4}', year):
            record['date'] = year


# Resolve an episode using the local series and episode datasets.
def lookup_imdb_episode(record, show, season, number):
    basics, episodes = imdb_dataset('basics'), imdb_dataset('episode')
    if not basics or not episodes:
        return
    entries = library.imdb_episodes(basics, episodes, show, season, number)
    selected = choose_catalog_result('Confirm the episode from the local IMDb datasets.', [
        f'{entry["show"]} ({entry["series_year"]}) · S{season:02}E{number:02} · {entry["name"]}'
        for entry in entries])
    if selected is not None:
        entry = entries[selected]
        apply_imdb_match(record, entry['name'], entry['year'], entry['id'], entry['series_id'])


# Merge TMDB episode and series metadata without dropping the episode identity.
def apply_tmdb_episode(record, show, entry):
    record.setdefault('ids', {}).update(tmdb=str(entry['id']), tmdb_series=str(show['id']))
    record.setdefault('sources', {})['tmdb'] = (
        f'https://www.themoviedb.org/tv/{show["id"]}/season/{entry["season_number"]}/episode/{entry["episode_number"]}')
    imdb = entry.get('external_ids', {}).get('imdb_id') or ''
    if re.fullmatch(r'tt\d+', imdb):
        record['ids'].setdefault('imdb', imdb)
    record.update(show=show['name'], title=entry['name'])
    for key, value in (('date', entry.get('air_date')), ('plot', entry.get('overview'))):
        if value:
            record[key] = value


# Match the show first, then fetch the requested season and episode.
def lookup_tmdb_episode(record, show, season, number):
    token = tmdb_token()
    entries = library.tmdb_series(token, show)
    selected = choose_catalog_result('Choose the show in TMDB.', [
        f'{entry["name"]} · {entry.get("first_air_date") or ""} · {entry["id"]}' for entry in entries])
    if selected is not None:
        series = entries[selected]
        episode = library.tmdb_episode(token, series['id'], season, number)
        if choose_catalog_result('Confirm the episode in TMDB.', [
                f'{series["name"]} S{season:02}E{number:02} · {episode["name"]}']) is not None:
            apply_tmdb_episode(record, series, episode)


# Merge a confirmed TheTVDB movie and record its attribution.
def apply_tvdb_movie(record, entry):
    identifier = str(entry['tvdb_id'])
    record.setdefault('ids', {})['tvdb'] = identifier
    record.setdefault('sources', {})['tvdb'] = f'https://thetvdb.com/dereferrer/movie/{identifier}'
    record_tvdb_credit(record)
    if not any(key in record['ids'] for key in ('apple', 'apple_tv')):
        record['title'] = entry['name']
        if not record.get('date') and re.fullmatch(r'\d{4}', str(entry.get('year', ''))):
            record['date'] = str(entry['year'])
        if entry.get('overview'):
            record['plot'] = entry['overview']


# Merge a confirmed TMDB movie, including available regional ratings.
def apply_tmdb_movie(record, entry):
    record.setdefault('ids', {})['tmdb'] = str(entry['id'])
    imdb = entry.get('external_ids', {}).get('imdb_id') or ''
    if re.fullmatch(r'tt\d+', imdb):
        record['ids'].setdefault('imdb', imdb)
    record.setdefault('sources', {})['tmdb'] = f'https://www.themoviedb.org/movie/{entry["id"]}'
    for key, value in (('title', entry.get('title')), ('date', entry.get('release_date')),
                       ('plot', entry.get('overview')), ('genres', [genre['name']
                        for genre in entry.get('genres', []) if genre.get('name')])):
        if value:
            record[key] = value
    for key, role in (('poster_path', 'poster'), ('backdrop_path', 'fanart')):
        image = entry.get(key) or ''
        if re.fullmatch(r'/[A-Za-z0-9_-]+\.(?:jpg|png)', image):
            record.setdefault('catalog_artwork', {})[role] = 'https://image.tmdb.org/t/p/w1280' + image


# Match a TV series before applying a confirmed episode record.
def lookup_tvdb_episode(record, phrase, season, number):
    key, pin = tvdb_credentials
    if not key:
        return
    token = library.tvdb_login(key, pin)
    series = library.tvdb_series(token, phrase)
    selection = choose_tvdb_result('Choose the show in TheTVDB.', [
        f'{row["name"]} · {row.get("year", "")} · {row["tvdb_id"]}' for row in series])
    if selection is None:
        return
    show = series[selection]
    entries = library.tvdb_episodes(token, show['tvdb_id'], season, number)
    selection = choose_tvdb_result('Confirm the episode in TheTVDB aired order.', [
        f'{show["name"]} S{season:02}E{number:02} · {row["name"]} · {row.get("aired", "")}'
        for row in entries])
    if selection is None:
        return
    apply_tvdb_match(record, show, entries[selection])


# Apply the selected TheTVDB episode and retain series and episode IDs separately.
def apply_tvdb_match(record, show, entry):
    record.setdefault('ids', {}).update(tvdb=str(entry['id']), tvdb_series=str(show['tvdb_id']))
    record.setdefault('sources', {})['tvdb'] = f'https://thetvdb.com/dereferrer/episode/{entry["id"]}'
    record_tvdb_credit(record)
    record.update(show=show['name'], title=entry['name'])
    for key, value in (('date', entry.get('aired')), ('plot', entry.get('overview'))):
        if value:
            record[key] = value


# Run the interactive episode-provider workflow and merge confirmed results.
def lookup_episode_metadata(record, allow_manual_id):
    choices = ['Apple TV']
    prompt = 'Choose which catalog to search. Add an API key in the app’s Catalogs settings to enable TheTVDB.'
    if tvdb_credentials[0]:
        choices.extend(['TheTVDB', 'Apple TV and TheTVDB'])
        prompt = ('Choose which catalogs to search. When both are selected, Apple TV values take precedence '
                  'and TheTVDB fills gaps.')
    if tmdb_token():
        choices.append('TMDB')
    if imdb_dataset('basics') and imdb_dataset('episode'):
        choices.append('IMDb (local datasets)')
    manual = 'Enter a TheTVDB ID Manually'
    if allow_manual_id:
        choices.append(manual)
    selection = choose_catalog_result(f'{prompt} Skip keeps the current metadata.', choices, confirm='Continue')
    if selection is None:
        return
    selected = choices[selection]
    if selected == manual:
        return enter_catalog_id(record, 'tvdb', r'[0-9]+')

    show = record.get('show') or ''
    season, number = record['season'], record['episode']
    if not show or type(season) is not int or type(number) is not int:
        dialog('display dialog (item 1 of argv) buttons {"OK"}',
               'Episode lookup needs a show name, season and episode number.')
        return
    if selected in ('TMDB', 'IMDb (local datasets)'):
        lookup = lookup_tmdb_episode if selected == 'TMDB' else lookup_imdb_episode
        try:
            lookup(record, show, season, number)
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed(selected, error)
        return
    apple = None
    if selected in ('Apple TV', 'Apple TV and TheTVDB'):
        try:
            progress(f'Checking Apple TV for {show} S{season:02}E{number:02}…')
            entries = library.search_apple_episode(show, season, number) if show.strip() else []
            if not entries:
                phrase = catalog_search_phrase(
                    f'No verified Apple match for S{season:02}E{number:02}. '
                    'Try another show name, an Apple TV episode link, or a catalog ID.', show)
                entries = library.search_apple_episode(phrase, season, number) if phrase else []
                if phrase and not entries:
                    dialog('display dialog (item 1 of argv) buttons {"OK"}',
                           'Apple returned no matching episodes for this search.')
            if entries:
                apple = choose_apple_episode(entries, show, season, number)
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('Apple TV', error)
    if selected in ('TheTVDB', 'Apple TV and TheTVDB'):
        phrase = catalog_search_phrase(f'Search TheTVDB for the show in S{season:02}E{number:02}.',
                                       (apple or {}).get('showName') or show)
        if phrase:
            try:
                lookup_tvdb_episode(record, phrase, season, number)
            except (OSError, ValueError, TypeError, KeyError) as error:
                catalog_lookup_failed('TheTVDB', error)
    if apple:
        apply_apple_match(record, apple)


# Normalize title comparisons without exposing fuzzy results as exact matches.
def catalog_identity(value):
    if not isinstance(value, str):
        return ''
    return re.sub(r'[\W_]+', '', value.casefold().replace('&', 'and'))


# Return a batch match only when the verified candidate is unambiguous.
def unique_batch_match(provider, entries, id_field):
    matches = {str(entry[id_field]): entry for entry in entries if entry.get(id_field)}
    if len(matches) == 1:
        return next(iter(matches.values()))
    reason = 'no exact match' if not matches else f'{len(matches)} exact matches'
    progress(f'{provider}: skipped automatic lookup ({reason}).')
    return None


# Emit a per-file metadata warning while allowing the remux to continue.
def batch_metadata_warning(source, reason):
    progress(f'Metadata warning: {source.name!r}: {reason} '
             'Continuing with existing and filename metadata.')


# Try the configured fallback providers without prompting the queue user.
def batch_episode_fallback(record, show, season, number, title_matches):
    token = tmdb_token()
    if token:
        try:
            series = unique_batch_match('TMDB series', (
                row for row in library.tmdb_series(token, show)
                if catalog_identity(show) in {catalog_identity(row.get('name')),
                                              catalog_identity(row.get('original_name'))}), 'id')
            if series:
                entry = library.tmdb_episode(token, series['id'], season, number)
                if title_matches(entry['name']):
                    apply_tmdb_episode(record, series, entry)
                    return True
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('TMDB', error, interactive=False)
    basics, episodes = imdb_dataset('basics'), imdb_dataset('episode')
    if basics and episodes:
        try:
            entry = unique_batch_match('IMDb', (row for row in library.imdb_episodes(
                basics, episodes, show, season, number) if title_matches(row['name'])), 'id')
            if entry:
                apply_imdb_match(record, entry['name'], entry['year'], entry['id'], entry['series_id'])
                return True
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('IMDb', error, interactive=False)
    return False


# Apply only unique title-and-year movie matches from configured providers.
def batch_movie_fallback(record, title, year):
    token = tmdb_token()
    if token:
        try:
            entry = unique_batch_match('TMDB', (row for row in library.tmdb_movies(token, f'{title} ({year})')
                if catalog_identity(row.get('title')) == catalog_identity(title)
                and (row.get('release_date') or '')[:4] == year), 'id')
            if entry:
                details = library.tmdb_movie_details(token, entry['id'])
                if (details.get('id') != entry['id']
                        or catalog_identity(details.get('title')) != catalog_identity(title)
                        or (details.get('release_date') or '')[:4] != year):
                    raise ValueError('TMDB movie details did not match the selected title and year.')
                apply_tmdb_movie(record, details)
                return True
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('TMDB', error, interactive=False)
    if tvdb_credentials[0]:
        try:
            entry = unique_batch_match('TheTVDB', (row for row in library.tvdb_movies(
                library.tvdb_login(*tvdb_credentials), title)
                if catalog_identity(row.get('name')) == catalog_identity(title)
                and str(row.get('year') or '') == year), 'tvdb_id')
            if entry:
                apply_tvdb_movie(record, entry)
                return True
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('TheTVDB', error, interactive=False)
    dataset = imdb_dataset('basics')
    if dataset:
        try:
            exact = [(name, date, identifier) for inexact, name, date, identifier
                     in library.imdb_movies(dataset, f'{title} ({year})') if not inexact]
            if len(exact) == 1:
                apply_imdb_match(record, *exact[0])
                return True
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed('IMDb', error, interactive=False)
    return False


# Resolve optional catalog metadata without dialogs or unchecked guesses.
def lookup_batch_metadata(record, source, episode_hint):
    errors = (OSError, ValueError, TypeError, KeyError)
    matched = False
    if record['type'] == 'episode':
        show, season, number = (record.get(key) for key in ('show', 'season', 'episode'))
        if not catalog_identity(show) or type(season) is not int or type(number) is not int:
            batch_metadata_warning(source, 'Lookup needs a verified show, season and episode.')
            return
        title = episode_hint['title'] if episode_hint else None
        if title == f'S{season:02}E{number:02}':
            title = None
        # Check that this candidate’s normalized title matches an accepted search identity.
        def title_matches(candidate):
            return not title or catalog_identity(title) == catalog_identity(candidate)
        apple = None
        progress(f'Automatic metadata: checking {show} S{season:02}E{number:02}.')
        try:
            apple = unique_batch_match('Apple TV', (
                entry for entry in library.search_apple_episode(show, season, number)
                if catalog_identity(entry.get('showName')) == catalog_identity(show)
                and library.apple_episode_numbers(entry) == (season, number)
                and title_matches(entry.get('trackName'))), 'trackId')
        except errors as error:
            catalog_lookup_failed('Apple TV', error, interactive=False)
        key, pin = tvdb_credentials
        if key:
            try:
                token = library.tvdb_login(key, pin)
                series = unique_batch_match('TheTVDB series', (
                    row for row in library.tvdb_series(token, show)
                    if catalog_identity(row.get('name')) == catalog_identity(show)), 'tvdb_id')
                if series:
                    tvdb = unique_batch_match('TheTVDB episode', (
                        row for row in library.tvdb_episodes(token, series['tvdb_id'], season, number)
                        if row.get('seasonNumber') == season and row.get('number') == number
                        and title_matches(row.get('name'))
                        and (not apple or catalog_identity(row.get('name')) ==
                             catalog_identity(apple.get('trackName')))), 'id')
                    if tvdb:
                        apply_tvdb_match(record, series, tvdb)
                        progress(f'TheTVDB: applied exact episode match {tvdb["id"]}.')
                        matched = True
            except errors as error:
                catalog_lookup_failed('TheTVDB', error, interactive=False)
        if apple:
            apply_apple_match(record, apple)
            progress(f'Apple TV: applied exact episode match {apple["trackId"]}.')
            matched = True
        if not matched:
            matched = batch_episode_fallback(record, show, season, number, title_matches)
    else:
        title, year = library.movie_search_terms(source.stem)
        if not year:
            title = library.movie_search_terms(record.get('title') or title)[0]
            year = str(record.get('date') or '')[:4]
        if not catalog_identity(title) or not re.fullmatch(r'[0-9]{4}', year):
            batch_metadata_warning(source, 'Movie lookup needs a title and release year.')
            return
        try:
            apple = unique_batch_match('Apple', (
                entry for entry in library.search_apple(title, by_title=True)
                if catalog_identity(entry.get('trackName')) == catalog_identity(title)
                and (entry.get('releaseDate') or '')[:4] == year), 'trackId')
            if apple:
                apply_apple_match(record, apple)
                progress(f'Apple: applied exact movie match {apple["trackId"]}.')
                matched = True
        except errors as error:
            catalog_lookup_failed('Apple', error, interactive=False)
        if not matched:
            matched = batch_movie_fallback(record, title, year)
    if not matched:
        batch_metadata_warning(source, 'No automatic catalog match was applied.')


# Filter Apple results by the requested movie identity before offering candidates.
def apple_movie_results(phrase, year='', by_title=False):
    if not phrase:
        return []
    if not by_title and (phrase.startswith('https://') or (phrase.isascii() and phrase.isdecimal())):
        return library.search_apple(phrase)
    title, supplied_year = library.movie_search_terms(phrase)
    year = supplied_year or year
    entries = library.search_apple(title, by_title=True)
    dated = [entry for entry in entries if not year or (entry.get('releaseDate') or '')[:4] == year]
    return sorted(dated, key=lambda entry: catalog_identity(entry.get('trackName')) != catalog_identity(title))


# Run interactive catalog lookup and apply only user-reviewed matches.
def lookup_library_metadata(record, allow_manual_id=False, source=None):
    if record['type'] == 'episode':
        return lookup_episode_metadata(record, allow_manual_id)
    used = set()
    full_title = record['title']
    clean = re.match(r'^(.+?\s*\((?:19|20)\d{2}\))(?:\s+-\s+.*)?$', full_title)
    if clean:
        full_title = clean[1]
    apple_title, apple_year = library.movie_search_terms(source.stem if source is not None else full_title)
    embedded_year = str(record.get('date') or '')[:4]
    apple_year = apple_year or (embedded_year if re.fullmatch(r'\d{4}', embedded_year) else '')
    defaults = {'Apple': f'{apple_title} ({apple_year})' if apple_year else apple_title,
                'IMDb': f'{apple_title} ({apple_year})' if apple_year else apple_title,
                'TMDB': f'{apple_title} ({apple_year})' if apple_year else apple_title}
    if tvdb_credentials[0]:
        defaults['TheTVDB'] = defaults['Apple']
    apple_tried = False
    while len(used) < len(defaults):
        providers = [provider for provider in defaults if provider not in used]
        if len(providers) >= 3:
            selection = choose_catalog_result('Choose a catalog to search. Skip uses the existing metadata.', providers)
            choice = f'Search {providers[selection]}' if selection is not None else None
        else:
            script = ', '.join(f'"Search {provider}"' for provider in providers)
            choice = dialog('return button returned of (display dialog (item 1 of argv) '
                            f'buttons {{"Done", {script}}} default button "Done" cancel button "Done")',
                            'Look up catalog metadata for this package? Searches are optional. '
                            'Only selected matches will be applied.')
        if not choice or choice == 'Done':
            return
        provider = choice.removeprefix('Search ')
        try:
            if provider == 'Apple':
                entries = apple_movie_results(apple_title, apple_year, by_title=True) if not apple_tried else []
                apple_tried = True
                if not entries:
                    phrase = catalog_search_phrase(
                        'No Apple match for the current search. Try a movie title, an optional release year, '
                        'or paste an Apple TV link or catalog ID.', defaults['Apple'])
                    if not phrase:
                        used.add(provider)
                        continue
                    defaults['Apple'] = phrase
                    entries = apple_movie_results(phrase)
                if not entries:
                    dialog('display dialog (item 1 of argv) buttons {"OK"}',
                           'Apple returned no movies for this search.')
                    continue
                selection = choose_catalog_result('Choose the matching Apple movie.', [
                    f'{entry["trackName"]} · {entry.get("collectionName") or entry.get("artistName", "")} '
                    f'· {(entry.get("releaseDate") or "")[:10]} · {entry.get("trackId") or entry["appleTVId"]}'
                    for entry in entries])
                if selection is not None:
                    apply_apple_match(record, entries[selection])
                used.add(provider)
                continue
            phrase = catalog_search_phrase(f'Search {provider} by title.', defaults[provider])
            if not phrase:
                used.add(provider)
                continue
            defaults[provider] = phrase
            if provider == 'IMDb':
                dataset = imdb_dataset('basics')
                if dataset is None:
                    path = dialog('return POSIX path of (choose file with prompt '
                                  '"Choose the IMDb title.basics.tsv.gz or title.basics.tsv dataset")')
                    if path is None:
                        used.add(provider)
                        continue
                    dataset = Path(path)
                entries = library.imdb_movies(dataset, phrase)
                selection = choose_catalog_result('Choose the matching IMDb movie from the local dataset.',
                                                  [f'{title} · {year} · {identifier}'
                                                   for _, title, year, identifier in entries])
                if selection is not None:
                    _, title, year, identifier = entries[selection]
                    apply_imdb_match(record, title, year, identifier)
                used.add(provider)
            elif provider == 'TheTVDB':
                title, year = library.movie_search_terms(phrase)
                entries = [entry for entry in library.tvdb_movies(library.tvdb_login(*tvdb_credentials), title)
                           if not year or str(entry.get('year') or '') == year]
                selection = choose_tvdb_result('Choose the matching TheTVDB movie.', [
                    f'{entry["name"]} · {entry.get("year", "")} · {entry["tvdb_id"]}' for entry in entries])
                if selection is not None:
                    apply_tvdb_movie(record, entries[selection])
                used.add(provider)
            elif provider == 'TMDB':
                token = tmdb_token() or dialog(
                    'return text returned of (display dialog "Enter your TMDB API read access token" '
                    'default answer "" with hidden answer buttons {"Skip", "Continue"} '
                    'default button "Continue" cancel button "Skip")')
                if not token or not token.strip():
                    used.add(provider)
                    continue
                entries = library.tmdb_movies(token.strip(), phrase)
                selection = choose_catalog_result('Choose the matching TMDB movie.', [
                    f'{entry["title"]} · {entry.get("release_date", "")} · {entry["id"]}' for entry in entries])
                if selection is None:
                    continue
                entry = library.tmdb_movie_details(token.strip(), entries[selection]['id'])
                apply_tmdb_movie(record, entry)
                ratings = library.tmdb_regional_ratings(entry)
                if ratings and dialog(
                        'return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Keep Existing", "Add Ratings"} default button "Keep Existing" '
                        'cancel button "Keep Existing")',
                        'Add these release-specific TMDB certifications alongside existing ratings?\n\n' +
                        ', '.join(sorted({f'{item["territory"]} {item["label"]}' for item in ratings}))) == 'Add Ratings':
                    current = record.setdefault('parental_age_rating', {'schema_version': 1, 'ratings': []})['ratings']
                    current.extend(item for item in ratings if item not in current)
                used.add(provider)
        except (OSError, ValueError, TypeError, KeyError) as error:
            catalog_lookup_failed(provider, error, retry=True)


# Allow a reviewed provider ID after validating its format.
def enter_catalog_id(record, provider, pattern):
    previous = str(record.get('ids', {}).get(provider, ''))
    value = dialog('return text returned of (display dialog (item 1 of argv) '
                   'default answer (item 2 of argv) buttons {"Cancel", "Continue"} '
                   'default button "Continue" cancel button "Cancel")',
                   f'{provider.upper()} ID (optional)', previous)
    if value is None:
        return False
    value = value.strip()
    if value and not re.fullmatch(pattern, value):
        raise ValueError(f'Unexpected {provider.upper()} ID.')
    if value:
        record.setdefault('ids', {})[provider] = value
    return True


# Resolve the native tools required to read and verify MKV tags.
def matroska_package_tools():
    try:
        return tool('mkvpropedit'), tool('mkvextract'), packet_hashes
    except RuntimeError as error:
        raise RuntimeError('Install MKVToolNix to write and verify native MKV tags.') from error


# Run catalog lookup and artwork selection before saving a verified library package.
def library_ui(source, log_path, *, metadata_only=False):
    matroska_tools = matroska_package_tools() if source.suffix.lower() == '.mkv' else None
    record = library.from_embedded(source, probe, matroska_tools[1] if matroska_tools else None)
    if record['type'] == 'movie':
        episode = library.episode_from_filename(source)
        if episode:
            match = dialog('return button returned of (display dialog (item 1 of argv) '
                           'buttons {"Cancel", "Keep as Movie", "Use Episode"} '
                           'default button "Use Episode" cancel button "Cancel")',
                           f'Use this episode identification from the filename?\n\n{episode["show"]} '
                           f'S{episode["season"]:02}E{episode["episode"]:02} · {episode["title"]}')
            if match is None:
                return
            if match == 'Use Episode':
                record.update(episode)
    elif record['type'] == 'episode':
        apply_filename_episode(record, library.episode_from_filename(source))
    if lookup_library_metadata(record, allow_manual_id=True, source=source) is False:
        return
    if record['type'] == 'movie':
        for provider, pattern in (('tmdb', r'[0-9]+'), ('imdb', r'tt[0-9]+')):
            if not enter_catalog_id(record, provider, pattern):
                return

    assets = library.local_artwork(source)
    catalog_images = record.pop('catalog_artwork', {})
    if catalog_images and dialog(
            'return button returned of (display dialog (item 1 of argv) '
            'buttons {"Keep Existing", "Download Artwork"} default button "Keep Existing" '
            'cancel button "Keep Existing")',
            'Download artwork from the selected catalog match? This will replace the corresponding '
            'artwork in the new package.') == 'Download Artwork':
        for role, url in catalog_images.items():
            try:
                extension, image = library.catalog_artwork(url)
                if role == 'fanart' and extension != '.jpg':
                    continue
                assets.pop(role + '.jpg', None)
                assets.pop(role + '.png', None)
                assets[role + extension] = image
                record.setdefault('sources', {})[role + '_artwork'] = url
            except (OSError, ValueError) as error:
                progress(f'Could not download the catalog {role}. {error}')
    art_choice = dialog('return button returned of (display dialog "Add local artwork?" '
                        'buttons {"Cancel", "Use Existing Artwork", "Choose Artwork"} '
                        'default button "Use Existing Artwork" cancel button "Cancel")')
    if art_choice is None:
        return
    if art_choice == 'Choose Artwork':
        artwork_roles = [('poster', 'PNG, JPEG, SVG, AVIF, HEIC, JPEG XL or WebP'), ('fanart', 'JPEG'),
                         ('landscape', 'JPEG or PNG'), ('clearlogo', 'PNG')]
        if record['type'] == 'episode' and record.get('season') is not None:
            number = int(record['season'])
            season_art = f'season{number:02d}-poster' if number else 'season-specials-poster'
            artwork_roles.append((season_art, 'JPEG or PNG'))
        for role, hint in artwork_roles:
            selected = dialog('return POSIX path of (choose file with prompt (item 1 of argv))',
                              f'Choose {role} ({hint}), or Cancel to skip.')
            if selected is None:
                continue
            if role == 'poster':
                # The poster may be any accepted picture (D-130); JPEG and PNG are kept, the rest becomes a JPEG (D-131).
                extension, raw, lines = library.chosen_poster(selected)
                for line in lines:
                    progress(f'Poster: {line}')
                for old_name in (role + '.jpg', role + '.png'):
                    assets.pop(old_name, None)
                assets[role + extension] = raw
                continue
            raw = Path(selected).read_bytes()
            extension = '.jpg' if raw.startswith(b'\xff\xd8') else '.png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else ''
            allowed = {'fanart': ('.jpg',), 'clearlogo': ('.png',)}.get(role, ('.jpg', '.png'))
            if extension not in allowed:
                raise ValueError(f'{role} must be {hint}.')
            for old_name in (role + '.jpg', role + '.png'):
                assets.pop(old_name, None)
            assets[role + extension] = raw
    transform = None
    flacs = []
    if not metadata_only and source.suffix.lower() == '.mp4':
        info = probe(source)
        iamf_tracks = iamf_track_indices(info)
        flacs = [track for track in info['streams'] if track.get('codec_name') == 'flac']
    if len(flacs) == 1:
        flac = flacs[0]
        alac = [track for track in info['streams'] if track.get('codec_name') == 'alac'
                and track.get('channels') == flac.get('channels')
                and track.get('sample_rate') == flac.get('sample_rate')
                and user_tags(track).get('language', 'und') == user_tags(flac).get('language', 'und')]
        if alac and flac['index'] not in iamf_tracks and not is_spatial_audio(flac):
            detect_auro(source.name, source, info, [flac])
        if alac and holds_auro(flac):
            progress(f'Track {flac["index"] + 1} {auro_reason(flac)}, so removing this original lossless track is '
                     f'not offered. Both tracks are kept.{auro_setting_way(flac)}')
        if alac and flac['index'] not in iamf_tracks and not is_spatial_audio(flac) and not holds_auro(flac):
            choice = dialog('return button returned of (display dialog (item 1 of argv) '
                            'buttons {"Cancel", "Remove FLAC", "Keep Both"} '
                            'default button "Keep Both" cancel button "Cancel")',
                            f'FLAC track {flac["index"] + 1} has a possible ALAC counterpart. '
                            'Remove FLAC only if you have confirmed it is the same audio program. '
                            'Matching channel counts do not verify speaker layout or PCM.')
            if choice == 'Remove FLAC':
                choice = flac_removal_tools()
            if choice is None:
                return
            if choice == 'Remove FLAC':
                transform = lambda target: remove_verified_flac(target, flac['id'])
    # The setting "Make MP4 and MOV files web-optimised" decides; there is no question here any more (D-116). A file
    # that already is fast start stays so, and so does one whose index a FLAC removal rewrites.
    faststart = None
    if matroska_tools is None:
        faststart = layout_step(keep_fast_start=bool(transform) or library.movie_layout(source)['fast_start'])
    previews = 'Skip'
    if not metadata_only:
        previews = dialog('return button returned of (display dialog "Generate Jellyfin seek previews? '
                          'This can take several minutes." buttons {"Cancel", "Skip", "Generate"} '
                          'default button "Skip" cancel button "Cancel")')
        if previews is None:
            return
    destination = dialog('return POSIX path of (choose folder with prompt (item 1 of argv))',
                         f'Choose where to save the library package. It is a new folder named "{source.stem} - library package".')
    if destination is None:
        return
    output = Path(destination) / (source.stem + ' - library package')
    print('Writing media tags and library files…', flush=True)
    res = library.package(source, output, record, probe, assets,
                          generate_preview if previews == 'Generate' else None, faststart, transform,
                          matroska_tools=matroska_tools)
    progress(f'Saved tagged copy and sidecars: {output}')
    confirm_completion('Library package saved', f'{res["quality"]} · {res["width"]} × {res["height"]}\n{output}',
                       output, log_path)


# Locate the legacy Advanced preset within the app’s support directory.
def remux_preset_path():
    return Path.home() / 'Library/Application Support/MacRemuxHelper/remux-preset.json'


# Validate the saved preset and accept both legacy and current caption formats.
def read_remux_preset():
    try:
        data = json.loads(remux_preset_path().read_text(encoding='utf-8'))
        if (isinstance(data, dict) and data.get('container') in ('MKV', 'MP4', 'MOV')
                and all(type(data.get(key)) is bool for key in
                        ('copy_audio', 'timed_text'))
                and (type(data.get('cea_companions')) is bool or data.get('cea_companions') in
                     ([], [608], [708], [608, 708]))
                and data.get('mkv_subtitle_codec') in (None, 'subrip', 'ass')):
            selected = data.get('auto_titles')
            if type(selected) is bool or (isinstance(selected, list)
                    and all(isinstance(kind, str) and kind in TRACK_TITLE_TYPES for kind in selected)):
                data['auto_titles'] = sorted(title_types(selected))
                return data
    except (OSError, ValueError):
        pass
    return None


# Write a reusable Advanced preset for a subsequent interactive remux.
def save_remux_preset(data):
    destination = remux_preset_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with job_control.staging('.meedya-captions-', destination.parent) as folder:
        staged = Path(folder) / destination.name
        staged.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        staged.replace(destination)


# Run the Terminal or Advanced workflow, applying selected options to one file.
def main(source_path=None):
    detail_approval.update(accepted=set(), confirm=confirm_lost_details)
    log_path, log_handler = start_run_log()
    progress(f'Run log: {log_path}')
    try:
        source = source_path or dialog('return POSIX path of (choose file with prompt "Choose an MKV, MP4 or MOV")')
        if source is None:
            return
        LOG.info('Selected source: %s', source)
        if not check_dependencies():
            return
        source = Path(source)
        if source.suffix.lower() not in VIDEO_INPUTS:
            raise RuntimeError('Choose an MKV, MP4, M4V or MOV source file.')
        revision = file_revision(source)
        movie = probe(source)
        if same_container(movie, source.suffix.lower()):
            workflow = dialog('return button returned of (display dialog "What would you like to do with this file?" '
                              'buttons {"Cancel", "Tag and Package", "Edit or Remux"} '
                              'default button "Edit or Remux" cancel button "Cancel")')
            if workflow is None:
                return
            if workflow == 'Tag and Package':
                library_ui(source, log_path)
                return
            if source.suffix.lower() in QUICKTIME_EXTENSIONS:
                edit = dialog('return button returned of (display dialog "Edit tracks or attach authored captions?" '
                              'buttons {"Cancel", "Attach Captions", "Remux"} '
                              'default button "Remux" cancel button "Cancel")')
                if edit is None:
                    return
                if edit == 'Attach Captions':
                    caption_attachment_ui(source, log_path)
                    return
        summary = describe(movie)
        chapter_changes = timestamp_chapter_titles(movie)
        if chapter_changes:
            summary = f'{len(chapter_changes)} timestamp-only chapter titles will be renamed.\n\n' + summary
        if source.suffix.lower() == '.mkv' and 'mp4' in movie['format']['format_name'].split(','):
            summary = ('This source contains QuickTime/MP4 data despite its .mkv extension. '
                       'Choose the container for the new file.\n\n' + summary)
        progress(summary)
        visible = summary.splitlines()[:14]
        if len(visible) < len(summary.splitlines()):
            visible.append('Full track list is in the Terminal window.')
        preset = read_remux_preset()
        if preset:
            selection = dialog('return button returned of (display dialog (item 1 of argv) '
                               'buttons {"Cancel", "Customize", "Use Preset"} '
                               'default button "Use Preset" cancel button "Cancel")',
                               f'Use the saved {preset["container"]} remux settings?\n\n' + '\n'.join(visible))
            if selection is None:
                return
            if selection != 'Use Preset':
                preset = None
        formats = ['MKV', 'MP4', 'MOV']
        selected = None if preset else choose_catalog_result(
            'Choose the output container.\n\n' + '\n'.join(visible), formats, confirm='Continue')
        if not preset and selected is None:
            return
        choice = preset['container'] if preset else formats[selected]
        extension = '.' + choice.lower()
        approved_audio_changes = {}
        options = {} if preset and preset['copy_audio'] else choose_aac(source, extension, approved_audio_changes)
        if options is None:
            return
        alac_tracks = set() if preset and preset['copy_audio'] else choose_alac(source, extension, approved_audio_changes)
        if alac_tracks is None:
            return
        flac_tracks = set()
        if not preset and any(is_lossless_source(track) and track.get('codec_name') != 'flac'
                              for track in movie['streams']):
            flac = dialog('return button returned of (display dialog (item 1 of argv) '
                          'buttons {"Cancel", "Skip FLAC", "Choose FLAC Tracks"} '
                          'default button "Skip FLAC" cancel button "Cancel")',
                          'Optionally add verified FLAC companions for lossless audio.')
            if flac is None:
                return
            if flac == 'Choose FLAC Tracks':
                flac_tracks = choose_alac(source, extension, approved_audio_changes, codec='flac')
                if flac_tracks is None:
                    return
        track_order = None
        if not preset and len(movie['streams']) > 1:
            order = dialog('return text returned of (display dialog (item 1 of argv) '
                           'default answer "" buttons {"Cancel", "Continue"} '
                           'default button "Continue" cancel button "Cancel")',
                           'Leave blank to keep the original track order, or enter all original track numbers '
                           'in the desired order, separated by commas. New companions follow their source.')
            if order is None:
                return
            if order.strip():
                if not re.fullmatch(r'\s*\d+\s*(?:,\s*\d+\s*)*', order):
                    raise ValueError('Enter track numbers separated by commas.')
                track_order = [int(number) - 1 for number in order.split(',')]
        alac_replacements = {}
        pairs = [(slot, donor) for slot, donor in alac_replacement_pairs(movie)
                 if slot not in options and slot not in flac_tracks]
        if not preset and pairs:
            # A protected track is never offered for replacement.
            slots = {slot for slot, _ in pairs}
            detect_auro(source.name, source, movie, [track for track in movie['streams'] if track['index'] in slots])
            kept = [track for track in movie['streams'] if track['index'] in slots and auro_protection(track)]
            for track in kept:
                progress(auro_replacement_refusal(track))
            pairs = [(slot, donor) for slot, donor in pairs if slot not in {track['index'] for track in kept}]
        if not preset and pairs:
            selection = choose_catalog_result(
                'Optional ALAC replacement. Choose only tracks you know contain the same mix. '
                'The old slot is replaced in the new output and the donor track is kept. Skip keeps all tracks.',
                [f'Replace ALAC track {slot + 1} using track {donor + 1}' for slot, donor in pairs])
            if selection is not None:
                slot, donor = pairs[selection]
                alac_replacements[slot] = donor
        matrix_tracks = set()
        matrix_candidates = [track for track in movie['streams']
                             if matrix_source(track, iamf_track_indices(movie))
                             and track['index'] not in options and track['index'] not in alac_replacements]
        if not preset and matrix_candidates:
            detect_auro(source.name, source, movie, matrix_candidates)
            for track in filter(holds_auro, matrix_candidates):
                progress(auro_copy_blocker(track, 'ac3', {}))
            matrix_candidates = [track for track in matrix_candidates if not holds_auro(track)]
        if not preset and matrix_candidates:
            selection = choose_catalog_result(
                'Optional Pro Logic II stereo downmix. Choose a source to add Dolby Digital and AAC '
                'matrix companions. Skip keeps the current choices.',
                [f'Track {track["index"] + 1} · {track["codec_name"].upper()} · {track["channel_layout"]}'
                 for track in matrix_candidates])
            if selection is not None:
                matrix_tracks.add(matrix_candidates[selection]['index'])
        auto_titles = title_types(preset['auto_titles']) if preset else choose_title_types(movie)
        if auto_titles is None:
            return
        same_format = extension == source.suffix.lower() and same_container(movie, extension)
        mkv_subtitle_codec = None
        if extension == '.mkv' and any(s.get('codec_name') in {'subrip', 'ass', 'ssa', 'mov_text'} for s in movie['streams']):
            if preset:
                mkv_subtitle_codec = preset.get('mkv_subtitle_codec')
            else:
                subtitles = dialog('return button returned of (display dialog (item 1 of argv) '
                                   'buttons {"Copy Only", "Add SRT", "Add ASS"} '
                                   'default button "Copy Only" cancel button "Copy Only")',
                                   'Keep the original subtitle tracks and optionally add text companions. '
                                   'The app checks decoded text and timing. Placement and advanced styling may differ.')
                mkv_subtitle_codec = {'Add SRT': 'subrip', 'Add ASS': 'ass'}.get(subtitles)
        positioned_ass = {}
        bitmap_tracks = [s for s in movie['streams'] if s.get('codec_name') in BITMAP_SUBTITLE_CODECS]
        if extension == '.mkv' and bitmap_tracks:
            add_ass = dialog('return button returned of (display dialog (item 1 of argv) '
                             'buttons {"Keep Original Only", "Add Reviewed ASS"} default button "Keep Original Only" '
                             'cancel button "Keep Original Only")',
                             'Add a reviewed positioned ASS companion alongside an original bitmap subtitle?')
            if add_ass == 'Add Reviewed ASS':
                for stream in bitmap_tracks:
                    index = stream['index']
                    path = dialog('return POSIX path of (choose file with prompt (item 1 of argv))',
                                  f'Select the reviewed ASS for track {index + 1}. Cancel skips this track.')
                    if path:
                        positioned_ass[index] = path
        bitmap_crop = None
        if extension == '.mkv' and any(s.get('codec_name') == 'hdmv_pgs_subtitle' for s in movie['streams']):
            bitmap_crop = ask_pgs_crop()
        lyrics = None
        if not preset and dialog(
                'return button returned of (display dialog "Add synchronized lyrics from an LRC file?" '
                'buttons {"Skip", "Add Lyrics"} default button "Skip" cancel button "Skip")') == 'Add Lyrics':
            lrc = dialog('return POSIX path of (choose file with prompt "Choose a synchronized LRC file" '
                         'of type {"lrc"})')
            if lrc is None:
                return
            code = dialog('return text returned of (display dialog "Enter the three-letter lyrics language code" '
                          'default answer "und" buttons {"Cancel", "Continue"} default button "Continue" '
                          'cancel button "Cancel")')
            if code is None:
                return
            lyrics = lrc, code.strip().lower()
        track_changes = any(options.values()) or bool(
            alac_tracks or flac_tracks or track_order or alac_replacements or matrix_tracks or bitmap_crop or positioned_ass or lyrics)
        replacing = False
        if same_format and not (auto_titles or track_changes or chapter_changes or mkv_subtitle_codec):
            save = dialog('return button returned of (display dialog (item 1 of argv) '
                          'buttons {"Done", "Save New Copy"} default button "Done" cancel button "Done")',
                          f'No track changes were requested. Your existing {extension[1:].upper()} is ready to use.')
            if save != 'Save New Copy':
                return
        elif same_format and can_replace_source(source):
            save = dialog('return button returned of (display dialog (item 1 of argv) '
                          'buttons {"Cancel", "Save New Copy", "Update Existing File"} '
                          'default button "Save New Copy" cancel button "Cancel")',
                          f'Update the existing file?\n\n{source}\n\n'
                          'This replaces the file at the same path after verification. '
                          'A separate backup is not kept.')
            if save is None:
                return
            replacing = save == 'Update Existing File'
        if replacing and auto_titles and not (track_changes or chapter_changes or mkv_subtitle_codec):
            edit_tools = mkv_title_edit_tools(source, movie, extension, options, alac_tracks)
            if extension in QUICKTIME_EXTENSIONS or edit_tools:
                try:
                    if extension in QUICKTIME_EXTENSIONS:
                        message = edit_mp4_titles(source, movie, revision, auto_titles)
                    else:
                        message = edit_mkv_titles(source, movie, revision, *edit_tools, auto_titles=auto_titles)
                except (ValueError, RuntimeError, OSError) as error:
                    progress(f'Title-only edit unavailable. Trying a verified remux. {error}')
                else:
                    confirm_completion('Verified track titles', message, source.parent, log_path)
                    return
        pgs_sidecars = extension in QUICKTIME_EXTENSIONS and any(
            s.get('codec_name') in BITMAP_SUBTITLE_CODECS for s in movie['streams'])
        pgs_ocr = False
        reviewed_subtitles = {}
        subtitle_positions = {}
        check_mux_compatibility(movie, extension, pgs_sidecars)
        if pgs_sidecars:
            subtitles = dialog('return button returned of (display dialog (item 1 of argv) '
                               'buttons {"Cancel", "Save Bitmap Sidecars", "Also Draft OCR"} '
                               'default button "Save Bitmap Sidecars" cancel button "Cancel")',
                               'Keep the original subtitle images and timing in verified bitmap sidecars beside '
                               'the MP4? The manifest records language, names and flags. '
                               'Also Draft OCR saves text for review alongside the originals. '
                               'It requires Xcode tools and pkg-config with FFmpeg and libpng.')
            if subtitles is None:
                return
            pgs_ocr = subtitles == 'Also Draft OCR'
            if not pgs_ocr:
                review = dialog('return button returned of (display dialog (item 1 of argv) '
                                'buttons {"Cancel", "Sidecars Only", "Add Reviewed SRT"} '
                                'default button "Sidecars Only" cancel button "Cancel")',
                                'If you have proofread SRT subtitles, you can add them to the output as timed text '
                                'alongside the separate bitmap originals.')
                if review is None:
                    return
                if review == 'Add Reviewed SRT':
                    for stream in movie['streams']:
                        if stream.get('codec_name') not in BITMAP_SUBTITLE_CODECS:
                            continue
                        tags = user_tags(stream)
                        label = tags.get('title') or tags.get('language', 'und')
                        path = dialog('return POSIX path of (choose file with prompt (item 1 of argv))',
                                      f'Select the reviewed SRT for bitmap track {stream["index"] + 1} '
                                      f'({label}). Cancel skips this track.')
                        if path is not None:
                            reviewed_subtitles[stream['index']] = path
                            choice = dialog(
                                'return button returned of (display dialog (item 1 of argv) '
                                'buttons {"Cancel", "Standard Text", "Use Cue Positions"} '
                                'default button "Standard Text" cancel button "Cancel")',
                                'Use the matching OCR review JSON to preserve cue positions in the MP4? '
                                'The reviewed SRT must keep the original cue times.')
                            if choice is None:
                                return
                            if choice == 'Use Cue Positions':
                                geometry = dialog('return POSIX path of (choose file with prompt '
                                                  '"Choose the matching OCR review JSON")')
                                if geometry is None:
                                    return
                                subtitle_positions[stream['index']] = geometry
        timed_text = extension in QUICKTIME_EXTENSIONS and any(s.get('codec_name') == 'subrip' for s in movie['streams'])
        cea_companions = False
        if timed_text and not (preset and preset['timed_text']):
            subtitles = dialog('return button returned of (display dialog (item 1 of argv) '
                               'buttons {"Cancel", "Convert Subtitles"} '
                               'default button "Convert Subtitles" cancel button "Cancel")',
                               'Convert the SubRip tracks to MP4 timed text? The app verifies text and cue timing. '
                               'MP4 or MOV may enable the first subtitle when the source has no default.')
            if subtitles is None:
                return
        if extension in QUICKTIME_EXTENSIONS and not replacing and (timed_text or reviewed_subtitles):
            if preset:
                cea_companions = preset['cea_companions']
            else:
                cea_companions = choose_cea_formats(embedded=False)
                if cea_companions is None:
                    return
        if extension == '.mkv' and not replacing and embedded_cea_video(movie) is not None and any(
                stream.get('codec_name') in EMBEDDED_CEA_TEXT for stream in movie['streams']):
            if preset:
                cea_companions = preset['cea_companions']
            elif embedded_caption_capability(source, movie) != 'embedded-cea':
                cea_companions = choose_cea_formats(embedded=True)
                if cea_companions is None:
                    return
        if cea_companions and extension in QUICKTIME_EXTENSIONS:
            try:
                ready = ensure_cea_gstreamer((708, 608) if cea_companions is True else cea_companions)
                reason = 'CEA caption creation is unavailable.'
            except (RuntimeError, OSError) as error:
                ready = False
                reason = str(error)
                progress(reason)
            if not ready:
                fallback = dialog('return button returned of (display dialog (item 1 of argv) '
                                  'buttons {"Cancel", "Timed Text Only"} default button "Timed Text Only" '
                                  'cancel button "Cancel")',
                                  f'{reason} Continue this remux with timed text only?')
                if fallback != 'Timed Text Only':
                    return
                cea_companions = False
        destination = source if replacing else dialog('return POSIX path of (choose file name with prompt "Save a new copy" '
                             'default name (item 1 of argv))', f'{source.stem}_remux{extension}')
        if destination is None:
            return
        if Path(destination).suffix.lower() != extension:
            raise RuntimeError(f'Use the {extension} extension for this output.')
        subtitle_crop = None
        adjust_bitmap = False
        if pgs_sidecars and any(s.get('codec_name') == 'hdmv_pgs_subtitle' for s in movie['streams']):
            adjust_bitmap = dialog(
                'return button returned of (display dialog (item 1 of argv) '
                'buttons {"Keep Original Only", "Also Adjust PGS"} default button "Keep Original Only" '
                'cancel button "Keep Original Only")',
                'If the video was cropped, you can create an additional crop-adjusted PGS sidecar. '
                'The app keeps the original and skips any adjusted version that would clip a subtitle.') == 'Also Adjust PGS'
        if subtitle_positions or adjust_bitmap:
            crop_values = dialog('return text returned of (display dialog (item 1 of argv) '
                                 'default answer "" buttons {"Cancel", "Continue"} '
                                 'default button "Continue" cancel button "Cancel")',
                                 'If this video was cropped, enter the pixels removed from the original '
                                 'subtitle canvas in left, top, right, bottom order. '
                                 'Leave blank to use the whole canvas.')
            if crop_values is None:
                return
            if crop_values.strip():
                if not re.fullmatch(r'\s*\d+\s*(?:,\s*\d+\s*){3}', crop_values):
                    raise ValueError('Enter four nonnegative crop margins separated by commas.')
                crop = tuple(map(int, crop_values.split(',')))
                if subtitle_positions:
                    subtitle_crop = crop
                if adjust_bitmap and any(crop):
                    bitmap_crop = crop
        message = remux(source, destination, progress, options,
                        alac_tracks, approved_audio_changes, auto_titles=auto_titles,
                        confirm_fallbacks=confirm_existing_fallbacks, replace_revision=revision if replacing else None,
                        pgs_sidecars=pgs_sidecars, pgs_ocr=pgs_ocr, reviewed_subtitles=reviewed_subtitles,
                        subtitle_positions=subtitle_positions, subtitle_crop=subtitle_crop,
                        bitmap_crop=bitmap_crop, positioned_ass=positioned_ass, lyrics=lyrics,
                        cea_companions=cea_companions, mkv_subtitle_codec=mkv_subtitle_codec,
                        flac_tracks=flac_tracks, track_order=track_order, alac_replacements=alac_replacements,
                        matrix_tracks=matrix_tracks, confirm_text_sidecars=confirm_text_subtitle_sidecars,
                        confirm_standard_placement=confirm_standard_subtitle_placement)
        if message is None:
            return
        if not preset:
            save = dialog('return button returned of (display dialog (item 1 of argv) '
                          'buttons {"No", "Save Preset"} default button "No" cancel button "No")',
                          'Save the format, track naming and subtitle choices for future remuxes? '
                          'Audio choices will be asked per track if you added or replaced audio.')
            if save == 'Save Preset':
                try:
                    save_remux_preset({'container': choice, 'auto_titles': sorted(auto_titles),
                                       'copy_audio': not track_changes, 'timed_text': timed_text,
                                       'cea_companions': cea_companions, 'mkv_subtitle_codec': mkv_subtitle_codec})
                except OSError as error:
                    progress(f'The export was saved. Could not save the preset: {error}')
        output = Path(destination).resolve()
        confirm_completion('Verified remux', message, output.parent, log_path)
    except Exception as exc:
        report_failure('Advanced workflow', exc)
        dialog('display dialog (item 1 of argv) with title "MeedyaMuxer" '
               'buttons {"OK"} with icon caution', f'{str(exc)[:1500]}\n\nLog: {log_path}')
        raise SystemExit(1)
    finally:
        LOG.info('Session ended.')
        close_run_log(log_handler)


# Ask how to handle text tracks that cannot be safely embedded.
def confirm_text_subtitle_sidecars(entries):
    details = '\n'.join(f'Track {entry["source_stream_index"] + 1} ({entry["language"]})'
                        for entry in entries)
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", "Save with Sidecars"} default button "Save with Sidecars" '
                    'cancel button "Cancel")',
                    f'These subtitle tracks cannot be verified as MP4 or MOV timed text:\n\n{details}\n\n'
                    'Keep their originals in subtitle sidecars and embed the tracks that passed?')
    return choice == 'Save with Sidecars'


# Ask permission for standard placement only after it passes verification.
def confirm_standard_subtitle_placement(stream):
    tags = user_tags(stream)
    label = tags.get('title') or tags.get('language', 'und')
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Keep as Sidecar", "Use Standard Placement"} '
                    'default button "Keep as Sidecar" cancel button "Keep as Sidecar")',
                    f'Track {stream["index"] + 1} ({label}) can be embedded with standard placement. '
                    'Its text, styling and timing passed verification with this change. '
                    'The original will be saved as a sidecar.')
    return choice == 'Use Standard Placement'


# Move a path to the system Trash with the bundled helper, and say where it went.
def trash_path(path):
    helper = Path(__file__).resolve().parent.parent / 'MacOS' / 'TrashOriginal'
    if not helper.is_file():
        raise RuntimeError('The app bundle is missing its Trash helper.')
    return Path(run(str(helper), str(path)).rstrip('\n'))


# Recheck the source revision and call the bundled system Trash helper.
def trash_original(source, revision):
    if not can_replace_source(source) or file_revision(source) != revision:
        raise RuntimeError('The source changed or is no longer eligible to move to Trash.')
    helper = Path(__file__).resolve().parent.parent / 'MacOS' / 'TrashOriginal'
    if not helper.is_file():
        raise RuntimeError('The app bundle is missing its Trash helper.')
    return Path(run(str(helper), str(source)).rstrip('\n'))


# Publish the verified replacement without overwriting a file that appears at the same path.
def trash_original_and_publish(staged, source, revision):
    # From here until the new file is in place, a working folder may hold the only copy outside the Trash. Left
    # marked so if anything goes wrong.
    # A request to stop waits until the new file is in place, whoever calls this (a metadata save, a chapter save, a
    # remux that replaces its source), and the save is then counted as done. If it fails with the original only in the
    # Trash, the working folder with the checked copy is kept, not removed.
    with job_control.unstoppable(), job_control.precious(job_control.ORIGINAL):
        _trash_original_and_publish(staged, source, revision)
        job_control.commit()


def _trash_original_and_publish(staged, source, revision):
    trashed = trash_original(source, revision)
    try:
        library.publish_file(staged, source)
    except BaseException as error:
        # Whatever went wrong, even a request to stop that slipped through, the original is put back if nothing is at
        # its place, and the checked copy is not deleted while the original is only in the Trash.
        if not os.path.lexists(source):
            try:
                library.publish_file(trashed, source)
            except OSError:
                pass
            else:
                if isinstance(error, OSError):
                    raise RuntimeError('Could not publish the replacement. The original was put back and is unchanged.') from error
                raise
        if isinstance(error, OSError):
            raise RuntimeError(f'Could not publish the replacement. The original is in Trash at {trashed}.') from error
        raise


# Treat a trickplay failure as optional and remove its incomplete staged assets.
def queued_preview(media, folder, info):
    try:
        return generate_preview(media, folder, info)
    except (ValueError, RuntimeError, OSError) as error:
        if folder.is_dir():
            shutil.rmtree(folder)
        progress(f'Skipping Jellyfin trickplay. {error}')
        return None


EMBEDDED_CEA_TEXT = {'subrip', 'ass', 'ssa'}


# Select an eligible AVC or HEVC video track with a supported frame rate.
def embedded_cea_video(movie):
    tracks = [stream for stream in movie['streams'] if is_motion_video(stream)]
    if len(tracks) != 1 or tracks[0].get('codec_name') not in embedded_captions.VIDEO_TYPES:
        return None
    video = tracks[0]
    try:
        if Fraction(video.get('avg_frame_rate', '0/1')) not in embedded_captions.RATES:
            return None
    except (ValueError, ZeroDivisionError):
        return None
    if stereo_video.is_multiview(video) or stereo_video.stereo_data(video) or stereo_video.stereo_mode(video):
        return None
    return video


# Insert verified CEA data into copied picture access units before publishing the MKV.
def embed_mkv_captions(partial, tracks, stage, formats, report, keep_details=None):
    before = probe(partial)
    video = embedded_cea_video(before)
    if video is None:
        raise ValueError('Embedded CEA requires one compatible H.264 or HEVC video track and a supported frame rate.')
    index, codec = video['index'], video['codec_name']
    rate = Fraction(video['avg_frame_rate'])
    parser = 'h264' if codec == 'h264' else 'h265'
    needed = ('matroskademux', 'matroskamux', 'cccombiner', 'cea708mux', 'capssetter',
              f'{parser}parse', f'{parser}ccinserter')
    launcher = find_cea_gstreamer((708,), needed)
    if not launcher:
        raise RuntimeError('Embedded CEA needs GStreamer with the caption encoders, muxer and video caption inserter.')
    inputs = []
    for track in tracks:
        if track.get('codec_name') not in EMBEDDED_CEA_TEXT:
            continue
        cues = subtitle_cues(partial, track['index'])
        if cues.strip():
            srt = stage / f'embedded-{track["index"]}.srt'
            srt.write_text(cues, encoding='utf-8')
            inputs.append((track, srt))
    if not inputs:
        raise ValueError('No nonempty text subtitle track is available for embedded CEA.')
    limit = 6 if 708 in formats else 2
    if len(inputs) > limit:
        raise ValueError(f'This MKV has {len(inputs)} text subtitle tracks. Embedded CEA supports up to {limit} '
                         'for these formats. Choose MP4 or MOV for independent caption tracks.')
    config = video_extradata(partial, index)
    inspect = embedded_captions.video_signature
    ffprobe = tool('ffprobe')
    report('Scanning all video packets for existing embedded captions…')
    original_picture, _, existing = inspect(ffprobe, partial, index, codec, config)
    if existing:
        raise ValueError('The full video scan found existing embedded CEA. Remux without adding captions to preserve it.')
    split, captioned, reference, final = (stage / name for name in
                                          ('plain-video.mkv', 'captioned-video.mkv', 'encoded-cc.bin', 'embedded-final.mkv'))
    ffmpeg = tool('ffmpeg')
    run(ffmpeg, '-v', 'error', '-nostdin', '-copyts', '-i', str(partial), '-map', f'0:{index}',
        '-map_chapters', '-1', '-map_metadata', '-1', '-c', 'copy', '-avoid_negative_ts', 'disabled', str(split))
    for service, (track, _) in enumerate(inputs, 1):
        language = user_tags(track).get('language', 'und')
        labels = [f'CEA-708 service {service}'] if 708 in formats else []
        if 608 in formats and service <= 2:
            labels.append(f'CEA-608 CC{(1, 3)[service - 1]}')
        report(f'Embedded {" and ".join(labels)} ← subtitle track {track["index"] + 1} ({language}).')
    embedded_captions.encode(launcher, split, [srt for _, srt in inputs], captioned, reference, codec, rate, formats, config)
    if video_extradata(captioned, 0) != config:
        raise ValueError('Caption insertion changed the video decoder configuration.')
    report('Verifying the caption services, timestamps and copied video data…')
    coded_picture, coded_timing, coded_caption = inspect(ffprobe, captioned, 0, codec, config)
    if coded_picture != original_picture:
        raise ValueError('Caption insertion changed original video data or packet timing.')
    expected = {(708, service) for service in range(1, len(inputs) + 1)} if 708 in formats else set()
    if 608 in formats:
        expected.update((608, field) for field in range(min(2, len(inputs))))
    drift = embedded_captions.verify_captions(reference, coded_caption, rate, expected)
    report(f'Maximum embedded caption scheduling shift: {float(drift):.3f}s.')
    command = [ffmpeg, '-v', 'error', '-nostdin', '-copyts', '-i', str(partial), '-i', str(captioned),
               '-map_metadata', '0', '-map_chapters', '0', '-c', 'copy', '-avoid_negative_ts', 'disabled']
    for track in before['streams']:
        number = track['index']
        command.extend(('-map', '1:v:0' if number == index else f'0:{number}',
                        f'-map_metadata:s:{number}', f'0:s:{number}'))
        flags = '+'.join(flag for flag, value in track.get('disposition', {}).items() if value)
        command.extend((f'-disposition:{number}', flags or '0'))
    run(*command, str(final))
    if keep_details:
        # This second copy drops the same Matroska details as the first, so they are written again.
        keep_details(final)
    after = probe(final)
    after['streams'] = match_attachments(before['streams'], after['streams'])
    verify_metadata(before, after)
    if stereo_video.mkv_video_signals(partial) != stereo_video.mkv_video_signals(final):
        raise ValueError('Matroska video metadata changed during caption insertion.')
    if video_extradata(final, index) != config:
        raise ValueError('The final MKV changed the video decoder configuration.')
    final_picture, final_timing, _ = inspect(ffprobe, final, index, codec, config)
    if final_picture != original_picture or final_timing != coded_timing:
        raise ValueError('The final MKV changed picture data or embedded caption timing.')
    original_hash, final_hash = packet_hashes(partial), packet_hashes(final)
    if ({key: val for key, val in original_hash.items() if key != index}
            != {key: val for key, val in final_hash.items() if key != index}):
        raise ValueError('The final MKV changed a non-video track’s packets.')
    for original, written in zip(before['streams'], after['streams']):
        verify_track_offset(original, written)
    final.replace(partial)
    report(f'Verified embedded CEA for {len(inputs)} subtitle track(s), copied video data and packet timing.')


HDR_STAGE_PROPERTIES = ('codec_name', 'pix_fmt', 'width', 'height', 'sample_aspect_ratio',
                        'bits_per_raw_sample', 'color_space', 'color_transfer', 'color_primaries',
                        'color_range')
DOVI_SIDE_DATA = 'DOVI configuration record'
DOVI_RECORD_FIELDS = ('dv_profile', 'dv_level', 'dv_bl_signal_compatibility_id',
                      'rpu_present_flag', 'el_present_flag', 'bl_present_flag')


def stream_packet_digest(path, index):
    """Combined sha256 of every packet payload of one stream, as packet_hashes computes it."""
    command = [tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-show_packets',
               '-show_entries', 'packet=data_hash', '-show_data_hash', 'sha256',
               '-of', 'compact=p=0', str(path)]
    digest = hashlib.sha256()
    count = 0
    with tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            for line in process.stdout:
                fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
                if 'data_hash' in fields:
                    digest.update(bytes.fromhex(fields['data_hash'].split(':', 1)[1]))
                    count += 1
            if status := process.wait():
                errors.seek(0)
                raise command_failure(command[0], status, errors.read())
    return digest.hexdigest()


def packet_times(path, index):
    """Return (time base, [(pts, dts, duration, flags)]) for one stream's packets."""
    data = json.loads(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index),
                          '-show_packets', '-show_entries', 'packet=pts,dts,duration,flags:stream=time_base',
                          '-of', 'json', str(path)))
    base = Fraction(data['streams'][0]['time_base'])
    return base, [(packet.get('pts'), packet.get('dts'), packet.get('duration'), packet.get('flags'))
                  for packet in data.get('packets', [])]


# Compare packet timing in rational seconds so different time bases can still match.
def same_presentation_times(first, second):
    (base_a, packets_a), (base_b, packets_b) = first, second
    if len(packets_a) != len(packets_b):
        return False
    tolerance = max(base_a, base_b) + Fraction(1, 1_000_000)
    for (pts_a, *_), (pts_b, *_) in zip(packets_a, packets_b):
        if pts_a is None or pts_b is None or abs(pts_a * base_a - pts_b * base_b) > tolerance:
            return False
    return True


def ensure_hdr_tools(needed, interactive):
    """Find dovi_tool / hdr10plus_tool, offering a Homebrew install in interactive runs."""
    found = find_hdr_tools()
    missing = sorted(set(needed) - found.keys())
    if not missing or not interactive:
        return found
    brew_dirs = tuple(dict.fromkeys(('/opt/homebrew/bin', '/usr/local/bin', *os.get_exec_path())))
    brew = find_tool('brew', brew_dirs)
    names = ' and '.join(missing)
    if not brew:
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Install Homebrew"} cancel button "Cancel")',
                        f'Dolby Vision generation needs {names}. Install Homebrew first? '
                        'The official installer opens in Terminal and may ask for your administrator password.')
        if choice != 'Install Homebrew':
            return found
        install_homebrew_in_terminal()
        brew = find_tool('brew', brew_dirs)
        if not brew:
            raise RuntimeError('Homebrew was not found after its installer ran.')
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", "Install Tools"} cancel button "Cancel")',
                    f'Dolby Vision generation needs {names}. Install with Homebrew?')
    if choice != 'Install Tools':
        return found
    progress(f'Installing {names} with Homebrew…')
    # VERIFY: confirm the Homebrew formula names (dovi_tool, hdr10plus_tool) with `brew info`.
    environment = dict(os.environ, HOMEBREW_NO_INSTALL_CLEANUP='1')
    result = subprocess.run((brew, 'install', *missing), env=environment, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError('Homebrew could not install the HDR metadata tools. Check the run log or Terminal output.')
    return find_hdr_tools()


def run_pipeline(first, second):
    """Run `first | second`, raising a readable error if either side fails."""
    with tempfile.TemporaryFile(mode='w+t') as errors_first, tempfile.TemporaryFile(mode='w+t') as errors_second:
        with subprocess.Popen(first, stdout=subprocess.PIPE, stderr=errors_first) as upstream:
            with subprocess.Popen(second, stdin=upstream.stdout, stderr=errors_second,
                                  stdout=subprocess.DEVNULL) as downstream:
                upstream.stdout.close()
                status_second = downstream.wait()
            status_first = upstream.wait()
        for command, status, errors in ((first, status_first, errors_first), (second, status_second, errors_second)):
            if status:
                errors.seek(0)
                raise command_failure(command[0], status, errors.read())


# Read the Dolby Vision decoder configuration from an FFprobe stream.
def dovi_side_data(stream):
    return next((item for item in stream.get('side_data_list', [])
                 if item.get('side_data_type') == DOVI_SIDE_DATA), None)


# Normalize side data other than Dolby Vision for preservation checks.
def non_dovi_side_data_key(stream):
    # Matroska states mastering values as decimals and MP4 in steps of 1/50000, so both go to the steps (F8, #82).
    return side_data_key([comparable_side_data(item, True) for item in significant_side_data(stream)
                          if item.get('side_data_type') != DOVI_SIDE_DATA])


def check_staged_stream(label, expected, found, expected_record):
    """Compare one staged video stream with the expected properties and Dolby Vision record."""
    for field in HDR_STAGE_PROPERTIES:
        if expected.get(field) != found.get(field):
            raise RuntimeError(f'The HDR {label} changed video property {field.replace("_", " ")}.')
    if non_dovi_side_data_key(expected) != non_dovi_side_data_key(found):
        raise RuntimeError(f'The HDR {label} changed video side data.')
    record = dovi_side_data(found)
    if (record is None) != (expected_record is None):
        raise RuntimeError(f'The HDR {label} has Dolby Vision configuration {record!r}, '
                           f'expected {expected_record!r}.')
    if record is not None and any(record.get(field) != expected_record.get(field) for field in DOVI_RECORD_FIELDS):
        raise RuntimeError(f'The HDR {label} Dolby Vision configuration {record!r} does not match {expected_record!r}.')


def verify_converted_samples(split, converted, ops, rpus, ranks, length_size):
    """Walk both files sample by sample and check exactly what changed."""
    old_layout, new_layout = hdr_metadata.read_video_track(split), hdr_metadata.read_video_track(converted)
    count = 0
    for k, (old, new) in enumerate(zip_longest(hdr_metadata.iter_samples(split, old_layout),
                                               hdr_metadata.iter_samples(converted, new_layout))):
        if old is None or new is None:
            raise RuntimeError('The converted HDR video has a different number of samples.')
        old_nals, new_nals = hdr_metadata.split_nals(old, length_size), hdr_metadata.split_nals(new, length_size)
        if hdr_metadata.core_signature(old_nals) != hdr_metadata.core_signature(new_nals):
            raise RuntimeError(f'Video sample {k + 1} changed outside the HDR metadata.')
        for kind in (hdr_metadata.RPU_NAL, hdr_metadata.EL_NAL):
            before = [nal for nal in old_nals if hdr_metadata.nal_type(nal) == kind]
            after = [nal for nal in new_nals if hdr_metadata.nal_type(nal) == kind]
            if kind == hdr_metadata.RPU_NAL and ops['generate']:
                wanted = [rpus[ranks[k]]]
            elif ops['strip_dolby_vision']:
                wanted = []
            else:
                wanted = before
            if after != wanted:
                raise RuntimeError(f'Video sample {k + 1} has unexpected Dolby Vision data.')
        wanted_plus = [] if ops['strip_hdr10plus'] else hdr_metadata.hdr10plus_payloads(old_nals)
        if hdr_metadata.hdr10plus_payloads(new_nals) != wanted_plus:
            raise RuntimeError(f'Video sample {k + 1} has unexpected HDR10+ data.')
        count += 1
    return count


def stage_hdr_video(source, stream, analysis, ops, folder, tools, report, update):
    """Write a video-only MP4 whose HEVC samples carry the requested HDR metadata.

    The video is never re-encoded. Returns the staged file and what verification needs.
    """
    folder.mkdir(parents=True)
    index, track = stream['index'], stream['index'] + 1
    split, converted = folder / 'split.mp4', folder / 'converted.mp4'
    ffmpeg = tool('ffmpeg')
    report(f'Staging video track {track} for HDR changes ({hdr_metadata.describe_ops(ops, analysis)})…')
    run(ffmpeg, '-v', 'error', '-nostdin', '-copyts', '-i', str(source), '-map', f'0:{index}',
        '-map_metadata', '-1', '-map_chapters', '-1', '-c', 'copy', '-avoid_negative_ts', 'disabled',
        '-strict', 'unofficial', '-f', 'mp4', '-n', str(split))
    staged = probe(split)['streams']
    if len(staged) != 1:
        raise RuntimeError(f'The HDR staging file for video track {track} has {len(staged)} streams.')
    source_record = dovi_side_data(stream)
    check_staged_stream(f'staging file for video track {track}', stream, staged[0], source_record)
    if stream_packet_digest(source, index) != stream_packet_digest(split, 0):
        raise RuntimeError(f'The HDR staging file changed the packets of video track {track}.')
    source_times, split_times = packet_times(source, index), packet_times(split, 0)
    if not same_presentation_times(source_times, split_times):
        raise RuntimeError(f'The HDR staging file changed the timing of video track {track}.')
    count = len(split_times[1])
    layout = hdr_metadata.read_video_track(split)
    length_size = layout['length_size']
    if len(layout['sizes']) != count:
        raise RuntimeError('The HDR staging file packet count does not match its sample table.')
    update(0.25)

    rpus = []
    level = None
    if ops['generate']:
        dovi_tool = tools['dovi_tool']
        try:
            level = hdr_metadata.dovi_level(analysis['width'], analysis['height'],
                                            Fraction(analysis['frame_rate'] or stream.get('r_frame_rate')))
        except (ValueError, ZeroDivisionError, TypeError) as error:
            raise RuntimeError(f'Could not choose a Dolby Vision level for video track {track}. {error}') from error
        command = [dovi_tool, 'generate', '-j', str(folder / 'generate.json'), '-o', str(folder / 'rpu.bin')]
        if ops['generate'] == 'hdr10plus':
            plus_json = folder / 'hdr10plus.json'
            run_pipeline([ffmpeg, '-v', 'error', '-nostdin', '-i', str(split), '-map', '0:v:0', '-c:v', 'copy',
                          '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'],
                         [tools['hdr10plus_tool'], 'extract', '-o', str(plus_json), '-'])
            scenes = len(json.loads(plus_json.read_text(encoding='utf-8')).get('SceneInfo', []))
            if scenes != count:
                raise RuntimeError(f'HDR10+ metadata frame count {scenes} does not match {count} video frames.')
            command.extend(('--hdr10plus-json', str(plus_json)))
        (folder / 'generate.json').write_text(
            json.dumps(hdr_metadata.generator_config(analysis, count, ops['generate']), indent=2),
            encoding='utf-8')
        run(*command)
        rpus = hdr_metadata.generated_rpu_nals((folder / 'rpu.bin').read_bytes(), count)
        report(run(dovi_tool, 'info', '-i', str(folder / 'rpu.bin'), '--summary').strip())
        try:
            # VERIFY: confirm the JSON field name printed by `dovi_tool info -f`.
            first = json.loads(run(dovi_tool, 'info', '-i', str(folder / 'rpu.bin'), '-f', '0'))
            if isinstance(first, dict) and first.get('dovi_profile') not in (None, 8):
                raise RuntimeError(f'dovi_tool generated profile {first.get("dovi_profile")}, expected 8.')
        except ValueError:
            LOG.info('dovi_tool info -f did not return JSON. Relying on the summary.')
    update(0.40)

    if ops['generate']:
        record = hdr_metadata.dovi_record(8, level, 1)
    elif ops['strip_dolby_vision']:
        record = None
    else:
        record = hdr_metadata.record_from_side_data(source_record) if source_record else None
    ranks = hdr_metadata.presentation_ranks([packet[0] for packet in split_times[1]]) if ops['generate'] else []
    transform_ops = {'strip_dolby_vision': ops['strip_dolby_vision'], 'strip_hdr10plus': ops['strip_hdr10plus']}
    totals = {'rpu_removed': 0, 'el_removed': 0, 'hdr10plus_removed': 0}

    # Apply the requested HDR edits to one sample and accumulate verification counters.
    def transform(k, sample):
        if ops['generate']:
            nals = hdr_metadata.split_nals(sample, length_size)
            if ops['generate'] == 'hdr10' and hdr_metadata.hdr10plus_payloads(nals):
                raise RuntimeError('HDR10+ metadata appears later in the stream. Use HDR10+ to Dolby Vision.')
            if any(hdr_metadata.nal_type(nal) == hdr_metadata.RPU_NAL for nal in nals):
                raise RuntimeError('Dolby Vision RPU data appears after the sampled frames. Re-inspect the file.')
        new, stats = hdr_metadata.transform_sample(sample, length_size, transform_ops,
                                                   rpus[ranks[k]] if ops['generate'] else None)
        for key, value in stats.items():
            totals[key] += value
        return new

    written, digest = hdr_metadata.rewrite_mp4_samples(
        split, converted, transform, record, lambda value: update(0.40 + 0.40 * value))
    if written != count:
        raise RuntimeError('The HDR rewrite changed the number of video samples.')
    if ops['strip_hdr10plus'] and not totals['hdr10plus_removed']:
        raise RuntimeError(f'No HDR10+ metadata was found in video track {track} to remove.')
    update(0.80)

    expected_record = hdr_metadata.record_fields(record) if record is not None else None
    output = probe(converted)['streams']
    if len(output) != 1:
        raise RuntimeError(f'The converted HDR file for video track {track} has {len(output)} streams.')
    check_staged_stream(f'converted file for video track {track}', staged[0], output[0], expected_record)
    if stream_packet_digest(converted, 0) != digest:
        raise RuntimeError(f'The converted HDR file for video track {track} does not match what was written.')
    if packet_times(converted, 0)[1] != split_times[1]:
        raise RuntimeError(f'The converted HDR file for video track {track} changed packet timing.')
    verify_converted_samples(split, converted, ops, rpus, ranks, length_size)
    split.unlink()
    update(1.0)
    return {'path': converted, 'digest': digest, 'source_times': source_times,
            'side_data_list': output[0].get('side_data_list', []),
            'result': hdr_metadata.predicted_result(analysis, ops), 'record': record}


# Check bounded video windows for in-band captions during queue inspection.
def embedded_caption_capability(path, movie):
    if not any(is_motion_video(stream) for stream in movie['streams']):
        return None
    # Check short windows so preparing a full-length file does not require
    # decoding it from start to finish. Captions can be intermittent.
    duration = movie['format'].get('duration')
    intervals = '%+6'
    if duration and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', duration) and float(duration) >= 30:
        intervals += f',{float(duration) / 2:.3f}%+6'
    command = (tool('ffprobe'), '-v', 'error', '-select_streams', 'V', '-analyze_frames',
               '-read_intervals', intervals, '-show_entries', 'stream=closed_captions', '-of', 'json', str(path))
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
        if result.returncode:
            return 'cea-scan-unavailable'
        streams = json.loads(result.stdout)['streams']
        if any(stream.get('closed_captions') == 1 for stream in streams):
            return 'embedded-cea'
        if any('closed_captions' in stream for stream in streams):
            return None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
        pass
    return 'cea-scan-unavailable'


# Chroma location (where the colour samples sit against the brightness samples) is written into the video's own setup
# data by the MP4 and MOV remux only once P1-B is built (D-114). Until then a wrapper's value that differs from the
# video's own statement is a loss.
def chroma_written_back(codec, own):
    return False


# What the video itself states about its chroma location: the first picture is copied as a raw stream and read by
# FFprobe. FFprobe reports "left" for a video that states nothing. None when it cannot be read.
def video_own_chroma(path, stream):
    form = {'hevc': ('hevc_mp4toannexb', 'hevc'), 'h264': ('h264_mp4toannexb', 'h264')}.get(stream.get('codec_name'))
    if not form:
        return None
    try:
        data = run_bytes(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream["index"]}',
                         '-c', 'copy', '-frames:v', '1', '-bsf:v', form[0], '-f', form[1], 'pipe:1')
        found = subprocess.run((tool('ffprobe'), '-v', 'error', '-show_entries', 'stream=chroma_location', '-of',
                                'csv=p=0', '-'), input=data, capture_output=True, timeout=60)
        return found.stdout.decode(errors='replace').strip() or None if not found.returncode else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        LOG.warning('The chroma location of the video itself could not be read.', exc_info=True)
        return None


# What a copy into each format is likely to name in the after-copy comparison, from the source alone (#177, D-113).
# Every phrase here is a loss the check after the copy will name, so that what is shown is exactly what is approved:
# names of tracks are never predicted for MP4 and MOV (they keep them), the regional language only where the path
# cannot write it back (a join), and the chroma location only when the wrapper's value differs from the video's own
# statement and cannot be written back. `for_join` says the prediction is for a join, which writes back less.
def predicted_inventory_loss(path, errors, for_join=False):
    try:
        movie = probe(path)
    except (RuntimeError, ValueError, OSError):
        return {}
    matroska = 'matroska' in movie.get('format', {}).get('format_name', '')
    result = {}
    for container, blockers in errors.items():
        extension = f'.{container.lower()}'
        if extension not in plain_copy.CONTAINERS or (blockers and 'omit' in blockers):
            continue
        found = []
        if for_join and extension in {'.mp4', '.mov'}:
            try:
                regional = source_title_languages(path, movie)
            except (OSError, RuntimeError, ValueError, KeyError, IndexError, struct.error, subprocess.SubprocessError):
                LOG.warning('Regional languages could not be read for the prediction.', exc_info=True)
                regional = {}
            found += [f'the regional language of {stream["codec_type"]} track {stream["index"] + 1}'
                      for stream in plain_copy.media_tracks(movie)
                      if '-' in regional.get(stream['index'], '') and stream['codec_type'] in {'audio', 'video', 'subtitle'}]
        if matroska and extension in {'.mp4', '.mov'}:
            for stream in plain_copy.media_tracks(movie):
                wrapper = stream.get('chroma_location')
                if stream['codec_type'] != 'video' or wrapper in inventory.UNKNOWN:
                    continue
                own = video_own_chroma(path, stream)
                # A video that states nothing reads back as "left", which is the wrapper's own value only when the video
                # was really read (HEVC and H.264, own is a word). Any other codec, or a failed read, gives no
                # exemption: MP4 then says "unspecified" (#220 S3).
                if own == wrapper or chroma_written_back(stream.get('codec_name'), own):
                    continue
                found.append(f'video track {stream["index"] + 1}: chroma location')
        found += timecode_losses(movie, extension)
        if extension == '.mkv':
            found += chapter_picture_losses(path)
        if found:
            result[container] = found
    return result


# A remux of an MP4, M4A or MOV that has chapter pictures: the copy by FFmpeg leaves out the hidden picture track, so the
# finished output gets the source's pictures through the chapter writer, when its chapters are the same ones (D-125).
CHAPTER_PICTURE_SOURCES = ('.mp4', '.m4v', '.mov', '.m4a', '.m4b')


def carry_chapter_pictures(source, partial, report):
    folder = tempfile.mkdtemp(prefix='meedya-chapter-pictures-')
    try:
        _carry_chapter_pictures(source, partial, report, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)   # the pictures are in the new file now (or were not carried)


def _carry_chapter_pictures(source, partial, report, folder):
    try:
        document, _ = chapter_files.read_mp4(source, folder)
    except (OSError, ValueError, struct.error, KeyError):
        LOG.warning('The chapter pictures of the source could not be read.', exc_info=True)
        report('The chapters of the source could not be read again, so any chapter pictures it holds were not carried '
               'into the new file.')
        return
    held = [chapter for chapter in chapters.plain_chapters(document) if chapter.get('picture')]
    if not held:
        return
    tools = chapter_tools()
    output, _ = chapter_files.read_document(partial, tools)
    wanted = chapters.plain_chapters(document)
    got = chapters.plain_chapters(output)
    if len(got) != len(wanted) or any(abs(a['start'] - b['start']) > 1_000_000 for a, b in zip(got, wanted)):
        report(f'{len(held)} chapter picture(s) of the source were not carried: the new file has other chapters.')
        return
    for new, old in zip(got, wanted):
        if old.get('picture'):
            new['picture'] = old['picture']
    output['pictureFolder'] = folder
    written = chapter_save.apply_to_output(partial, output, tools, report)
    report(f'Carried {len(held)} chapter picture(s) into the new file ({written} chapters checked).')


# Chapter pictures a source MP4, M4A or MOV holds that an MKV cannot (D-125): one phrase for each picture.
def chapter_picture_losses(path):
    if Path(path).suffix.lower() not in CHAPTER_PICTURE_SOURCES:
        return []
    try:
        document, _ = chapter_files.read_mp4(path)
    except (OSError, ValueError, struct.error, KeyError):
        return []
    phrases = []
    for position, chapter in enumerate(chapters.plain_chapters(document), 1):
        if chapter.get('picture'):
            name = next((entry['name'] for entry in chapter['names'] if entry.get('name')), 'no name')
            phrases.append(f'chapter picture: the picture of chapter {position} ({name}) in set 1 is left out')
    return phrases


# For each offered format, the recording details it would not keep.
def predicted_detail_loss(path, errors):
    if path is None:
        return {}
    return merge_losses(merge_losses(predicted_recording_loss(path, errors), predicted_inventory_loss(path, errors)),
                        predicted_cover_conversions(path, errors))


# The same, as items with a value, an effect and a severity (D-113), and the plain names the app has read until it
# shows items (`detailLoss`).
def loss_fields(path, errors):
    phrases = predicted_detail_loss(path, errors)
    try:
        movie = probe(path) if path is not None else None
    except (RuntimeError, ValueError, OSError):
        movie = None
    return {'detailLoss': phrases,
            'lossItems': {container: loss_items.items_from_phrases(names, movie, container)
                          for container, names in phrases.items() if names}}


def merge_losses(first, second):
    return {key: [*dict.fromkeys([*first.get(key, []), *second.get(key, [])])] for key in {*first, *second}}


def predicted_recording_loss(path, errors):
    matroska = Path(path).suffix.lower() in {'.mkv', '.mk3d', '.webm'}
    if not matroska and not recording_details.checked(path):
        return {}
    result = {}
    for container, blockers in errors.items():
        extension = f'.{container.lower()}'
        if not blockers or 'omit' not in blockers:
            try:
                lost = (recording_details.expected_loss(path, extension, extension in audio_export.AUDIO_OUTPUTS)
                        if recording_details.checked(path) else [])
                if matroska and extension == '.mkv':
                    lost = [*lost, *matroska_keep.expected_losses(path)]
            except (OSError, KeyError, IndexError, struct.error, ValueError, subprocess.CalledProcessError):
                LOG.warning('Recording details could not be read.', exc_info=True)
                lost = [UNREADABLE_DETAILS]
            if lost:
                result[container] = lost
    return result


# The chapter pictures of an M4A, M4B, MP4 or MOV source that an audio output cannot hold, as one item for the lists of what
# is left out (before and after saving). M4A holds them; MP3 (ID3 version 2.3), FLAC, OGG and the rest do not here.
def audio_chapter_picture_left_out(path, extension, movie=None):
    if extension == '.m4a' and not (movie is not None and audio_export.has_apac(movie)):
        return []
    held = len(chapter_picture_losses(path))
    return [f'{held} chapter picture(s)'] if held else []


# Which audio-only outputs a file can have, and what each would leave out.
def audio_format_choices(movie, path):
    errors, left_out = {}, {}
    for extension in audio_export.AUDIO_OUTPUTS:
        container = extension[1:].upper()
        try:
            left_out[container] = audio_export.plan(movie, extension,
                                                    None if path is None else Path(path).suffix.lower())[1]
            if path is not None:
                left_out[container] += audio_chapter_picture_left_out(path, extension, movie)
                left_out[container] += audio_cover_left_out(path, extension, movie)
            errors[container] = {}
        except RuntimeError as error:
            errors[container] = dict.fromkeys(('keep', 'omit'), str(error))
    return errors, left_out


# Outputs for a file that is copied as it is.
def plain_inspection(movie, path):
    errors, left_out = audio_format_choices(movie, path)
    copies = []
    for extension in plain_copy.CONTAINERS:
        container = extension[1:].upper()
        try:
            library.refuse_apac(movie)
            left_out[container] = plain_copy.plan(movie, extension)[2]
            errors[container] = {}
            copies.append(container)
        except RuntimeError as error:
            errors[container] = dict.fromkeys(('keep', 'omit'), str(error))
    return {'capabilities': sorted({stream['codec_type'] for stream in movie['streams']}),
            'formatErrors': errors, 'alacSourceGroups': [], 'container': '', 'leftOut': left_out, 'appleCopy': [],
            'plainFormats': copies, **loss_fields(path, errors), 'copyNote': 'This kind of file is copied as it is. For track options, save it '
            'as MKV first and then remux that file.',
            'tracks': [f'{stream["index"] + 1}. {stream["codec_type"]} · {stream.get("codec_name", "unknown")}'
                       for stream in movie['streams']], 'videoHdr': [],
            'programmes': inspection_programmes(movie, path), 'pictureShapes': inspection_shapes(movie, path)}


# Recordings larger than this are not scanned for picture shape changes when they are added to the list, because that
# reads the whole file. Saving them still keeps every shape (P33).
SHAPE_SCAN_LIMIT = 4_000_000_000


# The picture shapes a transport or program stream goes through, for the choice offered in the options sheet (P33).
# Empty when there is one shape, the file is too large to scan now, or the shapes cannot be read.
def inspection_shapes(movie, path):
    try:
        if Path(path).stat().st_size > SHAPE_SCAN_LIMIT:
            return []
        video = next((s for s in plain_copy.media_tracks(movie) if s['codec_type'] == 'video'), None)
        if video is None:
            return []
        end = Fraction(movie['format'].get('start_time') or 0) + Fraction(movie['format'].get('duration') or 0)
        shapes = picture_shapes.distinct(picture_shapes.runs_of(tool('ffprobe'), path, video['index'], end,
                                                                raw=raw_shape_read(movie, video)))
        if len(shapes) < 2 or any(shape['shape'][2] is None for shape in shapes):
            return []
        return [{'number': number, 'name': picture_shapes.name_shape(shape['shape']),
                 'times': picture_shapes.times(shape['runs'], shape['shape']), 'seconds': float(shape['seconds'])}
                for number, shape in enumerate(shapes, 1)]
    except (RuntimeError, ValueError, KeyError, OSError):
        return []


# The channels of a transport stream that holds several, for the chooser (P31). Empty for any other file.
def inspection_programmes(movie, path):
    try:
        if not (plain_copy.is_transport_stream(movie) and int(movie.get('format', {}).get('nb_programs') or 0) > 1):
            return []
        listed = [{'number': item['number'], 'name': item['name']} for item in usable_programmes(path, movie)]
        return listed if len(listed) > 1 else []
    except (RuntimeError, ValueError, KeyError, OSError):
        return []


# What the lossless companions of a file would be, for every output format and every speaker setting, so that the app
# shows the outcome before anything runs and only draws it (#219, D-109). Shape: {format: {'alac': {setting:
# [outcome]}, 'flac': [outcome]}}, where an outcome is {track, source, adds: [{codec, layout, title, encoder,
# upToBytes}], skipped: [{codec, reason}]}. Auro-3D is known here only from a track's name; the run examines the sound.
def companion_plans(movie, languages):
    plans = {}
    for container, extension in (('MKV', '.mkv'), ('MP4', '.mp4'), ('MOV', '.mov')):
        plans[container] = {
            'alac': {setting: plan_lossless_companions(movie, {'alac'}, extension, setting, LOG.info, languages,
                                                       choose=True)['outcomes'] for setting in SPEAKER_FALLBACKS},
            'flac': plan_lossless_companions(movie, {'flac'}, extension, None, LOG.info, languages)['outcomes']}
    return plans


# Report supported options and blockers before the user adds a file to the queue.
def queue_inspection(movie, path=None):
    # A transport stream with PGS pictures has the full options: the job copies it to a staged MKV first (P29).
    if (path is not None and Path(path).suffix.lower() in plain_copy.OTHER_INPUTS
            and not plain_copy.needs_full_workflow(movie)):
        return plain_inspection(movie, path)
    streams = movie['streams']
    capabilities = {'subtitle' if stream.get('codec_tag_string') in {'c608', 'c708'}
                    else stream['codec_type'] for stream in streams}
    if path is not None and (caption_status := embedded_caption_capability(path, movie)):
        capabilities.add(caption_status)
    if (embedded_cea_video(movie) is not None and 'embedded-cea' not in capabilities
            and any(stream.get('codec_name') in EMBEDDED_CEA_TEXT for stream in streams)):
        capabilities.add('mkv-cea-source')
    spatial = iamf_track_indices(movie)
    if any(stream.get('codec_name') in BITMAP_SUBTITLE_CODECS | {'subrip', 'ass', 'ssa', 'mov_text'}
           for stream in streams):
        capabilities.add('cea-source')
    for codec in ('alac', 'flac'):
        if any(is_lossless_source(track) and track.get('codec_name') != codec
               and not needs_spatial_render(track, spatial) for track in streams):
            capabilities.add(f'companion-{codec}')
    hdr_streams = []
    if path is not None:
        for index, analysis in analyze_movie_hdr(path, movie).items():
            for action in analysis['eligible']:
                capabilities.add('hdr-' + action)
            hdr_streams.append({
                'stream': index, 'track': analysis['track'], 'codec': analysis['codec'],
                'summary': analysis['summary'], 'formats': analysis['formats'],
                'dolbyVision': analysis['dolby_vision'],
                'eligible': sorted(analysis['eligible']), 'reasons': analysis['reasons']})
        capabilities.update(f'tool-{name}' for name in find_hdr_tools())
    errors, left_out = audio_format_choices(movie, path)
    try:
        library.refuse_apac(movie)
        left_out['WEBM'] = plain_copy.plan(movie, '.webm')[2]
        errors['WEBM'] = {}
    except RuntimeError as error:
        errors['WEBM'] = dict.fromkeys(('keep', 'omit'), str(error))
    for extension in MEDIA_MUXERS:
        container = extension[1:].upper()
        blockers = errors[container] = {}
        for keep in (True, False):
            relevant = [stream for stream in streams if keep or (
                stream['codec_type'] != 'subtitle' and stream.get('codec_tag_string') not in {'c608', 'c708'})]
            try:
                check_mux_compatibility(dict(movie, streams=relevant), extension, pgs_sidecars=True)
                if path is not None:
                    check_native_video_compatibility(path, movie, extension)
            except RuntimeError as error:
                blockers['keep' if keep else 'omit'] = str(error)
    # Spatial video goes to MOV or MP4 as a complete copy made by macOS.
    apple_copy = []
    if (path is not None and needs_whole_copy(path, movie)
            and Path(path).suffix.lower() in audio_export.APPLE_SOURCES):
        apple_copy = ['MP4', 'MOV']
        errors.update({container: {} for container in apple_copy})
    groups, plans = [], {}
    if 'companion-alac' in capabilities or 'companion-flac' in capabilities:
        languages = source_title_languages(path, movie) if path is not None else {}
        plans = companion_plans(movie, languages)
        if same_container(movie, '.mkv') and 'companion-alac' in capabilities:
            candidates = queued_lossless_companions(movie, 'alac', LOG.info, languages, DEFAULT_SPEAKER_FALLBACK)
            groups = alac_source_groups(movie, candidates, languages)
    return {'capabilities': sorted(capabilities), 'formatErrors': errors, 'alacSourceGroups': groups,
            'companionPlans': plans,
            'leftOut': left_out,
            # Replacing the original is offered only for the video containers it can really replace.
            'copyNote': ('This recording has Apple spatial audio or timed data, so every track is copied as it is.'
                         if apple_copy
                         else 'WebM is written as a plain copy of the tracks.'),
            'plainFormats': ['WEBM'] if not errors['WEBM'] else [],
            **loss_fields(path, errors),
            'container': '' if apple_copy else next(
                (ext[1:].upper() for ext in MEDIA_MUXERS if same_container(movie, ext)
                 and (path is None or Path(path).suffix.lower() == ext)), ''),
            'appleCopy': apple_copy,
            'tracks': describe(movie).splitlines(), 'videoHdr': hdr_streams}


# The words a lossless companion's source goes by in a plan: the format and its speakers.
def lossless_source_name(track):
    name = track['codec_name']
    codec = track.get('profile') if name == 'dts' and track.get('profile') else {'truehd': 'Dolby TrueHD'}.get(
        name, name.upper())
    return ' '.join(part for part in (codec, track.get('channel_layout')) if part)


# The most a lossless companion can take: its length times its rate, channels and bytes per sample (#219, space check).
def companion_upper_bytes(track, target, movie):
    try:
        seconds = float(track.get('duration') or movie['format'].get('duration') or 0)
    except (TypeError, ValueError):
        return 0
    return int(seconds * target['rate'] * target['channels'] * target['depth'] / 8) if seconds > 0 else 0


# Atmos or DTS:X when a spatial track is a bed of that kind (read from its profile or title), else None.
def spatial_bed_name(track):
    tags = user_tags(track)
    labels = ' '.join([tags.get('title', ''), tags.get('handler_name', ''), track.get('profile') or ''])
    if re.search(r'\batmos\b', labels, re.I):
        return 'Atmos'
    if re.search(r'\bdts\s*:\s*x\b', labels, re.I):
        return 'DTS:X'
    return None


ROLE_TITLES = (('comment', 'Commentary'), ('descriptions', 'Audio Description'),
               ('visual_impaired', 'Audio Description'), ('dub', 'Dub'),
               ('hearing_impaired', 'Hearing Impaired'), ('karaoke', 'Karaoke'),
               ('clean_effects', 'Clean Effects'))
WIDE_TITLE_NOTE = '(side surrounds play from the front on Apple players)'


# The name of a lossless companion of a 7.1 track (D-109), or None for any other companion. It says the format and
# the speakers plainly, that an Atmos or DTS:X bed carries none of the objects, and for 7.1 wide what Apple players do.
def companion_title(source, codec, target, extended_language=None):
    if codec not in {'alac', 'flac'} or source.get('channel_layout') != '7.1' or target.get('channels') != 8:
        return None
    language, roles = audio_language_and_role(source)
    parts = [language_display_name(extended_language or user_tags(source).get('language_ietf') or language)]
    wide = target['layout'] == '7.1(wide)'
    parts.append(f'{codec.upper()} 7.1' + (' wide' if wide else ''))
    if is_spatial_audio(source) and (bed := spatial_bed_name(source)):
        parts.append(f'{bed} bed, no {bed}')
    if keeps_auro_name(source, codec):
        parts.append(AURO_LABEL)
    parts.extend(title for role, title in ROLE_TITLES if role in roles and title not in parts)
    return ' · '.join(parts) + (f' {WIDE_TITLE_NOTE}' if wide else '')


# The encoder that writes a lossless companion, named in the run log and the plan.
def companion_encoder(codec, target):
    return 'Apple ALAC' if target.get('apple_encoder') else f'FFmpeg {codec.upper()}'


MOV_FLAC_REASON = 'MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting.'
# The layouts FLAC in MP4 reads back as they were written (measured with FFmpeg: other layouts of the same channel count
# read back as the first one listed for that count, so the check after the copy would stop the job). MKV keeps any layout.
FLAC_MP4_LAYOUTS = {1: ('mono',), 2: ('stereo',), 3: ('3.0',), 4: ('quad',), 5: ('5.0(side)',), 6: ('5.1(side)',),
                    7: ('6.1',), 8: ('7.1',)}


def flac_mp4_reason(track):
    """Why FLAC cannot hold this track's speakers in MP4 (None when it can)."""
    layout, channels = track.get('channel_layout'), track.get('channels') or 0
    holds = FLAC_MP4_LAYOUTS.get(channels)
    if holds is None or layout in holds:
        return None
    named = f'the {layout} speaker layout' if layout else f'a {channels}-channel track with no named speaker layout'
    return (f'FLAC in MP4 cannot record {named}: players would read it as {holds[0]}, so the copy '
            'would not match the original. Choose MKV for a FLAC copy.')


# Whether the one change a target makes is exactly what the speaker setting allows (D-109): the 7.1 wide relabel
# or the downmix, and nothing else (a lowered bit depth or rate is never agreed by a setting).
def authorised_change(codec, target, speaker_fallback):
    changes = target['changes']
    if codec != 'alac' or len(changes) != 1:
        return False
    if speaker_fallback in WIDE_FALLBACKS:
        return changes[0] == WIDE_CHANGE and target['layout'] == '7.1(wide)'
    return speaker_fallback == 'alac-downmix' and changes[0].startswith('Downmix:')


# Plan the lossless companions of one track. wanted names the codecs asked for. Returns the targets by codec, the
# reasons for what was left out, and whether the FLAC copy is there only because ALAC cannot hold the speakers.
def plan_track_companions(track, movie, wanted, extension, speaker_fallback, layouts, languages):
    streams = movie['streams']
    targets, skipped = {}, []
    number = track['index'] + 1
    layout = track.get('channel_layout')

    # One codec: its target, or the reason it cannot be made. Equivalent tracks already in the file are not doubled.
    def attempt(codec):
        if codec not in layouts:
            return skipped.append((codec, f'The {codec.upper()} encoder is not available.'))
        if codec == 'flac' and extension == '.mp4' and (reason := flac_mp4_reason(track)):
            return skipped.append((codec, reason))
        target, reason = companion_parameters(track, codec, layouts[codec], speaker_fallback)
        if reason:
            return skipped.append((codec, reason))
        if target['changes'] and not authorised_change(codec, target, speaker_fallback):
            return skipped.append((codec, ' '.join(target['changes']) + ' Use Advanced to approve these changes.'))
        if holds_auro(track) and (blocker := auro_copy_blocker(track, codec, target)):
            return skipped.append((codec, blocker))
        group = companion_source_group(track, languages)
        equivalents = [existing for existing in streams if existing['codec_type'] == 'audio'
                       and (codec != 'alac' or companion_source_group(existing, languages) == group)]
        # A relabelled copy is looked for under its new speaker names.
        probe_track = dict(track, channel_layout=target['layout']) if target['layout'] != layout else track
        matches = set(possible_audio_matches(probe_track, equivalents, codec))
        if any(str(existing['index'] + 1) in matches
               and int(existing.get('sample_rate') or 0) == target['rate']
               and int(existing.get('bits_per_raw_sample') or existing.get('bits_per_sample') or 0) == target['depth']
               for existing in streams):
            return skipped.append((codec, f'The file already has an equivalent {codec.upper()} track.'))
        targets[codec] = target
        return None

    flac_wanted = 'flac' in wanted and track.get('codec_name') != 'flac'
    by_fallback = False
    if 'alac' in wanted and track.get('codec_name') != 'alac':
        cannot_hold = (track.get('channels') or 0) >= 7 and layout not in layouts.get('alac', ())
        if speaker_fallback is None or not cannot_hold or speaker_fallback == 'alac-downmix':
            attempt('alac')
        elif speaker_fallback == 'skip':
            skipped.append(('alac', 'Skipped: the setting "When ALAC cannot hold the speakers" is "Skip the lossless '
                                    'copy".'))
        elif speaker_fallback == 'flac':
            skipped.append(('alac', f'ALAC has no layout for {layout} speakers. The setting "When ALAC cannot hold '
                                    'the speakers" gives FLAC only.'))
        elif layout == '7.1' and track.get('channels') == 8:
            attempt('alac')
        else:
            skipped.append(('alac', f'ALAC has no layout for these speakers ({layout}).'))
        if cannot_hold and speaker_fallback in FLAC_FALLBACKS and track.get('codec_name') != 'flac':
            by_fallback = not flac_wanted
            flac_wanted = True
    if flac_wanted:
        if extension == '.mov':
            skipped.append(('flac', MOV_FLAC_REASON))
        else:
            attempt('flac')
    ordered = {codec: targets[codec] for codec in ('flac', 'alac') if codec in targets}
    return ordered, skipped, by_fallback and 'flac' in ordered


# The speaker layouts an encoder offers, read once: a plan for every output format and setting asks again and again.
@lru_cache(maxsize=8)
def lossless_encoder_layouts(codec):
    return frozenset(encoder_layouts(codec))


# Plan every lossless companion of a file for one output format and speaker setting (D-109). wanted is the set of
# codecs asked for. With choose, one source track is picked for each language and role, as the queue does; without
# it every eligible track is listed, as the inspection does. Returns the tracks that get an ALAC and a FLAC copy,
# the targets by (track index, codec), and one outcome per eligible track, in the shape the app shows.
def plan_lossless_companions(movie, wanted, extension, speaker_fallback, report, languages=None, overrides=None,
                             choose=False):
    streams = movie['streams']
    spatial = iamf_track_indices(movie)
    wanted = set(wanted)
    sources = [track for track in streams if is_lossless_source(track) and not needs_spatial_render(track, spatial)]
    result = {'alac': set(), 'flac': set(), 'targets': {}, 'outcomes': []}
    layouts = {}
    for codec in sorted(wanted | ({'flac'} if 'alac' in wanted and speaker_fallback in FLAC_FALLBACKS else set())):
        try:
            layouts[codec] = lossless_encoder_layouts(codec)
        except RuntimeError as error:
            report(f'Skipping {codec.upper()} companions. {error}')
            wanted.discard(codec)
    if not sources or not wanted or ('alac' in wanted and 'alac' not in layouts):
        return result
    plans = {}
    for track in sources:
        if wanted <= {track.get('codec_name')}:
            continue
        plans[track['index']] = plan_track_companions(track, movie, wanted, extension, speaker_fallback, layouts,
                                                      languages)
    by_index = {track['index']: track for track in sources}

    # Without choosing, every track that can be copied is a candidate. With it, one source stands for each group.
    def group_key(track):
        language, roles, separate = companion_source_group(track, languages)
        return ('track', track['index']) if separate is not None else (language, roles)

    def best(tracks):
        return min(tracks, key=lambda t: (-t['channels'], alac_source_priority(t), t['index']))

    left_out = {}
    alac = {index for index, (targets, _, _) in plans.items() if 'alac' in targets}
    if choose and 'alac' in wanted:
        chosen = choose_queued_alac_sources(movie, alac, overrides or {}, report, languages)
        left_out.update({index: ('alac', 'Another track is the ALAC source for this language and role.')
                         for index in alac - chosen})
        alac = chosen
    flac = {index for index, (targets, _, fallback) in plans.items() if 'flac' in targets and not fallback}
    extra = {index for index, (_, _, fallback) in plans.items() if fallback}
    if choose and extra:
        groups = {}
        for index in sorted(extra):
            groups.setdefault(group_key(by_index[index]), []).append(by_index[index])
        picked = set()
        for tracks in groups.values():
            with_alac = [track for track in tracks if track['index'] in alac]
            picked.add((with_alac and best(with_alac) or best(tracks))['index'])
        left_out.update({index: ('flac', 'Another track is the FLAC source for this language and role.')
                         for index in extra - picked})
        extra = picked
    flac |= extra
    for index, (targets, skipped, _) in sorted(plans.items()):
        track = by_index[index]
        adds, kept = [], list(skipped)
        for codec, target in targets.items():
            if codec == 'alac' and index not in alac or codec == 'flac' and index not in flac:
                if index in left_out and left_out[index][0] == codec:
                    kept.append(left_out[index])
                continue
            predicted = dict(track, codec_name=codec, channels=target['channels'], channel_layout=target['layout'])
            language = (languages or {}).get(index)
            adds.append({'codec': codec, 'layout': target['layout'],
                         'title': (companion_title(track, codec, target, language)
                                   or auto_track_title(track, predicted, codec, language)),
                         'encoder': companion_encoder(codec, target), 'upToBytes': companion_upper_bytes(
                             track, target, movie)})
            result['targets'][(index, codec)] = target
        result['outcomes'].append({'track': index + 1, 'source': lossless_source_name(track), 'adds': adds,
                                   'skipped': [{'codec': codec, 'reason': reason} for codec, reason in kept]})
    result['alac'] = {index for index in alac if (index, 'alac') in result['targets']}
    result['flac'] = {index for index in flac if (index, 'flac') in result['targets']}
    for outcome in result['outcomes']:
        for item in outcome['skipped']:
            if 'already has' not in item['reason'] and not item['reason'].startswith('Another track'):
                report(f'Skipping {item["codec"].upper()} for track {outcome["track"]}. {item["reason"]}')
    return result


# Choose eligible lossless sources without rendering spatial tracks implicitly. This lists every track that can be
# copied into the codec, with no source chosen for each language and role.
def queued_lossless_companions(movie, codec, report, languages=None, speaker_fallback=None, extension=None):
    return plan_lossless_companions(movie, {codec}, extension, speaker_fallback, report, languages)[codec]


# Rank lossless candidates by source detail for one language and role.
def alac_source_priority(track):
    codec = track['codec_name']
    if codec == 'dts':
        return 1 if 'DTS:X' in (track.get('profile') or '') else 2
    if codec.startswith('pcm_'):
        return 4
    return {'truehd': 0, 'flac': 3}.get(codec, 5)


# Group similar tracks so automatic companions are not duplicated.
def companion_source_group(track, languages=None):
    _, roles = audio_language_and_role(track)
    language = subtitle_language_code(track, languages or {})
    roles = tuple(sorted({'descriptions' if role == 'visual_impaired' else role for role in roles}))
    tags = user_tags(track)
    title = ' '.join(tags.get(key, '') for key in ('title', 'handler_name', 'name'))
    mix = tuple(label for label, pattern in (
        ('binaural', r'\b(?:binaural|headphone mix)\b'),
        ('isolated score', r'\b(?:isolated score|music only)\b'),
        ('alternate mix', r'\b(?:alternate mix|original mix|theatrical mix|near.field|home theater mix)\b'),
    ) if re.search(pattern, title, re.I))
    # Unknown languages and explicitly distinct mixes need their own source decisions.
    separate = track['index'] if language in {'', 'und'} or mix else None
    return language, roles, separate


# Choose one eligible AAC source per group and retain approved parameter changes.
def queued_aac_companions(movie, layouts, allow_changes, report, languages=None):
    streams = movie['streams']
    spatial = iamf_track_indices(movie)
    groups = {}
    for stream in streams:
        if (stream['codec_type'] != 'audio' or stream.get('codec_name') == 'aac'
                or needs_spatial_render(stream, spatial)):
            continue
        number = stream['index'] + 1
        if holds_auro(stream):
            report(f'Skipping AAC for track {number}. It {auro_reason(stream)}, and no lossy copy can hold Auro-3D. '
                   f'The original track is kept.{auro_setting_way(stream)}')
            continue
        target, reason = companion_parameters(stream, 'aac', layouts)
        if not reason and target['channels'] < stream['channels']:
            reason = 'Automatic AAC preserves channel count. Use Advanced to approve a downmix.'
        if reason or (target['changes'] and not allow_changes):
            report(f'Skipping AAC for track {number}. {reason or "Parameter changes are disabled."}')
            continue
        groups.setdefault(companion_source_group(stream, languages), []).append((stream, target))
    selected = {}
    for group, candidates in groups.items():
        stream, target = max(candidates, key=lambda pair: (
            pair[1]['channels'], is_lossless_source(pair[0]),
            pair[0].get('channel_layout') == pair[1]['layout'], -pair[0]['index'],
        ))
        matches = [str(existing['index'] + 1) for existing in streams if existing['codec_type'] == 'audio'
                   and existing['codec_name'] == 'aac' and companion_source_group(existing, languages) == group
                   and existing.get('channels') == target['channels']
                   and existing.get('channel_layout') == target['layout']]
        number = stream['index'] + 1
        if matches:
            report(f'Skipping AAC for track {number}. Existing AAC track(s) {", ".join(matches)} '
                   'match its language, role and planned layout.')
            continue
        selected[stream['index']] = target
        if len(candidates) > 1:
            report(f'AAC source for {language_display_name(group[0])}: track {number} '
                   f'({target["layout"]}, {"lossless" if is_lossless_source(stream) else "lossy"} source).')
    return selected


# Describe optional alternate ALAC sources for file-specific review.
def alac_source_groups(movie, candidates, languages=None):
    by_language_and_role = {}
    for track in movie['streams']:
        if track['index'] not in candidates:
            continue
        language, roles, separate = companion_source_group(track, languages)
        if separate is not None:
            continue
        by_language_and_role.setdefault((language, roles), []).append(track)
    groups = []
    for (language, roles), tracks in by_language_and_role.items():
        if len(tracks) < 2:
            continue
        ordered = sorted(tracks, key=lambda track: (-track['channels'], alac_source_priority(track), track['index']))
        role = ', '.join(role.replace('_', ' ').capitalize() for role in roles) or 'Main audio'
        choices = []
        for track in ordered:
            name = track['codec_name']
            codec = track.get('profile') if name == 'dts' else {'truehd': 'Dolby TrueHD'}.get(name, name.upper())
            title = user_tags(track).get('title')
            details = [codec, track.get('channel_layout'), title]
            choices.append({'id': track['index'], 'label': f'Track {track["index"] + 1} · '
                            + ' · '.join(detail for detail in details if detail)})
        groups.append({'id': str(tracks[0]['index']),
                       'label': f'{language_display_name(language)} · {role}', 'choices': choices})
    return groups


# Validate user overrides against the current tracks before selecting donors.
def choose_queued_alac_sources(movie, candidates, overrides, report, languages=None):
    groups = alac_source_groups(movie, candidates, languages)
    if not isinstance(overrides, dict) or overrides.keys() - {group['id'] for group in groups}:
        raise ValueError('The selected ALAC source group has changed. Reload the input to review the tracks.')
    selected = set(candidates)
    for group in groups:
        track_ids = [item['id'] for item in group['choices']]
        chosen = overrides.get(group['id'], track_ids[0])
        if type(chosen) is not int or chosen not in track_ids:
            raise ValueError('The selected ALAC source is no longer eligible. Reload the input to review the tracks.')
        selected.difference_update(track_ids)
        selected.add(chosen)
        choice = next(item['label'] for item in group['choices'] if item['id'] == chosen)
        report(f'ALAC source for {group["label"]}: {choice}.')
    return selected


# The items for the ids a job was sent with. An item the app sent back is used as it is, for the run log; an id sent
# without its item (an older app) is described from the file, so that the log always names every detail agreed.
def agreed_items(ids, given, movie, container, file=''):
    sent = {item.get('id'): item for item in given or () if isinstance(item, dict)}
    items = [sent[name] if name in sent and sent[name].get('text') else loss_items.make_item(name, movie, container, file)
             for name in sorted(ids) if name != loss_items.LEGACY_CLASS]
    return loss_items.sort_items(items)


# Execute one saved queue job, publish verified output and report progress to Swift.
# What share of a trimmed job's percentage the cut takes; the remux of the cut section takes the rest. A fixed share,
# because the section's size is not known before it is cut (D-146 asks only that the number never goes back).
TRIM_CUT_SHARE = 0.45


class ScaledProgress:
    """Stands in for standard output while a step that prints its own MEEDYA_PROGRESS runs as a part of a larger job: its
    fractions are moved into the part of the whole that it has, and everything else passes through unchanged."""

    def __init__(self, inner, low, span):
        self.inner, self.low, self.span, self.pending = inner, low, span, ''

    def write(self, text):
        self.pending += text
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            if line.startswith('MEEDYA_PROGRESS='):
                try:
                    line = f'MEEDYA_PROGRESS={self.low + self.span * min(float(line.split("=", 1)[1]), 1.0):.3f}'
                except ValueError:
                    pass
            self.inner.write(line + '\n')
        return len(text)

    def flush(self):
        self.inner.flush()

    def __getattr__(self, name):
        return getattr(self.inner, name)


def trim_request(job):
    """The (start, end) of the trim a remux job asks for, or None for no trim. A blank Start and End is no trim at all
    (D-011), and the job then takes today's path unchanged."""
    value = job.get('trim')
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('The trim must give a Start and an End.')
    start, end = join_job_trims({'trims': [value]}, 1)[0]
    return None if (start, end) == (None, None) else (start, end)


def decoded_md5(path, index):
    """The MD5 of one audio track after decoding, to compare two files that should sound exactly the same."""
    result = subprocess.run([tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}',
                             '-f', 'md5', '-'], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'Track {index + 1} of {Path(path).name} could not be decoded to compare it.')
    return result.stdout.strip()


def plain_layout(layout):
    return re.sub(r'\(.*?\)', '', str(layout or '')).strip()


def check_trimmed_audio(job, original, movie, staged, staged_movie, final, report):
    """After a trimmed remux, before anything is published: every sound track of the original is in the new file as it
    was, and the matrix and extension flags of the kept packets are unchanged (D-155). Raises ValueError, naming each
    difference, when anything is not. Compared: codec, profile, channels, layout, rate and depth with the original; the
    Dolby and DTS flags, the ambisonic marking, the decoded sound of lossless tracks and MP4 sound boxes between the cut
    section and the new file; Auro-3D detection on the new file. Packets themselves were proven by hash (D-093)."""
    result = probe(final)
    originals = [s for s in movie['streams'] if s['codec_type'] == 'audio']
    cut_tracks = [s for s in staged_movie['streams'] if s['codec_type'] == 'audio']
    finals = [s for s in result['streams'] if s['codec_type'] == 'audio']
    problems, taken, pairs = [], set(), []
    detected = {item for item in (job.get('auro_detected') or []) if type(item) is int}
    for ordinal, old in enumerate(originals):
        number = old['index'] + 1
        name = old.get('codec_name')
        candidates = [s for s in finals if s['index'] not in taken and s.get('codec_name') == name
                      and s.get('channels') == old.get('channels') and s.get('sample_rate') == old.get('sample_rate')]
        if not candidates:
            problems.append(f'sound track {number} ({name}) is not in the new file as it was')
            continue
        new = candidates[0]
        taken.add(new['index'])
        cut = cut_tracks[ordinal]
        pairs.append((ordinal, old, cut, new))
        for field in ('profile', 'bits_per_raw_sample'):
            if old.get(field) not in (None, 'unknown') and new.get(field) not in (None, 'unknown') \
                    and old[field] != new[field]:
                problems.append(f'sound track {number}: {field.replace("_", " ")} is {new[field]}, it was {old[field]}')
        if old.get('channel_layout') not in (None, 'unknown') and new.get('channel_layout') not in (None, 'unknown') \
                and plain_layout(old['channel_layout']) != plain_layout(new['channel_layout']):
            problems.append(f'sound track {number}: speaker layout is {new["channel_layout"]}, it was {old["channel_layout"]}')
        try:
            before = audio_flags.stream_flags(tool('ffmpeg'), staged, cut['index'], name, ffprobe=tool('ffprobe'))
            after = audio_flags.stream_flags(tool('ffmpeg'), final, new['index'], name, ffprobe=tool('ffprobe'))
        except (OSError, subprocess.CalledProcessError, ValueError) as error:
            problems.append(f'sound track {number}: its matrix and extension flags could not be read ({error})')
            before = after = None
        problems += [f'sound track {number}: {line}' for line in audio_flags.compare(before, after)]
        if after:
            report(f'Sound track {number} ({name}, {new.get("profile") or "no profile"}): copied exactly. Flags: '
                   + '; '.join(audio_flags.describe(key) for key in after) + '.')
        else:
            report(f'Sound track {number} ({name}, {new.get("profile") or "no profile"}): copied exactly.')
        # audio_preservation_status is not compared: measured on the same packets it gave 'unknown' in MKV and 'matrix'
        # in MP4, so a difference would say nothing about the sound. The flags above and the packet proof decide.
        if is_ambisonic(cut) != is_ambisonic(new):
            problems.append(f'sound track {number}: it is {"no longer" if is_ambisonic(cut) else "now"} marked ambisonic')
        if is_lossless_source(old) and decoded_md5(staged, cut['index']) != decoded_md5(final, new['index']):
            problems.append(f'sound track {number}: the lossless sound of the new file does not decode to the same '
                            'sound as the cut section')
        if (old['index'] in detected or is_auro_audio(old)) and may_carry_auro(new):
            state = examine_auro_tracks(final, result, [new]).get(new['index'], (None, ''))[0]
            if state != auro_detect.DETECTED:
                problems.append(f'sound track {number} was Auro-3D, and the new file no longer shows it')
    if final.suffix.lower() in QUICKTIME_EXTENSIONS and original.suffix.lower() in {'.mp4', '.m4v', '.mov'}:
        # The cut stage writes these boxes again too, so the new file is compared with the ORIGINAL's.
        before_boxes, after_boxes = mp4_audio_boxes.audio_entries(original), mp4_audio_boxes.audio_entries(final)
        if before_boxes is not None and after_boxes is not None:
            by_final = {f['index']: n for n, f in enumerate(finals)}
            matched = [(before_boxes[ordinal], after_boxes[by_final[new['index']]]) for ordinal, _, _, new in pairs
                       if ordinal < len(before_boxes) and by_final[new['index']] < len(after_boxes)]
            problems += mp4_audio_boxes.problems([a for a, _ in matched], [b for _, b in matched])
    if problems:
        raise ValueError('The sound of the new file is not exactly the original\'s, so nothing was saved: '
                         + '; '.join(problems) + '. Choose MKV, which keeps these as they are, or leave the trim out. '
                         'Nothing was changed.')


def cut_for_trim(job, source, movie, destination, extension, conversion):
    """The first stage of a remux with a trim: cut the one section into a staged file of the output's own format by the
    one-clip join (D-154). Every kept sound packet is the source's own packet, proven by hash by the join (D-093).
    Returns (staged file, its probe, cut facts). Nothing is published, and nothing is written when a rule refuses."""
    reasons = remux_trim.refusals(job, extension, movie, source.suffix.lower(), source.suffix.lower() in VIDEO_INPUTS,
                                  source.suffix.lower() in VIDEO_INPUTS and needs_whole_copy(source, movie))
    if reasons:
        raise ValueError(' '.join(reasons) + remux_trim.REASON_END)
    if source.suffix.lower() in {'.mp4', '.m4v', '.mov'}:
        ambisonic = [number for number, entry in enumerate(mp4_audio_boxes.audio_entries(source) or [], 1)
                     if entry['sa3d'] is not None]
        if ambisonic:
            raise ValueError(f'Sound track(s) {", ".join(map(str, ambisonic))} of this file are marked as ambisonic sound '
                             '(an SA3D box), and no file this app writes can carry that marking yet, so a trim would '
                             'leave the sound unmarked. Nothing was changed.')
    folder = conversion.enter_context(job_control.staging('.meedya-trim-', destination.parent))
    staged = Path(folder, f'{source.stem}{extension}')
    attached = [s for s in movie['streams'] if is_attached(s)]
    if attached:
        if not (source.suffix.lower() == '.mkv' and extension == '.mkv'):
            raise ValueError(f'{source.name} has attached files (fonts, pictures or other files). A trim can keep them '
                             'only from an MKV into an MKV for now, so nothing was changed. Choose MKV, or take the '
                             'attached files off first.')
        # The attached files come off a copy before the cut, and are put back, checked, into the finished file.
        lone = Path(folder, 'without-attachments')
        lone.mkdir()
        cut_source = lone / source.name
        require_room(folder, file_bytes(source), 'setting the attached files aside before the cut')
        trim_attachments.strip(mkv_tool_path('mkvmerge'), source, cut_source)
        # The cut proves its sound and pictures against the file it is given, so that file must hold exactly the
        # original's packets, with the same times. If MKVToolNix changed any, the proof would be about a different file.
        progress('Checking that setting the attached files aside kept every packet exactly (this reads the file twice).')
        if not trim_attachments.same_packets(tool('ffprobe'), source, cut_source, say=progress):
            raise ValueError(f'{source.name} has attached files, and setting them aside would have changed its packets or '
                             'their times (MKVToolNix rewrote them), so the cut could not be proven against your original. '
                             'Nothing was changed. Make a copy of the MKV without its attached files (MKVToolNix can do that) '
                             'and trim the copy, or choose another file.')
        progress(f'{len(attached)} attached file(s) are set aside for the cut and put back into the new file.')
        source_for_cut = cut_source
    else:
        source_for_cut = source
    cut_job = {'sources': [str(source_for_cut)], 'destination': str(staged), 'trims': [dict(job['trim'])],
               'exactStarts': job.get('exactStarts'), 'auroDetected': [job.get('auro_detected')],
               'auroUnchecked': [job.get('auro_unchecked')], 'auroUnexamined': [job.get('auro_unexamined')]}
    cut_job.update({key: job[key] for key in remux_trim.CARRIED_AGREEMENTS if key in job})
    for key in ('acceptDetailLoss', 'acceptedLosses', 'acceptedLossItems', 'allowPlainChapters'):
        if key in job['trim']:
            cut_job[key] = job['trim'][key]
    progress(f'Trim: cutting {source.name} first, then remuxing the cut section. Sound is copied exactly, never re-encoded.')
    real_output = sys.stdout
    sys.stdout = ScaledProgress(real_output, 0.0, TRIM_CUT_SHARE)
    try:
        facts = run_join_job(cut_job, nested=True, staged=True)
    finally:
        sys.stdout = real_output
    cut = probe(staged)
    wanted = [(s['codec_type'], s.get('codec_name')) for s in movie['streams'] if not is_attached(s)]
    got = [(s['codec_type'], s.get('codec_name')) for s in cut['streams'] if not is_attached(s)]
    if wanted != got:
        raise RuntimeError('The cut section does not hold the same tracks as the original, so nothing was saved. '
                           'Nothing was changed.')
    return staged, cut, facts


def run_native_job(job, batch=False):
    log_path, handler = start_run_log()
    progress(f'Run log: {log_path}')
    report_ffmpeg_choice()
    # Emit structured statistics separately from the text transcript.
    def statistics(phase, fields=None):
        print('MEEDYA_STATISTICS=' + json.dumps({'phase': phase, 'fields': fields or {}}), flush=True)

    stage_name = 'Preparing the remux job'
    conversion = ExitStack()
    pgs_sidecar = None
    try:
        source = Path(job['source']).absolute()
        destination = Path(job['destination']).resolve()
        extension = destination.suffix.lower()
        if batch:
            progress('Run Queue mode: each file checks metadata independently without prompts.')
        progress(f'Job options: {json.dumps(job, ensure_ascii=False)}')
        stage_name = 'Checking dependencies'
        statistics(stage_name)
        with job_control.unstoppable():
            ready = check_dependencies(offer_install=not batch)
        if not ready:
            raise RuntimeError('FFmpeg and FFprobe are required to run this job.')
        stage_name = 'Inspecting the input and checking compatibility'
        statistics(stage_name)
        movie = probe(source)
        original = source
        overwrite = bool(job.get('overwrite') and source.suffix.lower() == extension
                         and same_container(movie, extension))
        if overwrite and not can_replace_source(source):
            raise RuntimeError('The original is not eligible for replacement.')
        trash_after_export = job.get('trash_source_after_export') is True and not overwrite
        revision = file_revision(source) if overwrite or trash_after_export else None
        if overwrite:
            destination = source
            progress('Replacing the source after verification. Selected track and sidecar options still apply.')
        elif not os.path.lexists(destination):
            # The app checked the name when the job was queued; it is checked again here (D-143). A name that is
            # taken in the plain sense is refused, as before, where the file is made.
            derived = ()
            if job.get('package') and extension not in audio_export.AUDIO_OUTPUTS:
                derived = ('package',)
            elif job.get('subtitles') and extension in QUICKTIME_EXTENSIONS:
                derived = ('subtitles',)
            output_names.check_output(destination, derived)
        detail_approval.update(accepted=set(job.get('accept_metadata_loss') or ()), confirm=None, predicted=None,
                               shown='accept_metadata_loss' in job, named=False, movie=movie,
                               container=extension[1:].upper(), join=False, last_line=None)
        # The details agreed before the copy started are written first in the run log (D-113).
        agreed = agreed_items(detail_approval['accepted'], job.get('accept_losses'), movie, extension[1:].upper())
        for line in loss_items.block(agreed):
            progress(line)
        note_shown_auro(source, job.get('auro_detected'), job.get('auro_unchecked'), job.get('auro_unexamined'))
        # Said, not silently lost (#323): FFmpeg does not copy these two boxes of an MP4 or MOV sound description.
        if source.suffix.lower() in {'.mp4', '.m4v', '.mov'}:
            for number, entry in enumerate(mp4_audio_boxes.audio_entries(source) or [], 1):
                if entry['sa3d'] is not None:
                    progress(f'Sound track {number} is marked as ambisonic sound (an SA3D box). FFmpeg does not copy that '
                             'marking, so the new file will not carry it. The sound itself is copied exactly.')
                if entry['dec3'] and entry['dec3'][0]:
                    progress(f'Sound track {number} is labelled Dolby Atmos in its MP4 or MOV description (the dec3 box). '
                             'FFmpeg writes that box again from the sound; check that the new file still shows the label.')
        # An optional trim (D-154): the one section is cut into a staged file first, and the rest of the job is the
        # ordinary remux of that file. A job with no trim, or a blank Start and End, takes none of these steps.
        cut = None
        if trim_request(job) is not None:
            stage_name = 'Cutting the chosen section'
            statistics(stage_name)
            original_movie = movie
            staged, staged_movie, cut = cut_for_trim(job, source, movie, destination, extension, conversion)
            note_shown_auro(staged, job.get('auro_detected'), job.get('auro_unchecked'), job.get('auro_unexamined'))
            source, movie = staged, staged_movie
            stage_name = 'Inspecting the input and checking compatibility'
        # Once a new output exists, or the original is replaced, stopping is too late.
        job_control.watch(None if overwrite or os.path.lexists(destination) else destination)
        if extension in audio_export.AUDIO_OUTPUTS:
            stage_name = 'Copying the audio'
            statistics(stage_name)
            if job.get('package'):
                progress('Tags and sidecars are not written for audio outputs.')
            # An audio copy cannot be proved to hold every tag, picture and timing detail, so the original stays.
            if trash_after_export:
                progress('Keeping the original. Audio outputs never move it to the Trash.')
            with job_progress.writing('Copying the audio', source, destination.parent, '.meedya-'):
                progress(export_audio(source, destination, progress,
                                      job_progress.report))
            print('MEEDYA_PROGRESS=1.000', flush=True)
            return
        if extension != '.webm' and plain_copy.needs_full_workflow(movie):
            # The full workflow reads MKV, MP4 and MOV. A transport stream with PGS pictures is first copied, checked,
            # into a staged MKV with its own name, which then goes through the whole workflow (E.1 step 7, P29).
            stage_name = 'Copying the transport stream into a staged MKV'
            statistics(stage_name)
            # Only one programme can take this route: the others would exist nowhere once the staged copy is
            # removed, and the original may be moved to the Trash (#178 S2).
            if len(usable_programmes(source, movie)) > 1:
                raise RuntimeError('This recording holds several programmes (channels) and has picture subtitles. '
                                   'Picture subtitles need the full workflow, which can save only one programme, so '
                                   'the others would be lost. This cannot be saved yet. Nothing was saved and the original '
                                   'is untouched.')
            progress('This transport stream has PGS pictures, so it goes through the full workflow. It is first '
                     'copied without re-encoding into a temporary MKV, and the copy is verified.')
            folder = conversion.enter_context(job_control.staging('.meedya-ts-', destination.parent))
            staged = Path(folder, f'{source.stem}.mkv')
            for track in plain_copy.media_tracks(movie):
                if plain_copy.layout_label_changes(track):
                    progress(plain_copy.LABEL_NOTE.format(number=track['index'] + 1, layout=track['channel_layout'],
                                         usual=plain_copy.USUAL_LAYOUTS[track['channel_layout']]))
            # The data the copy cannot hold is kept from the original, and put in place once the result is saved.
            pgs_sidecar = keep_data_sidecar(source, destination, movie, job.get('dataSidecar', True), progress, folder)
            try:
                progress(copy_plain(source, staged, progress, data_sidecar=None))
            except RuntimeError as error:
                if 'laid out as' in str(error):
                    raise RuntimeError(str(error).split(' Choose MP4')[0] + ' A recording with picture subtitles goes '
                                       'through a temporary MKV first, so this layout cannot be kept, and it cannot '
                                       'be saved yet. Nothing was saved.') from None
                raise
            staged_movie = probe(staged)
            if note := staged_numbering_note(movie, staged_movie):
                progress(note)
            source, movie = staged, staged_movie
            stage_name = 'Inspecting the input and checking compatibility'
        if extension in QUICKTIME_EXTENSIONS and needs_whole_copy(source, movie):
            stage_name = 'Copying with macOS'
            statistics(stage_name)
            progress('This recording has Apple spatial audio or timed data, so every track is copied as it is. '
                     'Renaming, subtitle, companion, HDR and sidecar options do not apply, and the original is kept.')
            if overwrite:
                raise RuntimeError('This recording cannot be replaced in place. Save a new copy.')
            progress(copy_spatial_movie(source, destination, progress,
                                        job_progress.report))
            print('MEEDYA_PROGRESS=1.000', flush=True)
            return
        if extension == '.webm' or source.suffix.lower() not in VIDEO_INPUTS:
            stage_name = 'Copying the tracks'
            statistics(stage_name)
            progress('This is a plain copy: renaming, companion, HDR and sidecar options do not apply, and the '
                     'original is kept.')
            if overwrite:
                raise RuntimeError('A plain copy cannot replace its source. Save a new file.')
            with job_progress.writing('Copying the tracks', source, destination.parent, '.meedya-'):
                progress(copy_plain(source, destination, progress,
                                    job_progress.report,
                                    programmes=job.get('programmes'), picture_shape=job.get('pictureShape'),
                                    data_sidecar=job.get('dataSidecar', True)))
            print('MEEDYA_PROGRESS=1.000', flush=True)
            return
        subtitles = [s for s in movie['streams'] if s['codec_type'] == 'subtitle']
        include = job['subtitles']
        bitmap = [s for s in subtitles if s.get('codec_name') in BITMAP_SUBTITLE_CODECS]
        quicktime = extension in QUICKTIME_EXTENSIONS
        matroska_tools = matroska_package_tools() if job.get('package', False) and not quicktime else None
        progress(describe(movie))
        compatible_streams = [stream for stream in movie['streams'] if include or (
            stream['codec_type'] != 'subtitle' and stream.get('codec_tag_string') not in {'c608', 'c708'})]
        check_mux_compatibility(dict(movie, streams=compatible_streams), extension, bool(include and bitmap))
        hdr_ops = {}
        hdr_items = job.get('hdr_streams', [])
        if not isinstance(hdr_items, list):
            raise ValueError('hdr_streams must be a list.')
        motion_indices = {stream['index'] for stream in movie['streams'] if is_motion_video(stream)}
        for item in hdr_items:
            stream_index = item.get('stream') if isinstance(item, dict) else None
            if (not isinstance(stream_index, int) or isinstance(stream_index, bool)
                    or stream_index not in motion_indices or stream_index in hdr_ops):
                raise ValueError('Each hdr_streams entry needs a distinct video stream index.')
            ops = hdr_metadata.normalize_ops(item)
            if hdr_metadata.ops_active(ops):
                hdr_ops[stream_index] = ops
        if hdr_ops:
            stage_name = 'Checking HDR conversion tools'
            statistics(stage_name)
            needed = set().union(*(hdr_metadata.required_tools(ops) for ops in hdr_ops.values()))
            try:
                with job_control.unstoppable():
                    available = find_hdr_tools() if batch or not needed else ensure_hdr_tools(needed, True)
            except (OSError, RuntimeError) as error:
                progress(f'HDR tool setup failed. {error}')
                available = {}
            for stream_index in sorted(hdr_ops):
                missing = hdr_metadata.required_tools(hdr_ops[stream_index]) - available.keys()
                if missing:
                    progress(f'Skipping HDR conversion for video track {stream_index + 1}: '
                             f'{", ".join(sorted(missing))} not installed.')
                    del hdr_ops[stream_index]
            stage_name = 'Inspecting the input and checking compatibility'
            statistics(stage_name)
        selected_cea = job.get('cea_formats', (708, 608) if job.get('cea') else ())
        cea_requested = selected_cea if include else ()
        audio, approved = {}, {}
        legacy_codecs = ['alac' if quicktime else 'flac'] if job.get('lossless') else []
        lossless_codecs = job.get('lossless_codecs', legacy_codecs)
        # MKV and MP4 can hold FLAC; MOV cannot (D-109).
        allowed_codecs = {'alac'} if extension == '.mov' else {'alac', 'flac'}
        if not isinstance(lossless_codecs, list) or any(
                not isinstance(codec, str) or codec not in allowed_codecs for codec in lossless_codecs):
            raise ValueError('The requested lossless companion codec is unsupported for this container.')
        # What a lossless copy does when ALAC cannot hold the speakers. A job from an older app names none.
        speaker_fallback = job.get('speaker_fallback') or DEFAULT_SPEAKER_FALLBACK
        if speaker_fallback not in SPEAKER_FALLBACKS:
            raise ValueError('The setting for when ALAC cannot hold the speakers is not one this app knows.')
        languages = source_title_languages(source, movie) if job['aac'] or 'alac' in lossless_codecs else {}
        # What may be copied from a track depends on whether it is protected as Auro-3D.
        if job['aac'] or lossless_codecs:
            detect_auro(source.name, source, movie,
                        [track for track in movie['streams'] if track['codec_type'] == 'audio'])
        overrides = job.get('alac_sources', {}) if quicktime and same_container(movie, '.mkv') else {}
        planned_lossless = plan_lossless_companions(movie, set(lossless_codecs), extension, speaker_fallback,
                                                    progress, languages, overrides, choose=True)
        lossless = {codec: planned_lossless[codec] for codec in ('alac', 'flac')
                    if codec in lossless_codecs or planned_lossless[codec]}
        # A change is approved only when it is exactly the one the speaker setting allows (D-109).
        approved.update({key: target for key, target in planned_lossless['targets'].items() if target['changes']})
        aac_layouts = None
        if job['aac']:
            try:
                aac_layouts = selected_aac_encoder()[2]
            except RuntimeError as error:
                progress(f'Skipping AAC companions. {error}')
        if aac_layouts is not None:
            targets = queued_aac_companions(movie, aac_layouts, job['audio_changes'], progress, languages)
            for index, target in targets.items():
                audio[index] = 'add'
                if target['changes']:
                    approved[(index, 'aac')] = target
        # Send one machine-readable progress fraction to the app.
        reached = [0.0]

        def fraction(value):
            if cut:
                # A trimmed job's percentage never goes back (D-146); the plain job's own steps are left as they were.
                value = max(TRIM_CUT_SHARE + (1 - TRIM_CUT_SHARE) * value, reached[0])
                reached[0] = value
            print(f'MEEDYA_PROGRESS={value:.3f}', flush=True)
        stage_name = 'Preparing tracks and staging files'
        statistics(stage_name)
        report_old_job_folders(destination.parent, progress)
        leftovers.tidy(destination.parent, progress)
        with job_control.staging('.meedya-job-', destination.parent) as folder:
            stage = Path(folder)
            drafts, positions = {}, {}
            bitmap_results = None
            if quicktime and include and bitmap:
                ocr = stage / 'bitmap'
                ocr.mkdir()
                manifest = extract_pgs_sidecars(source, movie, bitmap, ocr)
                bitmap_results = (ocr, {entry['source_stream_index']: entry for entry in manifest})
                try:
                    draft_pgs_subtitles(ocr, manifest, stage)
                except (OSError, RuntimeError) as error:
                    progress(f'Bitmap OCR could not finish. The original bitmap sidecars will be kept. {error}')
                for entry in manifest:
                    if entry.get('ocr_draft'):
                        if entry['disposition'].get('hearing_impaired'):
                            progress(f'Keeping bitmap track {entry["source_stream_index"] + 1} and its OCR draft '
                                     'as sidecars to retain the SDH role.')
                            continue
                        index = entry['source_stream_index']
                        draft = ocr / entry['ocr_draft']
                        try:
                            if not subtitle_cues(draft, 0).strip():
                                raise ValueError('The draft has no decodable cues.')
                        except (OSError, RuntimeError, ValueError) as error:
                            LOG.info('Could not decode OCR draft %s for track %s.', draft.name, index + 1,
                                     exc_info=True)
                            progress(f'Keeping bitmap track {index + 1} and its OCR draft as sidecars. '
                                     f'Timed-text validation failed for {draft.name}. {error}')
                            continue
                        drafts[index] = draft
                        if entry.get('positioned_cues') and entry.get('ocr_review'):
                            review = ocr / entry['ocr_review']
                            cues = json.loads(review.read_text(encoding='utf-8'))
                            if sum(bool(cue['included_in_draft']) for cue in cues) == entry['positioned_cues']:
                                positions[index] = review
                    if not entry.get('ocr_draft') or entry.get('ocr_unresolved'):
                        progress(f'Bitmap track {entry["source_stream_index"] + 1} needs OCR review. Its original is kept.')
            has_text = bool(drafts) or any(s.get('codec_name') in {'subrip', 'ass', 'ssa', 'mov_text'} for s in subtitles)
            cea = cea_requested if has_text else ()
            if selected_cea and include and not quicktime and not cea:
                raise ValueError('Embedded MKV CEA needs a text subtitle track.')
            if cea_requested and not cea:
                progress('Skipping CEA generation because no eligible text subtitles are available.')
            if cea and quicktime:
                try:
                    with job_control.unstoppable():
                        available = find_cea_gstreamer(cea) if batch else ensure_cea_gstreamer(cea)
                    if not available:
                        cea = ()
                except (OSError, RuntimeError) as error:
                    progress(f'CEA setup failed. {error}')
                    cea = ()
                if not cea:
                    progress('Continuing with timed text because CEA encoding is unavailable.')
            package = job.get('package', False)
            work = stage / 'remux'
            work.mkdir()
            target = (work / f'{destination.stem}_remux{extension}' if overwrite
                      else work / destination.name if package or cut else destination)
            edited_chapters = job.get('chapters')
            if cut and edited_chapters is not None:
                section = cut['sections'][0]
                edited_chapters = remux_trim.retime_chapter_document(deepcopy(edited_chapters), section['seen'],
                                                                     section['until'])
            stage_name = 'Remuxing and verifying tracks'
            statistics(stage_name)
            message = remux(source, target, progress, aac_actions=audio, approved_audio_changes=approved,
                            alac_tracks=lossless.get('alac'), flac_tracks=lossless.get('flac'),
                            auto_titles=job['titles'], pgs_sidecars=bool(quicktime and include and bitmap),
                            reviewed_subtitles=drafts, subtitle_positions=positions, cea_companions=cea,
                            exclude_subtitles=not include,
                            update_progress=fraction, bitmap_ocr_results=bitmap_results,
                            sort_tracks=True, confirm_standard_placement=(
                                None if batch else confirm_standard_subtitle_placement),
                            hdr_conversions=hdr_ops or None, report_statistics=statistics,
                            speaker_fallback=speaker_fallback, edited_chapters=edited_chapters)
            fraction(0.9)
            if package:
                stage_name = 'Preparing library metadata and artwork'
                statistics(stage_name)
                record_source = source if same_container(movie, source.suffix.lower()) else target
                mkv_extract = mkv_tool_path('mkvextract')
                record = library.from_embedded(record_source, probe, mkv_extract)
                episode_hint = library.episode_from_filename(source)
                identity_conflict = batch and episode_hint and record.get('type') == 'episode' and (
                    any(record.get(key) is not None and record[key] != episode_hint[key]
                        for key in ('season', 'episode'))
                    or (catalog_identity(record.get('show')) and
                        catalog_identity(record['show']) != catalog_identity(episode_hint['show'])))
                if identity_conflict:
                    progress('Filename and embedded episode identities disagree. Keeping embedded metadata for review.')
                else:
                    apply_filename_episode(record, episode_hint)
                    if job.get('lookup'):
                        if batch:
                            lookup_batch_metadata(record, source, episode_hint)
                        else:
                            lookup_library_metadata(record, source=source)
                    else:
                        progress('Catalog lookup is off for this job. Packaging with existing and filename metadata.')
                if overwrite:
                    final_name = work / destination.name
                    sidecars = target.with_name(target.name + '.subtitles')
                    if sidecars.is_dir():
                        sidecars.rename(final_name.with_name(final_name.name + '.subtitles'))
                    target.rename(final_name)
                    target = final_name
                artwork = library.local_artwork(source)
                catalog = record.pop('catalog_artwork', {})
                if job.get('catalog_artwork'):
                    for role, url in catalog.items():
                        try:
                            extension_art, image = library.catalog_artwork(url)
                            if role == 'fanart' and extension_art != '.jpg':
                                continue
                            for suffix in ('.jpg', '.png'):
                                artwork.pop(role + suffix, None)
                            artwork[role + extension_art] = image
                        except (OSError, ValueError) as error:
                            progress(f'Could not download {role} artwork. {error}')
                output = stage / 'package'
                poster = artwork.get('poster.jpg') or artwork.get('poster.png')
                if poster and quicktime:
                    # The front cover of an MP4 or MOV is at most 5000 pixels; the sidecar poster file stays as it is
                    # (D-129, D-131). An MKV never embeds the poster, so it is not read or judged for one.
                    poster, cover_lines = library.embedded_cover(poster)
                    for line in cover_lines:
                        progress(f'Cover picture: {line}')
                if poster and quicktime:
                    pictures = library.file_pictures(target)
                    if pictures and pictures[0] != poster:
                        earlier = len(pictures) - (poster in pictures)
                        progress(f'The supplied poster becomes the front cover picture. '
                                 f'{earlier} other cover picture(s) are kept after it.')
                progress('Writing and verifying the library package…')
                stage_name = 'Writing and verifying the library package'
                statistics(stage_name)
                resolution = library.package(target, output, record, probe, artwork,
                                preview=queued_preview if job.get('trickplay') else None,
                                faststart=layout_step() if quicktime else None,
                                matroska_tools=matroska_tools,
                                subtitle_sidecars=target.with_name(target.name + '.subtitles'),
                                update_progress=fraction)
                packaged = output / destination.name
                if packaged.is_file():
                    keep_recording_details(source, packaged, progress, title=new_title(source, record),
                                           cover=poster, packaged=(record, resolution))
                publish = (lambda media: trash_original_and_publish(media, source, revision)) if overwrite else None
                stage_name = 'Publishing the verified library package'
                statistics(stage_name)
                with job_control.unstoppable():
                    library.publish_flat_package(output, destination.parent, destination.name, publish)
                    if overwrite:
                        job_control.commit()
                progress(f'Tagged media and sidecars saved beside each other: {destination}')
            elif cut:
                # The remux output has been checked against the cut section. The details the original states are
                # compared with it as well, so that a loss in the cut is found and written back or named (D-046).
                stage_name = 'Checking what the trimmed file holds'
                statistics(stage_name)
                if any(is_attached(s) for s in original_movie['streams']):
                    stage_name = 'Putting the attached files back'
                    statistics(stage_name)
                    with tempfile.TemporaryDirectory(dir=stage) as scratch_folder:
                        count = trim_attachments.restore((mkv_tool_path('mkvmerge'), mkv_tool_path('mkvpropedit'),
                                                          mkv_tool_path('mkvextract')), original, target, scratch_folder)
                    progress(f'Put back {count} attached file(s), byte for byte, and checked them against the original.')
                keep_recording_details(original, target, progress)
                stage_name = 'Checking the sound of the trimmed file'
                statistics(stage_name)
                check_trimmed_audio(job, original, original_movie, source, staged_movie, target, progress)
                stage_name = 'Publishing the trimmed file'
                statistics(stage_name)
                sidecars = target.with_name(target.name + '.subtitles')
                final_sidecars = destination.with_name(destination.name + '.subtitles')
                with job_control.unstoppable():
                    if sidecars.is_dir():
                        if os.path.lexists(final_sidecars):
                            raise RuntimeError(f'{final_sidecars.name} already exists. Nothing was saved.')
                        shutil.copytree(sidecars, final_sidecars)
                    try:
                        library.publish_file(target, destination)
                    except BaseException:
                        if sidecars.is_dir():
                            shutil.rmtree(final_sidecars, ignore_errors=True)
                        raise
                progress(f'Trimmed and remuxed, checked and saved: {destination}')
            elif overwrite:
                stage_name = 'Replacing the original with the verified remux'
                statistics(stage_name)
                with job_control.unstoppable():
                    sidecars = target.with_name(target.name + '.subtitles')
                    final_sidecars = destination.with_name(destination.name + '.subtitles')
                    if sidecars.is_dir():
                        final_sidecars.mkdir()
                        try:
                            shutil.copytree(sidecars, final_sidecars, dirs_exist_ok=True)
                        except BaseException:
                            shutil.rmtree(final_sidecars)
                            raise
                    try:
                        trash_original_and_publish(target, source, revision)
                    except BaseException:
                        if sidecars.is_dir():
                            shutil.rmtree(final_sidecars)
                        raise
                    job_control.commit()
                progress(f'Replaced {source.name}. The original is in Trash.')
            else:
                progress(message)
            if pgs_sidecar:
                try:
                    progress(publish_data_sidecar(pgs_sidecar).strip())
                except RuntimeError as error:
                    # The original is not moved to the Trash when the data it holds was not kept.
                    trash_after_export = False
                    progress(str(error))
            if trash_after_export:
                try:
                    if not destination.is_file() or destination.samefile(original):
                        raise RuntimeError('The verified export is no longer available as a separate file.')
                    trashed = trash_original(original, revision)
                    progress(f'Moved the original to Trash: {trashed}')
                except (OSError, RuntimeError) as error:
                    LOG.warning('The output was published, but moving the source to Trash failed.', exc_info=True)
                    progress(f'Output saved. Could not move the source to Trash: {error}')
        if agreed and not detail_approval.get('named'):
            progress('Checked after the copy: the new file is missing only the details agreed above.')
        fraction(1)
    except Exception as error:
        report_failure(stage_name, error)
        raise SystemExit(1)
    finally:
        detail_approval.update(movie=None, container=None, named=False, shown=False, join=False, last_line=None)
        conversion.close()
        close_run_log(handler)


# Collect properties that must agree before clips can share an output track.
def video_orientation(track):
    """How a player is told to turn or mirror a picture, in words."""
    for item in track.get('side_data_list', []):
        if item.get('side_data_type') != 'Display Matrix':
            continue
        numbers = [int(value) for line in item.get('displaymatrix', '').splitlines() if ':' in line
                   for value in line.split(':', 1)[1].split()]
        if len(numbers) != 9:
            return 'unreadable orientation'
        # A slight tilt must not read as upright, so only the stored rounding is removed.
        turn = tuple(int(v) if (v := round(numbers[place] / 65536, 3)).is_integer() else v for place in (0, 1, 3, 4))
        names = {(1, 0, 0, 1): 'upright', (0, -1, 1, 0): 'turned 90° anticlockwise',
                 (-1, 0, 0, -1): 'upside down', (0, 1, -1, 0): 'turned 90° clockwise',
                 (-1, 0, 0, 1): 'mirrored left to right', (1, 0, 0, -1): 'mirrored top to bottom'}
        return names.get(turn, 'orientation ' + ' '.join(map(str, turn)))
    return 'upright'


# Where a video's picture sits in its frame, the part of the display matrix that only moves it (the seventh and
# eighth numbers, in sixteenths of a thousandth), as (x, y) in pixels. Absent or unreadable means (0, 0).
def video_placement(track):
    for item in track.get('side_data_list', []):
        if item.get('side_data_type') != 'Display Matrix':
            continue
        numbers = [int(value) for line in item.get('displaymatrix', '').splitlines() if ':' in line
                   for value in line.split(':', 1)[1].split()]
        if len(numbers) == 9:
            offset = tuple(round(numbers[place] / 65536, 3) for place in (6, 7))
            # A turn needs a standard offset to keep the picture in its frame (an iPhone writes it, FFmpeg writes
            # none). Neither is a placement: only what lies beyond the standard offset is (#175).
            standard = standard_turn_offset(numbers, track.get('width'), track.get('height'))
            return (0, 0) if offset in (standard, (0, 0)) else (round(offset[0] - standard[0], 3),
                                                                round(offset[1] - standard[1], 3))
    return (0, 0)


# The offset that puts a turned picture back in the positive quadrant: the amount its corners move below zero.
def standard_turn_offset(numbers, width, height):
    try:
        a, b, c, d = (numbers[place] / 65536 for place in (0, 1, 3, 4))
        width, height = float(width), float(height)
    except (TypeError, ValueError):
        return (0, 0)
    corners = [(a * x + c * y, b * x + d * y) for x in (0, width) for y in (0, height)]
    return (round(-min(0, *(x for x, _ in corners)), 3), round(-min(0, *(y for _, y in corners)), 3))


def apple_hevc_tag(stream):
    """The sample entry name Apple players need for HEVC video, when FFmpeg would write another."""
    if stream.get('codec_type') != 'video' or stream.get('codec_name') != 'hevc':
        return None
    # Dolby Vision profile 5 has no ordinary HEVC picture, so it keeps its own naming.
    dolby = dovi_side_data(stream)
    return None if dolby and dolby.get('dv_profile') == 5 else 'hvc1'


def join_track_signature(track):
    fields = ('codec_type', 'codec_name', 'profile', 'extradata_hash', 'width', 'height',
              'sample_aspect_ratio', 'display_aspect_ratio', 'pix_fmt', 'color_range', 'color_space',
              'color_transfer', 'color_primaries', 'channels', 'channel_layout', 'sample_rate',
              'bits_per_raw_sample')
    signature = {field: track.get(field) for field in fields}
    # MP4 text subtitles are carried as the same text in MKV (P16, D-079), so the two kinds pair with each other.
    if signature['codec_name'] == 'mov_text':
        signature['codec_name'] = 'subrip'
        signature['extradata_hash'] = None
    if signature['codec_type'] == 'audio' and signature['channel_layout'] in (None, 'unknown'):
        signature['channel_layout'] = {1: 'mono', 2: 'stereo'}.get(signature['channels'])
    if track.get('join_setup_hash'):
        signature['extradata_hash'] = track['join_setup_hash']
    # In a join across picture shapes (B6, D-101) the clips' video differs in the shape it is shown in, which each
    # section keeps in its own sample description. The stored size is still compared, so a size change stays refused.
    if SHAPE_JOIN and signature['codec_type'] == 'video':
        for field in SHAPE_BLIND_FIELDS:
            signature[field] = None
    # One file holds one orientation per track, so clips that are turned differently cannot share it.
    signature['orientation'] = video_orientation(track) if signature['codec_type'] == 'video' else None
    # A Dolby Vision picture and a plain one with the same setup data are not the same kind of track (P19, #72).
    item = dovi_side_data(track) if signature['codec_type'] == 'video' else None
    signature['dolby_vision'] = (None if item is None else
                                 (item.get('dv_profile'), item.get('dv_level'), item.get('dv_bl_signal_compatibility_id')))
    # FFmpeg writes 'fra' where mkvmerge writes 'fre' (and 19 more pairs of ISO 639-2 codes): the same language (R9).
    language = user_tags(track).get('language', 'und')
    signature['language'] = recording_details.SAME_LANGUAGE.get(language, language)
    signature['roles'] = tuple(role for role in
                               ('original', 'forced', 'hearing_impaired', 'visual_impaired',
                                'descriptions', 'comment', 'dub')
                               if track.get('disposition', {}).get(role))
    return signature


# Blank the declared bit rate in MPEG-2 setup data. It is a ceiling that differs between titles.
def mpeg2_setup_without_bit_rate(data):
    result = bytearray(data)
    position = result.find(b'\x00\x00\x01\xb3')
    if position < 0 or len(result) < position + 12:
        return None
    result[position + 8] = result[position + 9] = 0
    result[position + 10] &= 0x3f
    position = result.find(b'\x00\x00\x01\xb5', position)
    if position >= 0 and len(result) >= position + 10 and result[position + 4] >> 4 == 1:
        # Bits 19-30 of the sequence extension hold the high part of the same figure.
        result[position + 6] &= 0xe0
        result[position + 7] &= 0x01
    return bytes(result)


# Read hexadecimal dumps printed by FFprobe.
def ffprobe_bytes(text):
    rows = re.findall(r'^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)', text, re.M)
    return bytes.fromhex(''.join(rows).replace(' ', ''))


# HEVC setup data marks each list of parameter sets as complete or not. MP4 and MKV set that mark
# differently for the same parameter sets, so it is cleared before comparing (one function, in video_preservation).
hevc_setup_without_completeness = stereo_video.hevc_configuration_without_completeness


# Probe a clip for joining. MPEG-2 clips that repeat their sequence header inside the video
# may differ in declared bit rate, because the decoder reads each clip's own header.
def join_probe(path):
    movie = probe(path)
    # A QuickTime chapter text track is the clip's chapters, which `chapters` already lists, not a track to pair
    # or copy (#43). Its place is kept in `chapter_tracks`. Chapters are carried by the chapter logic.
    if hidden := chapter_index_streams(path, movie):
        movie['streams'] = [track for track in movie['streams'] if track['index'] not in hidden]
        movie['chapter_tracks'] = sorted(hidden)
    for track in movie['streams']:
        if track.get('codec_name') == 'opus':
            # A cut section carries its own start skip in its OpusHead (D-094), so two sections of one kind of Opus
            # differ there and nowhere else: the two bytes are left out of what is compared.
            head = ffprobe_bytes(run(tool('ffprobe'), '-v', 'error', '-select_streams', str(track['index']),
                                     '-show_data', '-show_entries', 'stream=extradata', '-of', 'default=nw=1',
                                     str(path)))
            if head[:8] == b'OpusHead' and len(head) >= 12:
                track['join_setup_hash'] = 'opus:' + hashlib.sha256(head[:10] + head[12:]).hexdigest()
            continue
        if track.get('codec_name') not in {'mpeg2video', 'hevc'}:
            continue
        select = ('-v', 'error', '-select_streams', str(track['index']), '-show_data')
        if track['codec_name'] == 'hevc':
            setup = hevc_setup_without_completeness(ffprobe_bytes(run(
                tool('ffprobe'), *select, '-show_entries', 'stream=extradata', '-of', 'default=nw=1', str(path))))
            if setup:
                track['join_setup_hash'] = 'hevc:' + hashlib.sha256(setup).hexdigest()
            continue
        setup = mpeg2_setup_without_bit_rate(ffprobe_bytes(run(
            tool('ffprobe'), *select, '-show_entries', 'stream=extradata', '-of', 'default=nw=1', str(path))))
        first = ffprobe_bytes(run(tool('ffprobe'), *select, '-read_intervals', '%+#1',
                                  '-show_entries', 'packet=data', '-of', 'default=nw=1', str(path)))
        if setup and b'\x00\x00\x01\xb3' in first:
            track['join_setup_hash'] = 'mpeg2:' + hashlib.sha256(setup).hexdigest()
    return movie


# Accept seconds, minutes:seconds or hours:minutes:seconds, with optional decimals.
def parse_clip_time(value):
    text = str(value or '').strip()
    if not text:
        return None
    if not re.fullmatch(r'(?:(?:\d+:)?[0-5]?\d:[0-5]\d|\d+)(?:\.\d+)?', text):
        raise ValueError(f'Could not read the time "{text}". Use seconds, mm:ss or hh:mm:ss, such as 1:02:03.5.')
    total = Fraction(0)
    for part in text.split(':'):
        total = total * 60 + Fraction(part)
    return total


def clip_time_label(value):
    milliseconds = round(value * 1000)
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f'{hours}:{minutes:02}:{rest // 1000:02}.{rest % 1000:03}'


# How many samples of start-up sound a track says a player should skip: the first packet's mark, or else
# the stream's own figure.
def declared_skip(track, packets):
    return (packets[0].get('skip', 0) if packets else 0) or int(track.get('initial_padding') or 0)


# An AAC decoder needs the packets before the first one it plays. In a cut section they take the place of the
# start-up sound the track declares, so that none of the chosen sound is skipped instead.
def keep_priming_packet(kept, count=1):
    if kept and kept[0] > 0:
        kept[:0] = range(max(kept[0] - count, 0), kept[0])
    return kept


# How many packets to keep before an AAC cut, when the track's declared start skip is `needed` packets long. For
# other sound that an MP4 or MOV join lines up, needed is also at least what its decoder needs (join_priming).
# MP4 and MOV need one packet that only starts the decoder and the packet that holds the cut. Matroska applies
# the skip to the first section of a join only; later sections lose it, so one packet is enough there.
def priming_count(needed, quicktime, first_section):
    if quicktime:
        return max(2, needed)
    return needed if first_section else 1


# The packets an MP4 or MOV join keeps before a cut, so that a decoder gives the chosen sound correctly: two, and
# three for MP3, whose packets borrow from the ones before (E17 i).
def join_priming(codec):
    return 3 if codec == 'mp3' else 2


# The sound packets of one track in a section. primed maps the tracks that need packets from before a cut to how
# many (a plain set means one packet). aac names the tracks that MP4 and MOV line up: they keep every packet that
# starts before the section's last picture ends, so that their sound reaches that end.
def section_sound(track, index, starts, ends, primed, aac, quicktime, first_section, synced=()):
    if quicktime and index in aac and ends is not None:
        kept = [i for i, packet in enumerate(track)
                if (starts is None or packet['pts'] >= starts) and packet['pts'] < ends]
    else:
        kept = sound_between(track, starts, ends)
    if index in synced and starts is not None:
        kept = from_major_sync(track, kept)
    if index in primed:
        needed = primed[index] if isinstance(primed, dict) else 1
        keep_priming_packet(kept, priming_count(needed, quicktime, first_section))
    return kept


# TrueHD can only start at a major sync packet, which FFprobe marks as a keyframe and which comes about every 16
# packets (13 ms at 48 kHz). FFmpeg drops the packets before the first one, so a cut keeps nothing earlier than it.
# The section's sound then starts up to 16 packets after its first picture, as silence; packets keep their own
# times, so it stays in step (run plan section 2 point 4). Nothing is decoded or invented. A cut that finds no major
# sync packet at all keeps nothing, and the section is refused as having no sound.
def from_major_sync(track, kept):
    for position, number in enumerate(kept):
        if track[number]['key']:
            return kept[position:]
    return []


# Choose whole packets for a copy-only section. Cuts move outwards to video keyframes,
# so the section always contains the requested range. section_sound explains primed, aac, quicktime and
# first_section.
def plan_clip_trim(packets, video_index, start, end, subtitles=(), primed=(), aac=(), quicktime=False,
                   first_section=False, synced=()):
    video = packets[video_index]
    keys = [i for i, packet in enumerate(video) if packet['key']]
    if not keys:
        raise ValueError('The video has no keyframes to cut at.')
    if (start is not None or end is not None) and not video[0]['key']:
        raise ValueError('This clip does not begin on a video keyframe, so a section cannot be cut from it.')
    origin = min(packet['pts'] for packet in video)
    length = max(packet['pts'] + packet['duration'] for packet in video) - origin
    if start is not None and end is not None and end <= start:
        raise ValueError('The end time must be after the start time.')
    if start is not None and start >= length:
        raise ValueError(f'The start time is past the end of the clip ({clip_time_label(length)}).')
    first = keys[0]
    if start:
        earlier = [i for i in keys if video[i]['pts'] <= origin + start + Fraction(1, 1000)]
        first = earlier[-1] if earlier else keys[0]
    stop = len(video)
    if end is not None:
        # A section may stop after any stored picture where everything kept is shown before everything left
        # out. Without reordered pictures that is every picture, so the cut is exact.
        later = [None] * (len(video) + 1)
        for position in range(len(video) - 1, -1, -1):
            pts = video[position]['pts']
            later[position] = pts if later[position + 1] is None else min(pts, later[position + 1])
        covered = None
        for position in range(first, len(video) - 1):
            shown = video[position]['pts'] + video[position]['duration']
            covered = shown if covered is None else max(covered, shown)
            if covered >= origin + end - Fraction(1, 1000) and later[position + 1] >= covered - Fraction(2, 1000):
                stop = position + 1
                break
    begin = video[first]['pts'] if first != keys[0] else None
    # Pictures shown before the first keyframe depend on frames that are being removed.
    orphaned = {i for i in range(first, stop) if begin is not None and video[i]['pts'] < begin}
    kept = {video_index: [i for i in range(first, stop) if i not in orphaned]}
    from_time = video[first]['pts'] if begin is not None else origin
    until = max(video[i]['pts'] + video[i]['duration'] for i in kept[video_index])
    for index, track in packets.items():
        if index == video_index:
            continue
        starts = None if begin is None else from_time
        ends = until if stop < len(video) else None
        kept[index] = (section_subtitles(track, index, starts, ends, origin, subtitles) if index in subtitles
                       else section_sound(track, index, starts, ends, primed, aac, quicktime, first_section, synced))
    return kept, from_time - origin, until - origin


# Sound packets of a section. None means the section is not cut at that side.
def sound_between(track, starts, ends):
    return [i for i, packet in enumerate(track)
            if (starts is None or packet['pts'] >= starts)
            and (ends is None or packet['pts'] + packet['duration'] / 2 < ends)]


# Subtitle packets of a section, refusing a cut through one that is on screen.
# Whether a subtitle track is MP4 text (mov_text), the only kind whose two-byte samples are empty gaps. `subtitles` is
# a dict of track number to codec name; a plain set of numbers (older callers) says nothing about the kind.
def text_gaps(subtitles, index):
    return isinstance(subtitles, dict) and subtitles.get(index) == 'mov_text'


# The display sets of the PGS tracks of the clip now being cut, by track number (D-154).
_pgs_sets = {}


# The packets of one subtitle track that a section keeps: a PGS track by the rules of its display sets, any other by time.
def section_subtitles(track, index, starts, ends, origin, subtitles):
    if index in _pgs_sets:
        return pgs_sets.between(track, _pgs_sets[index], starts, ends, origin, clip_time_label)
    return subtitles_between(track, starts, ends, origin, text_gaps(subtitles, index))


def subtitles_between(track, starts, ends, origin, gap_samples=False):
    cuts = [cut for cut in (starts, ends) if cut is not None]
    for packet in track:
        shown, hidden = packet['pts'], packet['pts'] + packet['duration']
        # An MP4 text track (mov_text only) fills the time between cues with empty samples of two bytes: nothing is
        # on screen. A short SubRip cue such as "OK" is a real cue and is checked (#173 point 2).
        if gap_samples and packet.get('size', 3) <= 2:
            continue
        if any(shown < cut - Fraction(1, 1000) and hidden > cut + Fraction(1, 1000) for cut in cuts):
            raise ValueError(f'A subtitle is on screen across the cut at {clip_time_label(shown - origin)} '
                             f'to {clip_time_label(hidden - origin)}. Move the Start or End time clear of it.')
    return [i for i, packet in enumerate(track)
            if (starts is None or packet['pts'] >= starts - Fraction(1, 1000))
            and (ends is None or packet['pts'] < ends - Fraction(1, 1000))]


# The time of the keyframe a section's run is read from, in the clip's own times.
def shown_key_time(video, choice):
    return sorted(packet['pts'] for packet in video)[choice['first_key']]


# Plan a section that begins on exactly the chosen picture. choice comes from exact_starts.choose_start_method.
# Returns the packets to copy and, from the clip's first picture: from_time (where copied pictures and the
# section's times begin), until, shown_from (the first picture a viewer sees) and lead_in (how much is hidden).
# 'recompress' and key_pts are the file's own picture times, to be encoded again, and the keyframe after them.
def plan_exact_start(packets, video_index, start, end, subtitles, choice, primed=(), aac=(), quicktime=False,
                     first_section=False, synced=()):
    method = choice['method']
    if method not in (exact_starts.LEAD_IN, exact_starts.RECOMPRESS):
        kept, from_time, until = plan_clip_trim(packets, video_index, start, end, subtitles, primed, aac, quicktime,
                                                first_section, synced)
        return {'kept': kept, 'from_time': from_time, 'until': until, 'shown_from': from_time, 'lead_in': Fraction(0),
                'recompress': [], 'key_pts': None}
    video = packets[video_index]
    shown = sorted(packet['pts'] for packet in video)
    origin = shown[0]
    chosen = shown[choice['wanted']]
    ends = None
    if method == exact_starts.LEAD_IN:
        kept, from_time, until = plan_clip_trim(packets, video_index, start, end, synced=synced)
        recompress, key_pts = [], None
    else:
        key_pts = shown[choice['next_key']]
        kept, _, until = plan_clip_trim(packets, video_index, key_pts - origin, end, synced=synced)
        recompress = [pts for pts in shown[choice['wanted']:choice['next_key']] if pts < key_pts]
        if not recompress:
            raise ValueError('There are no pictures to re-compress at this start.')
        longest = max(packet['duration'] for packet in video)
        covered = shown[choice['first_key']:choice['next_key'] + 1]
        if longest and any(later - earlier > longest * Fraction(3, 2) for earlier, later in zip(covered, covered[1:])):
            raise ValueError('Pictures are missing before the next keyframe.')
        from_time = chosen - origin
    # The section ends where plan_clip_trim ended the pictures.
    if end is not None and kept[video_index] and kept[video_index][-1] < len(video) - 1:
        ends = origin + until
    for index, track in packets.items():
        if index == video_index:
            continue
        if index in subtitles:
            kept[index] = section_subtitles(track, index, chosen, ends, origin, subtitles)
        else:
            # Sound begins at the chosen picture, even where hidden pictures are kept before it (4.12).
            kept[index] = section_sound(track, index, chosen, ends, primed, aac, quicktime, first_section, synced)
    return {'kept': kept, 'from_time': from_time, 'until': until, 'shown_from': chosen - origin,
            'lead_in': chosen - origin - from_time if method == exact_starts.LEAD_IN else Fraction(0),
            'recompress': recompress, 'key_pts': key_pts}


# Express chosen packet numbers as an FFmpeg drop expression.
def packet_drop_expression(kept):
    if not kept:
        return '1'
    first, last = kept[0], kept[-1]
    missing = sorted(set(range(first, last + 1)) - set(kept))
    return '+'.join([f'lt(n\\,{first})', f'gt(n\\,{last})', *(f'eq(n\\,{i})' for i in missing)])


# The stretch of a source (seconds) that a quick cut reads, or None when a track's kept packets cannot be named by
# their times alone: then the cut reads the whole file and drops by packet number, as it always did (#188). For each
# track, the packets whose own times lie between its first and last kept packet must be exactly the kept ones.
def seek_window(packets, kept, skipped=()):
    times = []
    for index, chosen in kept.items():
        if index in skipped or not chosen:
            continue
        table = packets[index]
        stamps = [table[i].get('ts') for i in chosen]
        if None in stamps:
            return None
        low, high = min(stamps), max(stamps)
        if {i for i, packet in enumerate(table) if packet.get('ts') is not None and low <= packet['ts'] <= high} != set(chosen) \
                or any(packet.get('ts') is None for packet in table):
            return None
        times += [table[i]['pts'] for i in chosen] + [table[i]['pts'] + table[i]['duration'] for i in chosen]
    if not times:
        return None
    return max(Fraction(0), min(times) - HASH_MARGIN_BEFORE), max(times) + HASH_MARGIN_AFTER


# Drop every packet of a track except those from the first to the last chosen, by their own times. FFmpeg's
# noise filter reads them as whole numbers in the stream's clock.
def time_drop_expression(table, kept):
    if not kept:
        return '1'
    stamps = [table[i]['ts'] for i in kept]
    return f'not(between(pts\\,{min(stamps)}\\,{max(stamps)}))'


# Collect what is needed to cut a clip and to prove the cut afterwards. hashed=False reads only the times, sizes and
# marks (no 'hash': None), which takes a fraction of the time on a large file (#188); hash_kept adds the hashes of the
# packets that are copied.
def read_clip_packets(path, hashed=True):
    packets = {}

    def record(index, packet):
        duration = packet.get('duration_time')
        packets.setdefault(index, []).append({
            'pts': Fraction(packet['pts_time']),
            'duration': Fraction(duration) if duration not in (None, 'N/A') else Fraction(0),
            'key': 'K' in packet.get('flags', ''), 'hash': packet.get('data_hash'),
            'skip': int(packet.get('skip_samples', 0)), 'padding': int(packet.get('discard_padding', 0)),
            'size': int(packet.get('size', 0)),
            'ts': int(packet['pts']) if str(packet.get('pts', '')).lstrip('-').isdigit() else None})

    scan_join_packets(path, record, hashed)
    fill_missing_durations(packets, [track['index'] for track in probe(path)['streams'] if is_motion_video(track)])
    return packets


# Margin read around the packets that are copied when only their stretch of the file is hashed.
HASH_MARGIN_BEFORE, HASH_MARGIN_AFTER = Fraction(2), Fraction(1)


# Fill in the hash of every packet chosen in `kept` ({track: [packet numbers]}) of a table made without hashes. Only
# those packets are compared later, so only their stretch of the file is read. Each is matched by (track, time in the
# stream's own clock, size); a packet that matches none or more than one, or any doubt, reads the whole file as before.
def hash_kept(source, table, kept):
    needed = {(index, i) for index, chosen in kept.items() for i in chosen if table[index][i].get('hash') is None}
    if not needed:
        return
    times = [table[index][i]['pts'] for index, i in needed]
    ends = [table[index][i]['pts'] + table[index][i]['duration'] for index, i in needed]
    wanted = {}
    for index, i in needed:
        packet = table[index][i]
        if packet.get('ts') is None:
            wanted = None
            break
        wanted.setdefault((index, packet['ts'], packet['size']), []).append((index, i))
    found = {}
    if wanted is not None and not any(len(places) > 1 for places in wanted.values()):
        def take(index, fields):
            key = (index, int(fields['pts']) if str(fields.get('pts', '')).lstrip('-').isdigit() else None,
                   int(fields.get('size', 0)))
            if key in wanted:
                found.setdefault(key, []).append(fields['data_hash'])

        try:
            scan_join_packets(source, take, True, (max(Fraction(0), min(times) - HASH_MARGIN_BEFORE),
                                                   max(ends) + HASH_MARGIN_AFTER))
        except (ValueError, RuntimeError, subprocess.CalledProcessError):
            found = {}
        if len(found) == len(wanted) and all(len(values) == 1 for values in found.values()):
            for key, places in wanted.items():
                index, i = places[0]
                table[index][i]['hash'] = found[key][0]
            return
    # Any doubt: the whole file, hashed, as before.
    whole = read_clip_packets(source)
    for index, chosen in kept.items():
        if len(whole.get(index, [])) != len(table[index]):
            raise ValueError(f'{source.name} could not be read the same way twice.')
        for i in chosen:
            if whole[index][i]['pts'] != table[index][i]['pts']:
                raise ValueError(f'{source.name} could not be read the same way twice.')
            table[index][i]['hash'] = whole[index][i]['hash']


# Some containers record no duration for a picture. The trim player then uses the usual spacing between pictures
# (the middle step of the sorted times), so the join does the same and both agree on where a cut falls (P22, #68).
def fill_missing_durations(packets, video_indices):
    for index in video_indices:
        table = packets.get(index) or []
        if not any(packet['duration'] <= 0 for packet in table):
            continue
        times = sorted(packet['pts'] for packet in table)
        steps = sorted(later - earlier for earlier, later in zip(times, times[1:]))
        usual = steps[len(steps) // 2] if steps else Fraction(4, 100)
        for packet in table:
            if packet['duration'] <= 0:
                packet['duration'] = usual


# Confirm a staged clip holds exactly the chosen source packets with unchanged relative timing.
def verify_staged_packets(expected, staged, output_indices, actual=None, rounded=()):
    """rounded names source tracks (Opus) whose packets may each be re-timed by up to 1 ms more, because MKVToolNix
    rounds the times of packets as short as 2.5 ms (#205)."""
    actual = read_clip_packets(staged) if actual is None else actual
    delta = None
    for source_index, wanted in expected.items():
        written = actual.get(output_indices[source_index], [])
        if [p['hash'] for p in written] != [p['hash'] for p in wanted]:
            raise ValueError(f'Preparing the clip changed the packets in track {source_index + 1}.')
        for before, after in zip(wanted, written):
            shift = after['pts'] - before['pts']
            delta = shift if delta is None else delta
            if abs(shift - delta) > Fraction(3 if source_index in rounded else 2, 1000):
                raise ValueError(f'Preparing the clip changed timing or sync in track {source_index + 1}.')


# Remove track statistics that stop being true once a clip is cut, converted or appended.
# MKV cannot hold MP4 text subtitles (mov_text) as they are, so a staged copy holds them as SubRip text (P16, D-079).
def text_conversion_options(tracks):
    return [option for number, track in enumerate(tracks) if track.get('codec_name') == 'mov_text'
            for option in (f'-c:{number}', 'srt')]


# The cues (start, end, text) FFmpeg reads from a text subtitle track, in milliseconds.
def text_track_cues(path, index):
    text = run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-copyts', '-i', str(path), '-map', f'0:{index}', '-f', 'srt',
               '-')
    cues = []
    for block in re.split(r'\n\s*\n', text.strip()):
        lines = block.strip().splitlines()
        if len(lines) >= 2 and (found := re.fullmatch(r'(\d+):(\d+):(\d+)[,.](\d+) --> (\d+):(\d+):(\d+)[,.](\d+)',
                                                        lines[1].strip())):
            v = list(map(int, found.groups()))
            cues.append((((v[0] * 60 + v[1]) * 60 + v[2]) * 1000 + v[3], ((v[4] * 60 + v[5]) * 60 + v[6]) * 1000 + v[7],
                         '\n'.join(lines[2:])))
    return cues


# The cues of a source's text track that start at one of the times (seconds) of the packets kept, moved earlier by
# shift seconds, or all of them when kept is None.
def cues_in_section(source, index, shift=0, kept=None):
    at = None if kept is None else {round(time * 1000) + step for time in kept for step in (-1, 0, 1)}
    return [(round(start - shift * 1000), round(end - shift * 1000), words)
            for start, end, words in text_track_cues(source, index) if at is None or start in at]


# Write cues as a SubRip file.
def write_srt(path, cues):
    def clock(value):
        return f'{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}'

    Path(path).write_text(''.join(f'{number}\n{clock(max(start, 0))} --> {clock(max(end, 0))}\n{words}\n\n'
                                  for number, (start, end, words) in enumerate(cues, 1)), encoding='utf-8')


# Prove that a staged copy's text track holds the cues that were wanted, at the same times.
def verify_converted_text(name, wanted, staged, staged_index):
    found = text_track_cues(staged, staged_index)
    if len(found) != len(wanted) or any(abs(a[0] - b[0]) > 2 or abs(a[1] - b[1]) > 2 or a[2] != b[2]
                                        for a, b in zip(found, wanted)):
        raise ValueError(f'{name}: the text subtitles changed when the clip was prepared for joining.')


def stale_statistic_options(tracks):
    # QuickTime sample-entry vendor codes are structural, not Matroska track tags.
    return [option for number, track in enumerate(tracks)
            for key in ['vendor_id', *(k for k in track.get('tags', {}) if STATISTIC_TAG.fullmatch(k))]
            for option in (f'-metadata:s:{number}', f'{key}=')]


# Say how many pictures before the chosen one a section starts, or nothing when it starts on it. start is the time
# asked for and from_time where the copied pictures begin, both counted from the first picture.
def early_start_line(video, start, from_time):
    if not start:
        return None
    shown = sorted(packet['pts'] for packet in video)
    wanted = sum(pts <= shown[0] + start + exact_starts.SLACK for pts in shown)
    first = sum(pts <= shown[0] + from_time for pts in shown)
    if wanted <= first:
        return None
    return (f'frame {wanted} is not a keyframe, so this section starts {wanted - first} frame(s) early, at '
            f'keyframe {first}.')


# Opus: a decoder needs the packets before the first one it plays, to warm up (#187, D-094). The Opus and Matroska
# specifications give 80 ms. Packets are counted by their duration, never by number: Opus packets may be 2.5 to 60 ms.
OPUS_PRE_ROLL = Fraction(80, 1000)
# Opus counts its start skip at 48 kHz whatever the stated sample rate, in two bytes of its setup data.
OPUS_RATE, OPUS_SKIP_LIMIT = 48000, 65535


def opus_pre_roll(table, kept, cut=None, needed=OPUS_PRE_ROLL):
    """The chosen packet numbers with enough earlier packets in front to cover `needed` seconds before the cut (the
    time of the section's first picture, in the clip's own times), or, with no cut given, `needed` seconds of packets;
    fewer where the clip begins first. A section that starts at the clip's first packet needs none."""
    if not kept or kept[0] == 0:
        return list(kept)
    first, covered = kept[0], Fraction(0)
    while first > 0 and (cut - table[first]['pts'] < needed if cut is not None else covered < needed):
        first -= 1
        covered += table[first]['duration'] or Fraction(20, 1000)
    return list(range(first, kept[0])) + list(kept)


def set_opus_pre_skip(path, track_number, samples):
    """Write the start skip (in samples at 48 kHz) into the OpusHead setup data of one track of an MKV file, in place.
    Refuses, changing nothing, unless the track is plain Opus and the setup data is the OpusHead of version 1."""
    refusal = ('The Opus sound could not be prepared for the cut, so nothing was joined. Choose a start at the '
               'beginning of the clip, or report this.')
    try:
        codec, at, size, encoded = matroska_details.codec_private_place(path, track_number)
    except ValueError as error:
        raise ValueError(refusal) from error
    if codec != 'A_OPUS' or encoded or size < 19 or not 0 < samples <= OPUS_SKIP_LIMIT:
        raise ValueError(refusal)
    with open(path, 'r+b') as file:
        file.seek(at)
        head = file.read(size)
        if head[:8] != b'OpusHead' or head[8] != 1:
            raise ValueError(refusal)
        file.seek(at + 10)
        file.write(struct.pack('<H', samples))


NO_MKVTOOLNIX_FOR_OPUS = ('This join cuts Opus sound partway through a clip, which needs MKVToolNix to keep the sound '
                          'clean at the cut. Nothing was joined. Install MKVToolNix, or start the clip at its beginning.')


def prepare_opus_section(section, source, tracks, positions, skips, video_index, packets, kept):
    """Make a cut section's Opus tracks start exactly at the cut: the start skip in each OpusHead is set to the length
    of the pre-roll kept, and the file is passed through MKVToolNix, which sets the track's codec delay and places
    its blocks to agree with it (#187). skips is {track index: samples}. The video packets are compared with the
    source's afterwards; if MKVToolNix changed them, it is run again told to copy packets unchanged and the codec
    delays it then does not write are set from the skips."""
    mkvmerge = mkv_tool_path('mkvmerge')
    if not mkvmerge:
        raise ValueError(NO_MKVTOOLNIX_FOR_OPUS)
    for index, samples in skips.items():
        set_opus_pre_skip(section, positions[index] + 1, samples)
    editor = mkv_tool_path('mkvpropedit')
    staged = section.with_name(section.stem + '-opus.mkv')
    old = {track['id']: track['properties'].get('codec_delay') or 0
           for track in json.loads(run(mkvmerge, '-J', str(section)))['tracks'] if track['type'] == 'audio'}
    new = {index: round(Fraction(samples * 10 ** 9, OPUS_RATE)) for index, samples in skips.items()}
    # A block's time is its first sound's time plus the track's codec delay. The delay grows from what FFmpeg wrote
    # to the new start skip, so the track's blocks move later by the same amount, and every sound then stays where
    # the pictures say it is. MKVToolNix would otherwise move the pictures instead, and the sound would lead them.
    moves = [option for index, delay in new.items()
             for option in ('--sync', f'{positions[index]}:{round((delay - old.get(positions[index], 0)) / 10 ** 6)}')]
    for passthrough in (False, True):
        staged.unlink(missing_ok=True)
        run(mkvmerge, '--quiet', '--no-date', *(('--engage', 'force_passthrough_packetizer') if passthrough else ()),
            '-o', str(staged), *moves, str(section))
        if passthrough:
            if not editor:
                raise ValueError(NO_MKVTOOLNIX_FOR_OPUS)
            order = [track['index'] for track in tracks if track['codec_type'] == 'audio']
            for number, index in enumerate(order, 1):
                delay = new.get(index, old.get(positions[index]))
                if delay:
                    run(editor, str(staged), '--edit', f'track:a{number}', '--set', f'codec-delay={delay}')
        written = read_clip_packets(staged)
        if [p['hash'] for p in written.get(positions[video_index], [])] == [
                packets[video_index][i]['hash'] for i in kept[video_index]]:
            break
    else:
        raise ValueError('MKVToolNix changed the video of a cut section, so its Opus sound could not be prepared.')
    os.replace(staged, section)


# Write the chosen section of one clip to a staged MKV. Nothing is re-encoded, except that a start by lossless
# re-compression encodes the pictures from the chosen one to the next keyframe again, identically. choice, which
# both exact methods need, is what exact_starts.choose_start_method decided from the whole video table.
def trim_join_clip(source, movie, start, end, folder, packets=None, quicktime=False, first_section=False,
                   joined=True, method=exact_starts.KEYFRAME, choice=None):
    lead = method == exact_starts.LEAD_IN
    recompress = method == exact_starts.RECOMPRESS
    # Never cut at the keyframe while another method is expected: the section would start early without a word.
    if (method not in (exact_starts.KEYFRAME, exact_starts.COPY, exact_starts.LEAD_IN, exact_starts.RECOMPRESS)
            or lead and not quicktime):
        raise ValueError(f'Starting a section by {method} is not built yet')
    tracks = movie['streams']
    if sum(map(is_motion_video, tracks)) != 1:
        raise ValueError(f'{source.name} has more than one video track, so a section cannot be cut from it.')
    pictures = [track for track in tracks if track.get('codec_name') in {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle'}]
    # PGS is cut alone, into an MKV (D-154); other picture subtitles, a join of several clips and MP4 or MOV output are
    # refused as they always were.
    if pictures and (joined or quicktime or any(track.get('codec_name') != 'hdmv_pgs_subtitle' for track in pictures)):
        raise ValueError(f'{source.name} has picture subtitles. Cutting a section from it is not supported yet.'
                         + (' Only PGS pictures can be cut, from one MKV into an MKV.' if pictures else ''))
    _pgs_sets.clear()
    for track in pictures:
        _pgs_sets[track['index']] = pgs_sets.display_sets(tool('ffmpeg'), source, track['index'])
    # A file used for several sections is read once.
    packets = dict(read_clip_packets(source, hashed=False) if packets is None else packets)
    video_index = next(track['index'] for track in tracks if is_motion_video(track))
    for track in tracks:
        packets.setdefault(track['index'], [])
    start, end = frame_range_times(packets[video_index], start, end)
    skips = {track['index']: declared_skip(track, packets[track['index']])
             for track in tracks if track['codec_type'] == 'audio'}
    codecs = {track['index']: track.get('codec_name') for track in tracks}
    # In an MP4 or MOV join of two or more sections (joined), and in any section that hides lead-in pictures,
    # every sound that can be lined up is cut as AAC is, because the join's layout then places it.
    several = quicktime and (joined or lead or recompress)
    led = {index for index in skips if codecs[index] == 'aac' or several and can_line_up(codecs[index])}
    # How many packets each declared start skip covers, and, in such a join, the packets the decoder needs.
    primed = {}
    for track in tracks:
        index = track['index']
        if index not in led or not (skips[index] or several):
            continue
        covered = math.ceil(Fraction(skips[index], sound_frame_length(source, track))) if skips[index] else 0
        primed[index] = max(covered, join_priming(codecs[index]) if several else 0)
    subtitles = {track['index']: track.get('codec_name') for track in tracks if track['codec_type'] == 'subtitle'}
    synced = {index for index, codec in codecs.items() if codec in ('truehd', 'mlp')}
    try:
        if lead or recompress:
            if choice is None or choice['method'] != method:
                raise ValueError(f'{source.name}: it is not known where the exact start falls.')
            planned = plan_exact_start(packets, video_index, start, end, subtitles, choice, primed, led, quicktime,
                                       first_section, synced)
            kept, from_time, until = planned['kept'], planned['from_time'], planned['until']
            shown_from = planned['shown_from']
        else:
            kept, from_time, until = plan_clip_trim(packets, video_index, start, end, subtitles, primed, led, quicktime,
                                                    first_section, synced)
            shown_from = from_time
    except ValueError as error:
        # Say which clip holds the subtitle that is on screen across the cut (R9).
        if str(error).startswith('A subtitle is on screen across the cut'):
            raise ValueError(f'{source.name}: {error}') from None
        raise
    origin = min(p['pts'] for p in packets[video_index])
    hidden = sum(packets[video_index][i]['pts'] < origin + shown_from for i in kept[video_index])
    if lead:
        if hidden != choice['frames'] or not any(packets[video_index][i]['pts'] == origin + shown_from
                                                 for i in kept[video_index]):
            raise ValueError(f'{source.name}: the section does not hold the chosen picture after the expected '
                             'hidden pictures.')
        progress(f'{source.name}: using {clip_time_label(shown_from)} to {clip_time_label(until)} (it starts exactly '
                 'where chosen; an end is exact where the video allows).')
        progress(f'{source.name}: starting exactly at frame {choice["wanted"] + 1} by hiding {hidden} lead-in '
                 'frame(s) (edit list).')
    elif recompress:
        number, count = choice['wanted'] + 1, len(planned['recompress'])
        progress(f'{source.name}: using {clip_time_label(shown_from)} to {clip_time_label(until)} (it starts exactly '
                 'where chosen; an end is exact where the video allows).')
        progress(f'{source.name}: starting exactly at frame {number} by re-compressing frames {number}–'
                 f'{number + count - 1} without loss ({count} frame(s))…')
    else:
        progress(f'{source.name}: using {clip_time_label(from_time)} to {clip_time_label(until)} '
                 '(a start moves back to a keyframe; an end is exact where the video allows).')
        if line := early_start_line(packets[video_index], start, from_time):
            progress(f'{source.name}: {line}')
    if any(track['codec_type'] == 'audio' and not kept[track['index']] for track in tracks):
        raise ValueError(f'{source.name} has no audio in the chosen section.')
    # Opus sound that starts after its clip's first packet keeps 80 ms of packets from before the cut, which its start
    # skip then discards, so that the first sound heard is the sound at the cut (#187, D-094).
    opus_skips, opus_rolled = {}, {}
    # MP4 and MOV keep how Opus cuts have always been made: their writers state a start offset that a raised start skip
    # would change, and Apple's reader was not measured with one (D-094; tracked in the issues).
    if not recompress and not quicktime:
        for track in tracks:
            index = track['index']
            if track.get('codec_name') != 'opus' or not kept[index] or kept[index][0] == 0:
                continue
            kept[index] = opus_pre_roll(packets[index], kept[index], origin + shown_from)
            samples = round((origin + shown_from - packets[index][kept[index][0]]['pts']) * OPUS_RATE)
            if not 0 < samples <= OPUS_SKIP_LIMIT:
                raise ValueError(f'{source.name}: the Opus sound could not be prepared for the cut, so nothing was '
                                 'joined. Choose a start at the beginning of the clip, or report this.')
            opus_skips[index] = samples
            opus_rolled[index] = origin + shown_from - packets[index][kept[index][0]]['pts']
    # Only the packets that are copied are compared afterwards, so only they are hashed (#188).
    hash_kept(source, packets, kept)
    zero = origin + from_time
    positions = {track['index']: number for number, track in enumerate(tracks)}
    # The first picture a viewer sees, which is later than zero where pictures are hidden before it.
    seen = origin + shown_from
    folder.mkdir()
    output = folder / f'{source.stem}.mkv'
    chapters, kept_ids = [], []
    for chapter in movie.get('chapters', []):
        first = max(Fraction(chapter['start_time']), seen)
        last = min(Fraction(chapter['end_time']), zero + until - from_time)
        if last - first > Fraction(2, 1000):
            # A chapter under way at the first picture seen also covers the hidden pictures, so that the section's
            # chapters have no gap at its start. The layout moves its start to that picture.
            if hidden and first - seen <= Fraction(2, 1000):
                first = zero
            chapters.append(dict(chapter, start_time=str(first - zero), end_time=str(last - zero)))
            kept_ids.append(chapter.get('id', 0))
    host = sys.modules[__name__]
    wanted_text = {}
    if recompress:
        mkvmerge = mkv_tool_path('mkvmerge')
        if not mkvmerge:
            raise ValueError('MKVToolNix is not installed')
        made = exact_sections.assemble_section(host, mkvmerge, source, movie, packets, planned, folder, chapters)
    else:
        mapping, text_options = [], []
        text_inputs = []
        for number, track in enumerate(tracks):
            if track.get('codec_name') == 'mov_text':
                # FFmpeg's own conversion moves cues when sound is kept from before the cut, so the cues of the
                # section are written to a SubRip file at their final times and added as this track (P16).
                cues = cues_in_section(source, track['index'], zero, [packets[track['index']][i]['pts']
                                                                       for i in kept[track['index']]])
                # FFmpeg refuses an empty SubRip file but reads a WebVTT file with no cues (#173 point 4).
                listing = folder / f'text-{track["index"]}.{"srt" if cues else "vtt"}'
                if cues:
                    write_srt(listing, cues)
                else:
                    listing.write_text('WEBVTT\n\n', encoding='utf-8')
                wanted_text[track['index']] = (listing, cues)
                text_input = len(wanted_text)
                text_inputs.extend(('-i', str(listing)))
                mapping.extend(('-map', f'{text_input}:0'))
                flags = '+'.join(key for key, on in track.get('disposition', {}).items() if on)
                text_options.extend((f'-c:{number}', 'srt', f'-disposition:{number}', flags or '0'))
                for key in ('language', 'title'):
                    text_options.extend((f'-metadata:s:{number}', f'{key}={user_tags(track).get(key, "")}'))
                continue
            mapping.extend(('-map', f'0:{track["index"]}'))
        window = seek_window(packets, kept, {track['index'] for track in tracks if track.get('codec_name') == 'mov_text'})

        def write_section(fast):
            """Cut the section. fast reads only the stretch of the source it needs and drops packets by their own
            times; otherwise the whole file is read and packets are dropped by number, as before (#188)."""
            output.unlink(missing_ok=True)
            command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-copyts',
                       # -seek_timestamp 1 makes -ss an absolute time, as the packet table's are; without it FFmpeg adds the file's
                       # own first time, which is not zero for television recordings and many camera files (#205).
                       *(('-seek_timestamp', '1', '-ss', f'{float(window[0]):.6f}',
                          '-t', f'{float(window[1] - window[0]):.6f}') if fast else ()),
                       '-i', str(source), *text_inputs]
            # Chapters are written in the same pass, unless Opus pre-roll rewrites the section afterwards; then
            # they are added after that, in a second copy.
            listed, from_input = (), '-1'
            if chapters and not opus_skips:
                metadata = folder / 'section-chapters.ffmeta'
                write_chapter_metadata(metadata, [(chapter, Fraction(0)) for chapter in chapters])
                listed, from_input = ('-f', 'ffmetadata', '-i', str(metadata)), str(1 + len(wanted_text))
            filters = []
            for number, track in enumerate(tracks):
                if track.get('codec_name') == 'mov_text':
                    filters.extend((f'-bsf:{number}', 'null'))
                    continue
                drop = (time_drop_expression(packets[track['index']], kept[track['index']]) if fast
                        else packet_drop_expression(kept[track['index']]))
                filters.extend((f'-bsf:{number}', f'noise=drop={drop},'
                                f'setts=pts=PTS-({float(zero)})/TB:dts=DTS-({float(zero)})/TB'))
            run(*command, *listed, *mapping, '-c', 'copy', *text_options, '-map_chapters', from_input,
                '-avoid_negative_ts', 'disabled', *filters, *stale_statistic_options(tracks), str(output))
            if opus_skips:
                prepare_opus_section(output, source, tracks, positions, opus_skips, video_index, packets, kept)
            if chapters and opus_skips:
                # Times count from the first picture, which is at 0. Sound kept from before the cut is before it,
                # so the rewrite must not move the timeline to start at that sound.
                restore_join_chapters(output, [(chapter, Fraction(0)) for chapter in chapters], keep_times=True)
    if recompress:
        # Every picture, packet and time of the finished section is compared with the source's (4.3.7).
        written = exact_sections.verify_section(host, source, movie, packets, planned, made)
        shutil.rmtree(made['parts'])
        progress(f'{source.name}: the re-compressed pictures match the original pictures exactly.')
    else:
        converted = {track['index'] for track in tracks if track.get('codec_name') == 'mov_text'}

        def written_and_checked():
            table = read_clip_packets(output)
            verify_staged_packets({index: [packets[index][i] for i in chosen] for index, chosen in kept.items()
                                   if index not in converted}, output, positions, table,
                                  rounded={track['index'] for track in tracks if track.get('codec_name') == 'opus'})
            return table

        # The quick cut is proved by the same hash comparison as the whole-file cut; if it fails for any reason the
        # section is cut again the whole-file way, and only a second failure stops the join (#188).
        quick = window is not None
        try:
            write_section(quick)
            written = written_and_checked()
        except (ValueError, RuntimeError, subprocess.CalledProcessError):
            if not quick:
                raise
            LOG.warning('The quick cut of a section did not verify; cutting it again from the whole file.', exc_info=True)
            write_section(False)
            written = written_and_checked()
        for index, (_, cues) in wanted_text.items():
            verify_converted_text(source.name, cues, output, positions[index])
    for track in tracks:
        index = track['index']
        if index in opus_skips:
            # The pre-roll is discarded by the start skip written into the section, so sound starts at the cut.
            if written[positions[index]][0]['skip'] != opus_skips[index]:
                raise ValueError(f'{source.name}: the chosen section lost the start skip of Opus track {index + 1}.')
            continue
        # Only a section that starts after the track's first packet is affected.
        if not skips.get(index) or not kept[index] or packets[index][kept[index][0]] is packets[index][0]:
            continue
        if codecs[index] == 'aac':
            if written[positions[index]][0]['skip'] != skips[index]:
                raise ValueError(f'{source.name}: the chosen section lost the start-up setting of track {index + 1}.')
        elif not (several and index in led):
            # Sound starts where its first kept packet is, plus the start skip the decoder throws away.
            late = ((packets[index][kept[index][0]]['pts'] - seen) + Fraction(skips[index], int(track['sample_rate']))
                    ) * 1000
            progress(f'{source.name}: track {index + 1}: sound starts {float(late):.0f} ms after the first picture '
                     f'at this cut ({codecs[index]}).')
    result = join_probe(output)
    if [join_track_signature(t) for t in result['streams']] != [join_track_signature(t) for t in tracks]:
        raise ValueError(f'{source.name}: the chosen section has different track parameters.')
    for old, new in zip(tracks, result['streams']):
        new.update({key: old[key] for key in AURO_FACTS if key in old})
    result['kept_chapter_ids'] = kept_ids
    if opus_rolled:
        # Joins into FFmpeg's own append cannot carry this pre-roll cleanly (see build_join).
        result['opus_pre_roll'] = {index: float(length) for index, length in opus_rolled.items()}
    result['trim_window'] = (zero, until - from_time)
    # Where the section really begins and ends on the source's own timeline (seconds), for a job that cuts one section
    # and then goes on to remux it (D-154): the first picture a viewer sees, and the end.
    result['cut_seen'] = seen
    result['cut_until'] = origin + until
    # Re-compressed pictures come before the copied ones.
    shown = sorted([*(planned['recompress'] if recompress else ()),
                    *(packets[video_index][i]['pts'] for i in kept[video_index])])
    steps = Counter(later - earlier for earlier, later in zip(shown, shown[1:]) if later > earlier)
    picture = steps.most_common(1)[0][0] if steps else packets[video_index][kept[video_index][0]]['duration']
    # The section's length and its sound's place count from the first picture seen.
    if lead:
        result['lead_in'] = hidden
    if recompress:
        # What the checks of an MP4 or MOV join need to find the run again in the exported file (4.11).
        result['run'] = {'source': str(source), 'times': list(planned['recompress']), 'key': planned['key_pts'],
                         'first_key': shown_key_time(packets[video_index], choice)}
    first_seen = shown[hidden if lead else 0]
    result['source_length'] = shown[-1] - first_seen + picture
    for track in tracks:
        index = track['index']
        if track['codec_type'] != 'audio':
            continue
        first = kept[index][0]
        written_track = result['streams'][positions[index]]
        written_track['source_lead'] = packets[index][first]['pts'] - first_seen
        # The part's first packet then follows sound that was cut away.
        written_track['source_cut'] = first > 0
    return output, result


# Audio formats that can be produced to match another clip.
JOIN_AUDIO_TARGETS = {'ac3': 'Dolby Digital', 'eac3': 'Dolby Digital Plus',
                      'pcm_s16le': 'PCM 16-bit', 'pcm_s24le': 'PCM 24-bit'}


# A lossless target avoids adding a second round of lossy compression to any clip.
LOSSLESS_AUDIO = -1
# The highest rate for each Dolby format used here, so a lossy target loses as little as possible.
JOIN_DOLBY_BIT_RATES = {'ac3': 640_000, 'eac3': 768_000}


# Object audio cannot survive decoding, so it is never converted.
def has_object_audio(track):
    profile = str(track.get('profile', '')).lower()
    return 'atmos' in profile or 'dts:x' in profile


# The setting's name in the app, under Settings, Audio.
AURO_SETTING = "Protect tracks that can't be checked"
# A name that says Auro-3D, and what is written into a new name to keep it saying so.
AURO_NAME = re.compile(r'auro[ _-]?(?:3d|\d)|\bauro\b', re.I)
AURO_LABEL = 'Auro-3D'
# What is known about a track's Auro-3D that must follow it through each staged copy.
AURO_FACTS = ('auro', 'auro_number', 'auro_label_added')


def named_auro(track):
    tags = user_tags(track)
    # A title that pairing extended to keep another clip's marker says nothing about this clip's sound.
    if track.get('auro_label_added'):
        tags.pop('title', None)
    return bool(AURO_NAME.search(' '.join([str(track.get('profile', '')), *map(str, tags.values())])))


# Auro-3D hides height channels in the low bits of lossless audio. A track is recognised by its name, by the user
# or by examining its sound (auro_detect); the last two set the track's own mark. The mark is True, or 'unchecked'
# for a track whose sound could not be examined.
def is_auro_audio(track):
    return track.get('auro') is True or named_auro(track)


# Whether tracks that cannot be checked are protected (D-069). On unless the app says it was switched off.
def protects_unchecked_auro():
    return os.environ.get('MEEDYA_PROTECT_UNCHECKED_AURO') != '0'


# Why a track is protected: 'auro', 'unchecked' or None.
def auro_protection(track):
    if is_auro_audio(track):
        return 'auro'
    if track.get('auro') == 'unchecked' and protects_unchecked_auro():
        return 'unchecked'
    return None


# The words for why, following "Track 2".
def auro_reason(track):
    if auro_protection(track) == 'unchecked':
        return 'could not be checked for Auro-3D, so it is protected'
    return 'has Auro-3D audio'


# The second way out of a refusal for a track that is protected only because it could not be checked.
def auro_setting_way(track):
    if auro_protection(track) != 'unchecked':
        return ''
    return (f' Or, to treat it as ordinary sound, turn off "{AURO_SETTING}" in Settings, under Audio; any Auro-3D '
            'height sound in it can then be lost.')


def auro_replacement_refusal(track):
    return (f'Track {track["index"] + 1} {auro_reason(track)}. Replacing it would remove its original sound from the '
            'new file, so it cannot be replaced. Choose not to replace this track.' + auro_setting_way(track))


# Whether a new name for sound taken from this track must go on saying Auro-3D: the track itself, or an exact
# lossless copy of it, which still holds that sound.
def keeps_auro_name(source, encoded_codec):
    return (source.get('codec_type') == 'audio' and named_auro(source)
            and (not encoded_codec or encoded_codec in {'alac', 'flac'} and may_carry_auro(source)))


# Only the exact 24-bit samples of a lossless track can hold Auro-3D. A track whose depth is not given is examined.
def may_carry_auro(track):
    if not is_lossless_source(track):
        return False
    depth = int(track.get('bits_per_raw_sample') or 0) or int(track.get('bits_per_sample') or 0)
    return not depth or depth >= 24


# A track a remux must not lose quality from: it is protected, and its samples could hold Auro-3D.
def holds_auro(track):
    return bool(auro_protection(track)) and may_carry_auro(track)


# The longest the app spends examining one file's tracks for Auro-3D, in seconds.
FILE_AURO_SECONDS = 90
# Results already found in this run, for a file that has not changed since.
_auro_results = {}


# Examine these tracks of a file for Auro-3D. Returns a state and reason for each one that could carry it.
def examine_auro_tracks(path, movie, tracks):
    deadline = time.monotonic() + FILE_AURO_SECONDS
    results = {}
    for track in tracks:
        if not may_carry_auro(track):
            continue
        index = track['index']
        try:
            key = (str(path), file_revision(Path(path)), index)
            # A track that could not be checked stays so for the rest of this run: a second look that happens to
            # succeed does not undo what was already said about it.
            if key not in _auro_results:
                _auro_results[key] = auro_detect.check_track(
                    tool('ffmpeg'), path, index, float(movie.get('format', {}).get('duration') or 0), deadline,
                    ffprobe=tool('ffprobe'))
            results[index] = _auro_results[key]
        except (OSError, RuntimeError, ValueError) as error:
            LOG.info('Auro-3D check of track %s could not run.', index + 1, exc_info=True)
            results[index] = auro_detect.NOT_CHECKED, str(error).rstrip('.')
    return results


# What the app showed about a file's tracks when the job was made: for each file, the track numbers shown as
# detected and as not checked, and whether the whole file could not be examined.
_auro_shown = {}


def note_shown_auro(path, detected=None, unchecked=None, unexamined=False):
    def numbers(value):
        return {item for item in value if type(item) is int} if isinstance(value, list) else set()

    _auro_shown[os.path.realpath(path)] = numbers(detected), numbers(unchecked), unexamined is True


# Mark a track as one whose sound could not be examined, unless it is already known to hold Auro-3D.
def mark_unchecked_auro(track):
    if track.get('auro') is not True:
        track['auro'] = 'unchecked'


# Mark the tracks among these whose sound holds Auro-3D or cannot be examined, and say so. The more protective of
# what the app showed and what is found here counts. Tracks already known to be Auro-3D are not examined again.
# Returns the lines to show.
def detect_auro(label, path, movie, tracks, report=None):
    report = report or progress
    detected, unchecked, unexamined = _auro_shown.get(os.path.realpath(path), (set(), set(), False))
    lines, wanted = [], []

    def found(track):
        lines.append(f'{label}: Auro-3D detected on track {track.get("auro_number", track["index"] + 1)}. It is '
                     'protected.')

    for track in tracks:
        if track.get('codec_type', 'audio') != 'audio' or is_auro_audio(track):
            continue
        if track['index'] in detected:
            track['auro'] = True
            found(track)
        elif may_carry_auro(track):
            if unexamined or track['index'] in unchecked:
                mark_unchecked_auro(track)
            wanted.append(track)
    if wanted:
        report(f'{label}: examining {len(wanted)} lossless audio track(s) for Auro-3D…')
        results = examine_auro_tracks(path, movie, wanted)
        for track in wanted:
            state, reason = results[track['index']]
            if state == auro_detect.DETECTED:
                track['auro'] = True
                found(track)
                continue
            if state == auro_detect.NOT_CHECKED:
                mark_unchecked_auro(track)
            if track.get('auro') != 'unchecked':
                continue
            reason = reason or 'it was shown as not checked when the file was listed'
            if protects_unchecked_auro():
                effect = ('It is protected: it can only be copied or turned into 24-bit uncompressed sound. To '
                          f'convert it as usual, turn off "{AURO_SETTING}" in Settings, under Audio.')
            else:
                effect = (f'It is not protected, because "{AURO_SETTING}" is off, unless its name says Auro-3D or '
                          'you choose it in Joining.')
            lines.append(f'{label}: track {track.get("auro_number", track["index"] + 1)} was not checked for '
                         f'Auro-3D ({reason}). {effect}')
    for line in lines:
        report(line)
    return lines


# What the app shows for each track that could carry Auro-3D.
# The longest the file may take to list before the check gives up: a file on a drive that must download all of it
# first would otherwise keep the app waiting without end (#210).
AURO_LIST_SECONDS = 60


def listed_in_time(path):
    """The file listed by FFprobe, or a plain error after AURO_LIST_SECONDS: the app's reading calls (the Auro-3D list and
    the inspection) must not wait for ever on a cloud file that has to download first (#218 item 11)."""
    return probe(path, timeout=AURO_LIST_SECONDS)


def auro_detection_list(path):
    movie = listed_in_time(path)
    results = examine_auro_tracks(path, movie, [t for t in movie['streams'] if t.get('codec_type') == 'audio'])
    return [{'index': index, 'state': state} for index, (state, _) in results.items()]


# Say why a copy made from a protected track would lose Auro-3D, or None. Only unchanged channels, speaker labels and
# sample rate in 24 bits without loss keep it. A relabelled copy (7.1 wide) moves the channel positions, which could
# break Auro-3D (not verified), so it is refused (D-012, D-069: when unsure, change nothing).
def auro_copy_blocker(source, codec, target):
    if (codec in {'alac', 'flac'} and target.get('depth', 0) >= 24
            and target.get('rate') == int(source.get('sample_rate') or 0)
            and target.get('channels') == source.get('channels')
            and target.get('layout', source.get('channel_layout')) == source.get('channel_layout')):
        return None
    number = source['index'] + 1
    if auro_protection(source) == 'unchecked':
        why = (f'Track {number} could not be checked for Auro-3D, so it is protected: Auro-3D survives only')
    else:
        why = f'Track {number} has Auro-3D audio, which survives only'
    return (f'{why} an untouched copy or a lossless 24-bit copy with the same channels, speaker layout and sample '
            'rate. Keep the original track and do not make this copy from it.' + auro_setting_way(source))


# The name of a track's format where the user may mark it as Auro-3D by hand, or None: TrueHD, DTS-HD MA,
# FLAC, ALAC and 24-bit PCM.
def auro_candidate_format(track):
    if track.get('codec_type') != 'audio':
        return None
    codec = track.get('codec_name', '')
    if codec.startswith('pcm_'):
        deep = '24' in codec or '24' in (str(track.get('bits_per_raw_sample')), str(track.get('bits_per_sample')))
        return 'PCM 24-bit' if deep else None
    if codec == 'dts':
        return track['profile'] if is_lossless_source(track) else None
    return {'truehd': 'TrueHD', 'flac': 'FLAC', 'alac': 'ALAC'}.get(codec)


# The tracks of a clip that the app lists for Auro-3D: those the user may mark, and those recognised by name.
def auro_track_list(movie):
    listed = []
    for track in movie['streams']:
        if track.get('codec_type') != 'audio':
            continue
        form, named = auro_candidate_format(track), is_auro_audio(track)
        if not form and not named:
            continue
        layout = track.get('channel_layout') or f'{track.get("channels")} channels'
        tags = user_tags(track)
        label = ' · '.join(filter(None, (
            f'Track {track["index"] + 1}', tags.get('language', 'und'),
            f'{form or track.get("codec_name", "unknown").upper()} {layout}', tags.get('title', ''))))
        listed.append({'index': track['index'], 'label': label, 'selectable': bool(form), 'named': named})
    return listed


# Say why a protected track cannot take a target format. Only unchanged 24-bit samples keep Auro-3D.
def auro_blocker(source, track, target):
    if not auro_protection(track) or track.get('generated'):
        return None
    if (track.get('channels') == target.get('channels') and is_lossless_source(track) and target['codec_name'] == 'pcm_s24le'
            and str(track.get('sample_rate')) == str(target.get('sample_rate'))):
        return None
    number = track.get('auro_number', track['index'] + 1)
    if auro_protection(track) == 'unchecked':
        why = (f'{source.name}: track {number} could not be checked for Auro-3D, so it is protected: Auro-3D '
               'survives only')
    else:
        why = f'{source.name} has Auro-3D audio on track {number}, which survives only'
    return (f'{why} an untouched copy or same-rate 24-bit PCM from a lossless source. Choose Convert to PCM where '
            'it keeps this track\'s channels, or join clips whose sound already matches, so that nothing is '
            'converted.' + auro_setting_way(track))


# Conversion adds a second round of loss only when both the source and the target are lossy.
def adds_second_loss(track, target):
    if track.get('generated'):
        return False
    return not target['codec_name'].startswith('pcm_') and not is_lossless_source(track)


def join_audio_label(track):
    codec = track.get('codec_name', 'unknown')
    layout = join_track_signature(track)['channel_layout'] or f'{track.get("channels")} channels'
    rate = int(track.get('bit_rate') or 0)
    detail = f' {rate // 1000} kbit/s' if rate and not codec.startswith('pcm') else ''
    return f'{JOIN_AUDIO_TARGETS.get(codec, codec.upper())} {layout}{detail}'


# Speaker positions, used to decide whether one layout fits inside another.
SPEAKERS = {
    'mono': ('FC',), 'stereo': ('FL', 'FR'), '2.1': ('FL', 'FR', 'LFE'), '3.0': ('FL', 'FR', 'FC'),
    '3.0(back)': ('FL', 'FR', 'BC'), '4.0': ('FL', 'FR', 'FC', 'BC'), 'quad': ('FL', 'FR', 'BL', 'BR'),
    'quad(side)': ('FL', 'FR', 'SL', 'SR'), '3.1': ('FL', 'FR', 'FC', 'LFE'),
    '5.0': ('FL', 'FR', 'FC', 'BL', 'BR'), '5.0(side)': ('FL', 'FR', 'FC', 'SL', 'SR'),
    '4.1': ('FL', 'FR', 'FC', 'LFE', 'BC'), '5.1': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR'),
    '5.1(side)': ('FL', 'FR', 'FC', 'LFE', 'SL', 'SR'),
    '6.1': ('FL', 'FR', 'FC', 'LFE', 'BC', 'SL', 'SR'),
    '7.1': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'SL', 'SR'),
}
# FFmpeg's upmix filter returns sound this many samples late. Padding and trimming cancels it.
SURROUND_DELAY = 2048


# Matroska PCM often records only a channel count. Six or eight channels mean the standard layout.
def unnamed_surround(track):
    return (str(track.get('codec_name', '')).startswith('pcm_') and track.get('channels') in (6, 8)
            and track.get('channel_layout') in (None, 'unknown'))


def speaker_layout(track):
    if unnamed_surround(track):
        return '5.1' if track['channels'] == 6 else '7.1'
    return join_track_signature(track)['channel_layout']


# Where each of a clip's speakers goes inside a larger layout, or None when some have no place.
def speaker_places(source, target):
    have, want = SPEAKERS.get(source), SPEAKERS.get(target)
    if not have or not want:
        return None
    if have == ('FC',):
        return [('FC', 'c0')] if 'FC' in want else [('FL', 'c0'), ('FR', 'c0')]
    places = []
    for speaker in have:
        # Side and back surrounds are the same pair when a layout has only one of them.
        other = {'BL': 'SL', 'BR': 'SR', 'SL': 'BL', 'SR': 'BR'}.get(speaker)
        place = speaker if speaker in want else other if other in want and other not in have else None
        if not place:
            return None
        places.append((place, speaker))
    return places


# The filter that moves a track into the target's speakers. None means no speaker change is needed.
# 'keep' places each speaker and leaves the rest silent. 'mix' upmixes or downmixes.
def speaker_filter(source, target, mode):
    old, new = speaker_layout(source), speaker_layout(target)
    count, wanted = source.get('channels'), target.get('channels')
    if count == wanted:
        return None
    if mode != 'mix':
        places = speaker_places(old, new) if count < wanted else None
        if places is None:
            raise ValueError(f'{old or count} audio cannot be placed in {new or wanted} speakers unchanged. '
                             'Choose Upmix or downmix.')
        if unnamed_surround(source):
            # Unnamed channels can only be addressed by position.
            places = [(place, f'c{SPEAKERS[old].index(origin)}') for place, origin in places]
        return f'pan={new}|' + '|'.join(f'{place}={origin}' for place, origin in places)
    if old not in SPEAKERS or new not in SPEAKERS:
        raise ValueError(f'The speaker layouts {old or count} and {new or wanted} cannot be mixed safely.')
    named = f'channelmap=channel_layout={old},' if unnamed_surround(source) else ''
    if count > wanted or wanted <= 2:
        return f'{named}aresample=ochl={new}:rematrix_maxval=1.0'
    before = named
    if count == 1:
        before, old = 'aresample=ochl=stereo,', 'stereo'
    return (f'{before}apad=pad_len={SURROUND_DELAY},surround=chl_in={old}:chl_out={new}:win_size=4096,'
            f'atrim=start_sample={SURROUND_DELAY},asetpts=PTS-({SURROUND_DELAY}/SR/TB)')


# Identify what a track is for, which decides the tracks it may continue.
def track_purpose(track):
    signature = join_track_signature(track)
    return signature['codec_type'], signature['language'], signature['roles']


def paired_tracks(movie):
    return [track for track in movie['streams'] if track['codec_type'] in {'audio', 'subtitle'}]


# Pairing needs the user's approval when clips do not hold one obvious partner for every track.
def needs_pairing(movies):
    lists = [sorted(map(repr, map(track_purpose, paired_tracks(movie)))) for movie in movies]
    if any(one != lists[0] for one in lists):
        return True
    if len(set(lists[0])) == len(lists[0]):
        return False
    # Tracks with the same purpose are told apart only by format and title.
    full = [[(join_track_signature(t), user_tags(t).get('title', '')) for t in paired_tracks(movie)]
            for movie in movies]
    return any(one != full[0] for one in full)


# Suggest which track continues which: one column per clip, one row per output track.
def suggest_layout(movies, durations):
    tracks = [{t['index']: t for t in paired_tracks(movie)} for movie in movies]
    order = sorted(range(len(movies)), key=lambda i: (-len(tracks[i]), -durations[i], i))
    rows = []
    for i in order:
        unused = list(tracks[i])
        # Exact purpose first, then a language left unstated on either side.
        for loose in (False, True):
            for row in rows:
                if row['cells'][i] is not None:
                    continue
                kind, language, roles = row['purpose']

                def fits(index):
                    found = track_purpose(tracks[i][index])
                    return found[0] == kind and found[2] == roles and (
                        found[1] == language or loose and 'und' in (found[1], language))

                matches = [index for index in unused if fits(index)]
                if not matches:
                    continue
                template = tracks[row['template'][0]][row['template'][1]]
                chosen = min(matches, key=lambda index: (
                    user_tags(tracks[i][index]).get('title') != user_tags(template).get('title'),
                    tracks[i][index].get('channels') != template.get('channels')))
                row['cells'][i] = chosen
                unused.remove(chosen)
        for index in unused:
            row = {'type': tracks[i][index]['codec_type'], 'purpose': track_purpose(tracks[i][index]),
                   'template': (i, index), 'cells': [None] * len(movies)}
            row['cells'][i] = index
            rows.append(row)
    # A clip without its own track repeats its audio in that language, or its main track.
    for row in rows:
        if row['type'] != 'audio':
            continue
        for i, cell in enumerate(row['cells']):
            audio = [t for t in tracks[i].values() if t['codec_type'] == 'audio']
            if cell is not None or not audio:
                continue
            language = row['purpose'][1]
            best = min(audio, key=lambda t: (
                track_purpose(t)[1] != language, bool(track_purpose(t)[2]),
                not t.get('disposition', {}).get('default'), t['index']))
            row['cells'][i] = best['index']
    rows.sort(key=lambda row: row['type'] != 'audio')
    return rows


def track_name(track):
    title = user_tags(track).get('title', '')
    language = user_tags(track).get('language', 'und')
    detail = join_audio_label(track) if track['codec_type'] == 'audio' else track.get('codec_name', 'subtitle')
    roles = ', '.join(role.replace('_', ' ') for role in join_track_signature(track)['roles'])
    return ' · '.join(filter(None, (f'{track["index"] + 1}', language, detail, title, roles)))


# Describe the suggested pairing for the app's table.
def pairing_table(sources, movies, rows):
    table = []
    for row in rows:
        i, index = row['template']
        template = next(t for t in movies[i]['streams'] if t['index'] == index)
        empty = 'Silence' if row['type'] == 'audio' else 'Empty track'
        table.append({
            'type': row['type'], 'label': track_name(template).split(' · ', 1)[1], 'template': [i, index],
            'cells': [{'selected': -1 if cell is None else cell,
                       'choices': [{'index': -1, 'label': empty}] + [
                           {'index': t['index'], 'label': track_name(t)}
                           for t in movie['streams'] if t['codec_type'] == row['type']]}
                      for cell, movie in zip(row['cells'], movies)]})
    return {'clips': [source.name for source in sources], 'rows': table}


# Check the pairing the app sent back before anything is built from it.
def read_layout(layout, movies):
    rows = []
    for item in layout:
        i, index = item['template']
        kind = item['type']
        if kind not in {'audio', 'subtitle'} or i not in range(len(movies)) or len(item['cells']) != len(movies):
            raise ValueError('The track pairing does not match the clip list.')
        cells = [None if cell in (None, -1) else cell for cell in item['cells']]
        for movie, cell in zip([*movies, movies[i]], [*cells, index]):
            if cell is not None and not any(t['index'] == cell and t['codec_type'] == kind for t in movie['streams']):
                raise ValueError('The track pairing names a track that does not exist.')
        if all(cell is None for cell in cells):
            raise ValueError('Each output track needs a source track in at least one clip.')
        template = next(t for t in movies[i]['streams'] if t['index'] == index)
        rows.append({'type': kind, 'purpose': track_purpose(template), 'template': (i, index), 'cells': cells})
    rows.sort(key=lambda row: row['type'] != 'audio')
    return rows


# List every source track the pairing would not carry into the output.
def unpaired_tracks(sources, movies, rows):
    return [f'{source.name}: track {track_name(track)} is left out.'
            for i, (source, movie) in enumerate(zip(sources, movies)) for track in paired_tracks(movie)
            if track['index'] not in {row['cells'][i] for row in rows}]


# Silence is made in the output track's own format where this app can write it, else in PCM.
def silence_format(template):
    if template.get('codec_name') in JOIN_AUDIO_TARGETS and not has_object_audio(template):
        return template
    return dict(template, codec_name='pcm_s24le', profile=None, bit_rate=None, bits_per_raw_sample=None,
                extradata_hash=None)


# Describe each clip as it will look once its tracks are in the output order.
def planned_clip(movies, rows, number):
    movie = movies[number]
    streams = [dict(track) for track in movie['streams'] if track['codec_type'] == 'video']
    for row in rows:
        i, index = row['template']
        template = next(t for t in movies[i]['streams'] if t['index'] == index)
        cell = row['cells'][number]
        if cell is None:
            track = dict(silence_format(template) if row['type'] == 'audio' else template, generated=True)
            for key in (*AURO_FACTS, 'source_lead'):
                track.pop(key, None)
        else:
            track = dict(next(t for t in movie['streams'] if t['index'] == cell))
        # Every clip's track takes the output track's language, title and purpose.
        tags = {key: value for key, value in track.get('tags', {}).items()
                if key.lower() not in {'language', 'title'}}
        tags.update({key: value for key, value in template.get('tags', {}).items()
                     if key.lower() in {'language', 'title'}})
        track.update(tags=tags, disposition=dict(template.get('disposition', {})), source_index=cell)
        # The output track takes the template's title. Where only another clip's track said Auro-3D by name, the
        # title goes on saying it. The marks that protect each clip's own sound were set from its own names.
        if row['type'] == 'audio' and not named_auro(template) and any(
                other is not None and named_auro(next(t for t in movies[j]['streams'] if t['index'] == other))
                for j, other in enumerate(row['cells'])):
            key = next((key for key in tags if key.lower() == 'title'), 'title')
            tags[key] = f'{tags[key]} · {AURO_LABEL}' if tags.get(key) else AURO_LABEL
            track['auro_label_added'] = True
        streams.append(track)
    for position, track in enumerate(streams):
        track.update(index=position, slot=position)
    return dict(movie, streams=streams)


def mark_slots(movie):
    for position, track in enumerate(movie['streams']):
        track['slot'] = position
    return movie


# What is known about a clip and must follow it through each staged copy.
CARRIED_CLIP_FACTS = ('kept_chapter_ids', 'trim_window', 'source_length', 'lead_in', 'run', 'opus_pre_roll', 'cut_seen',
                      'cut_until')


# Write one clip with its tracks in the output order, adding silence and empty subtitle tracks.
def arrange_join_clip(number, sources, staged, movies, rows, folder):
    movie, source = movies[number], staged[number]
    planned = planned_clip(movies, rows, number)
    folder.mkdir()
    output = folder / f'{sources[number].stem}.mkv'
    before = read_clip_packets(source)
    # A track can be empty, such as subtitles that all fall outside a chosen section.
    for track in movie['streams']:
        before.setdefault(track['index'], [])
    video = next(t for t in movie['streams'] if is_motion_video(t))
    start = min(p['pts'] for p in before[video['index']])
    length = max(p['pts'] + p['duration'] for p in before[video['index']]) - start
    command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-i', str(source)]
    inputs, mapping, options = 1, [], []
    copied = {}
    videos = [t for t in movie['streams'] if t['codec_type'] == 'video']
    for position, track in enumerate(planned['streams']):
        row = None if position < len(videos) else rows[position - len(videos)]
        cell = videos[position]['index'] if row is None else row['cells'][number]
        options.extend((f'-c:{position}', 'copy'))
        if cell is not None:
            mapping.extend(('-map', f'0:{cell}'))
            copied[position] = cell
            original = next(t for t in movie['streams'] if t['index'] == cell)
        else:
            i, index = row['template']
            original = next(t for t in movies[i]['streams'] if t['index'] == index)
            if row['type'] == 'subtitle':
                command.extend(('-i', str(staged[i])))
                mapping.extend(('-map', f'{inputs}:{index}'))
                options.extend((f'-bsf:{position}', 'noise=drop=1'))
            else:
                layout = speaker_layout(track) or f'{track["channels"]}c'
                command.extend(('-itsoffset', str(float(start)), '-f', 'lavfi', '-t', str(float(length)), '-i',
                                f'anullsrc=r={track["sample_rate"]}:cl={layout}'))
                mapping.extend(('-map', f'{inputs}:a:0'))
                options.extend((f'-c:{position}', track['codec_name']))
                if rate := JOIN_DOLBY_BIT_RATES.get(track['codec_name']):
                    options.extend((f'-b:{position}', str(rate)))
                    for name, value in read_dolby_settings(staged[i], original).items():
                        options.extend((f'-{name}:{position}', str(value)))
            inputs += 1
        flags = '+'.join(key for key, value in track.get('disposition', {}).items() if value)
        options.extend((f'-disposition:{position}', flags or '0'))
        for key in ('language', 'title'):
            if row is not None:
                options.extend((f'-metadata:s:{position}', f'{key}={user_tags(track).get(key, "")}'))
    run(*command, *mapping, *options, '-map_metadata', '0', '-map_chapters', '0',
        *stale_statistic_options(planned['streams']), str(output))
    # A source track used twice is checked once for each place it was copied to.
    expected = {}
    for position, cell in copied.items():
        expected.setdefault(cell, []).append(position)
    after = read_clip_packets(output)
    for turn in range(max(map(len, expected.values()))):
        chosen = {cell: places[turn] for cell, places in expected.items() if turn < len(places)}
        if turn:
            chosen[video['index']] = expected[video['index']][0]
        verify_staged_packets({cell: before[cell] for cell in chosen}, output, chosen, after)
    result = mark_slots(join_probe(output))
    if len(result['streams']) != len(planned['streams']):
        raise ValueError(f'{sources[number].name}: the arranged clip has the wrong number of tracks.')
    for wanted, written in zip(planned['streams'], result['streams']):
        keys = ('codec_type', 'codec_name', 'language', 'roles') + (
            ('channels', 'sample_rate') if wanted['codec_type'] == 'audio' else ())
        old, new = join_track_signature(wanted), join_track_signature(written)
        if any(old[key] != new[key] for key in keys):
            raise ValueError(f'{sources[number].name}: an arranged track does not have the planned format or language.')
        if wanted.get('generated'):
            written['generated'] = True
            written.update({key: wanted[key] for key in AURO_FACTS if key in wanted})
        else:
            written.update({key: wanted[key] for key in (*AURO_FACTS, 'source_lead', 'source_cut') if key in wanted})
    result.update({key: movie[key] for key in CARRIED_CLIP_FACTS if key in movie})
    return output, result


# A track may continue only the track in the same output position once tracks have been paired.
def same_slot(track, expected):
    return expected.get('slot') is None or track.get('slot') == expected['slot']


def speaker_blocker(source, track, target, mode):
    try:
        speaker_filter(track, target, mode)
    except ValueError as error:
        return f'{source.name}: {error}'
    return None


# Compare one clip with the reference clip. Returns track pairs to convert and the blocking differences.
def compare_join_clip(source, movie, reference, speakers='keep'):
    conversions, blocking, used = [], [], set()
    tracks, wanted = movie['streams'], reference['streams']
    if len(tracks) != len(wanted):
        return [], [f'{source.name} has {len(tracks)} tracks. The other clip has {len(wanted)}.']
    signatures = {track['index']: join_track_signature(track) for track in tracks}
    pending = []
    for expected in wanted:
        signature = join_track_signature(expected)
        match = next((t for t in tracks if t['index'] not in used and signatures[t['index']] == signature
                      and same_slot(t, expected)), None)
        if match:
            used.add(match['index'])
        else:
            pending.append((expected, signature))
    for expected, signature in pending:
        kind = signature['codec_type']
        candidates = [t for t in tracks if t['index'] not in used and same_slot(t, expected) and all(
            signatures[t['index']][key] == signature[key] for key in ('codec_type', 'language', 'roles'))]
        if len(candidates) != 1:
            blocking.append(f'{source.name} has no single {kind} track matching the other clip’s '
                            f'{signature["language"]} track by language and role.')
            continue
        track = candidates[0]
        used.add(track['index'])
        differences = ', '.join(f'{key.replace("_", " ")} ({signatures[track["index"]][key]} → {value})'
                                for key, value in signature.items()
                                if signatures[track['index']][key] != value and key != 'extradata_hash')
        differences = differences or 'codec setup data'
        if kind != 'audio':
            blocking.append(f'{source.name} {kind} differs: {differences}. Joining does not re-encode {kind}.')
        elif expected.get('codec_name') not in JOIN_AUDIO_TARGETS or has_object_audio(expected):
            blocking.append(f'{source.name} audio differs, and {join_audio_label(expected)} cannot be produced.')
        elif expected.get('codec_name') in {'ac3', 'eac3'} and (expected.get('channels') or 0) > 6:
            blocking.append(f'{source.name} audio differs, and Dolby audio above 5.1 cannot be produced.')
        elif str(track.get('sample_rate')) != str(expected.get('sample_rate')):
            blocking.append(f'{source.name} audio is {track.get("sample_rate")} Hz, not '
                            f'{expected.get("sample_rate")} Hz. Joining does not resample.')
        elif has_object_audio(track):
            blocking.append(f'{source.name} has object audio ({track.get("profile")}), which conversion would discard.')
        elif blocker := speaker_blocker(source, track, expected, speakers) or auro_blocker(source, track, expected):
            blocking.append(blocker)
        else:
            conversions.append((track, expected))
    return conversions, blocking


# Plan one lossless PCM format for every audio track that differs between clips.
def plan_lossless_audio(sources, movies, reference, speakers='keep'):
    plans = [[] for _ in movies]
    blocking = []
    for expected in movies[reference]['streams']:
        if expected['codec_type'] != 'audio':
            continue
        wanted = join_track_signature(expected)
        found = []
        for source, movie in zip(sources, movies):
            matches = [t for t in movie['streams'] if same_slot(t, expected) and all(
                join_track_signature(t)[key] == wanted[key] for key in ('codec_type', 'language', 'roles'))]
            if len(matches) != 1:
                blocking.append(f'{source.name} has no single audio track matching the other clip’s '
                                f'{wanted["language"]} track by language and role.')
                break
            found.append(matches[0])
        if len(found) != len(movies):
            continue
        signatures = [join_track_signature(t) for t in found]
        if all(signature == signatures[0] for signature in signatures):
            continue
        if len({str(t.get('sample_rate')) for t in found}) != 1:
            blocking.append(f'The {wanted["language"]} audio tracks have different sample rates. '
                            'Joining does not resample.')
            continue
        if any(has_object_audio(t) for t in found if not t.get('generated')):
            blocking.append(f'The {wanted["language"]} audio includes object audio, which conversion would discard.')
            continue
        # Only sources already held in 16 bits fit in 16 bits without rounding.
        deep = not all(t.get('codec_name') == 'pcm_s16le' for t in found if not t.get('generated'))
        # Keeping speakers uses the largest layout, so nothing is squeezed. Mixing follows the majority.
        shape = expected if speakers == 'mix' else max(found, key=lambda t: (t.get('channels') or 0, t is expected))
        target = dict(expected, channels=shape.get('channels'), codec_name=f'pcm_s{24 if deep else 16}le', profile=None, extradata_hash=None,
                      bits_per_raw_sample=None, bit_rate=None, channel_layout=speaker_layout(shape),
                      sample_rate=str(expected.get('sample_rate')))
        changing = [(i, track) for i, track in enumerate(found)
                    if any(str(track.get(key)) != str(target[key])
                           for key in ('codec_name', 'sample_rate', 'channels'))]
        if lines := [line for i, track in changing
                     if (line := speaker_blocker(sources[i], track, target, speakers)
                         or auro_blocker(sources[i], track, target))]:
            blocking.extend(lines)
            continue
        for i, track in changing:
            plans[i].append((track, dict(target, index=track['index'])))
    return plans, blocking


def join_audio_format(movie):
    return json.dumps([join_track_signature(t) for t in movie['streams'] if t['codec_type'] == 'audio'],
                      sort_keys=True)


# Order clips so the audio format covering the most running time comes first.
def clips_by_format_coverage(movies, durations):
    totals = {}
    for movie, length in zip(movies, durations):
        totals[join_audio_format(movie)] = totals.get(join_audio_format(movie), 0) + length
    return sorted(range(len(movies)), key=lambda i: (-totals[join_audio_format(movies[i])], -durations[i], i))


def speaker_note(track, target, mode):
    old, new = track.get('channels'), target.get('channels')
    if old == new:
        return ''
    if mode != 'mix':
        return ', placed in the matching speakers with the others silent'
    return ', upmixed' if old < new else ', downmixed'


# Say whether the speaker choice could change the result: one output track has differing speaker counts.
def speakers_differ(movies):
    counts = {}
    for movie in movies:
        for track in movie['streams']:
            if track['codec_type'] == 'audio':
                key = track.get('slot'), track_purpose(track)
                counts.setdefault(key, set()).add(track.get('channels'))
    return any(len(found) > 1 for found in counts.values())


# Say how much running time a choice re-encodes.
def reencoded_summary(changed, durations):
    return (f'Re-encodes audio in {clip_time_label(sum(durations[i] for i in changed))} '
            f'of {clip_time_label(sum(durations))}.')


# Describe the differences and the safe choices before anything is written.
def check_join_clips(sources, movies, durations, speakers='keep'):
    first = [join_track_signature(track) for track in movies[0]['streams']]
    try:
        for source, movie in zip(sources[1:], movies[1:]):
            align_join_tracks(source, movie, first)
        return {'ready': True, 'differences': [], 'options': []}
    except ValueError:
        pass
    order = clips_by_format_coverage(movies, durations)
    majority = order[0]

    # Offer conversion only when audio is the sole obstacle.
    def without_audio(movie):
        return dict(movie, streams=[t for t in movie['streams'] if t['codec_type'] != 'audio'])

    other_blocks = [line for source, movie in zip(sources, movies)
                    for line in compare_join_clip(source, without_audio(movie), without_audio(movies[majority]))[1]]
    differences, matches, seen = [], [], set()
    majority_option = None
    for reference in order:
        changes, blocked = [], []
        for i, (source, movie) in enumerate(zip(sources, movies)):
            conversions, blocking = compare_join_clip(source, movie, movies[reference], speakers)
            blocked.extend(blocking)
            changes.extend((i, track, target) for track, target in conversions)
        if blocked:
            differences.extend(line for line in blocked if line not in differences)
            continue
        key = tuple(sorted((i, track['index']) for i, track, _ in changes))
        if not changes or key in seen:
            continue
        # Rounding decoded lossy audio to 16 bits is always worse than the 24-bit lossless choice.
        if any(target['codec_name'] == 'pcm_s16le' and track.get('codec_name') != 'pcm_s16le'
               for _, track, target in changes):
            continue
        seen.add(key)
        summary = []
        for i, track, target in changes:
            rate = JOIN_DOLBY_BIT_RATES.get(target['codec_name'])
            produced = dict(target, bit_rate=rate) if rate else target
            summary.append(f'• {sources[i].name}: {join_audio_label(track)} → {join_audio_label(produced)}'
                           f'{speaker_note(track, target, speakers)}')
        warning = any(adds_second_loss(track, target) for _, track, target in changes)
        if warning:
            summary.append('⚠ Some of this audio is already compressed, so converting it lowers its quality again.')
        if any(target['codec_name'] in JOIN_DOLBY_BIT_RATES for _, _, target in changes):
            summary.append('Copies the Dolby settings of the file being matched. Volume range instructions '
                           '(compr and dynrng) are not created for converted audio.')
        summary.append('All other audio is copied unchanged.')
        formats = {JOIN_AUDIO_TARGETS[target['codec_name']].split(' 16-')[0].split(' 24-')[0]
                   for _, _, target in changes}
        made = formats.pop() if len(formats) == 1 else None
        label = f'{"Convert anyway: match" if warning else "Match"} {sources[reference].name}'
        option = {'reference': reference, 'label': label, 'detail': '\n'.join(summary),
                  'title': (f'Convert to {made}, matching {sources[reference].name}' if made
                            else f'Convert to match {sources[reference].name}'),
                  'summary': reencoded_summary({i for i, _, _ in changes}, durations),
                  'button': f'{"Convert Anyway" if warning else "Convert"} to {made or "Match"}',
                  'recommended': False}
        matches.append(option)
        if join_audio_format(movies[reference]) == join_audio_format(movies[majority]) and not warning:
            majority_option = option
    plans, blocked = plan_lossless_audio(sources, movies, majority, speakers)
    pcm_option = None
    if any(plans) and not blocked:
        lines, added = [], 0
        for i, conversions in enumerate(plans):
            for track, target in conversions:
                lines.append(f'• {sources[i].name}: {join_audio_label(track)} → {join_audio_label(target)}'
                             f'{speaker_note(track, target, speakers)}')
                added += pcm_bytes(target, durations[i])
        pcm_option = {'reference': LOSSLESS_AUDIO, 'label': 'Convert to lossless PCM', 'recommended': False,
                      'title': 'Convert to uncompressed audio (PCM)', 'button': 'Convert to PCM',
                      'summary': reencoded_summary({i for i, found in enumerate(plans) if found}, durations)
                      + f' Needs about {added // 1_000_000} MB for the audio.',
                      'detail': '\n'.join(lines + [
                          pcm_quality_note(plans),
                          'PCM cannot carry Dolby settings such as dialogue level or volume range.'])}
    else:
        differences.extend(line for line in blocked if line not in differences)
    options = matches + ([pcm_option] if pcm_option else [])
    if other_blocks:
        differences.extend(line for line in other_blocks if line not in differences)
        options = []
    if options:
        best = majority_option or pcm_option
        if best:
            best['recommended'] = True
            options.sort(key=lambda option: not option['recommended'])
        differences = options[0]['detail'].split('\n')
    return {'ready': False, 'differences': differences, 'options': options,
            'askSpeakers': speakers_differ(movies)}


# 32-bit sound cannot be held by 24-bit PCM, so the note must not say that nothing is lost (R9).
def pcm_quality_note(plans):
    if any(int(track.get('bits_per_raw_sample') or 0) > 24 and target.get('codec_name') == 'pcm_s24le'
           for conversions in plans for track, target in conversions):
        return 'Reduces 32-bit sound to 24-bit, which is the most this uncompressed format holds here.'
    return 'Loses no further quality.'


def pcm_bytes(track, seconds):
    width = 3 if track['codec_name'] == 'pcm_s24le' else 2
    return int(int(track['sample_rate']) * int(track['channels']) * width * seconds)


# Decode Dolby audio at full range. FFmpeg otherwise applies the stream's dynamic range compression.
def full_range_decode_options(tracks):
    return [option for track in tracks if track.get('codec_name') in {'ac3', 'eac3'}
            for option in (f'-drc_scale:{track["index"]}', '0')]


# Work out the silence needed so uncompressed audio covers its clip's video. Only relative
# times are used, so a clip that does not start at zero is treated the same way.
def pcm_fill_plan(video, audio_start, rate):
    video_start = min(packet['pts'] for packet in video)
    video_end = max(packet['pts'] + packet['duration'] for packet in video)
    lead = max(0, round((audio_start - video_start) * rate))
    total = round((video_end - min(video_start, audio_start)) * rate)
    # These filters can only add samples.
    return lead, (f'adelay={lead}S:all=1,apad=whole_len={max(total, 0)},'
                  f'asetpts=PTS-({lead}/SR/TB)')


# Read when the decoded audio begins. Decoders discard encoder lead-in, so this can be later than the first packet.
def first_decoded_time(path, index):
    output = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-read_intervals', '%+#4',
                 '-show_entries', 'frame=best_effort_timestamp_time', '-of', 'csv=p=0', str(path))
    times = re.findall(r'^-?\d+\.\d+', output, re.M)
    if not times:
        raise ValueError(f'Track {index + 1} has no readable audio start time.')
    return Fraction(times[0])


# Stream one decoded audio track as raw samples.
def decoded_samples(path, index, track, codec, filters=None):
    command = (tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
               *full_range_decode_options([dict(track, index=index)]), '-i', str(path),
               '-map', f'0:{index}', *(('-af', filters) if filters else ()), '-c:a', codec, '-f', codec.removeprefix('pcm_'), 'pipe:1')
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
            try:
                while block := process.stdout.read(1 << 20):
                    yield block
            except BaseException:
                process.terminate()
                raise
            if status := process.wait():
                errors.seek(0)
                raise command_failure(command[0], status, errors.read().decode(errors='replace'))


# Prove the output is the untouched source samples with nothing but silence before and after.
def verify_filled_samples(expected, written, lead_bytes):
    original, length = hashlib.sha256(), 0
    for block in expected:
        original.update(block)
        length += len(block)
    copy, position, silent = hashlib.sha256(), 0, True
    for block in written:
        first = min(max(lead_bytes - position, 0), len(block))
        last = min(max(lead_bytes + length - position, 0), len(block))
        copy.update(block[first:last])
        silent = silent and not any(block[:first]) and not any(block[last:])
        position += len(block)
    if not length or position < lead_bytes + length or not silent or copy.digest() != original.digest():
        raise ValueError('The lossless audio does not match the decoded original.')


# Read the fixed settings stored at the start of a Dolby frame. E-AC-3 yields the dialogue level only.
def dolby_settings(frame, codec):
    if len(frame) < 12 or frame[:2] != b'\x0b\x77':
        return {}
    bits = ''.join(f'{byte:08b}' for byte in frame[:16])
    position = 45 if codec == 'eac3' else 51

    def take(count):
        nonlocal position
        value = int(bits[position:position + count] or '0', 2)
        position += count
        return value

    if codec == 'eac3':
        return {'dialnorm': -(take(5) or 31)}
    mode = int(bits[48:51], 2)
    found = {}
    # Service type, such as commentary or description. Zero is the ordinary main programme.
    if 0 < (service := int(bits[45:48], 2)) < 7:
        found['audio_service_type'] = service
    if mode & 1 and mode != 1:
        found['center_mixlev'] = ('0.707', '0.595', '0.500', '0.595')[take(2)]
    if mode & 4:
        found['surround_mixlev'] = ('0.707', '0.500', '0.000', '0.500')[take(2)]
    if mode == 2:
        found['dsur_mode'] = take(2)
    take(1)
    found['dialnorm'] = -(take(5) or 31)
    if take(1):
        take(8)
    if take(1):
        take(8)
    if take(1):
        found['mixing_level'] = 80 + take(5)
        found['room_type'] = take(2)
    # Dual mono repeats these fields for its second channel. Leave its other settings at their defaults.
    if mode:
        found['copyright'] = take(1)
        found['original'] = take(1)
    return found


def read_dolby_settings(path, track):
    codec = track['codec_name']
    result = subprocess.run((tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map',
                             f'0:{track["index"]}', '-frames:a', '1', '-c', 'copy', '-f', codec, 'pipe:1'),
                            capture_output=True)
    return {} if result.returncode else dolby_settings(result.stdout, codec)


# Re-encode only the approved audio tracks of one clip and prove everything else was copied.
def convert_join_audio(source, movie, conversions, reference_path, folder, speakers='keep'):
    tracks = movie['streams']
    folder.mkdir()
    output = folder / f'{source.stem}.mkv'
    command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-n',
               *full_range_decode_options([track for track, _ in conversions]), '-i', str(source)]
    for track in tracks:
        command.extend(('-map', f'0:{track["index"]}'))
    command.extend(('-c', 'copy', '-map_chapters', '0'))
    targets = {track['index']: target for track, target in conversions}
    before = read_clip_packets(source)
    video_index = next(track['index'] for track in tracks if is_motion_video(track))
    fills, starts, wanted_settings, mixes = {}, {}, {}, {}
    for track, target in conversions:
        index = track['index']
        mixes[index] = speaker_filter(track, target, speakers)
        if str(track.get('sample_rate')) != str(target['sample_rate']):
            raise ValueError(f'{source.name}: Joining does not change the audio sample rate.')
        if not target['codec_name'].startswith('pcm_'):
            continue
        try:
            verify_contiguous_audio(source, track)
        except ValueError as error:
            raise ValueError(f'{source.name}: track {index + 1} audio has a gap or overlap, so it cannot be '
                             'converted to PCM without moving later audio.') from error
        starts[index] = first_decoded_time(source, index)
        fills[index] = pcm_fill_plan(before[video_index], starts[index], int(track['sample_rate']))
    for number, track in enumerate(tracks):
        flags = '+'.join(key for key, value in track.get('disposition', {}).items() if value)
        command.extend((f'-disposition:{number}', flags or '0'))
        target = targets.get(track['index'])
        if not target:
            continue
        codec = target['codec_name']
        layout = join_track_signature(target)['channel_layout']
        command.extend((f'-c:{number}', codec, f'-ar:{number}', str(target['sample_rate']),
                        f'-ac:{number}', str(target['channels'])))
        if layout:
            command.extend((f'-channel_layout:{number}', layout))
        index = track['index']
        if chain := [step for step in (mixes[index], fills[index][1] if index in fills else None) if step]:
            command.extend((f'-filter:{number}', ','.join(chain)))
        note = ''
        rate = JOIN_DOLBY_BIT_RATES.get(codec)
        if rate:
            command.extend((f'-b:{number}', str(rate)))
            settings = read_dolby_settings(reference_path, target)
            wanted_settings[track['index']] = settings
            for name, value in settings.items():
                command.extend((f'-{name}:{number}', str(value)))
            if settings:
                note = ', copying ' + ', '.join(f'{name.replace("_", " ")} {value}' for name, value in settings.items())
        produced = dict(target, bit_rate=rate) if rate else target
        progress(f'{source.name}: converting track {track["index"] + 1} from {join_audio_label(track)} '
                 f'to {join_audio_label(produced)}{note}.')
    run(*command, *stale_statistic_options(tracks), str(output))
    positions = {track['index']: number for number, track in enumerate(tracks)}
    verify_staged_packets({i: p for i, p in before.items() if i not in targets}, output, positions)
    after = read_clip_packets(output)
    result = join_probe(output)
    for index, target in targets.items():
        old, new = before[index], after.get(positions[index], [])
        written = result['streams'][positions[index]]
        if any(str(written.get(key)) != str(target.get(key)) for key in ('codec_name', 'channels', 'sample_rate')):
            raise ValueError(f'{source.name}: the converted track does not have the approved format.')
        # Encoders add up to a frame of lead-in and padding at each end.
        if not new:
            raise ValueError(f'{source.name}: the converted audio is empty.')
        # Filled PCM is checked sample by sample below, and for an unbroken timeline.
        edges = () if index in fills else (lambda p: p[0]['pts'], lambda p: p[-1]['pts'] + p[-1]['duration'])
        for edge in edges:
            if abs(edge(new) - edge(old)) > Fraction(50, 1000):
                raise ValueError(f'{source.name}: the converted audio changed length or sync.')
        run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-i', str(output),
            '-map', f'0:{positions[index]}', '-f', 'null', '-')
        original = next(track for track in tracks if track['index'] == index)
        codec = target['codec_name']
        if index in wanted_settings:
            written_settings = read_dolby_settings(output, written)
            if lost := [name for name, value in wanted_settings[index].items() if written_settings.get(name) != value]:
                raise ValueError(f'{source.name}: the converted audio did not keep its Dolby {", ".join(lost)}.')
        if index in fills:
            verify_contiguous_audio(output, written)
            lead = fills[index][0]
            # The filled track must start where the source audio or video started, whichever came first.
            wanted = 0 if lead else starts[index] - min(p['pts'] for p in before[video_index])
            found = (first_decoded_time(output, positions[index])
                     - min(p['pts'] for p in after[positions[video_index]]))
            if abs(wanted - found) > Fraction(2, 1000):
                raise ValueError(f'{source.name}: the converted audio changed sync with the video.')
            width = int(codec[5:7]) // 8 * int(target['channels'])
            verify_filled_samples(decoded_samples(source, index, original, codec, mixes[index]),
                                  decoded_samples(output, positions[index], written, codec), lead * width)
    for position, track in enumerate(tracks):
        # A converted track's times are those of its new packets.
        for key in ('slot', 'generated', *AURO_FACTS,
                    *(() if track['index'] in targets else ('source_lead', 'source_cut'))):
            if key in track:
                result['streams'][position][key] = track[key]
    result.update({key: movie[key] for key in CARRIED_CLIP_FACTS if key in movie})
    return output, result


# Match tracks across clips even if their container order is different.
def align_join_tracks(source, movie, baseline, quiet=False):
    tracks = movie['streams']
    signatures = [join_track_signature(track) for track in tracks]
    if signatures == baseline:
        return movie
    if len(signatures) != len(baseline):
        raise ValueError(f'{source.name} has {len(tracks)} tracks. The first clip has {len(baseline)}.')
    aligned = []
    for slot, expected in enumerate(baseline, 1):
        matches = [track for track, actual in zip(tracks, signatures) if actual == expected]
        # Paired clips are already in output order, even when two tracks look alike.
        if len(matches) > 1 and signatures[slot - 1] == expected:
            matches = [tracks[slot - 1]]
        if not matches:
            closest = min(signatures, key=lambda actual: sum(
                actual[field] != value for field, value in expected.items()))
            differences = ', '.join(
                'setup data (the codec\'s own settings at the start of the track, which can carry HDR10 or encoder '
                'messages) differs, though the picture size and shape are the same' if field == 'extradata_hash'
                else f'{field.replace("_", " ")} ({value} → {closest[field]})'
                for field, value in expected.items() if closest[field] != value)
            raise ValueError(f'{source.name} has no match for track {slot} of the first clip: {differences}.')
        if len(matches) != 1:
            raise ValueError(f'{source.name} has multiple matches for track {slot}. '
                             'Put its tracks in the same order as the first clip before joining.')
        aligned.append(matches[0])
    if len({track['index'] for track in aligned}) != len(tracks):
        raise ValueError(f'{source.name} does not have a one-to-one match to the first clip’s tracks.')
    if not quiet:
        progress(f'{source.name}: matching equivalent tracks to the first clip’s order.')
    return dict(movie, streams=aligned)


# One line of FFprobe's compact packet list. Newer versions name priming and end padding after the kind
# of side data, as side_datum/skip_samples:skip_samples. Older ones print the bare names.
def packet_fields(line):
    fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
    for name in ('skip_samples', 'discard_padding'):
        for key in [key for key in fields if key.endswith(':' + name)]:
            fields[name] = fields.pop(key)
    return fields


# Read timing, payload hashes and padding used to verify a join. hashed=False leaves the hashes out, which is much
# faster because every byte of the file is then not read (#188). window=(from, to), in seconds, reads only that stretch.
def scan_join_packets(path, consume, hashed=True, window=None):
    command = [tool('ffprobe'), '-v', 'error', '-show_packets', *(('-show_data_hash', 'sha256') if hashed else ()),
               *(('-read_intervals', f'{float(window[0]):.6f}%{float(window[1]):.6f}') if window else ()),
               '-show_entries', 'packet=stream_index,pts,pts_time,duration_time,size,' + ('data_hash,' if hashed else '')
               + 'flags:packet_side_data=skip_samples,discard_padding', '-of', 'compact=p=0', str(path)]
    with tempfile.TemporaryFile(mode='w+t') as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            try:
                for line in process.stdout:
                    fields = packet_fields(line)
                    if 'stream_index' not in fields:
                        continue
                    if (hashed and 'data_hash' not in fields) or fields.get('pts_time') in (None, 'N/A'):
                        raise ValueError(f'{path.name} contains a packet without a hash or presentation time.')
                    consume(int(fields['stream_index']), fields)
                    # Reading and checking are most of a join's time; the packets read move its progress (#310).
                    job_progress.read(int(fields.get('size') or 0))
            except BaseException:
                process.terminate()
                raise
            if status := process.wait():
                errors.seek(0)
                raise command_failure(command[0], status, errors.read())


# Check the order and timing of all copied packets at clip boundaries. Priming and end padding must stay
# as they were, with one exception that Matroska forces: it holds a start skip only once for each track,
# so the first sound packet of a later section may arrive without its skip. primed, when given, receives
# each skip dropped that way, in samples, by (section, track). A section's last AAC packet that was stored
# shorter than one sound frame, which is how FFmpeg marks end padding in Matroska, may arrive as one full
# frame; ended, when given, receives the samples added that way. facts, when given, receives what each section
# holds, for lining up its sound in MP4 and MOV. lined_up names the sound tracks of an MP4 or MOV join that
# the layout places from the sources' own facts: any section of those may also lose its start skip or end
# padding, though every packet's time and content is still compared.
def verify_join_packets(sources, output, movies, scratch, primed=None, facts=None, ended=None, lined_up=()):
    from contextlib import ExitStack

    streams = movies[0]['streams']
    count = len(streams)
    offsets = {}
    bounds = {}
    spans = {}
    totals = Counter()
    tolerance = Fraction(2, 1000)

    def played_to_full_frame(segment, slot, stored, arrived):
        """The samples added when arrived is one full AAC frame and stored was shorter, otherwise None."""
        track = movies[segment]['streams'][slot]
        if track.get('codec_name') != 'aac':
            return None
        frame, rate = sound_frame_length(sources[segment], track), int(track['sample_rate'])
        if arrived > stored and stored < Fraction(frame, rate) and abs(arrived - Fraction(frame, rate)) <= tolerance:
            return frame - round(stored * rate)
        return None

    def same_played_length(segment, slot, stored, arrived, padding, kept_padding):
        """True when a section's last sound packet plays the same length as it did in the source (D-201). What plays is
        the stored duration, less the end padding when the packet is stored as one whole frame: FFmpeg 9.1 and Apple's
        encoder store the whole frame and mark the padding, while MKVToolNix may store only the part that plays with the
        same padding mark. Both play the same samples. A packet whose played length really differs is not accepted."""
        track = movies[segment]['streams'][slot]
        if track.get('codec_type') != 'audio' or not (padding or kept_padding):
            return False
        try:
            frame, rate = sound_frame_length(sources[segment], track), int(track['sample_rate'])
        except (ValueError, KeyError, TypeError):
            return False
        whole = Fraction(frame, rate)

        def played(duration, padded):
            return duration - Fraction(padded, rate) if abs(duration - whole) <= tolerance else duration

        return abs(played(stored, padding) - played(arrived, kept_padding)) <= tolerance

    with ExitStack() as stack:
        records = [stack.enter_context((scratch / f'packets-{i}').open('w+t')) for i in range(count)]
        for segment, (source, movie) in enumerate(zip(sources, movies)):
            indices = {track['index']: i for i, track in enumerate(movie['streams'])}
            started = set()
            held = {}

            # Record copied packet hashes and timings, requiring each joined video segment to start at a keyframe.
            def record(index, packet):
                slot = indices[index]
                if slot not in started and streams[slot]['codec_type'] == 'video' and 'K' not in packet.get('flags', ''):
                    raise ValueError(f'{source.name} track {slot + 1} does not begin at a keyframe.')
                first = slot not in started
                started.add(slot)
                if facts is not None and streams[slot]['codec_type'] in {'video', 'audio'}:
                    note_section_packet(held.setdefault(slot, {}), streams[slot]['codec_type'], packet)
                totals[segment, slot] += 1
                records[slot].write(json.dumps([segment, packet['pts_time'], packet.get('duration_time'),
                                                packet['data_hash'], int(packet.get('skip_samples', 0)),
                                                int(packet.get('discard_padding', 0)), first,
                                                totals[segment, slot]]) + '\n')

            scan_join_packets(source, record)
            if any(track['codec_type'] in {'video', 'audio'} and i not in started for i, track in enumerate(streams)):
                raise ValueError(f'{source.name} has an empty video or audio track.')
            if facts is not None:
                facts[segment] = section_facts(movie, held)

        for record_file in records:
            record_file.seek(0)
        indices = {track['index']: i for i, track in enumerate(probe(output)['streams'])}

        # Compare each joined packet with the next recorded source packet for that track.
        def compare(index, packet):
            slot = indices[index]
            record_line = records[slot].readline()
            if not record_line:
                raise ValueError(f'Joining added packets to track {slot + 1}.')
            segment, pts, duration, digest, skip, padding, first, ordinal = json.loads(record_line)
            kept_skip = int(packet.get('skip_samples', 0))
            dropped = ((segment > 0 or slot in lined_up) and first and streams[slot]['codec_type'] == 'audio'
                       and skip > 0 and kept_skip == 0)
            kept_padding = int(packet.get('discard_padding', 0))
            unpadded = slot in lined_up and padding != 0 and kept_padding == 0
            if (padding != kept_padding and not unpadded) or (kept_skip != skip and not dropped):
                raise ValueError(f'Joining changed audio priming or end padding in track {slot + 1}.')
            if dropped and primed is not None:
                primed[segment, slot] = skip
            if packet['data_hash'] != digest:
                raise PacketsChanged(f'Joining changed packet content or order in {sources[segment].name}, track {slot + 1}.',
                                     segment, slot)
            delta = Fraction(packet['pts_time']) - Fraction(pts)
            if abs(delta - offsets.setdefault(segment, delta)) > tolerance:
                raise ValueError(f'Joining changed timing or sync in {sources[segment].name}, track {slot + 1}.')
            written = packet.get('duration_time')
            if streams[slot]['codec_type'] in {'video', 'audio'}:
                start = Fraction(packet['pts_time'])
                end = start + (Fraction(written) if written not in (None, 'N/A') else 0)
                for table, key in ((bounds, segment), (spans, (segment, slot))):
                    earliest, latest = table.get(key, (start, end))
                    table[key] = min(earliest, start), max(latest, end)
            if duration not in (None, 'N/A') and written not in (None, 'N/A'):
                if abs(Fraction(duration) - Fraction(written)) > tolerance:
                    # Only the section's last packet, which the totals of the finished source scan identify.
                    last = ordinal == totals[segment, slot]
                    added = (played_to_full_frame(segment, slot, Fraction(duration), Fraction(written))
                             if last else None)
                    if added is None and not (last and same_played_length(segment, slot, Fraction(duration),
                                                                           Fraction(written), padding, kept_padding)):
                        raise ValueError(f'Joining changed a packet duration in track {slot + 1}.')
                    # Stored another way but played the same (D-201): nothing was added or lost, so nothing is noted.
                    if added is not None and ended is not None:
                        ended[segment, slot] = added

        scan_join_packets(output, compare)
        if any(record_file.readline() for record_file in records):
            raise ValueError('Joining lost source packets.')
    for i in range(1, len(sources)):
        # Compare each track with itself. Encoded audio may begin a few milliseconds early with its lead-in.
        overlapping = any(
            (i, slot) in spans and (i - 1, slot) in spans
            and spans[i, slot][0] < spans[i - 1, slot][1] - (
                Fraction(6, 1000) if streams[slot]['codec_type'] == 'audio' else tolerance)
            for slot in range(count))
        if overlapping:
            raise ValueError(f'Video or audio overlaps at the boundary from {sources[i - 1].name} to {sources[i].name}.')
        if bounds[i][0] > bounds[i - 1][1] + Fraction(1, 10):
            raise ValueError(f'The join leaves a gap between {sources[i - 1].name} and {sources[i].name}. '
                             'A subtitle or other track may run past the end of the video.')
    return offsets, bounds


# Gather what one part's packets say about its section, one packet at a time.
def note_section_packet(held, kind, packet):
    pts = Fraction(packet['pts_time'])
    if kind == 'video':
        held.setdefault('times', []).append(pts)
        return
    if 'first' not in held:
        held.update(first=pts, skip=int(packet.get('skip_samples', 0)), sizes=[])
    held['padding'] = int(packet.get('discard_padding', 0))
    size = int(packet.get('size', 0))
    if held['sizes'] and held['sizes'][-1][1] == size:
        held['sizes'][-1][0] += 1
    else:
        held['sizes'].append([1, size])


# One section of a join: its pictures, how long it lasts and where each sound track sits against them. Times
# come from the source's own packets where they were noted, since a Matroska copy rounds them to milliseconds.
def section_facts(movie, held):
    video = next(slot for slot, track in enumerate(movie['streams']) if track['codec_type'] == 'video')
    times = sorted(held[video]['times'])
    steps = Counter(later - earlier for earlier, later in zip(times, times[1:]) if later > earlier)
    picture = steps.most_common(1)[0][0] if steps else Fraction(1, 25)
    # lead_in counts the pictures kept before the section's first shown one; its length and its sound's lead then
    # count from that picture.
    lead_in = movie.get('lead_in', 0)
    sound = []
    for slot, track in enumerate(movie['streams']):
        if track['codec_type'] != 'audio':
            continue
        found = held[slot]
        sound.append({'codec': track.get('codec_name'), 'rate': int(track['sample_rate']), 'sizes': found['sizes'],
                      'packets': sum(count for count, _ in found['sizes']), 'skip': found['skip'],
                      'padding': found['padding'], 'cut': track.get('source_cut', False),
                      'lead': track.get('source_lead', found['first'] - times[lead_in])})
    length = movie.get('source_length') or times[-1] - times[0] + picture
    # How long the last picture is shown, counted as the length is from the first shown picture.
    return {'pictures': len(times), 'picture': picture, 'lead_in': lead_in, 'length': length,
            'last': length - (times[-1] - times[lead_in]), 'sound': sound}


# Note an untrimmed MP4 or MOV clip's own times, before anything copies it into MKV.
def note_source_times(source, movie):
    if source.suffix.lower() not in ORIGINAL_CLIP_TYPES:
        return

    def times(index, count):
        text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-read_intervals', f'%+#{count}',
                   '-show_entries', 'packet=pts_time', '-of', 'compact=p=0', str(source))
        return [Fraction(value) for line in text.splitlines()
                if (value := packet_fields(line).get('pts_time')) not in (None, 'N/A')]

    video = next(track for track in movie['streams'] if is_motion_video(track))
    shown = times(video['index'], 64)
    if not shown or not video.get('duration'):
        return
    movie['source_length'] = Fraction(video['duration'])
    for track in movie['streams']:
        if track['codec_type'] == 'audio' and (first := times(track['index'], 1)):
            track['source_lead'] = first[0] - min(shown)


# How many samples one packet of a track of fixed-length frames holds (1 for PCM, where each packet's size gives
# its count). Raise when that cannot be relied on.
def sound_frame_length(path, track):
    codec = str(track.get('codec_name'))
    if codec.startswith('pcm_'):
        return 1
    if codec in FIXED_FRAME_SOUND:
        # FFprobe prints no frame length for a track, so the decoder's first frames give it. With skip_manual it
        # shows whole frames, rather than cutting the start-up samples off the first.
        text = run(tool('ffprobe'), '-v', 'error', '-flags2', '+skip_manual', '-select_streams', str(track['index']),
                   '-read_intervals', '%+#16', '-show_entries', 'frame=nb_samples', '-of', 'compact=p=0', str(path))
        found = {int(value) for line in text.splitlines()
                 if (value := packet_fields(line).get('nb_samples', '')).isdigit()}
        if len(found) == 1:
            return found.pop()
        raise ValueError(f'its {sound_name(track)} sound packets do not each hold the same number of samples')
    raise ValueError(f'its {sound_name(track)} sound cannot be lined up')


# The bytes one sample of each channel takes in a PCM track.
def pcm_block(track):
    bits = int(track.get('bits_per_sample') or 0)
    if bits <= 0 or bits % 8 or not track.get('channels'):
        raise ValueError('The size of its PCM sound samples cannot be read')
    return bits // 8 * int(track['channels'])


# One AC-3 sync frame, which is one packet, holds this many samples, as does an E-AC-3 packet of six blocks.
AC3_FRAME = 1536


# How many samples one packet of an AC-3 or E-AC-3 track holds. Raise unless every packet decodes to exactly that.
def ac3_frame_length(path, track):
    # With skip_manual the decoder shows whole frames, rather than cutting the start-up samples off the first.
    text = run(tool('ffprobe'), '-v', 'error', '-flags2', '+skip_manual', '-select_streams', str(track['index']),
               '-count_packets',
               '-show_entries', 'stream=nb_read_packets:frame=nb_samples', '-of', 'compact', str(path))
    samples, packets = [], None
    for line in text.splitlines():
        section, _, rest = line.partition('|')
        if section == 'frame':
            samples.append(packet_fields(rest).get('nb_samples'))
        elif section == 'stream':
            packets = packet_fields(rest).get('nb_read_packets')
    if not samples or str(len(samples)) != packets or set(samples) != {str(AC3_FRAME)}:
        raise ValueError(f'its {sound_name(track)} sound packets do not each hold {AC3_FRAME} samples')
    return AC3_FRAME


def sound_name(track):
    codec = str(track.get('codec_name'))
    return {'ac3': 'AC-3', 'eac3': 'E-AC-3', 'truehd': 'TrueHD', 'opus': 'Opus'}.get(
        codec, 'PCM' if codec.startswith('pcm_') else codec.upper().replace('_', ' '))


# Sound whose packets the MP4 and MOV layout can place (exact-starts 4.12): each packet holds a fixed number of
# samples, or, for PCM, a number its size gives.
FIXED_FRAME_SOUND = {'aac', 'mp3', 'mp2', 'ac3', 'eac3', 'dts'}


def can_line_up(codec):
    return codec in FIXED_FRAME_SOUND or str(codec).startswith('pcm_')


class JoinNotSaved(ValueError):
    """An MP4 or MOV join that failed a check. reason says why in a few words, for a notice about trying again."""

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


# Notice I: why a join cannot go into MP4 or MOV.
def sound_out_of_step(reason):
    return JoinNotSaved(f'Joining into MP4 or MOV would put the sound out of step, because {reason}. Choose MKV, '
                        'which keeps it in step. Nothing was saved.', str(reason))


# The sections of a join in the form the layout writer takes. path holds the joined sound, as the joined MKV or
# the exported file does.
def join_layout_sections(path, facts, sources):
    tracks = [track for track in probe(path)['streams'] if track['codec_type'] == 'audio']
    if any(len(section['sound']) != len(tracks) for section in facts):
        raise ValueError('The file does not hold the expected sound tracks')
    sections = [{'name': source.name, 'pictures': section['pictures'], 'lead_in': section.get('lead_in', 0),
                 'length': section['length'], 'last': section['last'], 'sound': []} for source, section in zip(sources, facts)]
    for number, track in enumerate(tracks):
        codec = track.get('codec_name')
        for clip, (source, section) in enumerate(zip(sources, facts), 1):
            held = section['sound'][number]['codec']
            if held != codec or not can_line_up(codec):
                raise mp4_edits.LayoutError(f'clip {clip} ({source.name}) has {sound_name({"codec_name": held})} '
                                            'sound, which this app cannot yet line up in MP4 or MOV')
        pcm = str(codec).startswith('pcm_')
        # Every AC-3 and E-AC-3 packet is checked, since their frames may hold fewer samples than usual.
        frame = ac3_frame_length(path, track) if codec in {'ac3', 'eac3'} else sound_frame_length(path, track)
        # The exported file's usual sample length must agree.
        if (not pcm and path.suffix.lower() in QUICKTIME_EXTENSIONS
                and abs(mp4_edits.typical_sample(path, number) - frame) > Fraction(int(track['sample_rate']), 1000) + 1):
            raise ValueError(f'Its sound packets do not each hold {frame} samples')
        block = pcm_block(track) if pcm else None
        for section, wanted in zip(facts, sections):
            sound = dict(section['sound'][number])
            if pcm:
                # PCM packets hold different numbers of samples, and the file may regroup them.
                if any(size % block for _, size in sound['sizes']):
                    raise ValueError('A PCM sound packet does not hold whole samples')
                sound['packets'] = sum(count * size for count, size in sound['sizes']) // block
            wanted['sound'].append(dict({key: sound[key] for key in ('codec', 'rate', 'packets', 'lead', 'cut')},
                                        frame=frame))
    return sections


# Refuse before the export a join whose sound cannot be placed: a codec the layout cannot line up, or sound that
# stops a picture or more before its pictures do.
def check_join_sound(joined, facts, sources):
    try:
        # A millisecond is the coarsest clock the export gives its pictures.
        mp4_edits.section_starts(join_layout_sections(joined, facts, sources), 1000)
    except mp4_edits.LayoutError as error:
        raise sound_out_of_step(error) from error


# Write the sound-led layout into the exported file and check it (4.12).
def write_join_layout(exported, facts, sources):
    output = exported.with_name(f'.mm-aligned-{secrets.token_hex(6)}{exported.suffix}')
    try:
        sections = join_layout_sections(exported, facts, sources)
        plan = mp4_edits.write_join_edits(exported, output, sections)
        mp4_edits.verify_join_edits(exported, output, plan, sections, tool('ffprobe'))
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return output, plan, sections


LAYOUT_ERRORS = (ValueError, RuntimeError, OSError, KeyError, IndexError, StopIteration, struct.error,
                 subprocess.CalledProcessError)


def failed_check(error):
    reason = str(error).rstrip('.')
    # A name such as FFmpeg keeps its capital.
    return reason if reason[1:2].isupper() else reason[:1].lower() + reason[1:]


# Place the pictures of an MP4 or MOV join where their sound plays, and hide any lead-in pictures. This is used for
# two or more sections, and for one section that hides pictures. Nothing that fails a check is published.
def lay_out_join(exported, facts, sources, parts=None, runs=()):
    hiding = any(section.get('lead_in') for section in facts)
    if hiding:
        progress('Hiding lead-in frames and checking the edit lists…')
    try:
        output, plan, sections = write_join_layout(exported, facts, sources)
        if hiding:
            check_lead_ins(parts, exported, output, plan, sections)
        if any(runs):
            check_recompressions(parts, exported, output, plan, runs)
    except lead_in_checks.CheckFailed as error:
        raise JoinNotSaved(f'The {"re-compressed pictures" if any(runs) and not hiding else "hidden lead-in frames"} '
                           f'could not be checked, because {error}. Nothing was saved.', str(error)) from error
    except mp4_edits.LayoutError as error:
        raise sound_out_of_step(error) from error
    except LAYOUT_ERRORS as error:
        LOG.warning('The join layout could not be written and checked.', exc_info=True)
        raise sound_out_of_step(f'the new file could not be written and checked ({failed_check(error)})') from error
    progress(f'Sound and pictures are lined up and checked at the start of each of {len(sections)} section(s).')
    if len(sections) == 1:
        return output
    # A hold, or an early end, shorter than a tick of the file's clock is rounding.
    tick = Fraction(1, plan['scale'])
    early = [(number, -hold) for number, hold in enumerate(plan['holds'], 1) if hold < -tick]
    for number, short in early:
        progress(f'The last picture of clip {number} ({sources[number - 1].name}) ends {math.ceil(short * 1000)} ms '
                 'early, because its sound stops that much before its pictures do. The picture stays in the file, but '
                 'it may be too brief to see. Sound and pictures stay in step.')
    longest = max((hold for hold in plan['holds']), default=Fraction(0))
    if longest > tick:
        progress('At each join the last picture of the section before stays on screen for up to '
                 f'{math.ceil(longest * 1000)} ms while its sound ends and the next section\'s sound starts. Sound '
                 'and pictures stay in step.')
    elif not early:
        progress('No picture is held at any join. Sound and pictures stay in step.')
    tracks = [track for track in probe(output)['streams'] if track['codec_type'] == 'audio']
    for number, overrun in plan['aligned']:
        progress(f'In this join the {sound_name(tracks[number])} sound track runs longer than the others, so it is '
                 'lined up with edit lists. Apple\'s players keep it in step, and players that follow the file\'s '
                 'timing do too, though FFmpeg-based players can lose about the first fiftieth of a second of that '
                 'track after each join. A player that plays sound as one continuous run could let that track drift up to about '
                 f'{max(math.ceil(overrun * 1000), 1)} ms late by the end. Choose MKV if you use such a player.')
    if plan['aligned']:
        progress('Because of those edit lists, this app cannot yet use this file in another join or remux it to MKV. '
                 'It can be remuxed to MP4 or MOV. Keep the original clips if you may want to join again.')
    return output


# Checks 5 and 6 of a file with hidden lead-in pictures: what FFmpeg and Apple's decoder show where its sections
# start. The new file is removed when either fails.
def check_lead_ins(parts, exported, output, plan, sections):
    try:
        expected = [(part, sorted(packet['pts'] for packet in window_packets(part, 'V:0'))[section['lead_in']:])
                    for part, section in zip(parts, sections)]
        lead_in_checks.check_seams(tool('ffmpeg'), expected, output, plan)
        helper = lead_in_checks.apple_helper()
        if helper:
            hidden = [number for number, section in enumerate(sections) if section['lead_in']]
            lead_in_checks.check_apple(helper, exported, output, plan, hidden)
            progress('FFmpeg and Apple\'s decoder show the planned pictures where the sections start.')
        else:
            progress('FFmpeg shows the planned pictures where the sections start. The check with Apple\'s decoder '
                     'was skipped, because this copy of the app does not include its helper.')
    except BaseException:
        output.unlink(missing_ok=True)
        raise


# Notice J of the join (#139), given before the join from the tracks' own lengths: a later sound track that runs longer
# than the first is lined up with edit lists in an MP4 or MOV join, and FFmpeg-based players can lose about the first
# fiftieth of a second of it after each join. The join's own Run Log line says it exactly; this says it may happen.
def track_length(track):
    """A track's length in seconds: its own, or the DURATION tag that Matroska files carry, or 0."""
    if track.get('duration') not in (None, 'N/A'):
        return Fraction(track['duration'])
    text = next((value for key, value in track.get('tags', {}).items() if key.lower() == 'duration'), '')
    found = re.fullmatch(r'(\d+):(\d\d):(\d\d(?:\.\d+)?)', text)
    return (int(found[1]) * 3600 + int(found[2]) * 60 + Fraction(found[3])) if found else Fraction(0)


def join_longer_sound_notices(sources, movies, extension):
    return [notice for _, notice in join_longer_sound_pairs(sources, movies, extension)]


# The clips whose later sound track runs longer than their first, each with its notice.
def join_longer_sound_pairs(sources, movies, extension):
    if extension not in QUICKTIME_EXTENSIONS or len(sources) < 2:
        return []
    found = []
    for source, movie in list(zip(sources, movies))[:-1]:
        lengths = [track_length(track) for track in movie['streams'] if track['codec_type'] == 'audio']
        if len(lengths) > 1 and max(lengths[1:]) > lengths[0] + Fraction(1, 50):
            found.append((source, f'{source.name}: a later sound track runs longer than the first. In the joined '
                         f'{extension[1:].upper()} it is lined up with edit lists, which Apple\'s players keep in step, but '
                         'FFmpeg-based players can lose about the first fiftieth of a second of that track after each '
                         'join. Choose MKV if you use such a player.'))
    return found


# Checks 1 to 3 of exact-starts 4.11 for an MP4 or MOV join with re-compressed starts: what FFmpeg and Apple's
# decoder show at each run, and that every keyframe carries its setup data. The new file is removed when one fails.
def check_recompressions(parts, exported, output, plan, runs):
    try:
        progress('Checking the re-compressed pictures with FFmpeg…')
        times = [(part, sorted(packet['pts'] for packet in window_packets(part, 'V:0'))) for part in parts]
        lead_in_checks.check_runs(tool('ffmpeg'), times, output, plan, runs)
        video = next(track for track in probe(exported)['streams'] if is_motion_video(track))
        if not setup_is_complete(setup_coverage(exported, video['index'])):
            raise lead_in_checks.CheckFailed('a keyframe of the new file lacks its video setup data')
        helper = lead_in_checks.apple_helper()
        if helper:
            progress('Checking the re-compressed pictures with Apple\'s decoder…')
            lead_in_checks.check_apple_runs(helper, tool('ffmpeg'), tool('ffprobe'), output, plan, runs,
                                            exported.parent)
            progress('FFmpeg and Apple\'s decoder show the original pictures where the sections start.')
        else:
            progress('FFmpeg shows the original pictures where the sections start. The check with Apple\'s decoder '
                     'was skipped, because this copy of the app does not include its helper.')
    except BaseException:
        output.unlink(missing_ok=True)
        raise


# A single section has no join. AAC is lined up with its pictures as before; otherwise, and when that fails, the
# export is kept only if its sound is within half a picture of them.
def line_up_single_section(exported, facts, sources):
    others = sorted({sound_name(track) for track in probe(exported)['streams']
                     if track['codec_type'] == 'audio' and track.get('codec_name') != 'aac'})
    if others:
        return keep_single_section(exported, facts, f'its {" and ".join(others)} sound is not edited')
    try:
        output, plan, _ = write_join_layout(exported, facts, sources)
    except LAYOUT_ERRORS as error:
        LOG.warning('The edits could not be written and checked.', exc_info=True)
        return keep_single_section(exported, facts, failed_check(error))
    progress('Sound and pictures are lined up and checked at the start of each of 1 section(s). Largest rounding '
             f'{float(plan["rounding"] * 1000):.3f} ms.')
    return output


def keep_single_section(exported, facts, reason):
    try:
        lags = mp4_edits.plain_export_lags(exported, facts[0])
    except LAYOUT_ERRORS as error:
        LOG.warning('The sound position of the plain export could not be measured.', exc_info=True)
        raise sound_out_of_step(f'the position of its sound could not be checked ({reason}; '
                                f'{failed_check(error)})') from error
    drift = max(map(abs, lags), default=Fraction(0))
    late = max(math.ceil(drift * 1000), 1)
    if drift > facts[0]['picture'] / 2:
        raise sound_out_of_step(f'its sound would play up to {late} ms from its pictures ({reason})')
    progress(f'The sound is kept where the export placed it ({reason}). It is within {late} ms of its pictures.')
    return exported


# HEVC setup data is the video, sequence and picture parameter sets (unit types 32, 33 and 34). SEI is 39.
HEVC_SETUP_UNITS = (32, 33, 34)
HEVC_SEI_UNIT = 39
HEVC_SETUP_REMOVAL = 'filter_units=remove_types=' + '|'.join(map(str, HEVC_SETUP_UNITS))
# Also takes out the SEI messages that hevc_mp4toannexb copies from the setup data into each keyframe.
HEVC_SETUP_AND_SEI_REMOVAL = f'{HEVC_SETUP_REMOVAL}|{HEVC_SEI_UNIT}'
# H.264 setup data is the sequence and picture parameter sets (unit types 7 and 8).
H264_SETUP_UNITS = (7, 8)
H264_SETUP_REMOVAL = 'filter_units=remove_types=' + '|'.join(map(str, H264_SETUP_UNITS))
ORIGINAL_CLIP_TYPES = {'.mp4', '.mov', '.m4v'}


# Read a copied video stream's keyframes through bitstream filters, without decoding anything.
def keyframe_command(path, video_index, filters, muxer):
    chain = 'noise=drop=not(key)' + (f',{filters}' if filters else '')
    return (tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{video_index}', '-c', 'copy',
            '-bsf:v', chain, *muxer)


# One hash for each packet of a copied stream that has anything left after the filters, in stored order.
def packet_framehashes(path, video_index, filters=''):
    text = run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{video_index}', '-c', 'copy',
               *(('-bsf:v', filters) if filters else ()), '-f', 'framehash', '-hash', 'sha256', '-')
    return [line.rsplit(',', 1)[1].strip() for line in text.splitlines() if line and not line.startswith('#')]


# How many packets carry an SEI unit.
def sei_packet_count(path, video_index):
    return len(packet_framehashes(path, video_index, f'filter_units=pass_types={HEVC_SEI_UNIT}'))


# One hash for each keyframe that has anything left after the filters, in stored order.
def keyframe_hashes(path, video_index, filters=''):
    text = run(*keyframe_command(path, video_index, filters, ('-f', 'framehash', '-hash', 'sha256', '-')))
    return [line.rsplit(',', 1)[1].strip() for line in text.splitlines() if line and not line.startswith('#')]


# Count the keyframes, and those that carry each kind of setup data inside the video.
def setup_coverage(path, video_index):
    count = lambda filters: len(keyframe_hashes(path, video_index, filters))
    return {'keyframes': count(''), **{name: count(f'filter_units=pass_types={kind}')
                                       for name, kind in zip(('vps', 'sps', 'pps'), HEVC_SETUP_UNITS)}}


def setup_is_complete(coverage):
    return coverage['keyframes'] == coverage['vps'] == coverage['sps'] == coverage['pps']


# The same for H.264 (sequence and picture parameter sets), which a join across picture shapes needs inside each
# keyframe, so that every clip's own setup data survives the append (D-101).
def h264_setup_coverage(path, video_index):
    count = lambda filters: len(keyframe_hashes(path, video_index, filters))
    return {'keyframes': count(''), **{name: count(f'filter_units=pass_types={kind}')
                                       for name, kind in zip(('sps', 'pps'), H264_SETUP_UNITS)}}


def h264_setup_is_complete(coverage):
    return coverage['keyframes'] == coverage['sps'] == coverage['pps']


# The units listed in H.264 setup data (avcC), as (type, bytes) in the order stored.
def avcc_units(data):
    if len(data) < 7 or data[0] != 1:
        return []
    units, position = [], 5
    try:
        for mask, kind in ((0x1f, 7), (0xff, 8)):
            count = data[position] & mask
            position += 1
            for _ in range(count):
                size = int.from_bytes(data[position:position + 2], 'big')
                if position + 2 + size > len(data):
                    raise ValueError
                units.append((kind, bytes(data[position + 2:position + 2 + size])))
                position += 2 + size
    except (IndexError, ValueError):
        raise ValueError('The video setup data could not be read.') from None
    return units


# The units listed in HEVC setup data (hvcC), as (type, bytes) in the order stored.
def hvcc_units(data):
    if len(data) < 23 or data[0] != 1:
        return []
    units, position = [], 23
    for _ in range(data[22]):
        if position + 3 > len(data):
            raise ValueError('The video setup data could not be read.')
        kind = data[position] & 0x3f
        count = int.from_bytes(data[position + 1:position + 3], 'big')
        position += 3
        for _ in range(count):
            size = int.from_bytes(data[position:position + 2], 'big')
            position += 2
            if position + size > len(data):
                raise ValueError('The video setup data could not be read.')
            units.append((kind, bytes(data[position:position + size])))
            position += size
    return units


# Every SEI unit in the keyframes, counted by content.
def keyframe_sei(path, video_index):
    command = keyframe_command(path, video_index, f'filter_units=pass_types={HEVC_SEI_UNIT}',
                               ('-f', 'rawvideo', '-'))
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise command_failure(command[0], result.returncode, result.stderr.decode(errors='replace'))
    # The filter hands units on between start codes. A unit never ends in a zero byte.
    return Counter(unit.rstrip(b'\0') for unit in re.split(b'\0\0\x01', result.stdout)[1:])


# Confirm that a copy differs from its source only by setup data added to video keyframes.
def verify_inband_setup(before, after, video_index, codec='hevc'):
    # The copy is Matroska, which keeps times to the millisecond.
    tolerance = Fraction(1, 1000)
    old, new = read_clip_packets(before), read_clip_packets(after)
    video = sorted(old).index(video_index) if video_index in old else None
    if video is None or len(old) != len(new):
        raise ValueError('Adding setup data changed the tracks.')
    for source_index, written_index in zip(sorted(old), sorted(new)):
        wanted, written = old[source_index], new[written_index]
        if len(wanted) != len(written):
            raise ValueError(f'Adding setup data changed the number of packets in track {source_index + 1}.')
        for first, second in zip(wanted, written):
            if (abs(first['pts'] - second['pts']) > tolerance
                    or abs(first['duration'] - second['duration']) > tolerance
                    or any(first[key] != second[key] for key in ('key', 'skip', 'padding'))):
                raise ValueError(f'Adding setup data changed packet timing or flags in track {source_index + 1}.')
            if not (source_index == video_index and first['key']) and first['hash'] != second['hash']:
                raise ValueError(f'Adding setup data changed packet content in track {source_index + 1}.')
    written_video = sorted(new)[video]
    if codec == 'h264':
        verify_h264_inband_setup(before, after, video_index, written_video, new)
        return
    stored = hvcc_units(video_extradata(before, video_index))
    sei = Counter(unit for kind, unit in stored if kind == HEVC_SEI_UNIT)
    removed = '|'.join(map(str, (*HEVC_SETUP_UNITS, *((HEVC_SEI_UNIT,) if sei else ()))))
    strip = f'filter_units=remove_types={removed}'
    if keyframe_hashes(before, video_index, strip) != keyframe_hashes(after, written_video, strip):
        raise ValueError('Adding setup data changed a keyframe picture.')
    if sei:
        # The stored SEI messages are inserted with the setup data. Each keyframe's own must remain, and
        # nothing may appear that the setup data does not hold.
        had, has = keyframe_sei(before, video_index), keyframe_sei(after, written_video)
        if had - has or set(has - had) - set(sei):
            raise ValueError('Adding setup data lost or added a keyframe message.')
        progress('Keyframe SEI messages were compared as a count of each message.')
    coverage = setup_coverage(after, written_video)
    if not setup_is_complete(coverage) or coverage['keyframes'] != sum(p['key'] for p in new[written_video]):
        raise ValueError('Some keyframes still lack their setup data.')
    passed = 'filter_units=pass_types=' + '|'.join(map(str, HEVC_SETUP_UNITS))
    allowed = set(keyframe_hashes(before, video_index, passed))
    packet = b''.join(b'\0\0\0\x01' + unit for kind, unit in stored if kind in HEVC_SETUP_UNITS)
    allowed.add(hashlib.sha256(packet).hexdigest())
    if not set(keyframe_hashes(after, written_video, passed)) <= allowed:
        raise ValueError('Setup data that the source does not hold was added to a keyframe.')


# The H.264 end of verify_inband_setup: the pictures are the same once setup units are taken out, every keyframe now has
# its setup data, and the only setup units added are the ones the source's own setup data (or its keyframes) holds.
def verify_h264_inband_setup(before, after, video_index, written_video, new):
    if keyframe_hashes(before, video_index, H264_SETUP_REMOVAL) != keyframe_hashes(after, written_video,
                                                                                   H264_SETUP_REMOVAL):
        raise ValueError('Adding setup data changed a keyframe picture.')
    coverage = h264_setup_coverage(after, written_video)
    if not h264_setup_is_complete(coverage) or coverage['keyframes'] != sum(p['key'] for p in new[written_video]):
        raise ValueError('Some keyframes still lack their setup data.')
    passed = 'filter_units=pass_types=' + '|'.join(map(str, H264_SETUP_UNITS))
    allowed = set(keyframe_hashes(before, video_index, passed))
    packet = b''.join(b'\0\0\0\x01' + unit for kind, unit in avcc_units(video_extradata(before, video_index)))
    allowed.add(hashlib.sha256(packet).hexdigest())
    if not set(keyframe_hashes(after, written_video, passed)) <= allowed:
        raise ValueError('Setup data that the source does not hold was added to a keyframe.')


# Copy a part into MKV with its setup data inside every keyframe, and prove that nothing else changed.
def add_inband_setup(before, folder, video_index):
    movie = probe(before)
    videos = [track['index'] for track in movie['streams'] if track['codec_type'] == 'video']
    codec = next(track['codec_name'] for track in movie['streams'] if track['index'] == video_index)
    folder.mkdir()
    after = folder / f'{before.stem}.mkv'
    # The part's own times are kept. Otherwise FFmpeg moves it so that sound kept before a cut starts at zero.
    run(tool('ffmpeg'), '-nostdin', '-v', 'error', '-n', '-copyts', '-i', str(before), '-map', '0', '-c', 'copy',
        f'-bsf:v:{videos.index(video_index)}', f'{codec}_mp4toannexb', *stale_statistic_options(movie['streams']),
        '-avoid_negative_ts', 'disabled', str(after))
    verify_inband_setup(before, after, video_index, codec)
    return after


# Prepare the parts that MKVToolNix would not append faithfully as they are. An MP4 or MOV clip whose sound
# declares start-up samples is first copied to MKV by FFmpeg, which keeps that mark. HEVC keyframes without
# their own setup data are given it, or MKVToolNix would write one clip's setup data into another's.
def stage_for_append(sources, staged, movies, scratch, release_cuts=False):
    parts, described = list(staged), list(movies)
    for number, (source, part, movie) in enumerate(zip(sources, staged, movies)):
        tracks = movie['streams']
        video = next(track for track in tracks if is_motion_video(track))
        codec = video.get('codec_name')
        # H.264 clips of different picture shapes keep each one's own setup data in the packets for the append, as
        # HEVC always does, or MKVToolNix would write one clip's setup data over another's (D-101).
        if codec == 'h264' and SHAPE_JOIN:
            coverage = h264_setup_coverage(part, video['index'])
            needs_setup = not h264_setup_is_complete(coverage)
            added_setup = needs_setup and not (coverage['sps'] or coverage['pps'])
        else:
            coverage = setup_coverage(part, video['index']) if codec == 'hevc' else None
            needs_setup = bool(coverage) and not setup_is_complete(coverage)
            # Only setup data that no keyframe of the part carried may be taken out again after joining.
            added_setup = needs_setup and not (coverage['vps'] or coverage['sps'] or coverage['pps'])
        original = part == source and part.suffix.lower() in ORIGINAL_CLIP_TYPES
        skips = []
        if original:
            for track in tracks:
                if track['codec_type'] == 'audio' and (skip := declared_skip(track, first_packet(part, track))):
                    skips.append((track['index'], skip))
        texts = [track['index'] for track in tracks if track.get('codec_name') == 'mov_text']
        if not needs_setup and not skips and not (texts and original):
            continue
        require_room(scratch, file_bytes(part), f'preparing section {number + 1} for MKVToolNix')
        job_progress.step(('copy', number), f'Preparing section {number + 1} of {len(sources)} for MKVToolNix', 'write',
                          2 * file_bytes(part), watch=scratch)
        # Asked of the part's own packets, before any setup data is added to them.
        own_sei = bool(added_setup and codec == 'hevc' and sei_packet_count(part, video['index']))
        if original:
            folder = scratch / f'stage-{number}'
            folder.mkdir()
            output = folder / f'{source.stem}.mkv'
            mapping = [option for track in tracks for option in ('-map', f'0:{track["index"]}')]
            filters = ['-bsf:v:0', f'{codec}_mp4toannexb'] if needs_setup else []
            flags = []
            for position, track in enumerate(tracks):
                value = '+'.join(key for key, on in track.get('disposition', {}).items() if on)
                flags.extend((f'-disposition:{position}', value or '0'))
            # Clips with chapters keep them. The check after the append expects each clip's chapters.
            run(tool('ffmpeg'), '-nostdin', '-v', 'error', '-n', '-i', str(part), *mapping, '-c', 'copy',
                *text_conversion_options(tracks), *filters,
                '-map_chapters', '0' if movie.get('chapters') else '-1', *flags,
                *stale_statistic_options(tracks), str(output))
            positions = {track['index']: position for position, track in enumerate(tracks)}
            if needs_setup:
                verify_inband_setup(part, output, video['index'], codec)
                after = read_clip_packets(output)
            else:
                before = read_clip_packets(part)
                after = read_clip_packets(output)
                verify_staged_packets({i: p for i, p in before.items() if i not in texts}, output, positions, after)
                for index in texts:
                    verify_converted_text(source.name, cues_in_section(part, index), output, positions[index])
                if len(after) != len(before):
                    raise ValueError(f'{source.name}: preparing the clip changed its tracks.')
                for index, packets in before.items():
                    if index in texts:
                        continue
                    if [(p['skip'], p['padding']) for p in packets] != [
                            (p['skip'], p['padding']) for p in after[positions[index]]]:
                        raise ValueError(f'{source.name}: preparing the clip changed audio priming or end padding '
                                         f'in track {index + 1}.')
            for index, skip in skips:
                if not (kept := after.get(positions[index])) or kept[0]['skip'] != skip:
                    raise ValueError(f'{source.name}: preparing the clip lost the start-up setting of track '
                                     f'{index + 1}.')
        else:
            output = add_inband_setup(part, scratch / f'setup-{number}', video['index'])
        result = join_probe(output)
        if [join_track_signature(t) for t in result['streams']] != [join_track_signature(t) for t in tracks]:
            raise ValueError(f'{source.name}: preparing the clip changed its track parameters.')
        for old, new in zip(tracks, result['streams']):
            for key in ('slot', 'generated', *AURO_FACTS, 'source_lead', 'source_cut'):
                if key in old:
                    new[key] = old[key]
        result['chapters'] = movie.get('chapters', [])
        result.update({key: movie[key] for key in CARRIED_CLIP_FACTS if key in movie})
        result['setup_added'] = added_setup
        result['own_sei'] = own_sei
        parts[number], described[number] = output, result
        # The copy has just been checked against its part. A cut section is then needed again only by FFmpeg's own
        # append, so it goes where that append cannot be reached. A source is never released.
        if release_cuts:
            join_space.release_staged(part, scratch, sources)
        if needs_setup:
            progress(f'Clip {number + 1}: its keyframes now carry their setup data inside the video, as many '
                     'files already do. Picture data is unchanged and checked.')
        else:
            progress(f'Clip {number + 1}: copied to MKV first, so that the start-up setting of its sound is kept.')
    return parts, described


# The first packet of one track, for the start skip it declares.
def first_packet(path, track):
    text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(track['index']), '-read_intervals', '%+#1',
               '-show_entries', 'packet=pts_time:packet_side_data=skip_samples', '-of', 'compact=p=0', str(path))
    return [{'skip': int(packet_fields(line).get('skip_samples', 0))} for line in text.splitlines()[:1]]


# Say what MKV's single start skip, and its full last frames, mean at the join points.
def report_played_priming(primed, movies, ended=()):
    ended = dict(ended or {})
    if not primed and not ended:
        return
    # At the join before a section, its start-up sound follows the end sound of the section before it. The
    # last section's end sound has no join after it, so it counts on its own.
    samples = Counter()
    for (segment, slot), count in primed.items():
        samples[segment, slot] += count
    for (segment, slot), count in ended.items():
        samples[segment + 1, slot] += count
    longest = max(count * 1000 / int(movies[min(segment, len(movies) - 1)]['streams'][slot]['sample_rate'])
                  for (segment, slot), count in samples.items())
    what = 'decoder start-up and end sound' if ended else 'decoder start-up sound'
    progress(f'MKV keeps sound priming only at the very start. At each later join point about {longest:.0f} ms of '
             f'{what} is played while the previous picture stays on screen. Sound and pictures stay in step.')


# After a re-compressed start MKVToolNix can place a clip's pictures late against its sound. The places are measured
# in the uncorrected file and all corrected in one further append (docs/plans/exact-starts.md 4.3.6).
def correct_join_timing(parts, output, mkvmerge, movies, recorded):
    offsets = exact_sections.measure_join_offsets(sys.modules[__name__], parts, output, movies)
    # Up to two milliseconds is the rounding of Matroska's clock.
    offsets = [offset if abs(offset) > 2 else 0 for offset in offsets]
    if not any(offsets):
        return
    progress('Correcting where the pictures sit against the sound and appending again: '
             + ', '.join(f'clip {number}, {offset} ms' for number, offset in enumerate(offsets, 1) if offset) + '.')
    output.unlink()
    append_join_clips(parts, output, mkvmerge, movies, recorded, [-offset for offset in offsets])


# Stage a copy-only Matroska append before checking the joined output.
def append_join_clips(sources, output, mkvmerge, movies, recorded=None, video_sync=None, passthrough=False):
    """Write the clips one after another. `recorded` is the date the joined file should carry, if any.
    video_sync lists, for MKVToolNix, how many milliseconds later each clip's pictures are to be placed.
    passthrough tells MKVToolNix to copy every packet as it is: its own packet handling takes the delimiter and
    filler units out of H.264 and HEVC packets (#188).
    """
    first_tracks = movies[0]['streams']
    if mkvmerge:
        # Left alone, MKVToolNix dates the file with the time of the join, which reads as a recording date.
        dating = ('--date', recorded) if recorded else ('--no-date',)
        inputs = []
        delays = [opus_delays(mkvmerge, source, movie) for source, movie in zip(sources, movies)]
        for number, source in enumerate(sources):
            moves = Counter()
            if video_sync and video_sync[number]:
                # MKVToolNix numbers a file's tracks in its own way.
                video = next(track['id'] for track in json.loads(run(mkvmerge, '-J', str(source)))['tracks']
                             if track['type'] == 'video')
                moves[video] += video_sync[number]
            if number and delays[number]:
                # A later section's Opus blocks are placed for the codec delay of the first section's track, which
                # the joined file states for every section: the block times move by the difference. A section that
                # keeps pre-roll starts as much later, every track together, as the pre-roll is long, so that its
                # sound from before the cut plays while the earlier picture is held and overlaps nothing (D-094).
                held = round(max(delays[number].values()) / 10 ** 6) if movies[number].get('opus_pre_roll') else 0
                if held:
                    moves.update({track['id']: held for track in json.loads(run(mkvmerge, '-J', str(source)))['tracks']})
                for track, delay in delays[number].items():
                    if track in delays[0]:
                        moves[track] += round((delays[0][track] - delay) / 10 ** 6)
            options = [option for track, shift in sorted(moves.items()) if shift for option in ('--sync', f'{track}:{shift}')]
            if options:
                inputs.extend((*(('+',) if number else ()), *options, str(source)))
            else:
                inputs.append(f'+{source}' if number else str(source))
        command = (mkvmerge, '--gui-mode', '--append-mode', 'file',
                   *(('--engage', 'force_passthrough_packetizer') if passthrough else ()), '-o', str(output), *dating,
                   *inputs)
        warnings = []
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
            for line in process.stdout:
                line = line.strip()
                if match := re.fullmatch(r'#GUI#progress (\d+)%', line):
                    if not job_progress.inner(int(match[1]) / 100):
                        print(f'MEEDYA_PROGRESS={int(match[1]) * 0.006:.3f}', flush=True)
                elif line:
                    progress(line)
                    if line.startswith('#GUI#warning'):
                        warnings.append(line)
            status = process.wait()
        # Cut Opus sections differ in the start skip written in their setup data, which MKVToolNix warns about and
        # handles (D-094). That warning alone, for a join that holds Opus, is not a failure.
        opus_only = (status == 1 and warnings and any(
            track.get('codec_name') == 'opus' for movie in movies for track in movie['streams'])
            and all("codec's private data does not match" in line for line in warnings))
        # Clips of different picture shapes carry different setup data. Each clip's own is inside its packets, so that
        # warning, for a video track and nothing else, is not a failure (D-101).
        if status == 1 and warnings and SHAPE_JOIN and not opus_only:
            video_ids = {track['id'] for source in sources
                         for track in json.loads(run(mkvmerge, '-J', str(source)))['tracks'] if track['type'] == 'video'}
            opus_only = all("codec's private data does not match" in line
                            and int(re.search(r'track number (\d+) from the file', line)[1]) in video_ids
                            for line in warnings if re.search(r'track number (\d+) from the file', line)) and all(
                re.search(r'track number (\d+) from the file', line) for line in warnings)
        if status and not opus_only:
            raise RuntimeError(f'MKVToolNix reported warnings or errors (exit {status}).')
        return

    ffmpeg = tool('ffmpeg')
    stale_tags = stale_statistic_options(first_tracks)
    # An empty value removes a date that a staged copy of a clip may have gained.
    dating = ('-metadata', f'creation_time={recorded or ""}')
    if len(sources) == 1:
        run(ffmpeg, '-v', 'error', '-nostdin', '-n', '-i', str(sources[0]),
            '-map', '0', '-c', 'copy', *stale_tags, *dating, str(output))
        return
    # Normalize container time bases before concatenation. Originals are verified
    # against the final append, including packets that a normalization might drop.
    concat_list = output.parent / 'clips.ffconcat'
    filenames = [f'clip-{index}.mkv' for index in range(len(sources))]
    for index, (source, filename, movie) in enumerate(zip(sources, filenames, movies), 1):
        progress(f'Preparing clip {index} of {len(sources)} with FFmpeg stream copy…')
        mapping = [option for track in movie['streams'] for option in ('-map', f'0:{track["index"]}')]
        run(ffmpeg, '-v', 'error', '-nostdin', '-n', '-i', str(source),
            *mapping, '-c', 'copy', str(output.parent / filename))
        if not job_progress.inner(0.5 * index / len(sources)):
            print(f'MEEDYA_PROGRESS={0.5 * index / len(sources):.3f}', flush=True)
    concat_list.write_text('ffconcat version 1.0\n' + ''.join(f'file {name}\n' for name in filenames),
                           encoding='utf-8')
    dispositions = []
    for index, track in enumerate(first_tracks):
        flags = '+'.join(key for key, value in track.get('disposition', {}).items() if value)
        dispositions.extend((f'-disposition:{index}', flags or '0'))
    run(ffmpeg, '-v', 'error', '-nostdin', '-n', '-f', 'concat', '-safe', '1',
        '-auto_convert', '0', '-i', str(concat_list), '-map', '0', '-c', 'copy',
        *dispositions, *stale_tags, *dating, str(output))
    # FFmpeg's own clip copies only feed the append. The joined file is checked against the parts they came from.
    for filename in filenames:
        join_space.release_staged(output.parent / filename, output.parent, sources)


# The codec delay (nanoseconds) of each Opus track of a clip, by MKVToolNix's number for the track.
def opus_delays(mkvmerge, source, movie):
    if not any(track.get('codec_name') == 'opus' for track in movie['streams']):
        return {}
    return {track['id']: track['properties'].get('codec_delay') or 0
            for track in json.loads(run(mkvmerge, '-J', str(source)))['tracks']
            if track['type'] == 'audio' and track['codec'] == 'Opus'}


# The date a file says it was made, in the form MKVToolNix takes. None when it has none or disagrees with itself.
def recorded_date(movie):
    values = recording_details.moments(user_tags(movie.get('format', {})).get('creation_time', ''))
    if len(values) != 1 or isinstance(when := next(iter(values)), str):
        return None
    return when.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# Find MKVToolNix, which can read and write every Matroska chapter field. FFmpeg cannot.
def matroska_chapter_tools():
    found = [mkv_tool_path(name) for name in ('mkvextract', 'mkvpropedit')]
    return found if all(found) else None


def chapter_clock_seconds(text):
    hours, minutes, rest = (text or '0:0:0').split(':')
    return int(hours) * 3600 + int(minutes) * 60 + Fraction(rest)


# FFmpeg's reader drops a chapter that is stored before one already read, or that starts at the same time as the
# one before it (#185, #127, #197). mkvextract reads them all. Say, in plain words, what FFmpeg would lose from a
# file whose chapters mkvextract gave as `root`, or None when it would lose nothing. `ffmpeg_count` is how many
# chapters FFmpeg lists; it reads the top level of the first chapter set. `plain` is a copy that is made from the
# main chapter set instead (the user agreed to leave the others out), where only equal starts can lose one.
def matroska_chapter_loss(name, root, ffmpeg_count, plain=False):
    if root is None:
        return None
    for parent in root.iter():
        starts = [chapter_clock_seconds(atom.findtext('ChapterTimeStart')) for atom in parent.findall('ChapterAtom')]
        if starts != sorted(starts):
            return f'The chapters in {name} are stored out of order, and a copy would quietly lose some of them.'
    if plain:
        starts = [chapter_clock_seconds(atom.findtext('ChapterTimeStart'))
                  for atom in main_edition(root).findall('ChapterAtom')]
        if len(set(starts)) != len(starts):
            return f'{name} has chapters that start at the same time, and a copy would quietly lose some of them.'
        return None
    editions = root.findall('EditionEntry')
    stored = len(editions[0].findall('ChapterAtom')) if editions else 0
    if stored != ffmpeg_count:
        return (f'{name} stores {stored} chapter(s) but FFmpeg can read only {ffmpeg_count}, so a copy would '
                'quietly lose the others.')
    return None


# The chapters of an MKV as mkvextract gives them, for the checks above. An MKV that has chapters, when MKVToolNix is
# missing or cannot read them, is refused: nothing could say whether FFmpeg would lose any.
def readable_matroska_chapters(source, ffmpeg_count):
    extract = mkv_tool_path('mkvextract')
    try:
        if extract:
            return read_matroska_chapters(source, extract)
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError):
        pass
    if ffmpeg_count:
        raise ValueError(f'{source.name} has chapters, but MKVToolNix is not installed or could not read them, so '
                         'this app cannot tell whether a copy would lose some. Install MKVToolNix, or choose MKV '
                         'output.')
    return None


def read_matroska_chapters(path, extract):
    result = subprocess.run((extract, str(path), 'chapters', '-'), capture_output=True)
    if result.returncode:
        raise command_failure(extract, result.returncode, result.stderr.decode(errors='replace'))
    text = result.stdout.removeprefix(b'\xef\xbb\xbf').strip()
    return safe_xml.fromstring(text) if text else None


# Reduce a chapter document to the fields a copy must keep.
def chapter_details(root):
    def describe(element):
        return (element.tag, (element.text or '').strip(), tuple(map(describe, element)))
    return None if root is None else describe(root)


# List names, languages and identifiers. MKVToolNix adds a standard language code beside each
# language, so that field is compared only when the intended document already carries it.
def chapter_text_values(tree, intended):
    tags = {'ChapterString', 'ChapterLanguage', 'ChapterUID', 'ChapterFlagHidden', 'ChapterFlagEnabled'}
    if next(intended.iter('ChapLanguageIETF'), None) is not None:
        tags.add('ChapLanguageIETF')
    # Compare chapter by chapter. MKVToolNix may write the fields inside a chapter in another order.
    # It also adds "undetermined" as the standard language code to chapters that have none.
    return [sorted((node.tag, (node.text or '').strip()) for node in atom.iter() if node.tag in tags
                   and (node.tag, (node.text or '').strip()) != ('ChapLanguageIETF', 'und'))
            for atom in (list(tree.iter('ChapterAtom')) or [tree])]


def write_matroska_chapters(path, root, tools, scratch):
    extract, edit = tools
    document = Path(scratch) / 'chapters.xml'
    ElementTree.ElementTree(root).write(document, encoding='utf-8', xml_declaration=True)
    run(edit, str(path), '--chapters', str(document))
    written = read_matroska_chapters(path, extract)
    if written is None or chapter_text_values(written, root) != chapter_text_values(root, root):
        raise ValueError('The chapter names, languages or identifiers could not be verified.')


# Name the chapter structures a join cannot carry. Their meaning depends on one file's own timeline.
def unjoinable_chapters(root):
    if root is None:
        return []
    found = []
    if any((node.text or '').strip() == '1' for node in root.iter('EditionFlagOrdered')):
        found.append('ordered chapters')
    if any(next(root.iter(tag), None) is not None for tag in ('ChapterSegmentUID', 'ChapterTrack', 'ChapProcess')):
        found.append('chapters linked to other segments, tracks or commands')
    return found


# Read each MKV clip's own chapter document, refusing structures a join cannot carry and chapters that FFmpeg would
# lose from a clip (stored out of order, or fewer listed than stored; #197). movies are the clips as FFmpeg reads them.
def check_joinable_chapters(sources, movies):
    if not (tools := matroska_chapter_tools()):
        return [None] * len(sources)
    trees = []
    for source, movie in zip(sources, movies):
        tree = read_matroska_chapters(source, tools[0]) if source.suffix.lower() == '.mkv' else None
        if found := unjoinable_chapters(tree):
            raise ValueError(f'{source.name} has {" and ".join(found)}, which Joining cannot keep. '
                             'Nothing was written.')
        if reason := matroska_chapter_loss(source.name, tree, len(movie.get('chapters', []))):
            raise ValueError(reason + ' Nothing was written. Put the chapters in order, with none at the same time '
                             'as another, and join again.')
        trees.append(tree)
    return trees


# Several chapter sets, or chapters inside chapters. FFmpeg cannot carry either.
def has_chapter_structure(root):
    return root is not None and (len(root.findall('EditionEntry')) > 1
                                 or root.find('EditionEntry/ChapterAtom//ChapterAtom') is not None)


def main_edition(root):
    editions = root.findall('EditionEntry')
    return next((e for e in editions if (e.findtext('EditionFlagDefault') or '').strip() == '1'), editions[0])


def chapter_seconds(text):
    return parse_clip_time(text)


# Say what a single plain chapter list, as in MP4 and MOV, cannot hold.
def left_out_of_plain_list(root):
    if root is None:
        return []
    found = []
    if extra := len(root.findall('EditionEntry')) - 1:
        found.append(f'{extra} other chapter set(s)')
    if root.findall('EditionEntry'):
        main = main_edition(root)
        if nested := len(list(main.iter('ChapterAtom'))) - len(main.findall('ChapterAtom')):
            found.append(f'{nested} chapter(s) inside other chapters')
        if (main.findtext('EditionFlagOrdered') or '').strip() == '1':
            found.append('the ordered playback sequence')
    if any(next(root.iter(tag), None) is not None for tag in ('ChapterSegmentUID', 'ChapterTrack', 'ChapProcess')):
        found.append('chapter links to other files, tracks or commands')
    return found


# Keep only the top level of the main chapter set.
def plain_chapter_document(root):
    document = ElementTree.Element('Chapters')
    source = main_edition(root)
    edition = ElementTree.SubElement(document, 'EditionEntry')
    edition.extend(deepcopy(node) for node in source if node.tag != 'ChapterAtom')
    for original in source.findall('ChapterAtom'):
        atom = deepcopy(original)
        for child in atom.findall('ChapterAtom'):
            atom.remove(child)
        edition.append(atom)
    return document


# Describe the main set's top level the way FFprobe describes chapters.
def plain_chapter_list(root, duration):
    atoms = main_edition(root).findall('ChapterAtom')
    chapters = []
    for position, atom in enumerate(atoms):
        start = chapter_seconds(atom.findtext('ChapterTimeStart'))
        end = atom.findtext('ChapterTimeEnd')
        if end:
            end = chapter_seconds(end)
        else:
            end = (chapter_seconds(atoms[position + 1].findtext('ChapterTimeStart'))
                   if position + 1 < len(atoms) else duration)
        title = atom.findtext('ChapterDisplay/ChapterString')
        chapters.append({'id': int(atom.findtext('ChapterUID') or position + 1), 'time_base': '1/1000000000',
                         'start': round(start * 1_000_000_000), 'end': round(end * 1_000_000_000),
                         'start_time': f'{float(start):.6f}', 'end_time': f'{float(end):.6f}',
                         'tags': {'title': title} if title else {}})
    return chapters


# Move one level of chapters, and those inside them, onto the joined timeline.
def shifted_atoms(atoms, offset, length, shift, limit):
    moved = []
    for position, atom in enumerate(atoms):
        start = chapter_seconds(atom.findtext('ChapterTimeStart'))
        end = atom.findtext('ChapterTimeEnd')
        if end:
            end = chapter_seconds(end)
        elif position + 1 < len(atoms):
            end = chapter_seconds(atoms[position + 1].findtext('ChapterTimeStart'))
        else:
            end = limit
        first, last = max(start - offset, Fraction(0)), end - offset
        if length is not None:
            last = min(last, length)
        if last - first <= Fraction(2, 1000):
            continue
        result = deepcopy(atom)
        for child in result.findall('ChapterAtom'):
            result.remove(child)
        for tag, value in (('ChapterTimeStart', first + shift), ('ChapterTimeEnd', last + shift)):
            element = result.find(tag)
            if element is None:
                element = ElementTree.SubElement(result, tag)
            element.text = chapter_clock(max(value, Fraction(0)))
        result.extend(shifted_atoms(atom.findall('ChapterAtom'), offset, length, shift, end))
        moved.append(result)
    return moved


def added_atom(title, start, end):
    atom = ElementTree.Element('ChapterAtom')
    for tag, value in (('ChapterTimeStart', start), ('ChapterTimeEnd', end)):
        ElementTree.SubElement(atom, tag).text = chapter_clock(value)
    display = ElementTree.SubElement(atom, 'ChapterDisplay')
    ElementTree.SubElement(display, 'ChapterString').text = title
    ElementTree.SubElement(display, 'ChapterLanguage').text = 'und'
    return atom


# Combine chapter sets by position. A clip with fewer sets contributes its main set to the rest.
# A window is the (start, length) taken from a trimmed clip, in the original clip's own time.
def joined_edition_document(trees, windows, shifts, bounds):
    # Each clip's main set comes first, so the joined main set plays every clip's own main set.
    ordered = []
    for tree in trees:
        if tree is None or not tree.findall('EditionEntry'):
            ordered.append([])
            continue
        main = main_edition(tree)
        ordered.append([main] + [e for e in tree.findall('EditionEntry') if e is not main])
    count = max(map(len, ordered), default=0)
    document = ElementTree.Element('Chapters')
    used, editions_used = set(), set()

    def unique(element, tag, seen):
        identifier = element.find(tag)
        if identifier is None:
            identifier = ElementTree.SubElement(element, tag)
        value = int(identifier.text or 0)
        while not value or value in seen:
            value = int.from_bytes(os.urandom(7), 'big')
        identifier.text = str(value)
        seen.add(value)

    for number in range(count):
        edition = ElementTree.SubElement(document, 'EditionEntry')
        header = next(editions[number] for editions in ordered if len(editions) > number)
        edition.extend(deepcopy(node) for node in header if node.tag != 'ChapterAtom')
        unique(edition, 'EditionUID', editions_used)
        flag = edition.find('EditionFlagDefault')
        if number == 0 and flag is None:
            flag = ElementTree.SubElement(edition, 'EditionFlagDefault')
            edition.remove(flag)
            edition.insert(0, flag)
        if flag is not None:
            flag.text = '1' if number == 0 else '0'

        parts = []
        for i, editions in enumerate(ordered):
            if not editions:
                parts.append([])
                continue
            chosen = editions[number] if number < len(editions) else editions[0]
            offset, length = windows[i]
            shift = shifts[i]
            parts.append(shifted_atoms(chosen.findall('ChapterAtom'), offset, length, shift,
                                       offset + (length if length is not None else bounds[i][1] - shift)))
        previous = Fraction(0)
        for i, atoms in enumerate(parts):
            if atoms:
                start = chapter_seconds(atoms[0].findtext('ChapterTimeStart'))
                if i == 0 and start >= 1:
                    edition.append(added_atom('Opening', Fraction(0), start))
            else:
                start = max(bounds[i][0] if i else Fraction(0), previous)
                if i + 1 == len(parts):
                    name, end = 'Closing' if i else 'Opening', bounds[i][1]
                else:
                    name = 'Opening' if not i else f'Part {i + 1}'
                    following = parts[i + 1]
                    end = (chapter_seconds(following[0].findtext('ChapterTimeStart'))
                           if following else bounds[i + 1][0])
                atoms = [added_atom(name, start, end)]
            for atom in atoms:
                for inner in atom.iter('ChapterAtom'):
                    unique(inner, 'ChapterUID', used)
                edition.append(atom)
            previous = chapter_seconds(atoms[-1].findtext('ChapterTimeEnd'))
    return document


# Everything a joined chapter document must keep, including which chapter sits inside which.
def chapter_outline(root, intended):
    ietf = next(intended.iter('ChapLanguageIETF'), None) is not None

    def text(element, tag, default=''):
        return (element.findtext(tag) or default).strip()

    def atom(element):
        times = tuple(round(chapter_seconds(text(element, tag, '0')) * 1000)
                      for tag in ('ChapterTimeStart', 'ChapterTimeEnd'))
        names = tuple(sorted(
            (text(d, 'ChapterString'), text(d, 'ChapterLanguage', 'eng'),
             text(d, 'ChapLanguageIETF').replace('und', '') if ietf else '')
            for d in element.findall('ChapterDisplay')))
        return (times, text(element, 'ChapterUID'), text(element, 'ChapterFlagHidden', '0'),
                text(element, 'ChapterFlagEnabled', '1'), names,
                tuple(map(atom, element.findall('ChapterAtom'))))

    return [(text(edition, 'EditionUID'), text(edition, 'EditionFlagDefault', '0'),
             text(edition, 'EditionFlagHidden', '0'),
             tuple(sorted((node.findtext('EditionString') or '').strip()
                          for node in edition.findall('EditionDisplay'))),
             tuple(map(atom, edition.findall('ChapterAtom'))))
            for edition in root.findall('EditionEntry')]


def write_edition_document(path, document, tools, scratch):
    write_matroska_chapters(path, document, tools, scratch)
    if chapter_outline(read_matroska_chapters(path, tools[0]), document) != chapter_outline(document, document):
        raise ValueError('The chapter sets or nested chapters could not be verified.')


def confirm_plain_chapters(lines, extension):
    message = (f'{extension[1:].upper()} holds one plain chapter list. These will be left out:\n\n'
               + '\n'.join(lines) + '\n\nThe main chapter set\'s top level is kept. Continue?')
    return dialog('return button returned of (display dialog (item 1 of argv) '
                  'buttons {"Cancel", "Continue"} default button "Cancel" cancel button "Cancel")',
                  message) == 'Continue'


def confirm_lost_details(names):
    message = 'This output cannot keep these details:\n\n' + '\n'.join(names) + '\n\nContinue without them?'
    return dialog('return button returned of (display dialog (item 1 of argv) '
                  'buttons {"Cancel", "Continue"} default button "Cancel" cancel button "Cancel")',
                  message) == 'Continue'


# Tag targets other than a track. MKVToolNix counts tags aimed at these among the whole-file tags.
OTHER_TARGETS = ('EditionUID', 'ChapterUID', 'AttachmentUID')


# The chapters, editions and attachments a tag is aimed at. Empty for a tag about the file or a track.
def tag_targets(tag):
    targets = tag.find('Targets')
    if targets is None or targets.find('TrackUID') is not None:
        return ()
    return tuple(sorted((node.tag, (node.text or '').strip()) for node in targets if node.tag in OTHER_TARGETS))


def about_whole_file(tag):
    targets = tag.find('Targets')
    return targets is None or not any(targets.find(name) is not None for name in ('TrackUID', *OTHER_TARGETS))


# The whole-file tags of a Matroska tag document that carry a TITLE, each with only those entries.
def global_title_tags(root):
    found = []
    for tag in root.findall('Tag') if root is not None else ():
        if not about_whole_file(tag):
            continue
        titles = [entry for entry in tag.findall('Simple') if entry.findtext('Name', '').upper() == 'TITLE']
        if titles:
            found.append((tag, titles))
    return found


# The name and value of one tag entry, with any entries nested inside it. The language code that
# MKVToolNix adds to every entry is left out.
def tag_entry(entry):
    return (entry.findtext('Name', '').upper(), entry.findtext('String'), (entry.findtext('Binary') or '').strip(),
            tuple(map(tag_entry, entry.findall('Simple'))))


def targeted_entries(root):
    return Counter((tag_targets(tag), tag_entry(entry))
                   for tag in (root.findall('Tag') if root is not None else ()) if tag_targets(tag)
                   for entry in tag.findall('Simple'))


def read_matroska_tags(path, extract, target):
    target.unlink(missing_ok=True)
    run(extract, str(path), 'tags', str(target))
    if not target.is_file() or not target.stat().st_size:
        return None
    return safe_xml.parse(target).getroot()


def chapter_clock(value):
    nanoseconds = round(value * 1_000_000_000)
    seconds, rest = divmod(nanoseconds, 1_000_000_000)
    return f'{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}.{rest:09}'


# Rebuild joined chapters from each source's own entries, so languages, identifiers and flags survive.
def joined_chapter_document(expected, written, sources, source_ids, movies, extract):
    atoms = []
    for i, (source, movie) in enumerate(zip(sources, movies)):
        if not movie.get('chapters'):
            continue
        root = read_matroska_chapters(source, extract) if source.suffix.lower() == '.mkv' else None
        known = {} if root is None else {int(a.findtext('ChapterUID') or 0): a for a in root.iter('ChapterAtom')}
        for chapter, uid in zip(movie['chapters'], source_ids[i]):
            atoms.append((id(chapter), known.get(uid & (2 ** 64 - 1))))
    found = dict(atoms)
    document = ElementTree.Element('Chapters')
    edition = ElementTree.SubElement(document, 'EditionEntry')
    # Keep the first source edition's own identifier and flags.
    for source in sources:
        if source.suffix.lower() == '.mkv':
            root = read_matroska_chapters(source, extract)
            first = None if root is None else root.find('EditionEntry')
            if first is not None:
                edition.extend(deepcopy(node) for node in first if node.tag != 'ChapterAtom')
                break
    used = set()
    for (chapter, _), output in zip(expected, written):
        original = found.get(id(chapter))
        if original is None:
            atom = ElementTree.SubElement(edition, 'ChapterAtom')
            display = ElementTree.SubElement(atom, 'ChapterDisplay')
            ElementTree.SubElement(display, 'ChapterString').text = user_tags(chapter).get('title', '')
            ElementTree.SubElement(display, 'ChapterLanguage').text = 'und'
        else:
            atom = deepcopy(original)
            edition.append(atom)
        for tag, key in (('ChapterTimeStart', 'start_time'), ('ChapterTimeEnd', 'end_time')):
            element = atom.find(tag)
            if element is None:
                element = ElementTree.SubElement(atom, tag)
            element.text = chapter_clock(Fraction(output[key]))
        identifier = atom.find('ChapterUID')
        if identifier is None:
            identifier = ElementTree.SubElement(atom, 'ChapterUID')
        value = int(identifier.text or 0)
        # Two clips may carry the same identifier. Give repeats a new one.
        while not value or value in used:
            value = int.from_bytes(os.urandom(7), 'big')
        identifier.text = str(value)
        used.add(value)
    return document


# Restore chapter identities and offsets for the joined clip timeline.
def restore_join_chapters(output, expected, keep_times=False):
    metadata = output.parent / 'joined-chapters.ffmeta'
    write_chapter_metadata(metadata, expected)
    revised = output.parent / 'with-chapters.mkv'
    run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', *(('-copyts',) if keep_times else ()), '-i', str(output),
        '-f', 'ffmetadata', '-i', str(metadata), '-map', '0', '-map_chapters', '1',
        '-c', 'copy', *(('-avoid_negative_ts', 'disabled') if keep_times else ()), str(revised))
    revised.replace(output)


# Write chapters in FFmpeg's metadata form, each moved by its own offset.
def write_chapter_metadata(path, expected):
    def escape(value):
        return re.sub(r'([\\=;#\n])', r'\\\1', value)

    lines = [';FFMETADATA1']
    for chapter, shift in expected:
        start, end = (round((Fraction(chapter[key]) + shift) * 1_000_000)
                      for key in ('start_time', 'end_time'))
        lines.extend(('[CHAPTER]', 'TIMEBASE=1/1000000', f'START={start}', f'END={end}'))
        lines.extend(f'{escape(key)}={escape(value)}' for key, value in user_tags(chapter).items())
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


# List every chapter the joined file should have. If any clip has chapters, a clip without
# them gets one named by its position, and a late first chapter gets an Opening before it.
def join_chapter_plan(movies, shifts, bounds):
    if not any(movie.get('chapters') for movie in movies):
        return []
    plan = []
    for i, movie in enumerate(movies):
        chapters = movie.get('chapters', [])
        if chapters:
            if i == 0 and (start := Fraction(chapters[0]['start_time']) + shifts[0]) >= 1:
                plan.append((added_chapter('Opening', Fraction(0), start), Fraction(0)))
            for chapter in chapters:
                # Sound kept from before the first picture can put a section's timeline before the file's
                # start. No chapter can start there, so it starts where the file does.
                if Fraction(chapter['start_time']) + shifts[i] < 0:
                    chapter = dict(chapter, start_time=str(-shifts[i]))
                plan.append((chapter, shifts[i]))
            continue
        start = bounds[i][0] if i else Fraction(0)
        if plan:
            # Audio lead-in can begin just before the previous chapter ends.
            previous, shift = plan[-1]
            start = max(start, Fraction(previous['end_time']) + shift)
        if i + 1 == len(movies):
            name, end = 'Closing' if i else 'Opening', bounds[i][1]
        else:
            name = 'Opening' if not i else f'Part {i + 1}'
            following = movies[i + 1].get('chapters')
            end = Fraction(following[0]['start_time']) + shifts[i + 1] if following else bounds[i + 1][0]
        plan.append((added_chapter(name, start, end), Fraction(0)))
    return plan


def added_chapter(title, start, end):
    return {'start_time': str(start), 'end_time': str(end), 'tags': {'title': title}, 'added': True}


# Verify tracks, packets and chapters before publishing the join.
def verify_join_output(sources, output, movies, baseline, scratch, restore_chapters=0, check_chapters=True,
                       primed=None, facts=None, ended=None, lined_up=()):
    movie = join_probe(output)
    if [join_track_signature(track) for track in movie['streams']] != baseline:
        raise ValueError('The joined MKV has different track parameters or roles.')
    progress('Checking every packet, clip order and within-clip sync…')
    shifts, bounds = verify_join_packets(sources, output, movies, scratch, primed, facts, ended, lined_up)
    if not check_chapters:
        return shifts, bounds
    expected = join_chapter_plan(movies, shifts, bounds)
    written = movie.get('chapters', [])
    matches = len(written) == len(expected) and not any(
        user_tags(old) != user_tags(new)
        or any(abs(Fraction(new[key]) - Fraction(old[key]) - shift) > Fraction(2, 1000)
               for key in ('start_time', 'end_time'))
        for (old, shift), new in zip(expected, written))
    if restore_chapters and expected and (restore_chapters == 2 or not matches):
        progress('Copying chapter names and shifting chapter times to the joined timeline…')
        restore_join_chapters(output, expected)
        # The rewrite can move the start of the timeline, so measure the new file again.
        return verify_join_output(sources, output, movies, baseline, scratch, restore_chapters - 1, primed=primed,
                                  facts=facts, ended=ended, lined_up=lined_up)
    if not matches:
        raise ChapterMismatch('Joining changed or lost source chapter metadata or chapter times.')
    return expected


# The joined file's chapters are not the clips' chapters (a kind of ValueError that a join does not retry with FFmpeg).
class ChapterMismatch(ValueError):
    pass


# MKVToolNix changed the packets of a track (segment is the clip, slot the track, both counted from 0).
class PacketsChanged(ValueError):
    def __init__(self, message, segment, slot):
        super().__init__(message)
        self.segment, self.slot = segment, slot


# The units a video packet may carry that are not picture data: access unit delimiters (type 9 in H.264, 35 in HEVC)
# and filler data (12 and 38). The bytes of just those units, over the first packets of a track, say whether a file has
# any (#188). FFmpeg's filter_units reads packets in the container's own form, so no conversion adds its own.
UNIT_KINDS = {'h264': {'delimiters': 9, 'filler': 12}, 'hevc': {'delimiters': 35, 'filler': 38}}


def non_picture_unit_bytes(path, index, codec, kind, packets=60):
    number = UNIT_KINDS[codec][kind]
    return len(run_bytes(tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                         '-frames:v', str(packets), '-bsf:v', f'filter_units=pass_types={number}', '-f', 'data',
                         'pipe:1'))


# MKVToolNix's passthrough handling does not carry a sound track's codec delay (the start-up samples an AAC or Opus
# track declares), so it is written back from the first clip after the join. The join is then checked as any other,
# and any difference still sends it to FFmpeg (#188).
def restore_codec_delays(first, output, mkvmerge):
    editor = mkv_tool_path('mkvpropedit')
    if not editor:
        raise RuntimeError('MKVToolNix\'s property editor is not installed.')
    delays = [track['properties'].get('codec_delay') for track in json.loads(run(mkvmerge, '-J', str(first)))['tracks']
              if track['type'] == 'audio']
    for number, delay in enumerate(delays, 1):
        if delay:
            run(editor, str(output), '--edit', f'track:a{number}', '--set', f'codec-delay={delay}')


# What MKVToolNix took out of the video's packets, in words, or '' when it cannot be told.
def mkvtoolnix_removed(part, part_stream, output, output_index):
    codec = part_stream.get('codec_name')
    if codec not in UNIT_KINDS:
        return ''
    try:
        for kind in ('delimiters', 'filler'):
            if (non_picture_unit_bytes(part, part_stream['index'], codec, kind)
                    and not non_picture_unit_bytes(output, output_index, codec, kind)):
                return kind
    except (OSError, subprocess.CalledProcessError, RuntimeError, ValueError):
        pass
    return ''


# A one-based picture number in display order.
class FrameNumber(int):
    pass


def parse_frame_number(value):
    text = str(value or '').strip()
    if not text:
        return None
    if not re.fullmatch(r'\d+', text) or not int(text):
        raise ValueError(f'Could not read the frame number "{text}". Frames are counted from 1.')
    return FrameNumber(text)


# Turn frame numbers into times from the clip's own picture timestamps.
def frame_range_times(video, start, end):
    shown = sorted(video, key=lambda packet: packet['pts'])
    for value in (start, end):
        if isinstance(value, FrameNumber) and value > len(shown):
            raise ValueError(f'Frame {int(value)} is past the end of the clip, which has {len(shown)} frames.')
    origin = shown[0]['pts']
    if isinstance(start, FrameNumber):
        start = shown[start - 1]['pts'] - origin or None
    if isinstance(end, FrameNumber):
        last = shown[end - 1]
        end = None if end == len(shown) else last['pts'] + last['duration'] - origin
    return start, end


# Read the optional start and end for each clip, as times or frame numbers.
def join_job_trims(job, count):
    values = job.get('trims') or [{}] * count
    if len(values) != count:
        raise ValueError('The start and end times do not match the clip list.')
    trims = []
    for value in values:
        parse = parse_frame_number if value.get('unit') == 'frames' else parse_clip_time
        start, end = parse(value.get('start')), parse(value.get('end'))
        if isinstance(start, FrameNumber) and start == 1:
            start = None
        if isinstance(start, FrameNumber) and end is not None and end < start:
            raise ValueError('The end frame must not be before the start frame.')
        if end == 0:
            raise ValueError('The end time must be after the start of the clip. Leave End blank to use the whole clip.')
        trims.append((start or None, end))
    return trims


# Mark one clip's Auro-3D tracks: those named in the job, and those recognised by name. The mark then stays with
# the track through cutting, pairing and conversion, even where pairing gives the track another title. chosen is a
# list of track numbers, counted as FFmpeg counts them, from 0. A yes or no, the older form of the message, still
# protects what it protected then: with yes, every audio track of two or more channels.
def mark_auro_tracks(source, movie, chosen):
    audio = {track['index']: track for track in movie['streams'] if track['codec_type'] == 'audio'}
    if chosen is True:
        chosen = [index for index, track in audio.items() if (track.get('channels') or 0) >= 2]
    elif chosen is False:
        chosen = []
    if not isinstance(chosen, list) or any(type(index) is not int or index not in audio for index in chosen):
        raise ValueError(f'{source.name}: the Auro-3D choice names a track that is not one of its audio tracks. '
                         'Choose the tracks again.')
    for index, track in audio.items():
        # Pairing and staging renumber tracks, so messages use the number the track has in its own file.
        track['auro_number'] = index + 1
        if index in chosen or is_auro_audio(track):
            track['auro'] = True
    for index in sorted(set(chosen)):
        progress(f'{source.name}: treating track {index + 1} as Auro-3D, as you chose.')


# Examine each clip's tracks for Auro-3D and mark those that have it. Returns the lines to show.
def detect_join_auro(sources, movies):
    return [line for number, (source, movie) in enumerate(zip(sources, movies), 1)
            for line in detect_auro(f'Clip {number} ({source.name})', source, movie,
                                    [t for t in movie['streams'] if t.get('codec_type') == 'audio'])]


# What the app showed when the join was asked for: for each clip, the tracks detected as Auro-3D, the tracks shown
# as not checked, and whether the file could not be examined at all. These stay protected even if looking again here
# gives another result. A number that is not an audio track is ignored.
def mark_found_auro(job, movies):
    def per_clip(name):
        value = job.get(name)
        return value if isinstance(value, list) and len(value) == len(movies) else [None] * len(movies)

    for movie, detected, unchecked, unexamined in zip(movies, per_clip('auroDetected'), per_clip('auroUnchecked'),
                                                      per_clip('auroUnexamined')):
        for track in movie['streams']:
            if track.get('codec_type') != 'audio':
                continue
            if isinstance(detected, list) and track['index'] in detected:
                track['auro'] = True
            elif may_carry_auro(track) and (
                    unexamined is True or isinstance(unchecked, list) and track['index'] in unchecked):
                mark_unchecked_auro(track)


# The tracks of each clip that carry this mark.
def auro_marked(movies, mark):
    return [[track['index'] for track in movie['streams']
             if track.get('codec_type') == 'audio' and track.get('auro') == mark] for movie in movies]


# The job holds one list of track numbers for each clip.
def mark_auro_clips(job, sources, movies):
    chosen = job.get('auro')
    if chosen is None:
        chosen = [[] for _ in movies]
    if not isinstance(chosen, list) or len(chosen) != len(movies):
        raise ValueError('The Auro-3D choices do not match the clip list.')
    for source, movie, value in zip(sources, movies, chosen):
        mark_auro_tracks(source, movie, value)


# Read each track's regional language code, such as en-GB. FFmpeg drops it when it rewrites a clip.
def regional_languages(path, mkvmerge):
    result = subprocess.run((mkvmerge, '-J', str(path)), text=True, capture_output=True)
    if result.returncode > 1:
        raise command_failure(mkvmerge, result.returncode, result.stdout)
    return {track['id']: code for track in json.loads(result.stdout).get('tracks', [])
            if (code := track.get('properties', {}).get('language_ietf')) and '-' in code}


# Put regional language codes back on the joined file. Each output track takes its template's code.
def restore_regional_languages(output, sources, templates, baseline, tools):
    mkvmerge = mkv_tool_path('mkvmerge')
    if not mkvmerge:
        return
    known = {i: regional_languages(sources[i], mkvmerge) for i in {i for i, _ in templates}
             if sources[i].suffix.lower() == '.mkv'}
    current = regional_languages(output, mkvmerge)
    wanted = {position: code for position, (i, index) in enumerate(templates)
              if (code := known.get(i, {}).get(index)) and current.get(position) != code}
    if not wanted:
        return
    progress('Keeping regional language codes such as en-GB…')
    run(tools[1], str(output), *(option for position, code in wanted.items() for option in
                                 ('--edit', f'track:{position + 1}', '--set', f'language-ietf={code}')))
    written = regional_languages(output, mkvmerge)
    if any(written.get(position) != code for position, code in wanted.items()) or [
            join_track_signature(t) for t in join_probe(output)['streams']] != baseline:
        raise ValueError('The regional language codes could not be restored safely.')


def refuse_join_clip(position, source, tracks, loss):
    advice = 'Join the original clips instead.'
    # A file whose video plays at another speed, or any fragmented one, cannot be remuxed either.
    if not any(track['unknown'] or track['speed_change'] and track['kind'] == 'video' for track in tracks):
        advice += ' To keep this file as it is in another container, remux it to MP4 or MOV.'
    raise ValueError(f'Clip {position} ({source.name}) {hidden_summary(tracks)} {hidden_cause(tracks)}. Joining '
                     f'cannot use such a file yet: {loss}. {advice}')


# Probe the inputs and refuse anything that cannot be part of a join.
def read_join_inputs(sources):
    movies = [join_probe(source) for source in sources]
    for position, (source, movie) in enumerate(zip(sources, movies), 1):
        progress(f'{position}. {source.name}')
        tracks = movie['streams']
        library.refuse_apac(movie)
        pictures = picture_edits(source)
        if hiding := [track for track in pictures or () if mp4_edits.hides(track)]:
            refuse_join_clip(position, source, hiding, 'what players skip would come back')
        if uneven := [track for track in uneven_edits(source) if track['kind'] != 'other']:
            refuse_join_clip(position, source, uneven, 'it would not keep that, so the joined file would not play as '
                             'this clip does')
        if layered := [track for track in tracks if has_second_view(track)]:
            raise ValueError(
                f'Clip {position} ({source.name}) is spatial video with two views (one for each eye). Joining cannot '
                'carry the second view yet, so the joined file would show one eye only and nothing was joined. To '
                'keep this clip as it is in another container, remux it to MP4 or MOV.')
        if any(track['codec_type'] == 'attachment' or track.get('disposition', {}).get('attached_pic')
               for track in tracks):
            raise ValueError(f'{source.name} has attached files. Clips with attached files such as fonts '
                             'cannot be joined yet; remove the attachments or use one clip.')
        if not any(is_motion_video(track) for track in tracks) or any(
                track['codec_type'] not in {'video', 'audio', 'subtitle'}
                or track.get('disposition', {}).get('attached_pic') for track in tracks):
            raise ValueError(f'{source.name} needs a video track and can only contain video, audio and subtitle tracks.')
    refuse_mixed_dolby_vision(sources, movies)
    refuse_mixed_placement(sources, movies)
    return movies


# Whether a video track holds more than one view of the picture (Apple spatial video, MV-HEVC). FFmpeg copies only
# the first view, so a join made through it would silently lose the other eye (P21, #74 point 3, #60). The sample
# entry names that Dolby Vision uses (dvh1, dva1) are not a second view.
def has_second_view(track):
    if track.get('codec_type') != 'video':
        return False
    views = [view for view in str(track.get('view_ids_available', '')).split(',') if view]
    return (len(views) > 1 or track.get('codec_tag_string') in {'mvc1', 'mvc2'}
            or 'multiview' in (track.get('profile') or '').casefold()
            or bool(track.get('disposition', {}).get('multilayer')))


# What a clip's picture says about Dolby Vision: None for a plain clip, else its profile, level and compatibility ID.
def dolby_vision_kind(movie):
    video = next((track for track in movie['streams'] if is_motion_video(track)), None)
    item = dovi_side_data(video) if video else None
    if item is None:
        return None
    return (item.get('dv_profile'), item.get('dv_level'), item.get('dv_bl_signal_compatibility_id'))


# Clips that differ in Dolby Vision cannot share one file: the joined file declares one Dolby Vision setting, and a
# television or player that trusts it would meet pictures that do not match it (#172). When unsure, change nothing.
def refuse_mixed_dolby_vision(sources, movies):
    kinds = [dolby_vision_kind(movie) for movie in movies]
    if all(kind == kinds[0] for kind in kinds):
        return

    def words(kind):
        if kind is None:
            return 'has no Dolby Vision'
        profile, level, compatibility = kind
        return f'is Dolby Vision profile {profile}, level {level}, compatibility ID {compatibility}'

    first = next(position for position, kind in enumerate(kinds) if kind != kinds[0])
    raise ValueError(
        f'Clip 1 ({sources[0].name}) {words(kinds[0])}, but clip {first + 1} ({sources[first].name}) '
        f'{words(kinds[first])}. A joined file can declare only one Dolby Vision setting, and a television that '
        'trusts it could show the other clip wrongly, so nothing was joined. Join clips that match, or remove '
        'Dolby Vision from the others first.')


# Clips turned the same way but placed differently in their frame cannot share one file: a track holds one placement
# and D-043 rules out joining under only one of two settings (#74 point 1). When unsure, change nothing.
def refuse_mixed_placement(sources, movies):
    places = []
    for movie in movies:
        video = next((track for track in movie['streams'] if is_motion_video(track)), None)
        places.append(video_placement(video) if video else (0, 0))
    if all(place == places[0] for place in places):
        return
    first = next(position for position, place in enumerate(places) if place != places[0])
    raise ValueError(
        f'Clip 1 ({sources[0].name}) places its picture {places[0][0]:g} across and {places[0][1]:g} down in the '
        f'frame, but clip {first + 1} ({sources[first].name}) places it {places[first][0]:g} across and '
        f'{places[first][1]:g} down. A joined file holds one placement, so nothing was joined. Join clips that '
        'match, or remove the placement from the others first.')


def check_video_counts(sources, movies):
    counts = [sum(t['codec_type'] == 'video' for t in movie['streams']) for movie in movies]
    for source, count in zip(sources, counts):
        if count != counts[0]:
            raise ValueError(f'{source.name} has {count} video track(s). The first clip has {counts[0]}.')


# Say what an MP4 or MOV output would leave out of any clip's chapters.
def join_chapter_notices(job, sources, trees):
    extension = Path(job.get('destination') or '').suffix.lower()
    if extension not in QUICKTIME_EXTENSIONS:
        return []
    return [f'{source.name}: {extension[1:].upper()} leaves out {", ".join(lines)}.'
            for source, tree in zip(sources, trees) if (lines := left_out_of_plain_list(tree))]


# Everything a join to this output would not keep, as items to show and approve (D-113): the recording details, what
# the first clip is predicted to lose in this format (which was the fault of #218), the chapters MP4 and MOV leave out
# and the sound that runs longer. Each item's id is what the job's approval is matched on.
def join_loss_items(job, sources, movies, trees):
    extension = Path(job.get('destination') or '').suffix.lower() or '.mkv'
    container = extension[1:].upper()
    items = []
    pairs = []
    join_detail_losses(job, sources, pairs=pairs)
    for name, detail in pairs:
        items.append(loss_items.make_item(detail, movies[0] if movies else None, container, name))
    try:
        predicted = predicted_inventory_loss(sources[0], {container: None}, for_join=True).get(container, [])
    except (OSError, KeyError, IndexError, ValueError, RuntimeError, subprocess.CalledProcessError):
        LOG.warning('Losses could not be predicted for the join.', exc_info=True)
        predicted = []
    items += [loss_items.make_item(phrase, movies[0] if movies else None, container, sources[0].name)
              for phrase in predicted]
    if extension in QUICKTIME_EXTENSIONS:
        for source, tree in zip(sources, trees):
            if lines := left_out_of_plain_list(tree):
                items.append(loss_items.make_item(f'chapters of {source.name}', None, container, source.name,
                                                  value=', '.join(lines)))
        for source, _ in join_longer_sound_pairs(sources, movies, extension):
            items.append(loss_items.make_item(f'a later sound track runs longer than the first in {source.name}', None,
                                              container, source.name))
    seen, unique = set(), []
    for item in items:
        if (item['id'], item['file']) not in seen:
            seen.add((item['id'], item['file']))
            unique.append(item)
    return loss_items.sort_items(unique)


# The other join formats that would keep every detail of these clips, so the dialog only ever says "X keeps all of
# them" where that is true. Two phone clips with a place, make and model keep them in MOV, lose three in MP4 and
# ten in MKV, so MKV is not always the answer (review of P1-C).
JOIN_FORMAT_CHOICES = ('mkv', 'mp4', 'mov')


def join_formats_keeping_all(job, sources, movies, trees):
    current = Path(job.get('destination') or '').suffix.lower()
    keeps = []
    for extension in JOIN_FORMAT_CHOICES:
        if f'.{extension}' == current:
            continue
        try:
            other = dict(job, destination=str(Path(job.get('destination') or 'joined').with_suffix(f'.{extension}')))
            # A format that would refuse these clips outright keeps nothing, however short its list of losses (R9).
            refuse_sound_mp4_cannot_hold(sources, movies, f'.{extension}', other)
            # While the shape flag is on, the signatures leave the shape out, so the clips' own difference cannot be
            # seen again here: the flag itself says the clips differ only in shape.
            if SHAPE_JOIN or shape_only_differences(movies):
                refuse_shape_join_for(f'.{extension}')
            if f'.{extension}' in QUICKTIME_EXTENSIONS:
                for movie in movies:
                    check_mux_compatibility(movie, f'.{extension}')
            if not join_loss_items(other, sources, movies, trees):
                keeps.append(extension.upper())
        except (ValueError, RuntimeError) as refusal:
            LOG.info('%s would refuse these clips, so it is not offered: %s', extension, refusal)
        except Exception:
            LOG.warning('Could not check whether %s keeps every detail.', extension, exc_info=True)
    return keeps


# What a joined file would not keep from its clips' recording details.
def join_detail_losses(job, sources, across_shapes=False, pairs=None):
    """Return the notices to show, and the names of everything they ask the user to give up. A join across a change
    of picture shape writes a new file from transport streams, which receives none of a clip's details (#183 S2)."""
    extension = Path(job.get('destination') or '').suffix.lower()
    if not extension:
        return [], set()
    notices, names, listed = [], set(), set()
    for position, source in enumerate(sources):
        if not recording_details.checked(source) or source in listed:
            continue
        listed.add(source)
        try:
            if across_shapes or extension not in recording_details.EXACT_OUTPUTS:
                # Joining writes a new file of this type, which receives none of a clip's details.
                if lost := recording_details.all_names(source):
                    notices.append(f'{source.name}: the joined {extension[1:].upper()} will not keep '
                                   f'{", ".join(lost)}.')
                    names.update(lost)
                    pairs is None or pairs.extend((source.name, name) for name in lost)
                continue
            mine = recording_details.all_names(source)
            if position == 0:
                continue
            first = (recording_details.inventory(sources[0])
                     if recording_details.applies(sources[0]) else {})
            held = {(key, value) for (_, key), value in first.items()}
            own = recording_details.inventory(source) if recording_details.applies(source) else {}
            different = (sorted({recording_details.detail_name(key) for (place, key), value in own.items()
                                 if place != 'timed' and key != recording_details.CREATED
                                 and (key, value) not in held})
                         if own else mine)
            if different:
                notices.append(f'{source.name}: the joined file keeps the first clip\'s details, not this clip\'s '
                               f'{", ".join(different)}.')
                names.update(different)
                pairs is None or pairs.extend((source.name, name) for name in different)
        except (OSError, KeyError, IndexError, struct.error, ValueError, subprocess.CalledProcessError):
            LOG.warning('Recording details could not be read.', exc_info=True)
            notices.append(f'{source.name}: its recording details could not be read and may not be kept.')
            names.add(UNREADABLE_DETAILS)
            pairs is None or pairs.append((source.name, UNREADABLE_DETAILS))
    for source in dict.fromkeys(sources):
        if has_mov_text(source):
            notices.append(f'{source.name}: its MP4 text subtitles are joined as plain text. Bold, italic and underline '
                           'are kept; fonts, sizes, colours, positions, highlights and links are not.')
            names.add(TEXT_STYLING)
            pairs is None or pairs.append((source.name, TEXT_STYLING))
    return notices, names


TEXT_STYLING = 'the styling of MP4 text subtitles'


# Details that say when or where the recording began. The joined file keeps the first clip's, so a first clip that
# starts later than its own start leaves them describing a moment before the section (P19, #72). Nothing is dropped
# or changed, because the date or place that is kept is still true of the recording; the log says so.
MOMENT_DETAILS = (recording_details.CREATED, 'com.apple.quicktime.creationdate', 'com.apple.quicktime.location.ISO6709',
                  '©xyz')


def trimmed_detail_note(source, start):
    if not start or not recording_details.applies(source):
        return None
    try:
        found = sorted({recording_details.detail_name(key) for (place, key) in recording_details.inventory(source)
                        if place == 'movie' and key in MOMENT_DETAILS})
    except (OSError, KeyError, IndexError, struct.error, ValueError, subprocess.CalledProcessError):
        return None
    return (f'{source.name}: the joined file keeps its {", ".join(found)} as the file states them. They tell when or '
            'where the whole clip began, not the chosen start.') if found else None


# Whether a clip has MP4 text subtitles (mov_text), which a join carries as plain text (P16, D-079).
def has_mov_text(source):
    try:
        found = run(tool('ffprobe'), '-v', 'error', '-select_streams', 's', '-show_entries', 'stream=codec_name',
                    '-of', 'csv=p=0', str(source))
    except (OSError, RuntimeError) as error:
        # A failed read is never taken as "no text subtitles": the join would then drop their styling unsaid (#195).
        LOG.warning('Subtitle tracks could not be listed for %s', source, exc_info=True)
        raise ValueError(f'The subtitle tracks of {source.name} could not be read, so it cannot be checked for text '
                         'subtitles that a join would change. Nothing was joined.') from error
    return 'mov_text' in found.split()


# Roughly how large one clip's chosen section is, from its average bit rate. widening is how many seconds its start
# moves back to a keyframe.
def section_bytes(source, movie, trim, widening=0):
    size = source.stat().st_size
    length = Fraction(movie['format'].get('duration') or 0)
    if trim == (None, None) or length <= 0:
        return size
    rate = picture_rate(movie)
    start, end = (Fraction(int(v)) / rate if isinstance(v, FrameNumber) else v for v in trim)
    kept = (length if end is None else min(end, length)) - (start or 0)
    # The real size of the stretch, from the packets in it (a busy stretch is larger than the clip's average), with the
    # margin kept. Only where the packets cannot be read is the clip's average bit rate used (D-142).
    begin = max(Fraction(0), (start or 0) - SECTION_LEAD - widening)
    last = min(length, (length if end is None else end) + SECTION_TAIL)
    video = next((t['index'] for t in movie['streams'] if is_motion_video(t)), 0)
    real = window_bytes(str(source), float(begin), float(last), size, getattr(source.stat(), 'st_mtime_ns', 0), video,
                        float(start or 0))
    if real:
        return min(size, int(real * join_space.TRIMMED_MARGIN * join_space.CONTAINER_OVERHEAD))
    return join_space.trimmed_size(size, length, kept, widening)


# Seconds before a start where its keyframe is looked for, and after an end where the cut may run on.
SECTION_LEAD, SECTION_TAIL = 15, 2


@lru_cache(maxsize=256)
def window_bytes(path, begin, end, size, modified, video, start):
    """The bytes of every packet of every track from the video keyframe at or before `start` to `end` seconds, read from
    the packets' own sizes without decoding anything; None where they cannot be read. size and modified make a changed
    file a new question."""
    try:
        text = run(tool('ffprobe'), '-v', 'error', '-read_intervals', f'{begin:.3f}%{end:.3f}', '-show_entries',
                   'packet=stream_index,size,pts_time,flags', '-of', 'compact=p=0', path)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        LOG.warning('The sizes of a section could not be read.', exc_info=True)
        return None
    packets = []
    for line in text.splitlines():
        fields = packet_fields(line)
        try:
            when = fields.get('pts_time')
            if when not in (None, 'N/A') and begin - 1 <= float(when) <= end + 1:
                packets.append((float(when), int(fields.get('size', 0)), int(fields.get('stream_index', -1)),
                                'K' in fields.get('flags', '')))
        except ValueError:
            continue
    keys = [when for when, _, stream, key in packets if stream == video and key and when <= start + 0.001]
    first = max(keys) if keys else begin
    return sum(size for when, size, _, _ in packets if when >= first - 0.001) or None


def picture_rate(movie):
    return next((Fraction(t['avg_frame_rate']) for t in movie['streams']
                 if is_motion_video(t) and t.get('avg_frame_rate') not in (None, '0/0')), Fraction(25))


# Whether some keyframe in a clip's first ten seconds carries no setup data of its own, so that the clip, or a section
# cut from it, is copied once more before MKVToolNix appends it. Read without decoding; where it cannot be told, the
# copy is assumed.
def keyframes_lack_setup(source, video):
    unit = HEVC_SETUP_UNITS[1] if video.get('codec_name') == 'hevc' else H264_SETUP_UNITS[0]

    def count(filters):
        text = run(tool('ffmpeg'), '-v', 'error', '-nostdin', '-t', '10', '-i', str(source), '-map',
                   f'0:{video["index"]}', '-c', 'copy', '-bsf:v', 'noise=drop=not(key)' + filters,
                   '-f', 'framehash', '-hash', 'md5', '-')
        return sum(1 for line in text.splitlines() if line and not line.startswith('#'))

    try:
        keyframes = count('')
        return not keyframes or count(f',filter_units=pass_types={unit}') < keyframes
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        LOG.warning('Where the setup data of a clip is could not be read.', exc_info=True)
        return True


# Whether a whole MP4 or MOV clip is first copied to MKV for its sound's start-up setting or its text subtitles
# (stage_for_append).
def clip_needs_staging_copy(source, movie):
    if source.suffix.lower() not in ORIGINAL_CLIP_TYPES:
        return False
    try:
        return any(track.get('codec_name') == 'mov_text' or track['codec_type'] == 'audio'
                   and declared_skip(track, first_packet(source, track)) for track in movie['streams'])
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
        LOG.warning('The first sound of a clip could not be read.', exc_info=True)
        return True


# The ways of starting the sections in each attempt a join can make: as chosen, then with exact starts given up one
# step at a time, as run_join_job does.
def join_attempts(methods, choices):
    methods, choices = list(methods), list(choices)
    found = [(list(methods), list(choices))]
    while any(method in EXACT_METHODS for method in methods):
        giving = exact_starts.RECOMPRESS if exact_starts.RECOMPRESS in methods else None
        for number, method in enumerate(list(methods)):
            if method == giving or giving is None and method in EXACT_METHODS:
                give_way(methods, choices, number)
        found.append((list(methods), list(choices)))
    return found


# The space a join needs on the drive it stages on, as (bytes needed, the stage that needs them, finished size,
# bytes needed with every section on a keyframe). movies are the clips as read, before pairing or converting.
def join_space_estimate(sources, movies, trims, methods, choices, extension, layout=None, reference=None,
                        reordered=False):
    quicktime = extension in QUICKTIME_EXTENSIONS
    mkvtoolnix = bool(mkv_tool_path('mkvmerge')) and not reordered
    facts = {}

    def clip_facts(source, movie):
        if source not in facts:
            video = next(track for track in movie['streams'] if is_motion_video(track))
            codec = video.get('codec_name')
            facts[source] = (video, (codec == 'hevc' or codec == 'h264' and SHAPE_JOIN)
                             and keyframes_lack_setup(source, video), clip_needs_staging_copy(source, movie))
        return facts[source]

    def opus_cut(movie, trim):
        return (extension == '.mkv' and trim[0] is not None
                and any(track.get('codec_name') == 'opus' for track in movie['streams']))

    def sections(methods, choices):
        found = []
        for number, (source, movie, trim) in enumerate(zip(sources, movies, trims)):
            video, lacks, restaged = clip_facts(source, movie)
            method, choice = methods[number], choices[number]
            rate = picture_rate(movie)
            cut = trim != (None, None)
            early = (Fraction(choice['wanted'] - choice['first_key']) / rate
                     if choice and method == exact_starts.KEYFRAME and 'first_key' in choice else 0)
            size = section_bytes(source, movie, trim, early)
            extra = recompression_bytes(movie, choice['frames']) if method == exact_starts.RECOMPRESS else 0
            sound = 0
            if reference == LOSSLESS_AUDIO:
                length = Fraction(movie['format'].get('duration') or 0) * Fraction(size, max(source.stat().st_size, 1))
                sound = sum(pcm_bytes(dict(track, codec_name='pcm_s24le'), length)
                            for track in movie['streams'] if track['codec_type'] == 'audio')
            layers = (size,) if layout is not None else ()
            if reference is not None:
                layers += (size + sound,)
            found.append(join_space.Section(
                size=size, cut=cut, method=method, extra=extra, layers=layers,
                needs_copy=lacks or restaged and not cut and not layers,
                rewrite=opus_cut(movie, trim) and bool(movie.get('chapters'))))
        return found

    opus = any(opus_cut(movie, trim) for movie, trim in zip(movies, trims))
    attempts = [sections(*attempt) for attempt in join_attempts(methods, choices)]
    needed, stage, finished = join_space.estimate(attempts, quicktime, mkvtoolnix, opus)
    keyframes = None
    if any(method in EXACT_METHODS for method in methods):
        plain = join_attempts(methods, choices)[-1]
        keyframes = join_space.estimate([sections(*plain)], quicktime, mkvtoolnix, opus)[0]
    return needed, stage, finished, keyframes


def file_bytes(*paths):
    return sum(Path(path).stat().st_size for path in paths)


# Room for re-compressing pictures without loss: about half their uncompressed size, in each of three staged files.
def recompression_bytes(movie, pictures):
    return exact_starts.run_bytes(next(track for track in movie['streams'] if is_motion_video(track)), pictures)


# How many pictures a file's video stores after its first keyframe but shows before it, as a cut made at a keyframe
# of an "open group of pictures" leaves, and how many of those no decoder can show on its own, or have no time at
# all. Returns (leading, undecodable, untimed). Read from the first packets and a decode of the first pictures.
def leading_pictures(path, video_index):
    options = ('-ignore_editlist', '1') if Path(path).suffix.lower() in ORIGINAL_CLIP_TYPES else ()
    text = run(tool('ffprobe'), '-v', 'error', *options, '-select_streams', str(video_index), '-read_intervals',
               '%+#120', '-show_entries', 'packet=pts_time,flags', '-of', 'compact=p=0', str(path))
    packets = [packet_fields(line) for line in text.splitlines() if 'flags' in line]
    if not packets or 'K' not in packets[0].get('flags', ''):
        return 0, 0, 0
    key = packets[0].get('pts_time')
    later = next((number for number, packet in enumerate(packets[1:], 1) if 'K' in packet.get('flags', '')),
                 len(packets))
    leading = [packet.get('pts_time') for packet in packets[1:later]
               if packet.get('pts_time') in (None, 'N/A') or key not in (None, 'N/A')
               and Fraction(packet['pts_time']) < Fraction(key)]
    untimed = sum(time in (None, 'N/A') for time in leading)
    if not leading or key in (None, 'N/A'):
        return len(leading), 0, untimed
    listing = run(tool('ffmpeg'), '-v', 'error', '-nostdin', *options, '-copyts', '-i', str(path), '-map',
                  f'0:{video_index}', '-frames:v', str(len(leading) + 1), '-fps_mode', 'passthrough',
                  '-enc_time_base:v', 'demux', '-f', 'framemd5', '-')
    base = re.search(r'^#tb 0: (\d+)/(\d+)', listing, re.M)
    unit = Fraction(int(base[1]), int(base[2])) if base else Fraction(1, 1000)
    shown = sum(int(line.split(',')[2]) * unit < Fraction(key) - Fraction(1, 2000)
                for line in listing.splitlines() if line and not line.startswith('#'))
    return len(leading), max(len(leading) - untimed - shown, 0), untimed


class CannotJoin(ValueError):
    """A clip that joining cannot use, with the reason in plain words. Making the join again would not help."""


class NoRoom(CannotJoin):
    """The free space a join needs next is not there. Making the join again would not help."""


# Checked again before each heavy stage, since other work can fill a drive while a long join runs. more is what the
# stage is about to write.
def require_room(folder, more, doing):
    more = int(more * 1.01) + 16 * 1000 * 1000
    free = shutil.disk_usage(folder).free
    if free < more:
        raise NoRoom(f'Not enough free space left on {join_space.volume_name(folder)} for {doing}: about '
                     f'{join_space.gigabytes(more)} more is needed and {join_space.gigabytes(free, up=False)} is free. '
                     'The join stopped, and its unfinished files were removed. Your files are unchanged. Free some '
                     'space, or choose another drive under Save to, then join again.')


# Refuse a clip that a join could not carry because of what its first pictures need. A first clip may begin with
# pictures that nothing can decode, since players show nothing there; after another clip they would be decoded
# against that clip's pictures and shown mixed with them (#166). start is the clip's chosen start, or None.
def check_leading_pictures(position, source, path, video_index, first, start=None):
    leading, undecodable, untimed = leading_pictures(path, video_index)
    if untimed:
        raise CannotJoin(f'Clip {position} ({source.name}) holds {untimed} picture{"s" if untimed != 1 else ""} '
                         'without a time, which a cut at a keyframe of this kind leaves behind. Joining cannot use '
                         'such a file. Join the file it was cut from instead. Nothing was saved.')
    if undecodable and not first:
        raise CannotJoin(f'Clip {position} ({source.name}) begins with {undecodable} picture'
                         f'{"s" if undecodable != 1 else ""} that need pictures from before the cut, which are not '
                         'in the file. After another clip they would be shown mixed with that clip\'s pictures. Put '
                         'this clip first, start it at a later keyframe, or join the file it was cut from instead. '
                         'Nothing was saved.')


# A file may be used again, for another section, but not twice in a row.
def check_clip_order(sources):
    for position, (first, second) in enumerate(zip(sources, sources[1:]), 1):
        if first == second:
            raise ValueError(f'Clips {position} and {position + 1} are the same file next to each other. Put another '
                             'clip between them, or remove one.')


class ExactJoinFailed(RuntimeError):
    """A join with a re-compressed start that could not be made or checked (docs/plans/exact-starts.md 4.3.6)."""


# FFmpeg's joining scrambles the picture order of B-frame parts after a re-compressed start, so such a join never
# reaches it. This is a real check, not an assertion, which Python can leave out.
def refuse_ffmpeg_join(used_methods):
    if exact_starts.RECOMPRESS in used_methods:
        raise ExactJoinFailed('A section that starts with re-compressed pictures cannot be joined by FFmpeg '
                              '(docs/plans/exact-starts.md 4.3.6).')


# Report a failure of a join that holds a re-compressed start as one that making it again without that start may
# cure. A request to stop is not caught.
@contextmanager
def falling_back(methods):
    try:
        yield
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        if exact_starts.RECOMPRESS in methods and not isinstance(error, (ExactJoinFailed, CannotJoin)):
            raise ExactJoinFailed(str(error)) from error
        raise


# Say in plain words why a join failed when its first clip begins with pictures left by a cut (#166, #167).
@contextmanager
def explained_by_leading(leaving, methods=()):
    try:
        yield
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        # While an exact start is in use the join is made again at keyframes first (#169 point 1), so the failure
        # is left as it is; the reason is given if the second attempt fails too.
        if leaving and not isinstance(error, (CannotJoin, ExactJoinFailed)) and not any(
                method in EXACT_METHODS for method in methods):
            raise CannotJoin(f'Clip 1 ({leaving[0].name}) begins with pictures that a cut left behind, and this app '
                             f'could not join it ({str(error).rstrip(".")}). Join the file it was cut from instead. '
                             'Nothing was saved.') from error
        raise


# Whether FFmpeg can re-compress HEVC, which an exact start in MKV needs.
@lru_cache(maxsize=None)
def has_libx265():
    return ' libx265 ' in run(tool('ffmpeg'), '-v', 'error', '-hide_banner', '-encoders')


# Whether pairing tracks will give some clip's tracks another order than its file has, which only FFmpeg's joining
# handles. Worked out before the cuts, from the clips' own probes. A chosen pairing writes its order into the
# staged files, and tracks that cannot be matched stop the join later, so neither counts.
def forecast_reordered(movies, sources, layout=None):
    if layout is not None:
        return False
    baseline = [join_track_signature(track) for track in movies[0]['streams']]
    try:
        for source, movie in zip(sources, movies):
            order = [track['index'] for track in
                     align_join_tracks(source, deepcopy(movie), baseline, quiet=True)['streams']]
            if order != sorted(order):
                return True
    except ValueError:
        return False
    return False


# How far either side of a start the join check reads pictures, in seconds, and how far when no keyframe follows.
START_WINDOWS = (30, 120)


# The video packets FFprobe reads in one interval, in stored order.
def window_packets(source, index, interval=None):
    text = run(tool('ffprobe'), '-v', 'error', '-select_streams', str(index),
               *(('-read_intervals', interval) if interval else ()),
               '-show_entries', 'packet=pts_time,duration_time,flags', '-of', 'compact=p=0', str(source))
    packets = []
    for line in text.splitlines():
        fields = packet_fields(line)
        if fields.get('pts_time') in (None, 'N/A'):
            continue
        duration = fields.get('duration_time')
        packets.append({'pts': Fraction(fields['pts_time']), 'key': 'K' in fields.get('flags', ''),
                        'duration': Fraction(duration) if duration not in (None, 'N/A') else Fraction(0)})
    return packets


# The paired tracks of a chosen layout, or none where there is no layout or it cannot be read (the join says why).
def pairing_rows(layout, movies):
    if layout is None:
        return None
    try:
        return read_layout(layout, movies)
    except ValueError:
        return None


# Why a join cannot hide pictures before a clip's start, or None. Hidden pictures need every sound track cut at the
# chosen picture and placed there by the join's layout.
def lead_in_obstacle(movie, number, rows, converting):
    if converting:
        return 'this join converts sound'
    if rows and any(row['type'] == 'audio' and row['cells'][number] is None for row in rows):
        return 'the join adds a silent sound track to this clip'
    for track in movie['streams']:
        if track['codec_type'] == 'audio' and not can_line_up(track.get('codec_name')):
            return f'its {sound_name(track)} sound cannot be lined up around hidden pictures'
    # In a later section the cut lead-in leaves a gap in uncompressed sound that MP4 and MOV cannot keep (#152).
    if number and any(track['codec_type'] == 'audio' and str(track.get('codec_name')).startswith('pcm_')
                      for track in movie['streams']):
        return 'its PCM sound cannot be lined up around hidden pictures in a section after the first'
    return None


# Sound that MKVToolNix does not append packet for packet, as measured with MKVToolNix 103: a join holding it is
# put together by FFmpeg, which cannot take a re-compressed start.
UNAPPENDED_SOUND = ('flac', 'vorbis')


# Why MKVToolNix cannot append this join, or None. converting_to_pcm says the join uses the lossless-audio
# conversion (Convert to lossless PCM); it counts as the obstacle whenever that is chosen, whether or not a track
# of a given clip is changed (#169 point 5).
def append_obstacle(movies, converting_to_pcm=False):
    for movie in movies:
        for track in movie['streams']:
            codec = str(track.get('codec_name'))
            if track['codec_type'] == 'audio' and (codec.startswith('pcm_') or codec in UNAPPENDED_SOUND):
                return f'MKVToolNix cannot append the {sound_name(track)} sound in this join'
            if codec == 'mov_text':
                # A re-compressed start does not convert them to text yet (P16); a lead-in or keyframe start does.
                return 'a re-compressed start cannot yet carry the MP4 text subtitles of this join'
    return 'MKVToolNix cannot append the PCM sound this join converts to' if converting_to_pcm else None


# How the user asked a section to start, for one section (trims[i].method) or in Settings (exactStarts.mp4 and
# .mkv): AUTOMATIC when nothing is asked. A method that cannot be used gives way to the next in the chain (D-050).
START_PREFERENCES = (exact_starts.AUTOMATIC, exact_starts.LEAD_IN, exact_starts.RECOMPRESS, exact_starts.KEYFRAME)


def start_preference(job, number, extension):
    values = job.get('trims') or []
    own = values[number].get('method') if number < len(values) else None
    settings = job.get('exactStarts') or {}
    asked = own or settings.get('mp4' if extension in QUICKTIME_EXTENSIONS else 'mkv') or exact_starts.AUTOMATIC
    if asked not in START_PREFERENCES:
        raise ValueError(f'The way to start a section, "{asked}", is not one this app knows.')
    return asked


# What a clip's chosen start will do, read from the pictures around it only, not the whole file. Frame numbers
# are estimated from the frame rate; the join itself reads every picture and has the last word.
def forecast_start(source, movie, start, end, extension, reordered, obstacle=None, unappended=None,
                   prefer=exact_starts.AUTOMATIC):
    video = next(track for track in movie['streams'] if is_motion_video(track))
    rate = next((Fraction(video[name]) for name in ('avg_frame_rate', 'r_frame_rate')
                 if video.get(name) not in (None, '0/0')), Fraction(25))
    start, end = (Fraction(int(value) - offset) / rate if isinstance(value, FrameNumber) else value
                  for value, offset in ((start, 1), (end, 0)))
    first = window_packets(source, video['index'], '%+#64')
    if not first:
        raise ValueError('The clip holds no readable pictures.')
    origin = min(packet['pts'] for packet in first)
    chosen = origin + start
    for margin in START_WINDOWS:
        packets = window_packets(source, video['index'], f'{float(max(chosen - margin, origin)):.6f}%'
                                 f'{float(chosen + margin):.6f}')
        if not packets or max(packet['pts'] for packet in packets) + Fraction(1) < chosen:
            raise ValueError('The start is past the end of the clip.')
        if any(packet['key'] and packet['pts'] > chosen + exact_starts.SLACK for packet in packets):
            break
    shown_from = min(packet['pts'] for packet in packets)
    first_frame = max(round((shown_from - origin) * rate), 0)
    choice = exact_starts.choose_start_method(
        video, extension, packets, chosen - shown_from, None if end is None else origin + end - shown_from,
        encoder=extension != '.mkv' or has_libx265(),
        appender=bool(mkv_tool_path('mkvmerge')),
        reordered=reordered, first_frame=first_frame, obstacle=obstacle, append_obstacle=unappended,
        prefer=prefer)
    if choice['method'] == exact_starts.RECOMPRESS:
        choice = recompression_forecast(source, video, packets, choice, first_frame)
    message = choice['message']
    if message.startswith('Frame '):
        message = 'About f' + message[1:]
    return {**({'ask': True} if choice.get('ask') else {}), 'choice': choice, 'frame': first_frame + choice['wanted'] + 1, 'method': choice['method'], 'frames': choice['frames'],
            'extraBytes': (recompression_bytes(movie, choice['frames'])
                           if choice['method'] == exact_starts.RECOMPRESS else 0), 'message': message}


# Where the pictures to re-compress carry something that cannot be copied, the join starts at the keyframe, and
# the check says so. packets is a part of the video's table that holds the run and the keyframes either side.
def recompression_forecast(source, video, packets, choice, first_frame):
    shown = sorted(packets, key=lambda packet: packet['pts'])
    key_time, first_key = (shown[choice[name]]['pts'] for name in ('next_key', 'first_key'))
    times = [packet['pts'] for packet in shown[choice['wanted']:choice['next_key']]]
    steps = [later['pts'] - earlier['pts'] for earlier, later in
             zip(shown[choice['first_key']:], shown[choice['first_key'] + 1:choice['next_key'] + 1])]
    step = min((value for value in steps if value > 0), default=Fraction(1, 25))
    found = lossless.uncopied_data(tool('ffprobe'), source, video['index'], times, key_time, first_key, step)
    # What the encoder could not reproduce is read from the headers now, rather than found after a long encode.
    file_start = Fraction(probe(source)['format'].get('start_time') or 0)
    unwritable = lossless.unwritable_setup(tool('ffmpeg'), source, video['index'], first_key, file_start, step,
                                           video.get('pix_fmt'))
    if not found | unwritable:
        return choice
    if choice.get('alternative'):
        # MP4 and MOV: a hidden lead-in takes the place of a run that cannot be re-compressed.
        return choice['alternative']
    early = choice['wanted'] - choice['first_key']
    reasons = []
    if found:
        reasons.append(f'the pictures to re-compress carry data that cannot be copied ({", ".join(sorted(found))})')
    if unwritable:
        reasons.append(f'the pictures to re-compress carry {", ".join(sorted(unwritable))}')
    # An exact start was expected here, so the app asks before it joins from the keyframe (D-144).
    return dict(choice, method=exact_starts.KEYFRAME, frames=early, ask=True, message=(
        f'Frame {first_frame + choice["wanted"] + 1} is not a keyframe, and {" and ".join(reasons)}, so this section '
        f'starts {early} frame(s) early, at keyframe {first_frame + choice["first_key"] + 1}.'))


# The join check's entry for each clip that has a start. choices, one place for each clip, receives how each start
# would be made, for the space estimate.
def forecast_starts(job, sources, movies, trims, choices=None):
    extension = Path(job.get('destination') or '').suffix.lower() or '.mkv'
    reordered = forecast_reordered(movies, sources, job.get('layout'))
    rows = pairing_rows(job.get('layout'), movies)
    result = []
    unappended = append_obstacle(movies)
    for number, (source, movie, (start, end)) in enumerate(zip(sources, movies, trims)):
        if start is None:
            continue
        try:
            entry = forecast_start(source, movie, start, end, extension, reordered,
                                   lead_in_obstacle(movie, number, rows, False), unappended,
                                   start_preference(job, number, extension))
        except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError):
            LOG.warning('Where a start falls could not be read.', exc_info=True)
            entry = {'frame': None, 'method': None, 'frames': None, 'extraBytes': 0,
                     'message': 'Where this start falls could not be read in advance. The join reports it.'}
        choice = entry.pop('choice', None)
        if choices is not None:
            choices[number] = choice
        result.append(dict(entry, clip=number))
    return result


# MP4, as this app writes it, cannot hold MP2 sound: FFmpeg's MP4 writer stores it as plain MPEG audio, so the finished
# file's track would be a different codec from the clip's, and the join would stop at its last check (#203). Said at
# the start instead, with what to choose. Sound that is being converted is not the MP2 that was read, so it is left to
# the conversion's own checks.
def refuse_sound_mp4_cannot_hold(sources, movies, extension, job):
    if extension != '.mp4' or job.get('convertAudioTo') is not None:
        return
    for source, movie in zip(sources, movies):
        if any(track.get('codec_type') == 'audio' and track.get('codec_name') == 'mp2' for track in movie['streams']):
            raise ValueError(f'{source.name} has MP2 sound, which MP4 cannot keep as it is. Choose MKV or MOV, which '
                             'hold it unchanged, or convert the sound. Nothing was joined.')


# What the join check says about space, for the destination the app named; None without one, or where it cannot be
# worked out (the join then checks for itself). The numbers are bytes.
def join_check_space(job, sources, movies, trims, choices):
    if not job.get('destination'):
        return None
    destination = Path(job['destination']).absolute()
    try:
        methods = [choice['method'] if choice else exact_starts.KEYFRAME for choice in choices]
        needed, stage, finished, keyframes = join_space_estimate(
            sources, movies, trims, methods, choices, destination.suffix.lower(), job.get('layout'),
            job.get('convertAudioTo'), forecast_reordered(movies, sources, job.get('layout')))
        free = shutil.disk_usage(destination.parent).free
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, subprocess.SubprocessError):
        LOG.warning('The space this join needs could not be worked out in advance.', exc_info=True)
        return None
    return {'needed': needed, 'free': free, 'finished': finished, 'stage': stage, 'enough': free >= needed,
            'keyframes': keyframes, 'message': join_space.report(needed, stage, finished, free, destination.parent,
                                                               keyframes)}


# Report whether the clips can be joined as they are, without writing any media.
def run_join_check(job):
    log_path, handler = start_run_log()
    television = ExitStack()
    try:
        sources = [Path(path).resolve(strict=True) for path in job['sources']]
        if not sources or any(path.suffix.lower() not in JOIN_FILES for path in sources):
            raise ValueError('Choose one or more MKV, MP4, M4V or MOV clips, television recordings (TS, M2TS, MTS) or DVD and camcorder files (VOB, MPG, MOD, TOD).')
        check_clip_order(sources)
        # Television recordings are checked as the temporary MKV copies that the join will use.
        sources = stage_television_clips(sources, television, Path(job['destination']).absolute().parent
                                         if job.get('destination') else sources[0].parent, progress,
                                         Path(job['destination']).suffix.lower() if job.get('destination') else None)
        trims = join_job_trims(job, len(sources))
        movies = read_join_inputs(sources)
        refuse_sound_mp4_cannot_hold(sources, movies, Path(job.get('destination') or 'x.mkv').suffix.lower(), job)
        check_join_hdr(sources, movies)
        if shape_only_differences(movies):
            refuse_shape_join_for(Path(job.get('destination') or 'x.mkv').suffix.lower())
            refuse_container_only_shapes(sources, movies)
            set_shape_join(True)
        # Said now for a clip that is used from its start; one with a later start is checked by the join itself.
        for position, (source, movie, (start, _)) in enumerate(zip(sources, movies, trims)):
            if start is None:
                video = next(track for track in movie['streams'] if is_motion_video(track))
                check_leading_pictures(position + 1, source, source, video['index'], position == 0)
        trees = check_joinable_chapters(sources, movies)
        mark_auro_clips(job, sources, movies)
        mark_found_auro(job, movies)
        notices = join_chapter_notices(job, sources, trees) + join_detail_losses(job, sources)[0]
        notices += join_longer_sound_notices(sources, movies, Path(job.get('destination') or 'x.mkv').suffix.lower())
        durations = []
        for movie, (start, end) in zip(movies, trims):
            length = Fraction(movie['format'].get('duration') or 0)
            # Frame numbers are estimated here from the frame rate. The join itself reads exact times.
            rate = next((Fraction(t['avg_frame_rate']) for t in movie['streams']
                         if is_motion_video(t) and t.get('avg_frame_rate') not in (None, '0/0')), Fraction(25))
            start, end = (Fraction(int(v)) / rate if isinstance(v, FrameNumber) else v for v in (start, end))
            durations.append(max(Fraction(0), min(end if end is not None else length, length) - (start or 0)))
        # Read from the clips as they are, before pairing describes them differently.
        choices = [None] * len(sources)
        starts = forecast_starts(job, sources, movies, trims, choices)
        space = join_check_space(job, sources, movies, trims, choices)
        result = {'ready': False, 'differences': [], 'options': []}
        if job.get('layout') is None and needs_pairing(movies):
            check_video_counts(sources, movies)
            result['pairing'] = pairing_table(sources, movies, suggest_layout(movies, durations))
        else:
            # Sound can only be converted where the clips' audio differs or its tracks are paired by hand.
            found = []
            seen = None
            if job.get('layout') is not None or len({join_audio_format(movie) for movie in movies}) > 1:
                found = detect_join_auro(sources, movies)
                # The app sends these back with the join, which must not treat any of them as ordinary.
                seen = {'auroDetected': auro_marked(movies, True), 'auroUnchecked': auro_marked(movies, 'unchecked')}
            if job.get('layout') is not None:
                check_video_counts(sources, movies)
                rows = read_layout(job['layout'], movies)
                notices.extend(unpaired_tracks(sources, movies, rows))
                movies = [planned_clip(movies, rows, i) for i in range(len(movies))]
            result = check_join_clips(sources, movies, durations, job.get('speakers') or 'keep')
            if found:
                result['information'] = [*result.get('information', []), *found]
            if seen:
                result.update(seen)
        result['notices'] = notices
        # The same details as items, which the app shows and sends back as acceptedLosses (D-113).
        result['losses'] = join_loss_items(job, sources, movies, trees)
        result['keepsAll'] = join_formats_keeping_all(job, sources, movies, trees)
        if SHAPE_JOIN and result.get('ready'):
            result['information'] = [*result.get('information', []), SHAPE_JOIN_INFORMATION]
        result['starts'] = starts
        if space:
            result['space'] = space
        print('MEEDYA_JOIN_CHECK=' + json.dumps(result), flush=True)
    except Exception as error:
        report_failure('Checking join inputs', error)
        raise SystemExit(1)
    finally:
        set_shape_join(False)
        television.close()
        close_run_log(handler)


# How each clip's chosen start is made, or None where it has none to decide. layout is the chosen track pairing and
# converting says that the join converts sound.
def join_start_choices(sources, movies, trims, extension, reordered, layout=None, converting=False,
                       converting_to_pcm=False, preferences=None):
    choices = [None] * len(sources)
    rows = pairing_rows(layout, movies)
    unappended = append_obstacle(movies, converting_to_pcm)
    for number, (source, movie, (start, end)) in enumerate(zip(sources, movies, trims)):
        if start is None:
            continue
        video = next(track for track in movie['streams'] if is_motion_video(track))
        packets = window_packets(source, video['index'])
        if not any(packet['key'] for packet in packets):
            continue
        start, end = frame_range_times(packets, start, end)
        origin = min(packet['pts'] for packet in packets)
        length = max(packet['pts'] + packet['duration'] for packet in packets) - origin
        # Times that make no section are refused by the cut itself, which says why.
        if start is None or start >= length or end is not None and end <= start:
            continue
        choices[number] = exact_starts.choose_start_method(
            video, extension, packets, start, end, encoder=extension != '.mkv' or has_libx265(),
            appender=bool(mkv_tool_path('mkvmerge')),
            reordered=reordered,
            obstacle=lead_in_obstacle(movie, number, rows, converting), append_obstacle=unappended,
            prefer=(preferences or {}).get(number, exact_starts.AUTOMATIC))
        choice = choices[number]
        wanted = (preferences or {}).get(number, exact_starts.AUTOMATIC)
        note = choice.get('preference_note')
        # A reason already inside the note is not said twice (#172). "Another method" is said only when the method
        # used is not the one asked for.
        if choice['passed_over'] and not (note and choice['passed_over'] in note):
            progress(f'Clip {number + 1} ({source.name}): a re-compressed start was not used, because '
                     f'{choice["passed_over"]}.')
        if note:
            other = wanted not in (exact_starts.AUTOMATIC, choice['method'])
            progress(f'Clip {number + 1} ({source.name}): {note}' + (', so another method is used.' if other else '.'))
    return choices


# What a section that fell back to its keyframe puts into the joined file.
def early_frames_note(number, frames):
    if not number:
        return f' Those {frames} frame(s) from before your chosen start are at the start of the joined file.'
    return (f' Those {frames} frame(s) from before your chosen start are in the joined file at this join, and play '
            'twice where the section before runs up to that start.')


# Notice E: an exact start that was tried and failed its checks. method is what the section does now: a hidden
# lead-in where a re-compressed start gave way to one, otherwise the keyframe start.
def exact_start_notice(number, source, choice, error, method=exact_starts.KEYFRAME):
    reason = str(error).rstrip('.')
    frames = choice["wanted"] - choice["first_key"]
    if method == exact_starts.LEAD_IN:
        return (f'Clip {number + 1} ({source.name}): the re-compressed start was checked and FAILED ({reason}), '
                f'so a hidden lead-in of {frames} frame(s) starts the section on the '
                'chosen frame instead. The rest of the join was checked as usual.')
    return (f'Clip {number + 1} ({source.name}): the exact start was checked and FAILED ({reason}), so it starts '
            f'{frames} frame(s) early, at keyframe {choice["first_key"] + 1}.' + early_frames_note(number, frames)
            + ' The rest of the join was checked as usual.')


# The same, where the whole join failed: the cause may be another clip, or nothing to do with exact starts.
def joined_again_notice(number, source, choice, error, method=exact_starts.KEYFRAME):
    reason = str(error).rstrip('.')
    frames = choice["wanted"] - choice["first_key"]
    if method == exact_starts.LEAD_IN:
        return (f'Clip {number + 1} ({source.name}): the join with a re-compressed start was checked and FAILED '
                f'({reason}), so a hidden lead-in of {frames} frame(s) starts this '
                'section on the chosen frame instead. The cause may lie elsewhere in the join.')
    return (f'Clip {number + 1} ({source.name}): this section starts {frames} '
            f'frame(s) early, at keyframe {choice["first_key"] + 1}. The join with exact starts was checked and '
            f'FAILED ({reason}), so every such section starts at its keyframe.' + early_frames_note(number, frames)
            + ' The cause may lie elsewhere in the join.')


# The line that ends a join in which an exact start failed, or None. asked are the methods the join began with.
def failed_starts_summary(asked, methods, choices):
    failed = [(number + 1, choices[number]['wanted'] - choices[number]['first_key'])
              for number, (before, now) in enumerate(zip(asked, methods))
              if before in EXACT_METHODS and now == exact_starts.KEYFRAME]
    if not failed:
        return None
    return ('WARNING: an exact start FAILED its checks, so the joined file does not start every section where you '
            'chose: ' + '; '.join(f'clip {number} starts {frames} frame(s) early' + (
                f' and they can repeat at the join before it' if number > 1 else '') for number, frames in failed)
            + '. See the lines above for the reason.')


# One step down the chain of exact starts for a section (D-050): a re-compressed start gives way to the hidden
# lead-in its choice carries, if it carries one; anything else gives way to the keyframe start. Changes methods and
# choices in place and returns the new method.
def give_way(methods, choices, number):
    alternative = choices[number].get('alternative') if methods[number] == exact_starts.RECOMPRESS else None
    if alternative:
        choices[number] = alternative
        methods[number] = exact_starts.LEAD_IN
    else:
        methods[number] = exact_starts.KEYFRAME
    return methods[number]


# In a join across picture shapes, an HEVC section that would start on re-compressed pictures starts another way: the
# re-compressed keyframe holds two sets of setup data, and Apple's reader then showed the untouched clip after it in
# the wrong shape (R18 S2, #191). Until that is measured otherwise it takes its hidden lead-in, or its keyframe.
def no_recompressed_hevc_start_across_shapes(sources, movies, methods, choices):
    said = []
    for number, (source, movie) in enumerate(zip(sources, movies)):
        if methods[number] != exact_starts.RECOMPRESS:
            continue
        if not any(track.get('codec_name') == 'hevc' and is_motion_video(track) for track in movie['streams']):
            continue
        now = give_way(methods, choices, number)
        said.append(f'Clip {number + 1} ({source.name}): a re-compressed start is not used when clips differ in picture '
                    'shape, because a player can then show the next clip in the wrong shape. It starts '
                    + ('with a hidden lead-in' if now == exact_starts.LEAD_IN else 'at its keyframe') + ' instead.')
    return said


# The ways of starting a section on exactly the chosen picture.
EXACT_METHODS = (exact_starts.LEAD_IN, exact_starts.RECOMPRESS)


# Whether FFmpeg's own append can still be asked to join these sections: it cannot take a re-compressed start (4.3.6)
# or cut Opus pre-roll.
def ffmpeg_join_reachable(methods, movies):
    return exact_starts.RECOMPRESS not in methods and not any(movie.get('opus_pre_roll') for movie in movies)


# Release the copies stage_for_append made for MKVToolNix (D-141).
def release_append_copies(attempt_folder, keep):
    for folder in [*attempt_folder.glob('stage-*'), *attempt_folder.glob('setup-*')]:
        for path in folder.iterdir():
            join_space.release_staged(path, attempt_folder, keep)


# The steps of a join, weighted by the bytes each is expected to read or write, from the space estimate's sizes.
def join_steps(sources, movies, trims, extension):
    sizes = [section_bytes(source, movie, trim) for source, movie, trim in zip(sources, movies, trims)]
    total = sum(sizes)
    count = len(sources)
    steps = [(('cut', number), f'Cutting section {number + 1} of {count}', 'write', source.stat().st_size + sizes[number])
             for number, (source, trim) in enumerate(zip(sources, trims)) if trim != (None, None)]
    steps += [('append', 'Appending the sections', 'write', total), ('check', 'Checking the joined file', 'read', 2 * total)]
    if extension in QUICKTIME_EXTENSIONS:
        name = extension[1:].upper()
        steps += [('export', f'Writing and checking the {name} file', 'write', 3 * total),
                  ('layout', 'Lining up the sound', 'write', total), ('web', 'Arranging the file for web use', 'write', total)]
    return steps + [('inventory', 'Checking what the joined file holds', 'read', total)]


# Cut, arrange, convert, stage, append and check one attempt at the joined MKV, all in a new folder (4.4).
# movies are this attempt's own copies. methods says how each section starts and is changed where a clip falls
# back, with the notice added to early.
def build_join(sources, movies, trims, methods, attempt_folder, plan, early):
    extension, layout, reference = plan['extension'], plan['layout'], plan['reference']
    speakers, layered = plan['speakers'], plan['layered']
    recorded, at = plan['recorded'], plan['at']
    source_ids = [[chapter.get('id', 0) for chapter in movie.get('chapters', [])] for movie in movies]
    # The source track each output track takes its description from.
    templates = [(0, track['index']) for track in movies[0]['streams']]
    staged = list(sources)
    attempt_folder.mkdir()
    at('Cutting the chosen sections')
    tables = {}
    for i, (start, end) in enumerate(trims):
        if (start, end) != (None, None):
            repeated = sources.count(sources[i]) > 1
            if repeated and sources[i] not in tables:
                tables[sources[i]] = read_clip_packets(sources[i], hashed=False)

            def cut(movie, folder, method):
                return trim_join_clip(
                    sources[i], movie, start, end, folder, tables.get(sources[i]),
                    quicktime=extension in QUICKTIME_EXTENSIONS, first_section=i == 0, joined=len(sources) > 1,
                    method=method, choice=plan['choices'][i])

            working = section_bytes(sources[i], movies[i], (start, end))
            if methods[i] == exact_starts.RECOMPRESS:
                working = 2 * working + recompression_bytes(movies[i], plan['choices'][i]['frames'])
            require_room(attempt_folder, working, f'cutting section {i + 1}')
            job_progress.step(('cut', i), f'Cutting section {i + 1} of {len(sources)}' + (
                ', re-compressing its start' if methods[i] == exact_starts.RECOMPRESS else ''), 'write',
                sources[i].stat().st_size + section_bytes(sources[i], movies[i], (start, end)),
                watch=attempt_folder)
            untouched = deepcopy(movies[i])
            tries = 0
            while True:
                folder = attempt_folder / (f'cut-{i}' if not tries else f'cut-{i}-{methods[i]}')
                try:
                    staged[i], movies[i] = cut(deepcopy(untouched), folder, methods[i])
                    break
                except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
                    if methods[i] not in EXACT_METHODS:
                        raise
                    # Level 1 (4.4): this clip alone takes the next method in the chain, cut into a new folder.
                    LOG.warning('An exact start could not be made.', exc_info=True)
                    shutil.rmtree(folder, ignore_errors=True)
                    tried = plan['choices'][i]
                    method = give_way(methods, plan['choices'], i)
                    early.append(exact_start_notice(i, sources[i], tried, error, method))
                    progress(early[-1])
                    tries += 1
            source_ids[i] = movies[i]['kept_chapter_ids']
    leaving = []
    # Track pairing and sound conversion also give way to keyframe starts when they fail with a re-compressed start in
    # the join (#170 point 8); the same failure comes up again if it was not the start's doing.
    with falling_back(methods):
        for i, part in enumerate(staged):
            video = next(track for track in movies[i]['streams'] if is_motion_video(track))
            check_leading_pictures(i + 1, sources[i], part, video['index'], i == 0)
            # Only pictures nothing can decode are what the join cannot carry (#169 point 1); ones that decode are fine.
            if i == 0 and leading_pictures(part, video['index'])[1]:
                leaving.append(sources[0])
        if layout is not None:
            at('Arranging the paired tracks')
            check_video_counts(sources, movies)
            rows = read_layout(layout, [movies[i] for i in range(len(movies))])
            for line in unpaired_tracks(sources, movies, rows):
                progress(line)
            templates = [(0, t['index']) for t in movies[0]['streams'] if t['codec_type'] == 'video']
            templates += [row['template'] for row in rows]
            arranged = [arrange_join_clip(i, sources, staged, movies, rows, attempt_folder / f'tracks-{i}')
                        for i in range(len(sources))]
            staged, movies = [list(part) for part in zip(*arranged)]
        if reference is not None:
            at('Converting the approved audio')
            if reference == LOSSLESS_AUDIO:
                majority = clips_by_format_coverage(
                    movies, [Fraction(movie['format'].get('duration') or 0) for movie in movies])[0]
                plans, blocked = plan_lossless_audio(sources, movies, majority, speakers)
                reference_path = staged[majority]
            else:
                if reference not in range(len(sources)):
                    raise ValueError('The clip chosen as the audio format to match is not in the list.')
                compared = [compare_join_clip(sources[i], movie, movies[reference], speakers)
                            for i, movie in enumerate(movies)]
                plans = [conversions for conversions, _ in compared]
                blocked = [line for _, lines in compared for line in lines]
                reference_path = staged[reference]
            if blocked:
                raise ValueError(' '.join(blocked))
            for i, conversions in enumerate(plans):
                if conversions:
                    staged[i], movies[i] = convert_join_audio(
                        staged[i], movies[i], conversions, reference_path, attempt_folder / f'audio-{i}', speakers)
        at('Checking join inputs')
        baseline = [join_track_signature(track) for track in movies[0]['streams']]
        movies = [align_join_tracks(source, movie, baseline) for source, movie in zip(sources, movies)]
        if extension in QUICKTIME_EXTENSIONS:
            for source, movie in zip(sources, movies):
                try:
                    check_mux_compatibility(movie, extension)
                except RuntimeError as error:
                    raise ValueError(f'{source.name}: {error}') from error
    at('Appending clips without re-encoding')
    output = attempt_folder / 'joined.mkv'
    reordered = any([track['index'] for track in movie['streams']] !=
                    sorted(track['index'] for track in movie['streams']) for movie in movies)
    mkvmerge = mkv_tool_path('mkvmerge')
    facts = {}
    # Sound tracks whose place in an MP4 or MOV join comes from the sources' own facts. One section on its own is
    # placed that way when it hides lead-in pictures.
    sound_led = extension in QUICKTIME_EXTENSIONS and (
        len(sources) > 1 or exact_starts.LEAD_IN in methods or exact_starts.RECOMPRESS in methods)
    lined_up = {slot for slot, track in enumerate(movies[0]['streams'])
                if sound_led and track['codec_type'] == 'audio' and can_line_up(track.get('codec_name'))}
    failure = None
    # Level 2 (4.4): with a re-compressed start, any failure from here on makes the whole join again without it.
    with falling_back(methods), explained_by_leading(leaving, methods):
        if mkvmerge and not reordered:
            try:
                parts, part_movies = stage_for_append(sources, staged, movies, attempt_folder,
                                                      release_cuts=not ffmpeg_join_reachable(methods, movies))
                for i, part in enumerate(parts):
                    video = next(track for track in part_movies[i]['streams'] if is_motion_video(track))
                    check_leading_pictures(i + 1, sources[i], part, video['index'], i == 0)
                require_room(attempt_folder, file_bytes(*parts), 'appending the sections')
                job_progress.step('append', size=file_bytes(*parts))
                progress('Appending with MKVToolNix…')
                passthrough = False
                while True:
                    append_join_clips(parts, output, mkvmerge, part_movies, recorded, **({'passthrough': True} if passthrough else {}))
                    if passthrough:
                        restore_codec_delays(parts[0], output, mkvmerge)
                    if exact_starts.RECOMPRESS in methods:
                        correct_join_timing(parts, output, mkvmerge, part_movies, recorded)
                    primed, ended = {}, {}
                    job_progress.step('check', size=2 * file_bytes(output))
                    try:
                        verified = verify_join_output(parts, output, part_movies, baseline, attempt_folder,
                                                      check_chapters=not layered, primed=primed, facts=facts,
                                                      ended=ended, lined_up=lined_up)
                        break
                    except PacketsChanged as changed:
                        # MKVToolNix's own packet handling can take non-picture units out of the video. It is run
                        # once more told to copy packets unchanged, before FFmpeg is tried (#188, D-044).
                        if passthrough or part_movies[0]['streams'][changed.slot]['codec_type'] != 'video':
                            raise
                        found = mkvtoolnix_removed(parts[changed.segment],
                                                   part_movies[changed.segment]['streams'][changed.slot], output,
                                                   changed.slot)
                        progress({
                            'delimiters': 'MKVToolNix removed the access unit delimiters inside the video, so it was '
                                          'run again told to copy packets unchanged.',
                            'filler': 'MKVToolNix removed the filler data inside the video, so it was run again '
                                      'told to copy packets unchanged.'}.get(
                            found, 'MKVToolNix changed the video packets; it was run again told to copy them '
                                   'unchanged.'))
                        output.unlink(missing_ok=True)
                        facts.clear()
                        passthrough = True
                # Later checks compare the output with the parts it was made from. A section that was replaced by a
                # copy is not read again: a join made again starts from the sources.
                for earlier in staged:
                    if earlier not in parts:
                        join_space.release_staged(earlier, attempt_folder, [*sources, *parts])
                staged, movies = parts, part_movies
                if extension == '.mkv':
                    report_played_priming(primed, movies, ended)
            except CannotJoin:
                raise
            except ChapterMismatch as error:
                # FFmpeg's own chapter list is already short, so it would check the join against the wrong list and
                # publish it with chapters missing (#197). Say which clip, and keep nothing.
                output.unlink(missing_ok=True)
                for source, movie in zip(sources, movies):
                    tree = read_matroska_chapters(source, matroska_chapter_tools()[0]) \
                        if source.suffix.lower() == '.mkv' and matroska_chapter_tools() else None
                    if reason := matroska_chapter_loss(source.name, tree, len(movie.get('chapters', []))):
                        raise ValueError(reason + ' Nothing was written.') from error
                raise ValueError(f'{error} Nothing was written.') from error
            except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
                failure = error
                progress(f'MKVToolNix join could not be verified: {error}' + (
                    '' if exact_starts.RECOMPRESS in methods else ' Trying FFmpeg stream copy.'))
                output.unlink(missing_ok=True)
        if not output.exists():
            if any(movie.get('opus_pre_roll') for movie in movies):
                # FFmpeg's append was not measured with a raised start skip, so it is not used for such a join.
                raise CannotJoin(NO_MKVTOOLNIX_FOR_OPUS if not mkvmerge or reordered else (
                    'This join cuts Opus sound partway through a clip, and MKVToolNix could not append it with the '
                    f'video and sound unchanged ({failure}). Nothing was joined. Start the clip at its beginning, or '
                    'choose clips whose video has no delimiter or filler units.')) from failure
            try:
                refuse_ffmpeg_join(methods)
            except ExactJoinFailed as refused:
                # What went wrong with MKVToolNix, where it was tried, is the reason worth giving.
                raise refused from failure
            # FFmpeg appends the sections as they were before MKVToolNix's copies, which can now go.
            release_append_copies(attempt_folder, [*sources, *staged])
            require_room(attempt_folder, 2 * file_bytes(*staged), 'appending the sections with FFmpeg')
            job_progress.step(('ffmpeg', 0), 'Appending the sections with FFmpeg', 'write', file_bytes(*staged),
                              watch=attempt_folder)
            progress('Appending with FFmpeg stream copy…')
            append_join_clips(staged, output, None, movies, recorded)
            job_progress.step('check', 'Checking the joined file', 'read', 2 * file_bytes(output))
            verified = verify_join_output(staged, output, movies, baseline, attempt_folder,
                                          restore_chapters=0 if layered else 2, check_chapters=not layered,
                                          facts=facts, lined_up=lined_up)
    return {'output': output, 'verified': verified, 'staged': staged, 'movies': movies, 'templates': templates,
            'baseline': baseline, 'source_ids': source_ids, 'facts': facts, 'lined_up': lined_up,
            'sound_led': sound_led}


# Give the video of a joined MP4 or MOV one sample description for each section whose picture shape differs from the
# section before it, switching at that section's first video sample (D-087, D-101). Each description is lifted from the
# section's own staged clip. The video samples are not touched; the written file is read back and compared before it
# replaces the joined one.
def keep_section_shapes(output, parts, movies, work, extension):
    ffprobe = tool('ffprobe')
    runs, starts, first = [], [], 0
    for part, movie in zip(parts, movies):
        video = next(track for track in movie['streams'] if is_motion_video(track))
        found = picture_shapes.runs_of(ffprobe, part, video['index'], Fraction(movie['format'].get('duration') or 0))
        if len(found) != 1:
            raise ValueError('A clip changes picture shape inside itself, which joining across picture shapes does '
                             'not carry. Nothing was joined.')
        if not runs or runs[-1]['shape'] != found[0]['shape']:
            runs.append(dict(found[0], source=part, stream=video['index']))
            starts.append(first)
        first += packet_counts(part)[video['index']]
    written = next(track['index'] for track in probe(output)['streams'] if is_motion_video(track))
    if len(runs) < 2:
        return output
    picture_shapes.write_entries(tool('ffmpeg'), ffprobe, None, None, output, extension, written, runs, starts,
                                 Path(work))
    verify_every_picture_decodes(output)
    return output


# FFmpeg must decode every picture of a shape join's file without a message, or nothing is published (R18 S1).
# The order of the times is checked elsewhere. A repeated picture-order number ("Duplicate POC") is different: FFmpeg's
# HEVC decoder did NOT decode that picture (R20: a file of 101 stored pictures gave 100, and the 24 after the missing
# one were wrong). It is let through only when Apple's decoder, which the app ships, shows exactly as many pictures as
# FFmpeg did, as it does for a clip that starts on a hidden lead-in (R19-A M1). Any other message is a failure.
ORDER_ONLY_MESSAGES = ('non monotonically increasing dts',)
DUPLICATE_PICTURE_NUMBER = 'Duplicate POC'


# How many pictures Apple's decoder shows for a file, or None where this copy of the app has no decoder helper.
def apple_picture_count(output, most):
    helper = lead_in_checks.apple_helper()
    if helper is None:
        return None
    try:
        return len(lead_in_checks.apple_pictures(helper, str(output), 0, most + 1))
    except lead_in_checks.CheckFailed:
        LOG.warning('Apple\'s decoder could not count the pictures.', exc_info=True)
        return None


def verify_every_picture_decodes(output):
    result = subprocess.run((tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(output), '-map', '0:v:0', '-f', 'framemd5',
                             '-'), capture_output=True, text=True)
    lines = [line for line in result.stderr.splitlines() if line.strip()]
    repeated = [line for line in lines if DUPLICATE_PICTURE_NUMBER in line]
    serious = [line for line in lines if not any(text in line for text in ORDER_ONLY_MESSAGES)
               and DUPLICATE_PICTURE_NUMBER not in line]
    decoded = sum(1 for line in result.stdout.splitlines() if line.strip() and not line.startswith('#'))
    if result.returncode or not decoded:
        raise ValueError('The joined file has pictures that cannot be decoded (' + (serious[0] if serious else
                         f'FFmpeg exited with status {result.returncode} after {decoded} pictures') + '). Nothing was joined.')
    if serious:
        raise ValueError('FFmpeg reported a problem while decoding the joined file, so its pictures may be damaged ('
                         + serious[0] + '). Nothing was joined.')
    if repeated:
        stored = 0
        try:
            stored = max(packet_counts(output))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            LOG.warning('The pictures of the joined file could not be counted.', exc_info=True)
        shown = apple_picture_count(output, max(stored, decoded) + 16)
        if shown is None:
            raise ValueError('FFmpeg did not decode every picture of the joined file (' + repeated[0].split('] ', 1)[-1] +
                             '), and Apple\'s decoder is not available here to show that the pictures are all there. '
                             'Nothing was joined.')
        if shown != decoded:
            raise ValueError(f'FFmpeg decoded {decoded} pictures of the joined file, but Apple\'s decoder shows {shown}, '
                             'so pictures that follow a missing one may be wrong. Nothing was joined.')
    if lines:
        LOG.info('Decoding the joined file gave only notes about picture order (%d), with %d pictures decoded.',
                 len(lines), decoded)


# Dispatch a standalone verified join from the native app.
def hidden_join_notice(count):
    """What to tell the user about a joined file that hides lead-in pictures (D-065, D-067)."""
    return (f'This file hides {count} lead-in picture{"" if count == 1 else "s"} so that sections start on the frames '
            'you chose. In tests, Apple\'s video reader and FFmpeg, which players such as IINA are built on, skipped '
            'them; VLC may show one at a join. This app cannot yet use this file in another join or remux it to MKV, '
            'and tools that copy into MKV (such as MKVToolNix) show the hidden pictures. Keep the original clips if '
            'you may want to join again.')


def run_join_job(job, nested=False, staged=False):
    """Join the clips named in the job. Returns what a caller that goes on to use the file needs (D-154): the real
    start and end of each cut section on its source's own timeline, the start methods used, and the notes made.

    staged is for a file that is only a step in a larger job: it is not made fast start, because the stage after it
    writes the final layout (D-116)."""
    # A join made inside another job (the parts of a spliced recording) writes to that job's log, and leaves that
    # job's approvals and crash logging as they were (#178).
    outer = dict(detail_approval, accepted=set(detail_approval['accepted'])) if nested else None
    # It also names the outer job's file as the one to watch, and puts it back when it ends (#195).
    outer_watch = job_control.watched() if nested else None
    if nested:
        log_path, handler = None, None
    else:
        log_path, handler = start_run_log()
        progress(f'Run log: {log_path}')
        report_ffmpeg_choice()
    stage_name = 'Checking join inputs'
    television = ExitStack()

    # The part of the job now running, which a failure report names.
    def at(name):
        nonlocal stage_name
        stage_name = name

    try:
        sources = [Path(path).resolve(strict=True) for path in job['sources']]
        destination = Path(job['destination']).absolute()
        if not sources or any(path.suffix.lower() not in JOIN_FILES for path in sources):
            raise ValueError('Choose one or more MKV, MP4, M4V or MOV clips, television recordings (TS, M2TS, MTS) or DVD and camcorder files (VOB, MPG, MOD, TOD).')
        extension = destination.suffix.lower()
        if extension not in MEDIA_MUXERS or os.path.lexists(destination):
            raise ValueError('Choose an unused MKV, MP4 or MOV output path.')
        if not nested:
            output_names.check_output(destination)
        job_control.watch(destination)
        if not nested:
            leftovers.tidy(destination.parent, progress)
        check_clip_order(sources)
        originals = sources
        revisions = [file_revision(source) for source in originals]
        sources = stage_television_clips(originals, television, destination.parent, progress, extension)
        details, given_up = join_detail_losses(job, sources)
        # An app that sends the ids it showed (acceptedLosses) approves exactly those ids and nothing else. An older
        # app sends only acceptDetailLoss, and the join then forecasts the first clip's losses itself (D-102).
        shown = job.get('acceptedLosses') if isinstance(job.get('acceptedLosses'), list) else None
        if shown is not None:
            agreed = set(shown)
            if missing := sorted({predicted_name(name) for name in given_up} - agreed):
                raise ValueError('Some recording details would not be kept, and they were not among the details '
                                 f'you agreed to leave out: {", ".join(missing)}. Choose MKV, which can hold them. '
                                 + ' '.join(details))
            forecast = None
        else:
            if details and not job.get('acceptDetailLoss'):
                raise ValueError('Some recording details would not be kept. Approve that or choose MKV. '
                                 + ' '.join(details))
            # The approval covers the losses shown when it was given and the ones the first clip is predicted to lose
            # in this format; any other loss named at the end stops the job (#195, D-102).
            forecast = None
            if job.get('acceptDetailLoss'):
                try:
                    predicted = predicted_inventory_loss(sources[0], {extension[1:].upper(): None},
                                                         for_join=True).get(extension[1:].upper(), [])
                except (OSError, KeyError, IndexError, ValueError, RuntimeError, subprocess.CalledProcessError):
                    LOG.warning('Losses could not be predicted for the join.', exc_info=True)
                    predicted = []
                forecast = {predicted_name(name) for name in predicted}
        detail_approval.update(accepted=agreed if shown is not None else given_up if job.get('acceptDetailLoss') else set(),
                               confirm=None, predicted=forecast, shown=shown is not None, named=False,
                               container=extension[1:].upper(), join=True, last_line=None)
        trims = join_job_trims(job, len(sources))
        if note := trimmed_detail_note(sources[0], trims[0][0]):
            LOG.info(note)
        movies = read_join_inputs(sources)
        detail_approval['movie'] = movies[0]
        for line in loss_items.block(agreed_items(detail_approval['accepted'], job.get('acceptedLossItems'), movies[0],
                                                  extension[1:].upper(), sources[0].name) if shown is not None else ()):
            progress(line)
        refuse_sound_mp4_cannot_hold(sources, movies, extension, job)
        check_join_hdr(sources, movies)
        if shape_only_differences(movies):
            # The clips differ only in picture shape: MP4 and MOV keep each shape as its own description (D-087,
            # D-101), and the join is the ordinary one in every other way.
            refuse_shape_join_for(extension)
            refuse_container_only_shapes(sources, movies)
            set_shape_join(True)
            progress(SHAPE_JOIN_INFORMATION)
        if extension in QUICKTIME_EXTENSIONS:
            for source, movie in zip(sources, movies):
                note_source_times(source, movie)
        # The joined file keeps the first clip's date, and gains none when that clip has none.
        recorded = recorded_date(movies[0])
        trees = check_joinable_chapters(sources, movies)
        layered = any(map(has_chapter_structure, trees))
        if layered:
            noticed = join_chapter_notices(job, sources, trees)
            wanted = {f'chapters of {source.name}' for source, tree in zip(sources, trees)
                      if left_out_of_plain_list(tree)}
            if noticed and not (job.get('allowPlainChapters') if shown is None else wanted <= set(shown)):
                raise ValueError('MP4 and MOV would leave out chapter information. Approve that or choose MKV.')
            for source, movie, tree in zip(sources, movies, trees):
                if tree is None and movie.get('chapters'):
                    raise ValueError(f'{source.name} has chapters that cannot be combined with chapter sets.')
        speakers = job.get('speakers') or 'keep'
        mark_auro_clips(job, sources, movies)
        mark_found_auro(job, movies)
        if job.get('convertAudioTo') is not None:
            detect_join_auro(sources, movies)
        # A join that has to be made again starts from these untouched descriptions: later steps replace the entries
        # of movies and change their tracks in place.
        original_movies = deepcopy(movies)
        with job_control.staging('.meedya-join-', destination.parent) as folder:
            scratch = Path(folder)
            reference = job.get('convertAudioTo')
            layout = job.get('layout')
            if layout is None and needs_pairing(movies):
                raise ValueError('These clips have different tracks. Approve how they are paired first.')
            # How each section starts. A start between keyframes that no method can make moves back to one.
            choices = join_start_choices(sources, original_movies, trims, extension,
                                         forecast_reordered(original_movies, sources, layout), layout,
                                         reference is not None, reference == LOSSLESS_AUDIO,
                                         {number: start_preference(job, number, extension)
                                          for number in range(len(sources))})
            methods = [choice['method'] if choice else exact_starts.KEYFRAME for choice in choices]
            if SHAPE_JOIN:
                for line in no_recompressed_hevc_start_across_shapes(sources, original_movies, methods, choices):
                    progress(line)
            if extension in QUICKTIME_EXTENSIONS and (len(sources) > 1 or exact_starts.LEAD_IN in methods
                                                      or exact_starts.RECOMPRESS in methods):
                at('Checking each clip\'s sound for holes')
                for source, movie in zip(sources, original_movies):
                    for stream in movie['streams']:
                        require_unbroken_join_sound(source, movie, stream)
            at('Checking the free space')
            needed, busiest, finished_size, keyframes = join_space_estimate(
                sources, original_movies, trims, methods, choices, extension, layout, reference,
                forecast_reordered(original_movies, sources, layout))
            free = shutil.disk_usage(scratch).free
            said = join_space.report(needed, busiest, finished_size, free, destination.parent, keyframes)
            if free < needed:
                raise RuntimeError(said)
            progress(said)
            approved = {number for number, value in enumerate(job.get('trims') or []) if value.get('approvedKeyframe')}
            for number, (source, choice) in enumerate(zip(sources, choices), 1):
                if choice and choice['method'] == exact_starts.KEYFRAME:
                    if number - 1 in approved and choice.get('wanted') is not None:
                        # The person was asked before the join and chose this: it is not tried the other way first, and
                        # it is not reported as a failure.
                        progress(f'Clip {number} ({source.name}): started at the keyframe, '
                                 f'{choice["wanted"] - choice["first_key"]} frame(s) early, as you approved.')
                    else:
                        progress(f'Clip {number} ({source.name}): {choice["message"]}')
            if not nested:
                job_progress.begin(join_steps(sources, original_movies, trims, extension))
            plan = {'extension': extension, 'layout': layout, 'reference': reference, 'speakers': speakers,
                    'layered': layered, 'recorded': recorded, 'choices': choices, 'at': at}
            early = []
            joined_parts = []
            asked = list(methods)

            # Make the whole join once, in a new folder, up to the file that is ready to publish.
            def attempt(number):
                folder = scratch / f'attempt-{number}'
                made = build_join(sources, deepcopy(original_movies), trims, methods, folder, plan, early)
                joined_parts[:] = [made['staged'][0], made['movies'][0]]
                with falling_back(methods):
                    return finish(made, folder)

            def finish(made, folder):
                output, verified, staged, movies, templates, baseline, source_ids, facts, lined_up, sound_led = (
                    made[key] for key in ('output', 'verified', 'staged', 'movies', 'templates', 'baseline',
                                          'source_ids', 'facts', 'lined_up', 'sound_led'))
                chapters = [] if layered else verified
                if layered:
                    at('Combining chapter sets')
                    progress('Combining chapter sets and nested chapters on the joined timeline…')
                    shifts, bounds = verified
                    windows = [movie.get('trim_window', (Fraction(0), None)) for movie in movies]
                    tools = matroska_chapter_tools()
                    document = joined_edition_document(trees, windows, shifts, bounds)
                    if extension in QUICKTIME_EXTENSIONS:
                        document = plain_chapter_document(document)
                    write_edition_document(output, document, tools, folder)
                    verify_join_output(staged, output, movies, baseline, folder, check_chapters=False,
                                       lined_up=lined_up)
                if extension == '.mkv' and chapters:
                    if tools := matroska_chapter_tools():
                        progress('Keeping each source’s chapter languages, identifiers and flags…')
                        written = join_probe(output)['chapters']
                        write_matroska_chapters(output, joined_chapter_document(
                            chapters, written, sources, source_ids, movies, tools[0]), tools, folder)
                        verify_join_output(staged, output, movies, baseline, folder)
                    else:
                        progress('MKVToolNix is not installed, so chapter languages and identifiers are not kept. '
                                 'Chapter names and times are.')
                if extension == '.mkv' and (tools := matroska_chapter_tools()):
                    at('Keeping language codes')
                    restore_regional_languages(output, sources, templates, baseline, tools)
                if sound_led:
                    at('Lining up the sound at each join point')
                    check_join_sound(output, [facts[number] for number in range(len(sources))], sources)
                at('Reading the HDR10 details')
                hdr_writes, hdr_skip = join_hdr(staged, movies, progress)
                if extension == '.mkv' and hdr_writes:
                    write_join_mkv_hdr(output, hdr_writes, movies, progress)
                if extension in QUICKTIME_EXTENSIONS:
                    at(f'Exporting the verified join to {extension[1:].upper()}')
                    exported = folder / destination.name
                    require_room(folder, 2 * file_bytes(output), f'writing the {extension[1:].upper()} file')
                    job_progress.step('export', size=3 * file_bytes(output), watch=folder)
                    progress(f'Writing and verifying {extension[1:].upper()}…')
                    try:
                        # Setup data that only Joining added comes out again, so the file holds the clips' own
                        # video packets. Where any clip carried its own, all of it stays.
                        added = [movie.get('setup_added', False) for movie in movies]
                        remove_setup = bool(added) and all(added)
                        # The copied SEI messages come out too, unless a clip's packets carry some of their own.
                        own_sei = any(movie.get('own_sei', False) for movie in movies)
                        if remove_setup and own_sei:
                            progress('The keyframes keep a copy of the messages (SEI) from the video\'s setup data, '
                                     'because this video also carries messages of its own and the two cannot be told '
                                     'apart. Pictures are unchanged.')
                        remux(output, exported, progress, apple_hevc=True, remove_added_setup=remove_setup,
                              remove_added_sei=remove_setup and not own_sei, sound_placed_later=sound_led,
                              stream_hdr=False if hdr_skip else None,
                              update_progress=lambda fraction: job_progress.inner(fraction) or print(
                                  f'MEEDYA_PROGRESS={0.70 + 0.29 * fraction:.3f}', flush=True))
                    except (RuntimeError, ValueError):
                        progress('The intermediate MKV passed Joining verification. Choose MKV as the output '
                                 'to keep that timeline and its tracks.')
                        raise
                    # The export has been checked against the joined MKV, which nothing reads again.
                    join_space.release_staged(output, folder, sources)
                    output = exported
                if recording_details.applies(sources[0]) and extension in recording_details.EXACT_OUTPUTS:
                    at('Keeping recording details')
                    keep_recording_details(sources[0], output, progress)
                if extension in QUICKTIME_EXTENSIONS:
                    at('Lining up the sound at each join point')
                    progress('Lining up the sound at each join point and checking it…')
                    sections = [facts[number] for number in range(len(sources))]
                    unlaid = output
                    require_room(folder, file_bytes(output), 'lining up the sound')
                    job_progress.step('layout', size=file_bytes(output), watch=folder)
                    output = (lay_out_join(output, sections, sources, staged, [movie.get('run') for movie in movies])
                              if sound_led
                              else line_up_single_section(output, sections, sources))
                    if output != unlaid:
                        # The laid-out file has been checked against the plain export.
                        join_space.release_staged(unlaid, folder, sources)
                if SHAPE_JOIN:
                    at('Keeping each clip\'s picture shape')
                    progress('Giving each clip its own picture shape in the joined file and checking it…')
                    output = keep_section_shapes(output, staged, movies, folder, extension)
                return output

            number = 1
            while True:
                try:
                    output = attempt(number)
                    break
                except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
                    # A re-compressed start is given up when the joined file cannot be made or checked; a hidden
                    # lead-in when anything about the join with it cannot (4.4). The whole join is made again with
                    # each such section one step down the chain: a re-compressed start to a hidden lead-in where
                    # there is one, then every lead-in to its keyframe start.
                    if isinstance(error, CannotJoin) or exact_starts.LEAD_IN not in methods and not (
                            isinstance(error, ExactJoinFailed) and exact_starts.RECOMPRESS in methods):
                        raise
                    LOG.warning('The join with exact starts could not be made.', exc_info=True)
                    # The space is needed again, and nothing from this attempt is reused.
                    shutil.rmtree(scratch / f'attempt-{number}', ignore_errors=True)
                    cause = error.__cause__ if isinstance(error, ExactJoinFailed) and error.__cause__ else error
                    giving = exact_starts.RECOMPRESS if exact_starts.RECOMPRESS in methods else None
                    for i, method in enumerate(list(methods)):
                        if method == giving or giving is None and method in EXACT_METHODS:
                            tried = choices[i]
                            now = give_way(methods, choices, i)
                            early.append(joined_again_notice(i, sources[i], tried, getattr(cause, 'reason', cause),
                                                             now))
                            progress(early[-1])
                    number += 1
                    again = join_space_estimate(
                        sources, original_movies, trims, methods, choices, extension, layout, reference,
                        forecast_reordered(original_movies, sources, layout))[0]
                    require_room(scratch, again - join_space.PAD, 'making the join again')
                    progress('Joining again with ' + (
                        'those sections starting with a hidden lead-in or at their keyframes…'
                        if exact_starts.LEAD_IN in methods else 'those sections starting at their keyframes…'))
            if any(file_revision(source) != revision for source, revision in zip(originals, revisions)):
                raise ValueError('An input changed during the join. No output was published.')
            hidden = (sum(track['hidden'] for track in picture_edits(output) or ())
                      if extension in QUICKTIME_EXTENSIONS else 0)
            at('Checking what the joined file holds')
            job_progress.step('inventory', size=file_bytes(output))
            agree_to_losses(join_inventory_check(sources[0], original_movies[0], output, *joined_parts),
                            progress, JOIN_INVENTORY_ADVICE if extension != '.mkv' else JOIN_INVENTORY_ADVICE_FOR_MKV,
                            inventory=True)
            # A FLAC track cut out of a longer one states the whole recording's length and checksum: it now states its
            # own (#324, D-155). The sound packets are not touched.
            if any(track.get('codec_name') == 'flac' for movie in original_movies for track in movie['streams']):
                at('Correcting the stated length of FLAC sound')
                for line in flac_streaminfo.correct(tool('ffmpeg'), tool('ffprobe'), output):
                    progress(line)
            if extension in QUICKTIME_EXTENSIONS:
                require_room(scratch, file_bytes(output), 'arranging the file for web use')
                job_progress.step('web', size=file_bytes(output), watch=scratch)
            if not staged:
                optimise_layout(output, progress, job_progress.inner if extension in QUICKTIME_EXTENSIONS else None)
            # What a caller needs from the cut: where each section really began and ended.
            cut_facts = {'sections': [{'seen': joined_parts[1].get('cut_seen'), 'until': joined_parts[1].get('cut_until')}],
                         'methods': list(methods), 'notes': list(early), 'destination': destination}
            # A request to stop waits while the file is put under its name.
            with job_control.unstoppable():
                library.publish_file(output, destination)
        if not staged:
            print('MEEDYA_PROGRESS=1.000', flush=True)
        progress(f'Joined and verified {len(sources)} clip(s): {destination}')
        for line in early:
            progress(line)
        if summary := failed_starts_summary(asked, methods, plan['choices']):
            progress(summary)
            print(f'MEEDYA_JOIN_WARNING={summary}', flush=True)
        if hidden:
            progress(hidden_join_notice(hidden))
        return cut_facts
    except Exception as error:
        report_failure(stage_name, error)
        raise SystemExit(1)
    finally:
        if not nested:
            job_progress.end()
        set_shape_join(False)
        television.close()
        if nested:
            detail_approval.clear()
            detail_approval.update(outer)
            job_control.watch(outer_watch)
        else:
            detail_approval.update(predicted=None, movie=None, container=None, shown=False, named=False, join=False,
                                   last_line=None)
            close_run_log(handler)


METADATA_FIELDS = {
    'title': 'File title', 'date': 'Release date', 'plot': 'Description', 'genres': 'Genres',
    'director': 'Director', 'studio': 'Studio', 'cast': 'Cast', 'screenwriters': 'Writers',
    'producers': 'Producers', 'certification': 'Library rating label',
    'artist': 'Artist', 'composer': 'Composer', 'copyright': 'Copyright', 'comment': 'Comment',
}
EPISODE_METADATA_FIELDS = {'show': 'Show title', 'season': 'Season', 'episode': 'Episode', 'network': 'Network'}
METADATA_LIST_FIELDS = {'genres', 'cast', 'screenwriters', 'producers'}


TRACK_PROPERTY_LABELS = {
    'language': 'Language code', 'enabled': 'Enabled', 'default': 'Default track', 'forced': 'Forced display',
    'hearing_impaired': 'Hearing impaired', 'visual_impaired': 'Visual impaired',
    'descriptions': 'Text descriptions', 'comment': 'Commentary', 'original': 'Original language',
    'main': 'Main program content', 'auxiliary': 'Auxiliary content', 'describes_video': 'Describes video',
    'dialogue': 'Enhances speech intelligibility', 'dubbed': 'Dubbed translation',
    'voice_over': 'Voice-over translation', 'translated': 'Language translation',
    'transcribes': 'Transcribes dialogue', 'describes_sound': 'Describes music and sound',
    'forced_only': 'Forced subtitles only (media tag)', 'group': 'Alternate group',
    'volume': 'Track volume (dB)', 'fallback': 'Audio fallback', 'subtitles': 'Associated subtitles',
    'track_description': 'Track description', 'track_comment': 'Track comment',
}


# Read native editable track fields and preserve the relationship between UI rows and container IDs.
def track_editor_state(path, movie, tracks):
    tracks = [track for track in tracks if track['editable']]
    matroska = path.suffix.lower() == '.mkv'
    streams = {str(stream['index']): stream for stream in movie['streams']}
    extended = {} if matroska else source_title_languages(path, movie)
    if matroska:
        identify = tool('mkvmerge')
        native = library.mkv_track_properties(path, identify)
        extract = tool('mkvextract')
        mkv_text = library.matroska_track_text(library.matroska_tags(path, extract))
        media = [stream for stream in movie['streams']
                 if stream['codec_type'] != 'attachment' and not stream.get('disposition', {}).get('attached_pic')]
        types = {'video': 'video', 'audio': 'audio', 'subtitles': 'subtitle', 'buttons': 'data'}
        if [types.get(item['type']) for item in native] != [stream['codec_type'] for stream in media]:
            raise ValueError('Could not match Matroska tracks for editing.')
        keys = {str(stream['index']): index for index, stream in enumerate(media)}
    else:
        identify, extract, mkv_text = None, None, {}
        native = library.mp4_track_properties(path)
        keys = {key: int(streams[key]['id'], 0) for key in (track['id'] for track in tracks)}
    track_ids = {native_id: key for key, native_id in keys.items()}
    for track in tracks:
        key = track['id']
        stream = streams[key]
        kind = track['mediaKind']
        language = extended.get(stream['index']) or user_tags(stream).get('language') or 'und'
        props = {'language': language}
        if matroska:
            values = native[keys[key]]['properties']
            props['language'] = values.get('language_ietf') or values.get('language') or language
            props.update({flag: bool(values.get(name, flag in {'default', 'enabled'}))
                          for flag, name in library.MKV_EDITABLE_FLAGS.items()
                          if flag not in {'forced', 'descriptions'} or kind == 'subtitle'})
            for field, name in library.MKV_TRACK_TEXT_TAGS.items():
                candidates = mkv_text.get((values['uid'], name), [])
                if len(candidates) <= 1:
                    props[field] = candidates[0][1].findtext('String', '') if candidates else ''
        else:
            values = native[keys[key]]
            props.update(enabled=values['enabled'], group=str(values['group']))
            allowed = ['main', 'auxiliary', 'original']
            if kind == 'audio':
                allowed += ['describes_video', 'dialogue', 'dubbed', 'voice_over', 'translated']
                gain = values['volume'] / 256
                props['volume'] = f'{20 * math.log10(gain):.4f}'.rstrip('0').rstrip('.') if gain > 0 else '-inf'
                for label, atom in library.MP4_EDITABLE_REFERENCES.items():
                    refs = [data for name, data in values['references'] if name == atom]
                    if not refs or len(refs) == 1 and len(refs[0]) == 4 and int.from_bytes(refs[0], 'big') in track_ids:
                        props[label] = track_ids[int.from_bytes(refs[0], 'big')] if refs else ''
            if kind == 'subtitle':
                allowed += ['transcribes', 'describes_sound', 'forced_only']
            for label in allowed:
                tag = library.MP4_EDITABLE_CHARACTERISTICS[label]
                props[label] = tag in values['tags'] or (label == 'original'
                               and library.LEGACY_ORIGINAL_TRACK_TAG in values['tags'])
        track['options'] = [{'id': key, 'label': TRACK_PROPERTY_LABELS[key],
                             'kind': 'flag' if isinstance(value, bool) else
                             'reference' if key in library.MP4_EDITABLE_REFERENCES else 'text',
                             'value': ('1' if value else '0') if isinstance(value, bool) else value}
                            for key, value in props.items()]
    return keys, native, identify, extract


# Matroska can report the ISO 639-2 bibliographic spelling for a legacy field.
ISO_639_TERMINOLOGIC = dict(recording_details.SAME_LANGUAGE)


# Validate a language tag and derive the ISO code needed for native headers. A track and a chapter accept exactly the
# same tags (D-125): a BCP 47 tag whose parts are all in the IANA registry, or a plain ISO 639-2 code such as fre.
def editor_language(value):
    import language_tags
    value = value.strip() if isinstance(value, str) else value
    if isinstance(value, str) and re.fullmatch(r'[A-Za-z]{3}', value) and language_tags.is_iso_639_2(value):
        return value, language_tags.to_terminologic(value)
    try:
        tag = language_tags.canonical(value)
    except ValueError as error:
        raise ValueError(f'{error} Examples: eng, en-US, zh-Hant-TW or und.') from None
    return tag, language_tags.legacy_code(tag, 'terminologic')


# Validate typed changes, then create a readback check for the staged file.
def prepare_track_property_edits(document, requested, state):
    by_id = {track['id']: track for track in document['tracks'] if track.get('editable', True)}
    keys, native, identify, extract = state
    current = {key: {option['id']: option['value'] for option in track['options']} for key, track in by_id.items()}
    final = deepcopy(current)
    changes = {}
    for track_id, values in requested.items():
        if track_id not in current or not isinstance(values, dict):
            raise ValueError('Select a track shown in the editor.')
        change = {}
        for key, value in values.items():
            if key not in current[track_id] or not isinstance(value, str):
                raise ValueError('Only track properties shown in the editor may be changed.')
            value = value.strip()
            if value == current[track_id][key]:
                continue
            kind = next(option['kind'] for option in by_id[track_id]['options'] if option['id'] == key)
            if kind == 'flag':
                if value not in {'0', '1'}:
                    raise ValueError('Track flags must be on or off.')
                parsed = value == '1'
            elif key == 'language':
                parsed = editor_language(value)
            elif key in library.MKV_TRACK_TEXT_TAGS:
                if any(ord(char) < 32 and char not in '\r\n\t' for char in value):
                    raise ValueError('Track tags cannot include control characters.')
                parsed = native[keys[track_id]]['properties']['uid'], value
            elif key == 'group':
                if not re.fullmatch(r'[0-9]{1,5}', value) or int(value) > 32767:
                    raise ValueError('Enter an alternate group between 0 and 32767.')
                parsed = int(value)
                value = str(parsed)
            elif key == 'volume':
                if value == '-inf':
                    parsed = 0
                else:
                    db = float(value)
                    if not math.isfinite(db) or not -48 <= db <= 6.02:
                        raise ValueError('Enter a volume from −48 to +6.02 dB, or -inf to mute.')
                    parsed = round(256 * 10 ** (db / 20))
            else:
                target_kind = 'audio' if key == 'fallback' else 'subtitle'
                if value and (value == track_id or by_id.get(value, {}).get('mediaKind') != target_kind):
                    raise ValueError('Choose a different track of the appropriate type.')
                parsed = keys[value] if value else None
            final[track_id][key] = value
            change[key] = parsed
        if change:
            changes[int(track_id)] = change

    for kind in ('video', 'audio'):
        candidates = [key for key, track in by_id.items() if track['mediaKind'] == kind]
        if (any(current[key].get('enabled') == '1' for key in candidates)
                and not any(final[key].get('enabled') == '1' for key in candidates)):
            raise ValueError(f'Keep at least one {kind} track enabled.')
    for key, values in final.items():
        target = values.get('fallback')
        edits = changes.get(int(key), {})
        if 'group' in edits and edits['group'] and any(
                item.get('group') == values['group'] and by_id[other]['mediaKind'] != by_id[key]['mediaKind']
                for other, item in final.items()):
            raise ValueError('An alternate group must contain tracks of the same media type.')
        if target and ({'fallback', 'language', 'group', 'enabled'} & edits.keys()
                       or {'language', 'group', 'enabled'} & changes.get(int(target), {}).keys()):
            other = final[target]
            if values.get('group', '0') == '0' or values['group'] != other['group']:
                raise ValueError('Audio fallback tracks must share a nonzero alternate group.')
            source_lang, target_lang = (editor_language(item['language'])[1] for item in (values, other))
            if source_lang != target_lang or by_id[key]['codec'] == by_id[target]['codec']:
                raise ValueError('Choose a fallback with the same language and a different codec.')
        if 'fallback' not in edits:
            continue
        seen = {key}
        while target:
            if target in seen:
                raise ValueError('Audio fallback links cannot form a loop.')
            seen.add(target)
            target = final[target].get('fallback')

    # Validate native properties on the staged output before allowing publication.
    def verify(path):
        if identify:
            output = library.mkv_track_properties(path, identify)
            if len(output) != len(native):
                raise ValueError('Matroska track count changed.')
            written_text = library.matroska_track_text(library.matroska_tags(path, extract))
            for key, index in keys.items():
                before, after = (item[index]['properties'] for item in (native, output))
                edits = changes.get(int(key), {})
                for flag, name in library.MKV_EDITABLE_FLAGS.items():
                    expected = edits.get(flag, before.get(name, flag in {'default', 'enabled'}))
                    if after.get(name, flag in {'default', 'enabled'}) != expected:
                        raise ValueError(f'Matroska {flag} flag readback failed.')
                for field, name in library.MKV_TRACK_TEXT_TAGS.items():
                    if field in edits:
                        uid, expected = edits[field]
                        actual_text = [simple.findtext('String') for _, simple in written_text.get((uid, name), [])]
                        if actual_text != ([expected] if expected else []):
                            raise ValueError('Matroska track tag readback failed.')
                for field in ('language', 'language_ietf'):
                    actual = after.get(field)
                    if 'language' in edits:
                        if not actual:
                            raise ValueError('Matroska language readback failed.')
                        requested, legacy = edits['language']
                        actual_code, actual_legacy = editor_language(actual)
                        if actual_legacy != legacy or (
                                field == 'language_ietf'
                                and actual_code.partition('-')[2].casefold() != requested.partition('-')[2].casefold()):
                            raise ValueError('Matroska language readback failed.')
                    elif before.get(field) != actual:
                        raise ValueError('An unedited Matroska language changed.')
        else:
            output = library.mp4_track_properties(path)
            expected = deepcopy(native)
            for key, edits in changes.items():
                track = expected[keys[str(key)]]
                for field, value in edits.items():
                    if field in {'enabled', 'group', 'volume'}:
                        track[field] = value
                    elif field == 'language':
                        language, legacy = value
                        media = bytearray(dict(track['language_boxes'])[b'mdhd'])
                        packed = sum((ord(char) - 96) << shift for char, shift in zip(legacy, (10, 5, 0)))
                        offset = 32 if media[0] else 20
                        media[offset:offset + 2] = packed.to_bytes(2, 'big')
                        track['language_boxes'] = [(b'mdhd', bytes(media)),
                                                   (b'elng', bytes(4) + language.encode('ascii') + b'\0')]
                    elif field in library.MP4_EDITABLE_CHARACTERISTICS:
                        tags = track['tags']
                        tag = library.MP4_EDITABLE_CHARACTERISTICS[field]
                        tags.discard(tag)
                        if field == 'original':
                            tags.discard(library.LEGACY_ORIGINAL_TRACK_TAG)
                        if value:
                            tags.add(tag)
                    else:
                        atom = library.MP4_EDITABLE_REFERENCES[field]
                        refs = track['references']
                        refs[:] = [(key, data) for key, data in refs if key != atom]
                        if value is not None:
                            refs.append((atom, value.to_bytes(4, 'big')))
            if output != expected:
                raise ValueError('MP4 track flags, language, tags or references did not verify.')
    return changes, verify


# Describe editable fields and visible tracks, including protected technical tracks.
def metadata_editor_document(source, movie, record):
    labels = dict(METADATA_FIELDS)
    if record['type'] == 'episode':
        labels.update(EPISODE_METADATA_FIELDS)
    fields = []
    for key, label in labels.items():
        value = record.get(key)
        if isinstance(value, list):
            value = '\n'.join(value)
        fields.append({'id': key, 'label': label, 'value': '' if value is None else str(value),
                       'multiline': key in METADATA_LIST_FIELDS or key == 'plot'})
    if any(stream['codec_type'] == 'video' and stream.get('width') and stream.get('height')
           and not stream.get('disposition', {}).get('attached_pic') for stream in movie['streams']):
        resolution = library.dimensions(movie)
        automatic = library.video_quality_code({}, resolution)
        current = record.get('video_quality_tag', 'automatic')
        if source.suffix.lower() not in ({'.mkv'} | plain_copy.TELEVISION):
            native = library.read_apple_tags(source).get(b'hdvd')
            if type(native) is int and 0 <= native <= 255:
                current = record['video_quality_tag'] = native
        choices = [{'id': 'automatic', 'label': f'Automatic ({library.VIDEO_QUALITY_TAGS[automatic]})'},
                   {'id': 'none', 'label': 'No tag'}]
        choices.extend({'id': str(code), 'label': label} for code, label in library.VIDEO_QUALITY_TAGS.items())
        if type(current) is int and current not in library.VIDEO_QUALITY_TAGS:
            choices.append({'id': str(current), 'label': f'Existing value ({current})'})
        fields.insert(1, {'id': 'video_quality_tag', 'label': 'Video quality tag',
                          'value': 'none' if current is None else str(current), 'multiline': False,
                          'choices': choices})
    chapters = chapter_index_streams(source, movie)
    tracks = []
    for stream in movie['streams']:
        kind = stream['codec_type']
        caption = stream.get('codec_tag_string') in {'c608', 'c708'}
        cover = bool(stream.get('disposition', {}).get('attached_pic'))
        chapter = stream['index'] in chapters
        editable = (not (cover or chapter) and (kind in {'video', 'audio', 'subtitle'} or caption)
                    and source.suffix.lower() not in plain_copy.TELEVISION)
        tags = user_tags(stream)
        name = (tags.get('title') or tags.get('filename') if source.suffix.lower() == '.mkv'
                else tags.get('name') or tags.get('handler_name'))
        label = 'Cover Art' if cover else 'Chapter Data' if chapter else 'Caption' if caption else kind.title()
        tracks.append({'id': str(stream['index']), 'title': name or '', 'codec': stream.get('codec_name', ''),
                       'mediaKind': 'subtitle' if caption else kind, 'options': [], 'editable': editable,
                       'label': f'Track {stream["index"] + 1} · {label} · '
                                f'{stream.get("codec_name", "unknown")} · {tags.get("language", "und")}'})
    document = {'revision': list(file_revision(source)), 'kind': record['type'], 'fields': fields, 'tracks': tracks}
    if source.suffix.lower() in plain_copy.TELEVISION:
        document['readOnlyReason'] = TELEVISION_READ_ONLY
    return document


# Why Metadata shows a television recording and does not change it (P37, D-045).
TELEVISION_READ_ONLY = ('A television recording (a transport stream) is shown as it is and cannot be edited or tagged '
                        'in place. Save it as MKV, MP4 or MOV from Remuxing, then open that file here.')


# Verify descriptive and track edits before packaging or replacing the source.
def save_metadata_editor(source, record, document, changes, log_path, matroska_tools, state=None):
    if changes.get('revision') != document['revision']:
        raise ValueError('The source changed while editing. Close the editor and reopen the file.')
    field_values = {field['id']: field['value'] for field in document['fields']}
    original_titles = {track['id']: track['title'] for track in document['tracks'] if track['editable']}
    edited_fields = set()
    for key, value in changes['fields'].items():
        if key not in field_values or not isinstance(value, str) or '\0' in value:
            raise ValueError('Only the fields shown in the editor may be changed.')
        if value == field_values[key]:
            continue
        value = value.strip()
        if key == 'video_quality_tag':
            if value == 'automatic':
                record.pop(key, None)
            elif value == 'none':
                record[key] = None
            elif value in {str(code) for code in library.VIDEO_QUALITY_TAGS}:
                record[key] = int(value)
            else:
                raise ValueError('Choose a supported video quality tag.')
            edited_fields.add(key)
            continue
        if key in {'title', 'show'} and not value:
            raise ValueError('Enter a nonempty title.')
        if key in {'season', 'episode'}:
            if not re.fullmatch(r'[0-9]{1,4}', value):
                raise ValueError('Season and episode numbers must be between 0 and 9999.')
            value = int(value)
        elif key in METADATA_LIST_FIELDS:
            value = [entry.strip() for entry in value.splitlines() if entry.strip()]
        record[key] = value
        edited_fields.add(key)

    track_names = {}
    for key, value in changes['tracks'].items():
        if key not in original_titles or not isinstance(value, str) or '\0' in value:
            raise ValueError('Only the track titles shown in the editor may be changed.')
        if value != original_titles[key]:
            value = value.strip()
            if not value or '\n' in value or '\r' in value:
                raise ValueError('Enter a nonempty, single-line track title.')
            track_names[int(key)] = value
    requested = changes.get('trackProperties', {})
    track_properties, verify_properties = prepare_track_property_edits(document, requested, state) if requested else ({}, None)
    if not edited_fields and not track_names and not track_properties:
        raise ValueError('Change a metadata field or track property before saving.')

    replace_original = changes.get('replaceOriginal') is True
    if replace_original and not can_replace_source(source):
        raise ValueError('This file is not eligible for replacement. Save a tagged copy instead.')
    # D-122: the setting decides. On: the saved file is web-optimised, a full rewrite if need be (after the room check).
    # Off: a fast-start file stays so (the index edit keeps it), anything else keeps its layout.
    faststart = None
    if not matroska_tools:
        faststart = layout_step(keep_fast_start=library.movie_layout(source)['fast_start'])
    revision = tuple(document['revision'])
    if file_revision(source) != revision:
        raise ValueError('The source changed while editing. Close the editor and reopen the file.')

    # Stage the requested metadata edits, selecting artwork only for a separate package.
    def write(output):
        progress('Writing and verifying the edited metadata…')
        artwork = None if replace_original else library.local_artwork(source)
        return library.package(source, output, record, probe, artwork, faststart=faststart,
                               matroska_tools=matroska_tools, track_names=track_names, edited_fields=edited_fields,
                               track_properties=track_properties, verify_track_properties=verify_properties,
                               media_only=replace_original)

    leftovers.tidy(source.parent if replace_original else Path(changes['destination']), progress)
    if replace_original:
        with job_progress.writing('Writing and checking the edited file', source, source.parent, '.meedya-metadata-'), \
                job_control.staging('.meedya-metadata-', source.parent) as folder:
            staged = Path(folder) / 'edited'
            write(staged)
            trash_original_and_publish(staged / source.name, source, revision)
        progress(f'Replaced {source.name}. The original is in Trash.')
        return

    destination = Path(changes['destination'])
    if not destination.is_absolute() or not destination.is_dir():
        raise ValueError('Choose an existing destination folder.')
    output = destination / (source.stem + ' - library package')
    with job_progress.writing('Writing and checking the library package', source, destination, output.name):
        res = write(output)
    progress(f'Saved tagged copy and sidecars: {output}')
    confirm_completion('Library package saved', f'{res["quality"]} · {res["width"]} × {res["height"]}\n{output}',
                       output, log_path)


# Route inspect, local edit or catalog lookup requests and keep diagnostics scoped to the job.
def run_metadata_job(path, mode="--metadata", edits=None):
    log_path, handler = start_run_log()
    try:
        progress(f'Run log: {log_path}')
        source = Path(path).expanduser().absolute()
        if source.suffix.lower() not in JOIN_INPUTS or not source.is_file():
            raise ValueError('Choose an existing MKV, MP4, M4V or MOV file, or a television recording (TS, M2TS, MTS).')
        if source.suffix.lower() in plain_copy.TELEVISION and mode != '--metadata-inspect':
            raise ValueError(TELEVISION_READ_ONLY)
        progress(f'Reading metadata: {source.name}')
        if mode == '--metadata':
            library_ui(source, log_path, metadata_only=True)
        else:
            replace_allowed = can_replace_source(source)
            if mode == '--metadata-edit' and edits.get('replaceOriginal') is True and not replace_allowed:
                raise ValueError('This file is not eligible for replacement. Save a tagged copy instead.')
            source = source.resolve(strict=True)
            matroska = matroska_package_tools() if source.suffix.lower() == '.mkv' else None
            movie = probe(source)
            record = library.from_embedded(source, lambda _: movie, matroska[1] if matroska else None)
            if record['type'] == 'episode':
                apply_filename_episode(record, library.episode_from_filename(source))
            document = metadata_editor_document(source, movie, record)
            document['replaceAllowed'] = replace_allowed and 'readOnlyReason' not in document
            # A television recording has no editable tracks, so there is nothing to read the state of.
            state = None if 'readOnlyReason' in document else track_editor_state(source, movie, document['tracks'])
            if mode == '--metadata-inspect':
                print('MEEDYA_METADATA=' + json.dumps(document), flush=True)
            else:
                save_metadata_editor(source, record, document, edits, log_path, matroska, state)
    except Exception as error:
        report_failure('Looking up metadata or saving tags', error)
        raise SystemExit(1)
    finally:
        close_run_log(handler)


# The chapter editor's commands (docs/plans/chapter-editor-and-release-items.md, packages C1 to C5): JSON in, one
# MEEDYA_CHAPTERS= line out. A failure is a plain message on standard error and exit status 1.
def chapter_tools():
    tools = {'ffprobe': tool('ffprobe'), 'ffmpeg': tool('ffmpeg')}
    for name in ('mkvextract', 'mkvpropedit', 'mkvmerge'):
        tools[name] = mkv_tool_path(name)
    return tools


def check_language_tag(tag):
    """The answer to --check-language for one typed tag (D-123): valid or not, the stored form, the tag in words, the
    old three-letter codes, and the plain reason when it is not valid."""
    import language_tags
    reason = language_tags.problem(tag)
    if reason:
        return {'valid': False, 'reason': reason}
    parts = language_tags.parts(tag)
    return {'valid': True, 'tag': parts['tag'], 'name': parts['name'], 'legacyCode': language_tags.legacy_code(tag),
            'mp4Code': language_tags.legacy_code(tag, 'terminologic'),
            'script': (parts['script'] or {}).get('subtag', ''), 'region': (parts['region'] or {}).get('subtag', ''),
            'variants': [item['subtag'] for item in parts['variants']]}


def run_chapter_command(mode, argument):
    if mode == '--language-tags':   # no tools needed: the app asks once per run for the picker's lists
        import language_tags
        print('MEEDYA_CHAPTERS=' + json.dumps(language_tags.lists(), ensure_ascii=False), flush=True)
        return
    if mode == '--check-language':
        print('MEEDYA_CHAPTERS=' + json.dumps(check_language_tag(argument), ensure_ascii=False), flush=True)
        return
    tools = chapter_tools()
    if mode == '--save-chapters':
        job = json.loads(argument)
        if not isinstance(job, dict):
            raise ValueError('The chapter job is not in the expected form.')
        result = save_chapters(job, tools)
    elif mode == '--read-chapters':
        if tools['mkvextract'] is None and Path(argument).suffix.lower() in chapter_files.MATROSKA:
            raise ValueError('MKVToolNix is needed to read the chapters of an MKV file.')
        result = chapter_files.inspect_job(argument, tools)
    else:
        job = json.loads(argument)
        if not isinstance(job, dict):
            raise ValueError('The chapter job is not in the expected form.')
        job['tools'] = tools   # never the caller's: the worker runs only the tools it found itself
        runners = {'--check-chapters': lambda: chapter_files.check_job(job, tools),
                   '--chapter-picture': lambda: chapter_files.picture_job(job, tools),
                   '--chapter-bars': lambda: chapter_files.bars_job(job),
                   '--import-chapters': lambda: chapter_files.import_job(job),
                   '--export-chapters': lambda: chapter_files.export_job(job),
                   '--modify-chapters': lambda: chapter_files.modify_job(job)}
        result = runners[mode]()
    print('MEEDYA_CHAPTERS=' + json.dumps(result), flush=True)


CHAPTER_COMMANDS = ('--read-chapters', '--check-chapters', '--import-chapters', '--export-chapters',
                    '--modify-chapters', '--save-chapters', '--language-tags', '--check-language', '--chapter-picture',
                    '--chapter-bars')


# Replace a file with a copy that has the edited chapters (plan section 6.4). The person has agreed to the original
# going to the Trash (job['replaceOriginal']); the original is never written to, only replaced after every check.
def save_chapters(job, tools):
    source = Path(job['source']).expanduser().absolute()
    if job.get('replaceOriginal') is not True:
        raise ValueError('Saving chapters replaces the file. Ask the person first, then send replaceOriginal.')
    if source.suffix.lower() not in chapter_files.EDITABLE or not source.is_file():
        raise ValueError('Choose an existing MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC or Ogg file.')
    if not can_replace_source(source):
        raise ValueError('This file is not eligible for replacement (it is a link, has several names, or is read-only).')
    revision = tuple(job.get('revision') or ())
    if file_revision(source) != revision:
        raise ValueError('The file changed while it was open in the editor. Close the editor and open the file again.')
    job['source'] = str(source)
    document, info, kind = chapter_save.prepare(job, tools)
    job_control.sweep_staging('.meedya-chapters-', source.parent)
    leftovers.tidy(source.parent, progress)
    with job_progress.writing('Writing and checking the new chapters', source, source.parent, '.meedya-chapters-', 1), \
            job_control.staging('.meedya-chapters-', source.parent) as folder:
        staged = chapter_save.stage(source, Path(folder), document, kind, tools, progress)
        library.copy_file_attributes(source, staged)
        with job_control.unstoppable():
            trash_original_and_publish(staged, source, revision)
            job_control.commit()
    progress(f'Saved the chapters of {source.name}. The original is in the Trash.')
    return {'saved': str(source), 'revision': chapter_save.revision(source)}


# Read worker settings from standard input and route the requested operation.
def dispatch():
    global tvdb_credentials, tmdb_credential, imdb_directory, RUN_TOKEN
    settings = {}
    if sys.argv[1:2] == ['--settings-input']:
        del sys.argv[1]
        settings = json.load(sys.stdin)
        tvdb_credentials = (settings['key'].strip(), settings['pin'].strip())
        tmdb_credential = settings.get('tmdb', '').strip()
        imdb_directory = settings.get('imdbDirectory', '').strip()
        RUN_TOKEN = str(settings.get('runToken') or '') or None
    # What the app showed about the file the Advanced workflow is opened on.
    if len(sys.argv) == 2 and not sys.argv[1].startswith('--') and settings.get('auroShown'):
        shown = json.loads(settings['auroShown'])
        note_shown_auro(sys.argv[1], shown.get('detected'), shown.get('unchecked'), shown.get('unexamined'))
    batch = sys.argv[1:2] == ['--batch']
    if batch:
        del sys.argv[1]
    if sys.argv[1:2] in (['--job'], ['--join'], ['--join-check'], ['--auro-detect'], ['--save-chapters'],
                         ['--metadata-edit']):
        job_control.enable()
    if len(sys.argv) == 3 and sys.argv[1] == '--job':
        run_native_job(json.loads(sys.argv[2]), batch=batch)
    elif sys.argv[1:] == ['--leftovers']:
        leftovers.at_start(progress)
    elif len(sys.argv) == 3 and sys.argv[1] == '--leftover-trash':
        item = leftovers.move_to_trash(sys.argv[2], trash_path)
        progress(f'Moved to the Trash: {leftovers.words(item)}.')
    elif sys.argv[1:] == ['--setup-tools']:
        if not check_dependencies():
            progress('FFmpeg setup was cancelled.')
            raise SystemExit(1)
        report_ffmpeg_choice()
        for name, setup in (('MKVToolNix', setup_mkvtoolnix), ('MediaInfo', setup_mediainfo)):
            try:
                setup()
            except (OSError, RuntimeError) as error:
                progress(f'{name} setup did not complete: {error}')
    elif len(sys.argv) == 3 and sys.argv[1] == '--properties':
        run_properties(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] in {'--metadata', '--metadata-inspect', '--metadata-edit'}:
        edits = json.loads(settings['metadataEdits']) if sys.argv[1] == '--metadata-edit' else None
        run_metadata_job(sys.argv[2], sys.argv[1], edits)
    elif len(sys.argv) == 3 and sys.argv[1] in CHAPTER_COMMANDS:
        try:
            run_chapter_command(sys.argv[1], sys.argv[2])
        except (ValueError, RuntimeError, OSError, LookupError, TypeError, ArithmeticError, AttributeError,
                UnicodeError) as error:
            # One plain line: a line break in the text (a chapter name can hold one) must not forge a reply line.
            text = ' '.join(''.join(c if c.isprintable() else ' ' for c in str(error)).split())
            print(f'Chapters: {text[:2000]}' if text else 'Chapters: the request could not be read.',
                  file=sys.stderr, flush=True)
            raise SystemExit(1)
    elif len(sys.argv) == 3 and sys.argv[1] == '--join':
        run_join_job(json.loads(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == '--join-check':
        run_join_check(json.loads(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == '--auro-tracks':
        print(json.dumps(auro_track_list(listed_in_time(sys.argv[2]))))
    elif len(sys.argv) == 3 and sys.argv[1] == '--auro-detect':
        print(json.dumps(auro_detection_list(Path(sys.argv[2]))))
    elif len(sys.argv) == 3 and sys.argv[1] in ('--inspect', '--queue-inspect'):
        info = queue_inspection(listed_in_time(sys.argv[2]), sys.argv[2])
        print(json.dumps(info if sys.argv[1] == '--queue-inspect' else info['capabilities']))
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else None)



if __name__ == '__main__':
    try:
        try:
            dispatch()
        finally:
            if sys.argv[1:2] in (['--job'], ['--join'], ['--join-check'], ['--auro-detect'], ['--save-chapters']):
                job_control.finish()
    except job_control.Cancelled:
        print('Stopped at your request. Nothing was saved.', flush=True)
        raise SystemExit(job_control.STOPPED)
    except Exception as error:
        reading = sys.argv[1:2] in (['--inspect'], ['--queue-inspect'], ['--auro-tracks'], ['--auro-detect'])
        operation = 'Inspecting the input file' if reading else 'Starting the worker'
        try:
            log_path, handler = start_run_log()
        except OSError:
            report_failure(operation, error)
        else:
            try:
                print(f'Run log: {log_path}', file=sys.stderr, flush=True)
                report_failure(operation, error)
            finally:
                close_run_log(handler)
        raise SystemExit(1)
