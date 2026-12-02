# Compare what a file held before and after a copy, so that a quiet loss is named (D-032, D-044).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""An inventory check for every path that writes a new file (metadata-and-formats E.1 step 1).

The older checks look at fields that were chosen one fault at a time. This one lists the details of a track that
a player or a later copy can use, and says in plain words what the new file no longer holds. A difference that a
container cannot avoid is named below with the measurement behind it and is not reported. Everything else is
returned as a short sentence that the caller puts through the same agreement as any other lost detail (D-032).

Nothing here runs a program except `unit_digests`, which asks FFmpeg for the SEI messages and parameter sets of
a video track, so that their loss cannot go unseen (F22, the plain copy hashed video without them).
"""
from fractions import Fraction
import hashlib
import re

# Units to compare inside a video stream: the message units (SEI), and the parameter sets (setup data).
UNIT_TYPES = {'h264': {'messages': '6', 'sets': '7|8', 'convert': 'h264_mp4toannexb'},
              'hevc': {'messages': '39|40', 'sets': '32|33|34', 'convert': 'hevc_mp4toannexb'}}
# A codec delay that differs by less than this is the same start: containers count it in their own clocks.
DELAY_TOLERANCE = Fraction(1, 1000)
# What the order of the two fields of an interlaced picture means. FFmpeg reads Matroska's value for "top field
# first" as tb and the same video in MP4 as tt (measured on one H.264 stream copied between MKV and MP4), so the
# families, not the exact letters, are compared.
TOP_FIRST, BOTTOM_FIRST = {'tt', 'tb'}, {'bb', 'bt'}
UNKNOWN = {None, '', 'unknown', 'unspecified', 'N/A'}
# Access-unit delimiters (H.264 unit type 9, HEVC 35) and filler data (12, 38) are never named as lost: mkvmerge drops
# both. Delimiters only mark where a picture starts in a raw stream, MKV and MP4 keep each picture as its own packet, and
# a transport stream writer puts them back. Filler data is NOT made again by anything: a constant-bit-rate file loses the
# padding that made it constant (measured: 49 filler units, about 488 KB, became none, 2.3 KB). Playback is unaffected,
# but the file is not byte-identical (D-108, D-111, tests/test_aud_filler.py). Do not add them to the unit checks.
# File tags that a muxer or a downloader writes about itself, not about the recording. Losing them loses nothing a
# person made, so they are not named (#177: AVI's ISFT, the encoder tag, the page address yt-dlp style tools add).
MUXER_TAGS = {'software', 'encoder', 'isft', 'encoded_by', 'purl', 'major_brand', 'minor_version',
              'compatible_brands', 'creation_time'}
# The encoded_by tag is ordinary text that a person may have written (a ripper's name, a credit). It is a muxer's own
# tag only when its value names software that is known to write it (#195).
KNOWN_SOFTWARE = ('lavf', 'lavc', 'handbrake', 'x264', 'x265', 'mkvtoolnix', 'libebml', 'libmatroska', 'ffmpeg')


def muxer_tag(key, values):
    """Whether a file tag is a program's note about itself. values is the tag's value or all of its values."""
    key = key.lower()
    if key not in MUXER_TAGS:
        return False
    if key != 'encoded_by':
        return True
    values = [values] if isinstance(values, str) else list(values)
    return all(any(name in str(value).lower() for name in KNOWN_SOFTWARE) for value in values)


def family(order):
    return 'top first' if order in TOP_FIRST else 'bottom first' if order in BOTTOM_FIRST else None


def field_order_loss(before, after):
    old, new = before.get('field_order'), after.get('field_order')
    if old in UNKNOWN or old == 'progressive' or family(old) is None:
        return None
    if family(old) == family(new):
        return None
    return f'field order ({family(old)} became {family(new) or "progressive or unknown"})'


def chroma_location_loss(before, after):
    old, new = before.get('chroma_location'), after.get('chroma_location')
    if old in UNKNOWN or old == new:
        return None
    return f'chroma location ({old} became {new or "unspecified"})'


def delay_loss(before, after):
    """The sound's start delay (a codec's priming), in seconds, must stay the same to within a millisecond."""
    old, new = before.get('initial_padding'), after.get('initial_padding')
    rate = int(before.get('sample_rate') or 0)
    if not old or not rate or old == new:
        return None
    # MP3's 1105 samples are the decoder's own constant, which a raw MP3 file does not state (measured: an MKV with
    # MP3 read 1105, the MP3 file made from it read none, and it plays the same).
    if before.get('codec_name') == 'mp3':
        return None
    if new is not None and abs(Fraction(int(old) - int(new), rate)) <= DELAY_TOLERANCE:
        return None
    return f'start delay of the sound ({old} samples became {new or 0})'


def plain_fields(before, after):
    """Fields that must be equal when the source gave a value."""
    lost = []
    # Sample format and bit depth are left out on purpose: the same sound reads as s32 and s32p, or 24 and 32 bits,
    # in different containers, and the decoded-sound checks cover it.
    for field, words in (('closed_captions', 'closed captions flag'), ('film_grain', 'film grain flag')):
        old, new = before.get(field), after.get(field)
        if old in UNKNOWN or old in (0, '0') or old == new:
            continue
        lost.append(f'{words} ({old} became {new if new not in UNKNOWN else "unspecified"})')
    return lost


def stream_losses(before, after):
    """What the written track no longer holds compared with the one it came from, as short phrases."""
    kind = before.get('codec_type')
    found = []
    if kind == 'video':
        found += [field_order_loss(before, after), chroma_location_loss(before, after)]
    elif kind == 'audio':
        found += [delay_loss(before, after)]
    found += plain_fields(before, after)
    return [item for item in found if item]


def file_losses(before, after):
    """File-level things: several programmes mixed into one file."""
    found = []
    programmes = int(before.get('format', {}).get('nb_programs') or 0)
    if programmes > 1:
        found.append(f'{programmes} programmes, which are mixed into one file')
    return found


def name_losses(old, new, tags):
    """A track's language and title. `tags` turns a probed item into its user tags without the muxer's own."""
    found = []
    held, written = tags(old), tags(new)
    for field in ('language', 'title'):
        value = held.get(field)
        # An unset language ('und') is the same as none. MP4 and MOV keep a title as the handler's name or as the
        # 'name' entry that FFmpeg reads back, and the track's name is therefore never lost there (D-114).
        if value in (None, '', 'und'):
            continue
        if written.get(field) != value and not (field == 'title' and value in (written.get('handler_name'),
                                                                               written.get('name'))):
            found.append(f'{field} ({value})')
    return found


def losses(pairs, before, after, tags=None):
    """Phrases for every track pair given as (source stream, written stream, number to name it by), then the file."""
    named = []
    for old, new, number in pairs:
        label = f'{old.get("codec_type", "track")} track {number}'
        named += [f'{label}: {phrase}' for phrase in stream_losses(old, new)]
        if tags:
            named += [f'{label}: {phrase}' for phrase in name_losses(old, new, tags)]
    if tags:
        old_tags, new_tags = tags(before['format']), tags(after['format'])
        named += [f'file tag {key}' for key, value in old_tags.items()
                  if new_tags.get(key) != value and new_tags.get(key.replace(' ', '_')) != value
                  and not muxer_tag(key, old_tags[key])]
        if len(before.get('chapters', [])) != len(after.get('chapters', [])):
            named.append('chapters')
    return named + file_losses(before, after)


def unit_command(ffmpeg, path, index, codec, kind, form):
    """FFmpeg arguments that print only the SEI messages ('messages') or parameter sets ('sets') of a video track.

    `form` is 'md5' for one digest of the whole sequence, or 'raw' for the bytes in Annex B form."""
    wanted = UNIT_TYPES[codec]
    filters = f'{wanted["convert"]},filter_units=pass_types={wanted[kind]}'
    tail = ('-f', 'md5', 'pipe:1') if form == 'md5' else ('-f', codec, 'pipe:1')
    return [ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy', '-bsf:v', filters,
            *tail]


def split_units(data):
    """The units of an Annex B byte string, each without its start code."""
    starts = [match.end() for match in re.finditer(rb'\x00\x00\x01', data)]
    ends = [match.start() for match in re.finditer(rb'\x00\x00\x01', data)][1:] + [len(data)]
    return [data[start:end].rstrip(b'\x00') for start, end in zip(starts, ends)]


def unit_digests(run_bytes, run_text, ffmpeg, path, index, codec):
    """(digest of the SEI messages in order, set of hashes of the distinct parameter sets) for one video track.

    `run_text` runs a command and returns its text; `run_bytes` returns its raw output. Both raise on failure."""
    messages = run_text(*unit_command(ffmpeg, path, index, codec, 'messages', 'md5')).strip()
    sets = {hashlib.sha256(unit).hexdigest() for unit in
            split_units(run_bytes(*unit_command(ffmpeg, path, index, codec, 'sets', 'raw')))}
    return messages, sets


def unit_losses(before, after):
    """Phrases for what the written track lacks of the source's own SEI messages and parameter sets."""
    found = []
    old_messages, old_sets = before
    new_messages, new_sets = after
    empty = hashlib.md5(b'', usedforsecurity=False).hexdigest()
    if old_messages.replace('MD5=', '') not in (empty, '') and old_messages != new_messages:
        found.append('the SEI messages inside the video (such as captions, HDR details and markers)')
    if old_sets - new_sets:
        found.append(f'{len(old_sets - new_sets)} parameter set(s) inside the video')
    return found
