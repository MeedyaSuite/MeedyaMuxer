# Our own checks for the Properties tab: what FFprobe and MediaInfo cannot tell (D-190, D-192).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Each check is a function that returns a piece of what properties_model.build_model calls `ours`:
{'file': {fact id: value}, 'streams': {'<FFprobe index>': {fact id: value}}, 'chapters': [list]}.

The checks use the worker's own analysis (HDR sampling, caption detection, spatial and lossless tests, the chapter reader)
through the `worker` object that remux_helper passes in, so this module imports nothing from it and a test can hand in a
fake. No check reads a whole file into memory; the heavy ones are limited in time by properties_read, which names any
that did not finish. Not used here, on purpose: matroska_details.read (it can read a whole Tags or Chapters element
and walks every cluster), packet hashes and anything that decodes (D-020).
"""
import json
from pathlib import Path
import re
import struct

import properties_model

MKV_SUFFIXES = {'.mkv', '.mka', '.mk3d', '.webm'}
QUICKTIME_SUFFIXES = {'.mp4', '.m4v', '.mov', '.m4a', '.qt'}
HDR_NAMES = {'dolby-vision': 'Dolby Vision', 'hdr10plus': 'HDR10+', 'hdr10': 'HDR10', 'hlg': 'HLG'}


def streams_of(movie):
    return [s for s in (movie or {}).get('streams', []) if isinstance(s, dict) and isinstance(s.get('index'), int)]


def kinds(stream):
    return stream.get('codec_type')


def audio_facts(worker, movie):
    """Spatial and lossless tests that read nothing (names, codec tags and profiles only)."""
    found = {}
    iamf = set()
    try:
        iamf = set(worker.iamf_track_indices(movie))
    except Exception:  # noqa: BLE001
        pass
    for stream in streams_of(movie):
        if kinds(stream) != 'audio':
            continue
        facts = {}
        try:
            codec = str(stream.get('codec_name', ''))
            tag = str(stream.get('codec_tag_string', '')).casefold()
            profile = str(stream.get('profile') or '')
            # Only the codec, its tag, its profile or its channel layout can say a track is spatial. A title or a handler
            # name is whatever somebody typed, so it only gives a hint (a stereo AAC titled "Dolby Atmos" is not Atmos).
            label = ('APAC' if codec == 'apple_apac' or tag == 'apac' else 'IAMF' if codec == 'iamf' or stream['index'] in iamf
                     else 'MPEG-H 3D Audio' if codec == 'mpegh_3d_audio' or tag.startswith(('mha', 'mhm'))
                     else 'Ambisonics' if 'ambisonic' in str(stream.get('channel_layout', '')).casefold() else None)
            if re.search(r'dolby atmos', profile, re.I):
                label = 'Dolby Atmos'
            elif re.search(r'dts\s*:\s*x', profile, re.I):
                label = 'DTS:X'
            if label:
                facts['audio.spatial'] = [label]
            else:
                words = ' '.join(str((stream.get('tags') or {}).get(k, '')) for k in ('title', 'handler_name'))
                named = re.search(r'dolby atmos|dts\s*:\s*x|ambisonic|apple spatial audio|iamf|mpeg[- ]?h', words, re.I)
                if named:
                    facts['audio.title_hint'] = f'The title or track name mentions "{named.group(0)}"; the stream itself does not say so'
            if worker.is_lossless_source(stream):
                facts['audio.compression'] = 'Lossless'
            if str(stream.get('codec_name')) in ('dts', 'truehd', 'mlp') or worker.is_lossless_source(stream):
                facts['audio.auro'] = 'Not checked (it needs the audio to be decoded; use the Remuxing tab)'
        except Exception:  # noqa: BLE001 - a test that cannot decide adds nothing
            continue
        if facts:
            found[str(stream['index'])] = facts
    return {'streams': found}


def hdr_facts(worker, path, movie):
    found = {}
    for index, analysis in (worker.analyze_movie_hdr(path, movie) or {}).items():
        if not isinstance(analysis, dict):
            continue
        facts = {}
        names = [HDR_NAMES[f] for f in analysis.get('formats', []) if f in HDR_NAMES]
        if names:
            facts['video.hdr'] = ', '.join(names)
        dolby = analysis.get('dolby_vision')
        if isinstance(dolby, dict) and dolby.get('profile') is not None:
            facts['video.dolby_vision'] = f'Profile {dolby["profile"]}' + (
                f'.{dolby["compatibility"]}' if dolby.get('compatibility') is not None else '') + (
                f', level {dolby["level"]}' if dolby.get('level') is not None else '')
        light = analysis.get('content_light')
        if isinstance(light, dict):
            for key, fact in (('max_cll', 'video.maxcll'), ('max_fall', 'video.maxfall')):
                facts[fact] = f'{light[key]} cd/m2' if light.get(key) is not None else 'not stated'
        if facts:
            found[str(index)] = facts
    return {'streams': found}


def caption_facts(worker, path, movie):
    result = worker.embedded_caption_capability(path, movie)
    text = {'embedded-cea': 'CEA-608/708 closed captions are carried inside the picture',
            'cea-scan-unavailable': 'Could not be checked'}.get(result)
    if not text:
        return {}
    return {'streams': {str(s['index']): {'video.captions': text} for s in streams_of(movie)
                        if kinds(s) == 'video' and not (s.get('disposition') or {}).get('attached_pic')}}


def matroska_facts(run_tool, mkvmerge, path, movie):
    """Matroska language tags (IETF, with regions) and flags, which FFprobe shows only as old codes."""
    result = run_tool([mkvmerge, '-J', path], 15, 16 * 1024 * 1024, None, 'mkvmerge')
    if result.state != 'done':
        raise RuntimeError(result.message or 'mkvmerge did not answer.')
    data = json.loads(result.out.decode('utf-8', 'replace'))
    # Match each mkvmerge track to the FFprobe stream of the same kind and the same place among that kind. When the two
    # programs list a different number of tracks of a kind, that kind is skipped rather than guessed.
    ours = {}
    for stream in streams_of(movie):
        kind = kinds(stream)
        if kind in ('video', 'audio', 'subtitle') and not (stream.get('disposition') or {}).get('attached_pic'):
            ours.setdefault(kind, []).append(stream['index'])
    theirs = {}
    for track in [t for t in data.get('tracks', []) if isinstance(t, dict)]:
        kind = {'video': 'video', 'audio': 'audio', 'subtitles': 'subtitle'}.get(track.get('type'))
        if kind:
            theirs.setdefault(kind, []).append(track)
    found = {}
    for kind, tracks in theirs.items():
        indexes = ours.get(kind, [])
        if len(indexes) != len(tracks):
            continue
        for index, track in zip(indexes, tracks):
            props = track.get('properties') if isinstance(track.get('properties'), dict) else {}
            facts = {}
            language = props.get('language_ietf') or props.get('language')
            if isinstance(language, str) and language:
                facts[f'{kind}.language'] = language
            flags = [name for key, name in (('default_track', 'default'), ('forced_track', 'forced'),
                                            ('flag_original', 'original'), ('flag_commentary', 'commentary'),
                                            ('flag_hearing_impaired', 'hearing impaired'),
                                            ('flag_visual_impaired', 'audio description')) if props.get(key) is True]
            if flags:
                facts[f'{kind}.flags'] = flags
            if facts:
                found[str(index)] = facts
    return {'streams': found}


def recording_facts(movie):
    """Camera, place and date from the file's own QuickTime tags, which FFprobe has already read."""
    tags = (movie or {}).get('format', {}).get('tags') if isinstance((movie or {}).get('format'), dict) else None
    tags = tags if isinstance(tags, dict) else {}
    lowered = {str(k).lower(): v for k, v in tags.items()}
    facts = {}
    make, model_ = lowered.get('com.apple.quicktime.make'), lowered.get('com.apple.quicktime.model')
    camera = ' '.join(str(p) for p in (make, model_) if p)
    if camera:
        facts['file.camera'] = camera
    if lowered.get('com.apple.quicktime.location.iso6709'):
        facts['file.place'] = lowered['com.apple.quicktime.location.iso6709']
    if lowered.get('com.apple.quicktime.creationdate'):
        facts['file.recorded'] = lowered['com.apple.quicktime.creationdate']
    return {'file': facts} if facts else {}


def top_level_boxes(path, limit=200):
    """The names of the first top-level boxes of an MP4 or MOV file, by reading box headers only."""
    names = []
    with open(path, 'rb') as handle:
        position = 0
        size_total = handle.seek(0, 2)
        while len(names) < limit and position < size_total:
            handle.seek(position)
            head = handle.read(16)
            if len(head) < 8:
                break
            size, name = struct.unpack('>I4s', head[:8])
            if size == 1 and len(head) >= 16:
                size = struct.unpack('>Q', head[8:16])[0]
            elif size == 0:
                size = size_total - position
            if size < 8:
                break
            names.append(name.decode('latin1'))
            position += size
    return names


def web_optimised_facts(path):
    names = top_level_boxes(path)
    if 'moov' not in names or 'mdat' not in names:
        return {}
    first = names.index('moov') < names.index('mdat')
    return {'file': {'file.streamable': 'Yes (the index is before the media)' if first else
                     'No (the index is after the media)'}}



def chapter_lists(document, info):
    """The chapter reader's document as lists of rows: each edition one list, nested chapters indented."""
    lists = []
    for number, edition in enumerate((document or {}).get('editions', []) or [], 1):
        rows, extra = [], 0

        def walk(items, depth):
            nonlocal extra
            for item in items or []:
                if len(rows) >= properties_model.MAX_ROWS:
                    extra += 1
                    continue
                names = item.get('names') or []
                label = '; '.join(f'{n.get("language", "und")}: {n.get("name", "")}' if len(names) > 1 else str(n.get('name', ''))
                                  for n in names if isinstance(n, dict))
                start = item.get('start') or 0
                end = item.get('end')
                length = properties_model.clock((end - start) / 1e9) if isinstance(end, (int, float)) and end >= start else ''
                rows.append([properties_model.clock(start / 1e9), '  ' * depth + label, length])
                walk(item.get('children'), depth + 1)

        walk(edition.get('chapters'), 0)
        title = f'Edition {number}' if len(document.get('editions', [])) > 1 else 'Chapters'
        names = [n.get('name') for n in edition.get('names', []) if isinstance(n, dict) and n.get('name')]
        if names:
            title += f' - {names[0]}'
        notes = []
        if edition.get('default'):
            notes.append('default edition')
        if edition.get('ordered'):
            notes.append('ordered edition')
        if edition.get('readOnly'):
            notes.append('read-only')
        lists.append({'title': title, 'rows': rows, 'note': ', '.join(notes)})
    return lists


def chapter_facts(worker, path):
    document, info = worker.read_chapter_document(path)
    return {'chapters': chapter_lists(document, info)}


def make_checks(worker, run_tool, path, movie, mediainfo=None):
    """[(name, function, limit seconds)] for this file."""
    suffix = Path(path).suffix.lower()
    checks = [('audio kind', lambda: audio_facts(worker, movie), 5),
              ('recording details', lambda: recording_facts(movie), 5)]
    video = any(kinds(s) == 'video' and not (s.get('disposition') or {}).get('attached_pic') for s in streams_of(movie))
    if video:
        checks.append(('HDR', lambda: hdr_facts(worker, path, movie), 15))
        checks.append(('caption', lambda: caption_facts(worker, path, movie), 20))
    if suffix in MKV_SUFFIXES:
        try:
            mkvmerge = worker.tool('mkvmerge')
        except Exception:  # noqa: BLE001 - not installed: the check is simply not offered
            mkvmerge = None
        if mkvmerge:
            checks.append(('Matroska details', lambda: matroska_facts(run_tool, mkvmerge, path, movie), 15))
    if suffix in QUICKTIME_SUFFIXES:
        checks.append(('web-optimised', lambda: web_optimised_facts(path), 5))
    if suffix in MKV_SUFFIXES | QUICKTIME_SUFFIXES:
        checks.append(('chapter', lambda: chapter_facts(worker, path), 30))
    return checks
