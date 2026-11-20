#!/usr/bin/python3
"""Local macOS GUI for verified remuxing and audio companions."""
from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
import logging
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import flac_removal
import library_metadata as library
import trickplay

LOG = logging.getLogger('MacRemuxHelper')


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
    return Path(name), handler


def progress(message):
    LOG.info('%s', message)
    print(message, flush=True)


def find_tool(name, directories):
    for directory in directories:
        path = Path(directory, name)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def tool(name):
    directories = ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin')
    if name in {'ffmpeg', 'ffprobe', 'qt-faststart'}:
        directories = ('/opt/homebrew/opt/ffmpeg-full/bin', '/usr/local/opt/ffmpeg-full/bin',
                       *directories, '/opt/homebrew/opt/ffmpeg/bin', '/usr/local/opt/ffmpeg/bin')
    path = find_tool(name, directories)
    if path is None:
        raise RuntimeError(f'{name} was not found.')
    return path


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'{Path(args[0]).name} failed.')
    return result.stdout


def probe(path):
    return json.loads(run(tool('ffprobe'), '-v', 'error', '-show_streams',
                          '-show_stream_groups', '-show_chapters', '-show_format',
                          '-show_data_hash', 'sha256', '-of', 'json', str(path)))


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
            if process.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().strip() or 'Packet verification failed.')
    return {index: digest.hexdigest() for index, digest in hashes.items()}


def decoded_pcm_hash(path, index, codec='pcm_s32le', audio_filter=None, decoder=None):
    filters = ('-af', audio_filter) if audio_filter else ()
    decoder_option = (f'-c:{index}', decoder) if decoder else ()
    digest = run(tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', *decoder_option, '-i', str(path),
                 '-map', f'0:{index}', *filters, '-c:a', codec, '-f', 'hash', '-hash', 'sha256', '-').strip()
    if not digest.startswith('SHA256=') or digest == f'SHA256={hashlib.sha256().hexdigest()}':
        raise ValueError(f'No decoded PCM could be verified for track {index + 1}.')
    return digest


def user_tags(data):
    generated = {'encoder', 'duration', 'bps', 'number_of_frames', 'number_of_bytes',
                 '_statistics_writing_app', '_statistics_writing_date_utc', '_statistics_tags',
                 'major_brand', 'minor_version', 'compatible_brands'}
    return {k.lower(): v for k, v in data.get('tags', {}).items() if k.lower() not in generated}


def significant_side_data(stream):
    return [item for item in stream.get('side_data_list', [])
            if item != {'side_data_type': 'Audio Service Type', 'service_type': 0}]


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


def verify_metadata(before, after):
    old, new = before['streams'], after['streams']
    if len(old) != len(new):
        raise RuntimeError(f'Track count changed. Expected {len(old)} media tracks and found {len(new)}.')
    properties = ('codec_name', 'codec_type', 'width', 'height', 'sample_aspect_ratio',
                  'pix_fmt', 'sample_rate', 'channels', 'channel_layout', 'bits_per_raw_sample',
                  'color_space', 'color_transfer', 'color_primaries', 'color_range')
    for source, output in zip(old, new):
        prefix = f'Track {source["index"] + 1}'
        if significant_side_data(source) != significant_side_data(output):
            raise RuntimeError(f'{prefix} changed its side data list.')
        for field in properties + ('disposition',):
            if source.get(field) != output.get(field):
                raise RuntimeError(f'{prefix} changed its {field.replace("_", " ")}.')
        tags = user_tags(output)
        for name, value in user_tags(source).items():
            if tags.get(name) == value or (name == 'title' and tags.get('handler_name') == value):
                continue
            if (name == 'creation_time' and tags.get('source_creation_time') == value
                    and 'matroska' in after['format']['format_name'].split(',')):
                continue
            if name == 'language' and value == 'und' and name not in tags:
                continue
            raise RuntimeError(f'{prefix} lost or changed its {name} tag.')
    output_tags = user_tags(after['format'])
    for key, value in user_tags(before['format']).items():
        written = output_tags.get(key)
        # MP4 may report the same creation time from both the movie header and mdta.
        if key == 'creation_time' and written and all(part == value for part in written.split(';')):
            continue
        if written != value:
            raise RuntimeError(f'File metadata field {key} did not survive.')
    chapters = before.get('chapters', []), after.get('chapters', [])
    if len(chapters[0]) != len(chapters[1]):
        raise RuntimeError('Chapter count changed.')
    for source, output in zip(*chapters):
        if user_tags(source) != user_tags(output) or any(
                abs(float(source[k]) - float(output[k])) > 0.002 for k in ('start_time', 'end_time')):
            raise RuntimeError('Chapter timing or metadata changed.')
    return new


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


def check_mux_compatibility(movie, extension):
    if extension == '.mp4':
        unsupported = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle', 'dvb_teletext',
                       'ass', 'ssa', 'subrip'}
        blockers = [s for s in movie['streams'] if s.get('codec_name') in unsupported
                    or s['codec_type'] == 'attachment']
        if blockers:
            names = ', '.join(f'{s["index"]+1} ({s.get("codec_name", s["codec_type"])})' for s in blockers)
            raise RuntimeError(f'MP4 needs subtitle conversion or a sidecar for these tracks: {names}. '
                               'Use MKV to keep them here.')
        if any(s.get('codec_name') == 'mlp' for s in movie['streams']):
            raise RuntimeError('This file contains MLP. Use MKV to retain it.')


def verify_contiguous_audio(path, stream):
    command = (tool('ffprobe'), '-v', 'error', '-select_streams', str(stream['index']),
               '-show_frames', '-show_entries', 'frame=best_effort_timestamp_time,nb_samples',
               '-of', 'compact=p=0', str(path))
    tolerance = Fraction(stream['time_base']) + Fraction(1, 1000000)
    rate = int(stream['sample_rate'])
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
                    if expected is not None and abs(start - expected) > tolerance:
                        raise ValueError('Apple ALAC staging would change an audio gap or discontinuity.')
                    expected = start + Fraction(int(fields['nb_samples']), rate)
                if process.wait() or errors.tell() or expected is None:
                    raise ValueError('The audio timeline could not be verified for Apple ALAC staging.')
            finally:
                if process.poll() is None:
                    process.terminate()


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


def verify_container(movie, extension, label='Output'):
    reported = movie['format']['format_name']
    expected = {'.mkv': 'matroska', '.mp4': 'mp4'}[extension]
    if expected not in reported.split(',') or (extension == '.mp4' and
                                                 movie['format'].get('tags', {}).get('major_brand') == 'qt  '):
        raise RuntimeError(f'{label} container does not match {extension}. FFprobe reported {reported}.')


def remux(source, destination, report, aac_actions=None, alac_tracks=None, approved_audio_changes=None):
    source, destination = Path(source).resolve(), Path(destination)
    if not source.is_file() or source.suffix.lower() != '.mkv':
        raise RuntimeError('Choose a Matroska (.mkv) source file.')
    extension = destination.suffix.lower()
    muxer = {'.mkv': 'matroska', '.mp4': 'mp4'}.get(extension)
    if not muxer:
        raise RuntimeError('Choose an .mkv or .mp4 destination.')
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('That output already exists. Choose a new name.')
    before = probe(source)
    aac_actions = aac_actions or {}
    approved_audio_changes = approved_audio_changes or {}
    alac_tracks = set(alac_tracks or ())
    LOG.info('Remux source: %s. Destination: %s. AAC choices: %s. ALAC tracks: %s.',
             source, destination, aac_actions, sorted(alac_tracks))
    LOG.info('Source container: %s. Tracks (index, type, codec): %s. Chapters: %d.',
             before['format']['format_name'],
             [(s['index'], s['codec_type'], s.get('codec_name')) for s in before['streams']],
             len(before.get('chapters', [])))
    chapter_indices = chapter_index_streams(source, before)
    if chapter_indices:
        report(f'Rebuilding the QuickTime chapter index from {len(before["chapters"])} chapters.')
    iamf_tracks = iamf_track_indices(before)
    check_mux_compatibility(before, destination.suffix.lower())
    if (set(aac_actions) | alac_tracks) - ({s['index'] for s in before['streams']} - chapter_indices):
        raise ValueError('An audio conversion refers to an unknown track.')
    layouts = {}
    if alac_tracks:
        layouts['alac'] = encoder_layouts('alac')
    if any(aac_actions.values()):
        layouts['aac'] = encoder_layouts('aac_at')
    planned = []
    targets = {}
    for stream in before['streams']:
        stream_index = stream['index']
        if stream_index in chapter_indices:
            continue
        action = aac_actions.get(stream_index)
        add_alac = stream_index in alac_tracks
        if action not in (None, 'add', 'replace') or (action and
                (stream['codec_type'] != 'audio' or stream.get('codec_name') == 'aac')):
            raise ValueError('Invalid AAC action.')
        if action == 'replace' and (stream['index'] in iamf_tracks
                                    or is_lossless_source(stream)
                                    or audio_preservation_status(source, stream) != 'plain'):
            raise ValueError('Replacement requires verified plain stereo without detected playback metadata.')
        if add_alac and not is_lossless_source(stream):
            raise ValueError('ALAC companions require a supported lossless audio source.')
        if (action or add_alac) and needs_spatial_render(stream, iamf_tracks):
            raise ValueError('This spatial audio needs a rendered mix before a companion can be created.')
        if action != 'replace':
            planned.append((stream, None, False))
        for codec, selected in (('aac', action), ('alac', add_alac)):
            if not selected:
                continue
            target, reason = companion_parameters(stream, codec, layouts[codec])
            if reason:
                raise ValueError(f'Track {stream_index + 1}: {reason}')
            if target['changes'] and approved_audio_changes.get((stream_index, codec)) != target:
                raise ValueError(f'Track {stream_index + 1}: Confirm the {codec.upper()} parameter changes first.')
            if action == 'replace' and target['changes']:
                raise ValueError('A conversion with changed audio parameters must keep the original track.')
            targets[len(planned)] = target
            planned.append((stream, codec, codec == 'aac' and action == 'replace'))
    with tempfile.TemporaryDirectory(prefix='.meedya-remux-', dir=destination.parent) as stage:
        partial = Path(stage, destination.name)
        report('Copying tracks and encoding selected audio companions…')
        command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-copyts', '-i', str(source)]
        apple_inputs = {}
        for index, (stream, codec, _) in enumerate(planned):
            if codec != 'alac' or not targets[index]['apple_encoder']:
                continue
            if stream.get('start_time') is None:
                raise ValueError(f'Track {stream["index"] + 1} has no offset for staging Apple ALAC.')
            report(f'Encoding track {stream["index"] + 1} at {targets[index]["depth"]} bits with Apple ALAC…')
            encoded = stage_apple_alac(source, stream, targets[index], Path(stage))
            apple_inputs[index] = len(apple_inputs) + 1
            command.extend(('-itsoffset', stream['start_time'], '-i', str(encoded)))
        command.extend(('-avoid_negative_ts', 'disabled', '-map_chapters', '0', '-map_metadata', '0', '-c', 'copy'))
        expected = deepcopy(before)
        expected['streams'] = []
        default_index = default_audio_index(planned, iamf_tracks)
        for index, (stream, codec, replace) in enumerate(planned):
            if index in apple_inputs:
                command.extend(('-map', f'{apple_inputs[index]}:a:0'))
            else:
                command.extend(('-map', f'0:{stream["index"]}'))
            command.extend((f'-map_metadata:s:{index}', f'0:s:{stream["index"]}'))
            predicted = deepcopy(stream)
            predicted['index'] = index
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
                if codec == 'alac':
                    predicted['bits_per_raw_sample'] = str(target['depth'])
                if not replace:
                    predicted['disposition']['default'] = 0
                layout = target['layout']
                if not replace:
                    title = handler_name = None
                if not title:
                    title = handler_name or (f'{codec.upper()} ({layout})' if layout else codec.upper())
                if target['channels'] < stream['channels']:
                    title += ' downmix'
                tags = predicted['tags'] = source_tags.copy()
                tags['title'] = title
                if not replace:
                    tags.pop('handler_name', None)
                if index not in apple_inputs:
                    if codec == 'aac':
                        command.extend((f'-c:{index}', 'aac_at', f'-aac_at_mode:{index}', 'vbr', f'-q:{index}', '9'))
                    else:
                        command.extend((f'-c:{index}', 'alac'))
                    command.extend((f'-ar:{index}', str(target['rate']), f'-sample_fmt:{index}', target['sample_format']))
                    if target['filter']:
                        command.extend((f'-filter:{index}', target['filter']))
            flags = '+'.join(k for k, v in predicted.get('disposition', {}).items() if v)
            command.extend((f'-disposition:{index}', flags or '0'))
            if destination.suffix.lower() == '.mp4':
                if handler_name or title:
                    command.extend((f'-metadata:s:{index}', f'handler_name={handler_name or title}'))
            elif codec:
                command.extend((f'-metadata:s:{index}', f'title={title}'))
                if not replace:
                    command.extend((f'-metadata:s:{index}', 'handler_name='))
            if extension == '.mkv' and 'creation_time' in source_tags and 'source_creation_time' not in source_tags:
                # FFmpeg's Matroska muxer drops per-track creation_time; keep the original value as a tag.
                command.extend((f'-metadata:s:{index}', f'source_creation_time={source_tags["creation_time"]}'))
            expected['streams'].append(predicted)
        if destination.suffix.lower() == '.mp4':
            command.extend(('-movflags', '+faststart+use_metadata_tags'))
            if any(stream.get('codec_name') == 'truehd' for stream in before['streams']):
                command.extend(('-strict', 'experimental'))
        run(*command, '-f', muxer, '-n', str(partial))
        report('Checking track offsets, chapters and compressed packets…')
        after = probe(partial)
        verify_container(after, extension)
        if iamf_groups(before) != iamf_groups(after):
            raise RuntimeError('The IAMF audio groups did not survive the remux.')
        alac_indices = {index for index, (_, codec, _) in enumerate(planned) if codec == 'alac'}
        output_chapters = chapter_index_streams(partial, after)
        actual = dict(after, streams=[stream for stream in after['streams'] if stream['index'] not in output_chapters])
        LOG.info('Staged tracks (index, type, codec): %s. Chapter index tracks: %s.',
                 [(s['index'], s['codec_type'], s.get('codec_name')) for s in after['streams']], sorted(output_chapters))
        tracks = verify_metadata(expected, actual)
        source_hash, output_hash = packet_hashes(source), packet_hashes(partial)
        for index, ((original, codec, _), written) in enumerate(zip(planned, tracks)):
            verify_track_offset(original, written)
            if codec == 'aac':
                if written.get('profile') != 'LC' or not output_hash.get(written['index']):
                    raise ValueError('AAC-LC encoding could not be verified.')
            elif codec == 'alac':
                report(f'Comparing decoded PCM for the ALAC companion to track {original["index"] + 1}…')
                target = targets[index]
                pcm_codec = (f'pcm_s{target["depth"]}le' if target['depth_reduced'] and not target['apple_encoder']
                             else 'pcm_s32le')
                if (not output_hash.get(written['index']) or
                        decoded_pcm_hash(source, original['index'], pcm_codec, target['filter']) !=
                        decoded_pcm_hash(partial, written['index'], pcm_codec,
                                         decoder='alac_at' if index in apple_inputs else None)):
                    raise ValueError(f'ALAC PCM differs from source track {original["index"] + 1}.')
            elif source_hash.get(original['index']) != output_hash.get(written['index']):
                raise RuntimeError(f'Track {original["index"] + 1} packet payload changed.')
            elif original['codec_type'] == 'audio' and (is_spatial_audio(original) or original['index'] in iamf_tracks):
                if any(original.get(field) != written.get(field) for field in ('profile', 'extradata_hash')):
                    raise RuntimeError(f'Track {original["index"] + 1} changed its spatial codec configuration.')
        if not source_hash:
            raise RuntimeError('No input packets could be verified.')
        os.link(partial, destination)
    added_aac = sum(codec == 'aac' for _, codec, _ in planned)
    default_summary = f'\nDefault audio track: {default_index + 1}.' if default_index is not None else ''
    return (f'Saved and verified {len(tracks)} tracks, including {added_aac} new AAC tracks '
            f'and {len(alac_indices)} new ALAC tracks.{default_summary}\n{destination}')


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


def eac3_stereo_mode(frame):
    # ATSC A/52 Annex E. Check independent stereo presentations only.
    data = int.from_bytes(frame, 'big')
    remaining_bits = len(frame) * 8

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


def iamf_groups(movie):
    return [group for group in movie.get('stream_groups', [])
            if group.get('type', '').casefold().startswith('iamf')]


def iamf_track_indices(movie):
    return {stream['index'] for group in iamf_groups(movie) for stream in group.get('streams', [])}


def is_ambisonic(stream):
    return 'ambisonic' in stream.get('channel_layout', '').casefold()


def needs_spatial_render(stream, iamf_tracks):
    return (stream['index'] in iamf_tracks or stream.get('codec_name') in {'iamf', 'mpegh_3d_audio'}
            or stream.get('codec_tag_string', '').casefold() in {'mha1', 'mha2', 'mhm1', 'mhm2'}
            or is_ambisonic(stream))


def is_lossless_source(stream):
    if stream.get('codec_type') != 'audio':
        return False
    codec = stream.get('codec_name', '')
    if codec == 'dts':
        return stream.get('profile') in {'DTS-HD MA', 'DTS-HD MA + DTS:X', 'DTS-HD MA + DTS:X IMAX'}
    return (codec in {'truehd', 'mlp', 'flac', 'ape', 'tta', 'tak', 'shorten', 'wmalossless'}
            or bool(re.fullmatch(r'pcm_[su](?:8|16|24|32)(?:le|be)?(?:_planar)?', codec)))


def is_spatial_audio(stream):
    tags = user_tags(stream)
    labels = ' '.join([tags.get('title', ''), tags.get('handler_name', ''), stream.get('profile') or ''])
    return (stream.get('codec_name') in {'apple_apac', 'iamf', 'mpegh_3d_audio'}
            or stream.get('codec_tag_string', '').casefold() in {'apac', 'mha1', 'mha2', 'mhm1', 'mhm2'}
            or is_ambisonic(stream)
            or bool(re.search(r'\b(?:asaf|apac|apple spatial audio|ambisonic|eclipsa audio|iamf|'
                              r'360 reality audio|mpeg[- ]?h(?: 3d audio)?|dolby atmos|dts\s*:\s*x)\b', labels, re.I)))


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


def audio_language_and_role(track):
    roles = ('comment', 'visual_impaired', 'hearing_impaired', 'dub', 'descriptions', 'karaoke', 'clean_effects')
    tags = user_tags(track)
    track_roles = tuple(role for role in roles if track.get('disposition', {}).get(role))
    title = ' '.join(tags.get(key, '') for key in ('title', 'handler_name'))
    if not track_roles:
        if re.search(r'\bcommentary\b', title, re.I):
            track_roles = ('comment',)
        elif re.search(r'\b(?:audio description|descriptive audio|described video)\b', title, re.I):
            track_roles = ('descriptions',)
    return tags.get('language', 'und'), track_roles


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


def possible_audio_matches(track, streams, codec):
    layout = track.get('channel_layout')
    if not layout:
        return []
    language_role = audio_language_and_role(track)
    return [str(stream['index'] + 1) for stream in streams if stream.get('codec_name') == codec
            and all(stream.get(field) == track.get(field) for field in ('channels', 'channel_layout'))
            and audio_language_and_role(stream) == language_role]


def encoder_layouts(encoder):
    help_text = run(tool('ffmpeg'), '-hide_banner', '-h', f'encoder={encoder}')
    if f'Encoder {encoder} [' not in help_text:
        raise RuntimeError(f'The current FFmpeg build does not provide the {encoder} encoder.')
    match = re.search(r'^\s*Supported channel layouts:[ \t]*(.+)$', help_text, re.M)
    return set(match.group(1).split()) if match else set()


@lru_cache(maxsize=32)
def highest_aac_rate(maximum, layout, sample_format):
    rates = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050,
             16000, 12000, 11025, 8000, 7350)
    for rate in rates:
        if rate > maximum:
            continue
        result = subprocess.run((tool('ffmpeg'), '-v', 'error', '-nostdin', '-f', 'lavfi',
                                 '-i', f'anullsrc=r={rate}:cl={layout}', '-t', '0.08',
                                 '-c:a', 'aac_at', '-aac_at_mode', 'vbr', '-q:a', '9',
                                 '-sample_fmt', sample_format, '-ar', str(rate), '-f', 'null', '-'),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not result.returncode:
            return rate
    return None


@lru_cache(maxsize=8)
def has_ffmpeg_decoder(codec):
    decoders = run(tool('ffmpeg'), '-hide_banner', '-decoders')
    return bool(re.search(rf'^\s*A[.A-Z]+\s+{re.escape(codec)}(?:\s|$)', decoders, re.M))


def companion_parameters(track, codec, layouts):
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
    if codec == 'aac':
        # AudioToolbox emits 7.1 for 7.1(wide), moving the two front-centre channels.
        # Prefer a confirmed downmix over silently writing those channels as rear audio.
        layouts = layouts - {'7.1(wide)'}
    if layouts and layout not in layouts:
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
        depth = 8 if 0 < source_depth < 16 else 16
        sample_format = 'u8' if depth == 8 else 's16'
        supported_rate = highest_aac_rate(rate, layout, sample_format)
        if supported_rate is None:
            return None, f'AudioToolbox could not encode {layout} at a supported rate at or below {rate} Hz.'
        # AAC-LC declares these output layouts for the AudioToolbox input layouts.
        layout = {'5.0(side)': '5.0', '5.1(side)': '5.1', '6.0': 'hexagonal',
                  '6.1': '6.1(back)'}.get(layout, layout)
        if supported_rate != rate:
            changes.append(f'Sample rate: {rate} → {supported_rate} Hz.')
            rate = supported_rate
        if source_depth > depth:
            changes.append(f'AudioToolbox input precision: {source_depth} → {depth} bits before lossy AAC encoding.')
    else:
        if source_depth < 16:
            return None, 'The source bit depth is unknown or below the ALAC encoder’s minimum of 16 bits.'
        if (20 <= source_depth < 24 or source_depth >= 32) and has_ffmpeg_decoder('alac_at'):
            apple_encoder = find_tool('afconvert', ('/usr/bin',))
        depth = (32 if source_depth >= 32 else 20) if apple_encoder else (24 if source_depth >= 24 else 16)
        if depth < source_depth:
            changes.append(f'Bit depth: {source_depth} → {depth} bits. Sample precision is reduced.')
            if depth == 20:
                filters.append('aeval=exprs=floor(val(ch)*524288)/524288:channel_layout=same')
        sample_format = 's16p' if depth == 16 else 's32p'
    if channels < original_channels:
        changes.insert(0, f'Downmix: {original_layout} ({original_channels} channels) → {layout} ({channels} channels).')
    elif layout != original_layout:
        changes.insert(0, f'Speaker labels: {original_layout} → {layout}. Every channel is kept.')
    return {'layout': layout, 'channels': channels, 'rate': rate, 'depth': depth, 'sample_format': sample_format,
            'filter': ','.join(filters), 'depth_reduced': bool(source_depth > depth), 'changes': tuple(changes),
            'apple_encoder': apple_encoder}, None


def choose_alac(source, output_extension, approved_audio_changes=None):
    movie = probe(source)
    streams = [stream for stream in movie['streams'] if stream['codec_type'] == 'audio']
    iamf_tracks = iamf_track_indices(movie)
    candidates = [track for track in streams if is_lossless_source(track)
                  and not needs_spatial_render(track, iamf_tracks)]
    tracks = set()
    if not candidates:
        return tracks
    layouts = optional_encoder_layouts('alac', 'ALAC')
    if layouts is None:
        return None
    if not layouts:
        return tracks
    for track in candidates:
        target, reason = companion_parameters(track, 'alac', layouts)
        if reason:
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Continue"} default button "Continue" cancel button "Cancel")',
                      f'Track {track["index"] + 1} · ALAC unavailable\n\n{reason}\n\n'
                      'The original track will be kept.') is None:
                return None
            continue
        matches = possible_audio_matches(track, streams, 'alac')
        evidence = (f'Possible existing ALAC companions ({", ".join(matches)}). Check that the mix is the same.\n\n'
                    if matches else '')
        if target['changes']:
            evidence += '\n'.join(target['changes']) + '\n\n'
        label = track.get('profile') or track['codec_name'].upper()
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Skip Track", "Add ALAC"} '
                        'default button "Skip Track" cancel button "Cancel")',
                        f'Track {track["index"] + 1} · {label}\n\n{evidence}'
                        f'Add an ALAC companion to the new {output_extension[1:].upper()}? '
                        f'{target["layout"]}, {target["rate"]} Hz, {target["depth"]}-bit. '
                        'The original track will be kept. The ALAC carries decoded audio samples. '
                        'Any object or spatial metadata stays with the original.')
        if choice is None:
            return None
        if choice == 'Add ALAC':
            tracks.add(track['index'])
            if approved_audio_changes is not None and target['changes']:
                approved_audio_changes[(track['index'], 'alac')] = target
    return tracks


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
        if layouts is None:
            layouts = optional_encoder_layouts('aac_at', 'AudioToolbox AAC')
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
        matches = possible_audio_matches(track, streams, 'aac')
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



def dialog(script, *values):
    command = ['/usr/bin/osascript', '-e', 'on run argv', '-e', script,
               '-e', 'end run', *map(str, values)]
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


def confirm_completion(title, message, folder, log_path):
    progress(message)
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'with title (item 2 of argv) buttons {"Done", "Open Output Folder"} '
                    'default button "Open Output Folder" cancel button "Done")', message, title)
    if choice == 'Open Output Folder':
        try:
            run('/usr/bin/open', str(folder.resolve()))
        except (OSError, RuntimeError) as error:
            LOG.exception('Unable to open the output folder')
            dialog('display dialog (item 1 of argv) buttons {"OK"}',
                   f'The export was saved. Finder could not open its folder.\n\n{folder}\n\n{error}')
    close_launch_terminal(log_path)


def optional_encoder_layouts(encoder, label):
    try:
        layouts = encoder_layouts(encoder)
        if layouts:
            return layouts
        message = 'The installed encoder does not report which layouts it supports.'
    except RuntimeError as error:
        message = str(error)
    choice = dialog('return button returned of (display dialog (item 1 of argv) '
                    'buttons {"Cancel", "Continue"} default button "Continue" cancel button "Cancel")',
                    f'{label} conversion is unavailable. {message}\n\nContinue without this companion?')
    return None if choice is None else set()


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
        brew = find_tool('brew', ('/opt/homebrew/bin', '/usr/local/bin'))
        installed = brew and subprocess.run([brew, 'list', '--versions', 'ffmpeg', 'ffmpeg-full'],
                                            capture_output=True, text=True).stdout.strip()
        if brew and not found and not installed:
            choice = dialog('return button returned of (display dialog (item 1 of argv) '
                            'buttons {"Cancel", "Install FFmpeg Full"} default button "Install FFmpeg Full" '
                            'cancel button "Cancel")',
                            'FFmpeg and FFprobe are required. Install ffmpeg-full with Homebrew?')
            if choice is None:
                return False
            if choice == 'Install FFmpeg Full':
                subprocess.run([brew, 'install', 'ffmpeg-full'], check=True)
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


def generate_preview(media, folder, info):
    videos = [s for s in info['streams'] if s['codec_type'] == 'video'
              and not s.get('disposition', {}).get('attached_pic')]
    if not videos:
        raise ValueError('No playable video for trickplay.')
    primary = videos[0]
    duration = float(primary.get('duration') or info['format']['duration'])
    hdr = {'smpte2084', 'arib-std-b67'}
    stream = primary
    if primary.get('color_transfer') in hdr:
        stream = next((v for v in videos[1:] if v.get('color_transfer') == 'bt709'
                       and abs(float(v.get('duration') or 0) - duration) < 0.15
                       and abs(float(v.get('start_time') or 0) - float(primary.get('start_time') or 0)) < 0.15), None)
        if stream is None:
            raise ValueError('This HDR file needs an aligned SDR track for the helper’s trickplay export.')
    return trickplay.generate(media, stream, folder, tool('ffmpeg'), probe, duration)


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


def library_ui(source, log_path):
    record = library.from_embedded(source)
    if record['type'] == 'movie':
        identifier = dialog('return text returned of (display dialog "Apple catalog ID (optional)" '
                            'default answer "" buttons {"Cancel", "Continue"} default button "Continue" '
                            'cancel button "Cancel")')
        if identifier is None:
            return
        if identifier.strip():
            movie = library.fetch_apple_movie(identifier.strip())
            match = dialog('return button returned of (display dialog (item 1 of argv) '
                           'buttons {"Cancel", "Use Match"} default button "Use Match" cancel button "Cancel")',
                           f'{movie["trackName"]} ({movie["releaseDate"][:4]})\n{movie["artistName"]}')
            if match is None:
                return
            record.update(title=movie['trackName'], date=movie['releaseDate'][:10],
                          director=movie['artistName'])
            record.setdefault('ids', {})['apple'] = str(movie['trackId'])
            record.setdefault('sources', {})['apple'] = movie['trackViewUrl']
            if movie.get('trackExplicitness') == 'notExplicit':
                record['apple_advisory'] = 0
            if (movie.get('contentAdvisoryRating') == 'PG-13' and not record.get('apple_classification')):
                record['apple_classification'] = 'mpaa|PG-13|300|'
                record['certification'] = 'PG-13'
            if not record.get('genres') and movie.get('primaryGenreName'):
                record['genres'] = [movie['primaryGenreName']]
    for provider, pattern in (('tmdb', r'[0-9]+'), ('imdb', r'tt[0-9]+'), ('tvdb', r'[0-9]+')):
        if provider == 'tvdb' and record['type'] != 'episode':
            continue
        if provider in ('tmdb', 'imdb') and record['type'] == 'episode':
            continue
        previous = str(record.get('ids', {}).get(provider, ''))
        value = dialog('return text returned of (display dialog (item 1 of argv) '
                       'default answer (item 2 of argv) buttons {"Cancel", "Continue"} '
                       'default button "Continue" cancel button "Cancel")',
                       f'{provider.upper()} ID (optional)', previous)
        if value is None:
            return
        value = value.strip()
        if value and not re.fullmatch(pattern, value):
            raise ValueError(f'Unexpected {provider.upper()} ID.')
        if value:
            record.setdefault('ids', {})[provider] = value

    assets = library.local_artwork(source)
    art_choice = dialog('return button returned of (display dialog "Add local artwork?" '
                        'buttons {"Cancel", "Use Existing Artwork", "Choose Artwork"} '
                        'default button "Use Existing Artwork" cancel button "Cancel")')
    if art_choice is None:
        return
    if art_choice == 'Choose Artwork':
        artwork_roles = [('poster', 'JPEG or PNG'), ('fanart', 'JPEG'),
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
            raw = Path(selected).read_bytes()
            extension = '.jpg' if raw.startswith(b'\xff\xd8') else '.png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else ''
            allowed = {'fanart': ('.jpg',), 'clearlogo': ('.png',)}.get(role, ('.jpg', '.png'))
            if extension not in allowed:
                raise ValueError(f'{role} must be {hint}.')
            for old_name in (role + '.jpg', role + '.png'):
                assets.pop(old_name, None)
            assets[role + extension] = raw
    info = probe(source)
    iamf_tracks = iamf_track_indices(info)
    flacs = [track for track in info['streams'] if track.get('codec_name') == 'flac']
    transform = None
    if len(flacs) == 1:
        flac = flacs[0]
        alac = [track for track in info['streams'] if track.get('codec_name') == 'alac'
                and track.get('channels') == flac.get('channels')
                and track.get('sample_rate') == flac.get('sample_rate')
                and user_tags(track).get('language', 'und') == user_tags(flac).get('language', 'und')]
        if alac and flac['index'] not in iamf_tracks and not is_spatial_audio(flac):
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
    optimize = dialog('return button returned of (display dialog "Make this MP4 web optimised?" '
                      'buttons {"Cancel", "Keep Layout", "Fast Start"} default button "Fast Start" '
                      'cancel button "Cancel")')
    if optimize is None:
        return
    faststart = None
    if (optimize == 'Fast Start' or transform) and not library.movie_layout(source)['fast_start']:
        try:
            faststart = tool('qt-faststart')
        except RuntimeError:
            if dialog('return button returned of (display dialog (item 1 of argv) '
                      'buttons {"Cancel", "Keep Layout"} default button "Keep Layout" cancel button "Cancel")',
                      'qt-faststart is unavailable. Continue with the current MP4 layout and all audio tracks?') is None:
                return
            transform = None
    previews = dialog('return button returned of (display dialog "Generate Jellyfin seek previews? '
                      'This can take several minutes." buttons {"Cancel", "Skip", "Generate"} '
                      'default button "Skip" cancel button "Cancel")')
    if previews is None:
        return
    destination = dialog('return POSIX path of (choose folder with prompt "Choose where to save the library package")')
    if destination is None:
        return
    output = Path(destination) / (source.stem + ' - library package')
    print('Writing movie tags and library files…', flush=True)
    res = library.package(source, output, record, probe, assets,
                          generate_preview if previews == 'Generate' else None, faststart, transform)
    confirm_completion('Library package saved', f'{res["quality"]} · {res["width"]} × {res["height"]}\n{output}',
                       output, log_path)


def main():
    log_path, log_handler = start_run_log()
    progress(f'Run log: {log_path}')
    try:
        source = dialog('return POSIX path of (choose file with prompt "Choose an MKV to remux or an MP4 to tag")')
        if source is None:
            return
        LOG.info('Selected source: %s', source)
        if not check_dependencies():
            return
        source = Path(source)
        if source.suffix.lower() == '.mp4':
            verify_container(probe(source), '.mp4', 'Source')
            library_ui(source, log_path)
            return
        if source.suffix.lower() != '.mkv':
            raise RuntimeError('Choose a Matroska (.mkv) source file.')
        movie = probe(source)
        summary = describe(movie)
        if 'mp4' in movie['format']['format_name'].split(','):
            summary = ('This source contains QuickTime/MP4 data despite its .mkv extension. '
                       'Choose the container for the new file.\n\n' + summary)
        progress(summary)
        visible = summary.splitlines()[:14]
        if len(visible) < len(summary.splitlines()):
            visible.append('Full track list is in the Terminal window.')
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'with title "Meedya Remux Helper" buttons {"Close", "Copy to MKV", "Copy to MP4"} '
                        'default button "Copy to MKV" cancel button "Close")', '\n'.join(visible))
        if choice is None:
            return
        extension = '.mkv' if choice == 'Copy to MKV' else '.mp4'
        check_mux_compatibility(movie, extension)
        destination = dialog('return POSIX path of (choose file name with prompt "Save a new copy" '
                             'default name (item 1 of argv))', f'{source.stem} - remux{extension}')
        if destination is None:
            return
        if Path(destination).suffix.lower() != extension:
            raise RuntimeError(f'Use the {extension} extension for this output.')
        approved_audio_changes = {}
        options = choose_aac(source, extension, approved_audio_changes)
        if options is None:
            return
        alac_tracks = choose_alac(source, extension, approved_audio_changes)
        if alac_tracks is None:
            return
        message = remux(source, destination, progress, options,
                        alac_tracks, approved_audio_changes)
        confirm_completion('Verified remux', message, Path(destination).resolve().parent, log_path)
    except Exception as exc:
        LOG.exception('Operation failed')
        print(str(exc), file=sys.stderr, flush=True)
        dialog('display dialog (item 1 of argv) with title "Meedya Remux Helper" '
               'buttons {"OK"} with icon caution', f'{str(exc)[:1500]}\n\nLog: {log_path}')
        raise SystemExit(1)
    finally:
        LOG.info('Session ended.')
        LOG.removeHandler(log_handler)
        log_handler.stream.close()
        log_handler.close()


if __name__ == '__main__':
    main()
