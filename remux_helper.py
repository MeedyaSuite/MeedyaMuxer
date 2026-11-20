#!/usr/bin/python3
"""Local GUI for verified, copy-only Matroska remuxing."""
from copy import deepcopy
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import flac_removal
import library_metadata as library
import trickplay


def tool(name):
    for directory in ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin'):
        path = Path(directory, name)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise RuntimeError(f'{name} was not found. Install FFmpeg first.')


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'{Path(args[0]).name} failed.')
    return result.stdout


def probe(path):
    return json.loads(run(tool('ffprobe'), '-v', 'error', '-show_streams',
                          '-show_chapters', '-show_format', '-of', 'json', str(path)))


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


def user_tags(data):
    generated = {'encoder', 'duration', 'bps', 'number_of_frames', 'number_of_bytes',
                 '_statistics_writing_app', '_statistics_writing_date_utc', '_statistics_tags',
                 'major_brand', 'minor_version', 'compatible_brands'}
    return {k.lower(): v for k, v in data.get('tags', {}).items() if k.lower() not in generated}


def verify_metadata(before, after):
    old, new = before['streams'], after['streams']
    # FFmpeg can expose the MP4 chapter index as a new technical stream.
    original_ids = {stream['codec_type'] for stream in old}
    new = [stream for stream in new if not (stream['codec_type'] == 'data'
           and stream.get('codec_tag_string') == 'text' and 'data' not in original_ids)]
    if len(old) != len(new):
        raise RuntimeError('Track count changed.')
    properties = ('codec_name', 'codec_type', 'width', 'height', 'sample_aspect_ratio',
                  'pix_fmt', 'sample_rate', 'channels', 'channel_layout', 'bits_per_raw_sample',
                  'color_space', 'color_transfer', 'color_primaries', 'color_range')
    for source, output in zip(old, new):
        prefix = f'Track {source["index"] + 1}'
        def significant_side_data(stream):
            return [item for item in stream.get('side_data_list', [])
                    if item != {'side_data_type': 'Audio Service Type', 'service_type': 0}]
        if significant_side_data(source) != significant_side_data(output):
            raise RuntimeError(f'{prefix} changed its side data list.')
        for field in properties + ('disposition',):
            if source.get(field) != output.get(field):
                raise RuntimeError(f'{prefix} changed its {field.replace("_", " ")}.')
        tags = user_tags(output)
        for name, value in user_tags(source).items():
            if tags.get(name) == value or (name == 'title' and tags.get('handler_name') == value):
                continue
            if name == 'language' and value == 'und' and name not in tags:
                continue
            raise RuntimeError(f'{prefix} lost or changed its {name} tag.')
    for key, value in user_tags(before['format']).items():
        if user_tags(after['format']).get(key) != value:
            raise RuntimeError(f'File metadata field {key} did not survive.')
    chapters = before.get('chapters', []), after.get('chapters', [])
    if len(chapters[0]) != len(chapters[1]):
        raise RuntimeError('Chapter count changed.')
    for source, output in zip(*chapters):
        if user_tags(source) != user_tags(output) or any(
                abs(float(source[k]) - float(output[k])) > 0.002 for k in ('start_time', 'end_time')):
            raise RuntimeError('Chapter timing or metadata changed.')
    return new


def remux(source, destination, report, aac_actions=None):
    source, destination = Path(source).resolve(), Path(destination)
    if not source.is_file() or source.suffix.lower() != '.mkv':
        raise RuntimeError('Choose a Matroska (.mkv) source file.')
    if destination.suffix.lower() not in ('.mkv', '.mp4'):
        raise RuntimeError('Choose an .mkv or .mp4 destination.')
    if destination.exists() or destination.is_symlink():
        raise RuntimeError('That output already exists. Choose a new name.')
    before = probe(source)
    if destination.suffix.lower() == '.mp4':
        unsupported = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle', 'dvb_teletext',
                       'ass', 'ssa', 'subrip'}
        blockers = [s for s in before['streams'] if s.get('codec_name') in unsupported
                    or s['codec_type'] == 'attachment']
        if blockers:
            names = ', '.join(f'{s["index"]+1} ({s.get("codec_name", s["codec_type"])})' for s in blockers)
            raise RuntimeError(f'MP4 needs subtitle conversion or a sidecar for these tracks: {names}. '
                               'Use MKV to keep them here.')
        if any(s.get('codec_name') in {'truehd', 'mlp'} for s in before['streams']):
            raise RuntimeError('This file needs the planned TrueHD-in-MP4 workflow. Use MKV here.')
    aac_actions = aac_actions or {}
    if aac_actions and destination.suffix.lower() != '.mp4':
        raise ValueError('AAC alternatives are available for MP4 export.')
    planned = []
    for stream in before['streams']:
        action = aac_actions.get(stream['index'])
        if action not in (None, 'add', 'replace') or (action and
                (stream['codec_type'] != 'audio' or stream.get('codec_name') == 'aac')):
            raise ValueError('Invalid AAC action.')
        if action == 'replace' and not plain_stereo_candidate(stream):
            raise ValueError('Only confirmed plain stereo tracks can be replaced.')
        if action != 'replace':
            planned.append((stream, False, False))
        if action:
            planned.append((stream, True, action == 'replace'))
    if set(aac_actions) - {s['index'] for s in before['streams']}:
        raise ValueError('An AAC action refers to an unknown track.')
    with tempfile.TemporaryDirectory(prefix='.meedya-remux-', dir=destination.parent) as stage:
        partial = Path(stage, destination.name)
        report('Copying tracks and encoding any selected AAC alternatives…')
        command = [tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(source),
                   '-map_chapters', '0', '-map_metadata', '0', '-c', 'copy']
        expected = deepcopy(before)
        expected['streams'] = []
        for index, (stream, encode, replace) in enumerate(planned):
            command.extend(('-map', f'0:{stream["index"]}'))
            predicted = deepcopy(stream)
            predicted['index'] = index
            if encode:
                predicted['codec_name'] = 'aac'
                predicted.pop('bits_per_raw_sample', None)
                predicted.pop('side_data_list', None)
                if not replace:
                    predicted['disposition']['default'] = 0
                channels = stream['channels']
                layout = f', {channels - 1}.1 Surround' if channels in (6, 8) else ', Mono' if channels == 1 else ''
                title = f'AAC{layout}'
                predicted.setdefault('tags', {})['title'] = title
                command.extend((f'-c:{index}', 'aac_at',
                                f'-aac_at_mode:{index}', 'vbr', f'-q:{index}', '9'))
            else:
                title = user_tags(stream).get('title')
            flags = '+'.join(k for k, v in predicted.get('disposition', {}).items() if v)
            command.extend((f'-disposition:{index}', flags or '0'))
            if title and destination.suffix.lower() == '.mp4':
                command.extend((f'-metadata:s:{index}', f'handler_name={title}'))
            expected['streams'].append(predicted)
        if destination.suffix.lower() == '.mp4':
            command.extend(('-movflags', '+faststart'))
        run(*command, '-n', str(partial))
        report('Checking tracks, chapters and compressed packets…')
        tracks = verify_metadata(expected, probe(partial))
        source_hash, output_hash = packet_hashes(source), packet_hashes(partial)
        for (original, encode, _), written in zip(planned, tracks):
            if encode:
                if written.get('profile') != 'LC' or not output_hash.get(written['index']):
                    raise ValueError('AAC-LC encoding could not be verified.')
            elif source_hash.get(original['index']) != output_hash.get(written['index']):
                raise RuntimeError(f'Track {original["index"] + 1} packet payload changed.')
        if not source_hash:
            raise RuntimeError('No input packets could be verified.')
        os.link(partial, destination)
    added = sum(encode for _, encode, _ in planned)
    return f'Saved and verified {len(tracks)} tracks, including {added} new AAC tracks.\n{destination}'


def plain_stereo_candidate(stream):
    if stream.get('channels') != 2 or stream.get('channel_layout') != 'stereo':
        return False
    evidence = ' '.join(map(str, (stream.get('tags', {}), stream.get('side_data_list', []),
                                 stream.get('profile', ''))))
    return not re.search(r'pro.?logic|dolby surround|\blt.?rt\b|matrix', evidence, re.I)


def choose_aac(source):
    streams = [s for s in probe(source)['streams'] if s['codec_type'] == 'audio']
    actions = {}
    for track in streams:
        if track.get('codec_name') == 'aac':
            continue
        tags = user_tags(track)
        number = track['index'] + 1
        matches = [str(s['index'] + 1) for s in streams if s.get('codec_name') == 'aac'
                   and s.get('channel_layout') == track.get('channel_layout')
                   and all(s.get('disposition', {}).get(role, 0) == track.get('disposition', {}).get(role, 0)
                           for role in ('comment', 'visual_impaired', 'hearing_impaired', 'dub', 'descriptions'))
                   and user_tags(s).get('language', 'und') == tags.get('language', 'und')]
        evidence = f'Possible existing AAC tracks: {", ".join(matches)}. Compare the audio program.' if matches else 'No same-language, same-layout AAC track found.'
        result = dialog('return button returned of (display dialog (item 1 of argv) '
                        'buttons {"Cancel", "Skip Track", "Add AAC"} '
                        'default button (item 2 of argv) cancel button "Cancel")',
                        f'Track {number}: {tags.get("title") or track.get("codec_name")} · '
                        f'{track.get("channel_layout", "layout unknown")}\n{evidence}',
                        'Skip Track' if matches else 'Add AAC')
        if result is None:
            return None
        if result == 'Skip Track':
            continue
        actions[track['index']] = 'add'
        if plain_stereo_candidate(track):
            confirm = dialog('return button returned of (display dialog "Replace the original stereo track in the new MP4? '
                             'Choose Replace only if you have confirmed it is plain stereo with no surround matrix." '
                             'buttons {"Cancel", "Keep Original", "Replace"} '
                             'default button "Keep Original" cancel button "Cancel")')
            if confirm is None:
                return None
            if confirm == 'Replace':
                actions[track['index']] = 'replace'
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


def describe(path):
    movie = probe(path)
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


def library_ui(source):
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
    flacs = [track for track in info['streams'] if track.get('codec_name') == 'flac']
    transform = None
    if len(flacs) == 1:
        flac = flacs[0]
        alac = [track for track in info['streams'] if track.get('codec_name') == 'alac'
                and track.get('channels') == flac.get('channels')
                and track.get('sample_rate') == flac.get('sample_rate')
                and user_tags(track).get('language', 'und') == user_tags(flac).get('language', 'und')]
        if alac:
            choice = dialog('return button returned of (display dialog (item 1 of argv) '
                            'buttons {"Cancel", "Remove FLAC", "Keep Both"} '
                            'default button "Keep Both" cancel button "Cancel")',
                            f'FLAC track {flac["index"] + 1} has a possible ALAC counterpart. '
                            'Remove FLAC only if you have confirmed it is the same audio program. '
                            'Matching channel counts do not verify speaker layout or PCM.')
            if choice is None:
                return
            if choice == 'Remove FLAC':
                transform = lambda target: remove_verified_flac(target, flac['id'])
    optimize = dialog('return button returned of (display dialog "Make this MP4 web optimised?" '
                      'buttons {"Cancel", "Keep Layout", "Fast Start"} default button "Fast Start" '
                      'cancel button "Cancel")')
    if optimize is None:
        return
    faststart = tool('qt-faststart') if optimize == 'Fast Start' or transform else None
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
    dialog('display dialog (item 1 of argv) with title "Library package saved" buttons {"OK"}',
           f'{res["quality"]} · {res["width"]} × {res["height"]}\n{output}')


def main():
    try:
        source = dialog('return POSIX path of (choose file with prompt "Choose an MKV to remux or an MP4 to tag")')
        if source is None:
            return
        source = Path(source)
        if source.suffix.lower() == '.mp4':
            library_ui(source)
            return
        if source.suffix.lower() != '.mkv':
            raise RuntimeError('Choose a Matroska (.mkv) source file.')
        summary = describe(source)
        print(summary, flush=True)
        visible = summary.splitlines()[:14]
        if len(visible) < len(summary.splitlines()):
            visible.append('Full track list is in the Terminal window.')
        choice = dialog('return button returned of (display dialog (item 1 of argv) '
                        'with title "Meedya Remux Helper" buttons {"Close", "Copy to MKV", "Copy to MP4"} '
                        'default button "Copy to MKV" cancel button "Close")', '\n'.join(visible))
        if choice is None:
            return
        extension = '.mkv' if choice == 'Copy to MKV' else '.mp4'
        destination = dialog('return POSIX path of (choose file name with prompt "Save a new copy" '
                             'default name (item 1 of argv))', f'{source.stem} - remux{extension}')
        if destination is None:
            return
        if Path(destination).suffix.lower() != extension:
            raise RuntimeError(f'Use the {extension} extension for this output.')
        options = choose_aac(source) if extension == '.mp4' else {}
        if options is None:
            return
        message = remux(source, destination, lambda line: print(line, flush=True), options)
        print(message, flush=True)
        dialog('display dialog (item 1 of argv) with title "Verified remux" buttons {"OK"}', message)
    except Exception as exc:
        print(str(exc), file=sys.stderr, flush=True)
        dialog('display dialog (item 1 of argv) with title "Meedya Remux Helper" '
               'buttons {"OK"} with icon caution', str(exc)[:1500])
        raise SystemExit(1)


if __name__ == '__main__':
    main()
