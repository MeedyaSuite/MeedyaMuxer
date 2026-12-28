# Keep a recording's device, place, camera and date details when its tracks are copied to a new file.
# Copyright © 2026 MWBM Partners. All rights reserved.

# Purpose and place in the project: when the app copies the tracks of a QuickTime-family recording (MOV, MP4, M4A,
# M4V and relatives) into a new file, FFmpeg quietly drops or rewrites many details that describe the recording
# itself: camera make and model, lens, GPS position, the recording date with its time zone, cover pictures, and
# timed data tracks. This module (a) lists those details for a source file (inventory), (b) works out which of them a
# finished output no longer holds (lost, doubled, expected_loss), so the app can warn the user or refuse before the job
# runs, (c) adds FFmpeg options that keep what can be kept as text tags (with_program_tags, tag_options,
# creation_date_options), and (d) for MOV, MP4 and M4A outputs rewrites the output's movie index in place so the
# missing boxes and the original creation times are put back (restore).
# Main entry points: applies, checked, inventory, lost, expected_loss, all_names, restore, with_program_tags,
# guide_tags, lost_text_tags. Callers are the remux worker in remux_helper.py and the checks in inventory.py and
# plain_copy.py; the box reading and writing helpers come from library_metadata.py (imported here as `library`).
# Terms: a "box" (QuickTime calls it an "atom") is a size, a four-letter type and a payload; "moov" is the movie
# index box that holds the track list and the metadata; "meta" and "udta" (user data) hold tags; "keys" and "ilst"
# are the keyed tag list; "trak" is one track. See the QuickTime File Format specification:
# https://developer.apple.com/documentation/quicktime-file-format and the ISO base media file format description:
# https://www.loc.gov/preservation/digital/formats/fdd/fdd000079.shtml
"""QuickTime-family files record details such as the camera, the lens, the location and the recording date.

They are held in metadata boxes on the whole file and on single tracks, and in the creation times.
For MOV, MP4 and M4A outputs the missing boxes and the times are put back after the copy. For other
outputs, what can be kept as text tags is checked, and everything else is named before the job runs.
"""
# Standard library imports. Counter counts repeated tag values (see doubled); hashlib gives SHA-256 digests so
# big tag values can be compared cheaply; json parses ffprobe output; datetime handles creation dates.
from collections import Counter
# hashlib: SHA-256 digests (https://docs.python.org/3/library/hashlib.html).
import hashlib
# json: parses ffprobe output (https://docs.python.org/3/library/json.html).
import json
# datetime and timezone: creation dates (https://docs.python.org/3/library/datetime.html).
from datetime import datetime, timezone
# Path: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# re finds com.apple.* names inside sample descriptions; shutil.which locates ffprobe; secrets makes a random name
# for the temporary file used in restore; struct reads and writes big-endian box numbers; subprocess runs ffprobe and
# ffmpeg; tempfile makes the scratch folder for the trial copy (see _trial_losses).
import re
# shutil.which finds ffprobe on the PATH (https://docs.python.org/3/library/shutil.html).
import shutil
# secrets gives the random name of the temporary file used in restore (https://docs.python.org/3/library/secrets.html).
import secrets
# struct reads and writes big-endian box numbers (https://docs.python.org/3/library/struct.html).
import struct
# subprocess runs ffprobe and ffmpeg (https://docs.python.org/3/library/subprocess.html).
import subprocess
# tempfile makes the scratch folder for the trial copy (https://docs.python.org/3/library/tempfile.html).
import tempfile

# Project modules. inventory (as inventory_rules) says which tags are a muxer's note about itself; library_metadata
# (as library) holds the box reader and writer used everywhere below; plain_damage turns low-level parse errors into
# one plain message; plain_copy lists the input file types that are copied as they are.
import inventory as inventory_rules
# library_metadata is imported under the short name `library`: the box reader and writer.
import library_metadata as library
# plain_damage turns low-level parse errors into one plain message.
from damaged_input import plain_damage
# plain_copy lists the input file types that are copied as they are.
import plain_copy

# File types that can hold these boxes.
QUICKTIME_FAMILY = {'.mov', '.mp4', '.m4v', '.m4a', '.m4b', '.qta', '.3gp', '.3g2'}
# Output types where details can be put back exactly.
EXACT_OUTPUTS = {'.mov', '.mp4', '.m4a', '.m4v'}
# Tags that describe the file's wrapping, not the recording.
WRAPPER_KEYS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder'}
# The name used for the file's creation date in the inventory (it is not a tag, it is the mvhd time).
CREATED = 'file creation date'
# Marks a user-data entry whose name a tag in a metadata list already has.
USER_TEXT = 'udta:'
# Tags written by a program about the file's own packaging. Losing them loses nothing about the recording.
PACKAGING_TAGS = WRAPPER_KEYS | {'software', 'encoder', 'isft', 'encoded_by', 'purl', 'handler_name', 'vendor_id', 'duration', 'language', 'bps', 'number_of_frames',
                                 'number_of_bytes', '_statistics_tags', '_statistics_writing_app',
                                 '_statistics_writing_date_utc', 'variant_bitrate', 'service_name',
                                 'service_provider'}
# Timed data tracks record things moment by moment. Known kinds, by part of their key name.
TIMED_NAMES = (('cinematic-audio', 'Audio Mix data'), ('detected-face', 'face detection data'),
               ('video-orientation', 'orientation changes'), ('live-photo', 'Live Photo data'),
               ('illuminance', 'light level data'), ('milli-lux', 'light level data'),
               ('segment-identifier', 'recording segment data'), ('location', 'location track'))
# Plain-English names for the tag keys and four-letter codes a person may see in a warning, so that the user reads
# "device maker" and not "com.apple.quicktime.make". Keys not listed here are shown as they are (see _name).
NAMES = {
    # Apple's keyed (com.apple.quicktime.*) tags: location, device, software, recording date and lens details.
    'com.apple.quicktime.location.ISO6709': 'location (GPS)',
    'com.apple.quicktime.location.accuracy.horizontal': 'location accuracy',
    'com.apple.quicktime.make': 'device maker',
    'com.apple.quicktime.model': 'device model',
    'com.apple.quicktime.software': 'device software version',
    'com.apple.quicktime.creationdate': 'recording date and time zone',
    'com.apple.quicktime.camera.lens_model': 'camera lens',
    'com.apple.quicktime.camera.focal_length.35mm_equivalent': 'focal length',
    # Voice Memos transcript tag, then the four-letter codes of the older iTunes-style tags (the (c) sign is the byte
    # 0xA9 in the code). The 'covr' code is the list of cover pictures.
    'com.apple.VoiceMemos.tsrp': 'Voice Memos transcript',
    '©xyz': 'location (GPS)',
    'covr': 'cover pictures',
    '©nam': 'title',
    '©ART': 'artist',
    '©cmt': 'comment',
    '©day': 'release date',
    'hdvd': 'video quality tag',
    'stik': 'media kind',
    # More iTunes-style codes: device make, model and software, the writing program, album, genre, composer, copyright.
    '©mak': 'device maker',
    '©mod': 'device model',
    '©swr': 'device software version',
    '©too': 'the program that wrote the file',
    '©alb': 'album',
    '©gen': 'genre',
    '©wrt': 'composer',
    '©cpy': 'copyright',
    'cprt': 'copyright',
    # Descriptions, credits and the name/title/author/performer codes used by QuickTime text entries and 3GPP files.
    'desc': 'description',
    'ldes': 'long description',
    '©dir': 'director',
    '©prd': 'producer',
    '©inf': 'information',
    '©lyr': 'lyrics',
    'name': 'name',
    'titl': 'title',
    'auth': 'author',
    'perf': 'performer',
    'dscp': 'description',
}
# Free-form tags in an iTunes-style list share one box name, so each is known here by its own domain and name.
FREEFORM = '----:'


# applies(source): True when the file's extension is in QUICKTIME_FAMILY, that is a file whose movie index can be read
# by this module. Decides by name only; the file is not opened. Input is a path or string; no side effects.
def applies(source):
    # True when the file name ends with a QuickTime-family extension (lower-cased first).
    return Path(source).suffix.lower() in QUICKTIME_FAMILY


# checked(source): True for files this module can check: the QuickTime family, plus the other input types that
# plain_copy copies as they are (their details are text tags that ffprobe reports). Name-based; no side effects.
def checked(source):
    # Both parts are cheap extension tests, so the whole function never touches the disk.
    """QuickTime-family files, and the other inputs that are copied as they are (their text tags)."""
    # A QuickTime-family file, or one of the other inputs copied as they are.
    return applies(source) or Path(source).suffix.lower() in plain_copy.OTHER_INPUTS


# User-data entries that are not about the recording: padding, streaming hints, a player's window and playback
# state, and the chapter list, which is checked as chapters. Everything else, including a camera maker's own
# entries, counts as a recording detail.
NOT_DETAILS = {b'free', b'skip', b'hnti', b'hinf', b'WLOC', b'LOOP', b'SelO', b'AllF', b'chpl'}


# _describes(kind): True when a user-data child of this type is a recording detail: not a 'meta' box (those are
# read separately as tag lists) and not one of the NOT_DETAILS types. Pure function.
def _describes(kind):
    # Everything except the 'meta' box and the NOT_DETAILS types.
    return kind != b'meta' and kind not in NOT_DETAILS


# _readable(text): make tag text safe to show and to pass on a command line, by replacing every unprintable
# character with a visible \xNN spelling. Returns a new string; pure function.
def _readable(text):
    """Text that can be shown and passed on: control characters (such as a four-byte kind of zeros) are spelt out."""
    # Generator expression: keep printable characters, spell out the rest as backslash-x plus two hex digits
    # (ord gives the character's number; :02x pads to two lowercase hex digits).
    return ''.join(char if char.isprintable() else f'\\x{ord(char):02x}' for char in text)


# _name(key): the plain-English name of an inventory key, for warnings. Handles the udta: prefix, free-form
# '----:domain:name' keys, the known NAMES table, and falls back to the key itself made readable.
def _name(key):
    # Drop the udta: marker (str.removeprefix, Python 3.9+) so both forms of a tag are named the same way.
    key = key.removeprefix(USER_TEXT)
    # Free-form keys carry their domain and name after the prefix.
    if key.startswith(FREEFORM):
        # Split once at the first colon: domain before it, tag name after it (the name may itself contain colons).
        domain, name = key[len(FREEFORM):].split(':', 1)
        # The cover-picture names record that this app stores as a tag gets a fixed plain name.
        if name == library.COVER_DETAILS_LABEL:
            # Return the fixed plain name.
            return 'cover picture names'
        # An entry whose name is empty or only spaces is still shown, and says so (P19, #72).
        # Make the name printable, or say there is none when it is blank.
        shown = _readable(name) if name.strip() else '(no name)'
        # Show the name with the domain when the tag has one (typographic quotes are deliberate in this user-facing text).
        return f'the custom tag “{shown}” ({_readable(domain)})' if domain else f'the custom tag “{shown}”'
    # Known keys get their plain name; unknown keys are shown as they are, made printable. The `or` also covers a
    # known key mapped to an empty string.
    return NAMES.get(key) or _readable(key)


# The name a person would use for a detail, by the key the inventory holds it under.
# detail_name(key): public wrapper over _name for other modules, so they do not use a private function.
def detail_name(key):
    # Just delegate: the one place that builds names stays _name.
    return _name(key)


# The name under which FFmpeg reports a detail as a text tag.
# _text_key(key): turn an inventory key into the lower-case tag name that ffprobe prints for the same detail, so a
# source detail can be looked up in the tags of an output (see lost).
def _text_key(key):
    # Remove the udta: marker so a user-data text entry and a list tag of one name are looked up under one name.
    key = key.removeprefix(USER_TEXT)
    # A free-form key is reported by FFmpeg under the tag's name alone, without the domain.
    if key.startswith(FREEFORM):
        # Take the text after the first colon that follows the domain.
        key = key[len(FREEFORM):].split(':', 1)[1]
    # ffprobe prints tag names in a case that varies by container, so compare in lower case.
    return key.lower()


# _listed(entries): read an iTunes-style list (its child boxes as (type, payload) pairs) into {tag: payload}.
# Ordinary tags are keyed by their four-letter code (decoded as latin1 so the 0xA9 byte survives); each free-form
# tag ('----') is keyed by its own domain and name so two different free-form tags never collide.
def _listed(entries):
    """An iTunes-style list as {tag: value}, with every free-form tag under its own domain and name."""
    # Dictionary to fill: tag key -> value.
    found = {}
    # Walk the list's child boxes in file order.
    for kind, value in entries:
        # latin1 maps every byte to one character, so codes such as the (c)-sign ones decode without error.
        key = kind.decode('latin1')
        # '----' is the free-form box: its payload holds 'mean' (domain) and 'name' child boxes, then 'data' boxes.
        if kind == b'----':
            # Index the free-form box's children by type.
            parts = dict(library.atoms(value))
            # Build 'prefix + domain:name'. Each of mean and name starts with 4 version/flag bytes, so [4:] skips them; a missing
            # child gives b'' and so an empty part. Decoded as UTF-8, bad bytes replaced rather than raised.
            key = FREEFORM + ':'.join(parts.get(part, b'')[4:].decode('utf-8', 'replace')
                                      for part in (b'mean', b'name'))
            # The same tag written twice counts as both values together.
            # Join the earlier payload with this one so both values are kept under the one key.
            value = found.get(key, b'') + value
        # Store (or overwrite) the payload under its key.
        found[key] = value
    # All the entries read.
    return found


# _timed_name(keys): plain label for a timed data track from the com.apple.* names found in its sample
# description (a space-joined string, see _timed_keys). The first TIMED_NAMES part contained in the string wins;
# otherwise the raw names, or 'unnamed', are shown in brackets.
def _timed_name(keys):
    # next() with a generator returns the first matching label; the second argument is the default when none match.
    return next((name for part, name in TIMED_NAMES if part in keys), 'timed data (' + (keys or 'unnamed') + ')')


# _keyed(meta): read a metadata box into {key: value payload}. Handles both layouts: the Apple keyed layout
# (a 'keys' box naming each key plus an 'ilst' box of values numbered from 1), and the plain iTunes-style list
# (where each child of 'ilst' is named by its own four-letter code). Raises ValueError on a damaged box (from
# library.atoms); callers that must not fail catch it.
def _keyed(meta):
    """The key and value of every entry in a metadata box that lists its keys."""
    # A QuickTime-style meta box starts straight with its 'hdlr' child; an ISO-style one has 4 version/flag bytes first.
    # Bytes 4:8 equal b'hdlr' only in the first case, so skip the 4 bytes otherwise.
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    # Index the child boxes by type.
    boxes = dict(library.atoms(body))
    # Without both 'keys' and 'ilst' this is not the keyed layout.
    if b'keys' not in boxes or b'ilst' not in boxes:
        # An iTunes-style list: each child box is named by its tag.
        # Missing 'ilst' is treated as an empty list; _listed does the parsing.
        return _listed(library.atoms(boxes.get(b'ilst', b'')))
    # Key names: each child of the 'keys' box is one entry whose payload is the key text; [8:] skips the box's version/flags and
    # entry count. Decoded as UTF-8 with bad bytes replaced.
    names = [entry.decode('utf-8', 'replace') for _, entry in library.atoms(boxes[b'keys'][8:])]
    # values maps each key's name to its raw value payload; it is filled in the loop below.
    values = {}
    # Each child of 'ilst' is named by the 1-based number of its key, stored as four bytes.
    for number, value in library.atoms(boxes[b'ilst']):
        # Convert the 4-byte big-endian number to a 0-based list index.
        index = int.from_bytes(number, 'big') - 1
        # Ignore values whose number points outside the key list (a damaged file).
        if 0 <= index < len(names):
            # Store the value payload under its key name.
            values[names[index]] = value
    # Return {key name: value payload} for every value whose key number was valid.
    return values


# _recording_keys(meta): the keys of a metadata box that say something about the recording, leaving out those
# about how the file was written (packaging tags, creation_time, the writing program, and the cover-names record).
# The one exception is encoded_by, which counts as a recording detail when it does not name known software (#195).
def _recording_keys(meta):
    """Keys that say something about the recording, leaving out those about how the file was written."""
    # A keyed copy of the cover names is a leftover of copying that record as an ordinary tag.
    # Dict comprehension over the keyed entries, filtered by the conditions on the next two lines.
    return {key: value for key, value in _keyed(meta).items()
            # Keep a key that is not packaging, or an encoded_by whose value is not a muxer's note about itself.
            if (key.lower() not in PACKAGING_TAGS or (key.lower() == 'encoded_by' and not packaging_tag(key.lower(), value)))
            # And never keep creation_time, the writing program's code, or the cover-names label.
            and key.lower() not in {'creation_time', '©too', library.COVER_DETAILS_LABEL.lower()}}


# Keys that name the file's own brand, which a copy must not take from its source.
FILE_BRAND_KEYS = {'major_brand', 'minor_version', 'compatible_brands'}
# Keys FFmpeg writes to repeat user-data entries.
DERIVED_KEYS = {name + suffix for name in ('make', 'model', 'location', 'software') for suffix in ('', '-eng')}


# _is_keyed(meta): True when a metadata box uses the keyed layout (has a 'keys' child). Raises ValueError for
# a damaged box.
def _is_keyed(meta):
    # Same version/flags test as in _keyed, so both box layouts are read correctly.
    body = meta if meta[4:8] == b'hdlr' else meta[4:]
    # Only the Apple keyed layout has a 'keys' child; an iTunes-style list does not.
    return b'keys' in dict(library.atoms(body))


# _own_box(movie): the recording keys of the movie's own metadata box (the 'meta' box directly under 'moov'), as
# {key: SHA-256 hex digest of the value}. Returns {} when there is no such box.
def _own_box(movie):
    """The recording keys of the movie's own metadata box, as {key: value digest}.

    Apple software reads named camera tags only from this box. The same box inside the user data is not
    read by name, so the two places are not the same.
    """
    # Find the movie's own meta box (None when absent).
    meta = dict(movie).get(b'meta')
    # Hash every recording value so large values compare cheaply; empty dict when there is no box.
    return {key: hashlib.sha256(value).hexdigest() for key, value in _recording_keys(meta).items()} if meta else {}


# _user_keyed(movie): the keyed metadata boxes found inside the movie's user data ('udta') box, as a list.
def _user_keyed(movie):
    """The metadata boxes with named keys inside the movie's user data."""
    # List comprehension over the user data's children, keeping only 'meta' boxes that use the keyed layout.
    return [value for kind, value in library.atoms(dict(movie).get(b'udta', b''))
            if kind == b'meta' and _is_keyed(value)]


# _key_entries(meta): for a keyed box, each recording key as {name: (its key box, its value)}. Used to copy single
# keys from one box into another without rewriting the others.
def _key_entries(meta):
    """Each recording key of a keyed box, as {name: (its key box, its value)}."""
    # _meta_parts splits the box into its prefix and child list; the second item is the children.
    parts = dict(library._meta_parts(meta)[1])
    # Every child of the 'keys' box (skipping its 8 header bytes) as (type, name) pairs, in order.
    keys = list(library.atoms(parts[b'keys'][8:]))
    # The values of 'ilst', indexed by their 4-byte key number.
    values = dict(library.atoms(parts.get(b'ilst', b'')))
    # Which keys count as recording details.
    wanted = _recording_keys(meta)
    # enumerate(keys, 1) numbers the keys from 1, matching the numbers used in 'ilst'; each result maps the key's name
    # to the key box and the value stored under that number.
    return {name: (key, values[number.to_bytes(4, 'big')]) for number, key in enumerate(keys, 1)
            # Walrus operator (:=) decodes the name once and tests it against the wanted set in the same expression.
            if (name := key[1].decode('utf-8', 'replace')) in wanted}


# _with_keys(meta, entries): a keyed metadata box with further (key box, value) entries added after its own.
# Used to put keys back that FFmpeg or the output did not keep. Returns a new box payload; the input is unchanged.
def _with_keys(meta, entries):
    """A keyed metadata box with further (key box, value) entries after its own."""
    # Nothing to add means the box is returned as it was.
    if not entries:
        # Return it unchanged.
        return meta
    # Split the box into its prefix (version/flags bytes if any) and children.
    prefix, children = library._meta_parts(meta)
    # Index the children by type.
    parts = dict(children)
    # The existing key boxes.
    keys = list(library.atoms(parts[b'keys'][8:]))
    # The existing values, as (key number bytes, payload) pairs.
    items = list(library.atoms(parts.get(b'ilst', b'')))
    # For each new entry, append its key and a value numbered by its new position (1-based).
    for key, value in entries:
        # Append the new key box; its position in this list (counting from 1) becomes the number of its value.
        keys.append(key)
        # Number of the new value is the new key count, written as 4 big-endian bytes.
        items.append((len(keys).to_bytes(4, 'big'), value))
    # Rewrite the 'keys' payload: its first 4 bytes (version/flags), the new entry count, then all key boxes.
    parts[b'keys'] = parts[b'keys'][:4] + len(keys).to_bytes(4, 'big') + library.encode_boxes(keys)
    # Rewrite 'ilst' with the extended value list.
    parts[b'ilst'] = library.encode_boxes(items)
    # A box with no 'ilst' child needs one added so the new values have somewhere to live.
    if b'ilst' not in dict(children):
        # Append an empty 'ilst' placeholder; it is replaced by the generator below.
        children = [*children, (b'ilst', b'')]
    # Put the box back together: the prefix, then each child with the new payload for 'keys' and 'ilst'.
    return prefix + library.encode_boxes((kind, parts[kind] if kind in (b'keys', b'ilst') else value)
                                         for kind, value in children)


# _movie(path): the child boxes of the file's 'moov' box, as a list of (type, payload) pairs. Opens the file for
# reading; raises ValueError (via library) when the file has no or several movie indexes.
def _movie(path):
    # with-statement closes the file even if an error is raised.
    with Path(path).open('rb') as file:
        # mp4_movie_index returns a tuple; its third item is the list of child boxes.
        return library.mp4_movie_index(file)[2]


# _tracks(movie): the 'trak' children of a movie index as (handler type, {child type: payload}) pairs in file
# order. The handler type is a four-letter code such as b'vide', b'soun' or b'meta'.
def _tracks(movie):
    """(handler, boxes) for every track, in file order."""
    # The (handler, boxes) pairs, in file order.
    result = []
    # Walk the movie's top-level children.
    for key, value in movie:
        # Only tracks matter here.
        if key == b'trak':
            # Index the track's children by type.
            boxes = dict(library.atoms(value))
            # mdia -> hdlr: the handler payload holds version/flags (4 bytes), a predefined field (4 bytes), then the
            # four-byte handler type, hence [8:12].
            result.append((dict(library.atoms(boxes[b'mdia']))[b'hdlr'][8:12], boxes))
    # All the tracks found.
    return result


# _created(header): the creation time from a movie header ('mvhd') payload, in seconds since 1904-01-01 (the
# QuickTime epoch). Zero means none was recorded.
def _created(header):
    # Version 1 headers (first byte 1) use 64-bit times, version 0 uses 32-bit; the time sits after 4 bytes of
    # version/flags. '>Q' and '>I' read big-endian unsigned numbers.
    return struct.unpack_from('>Q' if header[0] else '>I', header, 4)[0]


# QuickTime may record a Macintosh language number where MP4 records three letters.
MAC_LANGUAGES = {0: 'eng', 1: 'fra', 2: 'deu', 3: 'ita', 4: 'nld', 5: 'swe', 6: 'spa', 7: 'dan', 8: 'por', 9: 'nor',
                 11: 'jpn', 12: 'ara', 19: 'zho', 23: 'kor', 32: 'rus', 0x7FFF: 'und'}
# ISO 639-2 gives 20 languages two three-letter codes: the bibliographic one (what mkvmerge and Matroska write) and
# the terminologic one (what FFmpeg and MP4 write). This is the one list of them; remux_helper derives from it.
# dict(zip(a, b)) pairs the first list with the second, so each bibliographic code maps to its terminologic one.
SAME_LANGUAGE = dict(zip(
    # The bibliographic codes (split into a list on spaces).
    'alb arm baq bur chi cze dut fre geo ger gre ice mac mao may per rum slo tib wel'.split(),
    # The matching terminologic codes, in the same order.
    'sqi hye eus mya zho ces nld fra kat deu ell isl mkd mri msa fas ron slk bod cym'.split(),
))


# _language(packed): the three-letter language code of a media header's 2-byte language field. Values below
# 0x400 (and 0x7FFF) are QuickTime's old Macintosh numbers; anything else is three 5-bit letters, which are mapped to
# the single code FFmpeg uses.
def _language(packed):
    # The field is two bytes; read it as one big-endian unsigned number (QuickTime may store a Mac number or packed letters).
    number = int.from_bytes(packed, 'big')
    # Old Macintosh language numbers are small; 0x7FFF is undetermined.
    if number < 0x400 or number == 0x7FFF:
        # Look the number up, or show it as plain digits when unknown.
        return MAC_LANGUAGES.get(number, str(number))
    # Three 5-bit fields, each an offset from 0x60: shift right by 10, 5 and 0, mask with 31 (0b11111), add 0x60 and
    # turn into a letter with chr().
    letters = ''.join(chr(0x60 + (number >> shift & 31)) for shift in (10, 5, 0))
    # Fold a bibliographic code onto the terminologic one so equal languages compare equal.
    return SAME_LANGUAGE.get(letters, letters)


# _timed_keys(boxes): the com.apple.* key names that a timed metadata track lists in its sample description, as one
# sorted, space-joined string (empty when none). The string identifies the kind of timed data. Raises KeyError
# or ValueError for a track missing its media boxes.
def _timed_keys(boxes):
    # Walk mdia -> minf -> stbl (sample table) by repeatedly indexing the child boxes.
    table = dict(library.atoms(dict(library.atoms(dict(library.atoms(boxes[b'mdia']))[b'minf']))[b'stbl']))
    # Set comprehension removes duplicates; sorted makes the result stable; ' '.join gives one string.
    return ' '.join(sorted({match.decode() for match in
                            # re.findall over bytes finds every com.apple.* name in the sample description box ('stsd'), if there is one.
                            re.findall(rb'com\.apple\.[A-Za-z0-9._-]+', table.get(b'stsd', b''))}))


# _signature(boxes): (handler, sample format, sample count, language) of a track: enough to recognise a copied
# track in another file. Raises KeyError when the track lacks its media boxes.
def _signature(boxes):
    """(handler, sample format, number of samples, language): enough to recognise a copied track."""
    # The track's media box children.
    media = dict(library.atoms(boxes[b'mdia']))
    # The sample table: media information -> sample table.
    table = dict(library.atoms(dict(library.atoms(media[b'minf']))[b'stbl']))
    # Sample sizes live in 'stsz', or in the compact 'stz2'; both hold the sample count at bytes 8:12.
    sizes = table.get(b'stsz') or table.get(b'stz2')
    # Media header; its language field position depends on the header version.
    header = media[b'mdhd']
    # Version 1 headers have 64-bit times, so the language is further along (32:34) than in version 0 (20:22).
    language = header[32:34] if header[0] else header[20:22]
    # The tuple: handler type; the first sample description entry's format code (stsd bytes 12:16); the sample count
    # (empty bytes when no size box); the decoded language.
    return (media[b'hdlr'][8:12], table.get(b'stsd', b'')[12:16],
            sizes[8:12] if sizes else b'', _language(language))


# match_tracks(original, written): for each written track, the index of the source track it came from, or None when
# that cannot be told. Both inputs are _tracks() results. Matching goes from the strictest agreement to the loosest,
# and only unambiguous matches (or identical tracks taken in order) count. Pure function.
def match_tracks(original, written):
    """For each written track, the source track it came from, or None when that cannot be told."""
    # Signatures of the output's tracks.
    mine = [_signature(boxes) for _, boxes in written]
    # Signatures of the source's tracks.
    theirs = [_signature(boxes) for _, boxes in original]
    # Result slots (None until matched) and the set of source tracks already used.
    result, used = [None] * len(mine), set()
    # The strongest agreement first: everything, then without the sample count, then without the language.
    for fields in ((0, 1, 2, 3), (0, 1, 2), (0, 1, 3), (0, 1)):
        # Look at each written track in order.
        for position, signature in enumerate(mine):
            # Already matched by an earlier, stricter pass.
            if result[position] is not None:
                # Already matched by a stricter pass in an earlier round: do not match it twice.
                continue
            # The values this track must agree on.
            key = [signature[field] for field in fields]
            # Source tracks still free that agree on those fields.
            found = [n for n, other in enumerate(theirs) if n not in used and [other[f] for f in fields] == key]
            # Unmatched written tracks that agree too, so we know whether this signature is ambiguous.
            same = [n for n, other in enumerate(mine) if result[n] is None and [other[f] for f in fields] == key]
            # Only an unambiguous match counts, or identical tracks taken in order.
            # One candidate on each side, or (strictest pass only) equally many identical tracks on each side.
            if found and (len(found) == 1 and len(same) == 1 or len(fields) == 4 and len(found) == len(same)):
                # Record the first candidate as this track's origin.
                result[position] = found[0]
                # Mark the source track as taken so no other written track can claim it in later rounds.
                used.add(found[0])
    # Return the list (one entry per written track).
    return result


# _track_details(boxes): the tag values held in a track's own metadata box, as {key: SHA-256 digest}. {} when the
# track has no 'meta' box. May raise ValueError for a damaged box.
def _track_details(boxes):
    # No metadata box on this track.
    if b'meta' not in boxes:
        # A track with no metadata box has no track-level details.
        return {}
    # Digest every value so the comparison does not depend on the size of the data.
    return {key: hashlib.sha256(value).hexdigest() for key, value in _keyed(boxes[b'meta']).items()}


# _intended(movie, title, cover, packaged): the source's movie index with the changes a library package makes on
# purpose, so that the check expects the new values and does not report them as lost.
# `packaged` is (record, picture size and quality), as the package wrote them. Pure function; returns a new list.
def _intended(movie, title=None, cover=None, packaged=None):
    """The source's movie index with the changes a library package makes on purpose.

    `packaged` is (record, picture size and quality), as the package wrote them.
    """
    # A library package rewrites the tag list from its record.
    if packaged is not None:
        # The star unpacks the (record, resolution) pair into arguments; the new cover goes with it.
        movie = library.movie_as_packaged(movie, *packaged, cover)
    # A deliberate new title replaces the old ones.
    if title is not None:
        # Let library produce the retitled index.
        movie = library.retitled_movie(movie, title)
    # A new front cover applies on its own only when no package already placed it.
    if cover is not None and packaged is None:
        # Put the new picture first among the covers.
        movie = library.movie_with_front_cover(movie, cover)
    # Return the movie index with every deliberate change of the job applied (unchanged when none applies).
    return movie


# The decorator turns damage-type errors (struct.error, KeyError and so on) into one plain ValueError message.
@plain_damage('movie index of the file')
# inventory(path, title, cover, packaged): every recording detail of a QuickTime file, as {(place, key): value digest}.
# The place is 'movie', 'timed' (a timed data track) or the track's position. Output is used both for the source
# (what must be kept) and the output (what was kept). Opens the file read-only. Raises ValueError with a plain
# message when the movie index is damaged.
def inventory(path, title=None, cover=None, packaged=None):
    """Every recording detail in a QuickTime file, as {(place, key): value digest}.

    A place is 'movie', 'timed' for a timed data track, or the position of a track.
    """
    # Read the movie index and apply the deliberate changes of the job.
    movie = _intended(_movie(path), title, cover, packaged)
    # The inventory being built.
    found = {}
    # Index the movie's top-level boxes by type.
    top = dict(movie)
    # Small helper: hex SHA-256 of a value.
    digest = lambda value: hashlib.sha256(value).hexdigest()
    # A creation date of zero means none was recorded.
    # Only record the creation date when one exists.
    if _created(top[b'mvhd']):
        # Store the date as text (seconds since 1904) under the CREATED key.
        found[('movie', CREATED)] = str(_created(top[b'mvhd']))
    # The movie's own metadata box, if present.
    if b'meta' in top:
        # Each recording key, with its value's digest.
        for key, value in _recording_keys(top[b'meta']).items():
            # Store it as a movie-level detail.
            found[('movie', key)] = digest(value)
    # The children of the user data box, read once so it can be scanned twice.
    user = list(library.atoms(top.get(b'udta', b'')))
    # First pass: user-data 'meta' boxes.
    for kind, value in user:
        # Only metadata boxes here.
        if kind == b'meta':
            # Recording keys inside them.
            for key, entry in _recording_keys(value).items():
                # setdefault keeps the movie's own box value when the same key is also in the user data.
                found.setdefault(('movie', key), digest(entry))
    # Second pass: plain user-data entries (text entries and camera makers' own boxes).
    for kind, value in user:
        # Skip meta boxes (done above) and entries that are not about the recording.
        if kind != b'meta' and _describes(kind):
            # The four-letter code as text; latin1 keeps the 0xA9 byte.
            key = kind.decode('latin1')
            # A text entry of QuickTime's own may share its name with a tag in a list. Both are details.
            # When the name is already used, prefix it with udta: so neither detail overwrites the other; store the digest.
            found[('movie', USER_TEXT + key if ('movie', key) in found else key)] = digest(value)
    # The movie's tracks.
    tracks = _tracks(movie)
    # Number the tracks from 0 as they appear.
    for position, (handler, boxes) in enumerate(tracks):
        # A metadata-handler track is a timed data track.
        if handler == b'meta':
            # Presence and kind are compared. Copies are checked piece by piece elsewhere.
            # Record that such a track exists, under its kind.
            found[('timed', _timed_keys(boxes))] = 'present'
        # Each key in the track's own metadata box.
        for key, value in _track_details(boxes).items():
            # Track-level details are stored under the track's position.
            found[(position, key)] = value
    # Return the whole inventory: {('movie' | 'timed' | track number, key): digest or date text}.
    return found


# program_tags(path): the tags a transport stream gives its channel (service name, provider), when it holds exactly one
# program with tags; {} otherwise. Runs ffprobe, so it needs ffprobe to be found (see _ffprobe) and raises
# CalledProcessError when ffprobe fails (check=True).
def program_tags(path):
    """The names a transport stream gives its channel, when it holds exactly one."""
    # Run ffprobe quietly (-v error), asking only for program tags in JSON; the tuple form avoids shell quoting.
    # See https://ffmpeg.org/ffprobe.html
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'program_tags', '-of', 'json', str(path)),
                            # capture_output keeps the output in memory; text=True decodes it; check=True raises on a non-zero exit status.
                            capture_output=True, text=True, check=True)
    # Parse the JSON and keep the tags of every program that has any (list comprehension).
    named = [program['tags'] for program in json.loads(result.stdout).get('programs', []) if program.get('tags')]
    # Exactly one named program is the unambiguous case; with none or several nothing is returned.
    return named[0] if len(named) == 1 else {}


# A second date or time zone of the file's creation, which a creation date tag has no room for.
OTHER_DATES = 'quicktime_creation_time'


# instant(text): the moment a date tag names, as a timezone-aware datetime, or the text itself when it is not a date.
# A date with no zone is treated as UTC. Pure function.
def instant(text):
    """The moment a date tag names, or the text itself when it is not a date."""
    # datetime.fromisoformat in Python 3.9 does not accept a trailing Z, so Z is changed to +00:00 first.
    try:
        # Z means UTC: replace it with +00:00 so fromisoformat accepts it.
        when = datetime.fromisoformat(text.strip().replace('Z', '+00:00'))
    # Not a date: hand the text back so callers can compare it as text.
    except ValueError:
        # Return the original text.
        return text
    # Add UTC to a date that states no zone so all moments can be compared.
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


# _states_zone(text): whether a date names a time zone other than UTC, which writing it again as UTC would drop.
def _states_zone(text):
    """Whether a date names a time zone other than UTC, which writing it again as UTC would drop."""
    # Parse the date (or keep the text).
    when = instant(text)
    # Text that is not a date states no zone; otherwise a non-zero UTC offset (a timedelta, true when not zero) does.
    return not isinstance(when, str) and bool(when.utcoffset())


# moments(value): the set of different moments in a creation date tag. FFmpeg joins the places a file states it with
# semicolons, so the value is split first. Pure function; empty set for None or empty text.
def moments(value):
    """Every different moment in a creation date tag. FFmpeg joins the places a file states it with semicolons."""
    # Set comprehension: the same moment stated twice (even in different zones) counts once.
    return {instant(part) for part in (value or '').split(';') if part}


# dates_kept(source, written, other): whether a copy states the same creation moments as its source, and every time zone
# it named. `written` is the output's creation_time, `other` its quicktime_creation_time (see OTHER_DATES).
def dates_kept(source, written, other=None):
    """Whether a copy states the same creation moments as its source, and every time zone it named."""
    # All the dates the output states, joined the way FFmpeg joins them.
    held = ';'.join(value for value in (written, other) if value)
    # Needs a written date, and the same set of moments as the source.
    return (bool(written) and moments(held) == moments(source)
            # And every source date that names a zone must appear as written text in the output.
            and all(part in held.split(';') for part in source.split(';') if _states_zone(part)))


# date_options(value): FFmpeg options that write a creation date stated more than once as one date.
# Other outputs hold one. The same moment stated twice needs no second copy. A different moment, or a
# time zone, is kept under a name of its own. Returns a list of arguments ([] when there is nothing to change).
def date_options(value):
    """FFmpeg options that write a creation date stated more than once as one date.

    Other outputs hold one. The same moment stated twice needs no second copy. A different moment, or a
    time zone, is kept under a name of its own.
    """
    # Split on semicolons and drop empty parts.
    parts = [part for part in (value or '').split(';') if part]
    # One date or none needs no special handling.
    if len(parts) < 2:
        # No second date to keep: no extra options needed.
        return []
    # The first date goes to the normal creation_time tag.
    first = parts[0]
    # dict.fromkeys removes repeated dates but keeps their order; keep only dates that differ in moment or name a zone.
    others = dict.fromkeys(part for part in parts[1:]
                           if part != first and (instant(part) != instant(first) or _states_zone(part)))
    # Option pair: -metadata sets one tag on the output.
    options = ['-metadata', f'creation_time={first}']
    # Only add the second tag when something differs.
    if others:
        # The extra dates travel joined by semicolons under the second tag name.
        options += ['-metadata', f'{OTHER_DATES}={";".join(others)}']
    # Return the arguments for the FFmpeg command line.
    return options


# creation_date_options(source, extension): FFmpeg options for the creation date of a copy to a non-exact output. Asks
# ffprobe for the source's creation_time tag; returns [] when the output type keeps it exactly, the source is not
# QuickTime-family, or ffprobe fails.
def creation_date_options(source, extension):
    # MOV/MP4/M4A outputs get their times from restore(); other kinds do not apply.
    if extension in EXACT_OUTPUTS or not applies(source):
        # Nothing to change for this output or source: no extra FFmpeg options.
        return []
    # Ask ffprobe for the creation_time tag of the file (JSON output). check is not used, so a failure shows in returncode.
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags=creation_time', '-of', 'json',
                             str(source)), capture_output=True, text=True)
    # ffprobe failed: leave the copy as it is.
    if result.returncode:
        # Without a readable creation_time no option can be built, so the command is left as it is.
        return []
    # Navigate the JSON to the tag (an empty dict at each step if missing) and let date_options decide.
    return date_options(json.loads(result.stdout).get('format', {}).get('tags', {}).get('creation_time'))


# guide_tags(source, held, service): the broadcast-guide details the new file does not get another way: title,
# description, genre and date of the programme on at the start. Nothing the file already states is overwritten, and
# nothing the channel's own names already give is repeated (P34). `held` is what is already being written. Returns
# {tag: value}, {} when the guide cannot be read (#181).
def guide_tags(source, held=None, service=None):
    """The details of the broadcast guide that the new file does not get another way: title, description, genre and
    date of the programme on at the start. Nothing the file already states is overwritten, and nothing the channel's
    own names already give is repeated (P34)."""
    # Imported inside the function rather than at the top of the module. Reason not recorded.
    import broadcast_guide
    # Wrap the guide reading so a bad guide cannot stop the copy.
    try:
        # Read the guide of the transport stream file (it uses the optional channel `service`).
        found = broadcast_guide.read_file(source, service)
        # Lower-case names of tags the source already states at file level, so none is overwritten.
        stated = {key.lower() for key in text_tags(source, file_level=True)}
    # Any error at all is swallowed here on purpose.
    except Exception:
        # Whatever is wrong with the guide, only the guide's tags are lost: the copy goes on (#181).
        # No guide tags are added; the rest of the copy is unaffected.
        return {}
    # Clean text values (control characters would break an FFmpeg argument); other values pass unchanged.
    clean = {key: broadcast_guide.clean_text(value) if isinstance(value, str) else value
             for key, value in found.items()}
    # Keep non-empty values for tags that are not already being written and not already stated by the file.
    return {key: value for key, value in clean.items()
            if value and key not in (held or {}) and key.lower() not in stated}


# with_program_tags(command, source, extension, tags): the FFmpeg command (a list of arguments whose last item is the
# output path) with options inserted before the output path: the channel's names as tags, the movflags and brand
# blanking needed for exact outputs, the text tags of tag_options, the creation date options, and the cover-record
# blanking. Returns a new list. May run ffprobe (program_tags) and read the source's movie index.
def with_program_tags(command, source, extension, tags=None):
    """The FFmpeg command, also writing the channel's names as tags of the new file."""
    # Use the given tags or read the program tags from the source.
    tags = program_tags(source) if tags is None else tags
    # Each tag becomes the two arguments -metadata and key=value (nested list comprehension).
    extra = [option for key, value in tags.items() for option in ('-metadata', f'{key}={value}')]
    # MOV and MP4 type outputs, when there is something to write or the source holds keyed tags.
    if extension in EXACT_OUTPUTS and (extra or has_keyed_tags(source)):
        # Without this, MP4 and MOV silently drop tags they have no standard place for, and a source's
        # keyed tags would be written a second time in another form, so that each value is read twice.
        # -movflags +use_metadata_tags is the FFmpeg MOV/MP4 muxer flag that keeps arbitrary tags as keyed metadata.
        # See https://ffmpeg.org/ffmpeg-formats.html
        extra += ['-movflags', '+use_metadata_tags']
        # Only QuickTime-family sources have brand tags to blank.
        if applies(source):
            # The new file states its own kind. The source's must not be copied in beside it.
            # For each brand tag, add -metadata key= (an empty value removes the tag in FFmpeg).
            extra += [option for key in ('major_brand', 'minor_version', 'compatible_brands')
                      for option in ('-metadata', f'{key}=')]
    # Rebuild the command: everything but the output path, then each group of extra options, then the output path last.
    return [*command[:-1], *extra, *tag_options(source, extension), *creation_date_options(source, extension),
            *without_cover_record(source), command[-1]]


# has_keyed_tags(source): whether a QuickTime-family file holds keyed tags about the whole file (in the movie's own
# meta box or in the user data's meta boxes). False for other files or when the file cannot be read.
def has_keyed_tags(source):
    """Whether a QuickTime-family file holds keyed tags about the whole file."""
    # Other file kinds have no such boxes.
    if not applies(source):
        # Not a QuickTime-family file, so it cannot hold keyed tags.
        return False
    # Reading may fail on a damaged file; treat that as "no".
    try:
        # Index the movie's top-level boxes.
        top = dict(_movie(source))
        # The movie's own meta box first, then the meta boxes in the user data.
        metas = [top.get(b'meta')] + [value for kind, value in library.atoms(top.get(b'udta', b''))
                                      if kind == b'meta']
        # True when any of them is keyed and has recording keys.
        return any(meta and _is_keyed(meta) and _recording_keys(meta) for meta in metas)
    # Read errors, damaged boxes and missing boxes all mean "cannot tell".
    except (OSError, ValueError, KeyError, struct.error):
        # A file that cannot be read is treated as holding no keyed tags.
        return False


# text_tags(path, file_level): the tags ffprobe reports for any file, as {lower-case name: set of values}. Merges the
# file's tags with every stream's and program's tags unless file_level is True. Runs ffprobe; raises
# CalledProcessError when it fails.
def text_tags(path, file_level=False):
    """Tags another kind of file reports, lower-cased: {name: {values}}. file_level leaves out stream and program tags."""
    # Ask ffprobe for the three tag groups as JSON.
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags:stream_tags:program_tags', '-of', 'json',
                             # Capture output as text; check=True raises on failure.
                             str(path)), capture_output=True, text=True, check=True)
    # Parse the JSON text.
    data = json.loads(result.stdout)
    # The result: name to the set of values.
    tags = {}
    # File-level tags first, then (unless asked not to) the stream and program tag groups.
    for group in [data.get('format', {})] + ([] if file_level else data.get('streams', []) + data.get('programs', [])):
        # Each group's tags (each is a dict).
        for key, value in group.get('tags', {}).items():
            # setdefault creates the set on first use; names are lower-cased because containers differ in capitals.
            tags.setdefault(key.lower(), set()).add(value)
    # Return {lower-case tag name: set of values} over all the groups that were read.
    return tags


# How to find FFprobe. The worker supplies its own search, so no caller has to set a path first.
# A one-item list holding a function, so find_ffprobe_with can replace it (module-level state). The default looks on
# PATH and then in Homebrew's folder.
_find_probe = [lambda: shutil.which('ffprobe') or '/opt/homebrew/bin/ffprobe']


# find_ffprobe_with(finder): replace the function used to locate ffprobe. Used by the worker at start-up.
def find_ffprobe_with(finder):
    # Replace the stored finder so later _ffprobe() calls use the worker's own search.
    _find_probe[0] = finder


# _ffprobe(): the ffprobe path the current finder gives.
def _ffprobe():
    # Call whatever finder is stored now and return the path it gives.
    return _find_probe[0]()


# packaging_tag(key, values): True when a tag is a program's note about the file's own packaging. encoded_by counts
# only when it names known software, since otherwise it is something a person may have written and is kept or
# asked about like any other tag (#195).
def packaging_tag(key, values):
    """A tag a program wrote about the file's own packaging. encoded_by counts only when it names known software, since
    otherwise it is something a person may have written and is kept or asked about like any other tag (#195)."""
    # encoded_by is judged by its value.
    if key == 'encoded_by':
        # muxer_tag from the inventory module compares the value with its list of known programs.
        return inventory_rules.muxer_tag(key, values)
    # Any other key is packaging when it is in PACKAGING_TAGS.
    return key in PACKAGING_TAGS


# _tag_losses(source, output): the sorted tag names the source has that the output does not, among tags that are
# not packaging. Runs ffprobe twice. A value counts as kept when the output holds it under the same name or under
# any other name.
def _tag_losses(source, output):
    # Both tag maps.
    original, held = text_tags(source), text_tags(output)
    # Every value of every tag in the output.
    everywhere = set().union(*held.values()) if held else set()
    # Keep the names of source tags that are not packaging and whose values are neither all held under the same name
    # nor held anywhere in the output (<= is the subset test).
    return sorted(key for key, values in original.items()
                  if not packaging_tag(key, values) and not values <= held.get(key, set()) and not values <= everywhere)


# lost_text_tags(source, output): file-level text tags of a file of another kind that an output does not hold:
# {name: [values]}. Stream tags (such as track titles) are not file details and are never written back as file tags.
# Runs ffprobe.
def lost_text_tags(source, output):
    """File-level text tags of a file of another kind that an output does not hold: {name: [values]}.

    Stream tags (such as track titles) are not file details and are never written back as file tags.
    """
    # Only whole-file tags of the source.
    original = text_tags(source, file_level=True)
    # A tag is written back only when the output holds none of that name at all, in any capitals and at any level.
    # A tag FFmpeg already writes under that name would otherwise be read as a second, replacing value (#173 point 1),
    # and a tag FFmpeg never writes into this kind of file (director, rating, url) is not lost for being unknown (#175).
    # Every tag of the output, at every level.
    held = text_tags(output)
    # Dict comprehension: sorted values of each lost name that the output holds nowhere.
    return {key: sorted(original[key]) for key in _tag_losses(source, output) if key in original and key not in held}


# all_names(source): the plain names of every recording detail a file holds, sorted. For QuickTime-family files it uses
# the inventory; for other files the text tags that are not packaging. Used to tell the user what could be lost.
def all_names(source):
    """Every recording detail a file holds, by name."""
    # Other kinds of file: names of their non-packaging tags.
    if not applies(source):
        # The sorted names of the tags that are not packaging tags (a generator expression).
        return sorted(key for key, values in text_tags(source).items() if not packaging_tag(key, values))
    # Set comprehension removes duplicates; timed tracks and ordinary keys each have their own naming function.
    return sorted({_timed_name(key) if place == 'timed' else _name(key) for place, key in inventory(source)})


# The names under which FFmpeg reads MP4 and MOV tags. A copy to another kind of file carries these.
FFMPEG_NAMES = {
    '©nam': 'title', '©ART': 'artist', '©aut': 'artist', 'aART': 'album_artist', '©alb': 'album', '©day': 'date',
    '©cmt': 'comment', '©inf': 'comment', '©gen': 'genre', 'gnre': 'genre', '©wrt': 'composer', 'cprt': 'copyright',
    '©cpy': 'copyright', 'desc': 'description', 'ldes': 'synopsis', 'tvsh': 'show', 'tvnn': 'network',
    'tven': 'episode_id', 'tves': 'episode_sort', 'tvsn': 'season_number', '©dir': 'director', '©lyr': 'lyrics',
    '©grp': 'grouping', '©st3': 'subtitle', 'sonm': 'sort_name', 'catg': 'category', 'keyw': 'keywords',
    'purd': 'purchase_date', '©mak': 'make', '©mod': 'model', '©xyz': 'location', '©prd': 'producer',
    '©prf': 'performers', '©req': 'playback_requirements', '©fmt': 'original_format', '©src': 'original_source',
    '©url': 'url', 'stik': 'media_type', 'hdvd': 'hd_video', 'cpil': 'compilation', 'pgap': 'gapless_playback',
    'pcst': 'podcast', 'rtng': 'rating', 'trkn': 'track', 'disk': 'disc',
}

# Other file types where a missing detail can be written as a tag of its own.
TAGGED_OUTPUTS = {'.mkv'}


# _plain(name): a tag name as it compares between file types, which differ in capitals and spaces.
def _plain(name):
    """A tag name as it compares between file types, which differ in capitals and spaces."""
    # Lower-case and swap spaces for underscores.
    return name.lower().replace(' ', '_')


# _decoded(kind, entry): one 'data' box payload of an iTunes-style tag as text, or None when it cannot be written as
# text. The payload starts with a 4-byte type code and a 4-byte locale; the value follows. Handles UTF-8 (1), UTF-16 (2),
# integers (21 signed, 22 unsigned) and the binary track/disc number and genre codes.
def _decoded(kind, entry):
    """One value of an iTunes-style tag as text, or None when it cannot be written as text."""
    # Unpack the type code and the value after the 8 header bytes.
    form, value = int.from_bytes(entry[:4], 'big'), entry[8:]
    # Decoding may fail on bad bytes.
    try:
        # Text types.
        if form in (1, 2):
            # UTF-8 for code 1, big-endian UTF-16 for code 2.
            return value.decode('utf-8' if form == 1 else 'utf-16-be')
    # Undecodable text counts as not text.
    except UnicodeDecodeError:
        # Not decodable as text: report None so the caller treats the detail as one that cannot be written as a text tag.
        return None
    # Integer types, up to 8 bytes long.
    if form in (21, 22) and 0 < len(value) <= 8:
        # Signed for code 21, unsigned for 22.
        return str(int.from_bytes(value, 'big', signed=form == 21))
    # Binary type 0 for the track and disc number tags: 2 unused bytes, number, total.
    if form == 0 and kind in ('trkn', 'disk') and len(value) >= 6:
        # Two big-endian 16-bit numbers after the first 2 bytes.
        number, total = struct.unpack_from('>HH', value, 2)
        # Show as number/total, or just the number when there is no total.
        return f'{number}/{total}' if total else str(number)
    # Binary genre code (an ID3 genre number).
    if form == 0 and kind == 'gnre' and len(value) == 2:
        # A two-byte genre number is shown as its decimal value.
        return str(int.from_bytes(value, 'big'))
    # Any other form or length cannot be written as text, so report None.
    return None


# text_details(movie): the whole file's tags that can be written as text, as {detail: [values]}.
# These are the entries of the iTunes-style list and QuickTime's own text entries. Anything else, and any
# entry with a value that is not text or a number, is left out, so that it is still reported as lost.
def text_details(movie):
    """The whole file's tags that can be written as text, as {detail: [values]}.

    These are the entries of the iTunes-style list and QuickTime's own text entries. Anything else, and any
    entry with a value that is not text or a number, is left out, so that it is still reported as lost.
    """
    # The result.
    found = {}
    # Only the user data box holds these.
    for kind, value in movie:
        # Skip every other top-level box.
        if kind != b'udta':
            # Skip it.
            continue
        # Each child of the user data.
        for child, payload in library.atoms(value):
            # A metadata list.
            if child == b'meta':
                # Keyed lists are handled elsewhere (as keys, not text).
                if _is_keyed(payload):
                    # Skip it.
                    continue
                # Each tag of the iTunes-style list.
                for key, entry in _keyed(payload).items():
                    # Cover pictures and the writing program's name are not text details.
                    if key in ('covr', '©too'):
                        # Skip it.
                        continue
                    # Decode each 'data' box of the tag.
                    values = [_decoded(key, item) for name, item in library.atoms(entry) if name == b'data']
                    # Keep the tag only if every value decoded to something non-empty.
                    if values and all(values):
                        # Keep the tag with its decoded values.
                        found[key] = values
            # A QuickTime text entry: the code starts with the 0xA9 byte.
            elif child[:1] == b'\xa9':
                # Its payload is a list of (language, text) entries.
                entries = library._user_texts(payload)
                # The entries may be invalid (None), hence the guard.
                try:
                    # Strip trailing zero bytes and decode as UTF-8.
                    values = [text.rstrip(b'\0').decode('utf-8') for _, text in entries or ()]
                # Invalid UTF-8 text means this entry is left out.
                except UnicodeDecodeError:
                    # This entry is not valid UTF-8, so leave it out of the text details; it will then be reported as lost.
                    continue
                # Keep only complete, non-empty sets of values.
                if values and all(values):
                    # setdefault keeps an iTunes-style tag if one of the same name was already found.
                    found.setdefault(child.decode('latin1'), values)
    # Return the details found: {key: [text values]}.
    return found


# _tag_names(key): the names a text detail may be written or found under: the usual FFmpeg name first, then one of
# its own, as lower-case comparable names.
def _tag_names(key):
    """The names a text detail may be held under: the usual one first, then one of its own."""
    # Free-form tags have a domain and a name.
    if key.startswith(FREEFORM):
        # Split off the domain and the name.
        domain, name = key[len(FREEFORM):].split(':', 1)
        # The bare name, then domain:name.
        names = [name, f'{domain}:{name}']
        # This app's own library record has a third name in Matroska.
        if name == 'Library Metadata' and domain == 'org.meedyasuite.metadata':
            # Also accept the name this app's own library record has in Matroska files.
            names.append(library.MATROSKA_RECORD)
    # Not a free-form tag: it is a four-letter code, handled below.
    else:
        # quicktime_ plus the code without its (c) sign: a name of its own that cannot clash.
        own = 'quicktime_' + key.replace('©', '')
        # FFmpeg's own name for the code when it has one.
        names = [FFMPEG_NAMES[key], own] if key in FFMPEG_NAMES else [own]
    # Reduce every candidate to a comparable form (lower case, spaces as underscores).
    return [_plain(name) for name in names]


# _plain_tags(tags): tags under comparable names, merging values, and without the level Matroska may put in front of a
# whole-file tag ('movie/' or 'episode/').
def _plain_tags(tags):
    """Tags under comparable names, without the level Matroska may put in front of a whole-file tag."""
    # The renamed tags.
    result = {}
    # Each name with its set of values.
    for name, values in tags.items():
        # Split at the first slash: level before it, rest after it.
        level, _, rest = name.partition('/')
        # Remove the level prefix when it is one of the two known ones and there is more after it.
        name = rest if level in ('movie', 'episode') and rest else name
        # Merge the values of names that become equal.
        result.setdefault(_plain(name), set()).update(values)
    # The comparable tag names with their value sets.
    return result


# _holds(tags, names, values): whether the tags hold `values` under any of the names, either as the same joined text or
# as every value present on its own (FFmpeg joins several values with semicolons).
def _holds(tags, names, values):
    # All values held under the candidate names.
    held = set().union(*(tags.get(name, set()) for name in names))
    # Also the pieces when a held value is a semicolon-joined list.
    pieces = held | {piece for value in held for piece in value.split(';')}
    # True if the joined values match exactly, or each value is among the pieces.
    return ';'.join(values) in held or all(value in pieces for value in values)


# tag_options(source, extension): FFmpeg options (-metadata name=value pairs) that write the text details an MKV copy
# would otherwise drop. Returns [] for other outputs, a source that is not QuickTime-family, an unreadable movie index, or when
# nothing is missing. Reads the source's movie index and runs ffprobe (through text_tags). Matroska tagging:
# https://www.matroska.org/technical/tagging.html
def tag_options(source, extension):
    """FFmpeg options that write the text details an MKV copy would otherwise drop."""
    # Only tagged outputs (MKV) from QuickTime-family sources need this; MOV, MP4 and M4A outputs are repaired by restore().
    if extension not in TAGGED_OUTPUTS or not applies(source):
        # Nothing to add: an empty list.
        return []
    # A damaged or unreadable movie index means no extra tags: the copy goes on without them.
    try:
        # Read the text details of the source's movie index.
        details = text_details(_movie(source))
    # The index is damaged or unreadable.
    except (OSError, ValueError, KeyError, struct.error):
        # No extra tags.
        return []
    # A source with no text details has nothing to write.
    if not details:
        # Nothing to write: an empty list.
        return []
    # Tags FFmpeg already copies on its own, under comparable names, so the same value is not written twice.
    carried = _plain_tags(text_tags(source))
    # options collects the -metadata arguments; used remembers the tag names given out so far so two details never share a name.
    options, used = [], set()
    # Each text detail of the source; key is the inventory key and values is its list of text values.
    for key, values in details.items():
        # The cover-picture names record is not written as a tag: an MKV keeps pictures and names as attachments (see cover_names).
        if key.startswith(FREEFORM) and key.endswith(':' + library.COVER_DETAILS_LABEL):
            # Skip it.
            continue
        # An entry with no name, or a name of control characters, cannot be passed to FFmpeg as a tag name.
        if any(not char.isprintable() for char in key) or (
                key.startswith(FREEFORM) and not key[len(FREEFORM):].split(':', 1)[1].strip()):
            # Skip it.
            continue
        # Candidate tag names for this detail, best first (see _tag_names).
        names = _tag_names(key)
        # FFmpeg copies what it reads, except the writing program's name, which it replaces with its own.
        if names[0] != 'encoder' and _holds(carried, names[:1], values):
            # Skip it: FFmpeg already carries this value.
            continue
        # The first candidate name that FFmpeg has not already written and no earlier detail has taken; None when all are taken.
        name = next((name for name in names if name not in carried and name not in used), None)
        # Write only when a free name was found; otherwise the detail is left out here and lost() will report it as lost.
        if name:
            # Reserve the name so a later detail cannot reuse it.
            used.add(name)
            # Add the option pair; several values are joined with semicolons, which is how FFmpeg and ffprobe join repeated values.
            options += ['-metadata', f'{name}={";".join(values)}']
    # Hand the arguments back to with_program_tags.
    return options


# Tag names that state the whole file's title.
TITLE_KEYS = {'title', 'titl', '©nam', 'com.apple.quicktime.title'}


# lost(source, output, title, cover, packaged): the plain names of source details the output does not hold, sorted. For
# MOV, MP4, M4A and M4V outputs it compares the box inventories of both files (matching tracks by signature); for other
# outputs it compares ffprobe text tags. Reads both files and runs ffprobe. Raises ValueError for a damaged movie index
# (through inventory) and CalledProcessError if ffprobe fails.
def lost(source, output, title=None, cover=None, packaged=None):
    """Names of source details the output does not hold.

    `title` is a new title deliberately given to the output, so the earlier one is not counted as lost.
    `cover` is a picture deliberately put in front of the covers of an MP4 or MOV output. Every
    earlier picture and its kept name must still be there. `packaged` is the (record, resolution) a library
    package wrote, so that the tags it set from the record are expected in their new form.
    """
    # A source that is not QuickTime-family has no boxes to compare, only text tags.
    if not applies(source):
        # Other files record details as text tags, such as a recorder's name and date.
        # Report the source's non-packaging tags that the output does not hold.
        return _tag_losses(source, output)
    # True when the output is MOV, MP4, M4A or M4V, whose boxes restore() can rewrite, so the comparison is box by box.
    exact = Path(output).suffix.lower() in EXACT_OUTPUTS
    # Other outputs keep the source's own pictures, so a new front picture changes nothing there.
    # wanted: what the source's inventory says must survive, with the job's deliberate title, cover and package changes applied (the cover and package only apply to exact outputs).
    wanted = inventory(source, title, cover if exact else None, packaged if exact else None)
    # Box-level comparison for MOV, MP4 and M4A outputs.
    if exact:
        # What the output actually holds, in the same {(place, key): digest} form.
        held = inventory(output)
        # The track lists of the source and the output, as (handler, boxes) pairs.
        original, written = _tracks(_movie(source)), _tracks(_movie(output))
        # Dict comprehension: for each output track that match_tracks traced to a source track, map the source track's number to the output track's number; output tracks with no known origin (None) are skipped.
        copies = {origin: position for position, origin in enumerate(match_tracks(original, written))
                  if origin is not None}
        # Names of lost details, as plain-English text so that duplicates collapse.
        names = set()
        # What the source holds in the movie's own metadata box must be there again, not only somewhere.
        placed = _own_box(_movie(output))
        # Compare the digest of each key the source (after the deliberate changes) holds in its own metadata box with the output's; a missing or different value is reported by name.
        for key, value in _own_box(_intended(_movie(source), title, cover, packaged)).items():
            # The value differs or is missing in the output.
            if placed.get(key) != value:
                # Name the lost detail in plain words.
                names.add(_name(key))
        # Walk every expected detail; place is 'movie', 'timed' or the number of a source track.
        for (place, key), value in wanted.items():
            # Timed data tracks are compared by kind: their value is just the word 'present'.
            if place == 'timed':
                # Missing from the output: report it by the plain label of its kind of timed data.
                if held.get((place, key)) != value:
                    # Name the lost timed data.
                    names.add(_timed_name(key))
            else:
                # Movie-level details keep their place; a track-level detail is looked up on the output track that source track became (None when it was not matched, so it counts as lost).
                at = copies.get(place) if isinstance(place, int) else place
                # The key without the udta: marker, because the output may hold it in either form.
                plain = key.removeprefix(USER_TEXT)
                # Kept when the output holds the same digest under the plain key or under the udta: form; otherwise reported by name.
                if value not in (held.get((at, plain)), held.get((at, USER_TEXT + plain))):
                    # Name the lost detail.
                    names.add(_name(key))
    else:
        # The output is another kind of file: compare ffprobe text tags. original and held map lower-case names to sets of values.
        original, held = text_tags(source), text_tags(output)
        # The output's tags under comparable names (no Matroska level prefix, lower case).
        plain = _plain_tags(held)
        # The source's movie index, read again to get its text details.
        movie = _movie(source)
        # The source's whole-file tags in text form, as {key: [values]}.
        details = text_details(movie)
        # The same after the job's deliberate title and package changes, so the new values are accepted as well as the old.
        changed = text_details(_intended(movie, title, packaged=packaged))
        # Names of lost details.
        names = set()
        # Each detail the source inventory says must survive.
        for place, key in wanted:
            # Timed data cannot be written into these outputs, so it is always reported as lost (by its kind of data).
            if place == 'timed':
                # Name the timed data kind.
                names.add(_timed_name(key))
                # Go to the next detail.
                continue
            # A deliberately given new title that the output holds as its title is not a loss of the old one.
            if title is not None and place == 'movie' and key in TITLE_KEYS and title in held.get('title', set()):
                # Skip: not a loss.
                continue
            # The creation date is lost only when none of the moments the source states in its creation_time tag appears in the output's creation_time; either way the loop then moves to the next detail.
            if key == CREATED:
                # The creation moments the source states.
                expected = moments(';'.join(original.get('creation_time', ())))
                # None of them appears in the output.
                if expected and not expected & moments(';'.join(held.get('creation_time', ()))):
                    # The creation date is reported as lost.
                    names.add(CREATED)
                # Done with this detail.
                continue
            # Movie-level keys may carry the udta: marker, which is not part of the tag's name; track keys do not.
            key = key.removeprefix(USER_TEXT) if place == 'movie' else key
            # A movie-level detail that can be written as text: look for its values in the output under any of its names; if found, it is kept.
            if place == 'movie' and key in details:
                # The output holds the value.
                if _holds(plain, _tag_names(key), details[key]):
                    # It is kept: go to the next detail.
                    continue
                # A package may state a tag anew from its record. The new value must then be there.
                new = changed.get(key)
                # The package's new value is there.
                if new and new != details[key] and any(_holds(plain, [name], new) for name in plain):
                    # It is kept: go to the next detail.
                    continue
                # Neither the old value nor a package's new value is present: report the detail by name.
                names.add(_name(key))
                # Go to the next detail.
                continue
            # Any other detail (a track-level one, or a movie-level one with no text form): the values ffprobe reports for the same name in the source.
            expected = original.get(_text_key(key))
            # Kept only for a movie-level detail whose text value also appears in the output; track-level details cannot be kept in these outputs, so they are reported by name.
            if place != 'movie' or not expected or not expected & held.get(_text_key(key), set()):
                # Name the lost detail.
                names.add(_name(key))
    # Also include tags the output repeats more often than the source (see doubled); sorted so the message is stable.
    return sorted(names | set(doubled(source, output)))


# Marks a detail an output would state more often than its source does. It cannot be agreed to.
REPEATED = 'a second copy of '


# _whole_file_tags(path): the file-level tags ffprobe reports for a file, as {lower-case name: value}. Runs ffprobe; raises
# CalledProcessError when it fails.
def _whole_file_tags(path):
    # Ask ffprobe for the file-level tags in JSON; the argument tuple is passed without a shell, so no quoting is needed.
    result = subprocess.run((_ffprobe(), '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', str(path)),
                            capture_output=True, text=True, check=True)
    # Parse the JSON and lower-case the names, because containers differ in capitals.
    return {key.lower(): value for key, value in json.loads(result.stdout).get('format', {}).get('tags', {}).items()}


# doubled(source, output): names of whole-file tags the output states more often than the source does, each marked
# with REPEATED. A reader joins the places a file states one tag with semicolons, so a value written back beside a copy
# of itself reads as "Title;Title". Nothing is missing then, and only counting finds it. Runs ffprobe twice.
def doubled(source, output):
    """Whole-file tags the output states more often than the source does.

    A reader joins the places a file states one tag with semicolons, so a value written back beside a copy
    of itself reads as "Title;Title". Nothing is missing then, and only counting finds it.
    """
    # original: the source's whole-file tags; found: the messages built below.
    original, found = _whole_file_tags(source), []
    # Each whole-file tag of the output.
    for key, value in _whole_file_tags(output).items():
        # Packaging tags do not matter, and creation_time legitimately holds several dates joined by semicolons (see dates_kept); skip both.
        if key in PACKAGING_TAGS | {'creation_time'}:
            # Skip it.
            continue
        # How often each semicolon-separated part occurs in the source's value (Counter returns 0 for a part it has not seen).
        theirs = Counter(original.get(key, '').split(';'))
        # True when some non-empty part occurs more than once in the output's value and more often than in the source's.
        if any(count > 1 and count > theirs[part] for part, count in Counter(value.split(';')).items() if part):
            # Record it as 'a second copy of <plain name>'.
            found.append(REPEATED + _name(key))
    # Sorted so the message is stable.
    return sorted(found)


# _trial_losses(source, extension): for sources that are not QuickTime-family, copy the first second into the wanted
# format and see which tags are missing. Returns the lost tag names, or [] when the trial copy fails. Runs ffmpeg and
# ffprobe; writes only inside a temporary folder that is removed afterwards. Needs ffmpeg beside ffprobe.
def _trial_losses(source, extension):
    """Copy the first second into the wanted format and see which tags are missing."""
    # TemporaryDirectory is deleted when the with-block ends, even on error, so the trial file never lingers.
    with tempfile.TemporaryDirectory(prefix='meedya-tags-') as folder:
        # The trial output keeps the wanted extension so FFmpeg picks the right muxer.
        trial = Path(folder) / f'trial{extension}'
        # An audio-only output gets only the audio streams; otherwise '0:v?' and '0:a?' map video and audio when present ('?' stops FFmpeg failing when a type is absent).
        maps = ('-map', '0:a') if extension in {'.m4a', '.mp3', '.ogg', '.flac'} else ('-map', '0:v?', '-map', '0:a?')
        # The ffmpeg program is taken to sit in the same folder as ffprobe, so only the file name is swapped (a folder whose own name contains 'ffprobe' is left alone).
        ffmpeg = str(Path(_ffprobe()).with_name('ffmpeg'))
        # -v error silences progress and -nostdin stops ffmpeg reading the terminal. See https://ffmpeg.org/ffmpeg.html
        command = [ffmpeg, '-v', 'error', '-nostdin', '-i', str(source), *maps,
                   # -t 1 copies only the first second; -c copy does not re-encode; -map_metadata 0 carries the file-level tags of input 0.
                   '-t', '1', '-c', 'copy', '-map_metadata', '0', str(trial)]
        # Run it with the same tag options a real copy would get; there is no check=True, so a failure is read from the return code.
        result = subprocess.run(with_program_tags(command, source, extension), capture_output=True)
        # A failed trial says nothing about tags, so no losses are reported; otherwise compare the source's tags with the trial file's.
        return [] if result.returncode else _tag_losses(source, trial)


# _carried_with_audio(movie): the timed data keys that macOS copies with spatial audio: those on timed data tracks
# that are not tied (by a track reference) to the picture. Empty when there is no spatial audio track. Pure function.
def _carried_with_audio(movie):
    """Timed data keys that macOS copies with spatial audio: those on tracks not tied to the picture."""
    # The movie's tracks as (handler, boxes) pairs.
    tracks = _tracks(movie)
    # Only a file with a spatial audio sound track is affected. 'apac' is looked for as raw bytes inside the sound track's media box; that it marks Apple's spatial audio format is assumed from the function's purpose (reason not recorded).
    if not any(handler == b'soun' and b'apac' in boxes[b'mdia'] for handler, boxes in tracks):
        # No spatial audio: no timed data kinds to add.
        return set()
    # identities maps each track's ID number to its handler type, so a track reference can later be resolved to 'vide' (picture) or something else.
    identities = {}
    # Read each track's ID from its header: the ID sits at byte 20 in version 1 headers (64-bit times) and byte 12 in version 0; '>I' is a big-endian unsigned 32-bit number.
    for handler, boxes in tracks:
        # The track header box.
        head = boxes[b'tkhd']
        # Record the track's ID with its handler.
        identities[struct.unpack_from('>I', head, 20 if head[0] == 1 else 12)[0]] = handler
    # The kinds of timed data (see _timed_keys) that travel with the audio.
    carried = set()
    # Only timed metadata tracks (handler 'meta') are of interest; all other tracks are skipped.
    for handler, boxes in tracks:
        # Not a timed metadata track.
        if handler != b'meta':
            # Skip it.
            continue
        # The track numbers this timed track refers to through its 'tref' (track reference) box; struct.iter_unpack reads the payload as a series of 4-byte numbers, each given as a 1-tuple (hence the comma after 'number').
        targets = [number for _, data in library.atoms(boxes.get(b'tref', b''))
                   for number, in struct.iter_unpack('>I', data)]
        # When none of the referenced tracks is a picture ('vide') track, the data is carried with the audio, so add its kind.
        if not any(identities.get(number) == b'vide' for number in targets):
            # Add the kind of data this track carries.
            carried.add(_timed_keys(boxes))
    # Return the set of timed data kinds that survive an audio-only copy.
    return carried


# cover_record(source): the names and descriptions a source keeps beside its cover pictures, if they still match them.
# Returns [] for other kinds of file and for read errors. Reads the file.
def cover_record(source):
    """The names and descriptions a source keeps beside its cover pictures, if they still match them."""
    # Only QuickTime-family files can hold a cover record; for others the answer is none.
    if not applies(source):
        # No cover record.
        return []
    # library reads the record and checks that it still matches the pictures; a damaged file, a missing box or a read error gives no record.
    try:
        # Read the record from the file.
        return library.mp4_cover_details(source)
    # A damaged file or a missing box.
    except (OSError, ValueError, KeyError, struct.error):
        # No record.
        return []


# without_cover_record(source): FFmpeg options that stop the cover names being copied as an ordinary tag.
# The names are read from the record and written again in the form each output uses. Returns an option pair or an empty tuple.
def without_cover_record(source):
    """FFmpeg options that stop the cover names being copied as an ordinary tag.

    The names are read from the record and written again in the form each output uses.
    """
    # -metadata label= with an empty value removes that tag; it is only needed when the source really has the record.
    return ('-metadata', f'{library.COVER_DETAILS_LABEL}=') if cover_record(source) else ()


# cover_pictures(source): the cover pictures of an MP4 or MOV file, in order, as a list of bytes. [] for other files and for read errors.
def cover_pictures(source):
    """The cover pictures of an MP4 or MOV file, in order."""
    # Only QuickTime-family files have 'covr' pictures; for others the answer is none.
    if not applies(source):
        # No pictures.
        return []
    # Reading can fail on a damaged or missing file; that gives no pictures.
    try:
        # Open read-only; the with-statement closes the file afterwards.
        with Path(source).open('rb') as file:
            # inspect_mp4 returns five values and the fourth is the metadata box; mp4_pictures lists the picture payloads in it.
            return library.mp4_pictures(library.inspect_mp4(file)[3])
    # Read errors, damaged boxes and missing boxes all mean no pictures.
    except (OSError, ValueError, KeyError, struct.error):
        # No pictures.
        return []


# cover_names(source): the detail names that stand for cover pictures, and how many pictures there are, as (set, count).
# An MKV remux keeps those pictures, with their names, as attachments, so they are not lost there. Reads the file.
def cover_names(source):
    """The detail names that stand for cover pictures, and how many pictures there are.

    An MKV remux keeps those pictures, with their names, as attachments, so they are not lost there.
    """
    # How many cover pictures the file holds.
    pictures = len(cover_pictures(source))
    # No pictures: no names, count zero.
    if not pictures:
        # No names and a count of zero.
        return set(), 0
    # The plain name for the cover pictures themselves.
    names = {_name('covr')}
    # When the source also saved names and descriptions beside the pictures...
    if cover_record(source):
        # ...add the plain name of that record too, since the MKV keeps both.
        names.add(_name(f'{FREEFORM}org.meedyasuite.metadata:{library.COVER_DETAILS_LABEL}'))
    # Return the names and the picture count.
    return names, pictures


# expected_loss(source, extension, audio_only): the plain names of details an output of this type is expected to lose,
# so that it can be asked about beforehand. Uses a trial copy for other file kinds. Reads the source and may run
# ffmpeg. `audio_only` means the picture is being dropped.
def expected_loss(source, extension, audio_only=False):
    """What an output of this type is expected to lose, so that it can be asked about beforehand."""
    # A source of another kind: the only reliable test is a trial copy of the first second (see _trial_losses).
    if not applies(source):
        # Test with a trial copy.
        return _trial_losses(source, extension)
    # True for MOV, MP4, M4A and M4V outputs, which restore() can repair.
    exact = extension in EXACT_OUTPUTS
    # A full copy to an exact output loses nothing that restore() cannot put back, so nothing is expected to be lost.
    if exact and not audio_only:
        # Nothing is lost.
        return []
    # For other outputs the source's ffprobe tags decide what the new kind of file keeps; exact outputs need no such map.
    original = {} if exact else text_tags(source)
    # Plain names of expected losses.
    names = set()
    # The source's movie index.
    movie = _movie(source)
    # Text details the MKV output will be given as tags by tag_options, so they are not lost.
    written = set(text_details(movie)) if extension in TAGGED_OUTPUTS else set()
    # The source's tracks.
    tracks = _tracks(movie)
    # Timed data that survives an audio-only copy to an exact output (see _carried_with_audio).
    carried = _carried_with_audio(movie) if exact and audio_only else set()
    # Each detail of the source's inventory.
    for place, key in inventory(source):
        # Timed data tracks are judged by kind.
        if place == 'timed':
            # Lost when the output is not an exact one, or when the picture is dropped and the data is not tied to the audio (operator precedence: not exact, or audio_only and not carried).
            if not exact or audio_only and key not in carried:
                # Name the lost kind of data.
                names.add(_timed_name(key))
            # Go to the next detail.
            continue
        # The creation date is put back by restore() and creation_date_options(), so it is never listed here.
        if key == CREATED:
            # Skip it.
            continue
        # Details on the picture track go when the picture goes. Other file types keep only whole-file text tags.
        if (audio_only and isinstance(place, int) and tracks[place][0] == b'vide'
                or not exact and (place != 'movie' or key not in written and _text_key(key) not in original)):
            # Name the lost detail.
            names.add(_name(key))
    # An MKV copy keeps cover pictures and their names as attachments, so those names are removed from the list (only for the input types the full copy handles).
    if extension == '.mkv' and Path(source).suffix.lower() in plain_copy.FULL_INPUTS:
        # Take the cover names off the list.
        names -= cover_names(source)[0]
    # Sorted so the message is stable.
    return sorted(names)


# _set_times(header, original): `header` (a movie, track or media header payload) with the creation and modification
# times of `original`, a header of the same kind. If `header` uses 32-bit times and the values do not fit, it is
# returned unchanged. Pure function; the times are seconds since 1904-01-01.
def _set_times(header, original):
    """Copy creation and modification times between two headers of the same kind."""
    # Read the two times from the original: 64-bit when its version byte is 1, else 32-bit; they follow the 4 version/flag bytes.
    created, modified = struct.unpack_from('>QQ' if original[0] else '>II', original, 4)
    # The header being changed uses 64-bit times (version 1).
    if header[0]:
        # Rebuild it: the first 4 bytes, the two times as 64-bit, then everything after the 16 bytes of times.
        return header[:4] + struct.pack('>QQ', created, modified) + header[20:]
    # A 32-bit header cannot hold a time that does not fit in 32 bits.
    if max(created, modified) > 0xFFFFFFFF:
        # Leave the header as it is rather than write a wrong time.
        return header
    # Rebuild with 32-bit times (8 bytes) followed by the rest of the header.
    return header[:4] + struct.pack('>II', created, modified) + header[12:]


# _shift_offsets(boxes, after, delta): the boxes with every chunk offset of at least `after` moved by `delta` bytes.
# Needed because the chunk offset tables ('stco' 32-bit, 'co64' 64-bit) hold absolute file positions, and the movie box
# changed size, moving the media data behind it. Recurses into trak, mdia, minf and stbl. Takes and returns box payload
# bytes. Sample table atom: https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
def _shift_offsets(boxes, after, delta):
    """Move chunk offsets that point past a movie box whose size changed."""
    # The rebuilt payload.
    result = b''
    # Each child box, as (type, payload).
    for key, value in library.atoms(boxes):
        # Only these containers can hold offset tables, so go down into them.
        if key in {b'trak', b'mdia', b'minf', b'stbl'}:
            # Recurse and use the shifted payload.
            value = _shift_offsets(value, after, delta)
        # The two kinds of chunk offset table.
        elif key in {b'stco', b'co64'}:
            # 'stco' holds 32-bit entries and 'co64' 64-bit ones.
            form = '>I' if key == b'stco' else '>Q'
            # count: the number of offsets, a big-endian 32-bit number after the 4 version/flag bytes.
            count = struct.unpack_from('>I', value, 4)[0]
            # The size in bytes of one entry (4 or 8).
            size = struct.calcsize(form)
            # Read every offset; the entries start after the 8 header bytes.
            entries = [struct.unpack_from(form, value, 8 + number * size)[0] for number in range(count)]
            # Rewrite the table: its 8 header bytes are kept, then every offset that points at or beyond `after` is moved by delta; b''.join over a generator builds the new bytes.
            value = value[:8] + b''.join(struct.pack(form, entry + delta if entry >= after else entry)
                                         for entry in entries)
        # Every child is written back with a fresh size header (library.box), so the sizes are right whatever changed inside.
        result += library.box(key, value)
    # Return the rebuilt payload.
    return result


# _better(theirs, mine): whether the source's keyed box should replace or join the output's: it holds something the output
# lacks or has rewritten, and replacing loses nothing the output added.
def _better(theirs, mine):
    """Whether the source's keyed box should replace or join the output's: it holds something the output
    lacks or has rewritten, and replacing loses nothing the output added."""
    # The recording keys of both boxes (the output may have no box).
    source_keys, output_keys = _recording_keys(theirs), _recording_keys(mine) if mine else {}
    # True when some source key is missing or different in the output...
    return (any(output_keys.get(key) != value for key, value in source_keys.items())
            # ...and the output has no key the source lacks (<= is the subset test on the key names).
            and set(output_keys) <= set(source_keys))


# _set_matrix(header, original): copy the exact picture placement (the 3x3 transform matrix of a track header) from
# `original` to `header` when both turn the picture the same way. Otherwise `header` is returned unchanged. Pure function.
def _set_matrix(header, original):
    """Copy the exact picture placement between track headers that turn the picture the same way."""
    # Where the matrix starts: byte 52 in version 1 headers, byte 40 in version 0; a generator expression unpacked into two names.
    theirs, mine = (52 if value[0] else 40 for value in (original, header))
    # wanted: the source's matrix, nine 4-byte numbers (36 bytes).
    wanted = original[theirs:theirs + 36]
    # held: the output's matrix.
    held = header[mine:mine + 36]
    # The first, second, fourth and fifth numbers turn and mirror; the seventh and eighth only move.
    # Byte offsets of the first, second, fourth and fifth numbers.
    turning = (0, 4, 12, 16)
    # Do nothing when a matrix is cut short or the turning numbers differ (the output was rotated differently, so the source's placement would be wrong).
    if len(wanted) != 36 or any(wanted[at:at + 4] != held[at:at + 4] for at in turning):
        # Return the header unchanged.
        return header
    # Same turning: take the source's exact matrix (including its small offset values) and keep everything else of the output's header.
    return header[:mine] + wanted + header[mine + 36:]


# _itunes_list(movie): the entries of the iTunes-style list (the 'ilst' under the user data's 'meta' box whose handler is
# 'mdir') as (type, payload) pairs; [] when there is none. Pure function. See https://atomicparsley.sourceforge.net/mpeg-4files.html
def _itunes_list(movie):
    """The entries of the iTunes-style list in the movie's user data."""
    # Walk the children of the user data.
    for kind, value in library.atoms(dict(movie).get(b'udta', b'')):
        # Skip QuickTime keyed boxes; only an iTunes-style 'meta' box is wanted.
        if kind == b'meta' and not _is_keyed(value):
            # Index its children (skipping the 4 version/flag bytes).
            parts = dict(library.atoms(value[4:]))
            # iTunes lists have handler type 'mdir' (bytes 8:12 of the 'hdlr' payload).
            if parts.get(b'hdlr', b'')[8:12] == b'mdir':
                # Return that list's entries.
                return list(library.atoms(parts.get(b'ilst', b'')))
    # No iTunes-style list in this movie.
    return []


# _identity(kind, value): the key under which one list entry is known (see _listed): its code, or domain and name for a free-form tag.
def _identity(kind, value):
    # Build a one-entry list and take its only key.
    return next(iter(_listed([(kind, value)])))


# _with_itunes_list(movie, wanted): `movie` holding every wanted entry of an iTunes-style list. A wanted entry replaces
# one of the same name. Entries only the output holds stay. Cover pictures and their names are added only when the output
# has none, because the job writes the ones it means to keep. Returns the changed movie (a list of boxes); pure.
def _with_itunes_list(movie, wanted):
    """`movie` holding every wanted entry of an iTunes-style list, and the names those entries answer to.

    A wanted entry replaces one of the same name. Entries only the output holds stay. Cover pictures and
    their names are added only when the output has none, because the job writes the ones it means to keep.
    """
    # The program that wrote the file names itself here; it is not a detail of the recording.
    wanted = [(kind, value) for kind, value in wanted if kind != b'\xa9too']
    # Only the program name was wanted: the movie is unchanged.
    if not wanted:
        # Return the movie unchanged.
        return movie
    # The entries the output already holds.
    held = _itunes_list(movie)
    # True when the output already has cover pictures.
    pictured = any(kind == b'covr' for kind, _ in held)
    # When it does, drop the wanted pictures and cover-names records, which would duplicate the output's own.
    wanted = [(kind, value) for kind, value in wanted
              if not (pictured and (kind == b'covr' or library._is_cover_record(kind, value)))]
    # The identities of the wanted entries; any held entry with the same identity is replaced.
    names = {_identity(kind, value) for kind, value in wanted}
    # The final list: held entries that are not replaced, then the wanted ones.
    items = [(kind, value) for kind, value in held if _identity(kind, value) not in names] + wanted
    # If the merge changes nothing, return the movie untouched so there is no needless rewrite.
    if _listed(items) == _listed(held):
        # Return the movie untouched.
        return movie
    # A dict view of the movie's top-level boxes, to find its user data.
    result = dict(movie)
    # The children of the user data.
    body = list(library.atoms(result.get(b'udta', b'')))
    # at: where the existing iTunes meta box sits (None if none). meta: children for a new box: an 'hdlr' handler box (version/flags, 4 zero bytes, handler 'mdir', maker 'appl', 9 zero bytes) and an empty 'ilst'.
    at, meta = None, [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', b'')]
    # Look for an existing iTunes-style meta box; if there are several, the last one is used.
    for index, (kind, value) in enumerate(body):
        # A meta box that is not keyed.
        if kind == b'meta' and not _is_keyed(value):
            # Its child boxes.
            parts = list(library.atoms(value[4:]))
            # Its handler is 'mdir': the iTunes-style list.
            if dict(parts).get(b'hdlr', b'')[8:12] == b'mdir':
                # Remember its position and parts.
                at, meta = index, parts
    # The merged list encoded as 'ilst' payload bytes.
    listed = library.encode_boxes(items)
    # Keep the other children of the meta box and put the new 'ilst' last.
    meta = [(kind, value) for kind, value in meta if kind != b'ilst'] + [(b'ilst', listed)]
    # A 'meta' entry: 4 version/flag bytes then the children.
    entry = b'meta', bytes(4) + library.encode_boxes(meta)
    # No iTunes meta box existed.
    if at is None:
        # Add the new one to the user data.
        body.append(entry)
    else:
        # Replace the old one where it was.
        body[at] = entry
    # Re-encode the user data with Apple's list box first (see library.apple_metadata_first).
    wrapper = library.encode_boxes(library.apple_metadata_first(body))
    # The movie already has user data.
    if b'udta' in result:
        # Swap in the new user data payload and leave the other boxes unchanged.
        return [(kind, wrapper if kind == b'udta' else value) for kind, value in movie]
    # Otherwise add a new user data box at the end.
    return [*movie, (b'udta', wrapper)]


# _without_keys(meta, unwanted): a keyed metadata box without the named keys (a set of lower-case names), or None when
# none would be left. The remaining keys are renumbered because the values refer to keys by number. Pure function.
def _without_keys(meta, unwanted):
    """A keyed metadata box without the named keys, or None when none would be left."""
    # Split the box into its prefix and children.
    prefix, children = library._meta_parts(meta)
    # Index the children by type.
    parts = dict(children)
    # The key boxes.
    keys = list(library.atoms(parts[b'keys'][8:]))
    # Positions (counting from 0) of the keys to keep; names are compared in lower case.
    kept = [number for number, (_, name) in enumerate(keys)
            if name.decode('utf-8', 'replace').lower() not in unwanted]
    # Nothing is being removed: return the box as it was.
    if len(kept) == len(keys):
        # Return the box unchanged.
        return meta
    # Every key would go: no box at all.
    if not kept:
        # No box.
        return None
    # Old key number to new key number, both counting from 1, because values name their key by number.
    renumbered = {old + 1: new + 1 for new, old in enumerate(kept)}
    # Rewrite the 'keys' payload: the 4 version/flag bytes, the new count, then the kept key boxes.
    parts[b'keys'] = (parts[b'keys'][:4] + len(kept).to_bytes(4, 'big')
                      + library.encode_boxes(keys[number] for number in kept))
    # Rewrite the values: keep and renumber those whose key was kept (the walrus operator takes each value's number once).
    parts[b'ilst'] = library.encode_boxes(
        (renumbered[number].to_bytes(4, 'big'), value) for kind, value in library.atoms(parts.get(b'ilst', b''))
        if (number := int.from_bytes(kind, 'big')) in renumbered)
    # Put the box back together with the new 'keys' and 'ilst'.
    return prefix + library.encode_boxes((kind, parts[kind] if kind in (b'keys', b'ilst') else value)
                                         for kind, value in children)


# _keys_in_own_box(source, original, rebuilt): the output's movie index with the source's own metadata box where Apple
# software reads it. The box is the source's, byte for byte, with any further key that only the output (or the source's
# user data) holds added to it. A second keyed box in the user data is then removed, because a reader mixes up two of them.
# `original` and `rebuilt` are movie indexes (lists of (type, payload)); returns a new list. Metadata item keys atom:
# https://developer.apple.com/documentation/quicktime-file-format/metadata_item_keys_atom
def _keys_in_own_box(source, original, rebuilt):
    """The output's movie index with the source's own metadata box where Apple software reads it.

    The box is the source's, byte for byte, with any further key that only the output (or the source's
    user data) holds added to it. A second keyed box in the user data is then removed, because a reader
    mixes up two of them.
    """
    # The source's own metadata box (KeyError if it is missing; the caller only calls this when it exists).
    theirs = dict(original)[b'meta']
    # The file's own wrapping keys (written by FFmpeg's use_metadata_tags) are not put back: the output's muxer
    # writes its own brand, and a stale one fails the container check (#74 point 2).
    theirs = _without_keys(theirs, FILE_BRAND_KEYS)
    # Only wrapping keys: nothing to put back, so the output is left as it is.
    if theirs is None:
        # Return the output as it is.
        return rebuilt
    # Index the output's top-level boxes.
    present = dict(rebuilt)
    # The output's own metadata box, if any.
    mine = present.get(b'meta')
    # All keyed boxes of the output: its own plus those in its user data; empty and unkeyed ones are dropped.
    mine = [box for box in (mine, *_user_keyed(rebuilt)) if box and _is_keyed(box)]
    # The digest of each recording key of the output's own box.
    placed = _own_box(rebuilt)
    # When the output has no keyed box in its user data and its own box already holds every source value, nothing needs to change.
    if not _user_keyed(rebuilt) and all(placed.get(key) == value for key, value in _own_box(original).items()):
        # Return the output as it is.
        return rebuilt
    # Lower-case names already in the source's box; later additions must not repeat them.
    known = {key.lower() for key in _recording_keys(theirs)}
    # Extra (key box, value) entries that will be appended to the source's box.
    added = []
    # Keys that only the source's keyed user-data boxes hold are appended too.
    for box in _user_keyed(original):
        # For each recording key of such a box, add it once unless the source's own box already has it.
        for name, entry in _key_entries(box).items():
            # Not yet known.
            if name.lower() not in known:
                # Remember the name.
                known.add(name.lower())
                # Add the entry.
                added.append(entry)
    # Names FFmpeg derives from user-data entries are repeats, never additions.
    known |= DERIVED_KEYS
    # The source's ffprobe tags, read only if needed because that runs a process.
    stated = None
    # Keys that only the output holds are kept, unless they repeat something the source states.
    for box in mine:
        # The entries of the box.
        for name, entry in _key_entries(box).items():
            # Already present in the source's box or derived: nothing to add.
            if name.lower() in known:
                # Skip it.
                continue
            # FFmpeg also reads the source's user-data entries as tags and writes them as keys. Those are
            # repeats of entries that are put back where they were. A value the source never stated stays.
            if stated is None:
                # Read the source's text tags once.
                stated = text_tags(source)
            # texts: the text of each value of this key in the output (each 'data' box minus its 8 header bytes).
            texts = {data[8:].decode('utf-8', 'replace') for kind, data in library.atoms(entry[1]) if kind == b'data'}
            # The output's key just repeats a source tag when all its values are among the source's ffprobe values for that name.
            if texts and texts <= stated.get(name.lower(), set()):
                # Skip it: a repeat.
                continue
            # Otherwise it is a genuine addition: remember the name and append the entry.
            known.add(name.lower())
            # Add the entry.
            added.append(entry)
    # Rebuild the output's top-level boxes without any keyed meta boxes.
    result = []
    # Each top-level box.
    for kind, value in rebuilt:
        # A top-level keyed meta box is removed here; the source's goes in at the end.
        if kind == b'meta' and _is_keyed(value):
            # Drop it.
            continue
        # In the user data, drop keyed meta children.
        if kind == b'udta':
            # Rebuild the user data from its children, leaving out keyed meta boxes.
            value = b''.join(library.box(child, payload) for child, payload in library.atoms(value)
                             if child != b'meta' or not _is_keyed(payload))
        # Keep the box, with its changed payload when it is the user data.
        result.append((kind, value))
    # Any other top-level meta box is removed as well so that only the source's remains. Reason not recorded.
    result = [entry for entry in result if entry[0] != b'meta']
    # The output's boxes plus the source's box with the extra keys added last.
    return [*result, (b'meta', _with_keys(theirs, added))]


# _drop_repeats(movie, original): remove tags that only repeat the source's iTunes-style list, which is now in place.
# FFmpeg writes that list's tags again, as keyed tags under its own names or as QuickTime's own text
# entries. Readers would then see each value twice. A key or entry the source itself holds is never removed.
# Returns a new list of boxes; pure.
def _drop_repeats(movie, original):
    """Remove tags that only repeat the source's iTunes-style list, which is now in place.

    FFmpeg writes that list's tags again, as keyed tags under its own names or as QuickTime's own text
    entries. Readers would then see each value twice. A key or entry the source itself holds is never removed.
    """
    # The source's list without the writing program's entry.
    entries = [(kind, value) for kind, value in _itunes_list(original) if kind != b'\xa9too']
    # Lower-case names that FFmpeg would have written again.
    repeats = set()
    # Each tag identity of the source's list.
    for key in _listed(entries):
        # A free-form tag comes back as a key named by its bare name; an ordinary code comes back under FFmpeg's own name (FFMPEG_NAMES).
        if key.startswith(FREEFORM):
            # The bare free-form name, lower-cased.
            repeats.add(key[len(FREEFORM):].split(':', 1)[1].lower())
        # An ordinary tag code that FFmpeg returns under its own name (FFMPEG_NAMES).
        elif key in FFMPEG_NAMES:
            # The name FFmpeg gives it.
            repeats.add(FFMPEG_NAMES[key])
    # Index the source's top-level boxes.
    top = dict(original)
    # The source's own meta box plus any meta boxes in its user data.
    own = [top.get(b'meta')] + [value for kind, value in library.atoms(top.get(b'udta', b'')) if kind == b'meta']
    # A key the source itself holds as a keyed tag is a real tag and never counts as a repeat.
    repeats -= {key.lower() for meta in own if meta and _is_keyed(meta) for key in _keyed(meta)}
    # Text entries the source does not have, each saying what a tag in its list already says.
    # The entry types the source's user data already has.
    present = {kind for kind, _ in library.atoms(top.get(b'udta', b''))}
    # The text values of the source's list as bytes: text_details over a movie of just the user data, each value encoded to compare with raw entries.
    said = {value.encode() for values in text_details([(b'udta', top.get(b'udta', b''))]).values()
            for value in values}

    # repeated(kind, payload): whether a user-data text entry only repeats a tag of the list.
    def repeated(kind, payload):
        # Only QuickTime text entries (a code starting with the 0xA9 byte) that the source does not itself have can be repeats.
        if kind[:1] != b'\xa9' or kind in present:
            # Not a repeat.
            return False
        # The entry's (language, text) pairs, or None when it is damaged.
        texts = library._user_texts(payload)
        # FFmpeg joins the values it read under one name with semicolons.
        return bool(texts) and all(text.rstrip(b'\0') in said or set(text.rstrip(b'\0').split(b';')) <= said
                                   for _, text in texts)

    # The cleaned movie, box by box.
    result = []
    # Go through each top-level box.
    for kind, value in movie:
        # The movie's own keyed box: remove the repeated keys.
        if kind == b'meta' and _is_keyed(value):
            # _without_keys gives None when no key is left.
            value = _without_keys(value, repeats)
        # The user data: clean its children.
        elif kind == b'udta':
            # Clean keyed meta children and drop the text entries that repeat the list.
            children = [(child, _without_keys(payload, repeats) if child == b'meta' and _is_keyed(payload)
                         else payload) for child, payload in library.atoms(value)
                        if not repeated(child, payload)]
            # Rebuild the user data; children that became None (nothing left in them) are left out.
            value = library.encode_boxes((child, payload) for child, payload in children if payload is not None)
        # Keep every box that did not disappear.
        if value is not None:
            # Add the box to the result.
            result.append((kind, value))
    # Return the cleaned list of boxes.
    return result


# _stated(kind, entry): every value of one tag entry as comparable bytes: the text encoded, or the raw bytes when it cannot be text.
def _stated(kind, entry):
    """Every value of one tag entry, as comparable text, or bytes when it cannot be written as text."""
    # For each 'data' box: the decoded text (or None) and the raw bytes after the 8 header bytes.
    values = [(_decoded(kind, item), item[8:]) for name, item in library.atoms(entry) if name == b'data']
    # Prefer the text form; fall back to the raw bytes.
    return [raw if text is None else text.encode() for text, raw in values]


# _list_in_own_box(movie, original, own): the output's movie index with the source's own list of tags back in the movie,
# and nowhere twice. FFmpeg reads a list kept in the movie's own metadata box and writes its tags again into the user data,
# as a list, as named keys or as QuickTime's own text entries. The list goes back where the source keeps
# it, so those repeats go. A name the source also states in its user data, and a value the source never
# stated, both stay. `own` is the source's own metadata box; returns a new list of boxes.
def _list_in_own_box(movie, original, own):
    """The output's movie index with the source's own list of tags back in the movie, and nowhere twice.

    FFmpeg reads a list kept in the movie's own metadata box and writes its tags again into the user data,
    as a list, as named keys or as QuickTime's own text entries. The list goes back where the source keeps
    it, so those repeats go. A name the source also states in its user data, and a value the source never
    stated, both stay.
    """
    # said: the values the source's list states, as bytes; names: its tag names as FFmpeg writes them, in lower case.
    said, names = set(), set()
    # Each tag of the source's own list.
    for kind, entry in _keyed(own).items():
        # The writing program's entry is not a recording detail.
        if kind == '©too':
            # Skip it.
            continue
        # The tag's name as FFmpeg would write it: the bare name of a free-form tag, else the FFMPEG_NAMES name, else the code; lower case.
        name = (kind[len(FREEFORM):].split(':', 1)[1] if kind.startswith(FREEFORM)
                else FFMPEG_NAMES.get(kind, kind)).lower()
        # Remember the name.
        names.add(name)
        # Remember every value the tag states.
        said.update(_stated(kind, entry))
    # What the source's user data states itself is put back there, so it is not a repeat.
    # kept: the entry types of the source's own user data.
    kept = {kind for kind, _ in library.atoms(dict(original).get(b'udta', b''))}
    # listed: the identities of the tags in the source's user-data iTunes list.
    listed = {_identity(kind, value) for kind, value in _itunes_list(original)}
    # keys: the lower-case names of keys in the source's keyed user-data boxes.
    keys = {name.lower() for box in _user_keyed(original) for name in _keyed(box)}

    # name_of(kind): FFmpeg's lower-case name for a four-letter code.
    def name_of(kind):
        # Look the code up in FFMPEG_NAMES, falling back to the code itself.
        return FFMPEG_NAMES.get(kind, kind).lower()

    # repeats(values): whether every value is already stated by the source's list.
    def repeats(values):
        # FFmpeg joins the values it read under one name with semicolons.
        # True when all values are in `said`, or when each semicolon-joined piece is; an empty list is not a repeat.
        return bool(values) and all(value in said or set(value.split(b';')) <= said for value in values)

    # pruned(meta): a metadata box without the tags that repeat the source's list.
    def pruned(meta):
        # A keyed box: remove keys.
        if _is_keyed(meta):
            # The keys to remove: names the list has, that the source's user data does not state, whose values repeat the list.
            unwanted = {name.lower() for name, entry in _keyed(meta).items()
                        if name.lower() in names - keys and repeats(_stated(name, entry))}
            # _without_keys removes them (and returns None if nothing is left).
            return _without_keys(meta, unwanted)
        # An iTunes-style box: split it into prefix and children.
        prefix, children = library._meta_parts(meta)
        # Index the children by type.
        parts = dict(children)
        # Without a list there is nothing to prune.
        if b'ilst' not in parts:
            # Return the box unchanged.
            return meta
        # Keep entries the source's user data has, entries whose name is not in the list, and entries with a value the list does not state.
        items = [(kind, value) for kind, value in library.atoms(parts[b'ilst'])
                 if _identity(kind, value) in listed or name_of(_identity(kind, value)) not in names
                 or not repeats(_stated(kind.decode('latin1'), value))]
        # Rebuild the box with the pruned 'ilst'; other children are copied as they are.
        return prefix + library.encode_boxes((kind, library.encode_boxes(items) if kind == b'ilst' else value)
                                             for kind, value in children)

    # repeated_text(kind, payload): whether a text entry only repeats a tag of the list.
    def repeated_text(kind, payload):
        # Only a QuickTime text entry (0xA9 code) that the source's user data lacks and whose name the list has can be a repeat.
        if kind[:1] != b'\xa9' or kind in kept or name_of(kind.decode('latin1')) not in names:
            # Not a repeat.
            return False
        # The entry's (language, text) pairs, or None when it is damaged.
        texts = library._user_texts(payload)
        # A repeat when it has values and all are already stated.
        return bool(texts) and repeats([text.rstrip(b'\0') for _, text in texts])

    # The cleaned boxes.
    result = []
    # Go through each top-level box.
    for kind, value in movie:
        # A meta box other than the source's own list: prune its repeats.
        if kind == b'meta' and value != own:
            # Replace it with the pruned copy.
            value = pruned(value)
        # The user data: prune its meta children and drop text entries that repeat the list.
        elif kind == b'udta':
            # Prune meta children; other children are kept as they are.
            children = [(child, pruned(payload) if child == b'meta' else payload)
                        # Text entries that only repeat the list are left out.
                        for child, payload in library.atoms(value) if not repeated_text(child, payload)]
            # Rebuild the user data; children that became None are left out.
            value = library.encode_boxes((child, payload) for child, payload in children if payload is not None)
        # Keep every box that did not disappear.
        if value is not None:
            # Add it to the result.
            result.append((kind, value))
    # The source's list goes back as the movie's own metadata box when the output has none.
    if b'meta' not in dict(result):
        # Add the source's own box.
        result.append((b'meta', own))
    # Return the cleaned boxes.
    return result


# restore(source, output, title, cover, packaged): put missing or rewritten detail boxes and the original times into a
# MOV, MP4 or M4A output. Nothing the output holds beyond the source is removed, so deliberate additions survive.
# Reads the source and rewrites the output file IN PLACE: its movie index is replaced and any data after the index is
# moved. Returns None. Raises RuntimeError when the output has no movie index; damaged files can raise ValueError or
# struct.error. Called by the remux worker (remux_helper.py) after FFmpeg has written the output.
# Movie atoms: https://developer.apple.com/documentation/quicktime-file-format/movie_atoms
def restore(source, output, title=None, cover=None, packaged=None):
    """Put missing or rewritten detail boxes and the original times into a MOV, MP4 or M4A output.

    Nothing the output holds beyond the source is removed, so deliberate additions survive.
    """
    # Make sure the output is a Path.
    output = Path(output)
    # Only QuickTime-family sources and exact output types are repaired here.
    if not applies(source) or output.suffix.lower() not in EXACT_OUTPUTS:
        # Nothing to do for other combinations.
        return
    # What the output's movie index should hold: the source's, with the job's deliberate title, cover and package changes.
    original = _intended(_movie(source), title, cover, packaged)
    # The output already matches: nothing to repair.
    if original == _movie(output):
        # Done.
        return
    # The expected movie as a dict and as a track list, for matching with the output.
    original_top, original_tracks = dict(original), _tracks(original)
    # Open the output for reading to find its movie index; the with-statement closes it afterwards.
    with output.open('rb') as file:
        # The file size in bytes: the end of the last box.
        end = output.stat().st_size
        # cursor walks the top-level boxes; found will hold (start, size, header length) of the movie box.
        cursor, found = 0, None
        # Until the end of the file has been reached.
        while cursor < end:
            # Go to the start of this box.
            file.seek(cursor)
            # Read the 8-byte header: a big-endian 32-bit size and a 4-character type ('>I4s').
            size, name = struct.unpack('>I4s', file.read(8))
            # A normal header is 8 bytes long.
            header = 8
            # A size of 1 means the real size follows as a 64-bit number (the box is bigger than 4 GiB).
            if size == 1:
                # Read the 64-bit size; the trailing comma unpacks the one-item tuple.
                size, = struct.unpack('>Q', file.read(8))
                # So the header is 16 bytes long.
                header = 16
            # A size of 0 means the box runs to the end of the file.
            if size == 0:
                # Work out the size from the file size.
                size = end - cursor
            # This is the movie index box.
            if name == b'moov':
                # Remember where it is; if there are several, the last one wins.
                found = cursor, size, header
            # Advance to the next box.
            cursor += size
        # Without a movie box there is nothing to repair.
        if not found:
            # Raise a plain error for the caller to report.
            raise RuntimeError('The output has no movie index.')
        # Unpack the movie box position, its total size and its header length.
        start, length, header = found
        # Go to the start of its payload.
        file.seek(start + header)
        # Read the payload and split it into its child boxes.
        movie = list(library.atoms(file.read(length - header)))
    # For each output track, the source track it came from (or None).
    positions = match_tracks(original_tracks, _tracks(movie))
    # The movie payload as it is now, to detect later whether anything changed.
    before = b''.join(library.box(key, value) for key, value in movie)
    # rebuilt gets the new child boxes; track counts the output tracks seen so far.
    rebuilt, track = [], 0
    # Go through each child box of the output's movie.
    for key, value in movie:
        # The movie header: give it the source's creation and modification times.
        if key == b'mvhd':
            # _set_times copies the times only.
            value = _set_times(value, original_top[b'mvhd'])
        # A track box.
        elif key == b'trak':
            # The source track this output track came from; None when unmatched or when the track number is out of range.
            origin = positions[track] if track < len(positions) else None
            # Count this track.
            track += 1
            # Only matched tracks can be repaired.
            if origin is not None:
                # The source track's boxes.
                wanted = original_tracks[origin][1]
                # The repaired children of this track.
                children = []
                # Go through the children of the output's track.
                for kind, child in library.atoms(value):
                    # The track header: copy the times and the picture placement.
                    if kind == b'tkhd':
                        # _set_matrix runs on the header after _set_times, both using the source's header.
                        child = _set_matrix(_set_times(child, wanted[b'tkhd']), wanted[b'tkhd'])
                    # The media box: its media header holds times too.
                    elif kind == b'mdia':
                        # The source's media children, for its media header.
                        theirs = dict(library.atoms(wanted[b'mdia']))
                        # Rebuild the media box, replacing only the media header's times; k and v are each child's type and payload.
                        child = b''.join(library.box(k, _set_times(v, theirs[b'mdhd']) if k == b'mdhd' else v)
                                         for k, v in library.atoms(child))
                    # Keep the child (changed or not).
                    children.append((kind, child))
                # Index the repaired children by type.
                present = dict(children)
                # A track-level metadata box of the source that is better than the output's replaces it.
                if b'meta' in wanted and _better(wanted[b'meta'], present.get(b'meta')):
                    # Remove the output's own track-level meta box.
                    children = [(kind, child) for kind, child in children if kind != b'meta']
                    # Add the source's.
                    children.append((b'meta', wanted[b'meta']))
                # Track user data the source has and the output lacks is added as it is.
                if b'udta' in wanted and b'udta' not in present:
                    # Add it.
                    children.append((b'udta', wanted[b'udta']))
                # Re-encode the track from its children.
                value = b''.join(library.box(kind, child) for kind, child in children)
        # Keep the (possibly repaired) child.
        rebuilt.append((key, value))
    # Index the repaired boxes, used by the steps below.
    present = dict(rebuilt)
    # Keyed details sit on the movie or inside its user data, and stay where the source keeps them. A reader
    # mixes up two keyed boxes, so the output ends with one: the source's, which keeps the original value types.
    # The source's own metadata box.
    own = original_top.get(b'meta')
    # The source's keyed box: its own, or else the first keyed box in its user data.
    theirs_meta = own or next(iter(_user_keyed(original)), None)
    # The source's own box is keyed.
    if own and _is_keyed(own):
        # Only when it holds recording keys.
        if _recording_keys(own):
            # Put the source's box in place, with the output's extra keys added.
            rebuilt = _keys_in_own_box(source, original, rebuilt)
            # Index the new boxes.
            present = dict(rebuilt)
    # Otherwise, when the source's keyed box is inside its user data...
    elif theirs_meta and _is_keyed(theirs_meta):
        # Strip the 4 version/flag bytes when present so both boxes have the same form.
        theirs_meta = theirs_meta if theirs_meta[4:8] == b'hdlr' else theirs_meta[4:]
        # A keyed box in the output's user data, if any.
        inner = next(iter(_user_keyed(rebuilt)), None)
        # The output's keyed boxes: its own and the one in its user data.
        mine = [box for box in (present.get(b'meta'), inner) if box and _is_keyed(box)]
        # held collects the output's recording keys.
        held = {}
        # In reverse so that the output's own box wins over the user-data one.
        for found in reversed(mine):
            # Add its recording keys.
            held.update(_recording_keys(found))
        # The recording keys the source wants.
        wanted_keys = _recording_keys(theirs_meta)
        # differs: some wanted key is missing or different in the output.
        differs = any(held.get(key) != value for key, value in wanted_keys.items())
        # Replacing must lose nothing the output added. FFmpeg repeats a few user-data entries as keys, and a
        # copy that passes through MKV writes the source's own keys again in capitals.
        # Names the source already has, plus names FFmpeg derives from user data.
        known = {key.lower() for key in wanted_keys} | DERIVED_KEYS
        # Output keys beyond those: things the output added that replacing would lose.
        extra = [key for key in held if key.lower() not in known]
        # There are differences and extra keys: check whether the extra ones are only repeats.
        if differs and extra:
            # FFmpeg also reads the source's user-data entries as tags, under its own names for them.
            # Add the names ffprobe reports for the source's user-data entries.
            known |= set(text_tags(source))
            # Keep only extra keys that are still unexplained.
            extra = [key for key in extra if key.lower() not in known]
        # Replace only when nothing the output added would be lost.
        if differs and not extra:
            # The output has a keyed box in its user data.
            if inner:
                # Remove keyed meta boxes from the output's user data, leaving other children.
                rebuilt = [(key, b''.join(library.box(kind, child) for kind, child in library.atoms(value)
                                          if kind != b'meta' or not _is_keyed(child)) if key == b'udta' else value)
                           for key, value in rebuilt]
            # Remove the output's top-level keyed meta box.
            rebuilt = [(key, value) for key, value in rebuilt if not (key == b'meta' and _is_keyed(value))]
            # Put the source's keyed box in its place.
            rebuilt.append((b'meta', theirs_meta))
            # Index the new boxes.
            present = dict(rebuilt)
    # The source has user data.
    if b'udta' in original_top:
        # The source's user-data entries that describe the recording.
        theirs = [(kind, value) for kind, value in library.atoms(original_top[b'udta']) if _describes(kind)]
        # The output's user data, if any.
        mine = present.get(b'udta')
        # The entry types the output already has.
        held = {kind for kind, _ in library.atoms(mine)} if mine is not None else set()
        # The source's entries of types the output lacks, as bytes ready to append.
        extra = b''.join(library.box(kind, value) for kind, value in theirs if kind not in held)
        # Something is missing.
        if extra:
            # The output has no user data: add a new box with those entries.
            if mine is None:
                # Add the user data box.
                rebuilt.append((b'udta', extra))
            # The output has user data: append the entries to it.
            else:
                # Rebuild, appending to the user data only.
                rebuilt = [(key, value + extra if key == b'udta' else value) for key, value in rebuilt]
    # The source's iTunes-style list, if it has one (assigned in the test with the walrus operator).
    if wanted_list := _itunes_list(original):
        # Put the list in (replacing same-named entries) and remove tags FFmpeg repeated.
        rebuilt = _drop_repeats(_with_itunes_list(rebuilt, wanted_list), original)
    # The source's own box is an iTunes-style list.
    if own and not _is_keyed(own):
        # Move FFmpeg's repeats of that list out.
        rebuilt = _list_in_own_box(rebuilt, original, own)
    # The new movie payload.
    body = b''.join(library.box(key, value) for key, value in rebuilt)
    # A file that already holds everything is not rewritten.
    # Nothing changed: the output is left as it is.
    if body == before:
        # Done; the file was not touched.
        return
    # How much the movie box grows (positive) or shrinks; +8 for the box header.
    delta = len(body) + 8 - length
    # The size changed and media data follows the movie box.
    if delta and start + length < output.stat().st_size:
        # Shift the offsets of that data by the size change so the chunk tables stay correct.
        body = _shift_offsets(body, start + length, delta)
    # The whole new movie box (header and payload).
    changed = library.box(b'moov', body)
    # Open the output for reading and writing without truncating ('r+b'); closed by the with-statement.
    with output.open('r+b') as file:
        # Go to the end of the old movie box.
        file.seek(start + length)
        # Media data after the index is moved in place, from a copy, so large files stay in step.
        # A hidden temporary file beside the output with a random name (secrets.token_hex), so concurrent jobs do not clash.
        tail = output.with_name(f'.mm-{secrets.token_hex(6)}.tail')
        # The output has not been changed yet, so a failure while copying the data (a full disk, say) only has to remove the
        # temporary file. Once the output is being rewritten below, the temporary file is the only intact copy of the data
        # behind the index, so it is kept on a failure there.
        try:
            # Open it for writing.
            with tail.open('wb') as spare:
                # Read the data behind the old movie box in 8 MiB blocks (8 << 20) so large files do not fill memory; the walrus operator ends the loop at an empty read.
                while block := file.read(8 << 20):
                    # Copy each block to the temporary file.
                    spare.write(block)
        # Any failure at all, then the error goes on to the caller.
        except BaseException:
            # Remove the half-written temporary file.
            tail.unlink(missing_ok=True)
            # Pass the original error on.
            raise
        # Go to where the old movie box started.
        file.seek(start)
        # Write the new movie box.
        file.write(changed)
        # Re-open the saved data for reading.
        with tail.open('rb') as spare:
            # Read it back in blocks.
            while block := spare.read(8 << 20):
                # Write each block after the new movie box.
                file.write(block)
        # Cut the file to the new length: it is shorter when the movie box shrank.
        file.truncate()
        # The in-place rewrite is not atomic: an interruption after it starts can leave a damaged output, and then the hidden .mm-*.tail file is kept on purpose.
        # Delete the temporary file.
        tail.unlink()
