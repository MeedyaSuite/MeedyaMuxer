# Compare what a file held before and after a copy, so that a quiet loss is named (D-032, D-044).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: src/engine/remux_helper.py calls `losses` and `unit_losses` after every write of a new file (remux, join, trim,
# audio export) and feeds the phrases into the shared lost-detail agreement (src/engine/loss_items.py, which needs an entry for
# every phrase made here). `unit_digests` is the only function that starts a program (FFmpeg, through callbacks the
# caller passes in, so tests can fake them). Every other function is pure: it takes ffprobe-style dicts and returns text.
"""An inventory check for every path that writes a new file (metadata-and-formats E.1 step 1).

The older checks look at fields that were chosen one fault at a time. This one lists the details of a track that
a player or a later copy can use, and says in plain words what the new file no longer holds. A difference that a
container cannot avoid is named below with the measurement behind it and is not reported. Everything else is
returned as a short sentence that the caller puts through the same agreement as any other lost detail (D-032).

Nothing here runs a program except `unit_digests`, which asks FFmpeg for the SEI messages and parameter sets of
a video track, so that their loss cannot go unseen (F22, the plain copy hashed video without them).
"""
# Fraction gives exact rational arithmetic, so a delay in samples divided by a sample rate is compared without float
# rounding (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction
# hashlib makes the SHA-256 and MD5 digests that compare SEI messages and parameter sets
# (https://docs.python.org/3/library/hashlib.html).
import hashlib
# re finds the Annex B start codes when a raw video byte stream is split into units
# (https://docs.python.org/3/library/re.html).
import re

# Units to compare inside a video stream: the message units (SEI), and the parameter sets (setup data).
# Each value is a filter_units type list for FFmpeg's bitstream filters (https://ffmpeg.org/ffmpeg-bitstream-filters.html).
# H.264 unit type 6 is SEI, 7 and 8 are the sequence and picture parameter sets. HEVC 39 and 40 are prefix and suffix SEI,
# 32, 33 and 34 are the video, sequence and picture parameter sets. 'convert' names the filter that turns MP4-style
# length-prefixed units into Annex B (start-code) form first, so an MP4 source and an MKV source compare equal.
UNIT_TYPES = {'h264': {'messages': '6', 'sets': '7|8', 'convert': 'h264_mp4toannexb'},
              'hevc': {'messages': '39|40', 'sets': '32|33|34', 'convert': 'hevc_mp4toannexb'}}
# A codec delay that differs by less than this is the same start: containers count it in their own clocks.
DELAY_TOLERANCE = Fraction(1, 1000)
# What the order of the two fields of an interlaced picture means. FFmpeg reads Matroska's value for "top field
# first" as tb and the same video in MP4 as tt (measured on one H.264 stream copied between MKV and MP4), so the
# families, not the exact letters, are compared.
# Two sets, one per family: FFmpeg's codes say which field is stored first and which is shown first (tt, tb, bb, bt).
TOP_FIRST, BOTTOM_FIRST = {'tt', 'tb'}, {'bb', 'bt'}
# What ffprobe prints when it has no information. A missing source value is never reported as lost: there is nothing to lose.
UNKNOWN = {None, '', 'unknown', 'unspecified', 'N/A'}
# Access-unit delimiters (H.264 unit type 9, HEVC 35) and filler data (12, 38) are never named as lost: mkvmerge drops
# both. Delimiters only mark where a picture starts in a raw stream, MKV and MP4 keep each picture as its own packet, and
# a transport stream writer puts them back. Filler data is NOT made again by anything: a constant-bit-rate file loses the
# padding that made it constant (measured: 49 filler units, about 488 KB, became none, 2.3 KB). Playback is unaffected,
# but the file is not byte-identical (D-108, D-111, tests/test_aud_filler.py). Do not add them to the unit checks.
# File tags that a muxer or a downloader writes about itself, not about the recording. Losing them loses nothing a
# person made, so they are not named (#177: AVI's ISFT, the encoder tag, the page address yt-dlp style tools add).
# Lower-case tag names, compared case-insensitively because `muxer_tag` lower-cases the key before testing membership.
MUXER_TAGS = {'software', 'encoder', 'isft', 'encoded_by', 'purl', 'major_brand', 'minor_version',
              'compatible_brands', 'creation_time'}
# The encoded_by tag is ordinary text that a person may have written (a ripper's name, a credit). It is a muxer's own
# tag only when its value names software that is known to write it (#195).
# Lower-case fragments of program names. A tuple, because it is only scanned in order with `in` and never looked up by key.
KNOWN_SOFTWARE = ('lavf', 'lavc', 'handbrake', 'x264', 'x265', 'mkvtoolnix', 'libebml', 'libmatroska', 'ffmpeg')


# Decides whether one file tag is a program's note about itself, and so is not worth naming as lost.
# Input: key is the tag name in any case; values is one string or a list of strings (some containers give several values).
# Output: True for a muxer's own note, False for something a person may have written.
# Rule (#195): every MUXER_TAGS key is a note whatever its value, except encoded_by, which counts only when EVERY value
# names known software.
def muxer_tag(key, values):
    """Whether a file tag is a program's note about itself. values is the tag's value or all of its values."""
    # Lower-case so 'Encoder', 'ENCODER' and 'encoder' all match; ffprobe's capitalisation differs between containers.
    key = key.lower()
    # A key outside the muxer list is a real tag, so it is not a muxer note.
    if key not in MUXER_TAGS:
        # Not a muxer note: the caller names it as lost if it vanished.
        return False
    # Every muxer key other than encoded_by is a note whatever its value.
    if key != 'encoded_by':
        # Always a muxer note.
        return True
    # Accept one string or a list: a bare str would otherwise be walked character by character.
    values = [values] if isinstance(values, str) else list(values)
    # all() over any(): one value that names no known software (a person's credit) keeps the tag reportable.
    return all(any(name in str(value).lower() for name in KNOWN_SOFTWARE) for value in values)


# Reduces a field-order code to 'top first', 'bottom first' or None (progressive, unknown or missing).
# Input: order, ffprobe's field_order string or None. Output: the family name or None. Used so that tt and tb count as equal.
def family(order):
    # Chained conditional expression: top family, else bottom family, else None.
    return 'top first' if order in TOP_FIRST else 'bottom first' if order in BOTTOM_FIRST else None


# Names a lost field order for interlaced video. Inputs: before and after are ffprobe stream dicts. Output: a phrase such as
# 'field order (top first became bottom first)', or None. A progressive, unknown or unreadable source gives None because
# there is no order to keep; a wrong order would make interlaced motion judder on playback.
def field_order_loss(before, after):
    # Source value (old) and written value (new), read together; a missing key gives None.
    old, new = before.get('field_order'), after.get('field_order')
    # No usable interlace information in the source (unknown, progressive, or a code outside the four known ones): nothing to keep.
    if old in UNKNOWN or old == 'progressive' or family(old) is None:
        # Report nothing.
        return None
    # Same family on both sides counts as kept (tt versus tb is the measured container difference above).
    if family(old) == family(new):
        # Kept.
        return None
    # Lost or changed; a written value with no family is shown as 'progressive or unknown'.
    return f'field order ({family(old)} became {family(new) or "progressive or unknown"})'


# Names a changed chroma location: where the colour samples of 4:2:0 video sit relative to the brightness samples.
# Inputs: ffprobe stream dicts. Output: a phrase or None. A source with no value, or an unchanged value, is not a loss.
def chroma_location_loss(before, after):
    # Source value (old) and written value (new).
    old, new = before.get('chroma_location'), after.get('chroma_location')
    # The source says nothing, or the value is unchanged.
    if old in UNKNOWN or old == new:
        # Report nothing.
        return None
    # Report the change; an empty written value is shown as 'unspecified'.
    return f'chroma location ({old} became {new or "unspecified"})'


# Names a changed start delay of the sound. Inputs: ffprobe audio stream dicts, using initial_padding (samples) and
# sample_rate (Hz). Output: a phrase, or None when the delay is unchanged, absent in the source, or MP3's built-in constant.
def delay_loss(before, after):
    """The sound's start delay (a codec's priming), in seconds, must stay the same to within a millisecond."""
    # Encoder delay in samples, from the source and the written file.
    old, new = before.get('initial_padding'), after.get('initial_padding')
    # Sample rate in Hz, needed to turn samples into seconds; `or 0` tolerates a missing or None value.
    rate = int(before.get('sample_rate') or 0)
    # No delay in the source, no usable rate (avoids dividing by zero below), or an identical value: nothing to report.
    if not old or not rate or old == new:
        # Report nothing.
        return None
    # MP3's 1105 samples are the decoder's own constant, which a raw MP3 file does not state (measured: an MKV with
    # MP3 read 1105, the MP3 file made from it read none, and it plays the same).
    # Exempt codec: see the measurement above.
    if before.get('codec_name') == 'mp3':
        # Report nothing.
        return None
    # Exact difference in seconds (Fraction, no float rounding); a written value that is missing is NOT forgiven by this test.
    if new is not None and abs(Fraction(int(old) - int(new), rate)) <= DELAY_TOLERANCE:
        # Within one millisecond: the same start.
        return None
    # Report both values in samples; a missing written value is shown as 0.
    return f'start delay of the sound ({old} samples became {new or 0})'


# Names flag fields that must stay equal when the source gave a value. Inputs: ffprobe stream dicts. Output: list of
# phrases (empty if none). Covers the closed-captions flag (captions carried inside the video) and the film-grain flag
# (grain synthesis data that a decoder re-applies).
def plain_fields(before, after):
    """Fields that must be equal when the source gave a value."""
    # Findings, built up by the loop below.
    lost = []
    # Sample format and bit depth are left out on purpose: the same sound reads as s32 and s32p, or 24 and 32 bits,
    # in different containers, and the decoded-sound checks cover it.
    # One pass per (ffprobe key, wording for the sentence) pair.
    for field, words in (('closed_captions', 'closed captions flag'), ('film_grain', 'film grain flag')):
        # Source value (old) and written value (new) for this field.
        old, new = before.get(field), after.get(field)
        # Skip when the source had no information, had the flag off (the tuple covers the number and its string form, because
        # ffprobe prints either), or the value is unchanged.
        if old in UNKNOWN or old in (0, '0') or old == new:
            # Nothing lost for this field.
            continue
        # Record the loss; an unknown written value is shown as 'unspecified'.
        lost.append(f'{words} ({old} became {new if new not in UNKNOWN else "unspecified"})')
    # Hand the phrases back (an empty list means nothing was lost).
    return lost


# Gathers every per-track loss for one source and written track. Inputs: before and after, ffprobe stream dicts.
# Output: list of short phrases. Video gets the interlace and chroma checks, audio gets the start-delay check, and every
# kind gets the plain flag checks.
def stream_losses(before, after):
    """What the written track no longer holds compared with the one it came from, as short phrases."""
    # 'video', 'audio', 'subtitle' and so on, from the source track.
    kind = before.get('codec_type')
    # Collected results; the checks may add None, which is removed at the end.
    found = []
    # Video checks.
    if kind == 'video':
        # Each check returns a phrase or None; += on a list appends every item of the new list.
        found += [field_order_loss(before, after), chroma_location_loss(before, after)]
    # Audio check.
    elif kind == 'audio':
        # Only the start delay applies to sound.
        found += [delay_loss(before, after)]
    # The flag checks apply to every kind of track; they return a list, so += adds each phrase.
    found += plain_fields(before, after)
    # List comprehension that drops the None (and empty) entries.
    return [item for item in found if item]


# Reports losses that belong to the whole file rather than one track. Inputs: before and after, whole-file ffprobe dicts
# (only before is read; after keeps the signature the same as the other checks). Output: list of phrases. A file with
# several programmes (a transport-stream feature) is written as one programme, which is named here.
def file_losses(before, after):
    """File-level things: several programmes mixed into one file."""
    # Findings, returned at the end.
    found = []
    # Programme count of the source; ffprobe may omit the key, so default to 0.
    programmes = int(before.get('format', {}).get('nb_programs') or 0)
    # More than one programme means they were mixed together.
    if programmes > 1:
        # Say how many.
        found.append(f'{programmes} programmes, which are mixed into one file')
    # Return the list of messages.
    return found


# Names a track whose language or title did not survive. Inputs: old and new are ffprobe stream dicts; tags is a callable
# (supplied by remux_helper) that turns a stream or format dict into its user tags without the muxer's own.
# Output: list of phrases such as 'title (Commentary)'. Rule (D-114): an MP4/MOV title may live in the handler name.
def name_losses(old, new, tags):
    """A track's language and title. `tags` turns a probed item into its user tags without the muxer's own."""
    # Findings, returned at the end.
    found = []
    # User tags of the source track and of the written track.
    held, written = tags(old), tags(new)
    # Language and title are the two names a person sees in a player's track menu.
    for field in ('language', 'title'):
        # What the source had for this field.
        value = held.get(field)
        # An unset language ('und') is the same as none. MP4 and MOV keep a title as the handler's name or as the
        # 'name' entry that FFmpeg reads back, and the track's name is therefore never lost there (D-114).
        # Nothing was set in the source, so nothing can be lost.
        if value in (None, '', 'und'):
            # Go on to the next field.
            continue
        # Lost when the written value differs, unless it is a title kept as the MP4 handler name or the 'name' entry.
        if written.get(field) != value and not (field == 'title' and value in (written.get('handler_name'),
                                                                               written.get('name'))):
            # Record which field and the value that was lost.
            found.append(f'{field} ({value})')
    # Hand the findings back.
    return found


# Main entry point: every detail the written file lacks, as phrases. Inputs: pairs is a list of (source stream, written
# stream, track number to show); before and after are whole-file ffprobe dicts; tags is the user-tag extractor, or None to
# skip the name, file tag and chapter checks. Output: list of strings, track phrases prefixed with the track label.
def losses(pairs, before, after, tags=None):
    """Phrases for every track pair given as (source stream, written stream, number to name it by), then the file."""
    # The growing result list.
    named = []
    # One iteration per matched pair of source and written tracks.
    for old, new, number in pairs:
        # Label such as 'video track 1'; 'track' if codec_type is missing.
        label = f'{old.get("codec_type", "track")} track {number}'
        # Add this pair's phrases, each prefixed with the label.
        named += [f'{label}: {phrase}' for phrase in stream_losses(old, new)]
        # The name checks need the tag extractor.
        if tags:
            # Add language and title phrases.
            named += [f'{label}: {phrase}' for phrase in name_losses(old, new, tags)]
    # The file tag and chapter checks need the tag extractor too.
    if tags:
        # User tags of the source file and the written file (their format sections).
        old_tags, new_tags = tags(before['format']), tags(after['format'])
        # A file tag is lost when its value differs (also trying the key with spaces turned into underscores, because some
        # containers rename keys) and it is not a muxer's own note.
        named += [f'file tag {key}' for key, value in old_tags.items()
                  if new_tags.get(key) != value and new_tags.get(key.replace(' ', '_')) != value
                  and not muxer_tag(key, old_tags[key])]
        # Chapters are compared by count only, not by their times or titles.
        if len(before.get('chapters', [])) != len(after.get('chapters', [])):
            # The number of chapters changed.
            named.append('chapters')
    # Add the file-level losses (programmes) and return everything.
    return named + file_losses(before, after)


# Builds the FFmpeg command line that prints only one kind of unit from one video track. Inputs: ffmpeg is the program
# path, path the media file, index the stream index, codec 'h264' or 'hevc', kind 'messages' or 'sets', form 'md5' or
# 'raw'. Output: an argument list for subprocess (no shell). Units are copied, not decoded (-c copy); -f md5 prints one
# hash of everything and -f h264 or -f hevc prints the raw Annex B bytes (https://ffmpeg.org/ffmpeg.html).
def unit_command(ffmpeg, path, index, codec, kind, form):
    """FFmpeg arguments that print only the SEI messages ('messages') or parameter sets ('sets') of a video track.

    `form` is 'md5' for one digest of the whole sequence, or 'raw' for the bytes in Annex B form."""
    # Unit types for this codec; a KeyError here means an unsupported codec was passed in.
    wanted = UNIT_TYPES[codec]
    # Filter chain: convert to Annex B first, then keep only the wanted unit types.
    filters = f'{wanted["convert"]},filter_units=pass_types={wanted[kind]}'
    # Output muxer arguments: md5 for a digest, otherwise the raw codec stream; both go to stdout (pipe:1).
    tail = ('-f', 'md5', 'pipe:1') if form == 'md5' else ('-f', codec, 'pipe:1')
    # Quiet logging, no stdin reads (so it can never wait for a key), pick the one stream, copy it, apply the filter chain.
    return [ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy', '-bsf:v', filters,
            *tail]


# Cuts an Annex B byte string into its units. Input: data (bytes). Output: list of bytes, each without its 00 00 01 start
# code and without trailing zero bytes (which belong to a four-byte start code or to padding).
def split_units(data):
    """The units of an Annex B byte string, each without its start code."""
    # Offset just after every start code: where each unit begins.
    starts = [match.end() for match in re.finditer(rb'\x00\x00\x01', data)]
    # Offset of every start code after the first: where the previous unit ends; the last unit runs to the end of the data.
    ends = [match.start() for match in re.finditer(rb'\x00\x00\x01', data)][1:] + [len(data)]
    # Pair each begin with its end and strip trailing zeros so a four-byte start code (00 00 00 01) leaves no stray byte.
    return [data[start:end].rstrip(b'\x00') for start, end in zip(starts, ends)]


# The only place the inventory runs FFmpeg. Inputs: run_bytes and run_text are callables that run a command (raising on
# failure) and return raw bytes or text; ffmpeg, path, index and codec are as in `unit_command`. Output: (md5 line of the
# SEI messages in order, set of SHA-256 hashes of the distinct parameter sets). Hashing each set separately means a
# repeated set counts once and the order does not matter.
def unit_digests(run_bytes, run_text, ffmpeg, path, index, codec):
    """(digest of the SEI messages in order, set of hashes of the distinct parameter sets) for one video track.

    `run_text` runs a command and returns its text; `run_bytes` returns its raw output. Both raise on failure."""
    # Messages are compared in order, so FFmpeg hashes the whole sequence; strip() removes the trailing newline.
    messages = run_text(*unit_command(ffmpeg, path, index, codec, 'messages', 'md5')).strip()
    # Parameter sets are compared as a set of per-unit hashes (set comprehension of hex SHA-256 digests).
    sets = {hashlib.sha256(unit).hexdigest() for unit in
            split_units(run_bytes(*unit_command(ffmpeg, path, index, codec, 'sets', 'raw')))}
    # Hand both values back.
    return messages, sets


# Compares two results of `unit_digests`. Inputs: before and after are the (messages, sets) pairs of the source and the
# written track. Output: list of phrases, empty when nothing the source carried is missing. Extra units in the written
# file are ignored.
def unit_losses(before, after):
    """Phrases for what the written track lacks of the source's own SEI messages and parameter sets."""
    # Findings, returned at the end.
    found = []
    # The source's digest and parameter-set hashes.
    old_messages, old_sets = before
    # The written track's digest and parameter-set hashes.
    new_messages, new_sets = after
    # MD5 of empty input, to recognise a source that had no SEI messages. usedforsecurity=False: it is only a fingerprint.
    empty = hashlib.md5(b'', usedforsecurity=False).hexdigest()
    # Lost when the source had messages and the written digest differs (FFmpeg prefixes its md5 line with 'MD5=').
    if old_messages.replace('MD5=', '') not in (empty, '') and old_messages != new_messages:
        # Name the loss in plain words.
        found.append('the SEI messages inside the video (such as captions, HDR details and markers)')
    # Set difference: parameter sets the source had and the written file lacks.
    if old_sets - new_sets:
        # Say how many.
        found.append(f'{len(old_sets - new_sets)} parameter set(s) inside the video')
    # Hand the findings back.
    return found
