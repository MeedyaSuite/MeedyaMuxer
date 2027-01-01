# Read and write native library tags, resolve catalog records and publish verified packages.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/metadata_atoms_and_types

# Overview: this module is the write side of the library tooling. It puts
# finished metadata into media files and library sidecar files, and reads it
# back so callers can compare what was written. Main groups of code:
#   1. Low-level MP4/QuickTime box (atom) helpers: box(), atoms(), find_boxes(),
#      encode_boxes() and the mp4_* / write_* functions built on them. They edit
#      the movie index ('moov' box) in place so media samples never move.
#      Box layout: https://developer.apple.com/documentation/quicktime-file-format/movie_atoms (also https://mp4ra.org/registered-types/boxes)
#   2. Native tag writing and reading for MP4 and Matroska (MKV) files.
#   3. Catalog lookups (Apple, IMDb, TMDB, TVDB) that supply the metadata record.
#   4. Sidecar writers (NFO and similar) and the packaging of finished files into
#      the library folder.
# It is imported by several modules in src/ (remux_helper.py, chapter_mp4.py,
# mp4_edits.py and others) and has no user interface of its own.
"""Write verified media metadata and library sidecars."""
# Imported first: job_control provides the "precious file" and staging helpers
# used when a finished file is placed in the library.
# job_control also supplies the staging and precious-file helpers used in this module.
# eidr: the EIDR number's shape and check character (D-623).
import eidr
import job_control
# check_steps: names each long checking step of a package and moves the bar through it (#405).
import check_steps
# subtitle_files: names of the original subtitle files published beside the video (D-554).
import subtitle_files
# errno gives the symbolic error numbers (ENOTSUP, EXDEV ...) used to decide when a hard link is not possible.
import errno
# base64 encodes poster pictures inside the Synology video-station sidecar.
import base64
# csv reads the tab-separated IMDb dataset files.
import csv
# hashlib gives SHA-256 digests that identify cover pictures, and MD5 for a sidecar field.
import hashlib
# gzip opens the compressed (.gz) IMDb dataset files.
import gzip
# date, datetime and timezone parse and format release dates and timestamps.
from datetime import date, datetime, timezone
# HTMLParser (standard library) is the base class for reading metadata out of web pages.
from html.parser import HTMLParser
# filecmp tells whether two files hold the same bytes (subtitle files already beside the video, D-555).
import filecmp
# json parses catalog replies and the metadata record stored inside files.
import free_space
import json
# os gives file-system calls such as chmod, rename and path checks.
import os
# plistlib reads and writes the Apple property list used for cast and crew credits.
import plistlib
# re is the regular-expression engine used to pick apart file names and tags.
import re
# shutil copies and moves files.
import shutil
# stat decodes file mode and flag bits (for example immutable flags).
import stat
# struct packs and unpacks the big-endian binary integers found in MP4 boxes.
import struct
# subprocess runs the external tools (ffmpeg, mkvpropedit and similar).
import subprocess
# urllib.error supplies the HTTP and network exception classes caught around catalog calls.
import urllib.error
# urllib.parse builds and splits URLs and query strings.
import urllib.parse
# urllib.request performs the HTTP requests to catalog services.
import urllib.request
# Path is the object-style file path type used throughout instead of plain strings.
from pathlib import Path
# ElementTree (as ET) reads and writes XML such as Matroska tag files and NFO files.
from xml.etree import ElementTree as ET

# safe_xml is the project's guarded XML reader (it refuses unsafe constructs such as external entities).
import safe_xml
# plain_damage is a decorator that turns low-level parse failures into plain-English "damaged file" messages.
from damaged_input import plain_damage


# Build an ISO media box with its enclosing length and four-byte type.
# box(kind, data): build one ISO base media box, the unit an MP4/MOV file is made of. Layout: a 4-byte big-endian total length (8-byte header plus payload), a 4-byte type code, then the payload.
# Inputs: kind is 4 bytes such as b'moov'; data is the payload bytes. Returns the whole box as bytes. No side effects.
# Spec: ISO/IEC 14496-12 box structure (see https://mp4ra.org/registered-types/boxes and https://developer.apple.com/documentation/quicktime-file-format/movie_atoms).
def box(kind, data):
    # struct.pack with '>I4s' writes a big-endian unsigned 32-bit length then the 4-byte type; the length counts the 8 header bytes, hence the + 8.
    return struct.pack('>I4s', len(data) + 8, kind) + data


# Iterate over validated child boxes in an in-memory payload.
# atoms(data): generator that walks the child boxes packed inside a payload already in memory and yields (type, payload) for each one.
# Raises ValueError when a box size is impossible, so a damaged file is reported instead of being misread. No side effects.
def atoms(data):
    # cursor is the byte position of the next box header inside data.
    cursor = 0
    # Keep going until every byte of the payload has been consumed.
    while cursor < len(data):
        # Apple's QuickTime writers may close a list of boxes with a few zero bytes.
        # Fewer than 8 bytes left cannot hold a box header (4-byte size + 4-byte type).
        if len(data) - cursor < 8:
            # Only zero bytes left means harmless padding, so stop cleanly.
            if not any(data[cursor:]):
                # return inside a generator simply ends the iteration.
                return
            # Non-zero leftovers are a real, truncated box: refuse the file.
            raise ValueError('Unexpected metadata box size.')
        # struct.unpack_from reads the big-endian 32-bit size and 4-byte type at cursor without copying the data.
        size, key = struct.unpack_from('>I4s', data, cursor)
        # A valid size must at least cover its own 8-byte header and must not run past the end of the payload.
        if not 8 <= size <= len(data) - cursor:
            # Report a size that is too small or too large.
            raise ValueError('Unexpected metadata box size.')
        # Yield the box type and its payload (everything after the 8-byte header).
        yield key, data[cursor+8:cursor+size]
        # Advance past this whole box to the next sibling.
        cursor += size


# Walk top-level or bounded file boxes without reading their media payloads.
# find_boxes(file, start, end): generator that walks the boxes stored in a real file between byte positions start and end, yielding (type, offset, total size, header size).
# It reads only box headers, never the media payloads, so it is cheap even on very large files. Raises ValueError for a truncated header or impossible size. Side effect: moves the file read position.
# Format note: a 32-bit size of 1 means the real size follows as a 64-bit number after the type ("large size"), see ISO/IEC 14496-12.
def find_boxes(file, start, end):
    # cursor is the file offset of the box being looked at.
    cursor = start
    # Stop when the walked region is used up.
    while cursor < end:
        # Jump to the start of this box header.
        file.seek(cursor)
        # A normal box header is 8 bytes.
        head = file.read(8)
        # Fewer than 8 bytes means the file ends mid-header.
        if len(head) < 8:
            # Refuse a truncated file rather than guess.
            raise ValueError('The file ends in the middle of a box header.')
        # struct.unpack '>I4s': big-endian 32-bit size and 4-byte type name.
        size, name = struct.unpack('>I4s', head)
        # header counts how many bytes the header itself takes; 8 for the normal form.
        header = 8
        # Size 1 is the marker for a 64-bit "large size" box (used for files over 4 GiB).
        if size == 1:
            # Read the 8-byte extended size that follows the type.
            extra = file.read(8)
            # Fewer than 8 bytes means the file is cut short.
            if len(extra) < 8:
                # Refuse a truncated file.
                raise ValueError('The file ends in the middle of a box header.')
            # '>Q' reads a big-endian unsigned 64-bit integer; the trailing comma unpacks the one-item tuple.
            size, = struct.unpack('>Q', extra)
            # The header is 16 bytes in the large-size form.
            header = 16
        # The box must hold its own header and fit inside the region being walked.
        if not header <= size <= end - cursor:
            # Reject an impossible size so a corrupt file cannot make us loop or read past the end.
            raise ValueError('Unsupported MP4 box size.')
        # Hand the caller the type, where the box starts, its full size and its header length.
        yield name, cursor, size, header
        # Move on to the next box in the region.
        cursor += size


# Combine ordered child boxes without changing unedited payloads.
# encode_boxes(items): turn a list of (type, payload) pairs back into one byte string by wrapping each payload in a box. Payloads that were not edited are passed through byte for byte. Pure function, returns bytes.
def encode_boxes(items):
    # Generator expression builds each box; b''.join concatenates them without extra copies.
    return b''.join(box(k, v) for k, v in items)


# Return the movie index location and whether it can grow at end of file.
# mp4_movie_index(file): locate the single 'moov' (movie index) box in an open MP4/MOV file.
# Returns (offset of the box, True when the box is the last thing in the file so it can grow, list of its child (type, payload) pairs). Raises ValueError unless exactly one moov exists.
# Why: all tag and track edits change the moov box, and only a tail moov can be rewritten longer without moving media data.
def mp4_movie_index(file):
    # file.seek(0, 2) moves to the end and returns that position, which is the file size.
    size = file.seek(0, 2)
    # Walk the whole top level of the file and keep every box header.
    boxes = list(find_boxes(file, 0, size))
    # List comprehension keeping position, size and header length of every 'moov' box.
    indexes = [(offset, length, header) for kind, offset, length, header in boxes if kind == b'moov']
    # A valid file has exactly one movie index.
    if len(indexes) != 1:
        # Refuse files with none or several.
        raise ValueError('Expected one MP4 movie index.')
    # Unpack the only match.
    offset, length, header = indexes[0]
    # Position the file at the start of the moov payload (after its header).
    file.seek(offset + header)
    # Return the offset, whether moov ends exactly at end of file, and the parsed children.
    return offset, offset + length == size, list(atoms(file.read(length - header)))


# Read the stable track ID and alternate group from a versioned header.
# mp4_track_header(track): read the track ID and the alternate group from a track's 'tkhd' box. tkhd comes in version 0 (32-bit times) and version 1 (64-bit times), so the field positions differ. Input: the list of child boxes of one 'trak'. Returns (track_id, alternate_group). Raises ValueError if the header is missing, duplicated, an unknown version or too short.
def mp4_track_header(track):
    # Collect the payload of every tkhd child (there must be exactly one).
    headers = [payload for kind, payload in track if kind == b'tkhd']
    # Exactly one non-empty header whose first byte (the version) is 0 or 1 is accepted.
    if len(headers) != 1 or not headers[0] or headers[0][0] not in (0, 1):
        # Refuse anything else.
        raise ValueError('Unexpected MP4 track header.')
    # Take the single header.
    header = headers[0]
    # Byte offsets of track_ID and alternate_group differ by version: (12, 34) for version 0, (20, 46) for version 1.
    id_offset, group_offset = (12, 34) if header[0] == 0 else (20, 46)
    # Make sure the header is long enough to hold the alternate group field.
    if len(header) < group_offset + 2:
        # Refuse a truncated header.
        raise ValueError('Truncated MP4 track header.')
    # Read the big-endian 32-bit track ID and 16-bit alternate group.
    return struct.unpack_from('>I', header, id_offset)[0], struct.unpack_from('>H', header, group_offset)[0]


# reorder_mp4_tracks(path, ordered_ids): rewrite the movie index so the tracks listed in ordered_ids appear in that order, moving only the 'trak' boxes. Media samples and track IDs stay where they are, so references between tracks remain valid. Edits the file in place and raises ValueError if the tracks cannot be matched or the index would change size.
def reorder_mp4_tracks(path, ordered_ids):
    """Reorder selected track boxes without moving samples or changing references."""
    # Open for in-place read and write ('r+b'); the with-statement closes the file even on error.
    with Path(path).open('r+b') as file:
        # Find the movie index and its children; the ignored value is the tail flag.
        offset, _, movie = mp4_movie_index(file)
        # Find the moov box again to learn its total length and header size.
        _, _, length, header = next(entry for entry in find_boxes(file, 0, file.seek(0, 2))
                                    if entry[0] == b'moov')
        # Set of the track IDs the caller wants to reorder.
        wanted = set(ordered_ids)
        # slots remembers where those tracks sit in the movie child list; tracks maps track ID to its box payload.
        slots, tracks = [], {}
        # Walk every movie child with its position.
        for index, (kind, data) in enumerate(movie):
            # Only 'trak' boxes are tracks; skip mvhd, udta and so on.
            if kind != b'trak':
                # Move on to the next child.
                continue
            # Read this track's ID by parsing its child boxes.
            track_id, _ = mp4_track_header(list(atoms(data)))
            # Only tracks the caller named are reordered.
            if track_id in wanted:
                # Remember this position in the movie child list.
                slots.append(index)
                # Remember the track's payload so it can be placed in a new slot.
                tracks[track_id] = data
        # Every wanted ID must be found and the counts must agree.
        if tracks.keys() != wanted or len(slots) != len(ordered_ids):
            # Refuse to guess if the request does not match the file.
            raise ValueError('Could not match the requested MP4 track order to the movie index.')
        # Pair each remembered slot with the track ID that should now occupy it.
        for slot, track_id in zip(slots, ordered_ids):
            # Put the chosen track's payload into that slot.
            movie[slot] = b'trak', tracks[track_id]
        # Re-encode the full movie children as one byte string.
        body = encode_boxes(movie)
        # The new body must be exactly as long as before, because the media offsets after it must not move.
        if len(body) != length - header:
            # Refuse a change that would shift the file layout.
            raise ValueError('Track ordering would change the movie index size.')
        # Go back to the start of the moov payload.
        file.seek(offset + header)
        # Overwrite the old body with the reordered one.
        file.write(body)


# Read fallback references alongside the alternate groups needed to interpret them.
# mp4_fallbacks(path): read the audio "fallback" track references (a 'fall' entry in a track's 'tref' box, meaning "if this track cannot be played use that one") together with each track's alternate group.
# Returns (links, groups): links maps track ID to the fallback track ID, groups maps track ID to its alternate group. Read-only. Raises ValueError for a malformed reference.
def mp4_fallbacks(path):
    # Open read-only.
    with Path(path).open('rb') as file:
        # Only the movie children are needed, so the file can be closed straight afterwards.
        _, _, movie = mp4_movie_index(file)
    # Two result dictionaries start empty.
    links, groups = {}, {}
    # Walk the movie children.
    for kind, payload in movie:
        # Ignore anything that is not a track.
        if kind != b'trak':
            # Move on.
            continue
        # Parse the track's child boxes.
        track = list(atoms(payload))
        # Read this track's ID and alternate group.
        track_id, group = mp4_track_header(track)
        # Record the group so the caller can interpret the link.
        groups[track_id] = group
        # Collect the payload of every 'fall' entry inside each track reference ('tref') box.
        references = [data for child, ref in track if child == b'tref'
                      for ref_type, data in atoms(ref) if ref_type == b'fall']
        # Only tracks that have a fallback need more work.
        if references:
            # A fallback entry must name exactly one 4-byte track ID.
            if len(references) != 1 or len(references[0]) != 4:
                # Refuse anything else.
                raise ValueError('Expected one target per MP4 fallback reference.')
            # '>I' unpacks the big-endian 32-bit target track ID; the comma unpacks the one-item tuple.
            links[track_id], = struct.unpack('>I', references[0])
    # Return both mappings.
    return links, groups


# Update track display names in the native index without moving media samples.
# write_mp4_track_names(path, names, *, relocate=False): set the display title of chosen tracks, given names mapping track ID to a text title. The title is stored in two places so players agree: the media handler ('hdlr') name and a track-level 'name' box inside 'udta'.
# The file is edited in place. If the new movie index (moov) is a different size and is not at the end of the file, a 'free' padding box absorbs the difference. When there is not enough padding and relocate is True, the new index is appended at the end of the file and the old one is turned into 'free' space, which is allowed only for a plain (not compressed or fragmented) index.
# Raises ValueError for a fragmented file, an unknown track, or too little padding. Side effect: writes to the file.
def write_mp4_track_names(path, names, *, relocate=False):
    # Open the file for in-place read and write; closes automatically.
    with Path(path).open('r+b') as file:
        # Find the file size by seeking to the end.
        end = file.seek(0, 2)
        # Read every top-level box header.
        boxes = list(find_boxes(file, 0, end))
        # Fragmented MP4 ('moof' boxes) keeps its track data elsewhere, so this simple edit is not safe.
        if any(kind == b'moof' for kind, *_ in boxes):
            # Refuse fragmented files.
            raise ValueError('Fragmented MP4 needs a new movie index.')
        # Locate the movie index, whether it is the last box, and its children.
        offset, at_end, movie = mp4_movie_index(file)
        # Take the size and header length of the moov box from the earlier walk.
        _, _, size, header = next(entry for entry in boxes if entry[0] == b'moov')
        # Only the plain 8-byte header form is supported here (not a 64-bit large size).
        if header != 8:
            # Refuse the unsupported form.
            raise ValueError('Unsupported MP4 movie index header.')
        # found tracks which requested IDs were actually matched.
        found = set()
        # Walk movie children with their positions.
        for index, (kind, payload) in enumerate(movie):
            # Skip anything that is not a track.
            if kind != b'trak':
                # Move on.
                continue
            # Parse the track's child boxes.
            track = list(atoms(payload))
            # Read the track ID.
            track_id, _ = mp4_track_header(track)
            # Leave tracks the caller did not ask about untouched.
            if track_id not in names:
                # Move on.
                continue
            # Remember this ID was matched.
            found.add(track_id)
            # Encode the new title as UTF-8 bytes.
            title = names[track_id].encode('utf-8')
            # Walk the track's children to find its media box.
            for child_index, (child, content) in enumerate(track):
                # The 'mdia' box holds the handler that carries the track name.
                if child == b'mdia':
                    # Parse the children of the media box.
                    media = list(atoms(content))
                    # Positions of every handler ('hdlr') child.
                    handlers = [i for i, (key, _) in enumerate(media) if key == b'hdlr']
                    # There must be exactly one handler of at least 24 bytes (version/flags, type, subtype and reserved fields).
                    if len(handlers) != 1 or len(media[handlers[0]][1]) < 24:
                        # Refuse an unexpected layout.
                        raise ValueError('Could not identify the MP4 track handler.')
                    # Take the one handler position.
                    handler = handlers[0]
                    # Keep the first 24 bytes of the handler and replace its name with the title as a C-style string ending in a zero byte.
                    media[handler] = b'hdlr', media[handler][1][:24] + title + b'\0'
                    # Rebuild the media box with the new handler and store it back in the track.
                    track[child_index] = child, encode_boxes(media)
            # Positions of the track's user data ('udta') boxes.
            users = [i for i, (child, _) in enumerate(track) if child == b'udta']
            # More than one udta is ambiguous.
            if len(users) > 1:
                # Refuse it.
                raise ValueError('Multiple MP4 track user data boxes.')
            # Keep existing udta children except the old 'name' box (empty list if there was no udta).
            user = [(key, value) for key, value in atoms(track[users[0]][1]) if key != b'name'] if users else []
            # Append the new name box.
            user.append((b'name', title))
            # Was there an existing udta box?
            if users:
                # Replace it with the rebuilt one.
                track[users[0]] = b'udta', encode_boxes(user)
            else:
                # No udta existed, so add a new one to the track.
                track.append((b'udta', encode_boxes(user)))
            # Put the rebuilt track back into the movie children.
            movie[index] = kind, encode_boxes(track)
        # Every requested track ID must have been found.
        if found != names.keys():
            # Refuse a partial match.
            raise ValueError('Could not match all MP4 track IDs.')
        # Build the complete new movie index box.
        encoded = box(b'moov', encode_boxes(movie))
        # When the index is not at the end, its size must not change or the data after it would shift.
        if not at_end and len(encoded) != size:
            # Look for a 'free' padding box to give up or grow.
            padding = next((i for i, (key, _) in enumerate(movie) if key == b'free'), None)
            # If there is padding, remove it so the exact leftover can be recalculated.
            if padding is not None:
                # Delete the padding box.
                del movie[padding]
            # Bytes still available to fill with new padding.
            remaining = size - len(box(b'moov', encode_boxes(movie)))
            # Leftover of 1-7 bytes cannot hold a box header, and a negative value means the new index is too big.
            if remaining < 0 or 0 < remaining < 8:
                # Relocation is allowed only when requested and when the index is not compressed or fragmented ('cmov' or 'mvex').
                if not relocate or any(key in {b'cmov', b'mvex'} for key, _ in movie):
                    # Otherwise refuse, because there is no room to write the index in place.
                    raise ValueError('The MP4 movie index has insufficient padding for these titles.')
                # Move to the end of the file.
                file.seek(0, 2)
                # Append a complete new movie index there.
                file.write(box(b'moov', encode_boxes(movie)))
                # Go back to the old moov position, skipping its 4-byte size.
                file.seek(offset + 4)
                # Rename the old index to 'free' so players ignore it. Its bytes stay in place so nothing else moves.
                file.write(b'free')
                # Done: leave without the in-place write below.
                return
            # A positive leftover has to be filled with a padding box.
            if remaining:
                # Append a 'free' box (8 byte header plus zero bytes) to take up the slack.
                movie.append((b'free', bytes(remaining - 8)))
            # Rebuild the index including the padding.
            encoded = box(b'moov', encode_boxes(movie))
        # Move to the old index position.
        file.seek(offset)
        # Write the new index over the old one.
        file.write(encoded)
        # If the index was last in the file, the new one may be shorter or longer than the old.
        if at_end:
            # Cut off any leftover tail bytes.
            file.truncate()


# write_delayed_aac_edits(path, edits): in an MP4 staged by FFmpeg, rewrite the edit list ('elst') of AAC audio tracks so one edit is a leading empty edit (the positive presentation delay) and the next plays the media from the source's priming skip. edits maps track ID to (delay in seconds, priming in samples or None).
# Requires a movie index at the end of the file (a "staged tail index"). Raises ValueError if the edit list is unsupported or inconsistent with the source. Side effect: rewrites the movie index in place and truncates the file after it.
# Edit list format: https://developer.apple.com/documentation/quicktime-file-format/edit_list_atom
def write_delayed_aac_edits(path, edits):
    """Keep the source priming skip and positive presentation delay together."""
    # Open the file for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the movie index and learn if it is at the end of the file.
        offset, at_end, movie = mp4_movie_index(file)
        # The index can only grow safely at the end.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('AAC edit repair requires a staged tail movie index.')
        # Convert the movie children to a dict to get the movie header ('mvhd').
        mvhd = dict(movie)[b'mvhd']
        # The movie time scale (ticks per second) is at byte 12, or 20 for the 64-bit version 1 header.
        movie_scale, = struct.unpack_from('>I', mvhd, 20 if mvhd[0] == 1 else 12)
        # Track which edited IDs were matched.
        found = set()
        # Walk the movie children with positions.
        for i, (kind, payload) in enumerate(movie):
            # Only tracks.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track children.
            track = list(atoms(payload))
            # Read the track ID.
            track_id, _ = mp4_track_header(track)
            # Only edit tracks named by the caller.
            if track_id not in edits:
                # Skip others.
                continue
            # Remember this track was matched.
            found.add(track_id)
            # delay is in seconds; priming is the start skip in media samples, or None.
            delay, priming = edits[track_id]
            # Find the media header ('mdhd') to read the audio sample rate time scale.
            mdhd = dict(atoms(dict(track)[b'mdia']))[b'mdhd']
            # The media time scale is at byte 12, or 20 for version 1.
            media_scale, = struct.unpack_from('>I', mdhd, 20 if mdhd[0] == 1 else 12)
            # Child boxes of the track's edit box ('edts'), empty if absent.
            children = list(atoms(dict(track).get(b'edts', b'')))
            # Take the edit list payload, or empty bytes if none.
            edit = dict(children).get(b'elst', b'')
            # The edit list must exist and be version 0 or 1.
            if not edit or edit[0] not in (0, 1):
                # Refuse otherwise.
                raise ValueError('The AAC track has no supported edit list.')
            # Entry layout: version 1 uses 64-bit duration and media time, version 0 uses 32-bit.
            fmt = '>Qqi' if edit[0] else '>Iii'
            # Entry count (4 bytes at offset 4) and the byte size of one entry.
            count, size = int.from_bytes(edit[4:8], 'big'), struct.calcsize(fmt)
            # Only one or two entries are understood and the payload must match exactly.
            if count not in (1, 2) or len(edit) != 8 + count * size:
                # Refuse a complex list.
                raise ValueError('The AAC track has a complex edit list.')
            # Decode each entry as (duration, media time, rate) starting after the 8-byte header.
            entries = [struct.unpack_from(fmt, edit, 8 + n * size) for n in range(count)]
            # When two entries exist the first must be an empty edit (media time -1).
            # A longer delay is already written as an empty edit followed by the media.
            # Test that.
            if count == 2 and entries[0][1] != -1:
                # Refuse otherwise.
                raise ValueError('The AAC track has a complex edit list.')
            # The last entry is the one that plays media.
            duration, media_time, rate = entries[-1]
            # With two entries, fold the empty edit's duration into the total.
            if count == 2:
                # Add it.
                duration += entries[0][0]
            # The delay expressed in movie time scale ticks.
            gap = round(delay * movie_scale)
            # For a new AAC encode FFmpeg folded the positive delay into
            # its priming edit. Recover the pre-delay media skip from that edit.
            # Skip in media samples: use the source priming if known, otherwise the stored media time plus the delay.
            skip = (round(priming * media_scale) if priming is not None
                    else media_time + round(delay * media_scale))
            # Sanity check: delay must be positive and shorter than the whole duration, the skip must exceed the old media time, and the rate must be 1.0 (65536 in 16.16 fixed point).
            if not (0 < gap < duration and 0 <= media_time < skip and rate == 65536):
                # Refuse an inconsistent edit list.
                raise ValueError('The AAC edit list is inconsistent with source priming.')
            # New edit list header: version 1 and two entries.
            repaired = b'\x01\0\0\0' + struct.pack('>I', 2)
            # Two version 1 entries: an empty edit of the delay, then the remaining duration playing from skip.
            repaired += struct.pack('>QqiQqi', gap, -1, rate, duration - gap, skip, rate)
            # Rebuild the edit children with the new 'elst'.
            replacement = encode_boxes((key, repaired if key == b'elst' else data) for key, data in children)
            # Rebuild the track with the new edit box and put it back.
            movie[i] = kind, encode_boxes((key, replacement if key == b'edts' else data) for key, data in track)
        # All requested tracks must have been found.
        if found != edits.keys():
            # Refuse a partial match.
            raise ValueError('Could not match all delayed AAC tracks.')
        # Back to the movie index start.
        file.seek(offset)
        # Write the whole new movie index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Drop any bytes left after it.
        file.truncate()


# write_aac_start_skips(path, skips): see the docstring below. Reads and rewrites the media header duration, the sample table 'stts' (time to sample) and the edit list of each named AAC track, in place, on a staged tail movie index.
def write_aac_start_skips(path, skips):
    """Give an AAC track the start skip and sample lengths its source declared (F18, #92).

    skips maps a track number to (the skip in samples, the frame length, the end padding of the last packet).
    FFmpeg writes a start skip of 1008 where the source says 1024, and shortens the second and last samples to make
    up for it, which moves the decoded sound by 16 samples. The sample lengths become the source's (every packet one
    frame, the last one frame less its padding), the edit list starts at the source's skip and plays what the source
    played. No packet or its place in the file is touched. A track with a delay or other edits is refused.
    """
    # Open the file for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the movie index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can be rewritten safely.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('AAC edit repair requires a staged tail movie index.')
        # Movie header lookup.
        mvhd = dict(movie)[b'mvhd']
        # Movie time scale (ticks per second).
        movie_scale, = struct.unpack_from('>I', mvhd, 20 if mvhd[0] == 1 else 12)
        # Track which IDs were handled.
        found = set()
        # Walk movie children.
        for i, (kind, payload) in enumerate(movie):
            # Tracks only.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track's children.
            track = list(atoms(payload))
            # Read the track ID.
            track_id, _ = mp4_track_header(track)
            # Only the requested tracks.
            if track_id not in skips:
                # Skip others.
                continue
            # Remember this track was matched.
            found.add(track_id)
            # skip, frame length and end padding in samples, as declared by the source.
            skip, frame, padding = skips[track_id]
            # Children of the media box.
            media = list(atoms(dict(track)[b'mdia']))
            # Mutable copy of the media header so the duration can be patched.
            mdhd = bytearray(dict(media)[b'mdhd'])
            # Only versions 0 and 1 exist.
            if mdhd[0] not in (0, 1):
                # Refuse others.
                raise ValueError('Unsupported MP4 media header.')
            # Media time scale (ticks per second, normally the sample rate).
            media_scale, = struct.unpack_from('>I', mdhd, 20 if mdhd[0] else 12)
            # Children of the edit box.
            children = list(atoms(dict(track).get(b'edts', b'')))
            # Edit list payload.
            edit = dict(children).get(b'elst', b'')
            # It must exist and be version 0 or 1.
            if not edit or edit[0] not in (0, 1):
                # Refuse otherwise.
                raise ValueError('The AAC track has no supported edit list.')
            # Entry format (64-bit for version 1).
            fmt = '>Qqi' if edit[0] else '>Iii'
            # Size of one entry.
            size = struct.calcsize(fmt)
            # Exactly one entry of the exact size is expected.
            if int.from_bytes(edit[4:8], 'big') != 1 or len(edit) != 8 + size:
                # Refuse anything more complex.
                raise ValueError('The AAC track has a complex edit list.')
            # Read the single entry.
            duration, media_time, rate = struct.unpack_from(fmt, edit, 8)
            # Rate must be 1.0 and media time not negative.
            if rate != 65536 or media_time < 0:
                # Refuse other edit lists.
                raise ValueError('The AAC edit list is not a plain one.')
            # Sample count and the sample table
            # Descend media box -> media information ('minf') -> sample table ('stbl') -> 'stts'. See https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
            info = list(atoms(dict(media)[b'minf']))
            # Children of the sample table.
            table = list(atoms(dict(info)[b'stbl']))
            # The time-to-sample table payload.
            stts = dict(table)[b'stts']
            # Decode (sample count, sample delta) runs after the 8-byte header; the count is at bytes 4-8.
            runs = [struct.unpack_from('>II', stts, 8 + 8 * n) for n in range(int.from_bytes(stts[4:8], 'big'))]
            # Total number of samples.
            count = sum(c for c, _ in runs)
            # Need at least two samples, a padding smaller than one frame and no delta above the frame length.
            if count < 2 or not 0 <= padding < frame or any(d > frame for _, d in runs):
                # Refuse a table that cannot be repaired.
                raise ValueError('The AAC sample table is not one that can be repaired.')
            # New table: all samples but the last have the full frame length; the last is one frame less its padding.
            lengths = [(count - 1, frame), (1, frame - padding)]
            # New total media duration in samples.
            total = (count - 1) * frame + frame - padding
            # Rebuild the stts payload with two runs.
            new_stts = stts[:4] + struct.pack('>I', 2) + b''.join(struct.pack('>II', c, d) for c, d in lengths)
            # Replace the stts inside the table.
            table = [(key, new_stts if key == b'stts' else data) for key, data in table]
            # Put the rebuilt table back in the media information.
            info = [(key, encode_boxes(table) if key == b'stbl' else data) for key, data in info]
            # Write the new total into the media header duration (64-bit at 24 for version 1, 32-bit at 16 for version 0).
            struct.pack_into('>Q' if mdhd[0] else '>I', mdhd, 24 if mdhd[0] else 16, total)
            # Rebuild the media box with new header and information.
            media = [(key, bytes(mdhd) if key == b'mdhd' else encode_boxes(info) if key == b'minf' else data)
                     for key, data in media]
            # New edit duration in movie ticks: samples played (total minus skip) converted from media to movie time.
            length = round((total - skip) * movie_scale / media_scale)
            # It must be positive and within one second of the old duration.
            if length <= 0 or abs(length - duration) > movie_scale:
                # Refuse a large difference.
                raise ValueError('The AAC edit list differs too much from the source to be repaired.')
            # Keep the old edit header and write the entry with the new duration, the source skip and the rate.
            repaired = edit[:8] + struct.pack(fmt, length, skip, rate)
            # Rebuild the edit children.
            replacement = encode_boxes((key, repaired if key == b'elst' else data) for key, data in children)
            # Rebuild the track with new media and edit boxes.
            written = [(key, encode_boxes(media) if key == b'mdia' else replacement if key == b'edts' else data)
                       for key, data in track]
            # Put the track back.
            movie[i] = kind, encode_boxes(written)
        # All requested tracks must be found.
        if found != skips.keys():
            # Refuse a partial match.
            raise ValueError('Could not match all AAC tracks.')
        # Back to index start.
        file.seek(offset)
        # Write the new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Drop trailing bytes.
        file.truncate()


# Constants: the track characteristic tags ('tagc' values) that this module reads and writes. Names follow Apple's public.* tag registry; org.meedyasuite.* values are this project's own.
# This one marks audio that describes the video for blind or low-vision viewers (audio description).
AUDIO_DESCRIPTION_TAG = b'public.accessibility.describes-video'
# Marks original-language content.
ORIGINAL_TRACK_TAG = b'public.original-content'
# Older project-specific spelling of the original-track tag, still read.
LEGACY_ORIGINAL_TRACK_TAG = b'org.meedyasuite.original-track'
# Marks the main program content.
MAIN_CONTENT_TAG = b'public.main-program-content'
# Marks auxiliary content.
AUXILIARY_CONTENT_TAG = b'public.auxiliary-content'
# Marks a dubbed translation.
DUBBED_TAG = b'public.translation.dubbed'
# Marks a voice-over translation.
VOICE_OVER_TAG = b'public.translation.voice-over'
# Generic translation tag.
TRANSLATION_TAG = b'public.translation'
# Marks audio that enhances speech intelligibility (dialogue boost).
SPEECH_INTELLIGIBILITY_TAG = b'public.accessibility.enhances-speech-intelligibility'
# Marks subtitles that transcribe spoken dialogue.
TRANSCRIBES_DIALOG_TAG = b'public.accessibility.transcribes-spoken-dialog'
# Marks text that describes music and sound.
DESCRIBES_SOUND_TAG = b'public.accessibility.describes-music-and-sound'
# Marks subtitles that show forced (foreign-speech-only) lines.
FORCED_SUBTITLES_TAG = b'public.subtitles.forced-only'
# Prefix of project-specific tags that carry per-track metadata.
TRACK_METADATA_TAG_PREFIX = b'org.meedyasuite.track-metadata:'
# Names of the per-track metadata values stored behind that prefix.
# The last three are the sound marks of one track (D-317, D-318); finish_probe puts them in the stream's tags and a remux
# carries them.
TRACK_METADATA_KEYS = {'source_id', 'filename', 'mimetype', 'isBinaural', 'isHeadphoneProcessed', 'isDownmix'}


# The canonical track metadata key for a tag name, or None. Any letter case, with or without the MeedyaMeta: prefix, as in
# stereo_kind.has_tag (#508).
def track_metadata_key(name):
    name = str(name)
    if name.casefold().startswith('meedyameta:'):
        name = name[len('meedyameta:'):]
    return next((key for key in TRACK_METADATA_KEYS if key.casefold() == name.casefold()), None)


# The name (casefold) inside a per-track marker 'tagc' value, or None when the value is not one of ours.
def _marker_key(value):
    if not value.startswith(TRACK_METADATA_TAG_PREFIX):
        return None
    return value[len(TRACK_METADATA_TAG_PREFIX):].rstrip(b'\0').partition(b':')[0].decode('utf-8', 'replace').casefold()


# Index native characteristic tags by the track IDs that carry them.
# mp4_characteristic_ids(path, *characteristics, prefixes=()): find which tracks carry which 'tagc' characteristic tags.
# Returns a dict mapping each requested tag (and any tag starting with one of prefixes) to the set of track IDs that have it. Read-only.
def mp4_characteristic_ids(path, *characteristics, prefixes=()):
    # Open read-only.
    with Path(path).open('rb') as file:
        # Get the movie children and close the file.
        _, _, movie = mp4_movie_index(file)
    # Start with an empty set for each requested tag.
    ids = {value: set() for value in characteristics}
    # Walk the movie children.
    for kind, payload in movie:
        # Tracks only.
        if kind != b'trak':
            # Skip others.
            continue
        # Parse the track's children.
        track = list(atoms(payload))
        # Look at each child of the track.
        for child, user in track:
            # User data ('udta') holds the tags.
            if child == b'udta':
                # Loop over the user data entries.
                for tag, value in atoms(user):
                    # tagc values may end with a zero byte; remove it for comparison.
                    value = value.rstrip(b'\0') if tag == b'tagc' else value
                    # Keep tagc entries that were requested or start with a wanted prefix.
                    if tag == b'tagc' and (value in ids or value.startswith(prefixes)):
                        # Record the track ID under that tag, creating the set if it is a prefixed tag.
                        ids.setdefault(value, set()).add(mp4_track_header(track)[0])
    # Return the tag-to-tracks mapping.
    return ids


# Add selected characteristics to an expandable staged movie index.
# write_mp4_characteristics(path, characteristics): add characteristic tags to tracks. characteristics maps a tag value (bytes) to the set of track IDs that should carry it. Existing tags stay; a tag already present is not duplicated.
# Requires a movie index at the end of the file. Raises ValueError if user data is ambiguous or a track cannot be matched. Side effect: rewrites the index in place.
def write_mp4_characteristics(path, characteristics):
    # All track IDs mentioned anywhere in the mapping.
    ids = set().union(*characteristics.values())
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can be grown.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('Track characteristics require a staged tail movie index.')
        # Track the IDs that were found.
        found = set()
        # Walk movie children.
        for index, (kind, payload) in enumerate(movie):
            # Tracks only.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track.
            track = list(atoms(payload))
            # Read its ID.
            track_id, _ = mp4_track_header(track)
            # Skip tracks nobody asked about.
            if track_id not in ids:
                # Skip them.
                continue
            # Remember this ID.
            found.add(track_id)
            # Positions of the track's user data boxes.
            users = [i for i, (child, _) in enumerate(track) if child == b'udta']
            # More than one is ambiguous.
            if len(users) > 1:
                # Refuse it.
                raise ValueError('Multiple MP4 track user data boxes.')
            # Existing user data entries (or none).
            tags = list(atoms(track[users[0]][1])) if users else []
            # For each tag and the tracks that should carry it.
            for value, selected in characteristics.items():
                # The tag entry to add.
                tag = (b'tagc', value)
                # Add only if this track is selected and does not have it already.
                if track_id in selected and tag not in tags:
                    # Append it.
                    tags.append(tag)
            # Build the user data entry.
            user = b'udta', encode_boxes(tags)
            # Did the track already have user data?
            if users:
                # Replace it.
                track[users[0]] = user
            else:
                # Otherwise add it.
                track.append(user)
            # Put the track back in the movie children.
            movie[index] = kind, encode_boxes(track)
        # Every requested track must have been found.
        if found != ids:
            # Refuse a partial match.
            raise ValueError('Could not match the MP4 tracks for characteristic tags.')
        # Back to index start.
        file.seek(offset)
        # Write the new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Drop trailing bytes.
        file.truncate()


# The standard role box that records commentary. FFmpeg reads it from MOV but writes it only to MP4.
# The kind box that records a "commentary" role: version/flags (4 zero bytes), then the DASH role scheme URI and the value, each ending in a zero byte. Box rules: https://developer.apple.com/documentation/quicktime-file-format/user_data_atoms
COMMENTARY_ROLE = b'kind', bytes(4) + b'urn:mpeg:dash:role:2011\0commentary\0'


# Mark commentary tracks in an expandable staged movie index.
# write_commentary_roles(path, ids): add the commentary role ('kind') box to the tracks whose IDs are in ids; an existing one is not duplicated. Same requirements and errors as write_mp4_characteristics. Side effect: rewrites the index in place.
def write_commentary_roles(path, ids):
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can be grown.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('Track roles require a staged tail movie index.')
        # Track found IDs.
        found = set()
        # Walk movie children.
        for index, (kind, payload) in enumerate(movie):
            # Tracks only.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track.
            track = list(atoms(payload))
            # Read its ID.
            track_id, _ = mp4_track_header(track)
            # Skip tracks not named.
            if track_id not in ids:
                # Skip them.
                continue
            # Remember this ID.
            found.add(track_id)
            # Positions of user data boxes.
            users = [i for i, (child, _) in enumerate(track) if child == b'udta']
            # More than one is ambiguous.
            if len(users) > 1:
                # Refuse it.
                raise ValueError('Multiple MP4 track user data boxes.')
            # Existing user data entries.
            tags = list(atoms(track[users[0]][1])) if users else []
            # Add only if missing.
            if COMMENTARY_ROLE not in tags:
                # Append the role box.
                tags.append(COMMENTARY_ROLE)
            # Build the user data entry.
            user = b'udta', encode_boxes(tags)
            # Was there existing user data?
            if users:
                # Replace it.
                track[users[0]] = user
            else:
                # Otherwise add it.
                track.append(user)
            # Put the track back.
            movie[index] = kind, encode_boxes(track)
        # All must be found.
        if found != ids:
            # Refuse a partial match.
            raise ValueError('Could not match the commentary tracks.')
        # Back to index start.
        file.seek(offset)
        # Write the new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Drop trailing bytes.
        file.truncate()


# Replace the audio fallback references while preserving other track relationships.
# write_mp4_fallbacks(path, links): replace the audio fallback ('fall') references. links maps a track ID to the track ID it falls back to. Other track reference types are kept. Requires a tail movie index; raises ValueError otherwise. Side effect: rewrites the index in place.
def write_mp4_fallbacks(path, links):
    # Editing a tail index leaves all existing media chunk offsets intact.
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can grow.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('Fallback authoring requires a staged MP4 with its movie index at the end.')
        # New movie children are collected here.
        updated = []
        # Walk movie children.
        for kind, payload in movie:
            # Only tracks are changed.
            if kind == b'trak':
                # Parse the track's children.
                track = list(atoms(payload))
                # Read its ID.
                track_id, _ = mp4_track_header(track)
                # Keep every existing reference (tref) child except the old 'fall' ones.
                references = [(ref_type, data) for child, ref in track if child == b'tref'
                              for ref_type, data in atoms(ref) if ref_type != b'fall']
                # If this track has a new fallback link...
                if track_id in links:
                    # add it as a 'fall' entry holding the 32-bit target track ID.
                    references.append((b'fall', struct.pack('>I', links[track_id])))
                # Rewrite the track if it gets a link or already had a reference box that must be dropped or rebuilt.
                if track_id in links or any(child == b'tref' for child, _ in track):
                    # Remove the old reference box from the track.
                    track = [(child, data) for child, data in track if child != b'tref']
                    # Only add a new one when references remain.
                    if references:
                        # Append the rebuilt reference box.
                        track.append((b'tref', encode_boxes(references)))
                    # Re-encode the track.
                    payload = encode_boxes(track)
            # Keep the (possibly changed) child.
            updated.append((kind, payload))
        # Build the full new movie index.
        encoded = box(b'moov', encode_boxes(updated))
        # Go to the old index start.
        file.seek(offset)
        # Write it.
        file.write(encoded)
        # Drop trailing bytes.
        file.truncate()


# Maps the editable track characteristic names used by the app (keys) to the 'tagc' tag values written into MP4 (values).
MP4_EDITABLE_CHARACTERISTICS = {
    'main': MAIN_CONTENT_TAG, 'auxiliary': AUXILIARY_CONTENT_TAG, 'original': ORIGINAL_TRACK_TAG,
    'describes_video': AUDIO_DESCRIPTION_TAG, 'dialogue': SPEECH_INTELLIGIBILITY_TAG,
    'dubbed': DUBBED_TAG, 'voice_over': VOICE_OVER_TAG, 'translated': TRANSLATION_TAG,
    'transcribes': TRANSCRIBES_DIALOG_TAG, 'describes_sound': DESCRIBES_SOUND_TAG,
    'forced_only': FORCED_SUBTITLES_TAG,
}
# Editable track references: the app name and the 4-character code of the reference type ('fall' fallback, 'folw' subtitles follow audio).
MP4_EDITABLE_REFERENCES = {'fallback': b'fall', 'subtitles': b'folw'}
# Maps the editable track flags used by the app to the matching Matroska track fields.
MKV_EDITABLE_FLAGS = {
    'default': 'default_track', 'enabled': 'enabled_track', 'forced': 'forced_track',
    'hearing_impaired': 'flag_hearing_impaired', 'visual_impaired': 'flag_visual_impaired',
    'descriptions': 'flag_text_descriptions', 'original': 'flag_original', 'comment': 'flag_commentary',
}


# Find alternate group and volume in either track header version.
# track_header_offsets(header): return the byte offsets of (alternate group, volume) inside a tkhd payload; they differ between version 0 and version 1. Raises ValueError for an unknown version.
def track_header_offsets(header):
    # A header must exist and its version byte must be 0 or 1.
    if not header or header[0] not in (0, 1):
        # Refuse otherwise.
        raise ValueError('Unsupported MP4 track header.')
    # Offsets for version 1 are (46, 48); for version 0 they are (34, 36).
    return (46, 48) if header[0] else (34, 36)


# Snapshot native track flags, language fields, volume, tags and references for readback.
# Decorator: plain_damage turns a parse failure into a plain message naming "movie index of the file".
@plain_damage('movie index of the file')
# mp4_track_properties(path): read, for every track, its enabled flag, alternate group, volume, characteristic tags, references and language boxes, so a caller can check what was really written. Returns a dict keyed by track ID. Read-only.
def mp4_track_properties(path):
    # Open read-only.
    with Path(path).open('rb') as file:
        # Get the movie children.
        _, _, movie = mp4_movie_index(file)
    # Result dictionary.
    result = {}
    # Walk movie children.
    for kind, payload in movie:
        # Tracks only.
        if kind != b'trak':
            # Skip others.
            continue
        # Parse the track.
        track = list(atoms(payload))
        # Read its ID.
        track_id, _ = mp4_track_header(track)
        # Dict of the track's children for quick lookup.
        boxes = dict(track)
        # The track header payload.
        header = boxes[b'tkhd']
        # Offsets of group and volume for this header version.
        group, volume = track_header_offsets(header)
        # Parsed track references, or an empty list.
        refs = list(atoms(boxes.get(b'tref', b'')))
        # Set of characteristic tags (trailing zero byte removed).
        tags = {value.rstrip(b'\0') for key, value in atoms(boxes.get(b'udta', b'')) if key == b'tagc'}
        # Build the per-track result. Bit 0 of byte 3 (the flags) is the enabled flag; the group is a 16-bit and the volume a signed 16-bit value.
        result[track_id] = {
            'enabled': bool(header[3] & 1), 'group': struct.unpack_from('>H', header, group)[0],
            'volume': struct.unpack_from('>h', header, volume)[0], 'tags': tags, 'references': refs,
            'language_boxes': [(key, value) for key, value in atoms(boxes[b'mdia'])
                               if key in {b'mdhd', b'elng'}],
        }
    # Return the per-track snapshot dictionary.
    return result


# write_mp4_track_properties(path, updates): write playback preferences into the native track boxes. updates maps a track ID to a dict that may hold: 'enabled' (0/1 flag in the track header), 'group' (alternate group), 'volume', 'language' (a pair: ISO 639-2 legacy code and a longer language tag), any key of MP4_EDITABLE_CHARACTERISTICS (tag present or not) and any key of MP4_EDITABLE_REFERENCES (target track ID or None to remove).
# Media samples and sample entries are never moved. If the movie index is not at the end of the file, the new index is appended at the end and the old one is renamed 'free'. Raises ValueError for an index that cannot be moved safely, an ambiguous layout or a track that cannot be matched. Side effect: writes to the file.
def write_mp4_track_properties(path, updates):
    """Write playback preferences without moving media samples or changing sample entries."""
    # Nothing to change means nothing to do.
    if not updates:
        # Leave without opening the file.
        return
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index and whether it is at the end of the file.
        offset, at_end, movie = mp4_movie_index(file)
        # When the index will move to the end, drop its 'free' padding children; otherwise keep all children.
        movie = [(kind, payload) for kind, payload in movie if not (not at_end and kind == b'free')]
        # A compressed ('cmov') or fragmented ('mvex') index cannot be safely relocated.
        if not at_end and any(kind in {b'cmov', b'mvex'} for kind, _ in movie):
            # Refuse such a file.
            raise ValueError('This MP4 movie index cannot be safely moved.')
        # Track which IDs were matched.
        found = set()
        # Walk movie children with positions.
        for index, (kind, payload) in enumerate(movie):
            # Tracks only.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track's children.
            track = list(atoms(payload))
            # Read the track ID.
            track_id, _ = mp4_track_header(track)
            # Ignore tracks without an update.
            if track_id not in updates:
                # Skip them.
                continue
            # Remember this ID was matched.
            found.add(track_id)
            # The changes requested for this track.
            change = updates[track_id]
            # These four child boxes are rewritten, so each must appear at most once.
            for box_type in (b'tkhd', b'mdia', b'udta', b'tref'):
                # Count children of this type.
                if sum(key == box_type for key, _ in track) > 1:
                    # More than one makes the edit ambiguous: refuse.
                    raise ValueError('Track has an ambiguous MP4 metadata layout.')
            # Dict of the track's children for lookup and replacement.
            boxes = dict(track)
            # Mutable copy of the track header so single fields can be patched.
            header = bytearray(boxes[b'tkhd'])
            # Offsets of group and volume in this header version.
            group, volume = track_header_offsets(header)
            # Is a new enabled flag requested?
            if 'enabled' in change:
                # Clear bit 0 of the flags byte (track_enabled) and set it from the request.
                header[3] = (header[3] & ~1) | change['enabled']
            # Is a new alternate group requested?
            if 'group' in change:
                # Write the 16-bit big-endian group number.
                struct.pack_into('>H', header, group, change['group'])
            # Is a new volume requested?
            if 'volume' in change:
                # Write the signed 16-bit volume (8.8 fixed point, 0x0100 is full volume).
                struct.pack_into('>h', header, volume, change['volume'])
            # Put the changed header back as bytes.
            boxes[b'tkhd'] = bytes(header)
            # Is a language change requested?
            if 'language' in change:
                # language is the extended tag; legacy is the three-letter ISO 639-2 code.
                language, legacy = change['language']
                # Parse the media box children.
                media = list(atoms(boxes[b'mdia']))
                # Mutable copy of the media header.
                mdhd = bytearray(dict(media)[b'mdhd'])
                # Only versions 0 and 1 exist.
                if mdhd[0] not in (0, 1):
                    # Refuse others.
                    raise ValueError('Unsupported MP4 media header.')
                # The legacy language field packs three letters, each (letter - 0x60) in 5 bits, at bit positions 10, 5 and 0.
                packed = sum((ord(char) - 96) << shift for char, shift in zip(legacy, (10, 5, 0)))
                # Write it into the media header (offset 32 for version 1, 20 for version 0).
                struct.pack_into('>H', mdhd, 32 if mdhd[0] else 20, packed)
                # Replace the media header and drop any old extended language ('elng') box.
                media = [(key, bytes(mdhd) if key == b'mdhd' else value) for key, value in media if key != b'elng']
                # Add the new elng box: 4 zero bytes (version/flags), the language tag and a terminating zero byte.
                media.append((b'elng', bytes(4) + language.encode('ascii') + b'\0'))
                # Rebuild the media box.
                boxes[b'mdia'] = encode_boxes(media)

            # The sound marks of one track (D-317): drop the old markers of these names, then add the new ones.
            if 'marks' in change:
                removed, added = change['marks']['remove'], change['marks']['add']
                user = [(name, data) for name, data in atoms(boxes.get(b'udta', b''))
                        if name != b'tagc' or _marker_key(data) not in removed]
                user += [(b'tagc', TRACK_METADATA_TAG_PREFIX + f'{key}:{value}'.encode('utf-8')) for key, value in added]
                boxes[b'udta'] = encode_boxes(user)

            # Apply tag and reference changes.
            for key, value in change.items():
                # Is this a characteristic name?
                if key in MP4_EDITABLE_CHARACTERISTICS:
                    # The 'tagc' value that name stands for.
                    tag = MP4_EDITABLE_CHARACTERISTICS[key]
                    # The original tag has an older spelling that must also be removed.
                    aliases = {tag, LEGACY_ORIGINAL_TRACK_TAG} if key == 'original' else {tag}
                    # Keep every user data entry except tagc entries of this characteristic.
                    user = [(name, data) for name, data in atoms(boxes.get(b'udta', b''))
                            if name != b'tagc' or data.rstrip(b'\0') not in aliases]
                    # A true value means the tag should be present.
                    if value:
                        # Add it.
                        user.append((b'tagc', tag))
                    # Rebuild user data.
                    boxes[b'udta'] = encode_boxes(user)
                # Is this a track reference name?
                elif key in MP4_EDITABLE_REFERENCES:
                    # The 4-character reference type.
                    tag = MP4_EDITABLE_REFERENCES[key]
                    # Keep every reference except the type being replaced.
                    refs = [(name, data) for name, data in atoms(boxes.get(b'tref', b'')) if name != tag]
                    # None means remove the reference.
                    if value is not None:
                        # Add a reference holding the 32-bit target track ID.
                        refs.append((tag, struct.pack('>I', value)))
                    # Rebuild the reference box.
                    boxes[b'tref'] = encode_boxes(refs)
            # The four child boxes this function manages.
            managed = {b'tkhd', b'mdia', b'udta', b'tref'}
            # Rebuild the track: replace managed children with the edited versions and keep the others as they were.
            written = [(key, boxes[key] if key in managed else value) for key, value in track]
            # Add udta or tref when the track did not have one before.
            written.extend((key, boxes[key]) for key in (b'udta', b'tref')
                           if key in boxes and all(existing != key for existing, _ in track))
            # Store the track back, leaving out udta and tref boxes that ended up empty.
            movie[index] = kind, encode_boxes((key, value) for key, value in written
                                               if value or key not in {b'udta', b'tref'})
        # All requested tracks must have been found.
        if found != updates.keys():
            # Refuse a partial match.
            raise ValueError('Could not match all edited tracks.')
        # In place: go to the old index. Otherwise go to the end of the file (seek whence 2).
        file.seek(offset if at_end else 0, 0 if at_end else 2)
        # Write the complete new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # At the end of the file the index may have shrunk.
        if at_end:
            # Remove leftover bytes.
            file.truncate()
        else:
            # Old index moved: seek to its type field, skipping the 4-byte size.
            file.seek(offset + 4)
            # Rename it to 'free' so players skip it; the bytes stay so no offsets change.
            file.write(b'free')


# A date as MP4 and MOV count it, in seconds from 1904, or None when they cannot hold it.
# mp4_time(text): convert an ISO date-time text to MP4 time (whole seconds since 1 January 1904 UTC). Returns None when the text cannot be parsed, the date is not representable, or it has a fractional second. Pure function.
def mp4_time(text):
    # Try to parse.
    try:
        # datetime.fromisoformat does not accept a trailing Z on Python 3.9, so it is turned into +00:00.
        when = datetime.fromisoformat(text.replace('Z', '+00:00'))
    # Not a valid date.
    except ValueError:
        # Report "cannot hold it".
        return None
    # No time zone given.
    if not when.tzinfo:
        # Treat it as UTC.
        when = when.replace(tzinfo=timezone.utc)
    # Seconds between the MP4 epoch and the date.
    seconds = (when - datetime(1904, 1, 1, tzinfo=timezone.utc)).total_seconds()
    # A fraction of a second has no place here.
    # Valid MP4 times are positive and fit in 32 bits; fractions are refused so nothing is silently rounded.
    return int(seconds) if 0 < seconds <= 0xffffffff and seconds == int(seconds) else None


# Set the creation date of chosen tracks, given by their number, without moving anything.
# write_mp4_track_dates(path, dates): set the creation time of tracks (the modification time field is left as it was). dates maps a track ID to an MP4 time (see mp4_time). Both the track header and the media header get the new creation time. The index size must not change; raises ValueError if it does. Side effect: rewrites the index in place.
def write_mp4_track_dates(path, dates):
    # header(value, when): return a copy of a tkhd/mdhd payload with its creation time set to when.
    def header(value, when):
        # Keep the 4 version/flags bytes, write the creation time (8 bytes for version 1, 4 for version 0), then keep everything after it (from the modification time on).
        return value[:4] + struct.pack('>Q' if value[0] else '>I', when) + value[12 if value[0] else 8:]

    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, _, movie = mp4_movie_index(file)
        # Walk movie children with positions.
        for position, (kind, value) in enumerate(movie):
            # Tracks only.
            if kind != b'trak':
                # Skip others.
                continue
            # Parse the track.
            children = list(atoms(value))
            # The track header payload.
            top = dict(children)[b'tkhd']
            # Look up this track's new time using its ID (offset 20 in version 1, 12 in version 0).
            when = dates.get(struct.unpack_from('>I', top, 20 if top[0] == 1 else 12)[0])
            # No date for this track.
            if when is None:
                # Skip it.
                continue
            # Rebuilt children are collected here.
            changed = []
            # Walk the track's children.
            for child, payload in children:
                # Track header?
                if child == b'tkhd':
                    # Set its times.
                    payload = header(payload, when)
                # Media box?
                elif child == b'mdia':
                    # Set the times in its media header and leave other children alone.
                    payload = encode_boxes((k, header(v, when) if k == b'mdhd' else v) for k, v in atoms(payload))
                # Keep the child.
                changed.append((child, payload))
            # Store the rebuilt track.
            movie[position] = kind, encode_boxes(changed)
        # Build the new index.
        updated = box(b'moov', encode_boxes(movie))
        # Go to the old index.
        file.seek(offset)
        # The first 4 bytes are the old size; it must equal the new one.
        if struct.unpack('>I', file.read(4))[0] != len(updated):
            # Refuse a size change, since nothing may move.
            raise ValueError('Writing the track dates changed the movie index size.')
        # Back to the index start.
        file.seek(offset)
        # Write the new index.
        file.write(updated)


# Read track IDs and native flags from MKVToolNix JSON.
# mkv_track_properties(path, identify='mkvmerge'): ask MKVToolNix (mkvmerge -J) to list the tracks of a Matroska file as JSON. Returns the list of track dicts. Raises CalledProcessError if the tool fails. Side effect: runs a subprocess.
def mkv_track_properties(path, identify='mkvmerge'):
    # Run the tool (https://mkvtoolnix.download/doc/mkvmerge.html) with check=True so a failure raises, capturing its output.
    result = subprocess.run([identify, '-J', str(path)], check=True, capture_output=True)
    # Parse the JSON and return its 'tracks' list.
    return json.loads(result.stdout)['tracks']


# Encode a value as an iTunes data box with its storage type.
# data(value, kind=1): build an iTunes 'data' box. kind is the type code (1 means UTF-8 text, 13 JPEG, 14 PNG, 27 BMP). A text value is encoded as UTF-8. The payload starts with the 32-bit type and a 32-bit locale of 0. Returns bytes.
def data(value, kind=1):
    # Text values need encoding.
    if isinstance(value, str):
        # Encode as UTF-8.
        value = value.encode('utf-8')
    # Wrap type, locale and value in a 'data' box.
    return box(b'data', struct.pack('>II', kind, 0) + value)


# Build an iTunes freeform tag from its domain, name and value.
# freeform(label, value, domain=...): build the payload of an iTunes freeform ('----') tag: a 'mean' box (domain, with 4 version/flags bytes), a 'name' box (label) and a 'data' box (value). Returns bytes.
def freeform(label, value, domain=b'org.meedyasuite.metadata'):
    # The domain box.
    return (box(b'mean', bytes(4) + domain) +
            # The label box and the value box.
            box(b'name', bytes(4) + label.encode()) + data(value))


# MP4 and MOV hold cover pictures without names, so the names are kept in this tag beside them.
# The tag name under which the cover names are stored.
COVER_DETAILS_LABEL = 'Cover Attachments'
# Leading bytes of JPEG, PNG and BMP files with the iTunes data type code for each (13, 14, 27).
COVER_TYPES = ((b'\xff\xd8', 13), (b'\x89PNG\r\n\x1a\n', 14), (b'BM', 27))


# _cover_type(picture): return the iTunes type code for a picture from its leading bytes. Raises ValueError if it is not JPEG, PNG or BMP.
def _cover_type(picture):
    # Find the first matching signature.
    kind = next((kind for start, kind in COVER_TYPES if picture.startswith(start)), None)
    # No match.
    if kind is None:
        # Refuse unsupported images.
        raise ValueError('MP4 and MOV cover pictures must be JPEG, PNG or BMP.')
    # Return the code.
    return kind


# Apple software reads only the first metadata box in the user data, so the iTunes-style one goes first.
# apple_metadata_first(body): reorder user data children so the iTunes-style 'meta' box (handler type 'mdir') comes before any other 'meta' box. Returns the same list if there is not exactly one or it is already first. Pure function.
def apple_metadata_first(body):
    # Find meta boxes whose version/flags are zero and whose handler type is 'mdir'.
    apple = [(kind, value) for kind, value in body
             if kind == b'meta' and value[:4] == bytes(4)
             and dict(atoms(value[4:])).get(b'hdlr', b'')[8:12] == b'mdir']
    # Only reorder when exactly one such box exists.
    if len(apple) != 1:
        # Otherwise leave as is.
        return body
    # Everything except that box.
    others = [entry for entry in body if entry != apple[0]]
    # Position of the first other meta box.
    first = next((index for index, (kind, _) in enumerate(others) if kind == b'meta'), None)
    # No other meta box means the order is already fine.
    if first is None:
        # Leave as is.
        return body
    # Place the Apple box before the first other meta box.
    return others[:first] + apple + others[first:]


# Add items (box type, content) to the iTunes-style list of a staged MP4, MOV or M4A, beside what it already holds.
# An item of a type that is already there is replaced only when replace is true.
# write_mp4_tags(path, items, replace=False): add (box type, content) items to the iTunes-style tag list ('ilst') of a staged MP4, MOV or M4A. A type already present is replaced only when replace is true; freeform ('----') items are always added.
# Requires a movie index at the end of the file. Raises ValueError for an ambiguous layout. Side effect: rewrites the index in place.
def write_mp4_tags(path, items, replace=False):
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can grow.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('Tags require a staged tail movie index.')
        # Positions of the movie-level user data boxes.
        wrappers = [index for index, (kind, _) in enumerate(movie) if kind == b'udta']
        # More than one is ambiguous.
        if len(wrappers) > 1:
            # Refuse it.
            raise ValueError('Multiple movie metadata containers need manual review.')
        # The children of the user data, or an empty list.
        body = list(atoms(movie[wrappers[0]][1])) if wrappers else []
        # Positions of iTunes-style meta boxes (handler 'mdir').
        apple = [index for index, (kind, value) in enumerate(body)
                 if kind == b'meta' and dict(atoms(value[4:])).get(b'hdlr', b'')[8:12] == b'mdir']
        # More than one is ambiguous.
        if len(apple) > 1:
            # Refuse it.
            raise ValueError('Ambiguous iTunes-style MP4 metadata.')
        # Use the existing meta children, or a new handler and empty list.
        meta = (list(atoms(body[apple[0]][1][4:])) if apple
                else [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', b'')])
        # The tags already held.
        held = list(atoms(dict(meta).get(b'ilst', b'')))
        # Item types that will be replaced when replace is true (freeform items are never matched by type).
        names = {kind for kind, _ in items if kind != b'----'}
        # Keep held tags, dropping those being replaced.
        listed = [(kind, value) for kind, value in held if not (replace and kind in names)]
        # Types that remain.
        have = {kind for kind, _ in listed}
        # Add the new items that are freeform or whose type is not already there.
        listed.extend((kind, value) for kind, value in items if kind == b'----' or kind not in have)
        # Rebuild the meta children with the new list.
        meta = [(kind, value) for kind, value in meta if kind != b'ilst'] + [(b'ilst', encode_boxes(listed))]
        # Meta is a full box: 4 zero version/flags bytes then its children.
        updated = b'meta', bytes(4) + encode_boxes(meta)
        # Did a meta box exist?
        if apple:
            # Replace it.
            body[apple[0]] = updated
        else:
            # Otherwise add one.
            body.append(updated)
        # Rebuild the user data with the Apple meta box first.
        wrapper = b'udta', encode_boxes(apple_metadata_first(body))
        # Did user data exist?
        if wrappers:
            # Replace it.
            movie[wrappers[0]] = wrapper
        else:
            # Otherwise add one.
            movie.append(wrapper)
        # Go to the index start.
        file.seek(offset)
        # Write the new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Remove trailing bytes.
        file.truncate()


# Take the free-form iTunes tags called `names` (any domain, any letter case) out of an MP4 or MOV, in place. Each such
# box is renamed to 'free' (padding) at the same size, so no byte moves and the index may be anywhere. Used by joins
# (D-316). Raises ValueError for an unexpected layout.
def remove_mp4_freeform(path, names):
    wanted = {name.casefold().encode() for name in names}
    with Path(path).open('r+b') as file:
        found = [(0, file.seek(0, 2))]
        # Walk moov > udta > meta > ilst; meta is a full box, so its children start 4 bytes later.
        for kind, skip in ((b'moov', 0), (b'udta', 0), (b'meta', 4), (b'ilst', 0)):
            found = [(offset + header + skip, offset + size) for start, end in found
                     for key, offset, size, header in list(find_boxes(file, start, end)) if key == kind]
        for start, end in found:
            for key, offset, size, header in list(find_boxes(file, start, end)):
                if key != b'----':
                    continue
                file.seek(offset + header)
                if dict(atoms(file.read(size - header))).get(b'name', b'')[4:].lower() in wanted:
                    file.seek(offset + 4)
                    file.write(b'free')


# Write every cover picture into a staged MP4 or MOV, with the name and description each one had.
# write_mp4_covers(path, pictures, details): put all cover pictures into the 'covr' tag, in order (the first is the front cover), and keep each picture's name and description in a freeform tag with a SHA-256 of the picture so they are only trusted while they still match. pictures is a list of bytes; details a list of dicts.
# Requires a tail movie index. Raises ValueError for an ambiguous layout or an unsupported picture type. Side effect: rewrites the index in place.
def write_mp4_covers(path, pictures, details):
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Only a tail index can grow.
        if not at_end:
            # Refuse otherwise.
            raise ValueError('Cover pictures require a staged tail movie index.')
        # Positions of movie-level user data boxes.
        wrappers = [index for index, (kind, _) in enumerate(movie) if kind == b'udta']
        # More than one is ambiguous.
        if len(wrappers) > 1:
            # Refuse it.
            raise ValueError('Multiple movie metadata containers need manual review.')
        # Children of the user data.
        body = list(atoms(movie[wrappers[0]][1])) if wrappers else []
        # Positions of iTunes-style meta boxes.
        apple = [index for index, (kind, value) in enumerate(body)
                 if kind == b'meta' and dict(atoms(value[4:])).get(b'hdlr', b'')[8:12] == b'mdir']
        # More than one is ambiguous.
        if len(apple) > 1:
            # Refuse it.
            raise ValueError('Ambiguous iTunes-style MP4 metadata.')
        # Use the existing meta children, or start a new one.
        meta = (list(atoms(body[apple[0]][1][4:])) if apple
                else [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', b'')])
        # Add a SHA-256 of each picture to its details so a later read can tell they belong together.
        record = [dict(entry, sha256=hashlib.sha256(picture).hexdigest())
                  for picture, entry in zip(pictures, details)]
        # Keep held tags except old covers and old cover details.
        items = [(kind, value) for kind, value in atoms(dict(meta).get(b'ilst', b''))
                 if kind != b'covr' and not (kind == b'----' and dict(atoms(value)).get(b'name', b'')[4:]
                                             == COVER_DETAILS_LABEL.encode())]
        # Add one 'covr' tag holding a data box per picture, with the type code for that image.
        items.append((b'covr', b''.join(data(picture, _cover_type(picture)) for picture in pictures)))
        # Only store details when some picture has a name or description.
        if any(details):
            # Store the details as JSON text in a freeform tag.
            items.append((b'----', freeform(COVER_DETAILS_LABEL, json.dumps(record, ensure_ascii=False))))
        # Rebuild meta children.
        meta = [(kind, value) for kind, value in meta if kind != b'ilst'] + [(b'ilst', encode_boxes(items))]
        # Meta is a full box.
        updated = b'meta', bytes(4) + encode_boxes(meta)
        # Did a meta box exist?
        if apple:
            # Replace it.
            body[apple[0]] = updated
        else:
            # Otherwise add one.
            body.append(updated)
        # Rebuild user data.
        wrapper = b'udta', encode_boxes(apple_metadata_first(body))
        # Did user data exist?
        if wrappers:
            # Replace it.
            movie[wrappers[0]] = wrapper
        else:
            # Otherwise add one.
            movie.append(wrapper)
        # Go to the index start.
        file.seek(offset)
        # Write the new index.
        file.write(box(b'moov', encode_boxes(movie)))
        # Remove trailing bytes.
        file.truncate()


# Every cover picture of an MP4 or MOV file, in order.
# file_pictures(path): read every cover picture from an MP4/MOV file in order. Read-only. Returns a list of bytes.
def file_pictures(path):
    # Open read-only.
    with Path(path).open('rb') as file:
        # inspect_mp4(file)[3] is the iTunes-style meta; mp4_pictures reads its covers.
        return mp4_pictures(inspect_mp4(file)[3])


# A packaged file must hold the chosen front picture and every other picture, each with its kept name.
# verify_cover_pictures(source, output, cover): check that a packaged file kept the right pictures: the chosen front cover first and the source's pictures after, each with its name. Raises ValueError if the pictures or names do not match. Read-only.
def verify_cover_pictures(source, output, cover, dropped_front=False):
    # Read the source's pictures and kept names.
    before, names = file_pictures(source), mp4_cover_details(source)
    # A Replace or Remove of the cover (D-544) took the front picture out first: the others are what must be kept.
    if dropped_front:
        # Without the front picture (the names list may be empty or shorter, so it is cut the same way).
        before, names = before[1:], names[1:]
    # Work out the expected order of the pictures.
    order = list(range(len(before))) if cover is None else front_cover_order(before, cover)
    # Build the expected list (None marks the new cover) and compare it with what the output holds.
    if file_pictures(output) != [cover if place is None else before[place] for place in order]:
        # A mismatch means the write failed.
        raise ValueError('Apple tag or cover readback failed.')
    # Only check names if any exist.
    if any(names):
        # Read the names from the output.
        written = mp4_cover_details(output)
        # Count must match, and each kept picture must have its original details.
        if len(written) != len(order) or any(
                place is not None and entry != names[place] for place, entry in zip(order, written)):
            # Report names that were not kept.
            raise ValueError('The cover picture names could not be kept.')


# Every cover picture in an iTunes-style metadata box, in order. The first is the front cover.
# mp4_pictures(meta): list the picture bytes of every 'covr' data box in meta; each entry starts with 8 bytes (type and locale) that are cut off.
def mp4_pictures(meta):
    # Return the payload after the 8-byte data header of each data box under covr.
    return [entry[8:] for kind, value in atoms(dict(meta).get(b'ilst', b'')) if kind == b'covr'
            for name, entry in atoms(value) if name == b'data']


# The names and descriptions kept for the cover pictures, in picture order. Empty unless they still match.
@plain_damage('movie index of the file')
# mp4_cover_details(path): read the saved cover names and descriptions. Returns [] unless the JSON matches the pictures held (count and SHA-256). Read-only. Raises a plain message on a damaged index through plain_damage.
def mp4_cover_details(path):
    # Open read-only.
    with Path(path).open('rb') as file:
        # inspect_mp4 returns five values; the fourth (meta) is needed here.
        _, _, _, meta, _ = inspect_mp4(file)
    # The pictures and a record placeholder.
    pictures, record = mp4_pictures(meta), []
    # Look at each tag in the list.
    for kind, value in atoms(dict(meta).get(b'ilst', b'')):
        # Freeform tags only.
        if kind == b'----':
            # Parse the freeform children.
            item = dict(atoms(value))
            # Is this the cover details tag?
            if item.get(b'name', b'')[4:] == COVER_DETAILS_LABEL.encode():
                # Decode the JSON stored after the 8-byte data header.
                record = json.loads(item.get(b'data', b'')[8:].decode('utf-8'))
    # Reject a record that is not a list, has a different count, or whose entries do not match the pictures.
    if (not isinstance(record, list) or len(record) != len(pictures)
            or any(not isinstance(entry, dict) or entry.pop('sha256', None) != hashlib.sha256(picture).hexdigest()
                   for entry, picture in zip(record, pictures))):
        # Not trustworthy: return nothing.
        return []
    # Return the details; the SHA-256 values were removed in the check.
    return record


# front_cover_order(pictures, cover): see the docstring; returns the positions to keep.
def front_cover_order(pictures, cover):
    """The earlier pictures, by position, in the order they follow a new front picture.

    None stands for the new picture. A picture already held further back moves to the front instead of
    being held twice. The earlier front picture is never removed.
    """
    # Positions of existing pictures.
    order = list(range(len(pictures)))
    # New cover equals the current front picture.
    if pictures and pictures[0] == cover:
        # Keep the existing order.
        return order
    # New cover equals a later picture.
    if cover in pictures:
        # Where it is.
        found = pictures.index(cover)
        # Move it to the front, then keep the rest in order.
        return [found, *order[:found], *order[found + 1:]]
    # Brand new cover: None marks it, followed by every existing picture.
    return [None, *order]


# with_front_cover(items, cover): given the iTunes-style tag list (box type, content pairs), return a list in which cover (bytes) is the front picture and every earlier picture stays behind it. See the docstring for how the kept names follow. Returns items unchanged if cover is already first. Raises ValueError (from _cover_type) for an unsupported picture type. Pure function: no file is touched.
def with_front_cover(items, cover):
    """An iTunes-style list in which `cover` is the front picture and every earlier picture stays.

    The kept names and descriptions follow their pictures. A new picture takes a file name no other
    picture has, and no title or description.
    """
    # pictures collects the 'data' boxes under 'covr'; record collects the saved cover details.
    pictures, record = [], []
    # Look at every tag in the list.
    for kind, value in items:
        # Cover tag?
        if kind == b'covr':
            # Add each of its data boxes as (type, content) pairs.
            pictures += [(name, entry) for name, entry in atoms(value) if name == b'data']
        # Is this the saved details tag?
        elif _is_cover_record(kind, value):
            # Decode the JSON after the 8-byte data header.
            record = json.loads(dict(atoms(value)).get(b'data', b'')[8:].decode('utf-8'))
    # The raw picture bytes (the 8-byte header cut off).
    contents = [entry[8:] for _, entry in pictures]
    # Already the front picture: nothing to do.
    if contents and contents[0] == cover:
        # Return the list unchanged.
        return items
    # Type code of the new picture; raises ValueError if unsupported.
    code = _cover_type(cover)
    # Keep only dict entries and only if the record is a list; anything else is treated as no details.
    record = [entry for entry in record if isinstance(entry, dict)] if isinstance(record, list) else []
    # Look up details by picture SHA-256.
    known = {entry['sha256']: entry for entry in record if 'sha256' in entry}
    # Details for each existing picture, in order.
    entries = []
    # Walk the existing pictures.
    for position, picture in enumerate(contents):
        # SHA-256 identifies the picture.
        digest = hashlib.sha256(picture).hexdigest()
        # Two copies of one picture may be named differently, so the same place is looked at first.
        # True when the entry at the same position was saved for this exact picture.
        same = position < len(record) and record[position].get('sha256') == digest
        # Use the same-position entry, otherwise one found by SHA-256, otherwise empty; copied so later edits do not change the originals.
        entries.append(dict(record[position] if same else known.get(digest, {})))
    # Positions of old pictures after the new front picture (None marks the new one).
    order = front_cover_order(contents, cover)
    # Details for the new picture, empty unless a name is needed.
    front = {}
    # If the new picture comes first and some picture has a file name, the new one needs its own unique name too.
    if order[0] is None and any(entry.get('filename') for entry in entries):
        # File extension for the picture type.
        ending = {13: '.jpg', 14: '.png', 27: '.bmp'}[code]
        # File names already used, compared without regard to case.
        used = {str(entry.get('filename', '')).casefold() for entry in entries}
        # Start with cover.jpg (or .png/.bmp).
        number, filename = 1, f'cover{ending}'
        # Add a number until the name is unused.
        while filename in used:
            # Next number.
            number += 1
            # Try cover-2 and so on.
            filename = f'cover-{number}{ending}'
        # Details for the new picture: its file name and MIME type.
        front = {'filename': filename, 'mimetype': {13: 'image/jpeg', 14: 'image/png', 27: 'image/bmp'}[code]}
    # Build the data boxes in the new order: a new data box for the cover, or the old box unchanged.
    listed = [data(cover, code) if place is None else box(*pictures[place]) for place in order]
    # Put the details in the same order.
    entries = [front if place is None else entries[place] for place in order]
    # Put the picture bytes in the same order.
    contents = [cover if place is None else contents[place] for place in order]
    # Keep every other tag, dropping the old covers and old details.
    result = [(kind, value) for kind, value in items if kind != b'covr' and not _is_cover_record(kind, value)]
    # Add the rebuilt cover tag.
    result.append((b'covr', b''.join(listed)))
    # Only write details if some entry has more than a SHA-256.
    if any(set(entry) - {'sha256'} for entry in entries):
        # Recompute each SHA-256.
        for picture, entry in zip(contents, entries):
            # Remove it first so the key goes last.
            entry.pop('sha256', None)
            # Set it from the picture.
            entry['sha256'] = hashlib.sha256(picture).hexdigest()
        # Store the details as freeform JSON.
        result.append((b'----', freeform(COVER_DETAILS_LABEL, json.dumps(entries, ensure_ascii=False))))
    # Return the new list.
    return result


# without_front_cover(items): the tag list with the FRONT cover picture (the first one) taken out, for a Replace or Remove of the cover
# (D-544). Every other picture stays, with its kept name and description, in its order; a list with no picture is returned as it is.
# Input: the iTunes-style (type, content) pairs. Output: a new list. Pure function: no file is touched.
def without_front_cover(items):
    # The picture boxes and the saved details, as with_front_cover reads them.
    pictures, record = [], []
    for kind, value in items:
        if kind == b'covr':
            pictures += [(name, entry) for name, entry in atoms(value) if name == b'data']
        elif _is_cover_record(kind, value):
            record = json.loads(dict(atoms(value)).get(b'data', b'')[8:].decode('utf-8'))
    # Nothing to take out.
    if not pictures:
        return items
    # The details by picture, found by position when the stored fingerprint matches, else by fingerprint.
    record = [entry for entry in record if isinstance(entry, dict)] if isinstance(record, list) else []
    known = {entry['sha256']: entry for entry in record if 'sha256' in entry}
    entries = []
    for position, (_, entry) in enumerate(pictures):
        digest = hashlib.sha256(entry[8:]).hexdigest()
        same = position < len(record) and record[position].get('sha256') == digest
        entries.append(dict(record[position] if same else known.get(digest, {})))
    # Every tag but the old covers and details; then the rest of the pictures.
    result = [(kind, value) for kind, value in items if kind != b'covr' and not _is_cover_record(kind, value)]
    kept, kept_entries = pictures[1:], entries[1:]
    if kept:
        result.append((b'covr', b''.join(box(*picture) for picture in kept)))
        if any(set(entry) - {'sha256'} for entry in kept_entries):
            result.append((b'----', freeform(COVER_DETAILS_LABEL, json.dumps(kept_entries, ensure_ascii=False))))
    return result


# _is_cover_record(kind, value): True when a tag is the freeform tag holding the cover names (type '----' with the cover details label).
def _is_cover_record(kind, value):
    # Compare the name box (4 version bytes skipped) with the label.
    return kind == b'----' and dict(atoms(value)).get(b'name', b'')[4:] == COVER_DETAILS_LABEL.encode()


# movie_with_front_cover(movie, cover): rewrite a list of movie children so that, inside each user data ('udta') meta box that already has covers, cover is the front picture. Returns a new list; no file is touched.
def movie_with_front_cover(movie, cover):
    """The movie index as it should read once `cover` has replaced its front picture."""
    # in_meta(meta): rewrite one meta payload; returns it unchanged when it uses keys or has no covers.
    def in_meta(meta):
        # Separate version bytes and children.
        prefix, children = _meta_parts(meta)
        # Children as a dict.
        parts = dict(children)
        # Parse the tag list.
        items = list(atoms(parts.get(b'ilst', b'')))
        # Key-indexed meta, or no covers: do not touch it.
        if b'keys' in parts or not any(kind == b'covr' for kind, _ in items):
            # Leave unchanged.
            return meta
        # Rebuild the tag list with the new front cover.
        listed = encode_boxes(with_front_cover(items, cover))
        # Rebuild the meta box with the new list.
        return prefix + encode_boxes((kind, listed if kind == b'ilst' else value) for kind, value in children)

    # Walk the movie children; for user data, rewrite any meta box inside; leave other children as they are.
    return [(kind, encode_boxes((child, in_meta(payload) if child == b'meta' else payload)
                                for child, payload in atoms(value)) if kind == b'udta' else value)
            for kind, value in movie]


# movie_as_packaged(movie, record, resolution, cover=None, edited_fields=()): the same walk as movie_with_front_cover, but the tag list is built by packaged_items from the catalog record and picture size. Returns a new list; no file is touched.
def movie_as_packaged(movie, record, resolution, cover=None, edited_fields=()):
    """The movie index with its iTunes-style list as a library package should leave it."""
    # in_meta(meta): rewrite one meta payload; unchanged when it uses keys or has no tag list.
    def in_meta(meta):
        # Separate version bytes and children.
        prefix, children = _meta_parts(meta)
        # Children as a dict.
        parts = dict(children)
        # Skip keyed meta or meta without a tag list.
        if b'keys' in parts or b'ilst' not in parts:
            # Leave unchanged.
            return meta
        # Build the package's tag list from the current one.
        listed = encode_boxes(packaged_items(list(atoms(parts[b'ilst'])), record, resolution, cover, edited_fields))
        # Rebuild the meta box with the new list.
        return prefix + encode_boxes((kind, listed if kind == b'ilst' else value) for kind, value in children)

    # Walk the movie children; for user data, rewrite meta boxes inside.
    return [(kind, encode_boxes((child, in_meta(payload) if child == b'meta' else payload)
                                for child, payload in atoms(value)) if kind == b'udta' else value)
            for kind, value in movie]


# The names under which MP4 and MOV keep a whole-file title. The last is Apple's own keyed name.
# Apple's own keyed name for a title in QuickTime metadata.
APPLE_TITLE_KEY = b'com.apple.quicktime.title'


# The text of the first value in a tagged data box, or None when it is not text.
# _tag_text(value): decode the first data box of a tag. Type 1 is UTF-8, type 2 UTF-16 big-endian. Returns None for other types or short data.
def _tag_text(value):
    # The data box payload.
    entry = dict(atoms(value)).get(b'data', b'')
    # Pick the text codec from the 32-bit type code.
    codec = {1: 'utf-8', 2: 'utf-16-be'}.get(int.from_bytes(entry[:4], 'big'))
    # Decode after the 8-byte data header, replacing bad bytes with U+FFFD.
    return entry[8:].decode(codec, 'replace') if codec and len(entry) >= 8 else None


# QuickTime user-data text: any number of (language, text) entries, one after another.
# _user_texts(value): parse QuickTime user data text into a list of (language code, text bytes), or None if the data is not well formed. Each entry is a 16-bit length, a 16-bit language and the text.
def _user_texts(value):
    # Result list and read position.
    entries, cursor = [], 0
    # While a header of 4 bytes still fits.
    while cursor + 4 <= len(value):
        # Read length and language ('>HH' is two big-endian 16-bit integers).
        length, language = struct.unpack_from('>HH', value, cursor)
        # Text running past the end means a broken entry.
        if cursor + 4 + length > len(value):
            # Report "not valid".
            return None
        # Keep the entry.
        entries.append((language, value[cursor + 4:cursor + 4 + length]))
        # Move to the next entry.
        cursor += 4 + length
    # Valid only if the entries used exactly all the bytes.
    return entries if cursor == len(value) else None


# Split a metadata box into its version bytes, which QuickTime leaves out, and its child boxes.
# _meta_parts(meta): (keys layout: https://developer.apple.com/documentation/quicktime-file-format/metadata_item_keys_atom) split a meta payload into its leading version/flags bytes and its child boxes. QuickTime's own form omits the 4 version bytes; the ISO form has them. If bytes 4-8 read 'hdlr' there are none.
def _meta_parts(meta):
    # Where the children start.
    start = 0 if meta[4:8] == b'hdlr' else 4
    # Return the prefix and the parsed children.
    return meta[:start], list(atoms(meta[start:]))


# _key_names(keys): list the key names from a 'keys' box (8 header bytes skipped).
def _key_names(keys):
    # One name per key entry.
    return [name for _, name in atoms(keys[8:])]


# Every title a movie index states for the whole file.
# movie_titles(movie): collect every whole-file title stated in a movie index: iTunes-style, keyed, QuickTime user data and 3GPP title. Returns a list of strings. Read-only.
def movie_titles(movie):
    # Titles are collected here.
    titles = []

    # from_meta(meta): add titles found in a meta box.
    def from_meta(meta):
        # Children as a dict.
        parts = dict(_meta_parts(meta)[1])
        # Key names when the meta is keyed, otherwise None.
        names = _key_names(parts[b'keys']) if b'keys' in parts else None
        # Walk each tag.
        for kind, value in atoms(parts.get(b'ilst', b'')):
            # Not keyed: titles use the old '(c)nam' code.
            if names is None:
                # The title tag.
                if kind == b'\xa9nam':
                    # Add its text.
                    titles.append(_tag_text(value))
            # Keyed: tag codes are 1-based numbers into the key list.
            else:
                # Convert the code to a zero-based position.
                number = int.from_bytes(kind, 'big') - 1
                # Accept 'title' and Apple's own title key.
                if 0 <= number < len(names) and names[number] in (b'title', APPLE_TITLE_KEY):
                    # Add its text.
                    titles.append(_tag_text(value))

    # Walk the movie's own children.
    for kind, value in movie:
        # A top-level meta box.
        if kind == b'meta':
            # Read it.
            from_meta(value)
        # A user data box.
        elif kind == b'udta':
            # Walk its children.
            for child, payload in atoms(value):
                # A nested meta box.
                if child == b'meta':
                    # Read it.
                    from_meta(payload)
                # QuickTime user data title.
                elif child == b'\xa9nam':
                    # Parse the entries (walrus operator assigns and tests in one step).
                    if entries := _user_texts(payload):
                        # Use the first entry's text.
                        titles.append(entries[0][1].decode('utf-8', 'replace'))
                # 3GPP title: 4 version/flags bytes plus 2 language bytes precede the text.
                elif child == b'titl' and len(payload) > 6:
                    # Text up to the first zero byte.
                    titles.append(payload[6:].split(b'\0')[0].decode('utf-8', 'replace'))
    # Drop entries that were not text.
    return [title for title in titles if title is not None]


# retitled_movie(movie, title): see the docstring; returns a new list of movie children with the title replaced. Read-only on the input.
def retitled_movie(movie, title):
    """The movie index with one new whole-file title in place of every earlier one.

    The iTunes-style title and Apple's keyed title take the new text. Other places holding the earlier
    title are removed, because a second one beside them is what players would show. A title in another
    language that differs from it is kept.
    """
    # Every title the movie states now.
    earlier = set(movie_titles(movie))

    # in_meta(meta): rewrite one meta payload.
    def in_meta(meta):
        # Separate version bytes and children.
        prefix, children = _meta_parts(meta)
        # Children as a dict.
        parts = dict(children)
        # No tag list: nothing to change.
        if b'ilst' not in parts:
            # Leave unchanged.
            return meta
        # Parse the tags.
        entries = list(atoms(parts[b'ilst']))
        # Not keyed.
        if b'keys' not in parts:
            # Replace each title tag with the new text.
            entries = [(kind, data(title) if kind == b'\xa9nam' else value) for kind, value in entries]
        else:
            # Keyed: parse the key names.
            names = list(atoms(parts[b'keys'][8:]))
            # Positions of all keys except 'title' (those stay).
            kept = [number for number, (_, name) in enumerate(names) if name != b'title']
            # Map old 1-based codes to new ones after dropping 'title'.
            renumbered = {old + 1: new + 1 for new, old in enumerate(kept)}
            # Rebuilt tags.
            result = []
            # Walk every tag.
            for kind, value in entries:
                # Its numeric code.
                number = int.from_bytes(kind, 'big')
                # Drop tags of a removed key (the plain title).
                if 1 <= number <= len(names) and number not in renumbered:
                    # Skip it.
                    continue
                # The Apple title key keeps its place, with the new text.
                if 1 <= number <= len(names) and names[number - 1][1] == APPLE_TITLE_KEY:
                    # Set the text.
                    value = data(title)
                # Write the tag with the possibly renumbered code.
                result.append((renumbered.get(number, number).to_bytes(4, 'big'), value))
            # Use the rebuilt tags.
            entries = result
            # Rebuild the keys box with the kept keys.
            parts[b'keys'] = (parts[b'keys'][:4] + len(kept).to_bytes(4, 'big')
                              + encode_boxes(names[number] for number in kept))
        # Re-encode the tag list.
        parts[b'ilst'] = encode_boxes(entries)
        # Rebuild the meta box with the new list and keys.
        return prefix + encode_boxes((kind, parts[kind] if kind in (b'ilst', b'keys') else value)
                                     for kind, value in children)

    # New movie children.
    result = []
    # Walk each child.
    for kind, value in movie:
        # Top-level meta.
        if kind == b'meta':
            # Rewrite it.
            value = in_meta(value)
        # User data.
        elif kind == b'udta':
            # Rebuilt user data children.
            children = []
            # Walk its children.
            for child, payload in atoms(value):
                # Nested meta.
                if child == b'meta':
                    # Rewrite it.
                    payload = in_meta(payload)
                # Title entries (walrus operator).
                elif child == b'\xa9nam' and (entries := _user_texts(payload)) is not None:
                    # Keep entries whose text is neither an earlier title nor the new one (other languages).
                    others = [(language, text) for language, text in entries
                              if text.decode('utf-8', 'replace') not in earlier | {title}]
                    # Nothing left: remove the child.
                    if not others:
                        # Skip it.
                        continue
                    # Rebuild the entries.
                    payload = b''.join(struct.pack('>HH', len(text), language) + text for language, text in others)
                # 3GPP title equal to an earlier or new title.
                elif (child == b'titl' and len(payload) > 6
                      and payload[6:].split(b'\0')[0].decode('utf-8', 'replace') in earlier | {title}):
                    # Drop it.
                    continue
                # Keep the child.
                children.append((child, payload))
            # Re-encode user data.
            value = encode_boxes(children)
        # Keep the movie child.
        result.append((kind, value))
    # Return the new list.
    return result


# Write one new title into a staged copy's movie index without moving any media.
# write_mp4_title(path, title): set the whole-file title of a staged MP4/MOV. If nothing changes, do nothing. If the index is at the end it is rewritten there; otherwise the new index is appended and the old one renamed 'free' so no media offset moves. Side effect: writes to the file.
def write_mp4_title(path, title):
    # Open for in-place editing.
    with Path(path).open('r+b') as file:
        # Find the index.
        offset, at_end, movie = mp4_movie_index(file)
        # Compute the new children.
        updated = retitled_movie(movie, title)
        # Nothing changed.
        if updated == movie:
            # Do not touch the file.
            return
        # Build the new index.
        index = box(b'moov', encode_boxes(updated))
        # At the end of the file.
        if at_end:
            # Go to the old index.
            file.seek(offset)
            # Overwrite it.
            file.write(index)
            # Drop trailing bytes.
            file.truncate()
        else:
            # Leave the old index's space in place, so every media offset stays correct.
            # Go to the end of the file.
            file.seek(0, 2)
            # Append the new index.
            file.write(index)
            # Go to the old type field.
            file.seek(offset + 4)
            # Rename it 'free'.
            file.write(b'free')


# Locate the writable iTunes metadata list while preserving unrelated container metadata.
# inspect_mp4(file): find the movie index, the user data box, its children, the iTunes-style meta children and the position of that meta. Returns (moov entry, udta entry or None, udta children, meta children, meta position or None). Raises ValueError for fragmented files, odd headers or ambiguous layouts. Read-only.
def inspect_mp4(file):
    # All top-level boxes.
    top = list(find_boxes(file, 0, file.seek(0, 2)))
    # Fragmented files keep data in 'moof' boxes.
    if any(entry[0] == b'moof' for entry in top):
        # Refuse them.
        raise ValueError('Fragmented MP4 needs a different tagging backend.')
    # Exactly one moov box is unpacked (the trailing comma makes it a one-item unpack).
    movie, = (entry for entry in top if entry[0] == b'moov')
    # Take its start, size and header length.
    _, start, size, header = movie
    # Only the plain 8-byte header is supported.
    if header != 8:
        # Refuse others.
        raise ValueError('Unsupported movie index header.')
    # Find user data boxes among the movie children.
    wrappers = [entry for entry in find_boxes(file, start + header, start + size) if entry[0] == b'udta']
    # More than one is ambiguous.
    if len(wrappers) > 1:
        # Refuse it.
        raise ValueError('Multiple movie metadata containers need manual review.')
    # The user data entry, or None.
    wrapper = wrappers[0] if wrappers else None
    # Default: no children.
    body = []
    # If user data exists.
    if wrapper:
        # Its position and size.
        _, pos, length, head = wrapper
        # Go to its payload.
        file.seek(pos + head)
        # Parse its children.
        body = list(atoms(file.read(length-head)))
    # Position of the iTunes meta, not found yet.
    apple_index = None
    # Default meta: handler 'mdir' with Apple's manufacturer code and an empty tag list.
    meta = [(b'hdlr', bytes(8)+b'mdirappl'+bytes(9)), (b'ilst', b'')]
    # Walk the user data children.
    for index, (key, metadata) in enumerate(body):
        # Meta boxes only.
        if key != b'meta':
            # Skip others.
            continue
        # A meta payload must start with 4 zero bytes.
        if len(metadata) < 4 or metadata[:4] != bytes(4):
            # Refuse otherwise.
            raise ValueError('Unsupported MP4 metadata layout.')
        # Parse its children.
        entries = list(atoms(metadata[4:]))
        # Find the handler.
        handler = next((value for k, value in entries if k == b'hdlr'), b'')
        # Handler type 'mdir' marks the iTunes-style metadata.
        if handler[8:12] == b'mdir':
            # There must be only one such meta with exactly one tag list.
            if apple_index is not None or sum(k == b'ilst' for k, _ in entries) != 1:
                # Refuse duplicates.
                raise ValueError('Ambiguous iTunes-style MP4 metadata.')
            # Remember its position and children.
            apple_index, meta = index, entries
    # Return all five results.
    return movie, wrapper, body, meta, apple_index


# Decode native iTunes tags into their original scalar and binary values.
@plain_damage('movie index of the file')
# read_apple_tags(path): read the iTunes tags into a dict. Text tags (type 1) become strings, integers (type 21) become ints, others stay bytes. Freeform tags are keyed 'domain:name'. Read-only.
def read_apple_tags(path):
    # Open read-only.
    with Path(path).open('rb') as file:
        # Only the meta children are needed.
        _, _, _, meta, _ = inspect_mp4(file)
    # Result dictionary.
    tags = {}
    # Walk the tag list.
    for kind, value in atoms(dict(meta)[b'ilst']):
        # Child boxes of the tag.
        item = dict(atoms(value))
        # The data box.
        raw = item.get(b'data', b'')
        # Too short to hold type and locale.
        if len(raw) < 8:
            # Skip it.
            continue
        # Type code (big-endian 32-bit); unpack_from reads from offset 0.
        dtype, = struct.unpack_from('>I', raw)
        # The value after the 8-byte header.
        value = raw[8:]
        # Freeform tag.
        if kind == b'----':
            # The domain.
            domain = item.get(b'mean', b'')[4:].decode('utf-8', 'replace')
            # The name.
            name = item.get(b'name', b'')[4:].decode('utf-8', 'replace')
            # Combine them as the key.
            kind = domain + ':' + name
        # Text.
        if dtype == 1:
            # Decode UTF-8, replacing bad bytes.
            value = value.decode('utf-8', 'replace')
        # Integer.
        elif dtype == 21:
            # Convert from big-endian bytes.
            value = int.from_bytes(value, 'big')
        # Store the value.
        tags[kind] = value
    # Return the dictionary.
    return tags


# Text shown for each video quality code in the 'hdvd' tag.
VIDEO_QUALITY_TAGS = {0: 'SD', 1: '720p HD', 2: '1080p Full HD', 3: '4K UHD'}
# The detected quality class names and the codes written.
QUALITY_CODES = {'SD': 0, '720-class': 1, '1080-class': 2, '4K': 3}
# Name of the Matroska tag that holds the quality.
MKV_VIDEO_QUALITY_TAG = 'VIDEO_QUALITY'


# Classify the primary moving video from both edges while tolerating ordinary crops.
# dimensions(probe): pick the main video stream from an ffprobe result (the default one, else the first) skipping cover art and thumbnails, and classify it as 4K, 1080-class, 720-class or SD. A crop is tolerated: a full-width or full-height picture counts even when the other edge is cut by up to 40 percent. Returns a dict with width, height, quality and stream_index. Raises ValueError when there is no playable video.
def dimensions(probe):
    # Real video streams with a size.
    videos = [s for s in probe['streams'] if s['codec_type'] == 'video'
              and s.get('width', 0) > 0 and s.get('height', 0) > 0
              and not any(s.get('disposition', {}).get(flag) for flag in ('attached_pic', 'timed_thumbnails', 'still_image'))]
    # No video at all.
    if not videos:
        # Refuse the file.
        raise ValueError('No playable video dimensions available.')
    # Use the default-disposition video, else the first.
    video = next((item for item in videos if item.get('disposition', {}).get('default')), videos[0])
    # Its size.
    width, height = video['width'], video['height']
    # Long and short edge handle portrait video too.
    long_edge, short_edge = max(width, height), min(width, height)
    # A full edge can identify a cropped tier if the other edge still has a plausible picture size.
    # Find the first tier it matches, otherwise SD.
    quality = next((name for target_w, target_h, name in
                    ((3840, 2160, '4K'), (1920, 1080, '1080-class'), (1280, 720, '720-class'))
                    if (long_edge >= target_w and short_edge * 5 >= target_h * 3)
                    or (short_edge >= target_h and long_edge * 5 >= target_w * 3)), 'SD')
    # Return the result.
    return {'width': width, 'height': height, 'quality': quality, 'stream_index': video['index']}


# Resolve the descriptive quality tag from a manual choice or the detected picture size.
# video_quality_code(record, resolution): return the quality code, from a manual choice in the record if present, otherwise from the detected class.
def video_quality_code(record, resolution):
    # Look up the code.
    return record.get('video_quality_tag', QUALITY_CODES[resolution['quality']])


# True when the list already holds the record's release day with more detail, such as the time.
# _fuller_date(items, day): True when the stored release date already has the same day plus a time, so it should not be replaced by a bare date.
def _fuller_date(items, day):
    # The held release date text.
    held = next((_tag_text(value) for kind, value in items if kind == b'\xa9day'), None)
    # Compare the lengths and prefix.
    return bool(day and held and len(day) == 10 and held != day and held.startswith(day + 'T'))


# True when a lookup dropped the file's EIDR (it belonged to another title) and put no other in its place (D-626).
def note_eidr_for(record, stored, says_film):
    """Notes which kind of title the record's EIDR belongs to, as record['eidr_for'] = [number, kind] (D-628). Called as a file
    is read, before anything can change the record's type. kind is 'movie', 'episode', 'other' (another title's) or '' (not
    known). stored: this app's own record held in the file, or nothing; says_film: the file's own tag says it is a film. This
    app writes its guess of "film" into files it saves, so the tag counts only when no stored record is there."""
    number = record.get('ids', {}).get('eidr')
    if not number:
        record.pop('eidr_for', None)
        return
    held = record.get('eidr_for')
    if isinstance(held, list) and len(held) == 2 and held[0] == number:
        return
    kind = 'episode' if record.get('type') == 'episode' else 'movie' if not stored and says_film else ''
    record['eidr_for'] = [number, kind]


def eidr_dropped(record):
    return bool(record.get('eidr_dropped') and not record.get('ids', {}).get('eidr'))


# The catalog numbers written as MeedyaMeta tags: (the record's key, the start of the tag name; "Id" or "FormerIds" follows).
CATALOGUE_ID_TAGS = (('imdb', 'IMDb'), ('tmdb', 'TMDb'), ('eidr', 'EIDR'))


# The iTunes-style list as a library package writes it.
# packaged_items(current, record, resolution, cover=None, edited_fields=()): build the iTunes-style tag list a library package should carry. current is the list of (type, content) tags already in the file; record is the catalog record (a dict); resolution is the result of dimensions(); cover is optional JPEG/PNG bytes; edited_fields names the record fields a person changed by hand, which are then allowed to clear a tag.
# Returns the new list: unchanged tags, then rewritten ones, then freeform additions. Raises ValueError for an unsupported cover. Pure function: no file is touched.
# Why: tags set by the app replace older ones, but unrelated tags from the source file are kept.
def packaged_items(current, record, resolution, cover=None, edited_fields=()):
    # A music record (#391) has its own tag list: songs and albums, not films and episodes.
    if record.get('type') == 'music':
        # The music tag list does the whole job.
        return packaged_music_items(current, record, resolution, cover, edited_fields)
    # The numeric video quality code (0 SD to 3 4K).
    quality = video_quality_code(record, resolution)
    # Tags that are always set: hd video flag ('hdvd'), title ('(c)nam') and media kind ('stik'; 10 is TV show, 9 is movie).
    changes = {b'hdvd': data(bytes([quality]), 21) if quality is not None else None,
               b'\xa9nam': data(record['title']),
               b'stik': data(bytes([10 if record['type'] == 'episode' else 9]), 21)}
    # Simple text fields from the record and the tag each one writes (day, long description, director, show, network, artist, composer, copyright, comment).
    for field, key in [('date', b'\xa9day'), ('plot', b'ldes'), ('director', b'\xa9dir'),
                       ('show', b'tvsh'), ('network', b'tvnn'), ('artist', b'\xa9ART'),
                       ('composer', b'\xa9wrt'), ('copyright', b'cprt'), ('comment', b'\xa9cmt')]:
        # A date given as only a day must not replace a fuller date with a time already in the file, unless a person edited the date.
        if field == 'date' and field not in edited_fields and _fuller_date(current, record.get(field)):
            # The record keeps only the day. The file's own date, with its time, stays.
            # Leave the file's more detailed date (with its time) as it is and go on to the next field.
            continue
        # Write the field if it has a value, or clear it if a person emptied it.
        if record.get(field) or field in edited_fields:
            # None marks "remove this tag".
            changes[key] = data(record[field]) if record.get(field) else None
    # A hand-edited plot also fills the short description ('desc').
    if 'plot' in edited_fields:
        # Set it, or clear it.
        changes[b'desc'] = data(record['plot']) if record.get('plot') else None
    # Genres were edited: clear the old numeric genre tag and set a text genre.
    if 'genres' in edited_fields:
        # Remove the numbered genre ('gnre').
        changes[b'gnre'] = None
        # Write the genres as one comma-separated text.
        changes[b'\xa9gen'] = data(', '.join(record['genres'])) if record.get('genres') else None
    # The Apple catalog ID, if known.
    apple_id = record.get('ids', {}).get('apple')
    # Only act when there is one.
    if apple_id:
        # Convert text to a number.
        number = int(apple_id)
        # Keep the full ID in the embedded library metadata. The native
        # cnID is a four-byte field, so remove a stale cnID when it cannot represent this match.
        # The 'cnID' field is exactly 32 bits, so it is written only when the number fits and removed otherwise.
        changes[b'cnID'] = data(struct.pack('>I', number), 21) if 0 < number <= 0xffffffff else None
    # A new front cover picture was supplied by the caller.
    if cover is not None:
        # Only JPEG and PNG are accepted here.
        if not cover.startswith((b'\xff\xd8', b'\x89PNG\r\n\x1a\n')):
            # Refuse other picture types: only JPEG and PNG are written as the front cover here.
            raise ValueError('Cover must be a JPEG or PNG.')
        # Only the front picture is replaced. The others, and the kept names, stay.
        # Put the new picture first and keep the others.
        current = with_front_cover(current, cover)
    # Episodes carry season and episode numbers.
    if record['type'] == 'episode':
        # Season ('tvsn') and episode ('tves') tags.
        for field, key in [('season', b'tvsn'), ('episode', b'tves')]:
            # Each is a 32-bit big-endian integer.
            changes[key] = data(struct.pack('>I', int(record[field])), 21)
    # The whole record as compact JSON, kept in the file as provenance.
    provenance = json.dumps(record, ensure_ascii=False, separators=(',', ':'))
    # Freeform tags always added: the library record and the video resolution.
    additions = [(b'----', freeform('Library Metadata', provenance)),
                 (b'----', freeform('Video Resolution', json.dumps(resolution)))]
    # Writers from the record.
    writer = record.get('screenwriters', [])
    # If no composer is set (and not edited) but screenwriters are known or edited, write the writers into the composer tag.
    if not record.get('composer') and 'composer' not in edited_fields and (writer or 'screenwriters' in edited_fields):
        # Join the names with ' / ', or clear.
        changes[b'\xa9wrt'] = data(' / '.join(writer)) if writer else None
    # Content advisory values iTunes understands (0, 1, 2, 4).
    if record.get('apple_advisory') in (0, 1, 2, 4):
        # Write the 'rtng' tag.
        changes[b'rtng'] = data(bytes([record['apple_advisory']]), 21)
    # An Apple classification (rating text).
    if record.get('apple_classification'):
        # Add it as an 'iTunEXTC' freeform tag in the Apple domain.
        additions.append((b'----', freeform('iTunEXTC', record['apple_classification'], b'com.apple.iTunes')))
    # A parental age rating dictionary.
    if record.get('parental_age_rating'):
        # Add it as compact JSON in the MeedyaMeta domain.
        additions.append((b'----', freeform('ParentalAgeRating', json.dumps(record['parental_age_rating'],
                          ensure_ascii=False, separators=(',', ':')), b'MeedyaMeta')))
    # Provider IDs stored as freeform tags.
    for provider, key in [(p, k + 'Id') for p, k in CATALOGUE_ID_TAGS]:
        # The ID for this provider.
        value = record.get('ids', {}).get(provider)
        # Only write an identifier tag when the record has a value for this provider.
        if value:
            # Store the ID as a freeform tag so players ignore it but this app can read it back.
            additions.append((b'----', freeform(key, str(value), b'MeedyaMeta')))
    # Use the structured provider or tag identifier as the comparison key.
    # identity(payload): return (mean, name) boxes of a freeform tag; this pair identifies it.
    def identity(payload):
        # Child boxes of the freeform tag: 'mean' (domain), 'name' (label) and 'data' (value).
        parts = dict(atoms(payload))
        # The domain and label boxes together identify the tag, whatever its value is.
        return parts.get(b'mean'), parts.get(b'name')
    # keep collects the existing tags that survive unchanged; tags we rewrite are left out of it.
    keep = []
    # Identities of the freeform tags this function writes.
    managed = {identity(payload) for _, payload in additions}
    # An EIDR the person cleared is an empty value: its tag is removed (D-623). A record that does not mention it leaves it alone.
    if record.get('ids', {}).get('eidr') == '' or eidr_dropped(record):
        managed.add((bytes(4) + b'MeedyaMeta', bytes(4) + b'EIDRId'))
    # Identities of the freeform tags already in the file.
    prior = {identity(payload): payload for key, payload in current if key == b'----'}
    # The identity of Apple's 'iTunMOVI' credits tag (cast, directors and so on).
    movie_info = (bytes(4) + b'com.apple.iTunes', bytes(4) + b'iTunMOVI')
    # Record fields that map to credits.
    credit_fields = {'cast': 'cast', 'screenwriters': 'screenwriters', 'producers': 'producers',
                     'director': 'directors', 'studio': 'studio'}
    # Credit fields a person edited.
    edited_credits = credit_fields.keys() & set(edited_fields)
    # Write credits if none exist yet or something was edited.
    if movie_info not in prior or edited_credits:
        # Read the existing credits property list (8 header bytes skipped) or start empty.
        credits = (plistlib.loads(dict(atoms(prior[movie_info]))[b'data'][8:])
                   if movie_info in prior else {})
        # Walk the credit fields.
        for source, target in credit_fields.items():
            # Leave existing credits alone unless this field was edited.
            if movie_info in prior and source not in edited_credits:
                # This field was not edited and the file already has credits, so keep what the file says and go to the next field.
                continue
            # The record's value for this field (a list of names, a name, or the studio text).
            value = record.get(source)
            # Empty value removes the credit.
            if not value:
                # No value in the record: remove the credit entry so an emptied field really disappears from the file.
                credits.pop(target, None)
            # Studio is stored as one plain text value, not a list of people.
            elif source == 'studio':
                # Store the studio text as it is.
                credits[target] = value
            # Other credit fields are lists of names.
            else:
                # A director is a single name.
                names = [value] if source == 'director' else value
                # Existing people by name so extra details are kept.
                old_credits = {person['name']: person for person in credits.get(target, [])}
                # Rebuild the list, reusing known people.
                credits[target] = [old_credits.get(name, {'name': name}) for name in names]
        # If any credits remain.
        if credits:
            # Make the freeform tag from the property list.
            payload = freeform('iTunMOVI', plistlib.dumps(credits), b'com.apple.iTunes')
            # Add the credits tag as a freeform tag in Apple's own domain so iTunes and the TV app can read it.
            additions.append((b'----', payload))
        # Mark the tag as managed so the old one is dropped.
        if credits or edited_credits:
            # Record the credits identity so any old credits tag in the file is dropped instead of duplicated.
            managed.add(movie_info)
    # Track former provider IDs when an ID changes.
    for provider, key in CATALOGUE_ID_TAGS:
        # The ID in the new record, as it may have changed since the file was last tagged.
        current_id = record.get('ids', {}).get(provider)
        # The domain box content for this app's own tags: 4 zero version bytes then the domain name.
        domain = bytes(4) + b'MeedyaMeta'
        # The tag holding the previous ID.
        existing_id = prior.get((domain, bytes(4) + (key + 'Id').encode()))
        # Nothing to compare when the file had no earlier ID or the record has no new one.
        if not existing_id or not (current_id or provider == 'eidr' and eidr_dropped(record)):
            # Go to the next provider; there is no ID history to keep.
            continue
        # The earlier ID text, read from the existing data box after its 8-byte header.
        previous_id = dict(atoms(existing_id))[b'data'][8:].decode()
        # Name of the former-IDs tag.
        former_name = key + 'FormerIds'
        # The tag that already lists earlier IDs for this provider, or empty bytes when none exists.
        former = prior.get((domain, bytes(4) + former_name.encode()), b'')
        # Earlier IDs as text, one per data box in that tag.
        previous = [value[8:].decode() for kind, value in atoms(former) if kind == b'data']
        # Same ID: nothing to record.
        if previous_id == str(current_id) or provider == 'eidr' and eidr.normalise(previous_id) == current_id:
            # The ID has not changed, so no history entry is needed.
            continue
        # Old IDs without the new one and without duplicates (dict keeps order).
        values = dict.fromkeys(value for value in [*previous, previous_id] if value != str(current_id or ''))
        # Build the tag by hand with one data box per old ID.
        payload = (box(b'mean', domain) + box(b'name', bytes(4) + former_name.encode()) +
                   b''.join(data(value) for value in values))
        # Add the history tag so the earlier IDs are not lost when the ID is replaced.
        additions.append((b'----', payload))
        # Mark the history tag as managed so the old copy of it is dropped.
        managed.add(identity(payload))
    # Walk the current tags.
    for key, payload in current:
        # Tags written by this function replace the old ones.
        if key in changes:
            # A tag this function writes afresh replaces the old one, so do not keep the old copy.
            continue
        # A freeform tag may be managed by identity (domain and name) rather than by its box type.
        if key == b'----':
            # Managed ones are replaced.
            if identity(payload) in managed:
                # The old copy of a managed freeform tag is replaced by the one in additions, so drop it.
                continue
        # An untouched tag is carried over unchanged so tags from other tools survive.
        keep.append((key, payload))
    # Changes that have a value (None means remove).
    written = [(key, payload) for key, payload in changes.items() if payload is not None]
    # Return kept tags, then changes, then freeform additions.
    return keep + written + additions


# Write file-level native tags and the library record into the staged MP4.
# write_mp4(path, record, resolution, cover=None, *, edited_fields=()): write the library tags into a staged MP4/MOV file. path is a Path. It adds or replaces the iTunes-style metadata inside the user data box of the movie index.
# If the movie index is not at the end of the file ("front index"), the file is edited without moving any media data: the udta box is resized using the free padding box, or the whole index is appended to the file end and the old one renamed 'free'. Raises ValueError for a compressed or fragmented index that cannot be relocated, or on a size mismatch. Side effect: writes to the file.
def write_mp4(path, record, resolution, cover=None, *, edited_fields=(), custom=None, drop_front_cover=False):
    # Open for in-place editing.
    with path.open('r+b') as file:
        # Inspect the file: moov info, old user data info, body, iTunes children and meta position.
        (_, start, size, _), old, body, meta, apple_index = inspect_mp4(file)
        # Read the tag list ('ilst') of the iTunes-style meta box as (type, content) pairs.
        current = list(atoms(dict(meta)[b'ilst']))
        # A Replace or Remove of the cover (D-544) first takes the front picture out; a new cover then goes in front of the rest.
        if drop_front_cover:
            # The list without the front picture.
            current = list(without_front_cover(current))
        # Compute the new tag list.
        keep = packaged_items(current, record, resolution, cover, edited_fields)
        # The MeedyaMeta fields the person changed in the Metadata editor (D-317).
        if custom:
            import meedyameta_fields
            keep = meedyameta_fields.apply_mp4(keep, custom)
        # Turn the new tag pairs back into box bytes.
        ilst = encode_boxes(keep)
        # Rebuild meta with new list.
        updated_meta = bytes(4) + encode_boxes((k, ilst if k == b'ilst' else v) for k, v in meta)
        # Replace the meta child (or keep others).
        replaced = [(k, updated_meta if index == apple_index else v)
                    for index, (k, v) in enumerate(body)]
        # The file had no iTunes-style meta box, so a new one must be added to the user data.
        if apple_index is None:
            # Append the freshly built meta box; apple_metadata_first() later puts it before any other meta box.
            replaced.append((b'meta', updated_meta))
        # Build the new user data box.
        updated = box(b'udta', encode_boxes(apple_metadata_first(replaced)))
        # End of the movie index.
        end = start + size
        # Is the movie index not at the end of the file?
        if end != file.seek(0, 2):
            # Go to the start of the movie index payload so its children can be read.
            file.seek(start + 8)
            # Parse the children of the movie index: track boxes, user data, free padding and so on.
            entries = list(atoms(file.read(size - 8)))
            # Size change of the user data box.
            delta = len(updated) - (old[2] if old else 0)
            # The largest 'free' box (size, position).
            reserve = max(((len(v), i) for i, (k, v) in enumerate(entries) if k == b'free'),
                          default=(-1, -1))
            # Growth does not fit, or shrinking leaves a gap too small for a box header (below 8 bytes).
            if (delta > 0 and reserve[0] < delta) or -8 < delta < 0:
                # Preserve absolute media offsets by leaving the old box's space in place.
                # Compressed or fragmented indexes cannot be moved.
                if any(k in {b'cmov', b'mvex'} for k, _ in entries):
                    # Refuse: a compressed or fragmented index cannot safely be written again at the end of the file.
                    raise ValueError('This MP4 movie index cannot be safely relocated.')
                # Entries without the old user data.
                replacement = [(k, v) for k, v in entries if k != b'udta']
                # Add the children of the new user data box (the new udta) to the rebuilt index.
                replacement.extend(atoms(updated))
                # Move to the end of the file, where the new index will be appended.
                file.seek(0, 2)
                # Append the complete new index; media offsets stay valid because nothing before it moved.
                file.write(box(b'moov', encode_boxes(replacement)))
                # Return to the old index and step over its 4-byte size to reach its type field.
                file.seek(start + 4)
                # Rename the old index to 'free' so players skip it; its bytes stay in place.
                file.write(b'free')
                # Finished: the in-place rewrite below is for the case where the new size still fits.
                return
            # New children for in-place edit.
            resized = []
            # Rebuild each child of the index as a complete box so the total size can be checked afterwards.
            for i, (key, value) in enumerate(entries):
                # Replace the user data.
                if key == b'udta':
                    # Put the new user data in the position of the old one.
                    resized.append(updated)
                # The free box that absorbs growth.
                elif i == reserve[1] and delta > 0:
                    # Shrink it by the growth.
                    resized.append(box(key, value[:-delta]))
                # A child that is not the user data and not the padding that must shrink.
                else:
                    # Keep it exactly as it was.
                    resized.append(box(key, value))
            # The file had no user data box before, so the new one is added at the end of the index.
            if not old:
                # Append the new user data box.
                resized.append(updated)
            # The new user data is smaller, which leaves a gap that must be filled to keep the index size.
            if delta < 0:
                # A gap below 8 bytes cannot be a box.
                if -delta < 8:
                    # Refuse: a gap under 8 bytes cannot hold a box header, so no padding box can fill it.
                    raise ValueError('This edit needs a larger padding adjustment.')
                # Fill the gap with a free box.
                resized.append(box(b'free', bytes(-delta - 8)))
            # Join all the rebuilt children into the new index payload.
            index = b''.join(resized)
            # The index must keep its size.
            if len(index) != size - 8:
                # Refuse: a changed size would move everything after the index and break the media offsets.
                raise ValueError('Front movie index size changed.')
            # Go to the start of the index payload.
            file.seek(start + 8)
            # Overwrite the old payload with the new one, which has exactly the same length.
            file.write(index)
            # Finished: the front index was edited in place without moving any media.
            return
        # Index at end and old user data last in it.
        if old and old[1] + old[2] == end:
            # Rewrite at the old position.
            write_at = old[1]
        # The index is at the end of the file, or the old user data is not its last child.
        else:
            # The new user data is appended at the end of the file.
            write_at = end
            # If old user data existed.
            if old:
                # Go to the old user data box's type field (4 bytes after its start).
                file.seek(old[1] + 4)
                # Rename the old box to 'free' so players skip it; this leaves the old bytes in place.
                file.write(b'free')
        # Go to where the new user data box will be written.
        file.seek(write_at)
        # Write the new user data box.
        file.write(updated)
        # Cut off any bytes left after the new box.
        file.truncate()
        # Go back to the start of the movie index box.
        file.seek(start)
        # Update the index size.
        file.write(struct.pack('>I', write_at + len(updated) - start))


# Name of the Matroska tag that holds the full library record as JSON.
MATROSKA_RECORD = 'MEEDYASUITE_LIBRARY_METADATA'
# Maps record fields to Matroska tag names (see https://www.matroska.org/technical/tagging.html).
MATROSKA_FIELDS = {
    'title': 'TITLE', 'date': 'DATE_RELEASED', 'plot': 'SUMMARY', 'director': 'DIRECTOR',
    'studio': 'PRODUCTION_STUDIO', 'genres': 'GENRE', 'cast': 'ACTOR',
    'screenwriters': 'WRITTEN_BY', 'producers': 'PRODUCER', 'certification': 'LAW_RATING',
    'artist': 'ARTIST', 'composer': 'COMPOSER', 'copyright': 'COPYRIGHT', 'comment': 'COMMENT',
}


# Read native Matroska tags and prefer an existing embedded library record when present.
# from_matroska(path, probe, extract=None): build a catalog record from a Matroska file. probe is the ffprobe function; extract is the path of mkvextract (https://mkvtoolnix.download/doc/mkvextract.html) or None. An embedded library record in the tags wins over single fields. Returns a dict. Side effect: runs external tools.
def from_matroska(path, probe, extract=None):
    # All tag names upper case.
    tags = {key.upper(): value for key, value in probe(path)['format'].get('tags', {}).items()}
    # FFprobe prefixes tags with the Matroska target type when one is present.
    # Walk the tags.
    for key, value in list(tags.items()):
        # Split at the first '/'.
        target, _, name = key.partition('/')
        # Movie or episode prefixes.
        if target in {'MOVIE', 'EPISODE'} and name:
            # Also store the plain name.
            tags[name] = value
    # When mkvextract is available.
    if extract:
        # Correct tags FFprobe merged from other scopes.
        _whole_file_values(tags, matroska_tags(path, extract), path)
    # Start a record: movie type, title or file name, empty date and IDs.
    record = {'type': 'movie', 'title': tags.get('TITLE') or path.stem, 'date': '', 'ids': {}}
    # Copy each mapped field.
    for field, name in MATROSKA_FIELDS.items():
        # Title already done.
        if field == 'title':
            # Skip.
            continue
        # Value for the tag.
        value = tags.get(name)
        # Plot falls back to DESCRIPTION.
        if field == 'plot':
            # Use it.
            value = value or tags.get('DESCRIPTION')
        # Only set non-empty values.
        if value:
            # List fields are semicolon-separated.
            record[field] = value.split(';') if field in {'genres', 'cast', 'screenwriters', 'producers'} else value
    # An embedded record.
    if tags.get(MATROSKA_RECORD):
        # Merge it over the fields.
        record.update(json.loads(tags[MATROSKA_RECORD]))
    # Otherwise, read IDs from tags.
    elif extract:
        # Tags by scope level.
        targets = {}
        # Walk each tag.
        for tag in matroska_tags(path, extract).findall('Tag'):
            # Group by target level.
            scoped = targets.setdefault(matroska_tag_level(tag), {})
            # Walk the simple tags.
            for simple in tag.findall('Simple'):
                # Name and text.
                name, value = simple.findtext('Name'), simple.findtext('String')
                # Skip empty.
                if name and value:
                    # Keep the first value per name.
                    scoped.setdefault(name, value)
        # Levels 50 (item), 60 (season) and 70 (series).
        item, season, series = (targets.get(level, {}) for level in ('50', '60', '70'))
        # IMDb ID.
        if item.get('IMDB'):
            # Set it.
            record['ids']['imdb'] = item['IMDB']
        # TMDB IDs look like movie/123.
        if re.fullmatch(r'movie/[0-9]+', item.get('TMDB', '')):
            # Keep the number.
            record['ids']['tmdb'] = item['TMDB'].split('/')[1]
        # Part numbers are digits and a series title exists.
        if re.fullmatch(r'[0-9]+', item.get('PART_NUMBER', '')) and re.fullmatch(
                r'[0-9]+', season.get('PART_NUMBER', '')) and series.get('TITLE'):
            # This is an episode.
            record.update(type='episode', show=series['TITLE'], season=int(season['PART_NUMBER']),
                          episode=int(item['PART_NUMBER']))
            # TVDB episode ID.
            if re.fullmatch(r'episodes/[0-9]+', item.get('TVDB2', '')):
                # Keep the number.
                record['ids']['tvdb'] = item['TVDB2'].split('/')[1]
            # TVDB series ID.
            if re.fullmatch(r'series/[0-9]+', series.get('TVDB2', '')):
                # Keep the number.
                record['ids']['tvdb_series'] = series['TVDB2'].split('/')[1]
    # EIDR: the file's own tag (EIDR, or the MeedyaMeta name another app may have written) wins over the stored record (D-623).
    stated = tags.get('EIDR') or tags.get('MEEDYAMETA:EIDRID')
    if stated:
        record.setdefault('ids', {})['eidr'] = eidr.normalise(stated) or stated
    record.pop('eidr_dropped', None)
    if record.get('ids', {}).get('eidr'):
        record['ids']['eidr'] = eidr.normalise(record['ids']['eidr']) or record['ids']['eidr']
    note_eidr_for(record, tags.get(MATROSKA_RECORD), tags.get('TMDB', '').startswith('movie/'))
    # Return the record.
    return record


# _whole_file_values(tags, document, path): correct the whole-file tags (see the docstring below).
def _whole_file_values(tags, document, path):
    """Take out of FFprobe's tags what it took from tags about one chapter set, chapter or attached file.

    FFprobe reports some of those as the whole file's own, so each such name gets the value the file's own
    tags give it, or none.
    """
    # Names aimed at a sub-item and the file's own values.
    aimed, own = set(), {}
    # Walk each tag.
    for tag in document.findall('Tag'):
        # Its target.
        targets = tag.find('Targets')
        # (name, value) pairs.
        names = [(simple.findtext('Name', '').upper(), simple.findtext('String'))
                 for simple in tag.findall('Simple')]
        # Targets that name a chapter set, chapter or attachment.
        if targets is not None and any(targets.find(kind) is not None
                                       for kind in ('EditionUID', 'ChapterUID', 'AttachmentUID')):
            # Remember these names.
            aimed.update(name for name, _ in names)
        # File-level tag (level 50).
        elif matroska_tag_level(tag) == '50':
            # Walk pairs.
            for name, text in names:
                # Keep non-empty.
                if text:
                    # Keep the first.
                    own.setdefault(name, text)
    # For each aimed name.
    for name in aimed:
        # Use the file's own value, or the segment title for TITLE.
        value = own.get(name) or (stereo_video().mkv_segment_title(path) if name == 'TITLE' else None)
        # Found a value.
        if value:
            # Use it.
            tags[name] = value
        else:
            # Otherwise remove the wrong value.
            tags.pop(name, None)


# Imported when first needed, because that module reads MP4 files with the functions here.
# stereo_video(): import the video_preservation module only when first needed, because that module reads MP4 files with the functions here (this avoids a circular import).
def stereo_video():
    # Import inside the function.
    import video_preservation
    # Return the module.
    return video_preservation


# Identify global Matroska tag scopes without mixing them with track-specific tags.
# matroska_tag_level(tag): return the target level of a tag ('50' for the whole file by default), or None when it targets a specific track, edition, chapter or attachment (a UID).
def matroska_tag_level(tag):
    # The Targets element.
    targets = tag.find('Targets')
    # No target means the default.
    if targets is None:
        # Return level 50.
        return '50'
    # Any UID makes it specific.
    if any(field.tag.endswith('UID') for field in targets):
        # Not global.
        return None
    # Return the declared level.
    return targets.findtext('TargetTypeValue', '50')


# Read Matroska XML tags for native metadata and verification.
# matroska_tags(path, extract): run mkvextract to read the tags as XML. Returns an XML element, empty when there are none. Raises CalledProcessError on a tool failure. Side effect: runs a subprocess.
def matroska_tags(path, extract):
    # Run the tool.
    result = subprocess.run([extract, str(path), 'tags'], check=True, capture_output=True)
    # Parse safely (no external entities); empty output gives an empty Tags element.
    return safe_xml.fromstring(result.stdout) if result.stdout.strip() else ET.Element('Tags')


# A tag entry with no language of its own and nothing inside it, which a saved field may replace.
# _plain_entry(simple): True for a tag with no language of its own and no nested tags.
def _plain_entry(simple):
    # Both language fields are 'und' (undetermined) and it has no children.
    return (simple.findtext('TagLanguage', 'und') == 'und' and simple.findtext('TagLanguageIETF', 'und') == 'und'
            and not simple.findall('Simple'))


# The name of the per-track "Source" tag (#368, D-221). It is a constant in this one place: the owner may later say which
# name the files they already have use (for example a different spelling), and changing this line changes it everywhere
# (reading, writing, checking and the loss notice). Matroska tag names are upper case by convention; reading accepts any
# letter case.
MKV_SOURCE_TAG = 'SOURCE'

# Editor field -> the Matroska track tag that holds it. Plain text, no language, track level only.
MKV_TRACK_TEXT_TAGS = {'track_description': 'DESCRIPTION', 'track_comment': 'COMMENT', 'track_source': MKV_SOURCE_TAG}


# matroska_track_text(tags): read track-level DESCRIPTION, COMMENT and SOURCE tags. Returns a dict keyed by (track UID, name) holding the matching (tag, simple) pairs. Read-only.
def matroska_track_text(tags):
    """Read unqualified track-only descriptive tags, leaving other XML scopes alone."""
    # Result dictionary.
    result = {}
    # Walk tags.
    for tag in tags.findall('Tag'):
        # Their targets.
        targets = tag.find('Targets')
        # Only plain track targets are used.
        if targets is None or any(child.tag not in {'TrackUID', 'TargetTypeValue', 'TargetType'} for child in targets):
            # Skip.
            continue
        # Track UIDs.
        uid = targets.findall('TrackUID')
        # Exactly one numeric UID.
        if len(uid) != 1 or not (uid[0].text or '').isdecimal():
            # Skip.
            continue
        # Walk simple tags.
        for simple in tag.findall('Simple'):
            # Upper-case name.
            name = simple.findtext('Name', '').upper()
            # A plain text tag of the right name, with no language.
            if (name in MKV_TRACK_TEXT_TAGS.values() and simple.find('String') is not None
                    and not simple.findall('Simple')
                    and simple.findtext('TagLanguage', 'und') == 'und'
                    and simple.findtext('TagLanguageIETF', 'und') == 'und'):
                # Add to the result.
                result.setdefault((int(uid[0].text), name), []).append((tag, simple))
    # Return it.
    return result


# The whole-file levels that describe the item itself: the song or part (30) and the film, episode or album (50, also the
# level of a tag that states none). The Metadata editor shows and changes MeedyaMeta fields at these levels only, so the
# season's (60) and the series' (70) own tags are never touched by it.
CUSTOM_TAG_LEVELS = ('30', '50')


# Remove the MeedyaMeta entries a save replaces: whole-file ones named in custom['file_remove'] at the item's own levels,
# and each marked track's own. An entry with its own language or nested tags is left when a plain entry of the same name
# is there, because the plain one is what the editor showed; with no plain one, it is what was shown and so is replaced.
# custom: meedyameta_fields.plan() plus 'uids' {stream index: track UID}. Returns the (level, name) pairs removed.
def _remove_custom_tags(existing, custom):
    uids = {custom['uids'][index]: change for index, change in custom['tracks'].items()}
    # (scope, name) -> [(tag, simple, level)]; the scope is a track UID, or None for the whole file.
    found = {}
    for tag in existing.findall('Tag'):
        level = matroska_tag_level(tag)
        if level is None:
            aimed = [child for child in tag.find('Targets') if child.tag.endswith('UID')]
            if len(aimed) != 1 or aimed[0].tag != 'TrackUID' or int(aimed[0].text or 0) not in uids:
                continue
            scope = int(aimed[0].text)
            names = uids[scope]['remove']
        elif level in CUSTOM_TAG_LEVELS:
            scope, names = None, custom['file_remove']
        else:
            continue
        for simple in tag.findall('Simple'):
            name = simple.findtext('Name', '').casefold()
            if name in names:
                found.setdefault((scope, name), []).append((tag, simple, level))
    replaced = set()
    for entries in found.values():
        plain = [entry for entry in entries if _plain_entry(entry[1])]
        for tag, simple, level in plain or entries:
            if level is not None:
                replaced.add((int(level), simple.findtext('Name', '').upper()))
            tag.remove(simple)
            if not tag.findall('Simple') and tag in list(existing):
                existing.remove(tag)
    return replaced


# Add the new MeedyaMeta values. A whole-file name that was held for the song or part (level 30) and not at level 50
# goes back to level 30 (removed: what _remove_custom_tags took out).
def _add_custom_tags(existing, custom, removed=()):
    song = {name for level, name in removed if level == 30} - {name for level, name in removed if level == 50}
    blocks = [(None, '30', [pair for pair in custom['file_add'] if pair[0].upper() in song]),
              (None, '50', [pair for pair in custom['file_add'] if pair[0].upper() not in song])]
    blocks += [(custom['uids'][index], None, change['add']) for index, change in custom['tracks'].items()]
    for uid, level, values in blocks:
        if not values:
            continue
        tag = ET.SubElement(existing, 'Tag')
        targets = ET.SubElement(tag, 'Targets')
        if uid is None:
            ET.SubElement(targets, 'TargetTypeValue').text = level
        else:
            ET.SubElement(targets, 'TrackUID').text = str(uid)
        for name, text in values:
            simple = ET.SubElement(tag, 'Simple')
            ET.SubElement(simple, 'Name').text = name
            ET.SubElement(simple, 'String').text = text


# Merge native Matroska tags and optional track preferences, then verify readback.
# write_matroska(path, record, workspace, tools, *, track_names=None, track_properties=None, edited_fields=(), resolution=None): write the library record and per-track settings into a Matroska (MKV) file, then read the tags back to confirm.
# path is the MKV file (a Path); record the catalog record (a dict); workspace a Path to a scratch folder where the tag XML file is written; tools is a tuple whose first item is the mkvpropedit program and second the mkvextract program (the third is unused here). track_names maps a track selector to a new title; track_properties maps a selector to a dict of flags and (UID, text) tag values; edited_fields names record fields a person changed by hand; resolution is the dimensions() result.
# Tags are written in three scopes (the Matroska "target type" levels): 50 for the item (MOVIE or EPISODE), 60 for the SEASON and 70 for the series COLLECTION. Tags the app does not manage are kept. Returns (set of (level, name) pairs that were replaced, whether the segment title was changed). Raises RuntimeError if mkvpropedit fails and ValueError if the read-back does not contain every tag written. Side effects: writes metadata.xml in workspace, runs mkvpropedit on the file, runs mkvextract.
# Docs: https://www.matroska.org/technical/tagging.html and https://mkvtoolnix.download/doc/mkvpropedit.html
# cover (bytes, optional, D-376, D-381): the large JPEG or PNG poster to attach as the file's cover picture, named cover.jpg or cover.png
# by the Matroska cover naming rules. A cover picture the file already holds (cover.* or small_cover.*) is deleted in the same mkvpropedit run,
# so the new one swaps in; the names of the old ones are appended to the list cover_replaced (an out-parameter), which the caller reports.
# remove_cover (bool, D-544): delete the cover pictures the file holds and attach none (the Metadata tab's Remove); cover_replaced lists what went.
def write_matroska(path, record, workspace, tools, *, track_names=None, track_properties=None, edited_fields=(), resolution=None, custom=None, cover=None, cover_replaced=None, remove_cover=False):
    # Unpack the tools: edit is mkvpropedit, extract is mkvextract; the third item is not needed here.
    edit, extract, _ = tools
    # Read the tags the file already has (an XML element) so unrelated tags can be preserved.
    existing = matroska_tags(path, extract)
    # Build the (tag name, text) list from the record: one pair per value, so list fields such as cast give several pairs and empty values are skipped.
    fields = [(name, str(value)) for field, name in MATROSKA_FIELDS.items()
              for value in (record[field] if isinstance(record.get(field), list) else [record.get(field)]) if value]
    # Only add a quality tag when the caller supplied the detected picture size.
    if resolution:
        # Work out the quality code (a manual choice in the record wins over the detected one).
        quality = video_quality_code(record, resolution)
        # A code may be missing; then no tag is written.
        if quality is not None:
            # Store the readable quality text, falling back to the number for an unknown code.
            fields.append((MKV_VIDEO_QUALITY_TAG, VIDEO_QUALITY_TAGS.get(quality, str(quality))))
    # Always store the whole record as compact JSON, so a later read returns exactly what was written.
    fields.append((MATROSKA_RECORD, json.dumps(record, ensure_ascii=False, separators=(',', ':'))))
    # Episodes get extra season and series scopes below.
    episode = record['type'] == 'episode'
    # Level 50 holds the item tags. NOTE: this group shares the same list object as fields, so the IMDB, TMDB and part number pairs appended below still go into level 50.
    groups = {'50': ('EPISODE' if episode else 'MOVIE', fields)}
    # Music (#391): the song at level 30 and the album or concert at level 50, laid out as matroska_music_groups says.
    if record['type'] == 'music':
        # Group the music tags by level: '30' is the song, '50' the album or concert.
        groups = matroska_music_groups(record)
        # The tags written on the album or concert level, used below.
        fields = groups['50'][1]
    # The provider IDs from the record, if any.
    ids = record.get('ids', {})
    # A known IMDb ID is written as the IMDB tag.
    if ids.get('imdb'):
        # Add it as plain text.
        fields.append(('IMDB', str(ids['imdb'])))
    # EIDR has no name in the Matroska specification; plain EIDR at item level, like IMDB (D-623).
    if ids.get('eidr'):
        fields.append(('EIDR', str(ids['eidr'])))
    # For a movie, a known TMDB ID is written in the form movie/NUMBER.
    if not episode and ids.get('tmdb'):
        # Add it.
        fields.append(('TMDB', f'movie/{ids["tmdb"]}'))
    # Episodes need season and series information.
    if episode:
        # The episode number goes in PART_NUMBER at item level.
        fields.append(('PART_NUMBER', str(record['episode'])))
        # A TVDB episode ID, if known.
        if ids.get('tvdb'):
            # Written in the form episodes/NUMBER.
            fields.append(('TVDB2', f'episodes/{ids["tvdb"]}'))
        # Level 60 is the season, holding its number.
        groups['60'] = ('SEASON', [('PART_NUMBER', str(record['season']))])
        # Level 70 is the series, holding its title.
        show_fields = [('TITLE', record['show'])]
        # A TVDB series ID, if known.
        if ids.get('tvdb_series'):
            # Written in the form series/NUMBER.
            show_fields.append(('TVDB2', f'series/{ids["tvdb_series"]}'))
        # Store the series group at level 70 (target type COLLECTION).
        groups['70'] = ('COLLECTION', show_fields)

    # A dropped EIDR is kept in MeedyaMeta:EIDRFormerIds, after the ones already there (D-626).
    former_eidr = record.get('eidr_dropped')

    # Set of 'TARGET/NAME' strings for every tag name this call writes; used later to find old copies of them.
    flattened = {f'{target}/{name}' for target, fields in groups.values() for name, _ in fields}
    # A name nobody edited whose values the file already states stays exactly as it is written.
    # Matroska tag names for the fields a person edited by hand. Those are always rewritten even if the value looks the same.
    edited = {MATROSKA_FIELDS[field] for field in edited_fields if field in MATROSKA_FIELDS}
    # A changed MeedyaMeta field may share a name with one of ours (IMDB, TMDB), which is then never "unchanged".
    edited |= {name.upper() for name in (custom or {}).get('file_remove', ())}
    # Visit each scope group (level, (target name, pairs)).
    for value, (target, group) in list(groups.items()):
        # held collects the plain values already in the file at this level, by upper-case name.
        held = {}
        # Walk every existing tag block.
        for tag in existing.findall('Tag'):
            # Only blocks at this scope level.
            if matroska_tag_level(tag) == value:
                # Walk the simple tags inside it.
                for simple in tag.findall('Simple'):
                    # Only plain entries (no language of their own, no nested tags) are considered replaceable.
                    if _plain_entry(simple):
                        # Remember each value under its name.
                        held.setdefault(simple.findtext('Name', '').upper(), []).append(simple.findtext('String', ''))
        # wanted collects the new values by name.
        wanted = {}
        # Walk the new pairs.
        for name, text in group:
            # Group values by name.
            wanted.setdefault(name, []).append(text)
        # A name is unchanged when nobody edited it, the file has it, and the file already holds the same values (or the same text once joined with semicolons).
        unchanged = {name for name, texts in wanted.items() if name not in edited and name in held
                     and (all(text in held[name] for text in texts) or ';'.join(texts) == ';'.join(held[name]))}
        # Drop unchanged names from the group so they are not rewritten.
        groups[value] = target, [(name, text) for name, text in group if name not in unchanged]
        # At item level, keep the set of names that stay exactly as written.
        if value == '50':
            # Remember it for the removal step below.
            kept_names = unchanged
    # replaced records which (level, name) pairs were removed so the caller can report what changed.
    replaced = set()
    # The MeedyaMeta fields the person changed (D-317) are taken out first, while the plain entries that tell what the
    # editor showed are all still there.
    removed = _remove_custom_tags(existing, custom) if custom else set()
    replaced |= removed
    # Walk a copy of the existing tag blocks (a list, because blocks may be removed while looping).
    for tag in list(existing.findall('Tag')):
        # Its scope level.
        value = matroska_tag_level(tag)
        # The group written at this level, if any.
        group = groups.get(value)
        # Other scopes (such as tracks) are not ours.
        if group is None:
            # Leave them alone.
            continue
        # Names being rewritten at this level.
        managed = {name for name, _ in group[1]}
        # Item level has extra rules.
        if value == '50':
            # Also remove old tags with the flattened 'TARGET/NAME' spelling.
            managed.update(flattened)
            # Also remove the names a person edited.
            managed.update(edited)
            # When quality is written, replace the old quality tag.
            if resolution:
                # Add its name.
                managed.add(MKV_VIDEO_QUALITY_TAG)
            # One EIDR name only: ours is EIDR, and a cleared number removes both spellings (D-623).
            if 'eidr' in ids or former_eidr:
                managed.update({'EIDR', 'MEEDYAMETA:EIDRID'})
            # But never remove names that were left unchanged.
            managed -= kept_names
        # Walk the simple tags of this block.
        for simple in tag.findall('Simple'):
            # A plain entry with a managed name is removed.
            if simple.findtext('Name', '').upper() in managed and _plain_entry(simple):
                # Record the replacement.
                replaced.add((int(value), simple.findtext('Name', '').upper()))
                # Remove it from the block.
                tag.remove(simple)
        # An empty block is useless.
        if not tag.findall('Simple'):
            # Remove it.
            existing.remove(tag)
    if former_eidr and not any(simple.findtext('String') == former_eidr and simple.findtext('Name', '').upper() ==
                               'MEEDYAMETA:EIDRFORMERIDS' for simple in existing.iter('Simple')):
        target, fields = groups['50']
        groups['50'] = target, [*fields, ('MeedyaMeta:EIDRFormerIds', former_eidr)]
    # Add the new blocks.
    for value, (target, fields) in groups.items():
        # Skip a group with nothing to write.
        if not fields:
            # Continue.
            continue
        # Create a Tag block.
        tag = ET.SubElement(existing, 'Tag')
        # Its Targets element says which scope it belongs to.
        targets = ET.SubElement(tag, 'Targets')
        # TargetTypeValue is the numeric level (50, 60 or 70).
        ET.SubElement(targets, 'TargetTypeValue').text = value
        # TargetType is the matching name.
        ET.SubElement(targets, 'TargetType').text = target
        # Add each pair.
        for name, text in fields:
            # Create a Simple element.
            simple = ET.SubElement(tag, 'Simple')
            # The tag name.
            ET.SubElement(simple, 'Name').text = name
            # The tag text.
            ET.SubElement(simple, 'String').text = text
    # The new MeedyaMeta values: one block for the file and one for each marked track.
    if custom:
        _add_custom_tags(existing, custom, removed)
    # Existing track-scoped DESCRIPTION, COMMENT and SOURCE tags keyed by (track UID, name).
    track_text = matroska_track_text(existing)
    # Walk the per-track settings.
    for properties in (track_properties or {}).values():
        # Pick the text tags (name -> (track UID, text)).
        for key, (uid, value) in ((key, data) for key, data in properties.items() if key in MKV_TRACK_TEXT_TAGS):
            # The Matroska tag name for this field.
            name = MKV_TRACK_TEXT_TAGS[key]
            # Remove any old tag for this track and name.
            for tag, simple in track_text.get((uid, name), []):
                # Remove the old simple tag.
                tag.remove(simple)
                # If the block is left with only its Targets element, remove it.
                if len(tag) == 1:
                    # Remove it.
                    existing.remove(tag)
            # Add a new tag only for non-empty text.
            if value:
                # Create a Tag block.
                tag = ET.SubElement(existing, 'Tag')
                # Its Targets element.
                targets = ET.SubElement(tag, 'Targets')
                # Scope it to the one track by UID.
                ET.SubElement(targets, 'TrackUID').text = str(uid)
                # Create a Simple element.
                simple = ET.SubElement(tag, 'Simple')
                # Its name.
                ET.SubElement(simple, 'Name').text = name
                # Its text.
                ET.SubElement(simple, 'String').text = value
    # The tag XML goes to a file in the scratch workspace, because mkvpropedit reads tags from a file.
    tags_file = workspace / 'metadata.xml'
    # Write the XML as UTF-8 with an XML declaration.
    ET.ElementTree(existing).write(tags_file, encoding='utf-8', xml_declaration=True)
    # The segment title and a TITLE tag may differ. It changes only when the title itself does.
    # The segment title (file-level title) read from the file.
    segment = stereo_video().mkv_segment_title(path)
    # All file-level TITLE tag values (those that are not aimed at a UID).
    titles = {simple.findtext('String') for tag in matroska_tags(path, extract).findall('Tag')
              if matroska_tag_level(tag) is not None for simple in tag.findall('Simple')
              if simple.findtext('Name', '').upper() == 'TITLE'}
    # Change the segment title only if a person edited the title, the file has none, or the new title matches none of the existing ones.
    title_text = record['title'] or (record.get('album') or '' if record['type'] == 'music' else '')
    # The segment title is changed when: there is a title text (or the record is not music) AND (a person edited the title, the file has no segment title, or the new text is not already one of the existing titles).
    retitle = (bool(title_text) or record['type'] != 'music') and ('title' in edited_fields or segment is None or title_text not in titles | {segment})
    # Build the mkvpropedit command: file, then --tags all:FILE replaces all tags with the written XML.
    command = [edit, str(path), '--tags', f'all:{tags_file}']
    # When the title must change.
    if retitle:
        # Insert '--edit info --set title=...' just after the file name (slice assignment at index 2).
        command[2:2] = ['--edit', 'info', '--set', f'title={title_text}']
    # The cover picture swap (D-381): old cover attachments go and the new large picture is attached, in the same run. A removal
    # (D-544) deletes the same attachments and attaches nothing.
    if cover or remove_cover:
        # Imported here, only when needed (matroska_keep reads the file's own structure).
        import matroska_keep
        # Delete every cover the file already holds, picked by its unique number (=UID) so nothing else can match.
        for _, entry in matroska_keep.mkv.read(path)[matroska_keep.mkv.ATTACHMENTS]:
            # The attachment's file name, in lower case for the comparison.
            held = str(matroska_keep.mkv.get(entry, 'FileName', '')).lower()
            # Cover names by the Matroska rules: cover.* and small_cover.* (the landscape cover_land.* is a different picture and stays).
            if re.fullmatch(r'(?:small_)?cover\.(?:jpe?g|png|webp)', held):
                # Select it by its unique number.
                command.extend(('--delete-attachment', f'={matroska_keep.mkv.get(entry, "FileUID")}'))
                # Tell the caller which old cover goes.
                if cover_replaced is not None:
                    # Its name as stored in the file.
                    cover_replaced.append(matroska_keep.mkv.get(entry, 'FileName'))
    if cover:
        # PNG pictures keep PNG; everything else this function is given is a JPEG.
        png = cover.startswith(b'\x89PNG\r\n\x1a\n')
        # The picture goes to a scratch file for mkvpropedit to read.
        picture = workspace / 'cover-picture'
        # Write the bytes.
        picture.write_bytes(cover)
        # Name and type as the Matroska cover rules say, then the file to attach.
        command.extend(('--attachment-name', 'cover.png' if png else 'cover.jpg',
                        '--attachment-mime-type', 'image/png' if png else 'image/jpeg', '--add-attachment', str(picture)))
    # Each distinct track selector from names and properties (dict.fromkeys removes duplicates and keeps order).
    for selector in dict.fromkeys([*(track_names or {}), *(track_properties or {})]):
        # Select that track for editing.
        command.extend(('--edit', f'track:{selector}'))
        # If a new name was given.
        if selector in (track_names or {}):
            # Set the track name.
            command.extend(('--set', f'name={track_names[selector]}'))
        # Walk the flag settings for this track.
        for key, value in (track_properties or {}).get(selector, {}).items():
            # Text tags were written as tags above, not as properties.
            if key in MKV_TRACK_TEXT_TAGS:
                # Skip them.
                continue
            # Map a setting to the mkvpropedit property name (for example 'comment' becomes flag-commentary).
            property_name = {'language': 'language', 'comment': 'flag-commentary',
                             'descriptions': 'flag-text-descriptions'}.get(key, 'flag-' + key.replace('_', '-'))
            # Set it; language uses its first item and flags are written as 0 or 1.
            command.extend(('--set', f'{property_name}={value[0] if key == "language" else int(value)}'))
    # Run the tool, capturing its output as text. No check=True because the code reports the failure itself.
    result = subprocess.run(command, capture_output=True, text=True)
    # A non-zero exit code means failure.
    if result.returncode:
        # Raise an error carrying the tool's message.
        raise RuntimeError(f'Matroska tagging failed (mkvpropedit {result.returncode}): '
                           f'{result.stderr.strip() or result.stdout.strip()}')
    # Read the tags back from the file.
    verified = matroska_tags(path, extract)
    # What should be there: every (level, name, text) written.
    expected = {(value, name, text) for value, (_, fields) in groups.items() for name, text in fields}
    # What is there.
    actual = {(matroska_tag_level(tag), simple.findtext('Name'), simple.findtext('String'))
              for tag in verified.findall('Tag') for simple in tag.findall('Simple')}
    # Every expected tag must be present (subset test).
    if not expected <= actual:
        # Report a failed write.
        raise ValueError('Matroska tag readback failed.')
    # Read the new cover back too (#560 item 2): mkvpropedit succeeding is not proof, so the file must hold a cover.jpg or cover.png with the very bytes given.
    if cover:
        # The names and the bytes of every attached file in the edited copy, side by side.
        document = matroska_keep.mkv.read(path)
        held_names = [str(matroska_keep.mkv.get(entry, 'FileName', '')) for _, entry in document[matroska_keep.mkv.ATTACHMENTS]]
        # The name the new cover was given.
        wanted = 'cover.png' if cover.startswith(b'\x89PNG\r\n\x1a\n') else 'cover.jpg'
        # Every attached file under that name must be the new picture, and there must be one.
        pictures = [data for name, data in zip(held_names, matroska_keep.mkv.attachment_data(path)) if name.lower() == wanted]
        # Anything else means the swap did not really happen.
        if pictures != [cover]:
            # Plain sentence; the caller leaves the original untouched because the copy is not published.
            raise ValueError('The new cover picture was not found in the saved copy. Nothing was saved.')
    # A removal must leave no cover picture behind (D-544).
    if remove_cover and not cover:
        # The attached file names of the edited copy.
        import matroska_keep
        held = [str(matroska_keep.mkv.get(entry, 'FileName', '')).lower() for _, entry in matroska_keep.mkv.read(path)[matroska_keep.mkv.ATTACHMENTS]]
        # Any cover name left means the removal did not happen.
        if any(re.fullmatch(r'(?:small_)?cover\.(?:jpe?g|png|webp)', name) for name in held):
            # Plain sentence; the copy is not published.
            raise ValueError('The cover picture was still in the saved copy. Nothing was saved.')
    # Return what was replaced and whether the title changed.
    return replaced, retitle


# File suffixes of television recordings (MPEG transport streams).
TELEVISION_SUFFIXES = {'.ts', '.m2ts', '.mts', '.m2t', '.tp', '.trp'}


# Build the editable library record from the source container’s embedded tags.
# from_embedded(path, probe=None, matroska_extract=None): rebuild the editable record from the tags inside a file: Matroska via from_matroska, MP4/MOV via the iTunes tags and the saved library record, and television recordings from stream tags only. probe is the ffprobe function. Returns a dict. Read-only apart from running probe tools.
def from_embedded(path, probe=None, matroska_extract=None):
    # Make sure path is a Path object.
    path = Path(path)
    # Sound-only files are music (#391, D-246): their own reader builds a record of type 'music'.
    if path.suffix.lower() in MUSIC_SUFFIXES:
        # Return it.
        return music_from_file(path, probe, matroska_extract)
    # Matroska files use their own reader.
    if path.suffix.lower() == '.mkv':
        # Return its record.
        return from_matroska(path, probe, matroska_extract)
    # A television recording (transport stream) has no Apple tags: what its stream tags say is all there is (P37).
    # Read Apple tags unless this is a television recording.
    tags = {} if path.suffix.lower() in TELEVISION_SUFFIXES else read_apple_tags(path)
    # The record saved by this app, if any.
    embedded = tags.get('org.meedyasuite.metadata:Library Metadata')
    # Parse it, or use an empty dict.
    existing = json.loads(embedded) if embedded else {}
    # The container's own tags from ffprobe, with lower-case names.
    native = {key.casefold(): value for key, value in probe(path)['format'].get('tags', {}).items()} if probe else {}
    # The title: Apple tag, then ffprobe, then the file name without suffix.
    title = tags.get(b'\xa9nam') or native.get('title') or path.stem
    # Cast list starts empty.
    cast = []
    # The iTunes credits (a property list).
    crew = tags.get('com.apple.iTunes:iTunMOVI')
    # If present.
    if crew:
        # Parse the property list.
        credits = plistlib.loads(crew.encode())
        # Names of the actors.
        cast = [p['name'] for p in credits.get('cast', [])]
        # Director: the tag, else the credits.
        director = tags.get(b'\xa9dir') or ', '.join(p['name'] for p in credits.get('directors', []))
    else:
        # No credits: the director is the tag (or empty).
        credits, director = {}, tags.get(b'\xa9dir', '')
    # The classification text (for example 'mpaa|PG|200|') split at '|'.
    rating = tags.get('com.apple.iTunes:iTunEXTC', '').split('|')
    # Start the record: type from the media kind tag (10 is TV show).
    record = {'type': 'episode' if tags.get(b'stik') == 10 else 'movie',
              # Date limited to the first 10 characters (YYYY-MM-DD).
              'title': title, 'date': (tags.get(b'\xa9day') or native.get('date') or '')[:10],
              # Plot from the long description, then the short one, then ffprobe.
              'plot': tags.get(b'ldes') or tags.get(b'desc') or native.get('description', ''),
              # Director from credits or ffprobe.
              'director': director or native.get('director', ''),
              # Studio and cast.
              'studio': credits.get('studio', ''), 'cast': cast,
              # Genres split at ', '.
              'genres': tags.get(b'\xa9gen', '').split(', ') if tags.get(b'\xa9gen') else [],
              # The certification is the second field of the classification text.
              'certification': rating[1] if len(rating) > 1 else '', 'ids': {}}
    # Extra text fields.
    for field, key in [('artist', b'\xa9ART'), ('composer', b'\xa9wrt'), ('copyright', b'cprt'), ('comment', b'\xa9cmt')]:
        # Walrus operator: set value and test it.
        if value := tags.get(key):
            # Store it.
            record[field] = value
    # The Apple catalog ID if present.
    if tags.get(b'cnID'):
        # Store it as text.
        record['ids']['apple'] = str(tags[b'cnID'])
    # Regional ratings saved under an older tag domain. NOTE: the domain name 'org.codex.metadata' is a historic name; reason not recorded.
    regional = tags.get('org.codex.metadata:Film Ratings by Country')
    # If present.
    if regional:
        # Parse the JSON.
        record['regional_ratings'] = json.loads(regional)
    # Episodes add show details.
    if record['type'] == 'episode':
        # Show name, season, episode and network from the tags.
        record.update(show=tags.get(b'tvsh', ''), season=tags.get(b'tvsn'), episode=tags.get(b'tves'),
                      network=tags.get(b'tvnn', ''))
    # The saved record (if any) overrides the values read from tags.
    record.update(existing)
    # Make sure an 'ids' dict exists.
    record.setdefault('ids', {})
    # Provider IDs saved as freeform tags.
    for provider, key in [(p, k + 'Id') for p, k in CATALOGUE_ID_TAGS]:
        # The tag value.
        current = tags.get('MeedyaMeta:' + key)
        # If present.
        if current:
            # Store it.
            record['ids'][provider] = current
    # A dropped number is an instruction for one save only; a valid EIDR is held in its full upper-case form (D-626).
    record.pop('eidr_dropped', None)
    if record['ids'].get('eidr'):
        record['ids']['eidr'] = eidr.normalise(record['ids']['eidr']) or record['ids']['eidr']
    note_eidr_for(record, existing, tags.get(b'stik') == 9)
    # Producers from credits.
    if credits.get('producers'):
        # Store the names.
        record['producers'] = [person['name'] for person in credits['producers']]
    # Screenwriters from credits.
    screenwriters = [person['name'] for person in credits.get('screenwriters', [])]
    # Older files kept writers in the composer tag; use it for movies when no saved record has a composer.
    if not screenwriters and 'composer' not in existing and tags.get(b'\xa9wrt') and record['type'] == 'movie':
        # Use it.
        screenwriters = [tags[b'\xa9wrt']]
    # If any.
    if screenwriters:
        # Store them.
        record['screenwriters'] = screenwriters
    # The advisory rating if it is one of the known values.
    if tags.get(b'rtng') in (0, 1, 2, 4):
        # Store it.
        record['apple_advisory'] = tags[b'rtng']
    # A full classification has at least three parts.
    if len(rating) >= 3:
        # Store it as written.
        record['apple_classification'] = '|'.join(rating)
    # A parental age rating saved as JSON.
    native_regional = tags.get('MeedyaMeta:ParentalAgeRating')
    # Use it when present.
    if native_regional:
        # Parse it.
        record['parental_age_rating'] = json.loads(native_regional)
    # Otherwise build one from the older regional ratings.
    elif record.get('regional_ratings'):
        # Entries to build.
        entries = []
        # Walk each country.
        for country, info in record['regional_ratings'].items():
            # Each entry has a territory (country), a label and any other fields.
            entries.append({'territory': country, 'label': info['rating'],
                            **{k: v for k, v in info.items() if k != 'rating'}})
        # Store with schema version 1.
        record['parental_age_rating'] = {'schema_version': 1, 'ratings': entries}
    # Return the record.
    return record


# ---------------------------------------------------------------- music records (#391, D-246)

# The sound-only containers that are read as music: record type 'music'. A video file stays a film or an episode
# (a concert or music video is looked up only when it has music tags or the person marks it, D-245).
MUSIC_SUFFIXES = {'.m4a', '.mp3', '.flac', '.mka', '.ogg', '.oga', '.opus'}
# The MusicBrainz IDs a music record keeps in record['ids'], with the Vorbis comment name each is read from (and the
# MeedyaSuite-core / Picard name it travels under in other formats, see MUSIC_ID_NAMES below).
MUSIC_IDS = {'musicbrainz_recording': 'MUSICBRAINZ_TRACKID', 'musicbrainz_release': 'MUSICBRAINZ_ALBUMID',
             'musicbrainz_release_group': 'MUSICBRAINZ_RELEASEGROUPID', 'musicbrainz_artist': 'MUSICBRAINZ_ARTISTID',
             'musicbrainz_album_artist': 'MUSICBRAINZ_ALBUMARTISTID', 'musicbrainz_release_track': 'MUSICBRAINZ_RELEASETRACKID'}
# The names the same IDs have in MP4/M4A freeform tags and in MP3 TXXX frames (Picard's tag mapping, the de-facto
# standard). In MP3 the recording ID is stored in a UFID frame owned by http://musicbrainz.org instead.
MUSIC_ID_NAMES = {'MUSICBRAINZ_TRACKID': 'MusicBrainz Track Id', 'MUSICBRAINZ_ALBUMID': 'MusicBrainz Album Id',
                  'MUSICBRAINZ_RELEASEGROUPID': 'MusicBrainz Release Group Id', 'MUSICBRAINZ_ARTISTID': 'MusicBrainz Artist Id',
                  'MUSICBRAINZ_ALBUMARTISTID': 'MusicBrainz Album Artist Id',
                  'MUSICBRAINZ_RELEASETRACKID': 'MusicBrainz Release Track Id'}
# Other freeform names, the same in MP4 and MP3 (TXXX) and, in upper case, in Vorbis comments.
MUSIC_OTHER_NAMES = ('ISRC', 'LABEL', 'CATALOGNUMBER', 'BARCODE', 'ORIGINALDATE')
# ID3v2 frame -> the Vorbis-style name it is read as.
ID3_MUSIC_FRAMES = {'TIT2': 'TITLE', 'TPE1': 'ARTIST', 'TALB': 'ALBUM', 'TPE2': 'ALBUMARTIST', 'TRCK': 'TRACKNUMBER',
                    'TPOS': 'DISCNUMBER', 'TDRC': 'DATE', 'TYER': 'DATE', 'TDOR': 'ORIGINALDATE', 'TORY': 'ORIGINALDATE',
                    'TCON': 'GENRE', 'TSRC': 'ISRC', 'TPUB': 'LABEL'}
# MP4 / M4A tag -> the Vorbis-style name it is read as.
MP4_MUSIC_ATOMS = {b'\xa9nam': 'TITLE', b'\xa9ART': 'ARTIST', b'\xa9alb': 'ALBUM', b'aART': 'ALBUMARTIST',
                   b'\xa9day': 'DATE', b'\xa9gen': 'GENRE', b'\xa9cmt': 'COMMENT'}
# Matroska tag -> Vorbis-style name, for names that differ. The Matroska layout (which target level holds what) is read
# in music_names_from_matroska; the writer (matroska_music_groups) agrees with this table (#391). Checked on 7 December 2026
# against the Matroska tagging page: TOTAL_PARTS counts the parts of the first LOWER level, so the track total sits at level
# 50 (album) and the track number (PART_NUMBER) at level 30; LABEL is the record label and PUBLISHER the older TPUB form.
MATROSKA_MUSIC_NAMES = {'DATE_RELEASED': 'DATE', 'PUBLISHER': 'LABEL', 'CATALOG_NUMBER': 'CATALOGNUMBER',
                        'TOTAL_PARTS': 'TOTALTRACKS'}


# A music record with every field present and empty, so readers and writers never meet a missing key.
# new_music_record(): returns the dict. Fields: type 'music'; title, artist, album, album_artist; track, track_total,
# disc, disc_total (whole numbers or None); date, original_date (text, up to the day); genres (list of text); isrc,
# label, catalog_number, barcode, comment (text); ids (the MusicBrainz IDs, see MUSIC_IDS).
def new_music_record():
    # The text fields start empty, the numbers unknown.
    return {'type': 'music', 'title': '', 'artist': '', 'album': '', 'album_artist': '', 'track': None,
            'track_total': None, 'disc': None, 'disc_total': None, 'date': '', 'original_date': '', 'genres': [],
            'isrc': '', 'label': '', 'catalog_number': '', 'barcode': '', 'comment': '', 'ids': {}}


# "3/12" or "3" to (3, 12) or (3, None); anything that is not whole numbers gives (None, None).
def _number_pair(text):
    # Two groups of digits with an optional "/total".
    found = re.fullmatch(r'\s*(\d{1,4})\s*(?:/\s*(\d{1,4}))?\s*', text or '')
    # No match: not a number.
    if not found:
        # Not a number: no track or total.
        return None, None
    # The track and the optional total as numbers; 0 means "not given" in tags.
    return int(found.group(1)) or None, int(found.group(2)) or None if found.group(2) else None


# Build a music record from tag names in the Vorbis style: {'TITLE': ['x'], 'ARTIST': ['y'], ...}. Every format's
# reader first turns its own tags into this one shape, so the rules below exist once.
# music_from_names(names): `names` maps an upper-case name to a list of text values (the first non-empty one wins, GENRE
# keeps all). Invalid MusicBrainz IDs and ISRCs are left out, never repaired by guessing. Returns a new music record.
def music_from_names(names):
    # Lazy import: music_catalog is only needed here, and pulls nothing heavy at import time.
    import music_catalog
    # The first non-empty value of a name.
    def first(name):
        # Walk the values; strip spaces and skip empty ones.
        return next((value.strip() for value in names.get(name, []) if isinstance(value, str) and value.strip()), '')
    # Start from the empty record.
    record = new_music_record()
    # The plain text fields.
    record.update(title=first('TITLE'), artist=first('ARTIST'), album=first('ALBUM'), album_artist=first('ALBUMARTIST'),
                  date=first('DATE')[:10], original_date=first('ORIGINALDATE')[:10], label=first('LABEL'),
                  catalog_number=first('CATALOGNUMBER'), barcode=first('BARCODE'), comment=first('COMMENT'))
    # Track and disc numbers, each possibly written "n/total"; separate total tags fill a missing total.
    record['track'], record['track_total'] = _number_pair(first('TRACKNUMBER'))
    # Disc number and total from DISCNUMBER, the same way.
    record['disc'], record['disc_total'] = _number_pair(first('DISCNUMBER'))
    # A total tag (TOTALTRACKS, TRACKTOTAL) counts only when the pair did not give one.
    record['track_total'] = record['track_total'] or _number_pair(first('TOTALTRACKS') or first('TRACKTOTAL'))[0]
    # The disc total falls back to TOTALDISCS or DISCTOTAL in the same way.
    record['disc_total'] = record['disc_total'] or _number_pair(first('TOTALDISCS') or first('DISCTOTAL'))[0]
    # All the genres, each once, in order.
    seen = []
    # Go through the GENRE values in order.
    for value in names.get('GENRE', []):
        # Skip non-text, empty and repeated values.
        if isinstance(value, str) and value.strip() and value.strip() not in seen:
            # Keep the trimmed genre once.
            seen.append(value.strip())
    # The unique genres in order of appearance.
    record['genres'] = seen
    # The ISRC, tidied; a malformed one is dropped.
    record['isrc'] = music_catalog.clean_isrc(first('ISRC'))
    # The IDs: lowercase hyphenated UUIDs only.
    for key, name in MUSIC_IDS.items():
        # An ID that is not well formed is not kept.
        value = first(name).lower()
        # Keep only a well formed MusicBrainz ID.
        if music_catalog.valid_mbid(value):
            # Store it under its record key.
            record['ids'][key] = value
    # Return the record.
    return record


# Text strings of an ID3 text-frame body (encoding byte, then one or more strings separated by the encoding's terminator).
# id3_strings(body): returns a list; a body that cannot be decoded gives [].
def id3_strings(body):
    # Lazy import: chapter_sound imports other modules that import this one.
    import chapter_sound
    # An empty body has no strings.
    if not body:
        # No strings.
        return []
    # The first byte names the text encoding; the rest is the text.
    encoding, rest, found = body[0], body[1:], []
    # Split off one string at a time.
    try:
        # Loop until no bytes remain.
        while rest:
            # Text up to the terminator, and the remainder.
            piece, rest = chapter_sound._split_term(rest, encoding)
            # Decode and keep it (an empty piece between two terminators is skipped).
            text = chapter_sound._decode(piece, encoding)
            # Skip empty text.
            if text:
                # Keep the decoded string.
                found.append(text)
    # An undecodable string means the frame is not trusted.
    except UnicodeDecodeError:
        # The frame is not trusted: return no strings.
        return []
    # Return the strings.
    return found


# The Vorbis-style names of an MP3's ID3v2 tag.
# music_names_from_id3(head): `head` is the tag's bytes (chapter_sound.tag_head). Returns {NAME: [text]}. Reads the text
# frames in ID3_MUSIC_FRAMES, TXXX frames named like the Picard names, and the UFID frame of http://musicbrainz.org (the
# recording ID). Raises ValueError for a tag chapter_sound.read_tag refuses.
def music_names_from_id3(head):
    # Lazy import (see id3_strings).
    import chapter_sound
    # The frames of the tag (id, raw bytes with the 10-byte header).
    version, frames, _ = chapter_sound.read_tag(head)
    # The result.
    names = {}
    # Walk each frame.
    for identifier, raw in frames:
        # The body follows the 10-byte frame header.
        body = raw[10:]
        # A plain text frame.
        if identifier in ID3_MUSIC_FRAMES:
            # TYER (a year) must not hide a fuller TDRC; the setdefault below keeps the first one read.
            values = id3_strings(body)
            # Old genre numbers such as "(17)" carry no name here; strip a leading "(number)" and keep the rest.
            if identifier == 'TCON':
                # re.sub removes a leading (number) from each genre value.
                values = [re.sub(r'^\(\d+\)', '', value).strip() for value in values]
                # Version 2.3 has no list of strings: this app writes several genres joined with ", " (as M4A does), so split them.
                if version == 3:
                    # Split each value on ', ' into separate genres (list comprehension with two for clauses).
                    values = [part.strip() for value in values for part in value.split(', ')]
            # Keep the values under the Vorbis-style name.
            names.setdefault(ID3_MUSIC_FRAMES[identifier], []).extend(v for v in values if v)
        # A user text frame: description, then value.
        elif identifier == 'TXXX' and body:
            # Split the description from the value with the frame's own encoding.
            description, value = chapter_sound._split_term(body[1:], body[0])
            # Decode both; a failure drops this frame only.
            try:
                # label is the decoded description, text the decoded value strings.
                label, text = chapter_sound._decode(description, body[0]), id3_strings(bytes([body[0]]) + value)
            # The description or value is not valid in the frame's text encoding.
            except UnicodeDecodeError:
                # This frame can not be decoded: skip it.
                continue
            # Match the description to a Picard name, ignoring case.
            for vorbis, picard in MUSIC_ID_NAMES.items():
                # The description matches a Picard name (compared ignoring case).
                if label.casefold() == picard.casefold():
                    # Add the value under the Vorbis-style name (setdefault creates the list on first use).
                    names.setdefault(vorbis, []).extend(text)
            # The other freeform names have the same spelling as the Vorbis ones.
            if label.upper() in MUSIC_OTHER_NAMES:
                # Add the value under its own upper-case name.
                names.setdefault(label.upper(), []).extend(text)
        # The recording ID: owner "http://musicbrainz.org", a terminator, then the ID as ASCII.
        elif identifier == 'UFID' and body.startswith(b'http://musicbrainz.org\0'):
            # The part after the first NUL byte is the MusicBrainz recording ID.
            names.setdefault('MUSICBRAINZ_TRACKID', []).append(body.split(b'\0', 1)[1].decode('ascii', 'ignore'))
    # Version 2.3 keeps the day and month apart in TDAT (DDMM): joined to the year when TYER is all the date there is.
    day = next((id3_strings(raw[10:]) for identifier, raw in frames if identifier == 'TDAT'), [])
    # Only when TDAT is four digits and the date held so far is also four digits (a year only).
    if day and re.fullmatch(r'\d{4}', day[0]) and any(re.fullmatch(r'\d{4}', d) for d in names.get('DATE', [])[:1]):
        # Join year, month and day as YYYY-MM-DD (TDAT is DDMM, so the slices are swapped).
        names['DATE'][0] = '%s-%s-%s' % (names['DATE'][0], day[0][2:], day[0][:2])
    # Return the names.
    return names


# The Vorbis-style names of an M4A's iTunes tags (read_apple_tags output).
# music_names_from_apple(tags): returns {NAME: [text]}. Track and disc numbers sit in binary 'trkn' and 'disk' atoms
# (2 reserved bytes, the number and the total as 16-bit big-endian numbers); freeform tags are matched by name.
def music_names_from_apple(tags):
    # The result.
    names = {}
    # The plain text atoms.
    for atom, name in MP4_MUSIC_ATOMS.items():
        # A text value; genres are written comma separated by this app, so split them back.
        value = tags.get(atom)
        # A non-empty text value.
        if isinstance(value, str) and value:
            # GENRE is split back into a list; other values stay a single-item list.
            names[name] = value.split(', ') if name == 'GENRE' else [value]
    # Track and disc numbers, written as "n/total" so the shared reader splits them.
    for atom, name in ((b'trkn', 'TRACKNUMBER'), (b'disk', 'DISCNUMBER')):
        # Binary value: 2 reserved bytes, number, total.
        value = tags.get(atom)
        # Binary values need the 2 reserved bytes and the two numbers (6 bytes).
        if isinstance(value, bytes) and len(value) >= 6:
            # Unpack two big-endian unsigned 16-bit numbers after the first 2 bytes.
            number, total = struct.unpack_from('>HH', value, 2)
            # Show 'number/total', or just the number when the total is 0.
            names[name] = ['%d/%d' % (number, total) if total else str(number)]
    # Freeform tags under Apple's own domain.
    for vorbis, picard in list(MUSIC_ID_NAMES.items()) + [(n, n) for n in MUSIC_OTHER_NAMES]:
        # Look for the name in iTunes' domain.
        value = tags.get('com.apple.iTunes:' + picard)
        # A non-empty text value.
        if isinstance(value, str) and value:
            # Store it under its Vorbis-style name.
            names[vorbis] = [value]
    # Return the names.
    return names


# The Vorbis-style names of a Matroska file's tags, read from the XML mkvextract writes.
# music_names_from_matroska(tags_xml): `tags_xml` is the element matroska_tags returns. Layout (the Matroska tagging
# guide; a single shared table with the writer in a later package): level 30 (TRACK) holds the song (TITLE, ARTIST,
# ISRC, PART_NUMBER and TOTAL_PARTS as the track number and total); level 50 (ALBUM) holds the release (TITLE is the
# album title when a level-30 TITLE exists, otherwise the file's own title). Names written by other tools in the
# Vorbis style (ALBUM, ALBUMARTIST, MUSICBRAINZ_*) are read as they are. Tags aimed at one track UID are ignored.
def music_names_from_matroska(tags_xml):
    # Values by level, then by tag name, in file order.
    levels = {}
    # Walk each Tag element.
    for tag in tags_xml.findall('Tag'):
        # The level, or None for a tag aimed at one track, chapter or attachment.
        level = matroska_tag_level(tag)
        # Skip the tags that name a UID.
        if level is None:
            # Skip this tag.
            continue
        # Collect the simple tags, including nested ones, as (name, text).
        for simple in tag.iter('Simple'):
            # The name in upper case and the text value.
            name, value = (simple.findtext('Name') or '').upper(), simple.findtext('String')
            # Skip empty entries.
            if name and value:
                # Add the value under its level and name.
                levels.setdefault(level, {}).setdefault(name, []).append(value)
    # Level 30 is the song, level 50 the album.
    track, album = levels.get('30', {}), levels.get('50', {})
    # Start with everything the album level says under its Vorbis-style or mapped name.
    names = {}
    # Copy each album-level tag.
    for name, values in album.items():
        # A mapped Matroska name, or the name itself.
        names[MATROSKA_MUSIC_NAMES.get(name, name)] = list(values)
    # When a song level exists the album level's TITLE and ARTIST describe the release, not the song.
    if track.get('TITLE'):
        # The album title and the album artist come from level 50.
        names['ALBUM'] = names.pop('TITLE', names.get('ALBUM', []))
        # The album artist comes from the level 50 ARTIST.
        names['ALBUMARTIST'] = names.pop('ARTIST', names.get('ALBUMARTIST', []))
    # The song's own values win over the album's.
    for name, values in track.items():
        # PART_NUMBER and TOTAL_PARTS at the song level are the track number and total.
        mapped = {'PART_NUMBER': 'TRACKNUMBER', 'TOTAL_PARTS': 'TOTALTRACKS'}.get(name, MATROSKA_MUSIC_NAMES.get(name, name))
        # Store the song-level value under its mapped name.
        names[mapped] = list(values)
    # Return the names.
    return names


# ---------------------------------------------------------------- writing music tags (#391, D-246)

# The record field behind each Vorbis-style name, so a field a person emptied by hand can clear its tag (edited_fields).
MUSIC_FIELD_NAMES = {'title': 'TITLE', 'artist': 'ARTIST', 'album': 'ALBUM', 'album_artist': 'ALBUMARTIST', 'date': 'DATE',
                     'original_date': 'ORIGINALDATE', 'label': 'LABEL', 'catalog_number': 'CATALOGNUMBER',
                     'barcode': 'BARCODE', 'isrc': 'ISRC', 'genres': 'GENRE'}
# Apple's media kind ('stik') for music: 1 is Music (a sound file), 6 is Music Video (D-245: a matched concert is labelled so).
MP4_KIND_MUSIC, MP4_KIND_MUSIC_VIDEO = 1, 6


# The tag values a music record writes, in the Vorbis style every writer starts from: {NAME: [text, ...]}.
# music_names_to_write(record): empty fields are left out (nothing is written for what is not known, and what is not
# certain is never put in the record: edition facts are added to it only for a certain edition, D-246). The track and disc
# numbers come as separate TRACKNUMBER, TOTALTRACKS, DISCNUMBER and TOTALDISCS so each format can join them as it needs.
# Returns a new dict; the record is not changed. Only core MusicBrainz data is ever in a record, so only that is written.
def music_names_to_write(record):
    # The result, filled name by name.
    names = {}
    # Plain text fields (the order is the order tags are written in).
    for field, name in (('title', 'TITLE'), ('artist', 'ARTIST'), ('album', 'ALBUM'), ('album_artist', 'ALBUMARTIST'),
                        ('date', 'DATE'), ('original_date', 'ORIGINALDATE'), ('label', 'LABEL'),
                        ('catalog_number', 'CATALOGNUMBER'), ('barcode', 'BARCODE'), ('isrc', 'ISRC')):
        # A non-empty text value only.
        value = record.get(field)
        # Only a non-empty text value is kept.
        if isinstance(value, str) and value.strip():
            # Store the trimmed text.
            names[name] = [value.strip()]
    # Track and disc numbers and their totals, as text numbers.
    for field, name in (('track', 'TRACKNUMBER'), ('track_total', 'TOTALTRACKS'), ('disc', 'DISCNUMBER'),
                        ('disc_total', 'TOTALDISCS')):
        # A whole number above zero (0 means "not given" in tags).
        value = record.get(field)
        # Whole number above zero (booleans are excluded).
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            # Store the number as text.
            names[name] = [str(value)]
    # Genres, each once (core MusicBrainz genres only; never folksonomy tags).
    genres = [g.strip() for g in record.get('genres') or [] if isinstance(g, str) and g.strip()]
    # Only when there is a genre.
    if genres:
        # dict.fromkeys removes repeated genres and keeps the order.
        names['GENRE'] = list(dict.fromkeys(genres))
    # The MusicBrainz IDs, only when well formed.
    import music_catalog
    # Walk the MusicBrainz ID fields.
    for key, name in MUSIC_IDS.items():
        # The ID stored under this key, if any.
        value = (record.get('ids') or {}).get(key)
        # Only well formed IDs are kept.
        if music_catalog.valid_mbid(value):
            # Store it.
            names[name] = [value]
    # Return the names.
    return names


# The iTunes-style tag list for a music record: M4A, and MP4 or MOV for a concert or music video.
# packaged_music_items(current, record, resolution, cover=None, edited_fields=()): same arguments and result as
# packaged_items. Replaces only the tags it writes; every other tag, and every other picture, stays (D-044). `resolution`
# is None for a sound file; for a video it is the result of dimensions() and the media kind is Music Video (D-245) unless
# the record says another kind in 'media_kind' (the person's choice in the Metadata tab).
def packaged_music_items(current, record, resolution, cover=None, edited_fields=()):
    # The values to write.
    names = music_names_to_write(record)
    # Tags that are rewritten (None means remove): the media kind first.
    kind = record.get('media_kind') if record.get('media_kind') in (MP4_KIND_MUSIC, MP4_KIND_MUSIC_VIDEO, 9) else (
        MP4_KIND_MUSIC_VIDEO if resolution else MP4_KIND_MUSIC)
    # stik is the iTunes media kind atom; type 21 is a signed integer.
    changes = {b'stik': data(bytes([kind]), 21)}
    # A video also carries its quality flag, as films do.
    if resolution:
        # The video quality code.
        quality = video_quality_code(record, resolution)
        # Store the quality flag (hdvd), or None to remove it.
        changes[b'hdvd'] = data(bytes([quality]), 21) if quality is not None else None
    # The plain text atoms, written when there is a value, cleared when a person emptied the field.
    for field, atom in (('title', b'\xa9nam'), ('artist', b'\xa9ART'), ('album', b'\xa9alb'), ('album_artist', b'aART'),
                        ('date', b'\xa9day')):
        # The shared name used for this field.
        name = MUSIC_FIELD_NAMES[field]
        # A value exists.
        if names.get(name):
            # Write the first value.
            changes[atom] = data(names[name][0])
        # No value now, but the field was edited: this means the person cleared it.
        elif field in edited_fields:
            # The field was edited and is now empty: remove the atom.
            changes[atom] = None
    # Genres: the old numbered genre goes, a text genre (comma separated, as the reader splits it) is written.
    if names.get('GENRE'):
        # Remove the old numbered genre atom.
        changes[b'gnre'] = None
        # Write the genres as one text, comma separated.
        changes[b'\xa9gen'] = data(', '.join(names['GENRE']))
    # No genre now, but the genres were edited: this means the person cleared them.
    elif 'genres' in edited_fields:
        # Genres were edited and are now empty: remove the numbered genre.
        changes[b'gnre'] = None
        # Remove the text genre too.
        changes[b'\xa9gen'] = None
    # Track and disc numbers: 'trkn' holds two reserved bytes, the number, the total and two more reserved bytes; 'disk' the same without the last two.
    if record.get('track'):
        # Write the track number: two reserved bytes, number, total, two reserved bytes.
        changes[b'trkn'] = data(struct.pack('>HHHH', 0, record['track'], record.get('track_total') or 0, 0), 0)
    # A disc number exists.
    if record.get('disc'):
        # Write the disc number: two reserved bytes, number, total.
        changes[b'disk'] = data(struct.pack('>HHH', 0, record['disc'], record.get('disc_total') or 0), 0)
    # A new front cover is put first and the other pictures stay.
    if cover is not None:
        # A cover must start with the JPEG or PNG signature bytes.
        if not cover.startswith((b'\xff\xd8', b'\x89PNG\r\n\x1a\n')):
            # Refuse any other picture type.
            raise ValueError('Cover must be a JPEG or PNG.')
        # Put the new cover first and keep the others.
        current = with_front_cover(current, cover)
    # The freeform tags in Apple's own domain, named as Picard names them (MUSIC_ID_NAMES, MUSIC_OTHER_NAMES).
    additions, cleared = [], []
    # Each freeform tag name: Vorbis-style name and its Apple name.
    for vorbis, apple in list(MUSIC_ID_NAMES.items()) + [(n, n) for n in MUSIC_OTHER_NAMES]:
        # The field this name belongs to, if any.
        field = next((f for f, n in MUSIC_FIELD_NAMES.items() if n == vorbis), None)
        # A value exists: write it.
        if names.get(vorbis):
            # Add the freeform tag in the iTunes domain.
            additions.append((b'----', freeform(apple, names[vorbis][0], b'com.apple.iTunes')))
        # The field was edited and is now empty.
        elif field in edited_fields:
            # Clear the old tag (its domain and name bytes).
            cleared.append((bytes(4) + b'com.apple.iTunes', bytes(4) + apple.encode()))
    # Provenance: the whole record as compact JSON, and the video size for a video.
    additions.append((b'----', freeform('Library Metadata', json.dumps(record, ensure_ascii=False, separators=(',', ':')))))
    # A video also records its size.
    if resolution:
        # Add the video resolution as JSON.
        additions.append((b'----', freeform('Video Resolution', json.dumps(resolution))))
    # The identity of a freeform tag: its domain box and its name box.
    def identity(payload):
        # Read the child boxes of the freeform payload by name.
        parts = dict(atoms(payload))
        # The identity is the pair (domain, name).
        return parts.get(b'mean'), parts.get(b'name')
    # Identities this call writes or clears, so the old copies can be dropped.
    managed = {identity(payload) for _, payload in additions} | set(cleared)
    # Keep every tag this function does not write; the freeform ones it writes replace their old copies.
    keep = [(key, payload) for key, payload in current
            if key not in changes and not (key == b'----' and identity(payload) in managed)]
    # Kept tags, then the rewritten ones, then the freeform additions.
    return keep + [(key, payload) for key, payload in changes.items() if payload is not None] + additions


# The Matroska tag groups for a music record: {level: (TargetType, [(name, text)])}. Layout (checked on 7 December 2026
# against the Matroska tagging page and Picard's mapping, and the same one music_names_from_matroska reads):
#   level 30 (TRACK) the song: TITLE, ARTIST, PART_NUMBER (the track number), ISRC, GENRE, the recording, release-track
#     and artist IDs. Written only when the file is a song of an album (a title that is not the album's).
#   level 50 (ALBUM, or CONCERT when record['concert']) the release: TITLE (the album), ARTIST (the album artist),
#     TOTAL_PARTS (the track total, which Matroska defines at the level above the tracks), DATE_RELEASED, LABEL,
#     CATALOG_NUMBER, BARCODE, DISCNUMBER and TOTALDISCS and ORIGINALDATE and the MUSICBRAINZ_* IDs (no Matroska name
#     exists for these, so Picard's Vorbis names are used, as MeedyaSuite does; a tracker issue asks Matroska for them),
#     and MEEDYASUITE_LIBRARY_METADATA, the whole record.
# A file with no separate song (a whole album or concert) has level 50 only, with the song's fields on it.
def matroska_music_groups(record):
    # The values, by Vorbis-style name.
    names = music_names_to_write(record)
    # A level for the song when the record names a song apart from its album.
    title, album = names.get('TITLE', [''])[0], names.get('ALBUM', [''])[0]
    # There is a song level when a title exists, an album or track number exists, and the title differs from the album title.
    song = bool(title) and (bool(album) or 'TRACKNUMBER' in names) and title.casefold() != album.casefold()
    # One text value or each value of a list as pairs.
    def pairs(*items):
        # The pairs found.
        out = []
        # Each pair gives an output name and a source name.
        for name, source in items:
            # Each value stored under the source name.
            for value in names.get(source, []):
                # Add (output name, value).
                out.append((name, value))
        # The list of pairs.
        return out
    # The song's own fields.
    track = pairs(('TITLE', 'TITLE'), ('ARTIST', 'ARTIST'), ('PART_NUMBER', 'TRACKNUMBER'), ('ISRC', 'ISRC'),
                  ('GENRE', 'GENRE'), ('MUSICBRAINZ_TRACKID', 'MUSICBRAINZ_TRACKID'),
                  ('MUSICBRAINZ_RELEASETRACKID', 'MUSICBRAINZ_RELEASETRACKID'),
                  ('MUSICBRAINZ_ARTISTID', 'MUSICBRAINZ_ARTISTID'))
    # The release's fields.
    album_fields = pairs(('TOTAL_PARTS', 'TOTALTRACKS'), ('DISCNUMBER', 'DISCNUMBER'), ('TOTALDISCS', 'TOTALDISCS'),
                         ('DATE_RELEASED', 'DATE'), ('ORIGINALDATE', 'ORIGINALDATE'), ('LABEL', 'LABEL'),
                         ('CATALOG_NUMBER', 'CATALOGNUMBER'), ('BARCODE', 'BARCODE'),
                         ('MUSICBRAINZ_ALBUMID', 'MUSICBRAINZ_ALBUMID'),
                         ('MUSICBRAINZ_RELEASEGROUPID', 'MUSICBRAINZ_RELEASEGROUPID'),
                         ('MUSICBRAINZ_ALBUMARTISTID', 'MUSICBRAINZ_ALBUMARTISTID'))
    # The record as compact JSON, so a later read returns exactly what was written.
    saved = (MATROSKA_RECORD, json.dumps(record, ensure_ascii=False, separators=(',', ':')))
    # The release level's name: ALBUM, or CONCERT for a matched concert.
    target = 'CONCERT' if record.get('concert') else 'ALBUM'
    # With a separate song, two levels.
    if song:
        # The album's title and artist are the release's; the album artist is the release's ARTIST.
        head = ([('TITLE', album)] if album else []) + pairs(('ARTIST', 'ALBUMARTIST'))
        # Level 30 is the track, level 50 the release.
        return {'30': ('TRACK', track), '50': (target, head + album_fields + [saved])}
    # No separate song: everything on one level, the song's fields beside the release's.
    single = [pair for pair in track if pair[0] not in ('PART_NUMBER',)]
    # No song title but an album: the album is the title.
    if not title and album:
        # The album is the title.
        single = [('TITLE', album)] + [pair for pair in single if pair[0] != 'TITLE']
    # No artist given.
    if not names.get('ARTIST'):
        # The album artist stands in for the artist.
        single += pairs(('ARTIST', 'ALBUMARTIST'))
    # A single level 50 with everything.
    return {'50': (target, single + album_fields + [saved])}


# Read the record of a sound-only file: tags from M4A (iTunes atoms), MP3 (ID3v2), FLAC and Ogg (Vorbis comments) and
# MKA (Matroska tags). Returns a music record (new_music_record). A tag this app's readers refuse (a damaged or
# unsupported ID3 tag, a comment block that is too large) gives an empty record rather than an error, so a lookup can
# still go ahead from the file name; the reason is not hidden: the record's 'read_error' holds it.
# music_from_file(path, probe=None, matroska_extract=None): `probe` is the ffprobe function (used as the Matroska
# fallback when mkvextract is not given); `matroska_extract` the path of mkvextract. Read-only apart from running tools.
def music_from_file(path, probe=None, matroska_extract=None):
    # Make sure it is a Path and look at the suffix.
    path = Path(path)
    # The file extension in lower case.
    suffix = path.suffix.lower()
    # The tags of this file, in the Vorbis-style shape.
    names = {}
    # A record saved earlier by this app, if the format keeps one (type must be music).
    saved = {}
    # Any reader problem is kept in the record, not raised.
    problem = ''
    try:
        # MP3: the ID3v2 tag at the start of the file.
        if suffix == '.mp3':
            # Imported here, only when a file of this kind is read.
            import chapter_sound
            # Read the ID3v2 tag bytes at the start.
            head = chapter_sound.tag_head(path)
            # Convert the tag bytes to names, or an empty dict when there is no tag.
            names = music_names_from_id3(head) if head else {}
        # FLAC and Ogg: Vorbis comments, "NAME=value" lines; a name may repeat (GENRE).
        elif suffix in {'.flac', '.ogg', '.oga', '.opus'}:
            # Imported here, only when a file of this kind is read.
            import chapter_files
            # Each line of the Vorbis comments.
            for line in chapter_files.vorbis_comments(path):
                # Split at the first '='; a line with none is skipped.
                name, equals, value = line.partition('=')
                # The line had an '='.
                if equals:
                    # Store the value under the upper-cased name (the same name can repeat).
                    names.setdefault(name.upper(), []).append(value)
        # M4A: the iTunes tag list and the saved record.
        elif suffix == '.m4a':
            # Read the iTunes style tag list.
            tags = read_apple_tags(path)
            # Convert it to names.
            names = music_names_from_apple(tags)
            # The record this app saved, kept only when it is a music record.
            embedded = tags.get('org.meedyasuite.metadata:Library Metadata')
            # Parse the saved JSON record, or {} when there is none.
            saved = json.loads(embedded) if embedded else {}
        # Matroska audio: mkvextract's XML when available, otherwise ffprobe's flat tags.
        elif suffix == '.mka':
            # Only when the extract tool is available.
            if matroska_extract:
                # Read the names through mkvextract's tags.
                names = music_names_from_matroska(matroska_tags(path, matroska_extract))
            # No mkvextract: fall back to ffprobe's tags.
            elif probe:
                # ffprobe merges every level; names are upper-cased and read as they are.
                names = {key.upper(): [value] for key, value in probe(path)['format'].get('tags', {}).items()}
    # Tags this app will not read: report why, keep going with an empty record.
    except (ValueError, OSError, struct.error, ET.ParseError, subprocess.CalledProcessError, KeyError) as error:
        # No names, and the reason as a short text.
        names, problem = {}, str(error) or error.__class__.__name__
    # Turn the names into the record.
    record = music_from_names(names)
    # A saved music record fills only what the tags left empty (the tags are what is in the file now).
    if isinstance(saved, dict) and saved.get('type') == 'music':
        # Each saved field.
        for key, value in saved.items():
            # Keep what the tags gave; take the saved value for an empty field.
            if key in record and not record[key] and value:
                # Use the saved value for the empty field.
                record[key] = value
    # Say why the tags could not be read, when they could not.
    if problem:
        # Store the reason so the screen can show it.
        record['read_error'] = problem
    # Return the record.
    return record


# Words that are never an artist or an album when they stand alone in a file name.
MUSIC_NAME_NOISE = re.compile(r'^(?:\d{1,3}|track\s*\d+|untitled|unknown|audiotrack\s*\d+)$', re.IGNORECASE)


# Guess what a sound file's name says, as a last source after IDs and tags (plan 4.1). Pure function.
# music_from_filename(path, kind='track'): the name without its suffix, underscores read as spaces, split at " - " (a
# spaced dash; a dash inside a word such as "Spider-Man" is never touched). Forms read, with N a track number of one to
# three digits:
#   track:  "N - Title", "N. Title", "N Title", "Artist - Title", "N - Artist - Title", "Artist - N - Title",
#           "Artist - Album - N - Title"
#   album:  "Artist - Album", "Artist - Album (1979)"
# Returns a dict with only the fields the name makes clear (artist, title, album, track, year), or None when the name is
# not clearly one of those forms. Never invents an artist: "Title" alone gives None.
def music_from_filename(path, kind='track'):
    # The name without its suffix, with underscores as spaces and the spaces tidied.
    stem = re.sub(r'\s+', ' ', Path(path).stem.replace('_', ' ')).strip()
    # Split at a spaced dash (hyphen, en dash or em dash).
    parts = [part.strip() for part in re.split(r'\s[-–—]\s', stem) if part.strip()]
    # A track number is one to three digits on their own.
    is_number = lambda text: bool(re.fullmatch(r'\d{1,3}', text))
    # A part that is not a number and not noise can be a name.
    is_name = lambda text: not MUSIC_NAME_NOISE.match(text)
    # Album files: "Artist - Album", with an optional "(year)" at the end of the album.
    if kind == 'album':
        # Exactly two names.
        if len(parts) == 2 and all(is_name(part) for part in parts):
            # A year in brackets at the end of the album part.
            found = re.fullmatch(r'(.+?)\s*[(\[](\d{4})[)\]]', parts[1])
            # With a year: split it off.
            if found and is_name(found.group(1)):
                # Return the three parts: artist, album and year.
                return {'artist': parts[0], 'album': found.group(1), 'year': found.group(2)}
            # Without: the two names as they are.
            return {'artist': parts[0], 'album': parts[1]}
        # Anything else is not an album name.
        return None
    # One part: "N Title", "N. Title" or "N) Title".
    if len(parts) == 1:
        # A number, a separator, then the title.
        found = re.fullmatch(r'(\d{1,3})(?:\s*[.)]\s*|\s+)(.+)', parts[0])
        # A title alone, with no number, is too common to use.
        if found and is_name(found.group(2)):
            # Return the track number and the title.
            return {'track': int(found.group(1)), 'title': found.group(2)}
        # Not matched.
        return None
    # Two parts: "N - Title" or "Artist - Title".
    if len(parts) == 2:
        # A leading number.
        if is_number(parts[0]) and is_name(parts[1]):
            # Return the number and the title.
            return {'track': int(parts[0]), 'title': parts[1]}
        # Two names.
        if is_name(parts[0]) and is_name(parts[1]) and not is_number(parts[1]):
            # Return the artist and the title.
            return {'artist': parts[0], 'title': parts[1]}
        # Not matched.
        return None
    # Three parts: "N - Artist - Title" or "Artist - N - Title".
    if len(parts) == 3:
        # Number first.
        if is_number(parts[0]) and is_name(parts[1]) and is_name(parts[2]):
            # Return number, artist and title.
            return {'track': int(parts[0]), 'artist': parts[1], 'title': parts[2]}
        # Number in the middle.
        if is_name(parts[0]) and is_number(parts[1]) and is_name(parts[2]):
            # Return the number, artist and title (number in the middle).
            return {'track': int(parts[1]), 'artist': parts[0], 'title': parts[2]}
        # Not matched.
        return None
    # Four parts: "Artist - Album - N - Title".
    if len(parts) == 4 and is_name(parts[0]) and is_name(parts[1]) and is_number(parts[2]) and is_name(parts[3]):
        # Return artist, album, number and title.
        return {'artist': parts[0], 'album': parts[1], 'track': int(parts[2]), 'title': parts[3]}
    # Not a form this reads.
    return None


# Recognize an unambiguous season and episode identity from a filename.
# episode_from_filename(path): recognise a name such as 'Show Name S02E05 (Title)' and return a record dict (type, show, title, season, episode), or None when the name is not clearly one episode. Double episodes (S01E01E02) are refused as ambiguous. Pure function.
def episode_from_filename(path):
    # Regular expression with named groups: show, season (1-3 digits), episode (1-4 digits), and an optional title in brackets. re.I ignores case.
    match = re.fullmatch(r'(?P<show>.+?)[ ._]+s(?P<season>\d{1,3})[ ._]*e(?P<episode>\d{1,4})'
                         r'(?![ ._-]*e\d|[ ._-]*s\d+e\d)'
                         r'(?:\s+\((?P<title>.+?)\))?(?:\s+-\s+.*|[ ._]+.*)?', path.stem, re.I)
    # No match: not an episode name.
    if not match:
        # Report that.
        return None
    # The show part of the name.
    show = match['show']
    # A second SxxEyy inside the show part means the name is ambiguous.
    if re.search(r'[ ._]s\d{1,3}[ ._]*e\d{1,4}', show, re.I):
        # Refuse it.
        return None
    # No spaces at all: dots or underscores are separators, so turn them into spaces.
    if not any(char.isspace() for char in show):
        # Replace runs of dots and underscores.
        show = re.sub(r'[._]+', ' ', show).strip()
    # Build the record; without a title use the code S02E05 (two digits each).
    return dict(type='episode', show=show, title=match['title'] or f'S{int(match["season"]):02}E{int(match["episode"]):02}',
                season=int(match['season']), episode=int(match['episode']))


# movie_search_terms(value): split a movie name into a clean search title and a year. Understands 'Title (1999)', 'Title.1999.1080p...' and release tags (resolutions, WEB-DL, Blu-ray, HDTV, remux) which are cut off. Returns (title, year) with year '' when not found. Pure function.
def movie_search_terms(value):
    """Derive a catalog title and optional year from a movie title or stem."""
    # Trim spaces.
    value = value.strip()
    # A year in brackets (1800-2099) after a title.
    match = re.fullmatch(r'(.+?)\s*\(((?:18|19|20)\d{2})\)(?:[ ._-]+.*)?', value)
    # Matched.
    if match:
        # Take title and year.
        value, year = match.groups()
    # Not bracketed.
    else:
        # Cut the name at the first release tag.
        parts = re.split(r'[ ._-]+(?:2160p|1080p|720p|480p|web[ ._-]?(?:dl|rip)|'
                         r'blu[ ._-]?ray|b[dr]rip|hdtv|remux)\b', value, maxsplit=1, flags=re.I)
        # Keep the part before the tag.
        value = parts[0]
        # Separator before a year: spaces, dots or underscores; only dots and underscores if there was no release tag.
        separator = r'[ ._]+' if len(parts) > 1 else r'[._]+'
        # Look for a year at the end.
        match = re.fullmatch(rf'(.+?){separator}((?:18|19|20)\d{{2}})', value)
        # A year must not be more than a year in the future (a film number such as 2049 is not a year).
        if match and int(match[2]) <= date.today().year + 1:
            # Take title and year.
            value, year = match.groups()
        else:
            # No year.
            year = ''
    # No spaces at all: dots/underscores are separators.
    if not any(char.isspace() for char in value):
        # Replace them with spaces.
        value = re.sub(r'[._]+', ' ', value)
    # Return the clean title and the year.
    return value.strip(), year


# A catalog server may not send a request on to another server or to plain HTTP: the request carries the user's
# key or session token, and a redirect would carry it along (P40).
# Redirect handler for catalog requests: it refuses any redirect that leaves the same HTTPS server. Raises urllib.error.HTTPError instead of following.
class StayOnServer(urllib.request.HTTPRedirectHandler):
    # redirect_request(...) is called by urllib for each redirect; returning a request follows it, raising refuses it.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Split the old and new addresses into parts.
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        # Reading a port can raise ValueError for a bad address.
        try:
            # The same port, and no user name or password in the address: https://evil\@host is read differently by
            # different programs (#197).
            # Compare ports (443 is the default for https).
            same_port = (new.port or 443) == (old.port or 443)
        # A bad port counts as different.
        except ValueError:
            # Not the same port.
            same_port = False
        # Refuse unless it is https, the same host, has no user name or password ('@') and the same port.
        if new.scheme != 'https' or new.hostname != old.hostname or '@' in new.netloc or not same_port:
            # Raise an HTTP error with a plain message.
            raise urllib.error.HTTPError(req.full_url, code, 'The catalog server redirected to another address, '
                                         'which is refused so that no key goes with it.', headers, fp)
        # Otherwise follow the redirect in the normal way.
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# The opener used for every catalog request, with the redirect rule above.
CATALOG_OPENER = urllib.request.build_opener(StayOnServer)


# Fetch provider JSON and surface unsuccessful requests to the caller.
# catalog_json(root, route, params=None, payload=None, token=None): fetch JSON from a catalog service. root is the https base address, route the path, params optional query values, payload optional JSON body (a POST), token an optional bearer token. Returns the parsed JSON. Raises ValueError for non-HTTPS roots and urllib errors for failed requests (15 second time-out). Side effect: network access.
def catalog_json(root, route, params=None, payload=None, token=None):
    # Only HTTPS is allowed so keys never travel in clear text.
    if not root.startswith('https://'):
        # Refuse others.
        raise ValueError('Catalog requests use HTTPS only.')
    # Build the address with an encoded query string.
    url = root + route + ('?' + urllib.parse.urlencode(params) if params else '')
    # Ask for JSON.
    headers = {'Accept': 'application/json'}
    # A token is sent as a Bearer authorisation header.
    if token:
        # Set it.
        headers['Authorization'] = 'Bearer ' + token
    # A body is JSON.
    if payload is not None:
        # Say so.
        headers['Content-Type'] = 'application/json'
    # The HTTPS check is just above, so the two S310/B310 suppressions below are safe.
    # Build the request; with a body, urllib sends a POST.
    request = urllib.request.Request(  # noqa: S310  # nosec B310
        url, json.dumps(payload).encode() if payload is not None else None, headers)
    # Open it with the safe opener and read the JSON; the with-statement closes the connection.
    with CATALOG_OPENER.open(request, timeout=15) as response:  # noqa: S310  # nosec B310
        # Parse the JSON straight from the response.
        return json.load(response)


# Search the Apple storefront using the movie name and chosen locale.
# search_apple(phrase, episode=False, by_title=False): look up movies or TV episodes in the Apple (iTunes) catalog. A web address is read as a page; a number is a catalog ID lookup; any other text is a search. Returns a list of matching entries that have a name and ID. Side effect: network access.
def search_apple(phrase, episode=False, by_title=False):
    # Base address of the iTunes search service.
    root = 'https://itunes.apple.com'
    # A web address (unless a title search is forced) is read directly as an Apple TV page.
    if not by_title and phrase.startswith('https://'):
        # Return that one entry.
        return [apple_tv_page(phrase, episode)]
    # An all-digit phrase is an ID lookup.
    if not by_title and phrase.isascii() and phrase.isdecimal():
        # Ask the lookup service.
        values = catalog_json(root, '/lookup', {'id': phrase, 'country': 'us'})['results']
        # Keep only the entry with that ID.
        values = [entry for entry in values if str(entry.get('trackId')) == phrase]
    else:
        # Otherwise build a search request: term, storefront, limit and kind.
        params = {'term': phrase, 'country': 'us', 'limit': 20,
                  'media': 'tvShow' if episode else 'movie',
                  'entity': 'tvEpisode' if episode else 'movie'}
        # Episode searches also set the search attribute.
        if episode:
            # Search by episode term.
            params['attribute'] = 'tvEpisodeTerm'
        # Run the search.
        values = catalog_json(root, '/search', params)['results']
    # Keep entries of the expected kind that have a name and ID.
    return [entry for entry in values if entry.get('kind') == ('tv-episode' if episode else 'feature-movie')
            and entry.get('trackName') and entry.get('trackId')]


# Extract season and episode numbers from available Apple metadata.
# apple_episode_numbers(entry): read (season, episode) from an Apple entry, using explicit numbers or the 'Season N' text of the collection name plus the track number. Returns None when unknown. Pure function.
def apple_episode_numbers(entry):
    # Explicit integer fields win.
    if type(entry.get('season')) is int and type(entry.get('episode')) is int:
        # Return them.
        return entry['season'], entry['episode']
    # Try 'Season N' or 'Series N' at the end of the collection name.
    season = re.search(r'(?:Season|Series)\s+(\d+)\s*$', entry.get('collectionName') or '', re.I)
    # The track number is the episode.
    number = entry.get('trackNumber')
    # Both must be known.
    if season and type(number) is int:
        # Return them as integers.
        return int(season[1]), number
    # Unknown.
    return None


# Find Apple candidates that can be confirmed against the requested episode.
# search_apple_episode(show, season, episode): find Apple (iTunes) catalog entries for one numbered episode of a show. show may be an Apple page address or catalog ID (verified against the requested numbers), or a show name, which is matched against the show's season collection by normalised name and season number. Returns a list of entry dicts with season, episode and showName added. Raises ValueError when a given address or ID does not match the numbers, or the name hints a different episode. Side effect: network access.
def search_apple_episode(show, season, episode):
    # An address or an all-digit ID names one specific Apple entry.
    if show.startswith('https://') or (show.isascii() and show.isdecimal()):
        # Entries that pass the check.
        matched = []
        # Look the entry up (as an episode search).
        for entry in search_apple(show, episode=True):
            # Read its season and episode numbers.
            numbers = apple_episode_numbers(entry)
            # Accept only the requested episode.
            if numbers == (season, episode):
                # Find the show name inside text like 'Show Name, Season 2' (separators: space, comma, colon, en dash or hyphen).
                collection = re.fullmatch(r'(.+?)[ ,:–-]+(?:Season|Series)\s+\d+',
                                          entry.get('collectionName') or '', re.I)
                # Keep the entry plus the verified numbers and a show name taken from the entry or its collection name.
                matched.append(dict(entry, season=season, episode=episode,
                                    showName=entry.get('showName') or (collection[1] if collection else None)))
        # Nothing verified: the user must be told.
        if not matched:
            # Refuse an unverified entry.
            raise ValueError(f'The Apple entry could not be verified as S{season:02}E{episode:02}.')
        # Return the verified entries.
        return matched
    # A name like 'Show S02E05' may carry its own numbers; parse it as if it were a file name.
    hint = episode_from_filename(Path(show + '.mkv'))
    # If it does.
    if hint:
        # Numbers must agree with what was requested.
        if (hint['season'], hint['episode']) != (season, episode):
            # Refuse a conflicting request.
            raise ValueError(f'The Apple entry must match S{season:02}E{episode:02}.')
        # Use the clean show name.
        show = hint['show']
    # Base address of the iTunes search service.
    root = 'https://itunes.apple.com'
    # Use the structured provider or tag identifier as the comparison key.
    # identity(value): normalise a title for comparison: lower-case (casefold), '&' as 'and', all punctuation and spaces removed.
    def identity(value):
        # Do that with a regular expression.
        return re.sub(r'[\W_]+', '', value.casefold().replace('&', 'and'))
    # Search for the show's seasons (up to 50 results).
    seasons = catalog_json(root, '/search', {
        'term': show, 'country': 'us', 'media': 'tvShow', 'entity': 'tvSeason', 'limit': 50,
    }).get('results', [])
    # Matches by episode ID.
    found = {}
    # Walk each season result.
    for item in seasons:
        # Split 'Show, Season N' into name and number.
        match = re.fullmatch(r'(.+?)[ ,:–-]+(?:Season|Series)\s+(\d+)', item.get('collectionName', ''), re.I)
        # Skip results with another name or another season.
        if not match or identity(match[1]) != identity(show) or int(match[2]) != season:
            # Continue with the next result.
            continue
        # The ID of this season's collection.
        collection = item.get('collectionId')
        # Without one there is nothing to look up.
        if not collection:
            # Continue.
            continue
        # Fetch up to 200 episodes of that collection.
        episodes = catalog_json(root, '/lookup', {
            'id': collection, 'country': 'us', 'entity': 'tvEpisode', 'limit': 200,
        }).get('results', [])
        # Walk the episodes.
        for entry in episodes:
            # Accept a real episode of this collection with the right numbers, a name and an ID.
            if (entry.get('kind') == 'tv-episode' and entry.get('collectionId') == collection
                    and apple_episode_numbers(entry) == (season, episode)
                    and entry.get('trackName') and entry.get('trackId')):
                # Remember it by track ID (this removes duplicates) with the season artwork.
                found[entry['trackId']] = dict(entry, season=season, episode=episode,
                                               showName=match[1], seasonArtwork=item.get('artworkUrl100'))
    # When the season search found nothing.
    if not found:
        # Some storefront results omit the season collection from season search.
        # A direct episode query still needs exact series and episode evidence.
        # Search episodes directly.
        for entry in search_apple(show, episode=True):
            # Show name from the collection text.
            collection = re.fullmatch(r'(.+?)[ ,:–-]+(?:Season|Series)\s+\d+',
                                      entry.get('collectionName') or '', re.I)
            # Prefer the entry's own show name.
            name = entry.get('showName') or (collection[1] if collection else '')
            # The name and numbers must both match.
            if identity(name) == identity(show) and apple_episode_numbers(entry) == (season, episode):
                # Keep it.
                found[entry['trackId']] = dict(entry, season=season, episode=episode, showName=name)
    # Return the entries found.
    return list(found.values())


# Collect machine-readable metadata from Apple catalog pages.
# ApplePageMetadata: HTML parser (html.parser.HTMLParser, https://docs.python.org/3/library/html.html) that collects <meta> tag values from an Apple TV page into a dict, for example og:title and apple:content_id. Keeps the first value for each name. No network or file access.
class ApplePageMetadata(HTMLParser):
    # Initialize parser state before receiving events from the input document.
    # Create the parser and an empty result dictionary.
    def __init__(self):
        # Run the base class set-up.
        super().__init__()
        # Collected meta values by property or name.
        self.values = {}

    # Capture the start of a supported element and retain its attributes for subsequent text.
    # Called by the parser for every opening tag.
    def handle_starttag(self, tag, attributes):
        # Only meta tags matter.
        if tag == 'meta':
            # Attributes arrive as (name, value) pairs; make a dict.
            attributes = dict(attributes)
            # Open Graph tags use 'property', others use 'name'.
            key = attributes.get('property') or attributes.get('name')
            # Needs both a key and content.
            if key and attributes.get('content'):
                # Keep only the first value for a key.
                self.values.setdefault(key, attributes['content'])


# Read the catalog identity and episode fields from an Apple TV page.
# apple_tv_page(url, episode): read a public Apple TV movie or episode page and return an entry dict (trackName, appleTVId, trackViewUrl, releaseDate, artworkUrl100 and for episodes showName, collectionName, season, episode; for movies perhaps artistName). Raises ValueError for an address that is not a public Apple TV page, a redirect elsewhere, or a page that is not the requested item. Side effect: network access (15 seconds, at most 4 MB read).
def apple_tv_page(url, episode):
    # Split the address into parts.
    page = urllib.parse.urlsplit(url)
    # The expected type in the path.
    kind = 'episode' if episode else 'movie'
    # Must be https, on tv.apple.com, with a path like /us/movie/name/umc.cmc.ID.
    if page.scheme != 'https' or page.netloc != 'tv.apple.com' or not re.fullmatch(
            rf'/[a-z]{{2}}/{kind}/[^/]+/umc\.cmc\.[a-z0-9]+/?', page.path):
        # Refuse anything else.
        raise ValueError(f'Enter a public Apple TV {kind} URL.')
    # Drop the query and fragment so only the page itself is requested.
    canonical = page._replace(query='', fragment='').geturl()
    # Create the parser.
    parser = ApplePageMetadata()
    # noqa: S310 and nosec B310 below: the address was checked to be https://tv.apple.com/... just above.
    # Open the page; the with-statement closes it.
    with urllib.request.urlopen(canonical, timeout=15) as response:  # noqa: S310  # nosec B310
        # A redirect must stay on tv.apple.com.
        if urllib.parse.urlsplit(response.geturl()).netloc != 'tv.apple.com':
            # Refuse a redirect elsewhere.
            raise ValueError('The Apple TV page redirected outside the catalog.')
        # Read at most 4 million bytes, decode as UTF-8 (bad bytes replaced) and feed the parser.
        parser.feed(response.read(4_000_000).decode('utf-8', 'replace'))
    # Collected meta values.
    values = parser.values
    # The content ID is the last part of the path.
    content_id = page.path.rstrip('/').rsplit('/', 1)[-1]
    # Open Graph type, lower case.
    og_type = values.get('og:type', '').lower()
    # The page must name the same ID and the right type (episode or video.movie).
    if values.get('apple:content_id') != content_id or og_type != ('episode' if episode else 'video.movie'):
        # Refuse a page that is not the requested item.
        raise ValueError(f'Apple TV did not return the requested {kind}.')
    # Remove the ' - Apple TV' suffix from the title.
    title = re.sub(r'\s+-\s+Apple\s+TV\s*$', '', values['og:title'])
    # Start the entry.
    entry = {'trackName': title, 'appleTVId': content_id, 'trackViewUrl': canonical,
             'releaseDate': values.get('og:video:release_date', ''),
             'artworkUrl100': values.get('og:image')}
    # Episodes need more information.
    if episode:
        # Title looks like 'Name - Show (Season N, Episode M)'.
        label = re.fullmatch(r'(.+) - (.+) \((?:Season|Series) (\d+), Episode (\d+)\)', title)
        # No match.
        if not label:
            # Refuse.
            raise ValueError('The Apple TV page does not specify show, season and episode.')
        # Split into parts.
        title, show, season, number = label.groups()
        # Set names and numbers.
        entry.update(trackName=title, showName=show, collectionName=f'{show} S{int(season):02}E{int(number):02}',
                     season=int(season), episode=int(number))
    # A movie may name its director.
    elif values.get('og:video:director'):
        # Store it.
        entry['artistName'] = values['og:video:director']
    # Return the entry.
    return entry


# Match movie candidates using IMDb’s local title dataset.
# imdb_movies(dataset, phrase): search the IMDb 'title.basics' dataset (a tab-separated file, optionally gzip compressed) for movies. phrase may be a title, 'Title (year)' or an IMDb ID. Returns up to 20 tuples (not-exact flag, title, year, ID) sorted exact matches first. Raises ValueError for a dataset with the wrong columns. Side effect: reads the dataset file.
def imdb_movies(dataset, phrase):
    # Title without a trailing (year).
    title = re.sub(r'\s*\((?:19|20)\d{2}\)\s*$', '', phrase)
    # The year, if given.
    year = re.search(r'\(((?:19|20)\d{2})\)\s*$', phrase)
    # Words of the title in lower case.
    words = re.findall(r'\w+', title.casefold())
    # No words means nothing to find.
    if not words:
        # Return no matches.
        return []
    # Use gzip.open for .gz files, otherwise open.
    open_dataset = gzip.open if Path(dataset).suffix == '.gz' else open
    # Matches found so far.
    matches = []
    # Open as text (rt) in UTF-8; newline='' stops line-end changes.
    with open_dataset(dataset, 'rt', encoding='utf-8', newline='') as source:
        # Read rows as dictionaries; tabs separate columns and quotes are not special in IMDb files.
        fields = csv.DictReader(source, delimiter='\t', quoting=csv.QUOTE_NONE)
        # The columns needed must exist.
        if not {'tconst', 'titleType', 'primaryTitle', 'originalTitle', 'startYear'} <= set(fields.fieldnames or []):
            # Refuse another file.
            raise ValueError('Choose the IMDb title.basics.tsv or title.basics.tsv.gz dataset.')
        # Walk the rows.
        for row in fields:
            # Only movies, and the year if one was given.
            if row['titleType'] != 'movie' or (year and row['startYear'] != year[1]):
                # Skip other rows.
                continue
            # Words of the primary and original titles.
            names = [re.findall(r'\w+', row[key].casefold()) for key in ('primaryTitle', 'originalTitle')]
            # Exact when the phrase is the ID or the words match a title exactly.
            exact = phrase.casefold() == row['tconst'] or words in names
            # Otherwise accept a title containing all the words.
            if exact or any(set(words) <= set(name) for name in names):
                # Keep it; exact matches sort first because False sorts before True.
                matches.append((not exact, row['primaryTitle'], row['startYear'], row['tconst']))
                # Keep the list sorted.
                matches.sort()
                # Keep only the best 20.
                del matches[20:]
    # Return them.
    return matches


# Stream rows from compressed IMDb TSV data rather than loading the full database.
# imdb_rows(dataset, columns): generator that streams the rows of an IMDb dataset file one at a time so the whole file is never loaded. Raises ValueError if a needed column is missing. Side effect: reads the file.
def imdb_rows(dataset, columns):
    # gzip.open for .gz files, otherwise open.
    opener = gzip.open if Path(dataset).suffix == '.gz' else open
    # Open as UTF-8 text.
    with opener(dataset, 'rt', encoding='utf-8', newline='') as source:
        # Tab-separated rows without quote handling.
        rows = csv.DictReader(source, delimiter='\t', quoting=csv.QUOTE_NONE)
        # All needed columns must exist.
        if not set(columns) <= set(rows.fieldnames or ()):
            # Refuse an unsuitable dataset.
            raise ValueError('The IMDb dataset has missing columns.')
        # Hand on each row (yield from).
        yield from rows


# Join local episode and title records for a selected IMDb series.
# imdb_episodes(basics, episodes, show, season, number): find an episode of a series in the IMDb datasets. basics is title.basics, episodes is title.episode. Returns a list of dicts (id, name, series_id, show, series_year, year). Side effect: reads both files, basics twice.
def imdb_episodes(basics, episodes, show, season, number):
    # Normalize title spelling consistently for this search.
    # title_key(value): normalise a title (lower case, '&' as 'and', punctuation removed) for comparison.
    def title_key(value):
        # Do it with a regular expression.
        return re.sub(r'[\W_]+', '', value.casefold().replace('&', 'and'))

    # The columns needed from title.basics.
    columns = ('tconst', 'titleType', 'primaryTitle', 'originalTitle', 'startYear')
    # The normalised show name.
    wanted = title_key(show)
    # Series found.
    series = {}
    # Stream the rows.
    for row in imdb_rows(basics, columns):
        # A series or mini series whose name matches.
        if (row['titleType'] in {'tvSeries', 'tvMiniSeries'}
                and wanted in {title_key(row['primaryTitle']), title_key(row['originalTitle'])}):
            # Remember it by ID.
            series[row['tconst']] = row
    # No series found.
    if not series:
        # Return nothing.
        return []
    # Map episode ID to series ID for the wanted season and episode (dataset values are text).
    parents = {row['tconst']: row['parentTconst']
               for row in imdb_rows(episodes, ('tconst', 'parentTconst', 'seasonNumber', 'episodeNumber'))
               if row['parentTconst'] in series and row['seasonNumber'] == str(season)
               and row['episodeNumber'] == str(number)}
    # No such episode.
    if not parents:
        # Return nothing.
        return []
    # Results.
    found = []
    # Second pass over basics to get the episode names.
    for row in imdb_rows(basics, columns):
        # The row's ID.
        identifier = row['tconst']
        # Only wanted episodes.
        if row['titleType'] == 'tvEpisode' and identifier in parents:
            # The series row.
            parent = series[parents[identifier]]
            # Build the result.
            found.append({'id': identifier, 'name': row['primaryTitle'], 'series_id': parent['tconst'],
                          'show': parent['primaryTitle'], 'series_year': parent['startYear'],
                          'year': row['startYear']})
    # Return the list.
    return found


# Base address of the TheTVDB v4 API (https://thetvdb.github.io/v4-api/).
TVDB_API = 'https://api4.thetvdb.com/v4'
# Base address of the TMDB v3 API (https://developer.themoviedb.org/reference/intro/getting-started).
TMDB_API = 'https://api.themoviedb.org/3'


# Find movie candidates through the configured TMDB provider.
# tmdb_movies(token, phrase): search TMDB for movies. An all-digit phrase is an ID lookup; otherwise phrase (optionally ending with '(year)') is searched. Returns entries that have a numeric ID and a title. Side effect: network access.
def tmdb_movies(token, phrase):
    # A number is an ID.
    if phrase.isascii() and phrase.isdecimal():
        # Fetch that movie.
        values = [catalog_json(TMDB_API, f'/movie/{phrase}', token=token)]
    else:
        # Find a trailing (year).
        year = re.search(r'\(((?:19|20)\d{2})\)\s*$', phrase)
        # Search text without the year; adult titles are excluded.
        params = {'query': phrase[:year.start()].strip() if year else phrase, 'include_adult': 'false'}
        # A year was given.
        if year:
            # Limit the results to that year.
            params['primary_release_year'] = year[1]
        # Run the search.
        values = catalog_json(TMDB_API, '/search/movie', params, token=token)['results']
    # Keep valid entries.
    return [entry for entry in values if isinstance(entry.get('id'), int) and entry.get('title')]


# Read confirmed movie details and regional release metadata from TMDB.
# tmdb_movie_details(token, identifier): fetch one movie with its regional release dates and external IDs. int() ensures only a number goes into the address.
def tmdb_movie_details(token, identifier):
    # Request the details with extra data appended.
    return catalog_json(TMDB_API, f'/movie/{int(identifier)}',
                        {'append_to_response': 'release_dates,external_ids'}, token=token)


# Search TMDB for a series before resolving a numbered episode.
# tmdb_series(token, title): search TMDB TV series by title. Returns entries with an integer ID and a name.
def tmdb_series(token, title):
    # Run the search.
    values = catalog_json(TMDB_API, '/search/tv', {'query': title, 'include_adult': 'false'},
                          token=token).get('results', [])
    # Keep valid entries.
    return [row for row in values if type(row.get('id')) is int and row.get('name')]


# Fetch a numbered episode within the selected TMDB series.
# tmdb_episode(token, series_id, season, number): fetch one episode and check that TMDB sent back the one asked for. Raises ValueError otherwise.
def tmdb_episode(token, series_id, season, number):
    # Request the episode with its external IDs.
    entry = catalog_json(TMDB_API, f'/tv/{int(series_id)}/season/{season}/episode/{number}',
                         {'append_to_response': 'external_ids'}, token=token)
    # Numbers must match, the show must match when given, and the entry needs an ID and a name.
    if ((entry.get('season_number'), entry.get('episode_number')) != (season, number)
            or ('show_id' in entry and entry['show_id'] != int(series_id))
            or type(entry.get('id')) is not int or not entry.get('name')):
        # Refuse a different episode.
        raise ValueError('TMDB returned a different episode.')
    # Return it.
    return entry


# Search TheTVDB by title and return movie candidates for review.
# tvdb_movies(token, title): search TheTVDB for movies by title. Returns rows with a numeric ID and a name.
def tvdb_movies(token, title):
    # Run the search; no data gives an empty list.
    values = catalog_json(TVDB_API, '/search', {'query': title, 'type': 'movie'}, token=token).get('data') or []
    # Keep rows whose ID is made of ASCII digits and that have a name.
    return [row for row in values if str(row.get('tvdb_id', '')).isascii()
            and str(row.get('tvdb_id', '')).isdecimal() and row.get('name')]


# Collect ratings by territory without substituting a different region’s label.
# tmdb_regional_ratings(entry): read the certifications (age ratings) per country from a TMDB movie with release dates. Only two-letter country codes and release types 2 to 6 (not premiere) are kept, and duplicates are dropped. Returns a list of dicts. Pure function.
def tmdb_regional_ratings(entry):
    # The page where these ratings can be seen.
    source = f'https://www.themoviedb.org/movie/{entry["id"]}/releases'
    # Results.
    ratings = []
    # Combinations already added.
    seen = set()
    # Walk each country.
    for country in entry.get('release_dates', {}).get('results', []):
        # Its two-letter code.
        territory = country.get('iso_3166_1', '')
        # Must be exactly two capital letters.
        if not re.fullmatch(r'[A-Z]{2}', territory):
            # Skip others.
            continue
        # Walk its releases.
        for release in country.get('release_dates', []):
            # The rating text.
            label = release.get('certification', '').strip()
            # The release type number.
            kind = release.get('type')
            # A key identifying this rating.
            key = territory, label, kind
            # Needs a label, a type from 2 to 6, and must not be a duplicate.
            if label and kind in {2, 3, 4, 5, 6} and key not in seen:
                # Remember it.
                seen.add(key)
                # Add the rating.
                ratings.append({'territory': territory, 'label': label, 'release_type': kind, 'source': source})
    # Return the list.
    return ratings


# The picture to embed as the front cover of an MP4 or MOV (D-129, D-131): at most 5000 pixels on the longest side, in JPEG or
# PNG. A picture already within the limits is used as it is; the sidecar poster file is always a byte-for-byte copy.
# embedded_cover(cover): see the docstring; delegates the size and format rules to image_rules.front_cover.
def embedded_cover(cover):
    """(bytes, [plain lines]) for the picture that becomes the front cover, or ValueError with a plain sentence."""
    # No cover given.
    if cover is None:
        # Nothing to embed.
        return None, []
    # Imported here, only when needed.
    import image_rules
    # Try to prepare the picture.
    try:
        # Return its result.
        return image_rules.front_cover(cover)
    # A refusal carries a plain sentence.
    except image_rules.PictureRefused as refused:
        # Re-raise as ValueError with that sentence and no chained traceback.
        raise ValueError(str(refused)) from None


# chosen_poster(path): turn a poster file the person picked into (extension, bytes, [plain lines]) ready to be stored.
# A poster the person chose: JPEG and PNG are kept as they are (a sidecar file is copied, never decoded); the other accepted
# formats (WebP, AVIF, HEIC, JPEG XL, SVG) are converted once to a JPEG, since the sidecar names are poster.jpg and poster.png.
# Input: a path (str or Path, "~" allowed). Output: a tuple of the file extension to use, the picture bytes and a list of plain
# sentences describing anything the preparation changed. Errors: ValueError with a plain sentence when image_rules refuses the file.
# Side effects: reads the file (and for converted formats image_rules may run a converter); nothing is written.
def chosen_poster(path):
    """(extension, bytes, [plain lines]) for a poster file, or ValueError with a plain sentence."""
    # Imported here, only when needed, so loading this module does not load the picture rules.
    import image_rules
    # Path(...).expanduser() turns a leading "~" into the home folder and accepts str or Path alike.
    path = Path(path).expanduser()
    # A refusal from image_rules is converted to ValueError below, so the caller sees one error type.
    try:
        # sniff() looks at the file's first bytes, not its name, to find the real picture format ('jpeg', 'png', 'webp' ...).
        kind = image_rules.sniff(path)
        # check_file() applies the size and sanity limits for that kind and raises PictureRefused when they are broken.
        image_rules.check_file(path, kind)
        # JPEG and PNG are already what the sidecar names need, so the original bytes are kept untouched (no re-encoding loss).
        if kind in ('jpeg', 'png'):
            # Conditional expression picks the extension; the third value, [], means "nothing was changed to say".
            return ('.jpg' if kind == 'jpeg' else '.png'), path.read_bytes(), []
        # Any other accepted format is converted once; 'cover' is the picture role whose rules (size, format) apply.
        # The 'sidecar' role keeps the full pixel size up to the safety limit (D-375); the 5000 pixel cover limit is for pictures embedded in media files.
        done = image_rules.prepare(path, 'sidecar')
    # A refused picture carries a plain sentence meant for the person.
    except image_rules.PictureRefused as refused:
        # "from None" drops the chained traceback so only the plain sentence is shown.
        raise ValueError(str(refused)) from None
    # Converted pictures are always JPEG, so the sidecar is poster.jpg; details lists what the conversion did.
    return '.jpg', done['data'], done['details']


# The Cover Art Archive hosts (#391, D-246 rule 5): the archive's own address, and the Internet Archive that stores the
# pictures. The archive answers with a 307 redirect to archive.org and from there to one of its servers
# (for example ia800000.us.archive.org), so the exact name archive.org and every name below it are allowed.
COVER_ARCHIVE_HOST = 'coverartarchive.org'
# The second allowed host: archive.org and every name below it.
ARCHIVE_ORG_HOST = 'archive.org'


# True when a host is the Cover Art Archive or the Internet Archive (an exact match or a real sub-domain, so
# "evilarchive.org" is not one).
def cover_archive_host(host):
    # No name, no match.
    host = (host or '').lower()
    # True for the exact names, or any name that ends with '.archive.org'.
    return host == COVER_ARCHIVE_HOST or host == ARCHIVE_ORG_HOST or host.endswith('.' + ARCHIVE_ORG_HOST)


# True for an address catalog_artwork may fetch: HTTPS on port 443, no credentials, and a known image host.
def artwork_address_allowed(value):
    # An address that cannot be read is not allowed.
    try:
        # Split the address into its parts.
        address = urllib.parse.urlsplit(value)
        # The port, or None when none is written.
        port = address.port
    # The address could not be split (for example a bad port).
    except ValueError:
        # A bad address or port: not allowed.
        return False
    # Allowed only for https, the default port, no user name or password, and a known image host (TMDB, Apple's mzstatic.com or the cover archive).
    return (address.scheme == 'https' and port in (None, 443) and not address.username and not address.password and
            (address.hostname == 'image.tmdb.org' or (address.hostname or '').endswith('.mzstatic.com')
             or cover_archive_host(address.hostname)))


# Redirects for artwork: each hop must itself be an allowed image address. The Cover Art Archive's own documentation shows
# its redirects as plain http addresses; an http redirect to one of its hosts is followed as https (nothing secret goes
# with an image request, and the page is not downgraded).
class StayOnArtworkHosts(urllib.request.HTTPRedirectHandler):
    # Called for each redirect: raise to refuse, return the next request to follow.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Read the new address (a bad address is refused).
        try:
            # Split the new address into its parts.
            new = urllib.parse.urlsplit(newurl)
            # The host name.
            host = new.hostname
        # The new address could not be split.
        except ValueError:
            # A bad address: no parts.
            new, host = None, None
        # Upgrade an http address on a Cover Art Archive host to https; every other plain http address stays refused.
        if new is not None and new.scheme == 'http' and cover_archive_host(host):
            # Rebuild the address with https in place of http (urlunsplit joins the parts; tuple(new)[1:] keeps everything but the scheme).
            newurl = urllib.parse.urlunsplit(('https',) + tuple(new)[1:])
        # Refuse the hop unless it is allowed.
        if not artwork_address_allowed(newurl):
            # Refuse the redirect: HTTPError carries the original URL, code, text and headers.
            raise urllib.error.HTTPError(req.full_url, code, 'The artwork was redirected outside the supported image servers.',
                                         headers, fp)
        # Follow it in the normal way.
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# The opener for artwork on the Cover Art Archive hosts.
ARTWORK_OPENER = urllib.request.build_opener(StayOnArtworkHosts)


# Download a supported image with bounds checks before packaging it.
# Only TMDB (image.tmdb.org), Apple (*.mzstatic.com) and the Cover Art Archive hosts over HTTPS are accepted, with no embedded credentials,
# and the final address after any redirect must pass the same test. The download is capped at 16 MiB and the content must really be
# a JPEG or PNG (checked by its first bytes, not by the URL). Side effect: network access. TMDB images: https://developer.themoviedb.org/docs/image-basics
# catalog_artwork(url, opener=None, request=None): `opener` and `request` are for tests and for the Cover Art Archive:
# `request` is a function that makes the request object for an address (it sets the User-Agent, which only
# music_catalog does, D-244). Returns (extension, bytes). Raises ValueError for an address, redirect, size or type that is not allowed.
def catalog_artwork(url, opener=None, request=None):
    # Allow artwork requests only to recognized HTTPS hosts and reject embedded credentials.
    if not artwork_address_allowed(url):
        # Refuse before any request is made.
        raise ValueError('The artwork URL is outside the supported catalog image servers.')
    # Largest download accepted: 16 MiB (16 * 1024 * 1024 bytes), so a hostile server cannot fill memory.
    limit = 16 * 1024 * 1024
    # The address passed artwork_address_allowed above: https, port 443, no credentials, a known image host.
    # A caller-supplied opener (tests) is used for every host, so no test needs the network.
    if opener is not None or cover_archive_host(urllib.parse.urlsplit(url).hostname):
        # The Cover Art Archive: each redirect hop is checked as it is met, and the header names the app.
        source = (opener or ARTWORK_OPENER).open(request(url) if request else url, timeout=20)  # noqa: S310  # nosec B310
    else:
        source = urllib.request.urlopen(url, timeout=20)  # noqa: S310  # nosec B310
    # The with-statement closes the response.
    with source as response:
        # Check the address after any redirects.
        if not artwork_address_allowed(response.geturl()):
            # Refuse a redirect off the allowed hosts.
            raise ValueError('The artwork was redirected outside the supported image servers.')
        # Read one byte more than the limit so "too large" can be told apart from "exactly at the limit".
        image = response.read(limit + 1)
    # More than the limit means the picture was cut off and is refused.
    if len(image) > limit:
        # Plain sentence for the person.
        raise ValueError('The catalog artwork is too large.')
    # A JPEG always starts with the bytes FF D8 FF (start-of-image marker).
    if image.startswith(b'\xff\xd8\xff'):
        # Extension and bytes for the sidecar poster.jpg.
        return '.jpg', image
    # A PNG always starts with its 8-byte signature 89 'PNG' CR LF 1A LF.
    if image.startswith(b'\x89PNG\r\n\x1a\n'):
        # Extension and bytes for the sidecar poster.png.
        return '.png', image
    # Anything else (HTML error page, WebP ...) is refused even if the URL ended in .jpg.
    raise ValueError('The catalog did not return JPEG or PNG artwork.')


# The size part of an Apple picture address: "100x100bb.jpg", "100x100bb-60.jpg", "600x600sr.png" (last path segment).
APPLE_SIZE_SEGMENT = re.compile(r'^(\d+)x(\d+)([a-z]{1,3})?(-\d+)?\.(jpg|png|webp)$', re.IGNORECASE)
# The size word in a TMDB picture address: /t/p/w1280/abc.jpg.
TMDB_SIZE_PATH = re.compile(r'^(/t/p/)(?:w\d+|h\d+|original)(/.+)$')
# The sizes tried for an Apple picture, largest first, as data so a form can be added or removed in one place (D-376). "{s}" is the
# style letters of the given address (bb, sr, cc). The last form is the one Apple's image service reads as "do not resize".
# None of these forms has been confirmed against the live service by this build; the first one that answers is used.
APPLE_SIZE_FORMS = ('3000x3000{s}', '2000x2000{s}', '1400x1400{s}', '100000x100000-999')
# A fetched picture whose longest side is this many pixels or fewer is a thumbnail and is never used (D-376).
THUMBNAIL_SIDE = 200


# artwork_candidates(url): the addresses to try for the biggest version of a catalog picture, best first (D-376). An Apple
# (*.mzstatic.com) address that ends in a size such as 100x100bb.jpg gives one address for each of APPLE_SIZE_FORMS (the extension
# is kept); the address as given is NOT among them, because it is the thumbnail. A TMDB size (w1280, w500 ...) gives "original".
# Any other address, or one that shows no size, is the only candidate. Never raises.
def artwork_candidates(url):
    # Anything that cannot be read stays as it was.
    try:
        # Split into parts.
        parts = urllib.parse.urlsplit(url)
        # The host name.
        host = (parts.hostname or '').lower()
    # An unreadable address is left alone.
    except (ValueError, AttributeError):
        # Unchanged.
        return [url]
    # Apple: replace the size in the last path segment.
    if host.endswith('.mzstatic.com'):
        # Split the path at its last slash.
        head, _, last = parts.path.rpartition('/')
        # Read the size segment.
        found = APPLE_SIZE_SEGMENT.match(last)
        # Not a size segment: nothing to change.
        if not found:
            # Unchanged.
            return [url]
        # One address per size form, keeping the style letters and the extension.
        return [urllib.parse.urlunsplit(parts._replace(path=f'{head}/{form.format(s=found.group(3) or "")}.{found.group(5)}'))
                for form in APPLE_SIZE_FORMS]
    # TMDB: the size word becomes "original".
    if host == 'image.tmdb.org':
        # Read the path.
        found = TMDB_SIZE_PATH.match(parts.path)
        # Not a size path: unchanged.
        if not found:
            # Unchanged.
            return [url]
        # Rebuild with "original".
        return [urllib.parse.urlunsplit(parts._replace(path=f'{found.group(1)}original{found.group(2)}'))]
    # Every other address is left alone.
    return [url]


# full_size_artwork_url(url): the first (largest) candidate of artwork_candidates; the address itself when none is larger.
def full_size_artwork_url(url):
    # The best candidate.
    return artwork_candidates(url)[0]


# picture_size(data): (width, height) read from the header of a JPEG or PNG, or None when it cannot be read. Never raises.
def picture_size(data):
    # PNG: the IHDR chunk holds the size at bytes 16 to 24.
    if data.startswith(b'\x89PNG\r\n\x1a\n') and len(data) >= 24:
        # Two big-endian 32-bit numbers.
        return struct.unpack('>II', data[16:24])
    # JPEG: walk the markers to the first start-of-frame.
    if data.startswith(b'\xff\xd8'):
        # Position after the start-of-image marker.
        at = 2
        # Each marker is FF, a type, a two-byte length.
        while at + 9 < len(data):
            # Not at a marker: the file is not readable.
            if data[at] != 0xFF:
                # Give up.
                return None
            # The marker type, skipping fill bytes.
            kind = data[at + 1]
            # Fill byte: move one on.
            if kind == 0xFF:
                # Next.
                at += 1
                # Again.
                continue
            # Start-of-frame markers (not DHT C4, JPG C8, DAC CC).
            if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
                # Height then width, big-endian 16-bit.
                height, width = struct.unpack('>HH', data[at + 5:at + 9])
                # Done.
                return width, height
            # Skip this segment.
            at += 2 + struct.unpack('>H', data[at + 2:at + 4])[0]
    # Unreadable.
    return None


# catalog_artwork_full(url, opener=None, request=None): fetch the biggest version of a catalog picture, never a small one (D-376).
# Tries each address of artwork_candidates(url) in order and returns the first picture that downloads, is a JPEG or PNG and is more than
# THUMBNAIL_SIDE pixels on its longest side. The address as given is never fetched when it is a size-marked thumbnail address.
# Returns (extension, bytes, note) where note is None. Raises ValueError with a plain sentence naming the missing picture and why when no
# candidate gives one (the caller says it in the Run Log and the source gives no picture).
def catalog_artwork_full(url, opener=None, request=None):
    # Why each address was not used, for the sentence.
    reasons = []
    # Each candidate in turn.
    for address in artwork_candidates(url):
        # A failed address moves on to the next.
        try:
            # Fetch.
            extension, image = catalog_artwork(address, opener, request)
        # Download problems.
        except (OSError, ValueError) as error:
            # Remember why.
            reasons.append(str(error).rstrip('.') or error.__class__.__name__)
            # Next address.
            continue
        # The picture's size from its header.
        size = picture_size(image)
        # A thumbnail is not used.
        if size and max(size) <= THUMBNAIL_SIDE:
            # Remember why.
            reasons.append(f'it was only {size[0]} by {size[1]} pixels, a thumbnail')
            # Next address.
            continue
        # The biggest picture that could be had.
        return extension, image, None
    # Nothing usable.
    raise ValueError('The full-size picture could not be fetched (' + '; '.join(dict.fromkeys(reasons)) + '), so no picture was used from this source.')


# tvdb_login(api_key, pin): exchange the configured TheTVDB credential for a session token.
# api_key is the project key; pin is the subscriber PIN (may be empty). Returns the bearer token string used by tvdb_series and
# tvdb_episodes. Errors: urllib errors for a failed request, KeyError/TypeError if the reply has no token. Side effect: network access.
# TheTVDB v4 API: https://thetvdb.github.io/v4-api/
def tvdb_login(api_key, pin):
    # The login body always carries the key.
    payload = {'apikey': api_key}
    # The PIN is only sent when one is configured, since a project key without a subscriber PIN is valid.
    if pin:
        # Add it to the body.
        payload['pin'] = pin
    # Passing payload makes catalog_json a POST; the token sits at data.token in the reply.
    return catalog_json(TVDB_API, '/login', payload=payload)['data']['token']


# tvdb_series(token, phrase): find series candidates using TheTVDB's search interface (at most 15).
# Returns a list of the search result dicts that have a numeric tvdb_id and a name; others are dropped so later steps can trust them.
# Side effect: network access. Errors: urllib errors for a failed request.
def tvdb_series(token, phrase):
    # Search by the typed phrase, restricted to series; the token goes in the Authorization header inside catalog_json.
    results = catalog_json(TVDB_API, '/search', {'query': phrase, 'type': 'series', 'limit': 15},
                           token=token)['data']
    # List comprehension keeping only complete entries; isdigit() guards against a non-numeric id that would later be put in a URL.
    return [series for series in results if str(series.get('tvdb_id', '')).isdigit() and series.get('name')]


# tvdb_episodes(token, series_id, season, episode): read the requested season and episode entries from TheTVDB.
# Returns the list of episode dicts whose season and episode numbers match exactly and which have a name and an id (normally one).
# Errors: ValueError when series_id is not all digits (it is put into the URL, so anything else is refused); urllib errors.
# Side effect: network access.
def tvdb_episodes(token, series_id, season, episode):
    # Only digits may be placed in the URL path, which blocks path tricks such as "../".
    if not str(series_id).isdigit():
        # Plain sentence for the person.
        raise ValueError('Unexpected TheTVDB series ID.')
    # Ask for one page of the official (aired) order for this season and episode number.
    params = {'page': 0, 'season': season, 'episodeNumber': episode}
    # The reply is {'data': {'episodes': [...]}}; the route uses the "official" season ordering.
    results = catalog_json(TVDB_API, f'/series/{series_id}/episodes/official', params, token=token)['data']
    # Filter again locally because the server may return neighbours; require exact season and episode plus a name and id.
    return [entry for entry in results['episodes'] if entry.get('seasonNumber') == season
            and entry.get('number') == episode and entry.get('name') and entry.get('id')]


# tvdb_link_episode_id(text): the TheTVDB episode id inside a pasted link or a bare number, or None. Accepts
# ".../series/<name>/episodes/<id>", ".../dereferrer/episode/<id>" and a plain number. A link pasted twice in a row (a paste
# into a box that already held the link) is read from its last copy. Pure function.
def tvdb_link_episode_id(text):
    # Keep the last copy of a link that was pasted into one that was already there.
    text = (text or '').strip()
    if text.count('https://') > 1:
        text = 'https://' + text.rsplit('https://', 1)[1]
    # A plain number is taken as the episode id.
    if text.isascii() and text.isdecimal():
        return int(text)
    # A TheTVDB link ending in the episode id.
    match = re.fullmatch(r'https://(?:www\.)?thetvdb\.com/(?:series/[^/]+/episodes|dereferrer/episode)/(\d+)/?',
                         text.split('?')[0].split('#')[0])
    return int(match.group(1)) if match else None


# tvdb_episode_by_id(token, episode_id): read one episode and its series from TheTVDB by the episode's own id.
# Returns (series_row, episode_entry) shaped like the results of tvdb_series and tvdb_episodes, or raises ValueError when the
# episode is incomplete (no name or series) and urllib errors for a missing episode. Side effect: network access.
def tvdb_episode_by_id(token, episode_id):
    # The id goes into the URL, so only a whole number is allowed.
    if type(episode_id) is not int or episode_id < 1:
        raise ValueError('Unexpected TheTVDB episode ID.')
    entry = catalog_json(TVDB_API, f'/episodes/{episode_id}/extended', {}, token=token)['data']
    if not isinstance(entry, dict):
        raise ValueError('TheTVDB returned an incomplete episode.')
    series_id = entry.get('seriesId')
    if type(series_id) is not int or not entry.get('name') or entry.get('id') != episode_id:
        raise ValueError('TheTVDB returned an incomplete episode.')
    series = catalog_json(TVDB_API, f'/series/{series_id}', {}, token=token)['data']
    if not series.get('name'):
        raise ValueError('TheTVDB returned an incomplete series.')
    row = {'tvdb_id': str(series_id), 'name': series['name'], 'aliases': [a.get('name') for a in series.get('aliases') or []
           if isinstance(a, dict)], 'year': series.get('year')}
    return row, entry


# nfo(record): serialize the movie or episode record as a library NFO document (the XML sidecar read by Kodi, Jellyfin and Emby).
# record is the metadata dict (keys such as type, title, date, plot, ids, genres, cast). Returns UTF-8 bytes with an XML
# declaration. Pure function; the root element is <episodedetails> for an episode and <movie> otherwise.
def nfo(record):
    # Episodes use the episodedetails root; everything else is written as a movie.
    root = ET.Element('episodedetails' if record['type'] == 'episode' else 'movie')
    # Simple one-value elements, mapped from the record's keys to the NFO element names.
    fields = {'title': record['title'], 'premiered': record.get('date'),
              # The year is the first four characters of the date text (an empty string when there is no date).
              'year': record.get('date', '')[:4], 'plot': record.get('plot'),
              'director': record.get('director'), 'studio': record.get('studio'),
              # NFO calls the age certification "mpaa" whatever the rating system.
              'mpaa': record.get('certification'), 'showtitle': record.get('show'),
              'season': record.get('season'), 'episode': record.get('episode')}
    # Players read an episode's date from "aired"; "premiered" is kept too (D-616).
    if record['type'] == 'episode':
        fields['aired'] = record.get('date')
    # Write each field in order.
    for key, value in fields.items():
        # Empty or missing values are left out entirely rather than written as empty elements.
        if value not in (None, ''):
            # SubElement appends a child to root; ElementTree escapes the text (&, <) so the XML stays valid.
            ET.SubElement(root, key).text = str(value)
    # Provider ids, e.g. {'tmdb': '603', 'imdb': 'tt0133093'}; an absent key means none are known.
    ids = record.get('ids', {})
    # The first known provider in this priority order is marked as the default id (next() with a None fallback when none exist).
    preferred = next((p for p in ('tmdb', 'imdb', 'tvdb') if ids.get(p)), None)
    # One <uniqueid> element per known provider.
    for provider in ('tmdb', 'imdb', 'tvdb', 'eidr'):
        # Skip providers with no id.
        if ids.get(provider):
            # default="true" on exactly one id tells the media server which id to trust first; lower-case because XML wants true/false.
            ET.SubElement(root, 'uniqueid', type=provider, default=str(provider == preferred).lower()).text = str(ids[provider])
    # One <genre> element per genre.
    for genre in record.get('genres', []):
        # Plain text child.
        ET.SubElement(root, 'genre').text = genre
    # Cast members are written as <actor><name>...</name></actor>.
    for name in record.get('cast', []):
        # Nested SubElement: the inner call creates <actor>, the outer adds <name> inside it.
        ET.SubElement(ET.SubElement(root, 'actor'), 'name').text = name
    # NFO files list writers under <credits>, one element each.
    for writer in record.get('screenwriters', []):
        # Plain text child.
        ET.SubElement(root, 'credits').text = writer
    # ET.indent (Python 3.9+) adds line breaks and indentation so the file is readable by people.
    ET.indent(root)
    # xml_declaration=True writes the <?xml ...?> line; encoding 'utf-8' makes tostring return bytes.
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


# save_nfo_choice(choice): whether to write the .nfo file beside a video. The choice given by the job wins, then the app's setting
# (the environment variable MEEDYA_SAVE_NFO, "1" or "0"), then the built-in default, which is on (D-518, D-622).
def save_nfo_choice(choice=None):
    if choice is not None:
        return bool(choice)
    return os.environ.get('MEEDYA_SAVE_NFO', '1') != '0'


# video_named_choice(choice): whether to save the second picture, named exactly after the video, that Plex and Infuse look for.
# choice is the job's own answer, or None when it has none. The order is the job, then the app's setting (which the app passes as
# MEEDYA_VIDEO_NAMED_PICTURE, "1" or "0"), then the built-in default, which is on (D-518, D-616).
def video_named_choice(choice=None):
    if choice is not None:
        return bool(choice)
    return os.environ.get('MEEDYA_VIDEO_NAMED_PICTURE', '1') != '0'


# local_artwork(source): collect supported artwork files that sit next to the source media (poster, fanart, landscape, clearlogo).
# Returns {sidecar name: bytes} such as {'poster.jpg': b'...', 'fanart.png': b'...'}. Only .jpg and .png are taken, and a
# symbolic link is never followed. A generic name such as "poster.jpg" is only trusted when the folder holds a single movie file,
# because with several movies it could belong to any of them. Side effect: reads the files from disk.
def local_artwork(source):
    # Everything in the same folder as the media file (a list so it can be scanned more than once).
    siblings = list(source.parent.iterdir())
    # True when exactly one video file lives in the folder; sum() adds up the True values of the generator.
    only_movie = sum(p.suffix.lower() in ('.mp4', '.mkv', '.m4v', '.mov')
                     for p in siblings if p.is_file()) == 1
    # Artwork role -> the name endings (after the media file's stem) that Plex, Kodi and Jellyfin recognise.
    groups = {'poster': ('', '-poster'), 'fanart': ('-fanart', '-backdrop'),
              'landscape': ('-landscape',), 'clearlogo': ('-clearlogo', '-logo')}
    # An episode's picture is saved as "<name>-thumb" (D-616), so a second run reads it back. A film's thumb is not its poster.
    if re.search(r'(?<![a-z])s\d{1,3}[ ._]*e\d{1,4}', source.stem, re.IGNORECASE):
        groups['poster'] += ('-thumb',)
    # Result is keyed by role plus extension, e.g. 'poster.jpg'.
    result = {}
    # The checksums of the pictures this app saved for this title, so a picture the person swapped in by hand can be told apart.
    records = recorded_digests(earlier_manifests(source.parent, source.stem))

    # Whether the person changed a picture the app saved: its name has a recorded checksum and the file no longer matches it. A file
    # with no record (for example an older "<name>-backdrop.jpg") is not a change and keeps its normal place.
    def changed(path):
        return path.name in records and file_digest(path) not in records[path.name]

    # A file that can be read as a picture source: a regular file, never a link, so a link cannot make the app read an unrelated file.
    def found(name):
        return [(source.parent / (name + ext), ext) for ext in ('.jpg', '.png')
                if (source.parent / (name + ext)).is_file() and not (source.parent / (name + ext)).is_symlink()]

    # Look for each role in turn.
    for role, suffixes in groups.items():
        # Files tied to this media file, e.g. "Film-fanart", in priority order, JPEG before PNG.
        candidates = [match for suffix in suffixes for match in found(source.stem + suffix)]
        # A copy the person changed is used first (D-619). The sort keeps the order otherwise.
        candidates.sort(key=lambda match: not changed(match[0]))
        # Without a change, an older file with no record does not beat a bigger picture the app saved (D-620).
        if candidates and candidates[0][0].name not in records:
            saved = [match for match in candidates
                     if match[0].name in records and not changed(match[0]) and has_more_pixels(match[0], candidates[0][0])]
            candidates = saved + candidates
        # With a single movie in the folder the plain role name ("poster", "fanart") is safe to use as well, after the file's own.
        if only_movie:
            candidates += found(role)
        # One picture per role is enough.
        if candidates:
            path, ext = candidates[0]
            # Keep the original bytes under the role name, e.g. 'poster.jpg'.
            result[role + ext] = path.read_bytes()
    # The dictionary of found pictures (empty when there are none).
    return result


# artwork_aliases(art): settle the artwork roles before a package is written.
# art is {sidecar name: bytes}. Returns a new dict (the input is not changed) in which a supplied "backdrop" is the "fanart" and a
# supplied "logo" the "clearlogo" (one copy of each is saved, D-616; the second name is dropped), and the poster also exists as
# "folder", the folder's own picture. No landscape picture is made from the fanart. The bytes are shared, not copied.
def artwork_aliases(art):
    # Work on a copy so the caller's dictionary is not changed.
    art = dict(art)
    # The older role names, renamed to the one that is saved.
    for old, new in (('backdrop', 'fanart'), ('logo', 'clearlogo')):
        supplied = next((name for name in art if name.rsplit('.', 1)[0] == old), None)
        if supplied:
            if not any(name.rsplit('.', 1)[0] == new for name in art):
                art[new + Path(supplied).suffix] = art[supplied]
            del art[supplied]
    # The folder's own picture is the poster, unless the source supplied one.
    poster = next((name for name in art if name.rsplit('.', 1)[0] == 'poster'), None)
    if poster and not any(name.rsplit('.', 1)[0] == 'folder' for name in art):
        art['folder' + Path(poster).suffix] = art[poster]
    # The enlarged dictionary.
    return art


# pictures_to_write(art, record, video_named): the pictures a package really holds, under the names it stages them with (D-616).
# art is the result of artwork_aliases; record the metadata; video_named whether to add the copy named exactly after the video,
# which Plex and Infuse look for. Returns a new dict. A film keeps "poster" (published as "<name>-poster") and "videonamed"
# ("<name>.jpg"). An episode's picture counts as one only when it is wider than it is tall or its size cannot be read: it is staged
# as "thumb" ("<name>-thumb") and "videonamed". A square or tall one is season art: it becomes the season poster when there is
# none, and no per-episode copy is made. An episode's "folder" picture is the season poster, never an episode still.
def pictures_to_write(art, record, video_named):
    def role(name):
        return name.rsplit('.', 1)[0]
    episode = record.get('type') == 'episode'
    poster = next((name for name in art if role(name) == 'poster'), None)
    pictures = {name: data for name, data in art.items() if role(name) not in ('poster',) and not (episode and role(name) == 'folder')}
    if poster:
        data, ending = art[poster], Path(poster).suffix
        if not episode:
            pictures[poster] = data
            if video_named:
                pictures['videonamed' + ending] = data
        else:
            size = picture_size(data)
            if size is None or size[0] > size[1]:
                pictures['thumb' + ending] = data
                if video_named:
                    pictures['videonamed' + ending] = data
    if episode:
        season = next((name for name in pictures if role(name).startswith('season')), None)
        if not season and poster and not any(role(name) == 'thumb' for name in pictures):
            number = int(record['season'])
            season = (f'season{number:02d}-poster' if number else 'season-specials-poster') + Path(poster).suffix
            pictures[season] = art[poster]
        if season:
            pictures['folder' + Path(season).suffix] = pictures[season]
    return pictures


# MANIFEST_SUFFIX: a package's manifest is "<video name>.manifest.json", so several titles can share a folder (D-616).
MANIFEST_SUFFIX = '.manifest.json'


# final_picture_name(staged, stem): the name a staged picture has beside the video (D-616). Season posters and the folder's own picture
# keep their name; "videonamed.<ending>" becomes "<stem>.<ending>"; a name already starting with "<stem>-" or "<stem>." stays; every
# other role becomes "<stem>-<role>.<ending>".
def final_picture_name(staged, stem):
    if re.fullmatch(r'season(?:[0-9]{2,3}|-specials)-poster\.(?:jpg|png)', staged) or staged.rsplit('.', 1)[0] == 'folder':
        return staged
    if staged.startswith('videonamed.'):
        return stem + staged[len('videonamed'):]
    if staged.startswith((stem + '-', stem + '.')):
        return staged
    return f'{stem}-{staged}'


# vsmeta_varint(value): write a variable-length integer used by the Video Station sidecar.
# Seven bits of the number go in each byte, lowest bits first, and the top bit of a byte (0x80) says "more bytes follow". This is the
# same variable-length integer scheme Protocol Buffers uses. value must be a non-negative int; returns bytes.
def vsmeta_varint(value):
    # Collects the output bytes; bytearray can be appended to.
    encoded = bytearray()
    # While more than 7 bits remain, emit a byte carrying the low 7 bits plus the "continues" flag.
    while value >= 128:
        # value & 127 keeps the low 7 bits; | 128 sets the continue bit.
        encoded.append((value & 127) | 128)
        # Shift right by 7 to move on to the next 7 bits.
        value >>= 7
    # The last byte has the top bit clear, which ends the number.
    encoded.append(value)
    # Convert to immutable bytes for the caller.
    return bytes(encoded)


# vsmeta_field(tag, value): encode one Video Station record field with its wire type.
# tag is the one-byte field key. An int value is written as key + varint; a str (UTF-8 encoded) or bytes value is written as
# key + length (varint) + the bytes. Returns bytes. The key bytes used by vsmeta() below come from the layout of the public
# Synology Video Station readers; the meaning of each key is documented where vsmeta() uses it.
def vsmeta_field(tag, value):
    # The key is a single byte holding the field number and wire type together.
    key = bytes([tag])
    # Numbers are stored as a bare varint after the key.
    if isinstance(value, int):
        # key + the variable-length number.
        return key + vsmeta_varint(value)
    # Text becomes UTF-8 bytes; bytes pass through unchanged.
    payload = value.encode('utf-8') if isinstance(value, str) else value
    # Length-prefixed form: key, byte count as a varint, then the bytes themselves.
    return key + vsmeta_varint(len(payload)) + payload


# vsmeta(record, artwork): build the bytes of a Synology Video Station .vsmeta sidecar for a movie or an episode.
# record is the metadata dict; artwork is {sidecar name: bytes} and only 'poster.jpg' is embedded. Returns bytes.
# Errors: ValueError for an episode with a negative season or an episode number below 0. The field keys follow the layout the
# public Video Station readers document (reverse-engineered, not an official Synology specification); keys are listed beside use.
def vsmeta(record, artwork):
    """Encode the Video Station movie and episode layouts documented by the public readers."""
    # True for a TV episode; selects the episode layout below.
    episode = record['type'] == 'episode'
    # The movie title or the episode title.
    title = record['title']
    # For an episode the "show" is the series name; for a movie the show field simply repeats the title.
    show = record['show'] if episode else title
    # First bytes: 0x08 0x02 marks an episode and 0x08 0x01 a movie (field 1, a varint). Then the show name twice (keys 0x12 and
    # 0x1a), then the episode title in key 0x22, which is left empty for a movie.
    fields = [b'\x08\x02' if episode else b'\x08\x01',
              vsmeta_field(0x12, show), vsmeta_field(0x1a, show),
              vsmeta_field(0x22, title if episode else '')]
    # Release date text such as "1999-03-31", or an empty string when unknown.
    release = record.get('date') or ''
    # A year is written only when the text starts with four digits (optionally followed by "-..."), and is not 0000.
    if re.fullmatch(r'[0-9]{4}(?:-.*)?', release) and int(release[:4]):
        # Key 0x28 holds the year as a number.
        fields.append(vsmeta_field(0x28, int(release[:4])))
    # date.fromisoformat checks that the first 10 characters are a real calendar day.
    try:
        # Raises ValueError for an impossible date, handled below.
        full_date = date.fromisoformat(release[:10])
    # Not a full date (for example only a year): simply omit the full-date field.
    except ValueError:
        # Nothing to write.
        pass
    # try/else: this runs only when parsing succeeded.
    else:
        # Key 0x32 holds the full date as "YYYY-MM-DD" text.
        fields.append(vsmeta_field(0x32, full_date.isoformat()))
    # The plot (summary) goes in key 0x42 when there is one.
    if record.get('plot'):
        # Text field.
        fields.append(vsmeta_field(0x42, record['plot']))
    # Credits are one nested block (key 0x52) made of sub-fields: cast 0x0a, director 0x12, genre 0x1a, writer 0x22.
    credits = b''.join(vsmeta_field(tag, value)
                       # Each (sub-key, list of values) pair; the director and writer are wrapped in lists so one loop handles all four.
                       for tag, values in ((0x0a, record.get('cast', [])), (0x12, [record.get('director')]),
                                           (0x1a, record.get('genres', [])), (0x22, [record.get('writer')]))
                       # Only non-empty text values are written, which also skips a missing (None) director or writer.
                       for value in values if isinstance(value, str) and value)
    # Write the nested credits block only if it has content.
    if credits:
        # The block is bytes, so it is stored length-prefixed.
        fields.append(vsmeta_field(0x52, credits))
    # Age certification (for example "PG-13") in key 0x5a.
    if record.get('certification'):
        # Text field.
        fields.append(vsmeta_field(0x5a, record['certification']))
    # NOTE: the meaning of key 0x60 is not recorded anywhere in this repository.
    # Key 0x60 is always written with the maximum 64-bit value (2**64 - 1), copying what the documented layout shows; its meaning is not documented here.
    fields.append(vsmeta_field(0x60, (1 << 64) - 1))
    # Only a JPEG poster is embedded in this sidecar; a PNG poster is not used here.
    poster = artwork.get('poster.jpg')
    # FF D8 is the JPEG start marker, which confirms the bytes really are a JPEG.
    if poster and poster.startswith(b'\xff\xd8'):
        # Key 0x8a holds the picture as base64 text (encodebytes adds line breaks, as the format expects); key 0x92 holds its MD5 fingerprint.
        # usedforsecurity=False says the MD5 is only a checksum label, which keeps it working on systems that restrict MD5.
        fields.extend((b'\x8a' + vsmeta_field(1, base64.encodebytes(poster)),
                       b'\x92' + vsmeta_field(1, hashlib.md5(poster, usedforsecurity=False).hexdigest())))
    # Episodes carry an extra block with their numbers.
    if episode:
        # Season and episode numbers as ints (int() also accepts numeric strings).
        season, number = int(record['season']), int(record['episode'])
        # Season 0 (specials) and episode 0 (a pilot numbered 0) are allowed; a negative number is not.
        if season < 0 or number < 0:
            # Plain sentence for the person.
            raise ValueError('Unexpected season or episode for Video Station metadata.')
        # Inner block: season (0x08), episode number (0x10) and a zero in 0x18 that the documented layout always includes.
        details = vsmeta_field(0x08, season) + vsmeta_field(0x10, number) + vsmeta_field(0x18, 0)
        # Key 0x9a wraps the inner block in an outer field numbered 1.
        fields.append(b'\x9a' + vsmeta_field(1, details))
    # All fields joined in order make the whole sidecar.
    return b''.join(fields)


# plex_hint(record, filename): build the text of a Plex ".plexmatch" file so Plex matches an episode to the right series.
# Build Plex episode matching hints when the required identity fields are known.
# Returns None for a movie. For an episode returns "title:, season:, [tvdbid:,] ep:" lines ending in a newline.
# Errors: ValueError for a show or file name containing a line break (it would inject extra lines), or a season/episode out of range.
# Plex's plexmatch format has no link in docs/code-reference-links.md.
def plex_hint(record, filename):
    # Movies need no hint file.
    if record['type'] != 'episode':
        # None means "write no .plexmatch".
        return None
    # The series name.
    show = record['show']
    # A carriage return or newline would split the hint into extra lines the person never wrote, so refuse it.
    if any(c in show + filename for c in '\r\n'):
        # Plain sentence for the person.
        raise ValueError('Plex match hints must fit on one line.')
    # Numbers may arrive as strings, so convert.
    season = int(record['season'])
    # Episode number.
    number = int(record['episode'])
    # Season 0 to 999 and episode 0 to 9999 are accepted (episode 0 is a pilot or preview numbered 0).
    if not 0 <= season <= 999 or not 0 <= number <= 9999:
        # Plain sentence for the person.
        raise ValueError('Season or episode number is out of range.')
    # Plex names specials (season 0) "SPnn"; ordinary episodes are written as the bare number.
    episode = f'SP{number:02d}' if not season else str(number)
    # The first lines identify the show and season.
    fields = [f'title: {show}', f'season: {season}']
    # The TheTVDB series id, when known, makes the match exact; str() turns a missing id into ''.
    series_id = str(record.get('ids', {}).get('tvdb_series', ''))
    # Digits only, so nothing but a number is written after "tvdbid:".
    if re.fullmatch(r'[0-9]+', series_id):
        # Add the exact-match line.
        fields.append(f'tvdbid: {series_id}')
    # Tie this specific file name to its episode number.
    fields.append(f'ep: {episode}: {filename}')
    # One line each, with a final newline.
    return '\n'.join(fields) + '\n'


# On a drive that cannot clone, the package's copy of the media file is a real second copy, so it is refused before
# anything is written when it would not fit: 1.02 times the file plus 256 MB, as a chapter edit asks (D-639).
def room_for_the_copy(source, target, size):
    """ValueError when the copy would be a real one and there is no room for it."""
    import chapter_save
    needed = chapter_save.needed_space(size)
    if shutil.disk_usage(target.parent).free >= needed:
        return
    if chapter_save.clone(source, target):
        # A clone takes no room. It is removed so that the copy itself runs as it always does.
        target.unlink()
        return
    fits, found = free_space.check(target.parent, needed)
    if not fits:
        raise ValueError(f'There is not enough room to save this file safely: it needs {chapter_save.gigabytes(needed)} '
                         f'free on this drive and {free_space.said(found)}. Nothing was changed.')


# copy_with_progress(command, source, destination, update=None): run a copy or optimize command, optionally reporting progress.
# Copy or optimize a file and optionally report the amount written.
# command is the argument list to run (for example ['/bin/cp', '-c', src, dst]); source and destination are Paths. When update is
# given it is called with a fraction between 0 and 0.995 while the destination grows, and with 1.0 at the end.
# Errors: subprocess.CalledProcessError when the command fails. If anything interrupts, the child process is terminated.
# Side effects: runs a process and writes the destination file.
def copy_with_progress(command, source, destination, update=None):
    # With no progress callback, just run the command and let check=True raise on failure.
    if update is None:
        # check=True turns a non-zero exit status into CalledProcessError.
        subprocess.run(command, check=True)
        # Nothing more to do.
        return
    # Expected final size; max(1, ...) avoids dividing by zero for an empty file.
    total = max(1, source.stat().st_size)
    # Last size reported, so progress never goes backwards or repeats.
    previous = 0
    # Popen starts the process without waiting; the with-statement waits for it and closes its pipes on exit.
    with subprocess.Popen(command) as process:
        # Outer try: any exception, including KeyboardInterrupt, must stop the child (see the BaseException handler).
        try:
            # Poll until the process ends.
            while True:
                # wait(timeout=0.1) returns the exit status when finished, or raises TimeoutExpired after a tenth of a second.
                try:
                    # Finished: keep the status for the check below.
                    status = process.wait(timeout=0.1)
                    # Leave the polling loop.
                    break
                # Still running: look at how much has been written.
                except subprocess.TimeoutExpired:
                    # The destination may not exist yet at the very start.
                    try:
                        # Size so far of the growing destination file.
                        written = destination.stat().st_size
                    # Not created yet: poll again.
                    except FileNotFoundError:
                        # Back to waiting.
                        continue
                    # Report only when it grew.
                    if written > previous:
                        # Remember the new size.
                        previous = written
                        # min(0.995, ...) keeps the bar just short of full until the command has really finished.
                        update(min(0.995, written / total))
            # A non-zero exit status means the copy failed.
            if status:
                # Same error type subprocess.run(check=True) would raise.
                raise subprocess.CalledProcessError(status, command)
        # Catches everything, including Ctrl-C and cancellation, so no copy keeps running in the background.
        except BaseException:
            # poll() is None while the process is still running.
            if process.poll() is None:
                # Ask it to stop (SIGTERM).
                process.terminate()
            # Re-raise the original problem for the caller.
            raise
    # Success: report the full amount.
    update(1.0)


# Stage native metadata edits, verify the media and optionally generate library sidecars.
# NO_HARD_LINKS: the error numbers (errno values) that mean "this drive cannot make hard links". Drives such as exFAT, FAT and
# some network shares cannot make hard links. ENOTSUP/EOPNOTSUPP: not supported; EPERM: not permitted; ENOSYS: not implemented;
# EXDEV: different drive; EMLINK: too many links. Used by publish_file, _rename_without_replacing and keep_copy.
# See https://docs.python.org/3/library/errno.html
NO_HARD_LINKS = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EXDEV, errno.EMLINK}


# publish_file(staged, destination): give a finished staged file its final name, never replacing a file that is already there.
# Both are paths on the same machine; the staged file is consumed (it is linked or moved to destination). Errors: FileExistsError
# when destination already exists; OSError for other failures. Side effect: marks the job as holding the only good copy while it works.
def publish_file(staged, destination):
    # A kill during the publication must not let the finished file be cleared as a mere copy (D-147).
    with job_control.precious(job_control.FINISHED, containing=staged):
        # The real work happens inside the protected block.
        _publish_file(staged, destination)


# _publish_file(staged, destination): the three-step ladder behind publish_file, from the safest method to the last resort.
# 1. Hard link (atomic, fails if the name exists). 2. macOS exclusive rename (atomic, fails if the name exists). 3. Claim the name
# with an empty file then replace it (not atomic). Each later step is used only when the drive cannot do the earlier one.
def _publish_file(staged, destination):
    # Step 1: try a hard link, which creates the second name atomically and refuses to replace an existing file.
    try:
        # os.link(existing, new) adds the new name for the same data.
        os.link(staged, destination)
        # Linked: the finished file now has its final name, so there is nothing more to do.
        return
    # Any OS error is examined below.
    except OSError as error:
        # Only "drive cannot hard-link" errors continue to the fallbacks; real errors (such as the name existing) are re-raised.
        if error.errno not in NO_HARD_LINKS:
            # Bare raise keeps the original traceback.
            raise
    # No hard links here. Move the file in so that the name is never claimed empty first: macOS can rename without
    # replacing anything (RENAME_EXCL), so a kill leaves either the finished file or nothing at the name (#68).
    if _rename_without_replacing(staged, destination):
        # Done in one atomic step.
        return
    # Last resort, for a drive that cannot do even that: claim the name, then move the finished file over the claim.
    # A kill in between can leave an empty file at the name, which the drive gives no way to avoid.
    # O_EXCL with O_CREAT fails if the name exists, so an existing file is never replaced; 0o644 is owner read/write, others read.
    os.close(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    # If the move fails the empty claim must not be left behind.
    try:
        # os.replace moves the finished file over the empty claim (allowed here because we made the claim).
        os.replace(staged, destination)
    # BaseException so even a cancellation removes the claim.
    except BaseException:
        # Remove the empty claim file.
        os.unlink(destination)
        # Report the original failure.
        raise


# RENAME_EXCL: flag for macOS renamex_np, bit 0x4 ("exclusive"): fail with EEXIST instead of replacing an existing target.
RENAME_EXCL = 0x00000004


# _rename_without_replacing(staged, destination): rename a file to a name that must not exist yet, in one step. True when done;
# False when this drive or system cannot do it (then the caller claims the name another way). Raises FileExistsError when the name is taken.
# It calls the macOS C function renamex_np through ctypes: https://docs.python.org/3/library/ctypes.html
# Other errors raise OSError. Side effect: renames the file.
def _rename_without_replacing(staged, destination):
    # renamex_np exists on macOS only; elsewhere the lookup fails and the caller uses its next method.
    try:
        # ctypes is imported here because it is needed only on this path.
        import ctypes
        # CDLL(None) searches the libraries already loaded into this process; use_errno=True lets ctypes.get_errno() read the C error code.
        function = ctypes.CDLL(None, use_errno=True).renamex_np
    # Not found (or the C library cannot be opened): this system cannot do an exclusive rename.
    except (OSError, AttributeError):
        # Tell the caller to try another way.
        return False
    # Declare the C signature: two C strings (paths as bytes) and an unsigned int of flags.
    function.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    # fsencode turns the paths into the bytes the file system expects; a return of 0 means success.
    if function(os.fsencode(staged), os.fsencode(destination), RENAME_EXCL) == 0:
        # Renamed atomically.
        return True
    # The C call failed; read its error code at once, before anything else can change it.
    code = ctypes.get_errno()
    # EEXIST: the name is already taken, which is the one case this function must report loudly.
    if code == errno.EEXIST:
        # FileExistsError carries the code, the system's message and the file name.
        raise FileExistsError(code, os.strerror(code), str(destination))
    # "Not supported" style errors, and EINVAL (the drive does not know the flag), mean fall back to the next method.
    if code in NO_HARD_LINKS | {errno.EINVAL}:
        # Tell the caller to try another way.
        return False
    # Anything else is a genuine failure.
    raise OSError(code, os.strerror(code), str(destination))


# Keep a second copy of a file that stays where it is, on any kind of drive.
# COPYFILE_ACL / COPYFILE_STAT / COPYFILE_XATTR: flag bits for the macOS copyfile(3) call (access-control lists, ordinary
# attributes such as permissions and times, extended attributes such as Finder tags). Combined with | in _copyfile_metadata.
COPYFILE_ACL, COPYFILE_STAT, COPYFILE_XATTR = 1, 2, 4


# _copyfile_metadata(source, target): copy permissions, flags and extended attributes with the macOS C call in one step.
def _copyfile_metadata(source, target):
    """macOS copyfile(3): permissions, flags and every extended attribute, in one call. False when it is not there."""
    # Imported here: only needed on this path.
    import ctypes
    # ctypes.util.find_library locates a system library by its short name.
    import ctypes.util
    # The name of the C library, or None if it cannot be found.
    name = ctypes.util.find_library('c')
    # getattr with a default returns None when the C library has no copyfile (not macOS); the conditional guards a missing library.
    function = getattr(ctypes.CDLL(name, use_errno=True), 'copyfile', None) if name else None
    # No such call on this system: tell the caller to use the Python fallback.
    if function is None:
        # False means "not done", which is not an error.
        return False
    # C signature: two paths, an unused state pointer (we pass None) and a 32-bit flag set.
    function.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    # A non-zero result means the call failed.
    if function(os.fsencode(source), os.fsencode(target), None, COPYFILE_ACL | COPYFILE_STAT | COPYFILE_XATTR) != 0:
        # Read the C error code straight away.
        error = ctypes.get_errno()
        # Raise a normal OSError that names the target file.
        raise OSError(error, os.strerror(error), str(target))
    # Done through the system call.
    return True


# copy_file_attributes(source, target): carry a file's attributes over to the file that replaces it.
def copy_file_attributes(source, target):
    """Give target the permissions, flags, every extended attribute (Finder tags and comments among them) and the
    times of source, for a file that replaces another one. Raises OSError when they cannot be carried over."""
    # Read the source's details now (permissions, times) for the fallback steps and the final time stamp.
    info = os.stat(source)
    # Try the one-call macOS way first; False means it is unavailable.
    if not _copyfile_metadata(source, target):
        # os.listxattr exists only on systems that have extended attributes.
        if hasattr(os, 'listxattr'):
            # Copy each extended attribute by hand; follow_symlinks=False acts on the files themselves, not on what a link points at.
            for name in os.listxattr(source, follow_symlinks=False):
                # Read the value from the source and set it on the target.
                os.setxattr(target, name, os.getxattr(source, name, follow_symlinks=False), follow_symlinks=False)
        # Copy the permission bits only (S_IMODE strips the file-type bits).
        os.chmod(target, stat.S_IMODE(info.st_mode))
    # A Finder-locked source must not lock the file that replaces it before its times are set (or before cleanup).
    # os.chflags exists on macOS and BSD only.
    if hasattr(os, 'chflags'):
        # The flags now on the target (the copy may have brought the source's lock flags with it).
        flags = os.stat(target).st_flags
        # Remove the user and system immutable and append-only flags (getattr default 0 where the constant does not exist); ~ inverts the bits and & clears them.
        loose = flags & ~(stat.UF_IMMUTABLE | stat.UF_APPEND | getattr(stat, 'SF_IMMUTABLE', 0)
                          | getattr(stat, 'SF_APPEND', 0))
        # Only call chflags when something actually changes.
        if loose != flags:
            # Apply the unlocked flags.
            os.chflags(target, loose)
    # Give the target the source's access and modification times, in nanoseconds so no precision is lost.
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))


# keep_copy(source, backup): keep a second copy of a file that stays where it is, as a hard link when the drive allows.
# A hard link costs no space and cannot go stale; if the drive cannot link, the file is really copied with its times (shutil.copy2).
# Errors: OSError for failures other than "cannot link" (for example the backup name already exists). Side effect: creates backup.
def keep_copy(source, backup):
    # Try the cheap way first.
    try:
        # Second name for the same data.
        os.link(source, backup)
    # Inspect why it failed.
    except OSError as error:
        # Errors that do not mean "no hard links on this drive" are real problems and are re-raised.
        if error.errno not in NO_HARD_LINKS:
            # Keep the original traceback.
            raise
        # copy2 copies the data and the times and permissions.
        shutil.copy2(source, backup)


# track_links(path): describe how a QuickTime or MP4 file's tracks relate: kind, enabled flag, alternate group and links.
# Returns one tuple per track, in file order: (handler type, enabled flag, shares an alternate group with another track,
# sorted list of (reference type, sorted positions of the tracks it points at)). Track IDs are replaced by positions so a copy that
# numbers its tracks differently still compares equal. Read-only. Used to prove a rewrite did not change the track structure.
# Box layout: https://developer.apple.com/documentation/quicktime-file-format/movie_atoms
def track_links(path):
    # Open read-only; only the movie index is needed.
    with Path(path).open('rb') as file:
        # The first two values (box offset, tail flag) are not needed.
        _, _, movie = mp4_movie_index(file)
    # Raw facts per track, collected first so positions can be worked out after.
    tracks = []
    # Walk the children of the movie box.
    for key, value in movie:
        # Only 'trak' boxes are tracks.
        if key != b'trak':
            # Skip mvhd, udta and the like.
            continue
        # dict of child box type -> payload for this track (each type is assumed to occur once).
        children = dict(atoms(value))
        # The track header box (tkhd).
        head = children[b'tkhd']
        # track_ID sits at byte 12 in a version 0 header and byte 20 in version 1 (head[0] is the version; version 1 has 64-bit times).
        identity = struct.unpack_from('>I', head, 20 if head[0] == 1 else 12)[0]
        # alternate_group (16-bit) sits at byte 34 in version 0 and 46 in version 1.
        group = struct.unpack_from('>H', head, 46 if head[0] == 1 else 34)[0]
        # mdia -> hdlr box; bytes 8 to 12 of the hdlr payload are the handler type such as b'soun' or b'vide'.
        handler = dict(atoms(children[b'mdia']))[b'hdlr'][8:12]
        # Track references (tref): each child is a reference type holding a list of 32-bit track IDs; iter_unpack walks them four bytes at a time.
        links = [(kind, [number for number, in struct.iter_unpack('>I', data)])
                 # A track with no tref gives b'' and therefore no links.
                 for kind, data in atoms(children.get(b'tref', b''))]
        # head[3] & 1 is the lowest bit of the header flags, which is "track enabled".
        tracks.append((identity, handler, head[3] & 1, group, links))
    # Compare by position, since a copy may number its tracks differently.
    position = {identity: number for number, (identity, *_) in enumerate(tracks)}
    # A group with a single member decides nothing, and copies may drop it.
    # Group 0 means "no group"; *_ in the unpacking ignores the other fields.
    shared = {group for *_, group, _ in tracks if group and sum(t[3] == group for t in tracks) > 1}
    # Rebuild each track's summary using positions; a link to a track that is not in the file becomes -1.
    return [(handler, enabled, group in shared,
             sorted((kind, sorted(position.get(target, -1) for target in targets)) for kind, targets in links))
            for _, handler, enabled, group, links in tracks]


# sample_counts(path): (handler, stored sample count) for every track.
# The count is the sample_count field read from the track's sample size box (stsz, or the compact stz2). Raises ValueError when a
# track has no such table; plain_damage turns low-level parse errors into one plain sentence about the movie index being damaged.
# Used to check that a rewrite kept every track's samples. Read-only.
@plain_damage('movie index of the file')
def sample_counts(path):
    # Read-only; only the movie index is needed.
    with Path(path).open('rb') as file:
        # Ignore the box offset and tail flag.
        _, _, movie = mp4_movie_index(file)
    # One (handler, count) pair per track.
    counts = []
    # Walk the movie children.
    for key, value in movie:
        # Only tracks matter.
        if key == b'trak':
            # trak -> mdia, as a dict of child boxes.
            media = dict(atoms(dict(atoms(value))[b'mdia']))
            # mdia -> minf -> stbl (the sample table), as a dict of child boxes.
            table = dict(atoms(dict(atoms(media[b'minf']))[b'stbl']))
            # stsz is the usual sample size box; stz2 the compact form. "or" picks the first one present (an empty payload also counts as absent).
            sizes = table.get(b'stsz') or table.get(b'stz2')
            # The payload needs at least 12 bytes: version/flags (4), sample_size (4) and sample_count (4).
            if sizes is None or len(sizes) < 12:
                # Plain sentence for the person.
                raise ValueError('The movie index of the file is damaged (a track has no table of sample sizes).')
            # Handler type from hdlr bytes 8 to 12, and the big-endian 32-bit sample_count at byte 8 of the size box.
            counts.append((media[b'hdlr'][8:12], struct.unpack_from('>I', sizes, 8)[0]))
    # The list in file order.
    return counts


# refuse_apac(movie): stop before changing a file that holds Apple Positional Audio Codec (APAC) spatial audio.
# FFmpeg and MKVToolNix lose the decoder settings of Apple Positional Audio Codec (APAC) tracks.
# movie is an ffprobe result (dict with 'streams'). Raises RuntimeError naming the track numbers (1-based) when any is APAC; otherwise returns None.
# Why: a rewrite would leave an unplayable track, so the job refuses and changes nothing.
def refuse_apac(movie):
    # 1-based track numbers of every APAC stream, matched by codec name or by the 'apac' sample entry tag.
    tracks = [str(stream['index'] + 1) for stream in movie.get('streams', [])
              if stream.get('codec_name') == 'apple_apac' or stream.get('codec_tag_string') == 'apac']
    # Any hit stops the job.
    if tracks:
        # Two string pieces side by side are joined into one sentence by Python; the message says nothing was changed.
        raise RuntimeError(f'Track {", ".join(tracks)} is Apple spatial audio (APAC). This version cannot rewrite it '
                           'without making it unplayable, so nothing was changed.')


# refuse_dts_uhd(movie): stop before changing a file that holds DTS:X Profile 2 / DTS-UHD sound (D-310).
# FFmpeg cannot copy DTS-UHD into MKV or MP4 (it fails with "codec none"), and a copy to MOV finishes without error but drops the
# track's udts settings box, so the new file would hold sound no player can open. movie is an ffprobe result. Raises RuntimeError naming
# the track numbers (1-based) when any is DTS-UHD; otherwise returns None. Nothing is changed when it raises.
def refuse_dts_uhd(movie):
    # Imported here so this module keeps loading when only the older checks are in use.
    import dts_variant
    # 1-based track numbers of every DTS-UHD stream (tag dtsx or dtsy).
    tracks = [str(stream['index'] + 1) for stream in movie.get('streams', []) if dts_variant.is_dts_uhd(stream)]
    # Any hit stops the job.
    if tracks:
        raise RuntimeError(f'Track {", ".join(tracks)} is DTS:X Profile 2 (DTS-UHD) sound. FFmpeg cannot copy it into MKV or MP4, '
                           'and a MOV copy loses the settings box players need, so nothing was changed.')


# _matroska_edit_losses(...): compare a tagged MKV copy with its source and name what the copy lost, excluding what the job changed on purpose.
# source and target are the two MKV paths; movie is the ffprobe result of the source; track_names, track_properties map a stream
# index to a new name or property updates; replaced is a set of (level, tag name) the job rewrote; retitled says the segment title
# was changed; cover_names names the cover pictures swapped on purpose (D-381), which are not reported as lost. Returns the sorted list of plain-words losses from matroska_keep.differences (empty means all kept).
def _matroska_edit_losses(source, target, movie, track_names, track_properties, replaced, retitled, custom=None, cover_names=()):
    """Everything a tagged MKV copy does not hold as its source does, apart from what was asked to change."""
    # Imported here, only when needed (matroska_keep itself imports modules that read MP4 files).
    import matroska_keep
    # Real tracks only: attachments and attached pictures are not tracks in the Matroska track list.
    streams = [stream for stream in movie['streams'] if stream['codec_type'] != 'attachment'
               and not stream.get('disposition', {}).get('attached_pic')]
    # tracks is the plan for matroska_keep; texts collects (track UID value, tag name) pairs the job wrote on purpose.
    tracks, texts = [], set()
    # position is the track's place in the Matroska track list, which matroska_keep uses as the source position.
    for position, stream in enumerate(streams):
        # The property edits requested for this stream (empty when none).
        updates = track_properties.get(stream['index'], {})
        # Matroska element names of every flag the job edited, looked up in matroska_keep.FLAGS.
        edited = {matroska_keep.FLAGS[key][0] for key in updates if key in matroska_keep.FLAGS}
        # The enabled switch is not in FLAGS, so it is handled by hand.
        if 'enabled' in updates:
            # FlagEnabled is the element that holds it.
            edited.add('FlagEnabled')
        # Setting a language rewrites both the old three-letter code and the newer BCP 47 code.
        if 'language' in updates:
            # |= with a set literal adds both names.
            edited |= {'Language', 'LanguageBCP47'}
        # A new track title is an edit of the Name element.
        if stream['index'] in track_names:
            # Mark it as intended.
            edited.add('Name')
        # Remember each text tag written for this track so the tag comparison does not report it as a change.
        texts.update((value[0], MKV_TRACK_TEXT_TAGS[key]) for key, value in updates.items()
                     if key in MKV_TRACK_TEXT_TAGS)
        # The sound marks this job rewrote on the track.
        if custom and stream['index'] in custom['tracks']:
            texts.update((custom['uids'][stream['index']], name.upper())
                         for name in custom['tracks'][stream['index']]['remove'])
        # A plain copy of source track number 'position', with the elements the job edited exempt from the comparison.
        tracks.append(matroska_keep.Track(position, 'copy', edited=edited))

    # managed(level, aimed, entry): decide whether a source tag entry was rewritten on purpose (so its change is not a loss).
    def managed(level, aimed, entry):
        # The tag name in upper case, as Matroska compares names (empty string when the entry has none).
        name = matroska_keep.mkv.get(entry, 'TagName', '').upper()
        # A tag that names no track (file-wide, chapter or attachment) counts as managed when the job replaced that (level, name).
        if not aimed:
            # replaced holds (level, name) pairs.
            return (level, name) in replaced
        # A track tag counts as managed only when it targets exactly one track and the job wrote that text tag for it.
        return len(aimed) == 1 and aimed[0][0] == 'TagTrackUID' and (aimed[0][1], name) in texts

    # differences() compares both files element by element; check_blocks=False skips the slow per-frame check because
    # the packet data is verified separately (packet_hashes in package()).
    return matroska_keep.differences(source, target, tracks, managed=managed,
                                     info_changes={'Title'} if retitled else (), check_blocks=False,
                                     replaced_attachments=cover_names)


# package(*arguments, update_progress=None, **named): the public entry; it runs _package below (same arguments, same result,
# same errors) with the bar values of its named checks going to update_progress (0..1 over the whole package) and, with no
# update_progress, to nowhere, so that a package made inside another job never moves that job's bar by mistake (#405).
def package(*arguments, update_progress=None, **named):
    # Send the checks' bar values to this package's own scale for as long as the package is being written.
    with check_steps.scale(update_progress):
        # Do the work; the result is the picture size the caller shows.
        return _package(*arguments, update_progress=update_progress, **named)


# package(source, output, record, probe, ...): build one library package folder: the tagged media file plus sidecars.
# Stages everything in a private scratch folder next to output, verifies it, and only then moves it into place, so a failure or a
# stop never leaves a half-made package. Steps: copy the source (a clone with cp -c), write the native tags (MKVToolNix for MKV,
# direct box edits for MP4/MOV), verify media bytes, tracks and chapters are unchanged apart from intended edits, then write the
# NFO, artwork, Video Station and Plex sidecars and a manifest.json.
# Inputs: source and output paths; record (metadata dict); probe (callable returning an ffprobe-style dict for a path);
# artwork ({sidecar name: bytes}); preview, faststart, transform (optional callables for trick-play images, the fast-start step
# and a conversion applied to the staged file); subtitle_sidecars (a folder to copy in); matroska_tools (tuple of tool paths
# and the packet_hashes function, required for .mkv); update_progress (callable taking 0..1); track_names / track_properties
# (edits keyed by ffprobe stream index); edited_fields (record fields the person changed by hand); verify_track_properties
# (callable run on the result); media_only (return after the media file is placed, with no sidecars); embed_mkv_cover (default True: an MKV's
# own cover is swapped for the large poster; False for the metadata editor's saves, where a poster found beside the source is not a catalog lookup, D-381, #560 item 5);
# cover_change (D-544, the Metadata tab's cover picture): None leaves the file's cover alone; ('replace', picture bytes) makes that picture the cover (an MP4 or MOV's
# front picture, an MKV's attached cover) and takes the old front cover out, whatever embed_mkv_cover says and for a copy and an in-place save alike; ('remove', None)
# takes the front cover out and puts none in. Every other picture, track and tag is kept. A picture the rules refuse stops the job before anything is written.
# Returns the video size dict from dimensions(). Raises ValueError with a plain sentence for any refusal or failed verification,
# RuntimeError for APAC audio. Side effects: writes files in the scratch folder and finally in output; runs cp and MKVToolNix.
def _package(source, output, record, probe, artwork=None, preview=None, faststart=None, transform=None, *, subtitle_sidecars=None, matroska_tools=None, update_progress=None, track_names=None, edited_fields=(), track_properties=None, verify_track_properties=None, media_only=False, custom=None, note=None, embed_mkv_cover=True, cover_change=None, flat=False, video_named=None, save_nfo=None):
    # flat: the files are published straight beside other titles by publish_flat_package, which gives them their final names; otherwise
    # this package is its own folder and names them here. video_named: whether to add the "<name>.jpg" copy (None reads the setting).
    video_named = video_named_choice(video_named)
    # Accept str or Path for both arguments.
    source, output = Path(source), Path(output)
    # Never write into a name that is taken, including a broken symlink (exists() is False for those, is_symlink() catches them).
    if output.exists() or output.is_symlink():
        # Plain sentence for the person.
        raise ValueError('Choose a new package folder.')
    # Probe the source once; this is the "before" picture used for every comparison below.
    before = probe(source)
    # Stop early for spatial audio that a rewrite would break.
    refuse_apac(before)
    # Same for DTS:X Profile 2 (DTS-UHD), which no copy can carry safely (D-310).
    refuse_dts_uhd(before)
    # The format decides which writer is used: MKV by the file name's extension, everything else is MP4/MOV.
    matroska = source.suffix.lower() == '.mkv'
    # MKV tagging needs the MKVToolNix programs: https://mkvtoolnix.download/doc/mkvpropedit.html
    if matroska and not matroska_tools:
        # Plain sentence for the person.
        raise ValueError('MKV tagging requires MKVToolNix.')
    # For MP4/MOV remember the audio fallback links and alternate groups now, to prove they survive the rewrite later.
    if not matroska:
        # Two dicts: track ID -> fallback track ID, and track ID -> alternate group.
        source_fallbacks, source_groups = mp4_fallbacks(source)
    # None means no title edits; use an empty dict so lookups work.
    track_names = track_names or {}
    # Will map the writer's track selector to the new title (MKV: "a1" style, MP4: track ID).
    track_selectors = {}
    # Same default for property edits.
    track_properties = track_properties or {}
    # Will map the selector to the property changes.
    property_selectors = {}
    # Count of streams seen so far per kind, used to build MKV selectors.
    ordinals = {}
    # Walk the streams in file order.
    for stream in before['streams']:
        # 'video', 'audio', 'subtitle', 'data' or 'attachment'.
        kind = stream['codec_type']
        # Running number within the kind (1 for the first audio stream and so on).
        ordinals[kind] = ordinals.get(kind, 0) + 1
        # Streams with no requested edit only needed counting.
        if stream['index'] not in track_names and stream['index'] not in track_properties:
            # Next stream.
            continue
        # c608 and c708 are the sample tags of QuickTime closed-caption tracks, which can be edited in MP4 although they are not "subtitle" kind.
        caption = not matroska and stream.get('codec_tag_string') in {'c608', 'c708'}
        # Cover pictures and other kinds (data, attachments) cannot take a title or property edit.
        if stream.get('disposition', {}).get('attached_pic') or (
                kind not in {'video', 'audio', 'subtitle'} and not caption):
            # Plain sentence for the person.
            raise ValueError('This track does not support title editing.')
        # MKV selectors are the mkvpropedit form: first letter of the kind plus its number ("v1", "a2", "s1"). MP4 uses the track ID, which ffprobe gives as a hex or decimal text in 'id' (int(x, 0) accepts both).
        selector = (kind[0] + str(ordinals[kind])) if matroska else int(stream['id'], 0)
        # A new title was asked for this stream.
        if stream['index'] in track_names:
            # Store it under the writer's selector.
            track_selectors[selector] = track_names[stream['index']]
        # Property edits were asked for this stream.
        if stream['index'] in track_properties:
            # Store them under the writer's selector.
            property_selectors[selector] = track_properties[stream['index']]
    # If any requested stream index did not match a stream, the file changed since the person looked at it.
    # MP4 sound marks travel with the track properties, so one index rewrite does both.
    marked_tracks = custom['tracks'] if custom else {}
    mark_selectors = {}
    if not matroska:
        for stream in before['streams']:
            if stream['index'] in marked_tracks:
                change = marked_tracks[stream['index']]
                mark_selectors[int(stream['id'], 0)] = {'marks': {'remove': change['remove'], 'add': change['add']}}
    if len(track_selectors) != len(track_names) or len(property_selectors) != len(track_properties):
        # Plain sentence for the person.
        raise ValueError('The selected tracks changed. Reload the source.')
    # Size and quality class of the main video (raises ValueError when there is no playable video).
    resolution = dimensions(before)
    # A TV episode record is only useful with its show name, season and episode number.
    if record['type'] == 'episode' and any(record.get(k) in (None, '') for k in ('show', 'season', 'episode')):
        # Plain sentence for the person.
        raise ValueError('TV episodes need a show name, season and episode number.')
    # Work on a copy so the caller's dict is not changed.
    art = dict(artwork or {})
    # What the Metadata tab asked of the cover picture (D-544).
    replacing = bool(cover_change) and cover_change[0] == 'replace'
    removing = bool(cover_change) and cover_change[0] == 'remove'
    # A new cover is also the poster of the package, so the sidecar poster matches the picture inside the file.
    if replacing:
        # The picture is JPEG or PNG bytes (chosen_poster made it so); its sidecar name follows its format.
        for old_name in ('poster.jpg', 'poster.png'):
            art.pop(old_name, None)
        art['poster.png' if cover_change[1].startswith(b'\x89PNG\r\n\x1a\n') else 'poster.jpg'] = cover_change[1]
    # Only an MP4 or MOV embeds the poster as its cover; for an MKV the poster stays a sidecar file, byte for byte.
    # embedded_cover returns (bytes, plain lines); [0] keeps the bytes. The cover is prepared before any file is written so a bad picture refuses early.
    # A picture an MKV cannot take as its cover (a TIFF named .jpg, say) does not stop the job: the poster stays a sidecar file and the Run Log says why.
    try:
        # Prepare the cover; for MP4 and MOV a refusal still stops the job early, as before.
        chosen_cover, cover_lines = embedded_cover(
            (art.get('poster.jpg') or art.get('poster.png')) if ((embed_mkv_cover or not matroska or replacing) and not removing) else None)
    # The plain sentence of the refusal. Any other failure of the picture step (its helper erroring, a scratch folder that cannot be written) is
    # caught too for an MKV, which used to package without this step and must not now fail because of it (#560 item 4).
    except Exception as refused:
        # Only an MKV carries on without the embedded cover; a cover the person chose and the rules refuse always stops the job.
        if not matroska or replacing:
            # MP4 and MOV refuse the job.
            raise
        # A refusal has a plain sentence; anything else gets a general one (the detail goes to the log).
        if not isinstance(refused, ValueError):
            # Keep the technical detail for diagnosis.
            import logging
            logging.getLogger('MacRemuxHelper').warning('The cover picture could not be prepared for the MKV.', exc_info=True)
            # The sentence the person reads.
            refused = 'The picture step failed unexpectedly.'
        # No cover is embedded.
        chosen_cover, cover_lines = None, []
        # Tell the person in the Run Log.
        if note:
            # Plain words: the sidecar poster is still saved.
            note(f'The poster was not put inside the file as its cover picture. {refused} The poster is still saved beside the file.')
    # An MKV carries the same large poster as an attached cover picture too (D-376, D-381); its own plain lines go to the Run Log here
    # (the MP4 and MOV lines are reported by the worker). With no poster there is nothing to attach.
    if matroska and note:
        # Each line says what was changed to fit the picture limits.
        for line in cover_lines:
            # Report it in plain words.
            note(f'Cover picture: {line}')
    # The cover picture the MKV tagging step attaches (None for MP4 and MOV, which write theirs another way).
    mkv_cover = chosen_cover if matroska else None
    # A cover swapped for a new picture, or removed (D-544): the checks below leave the old cover pictures out.
    cover_touched = bool(mkv_cover) or (removing and matroska)
    # An MP4 or MOV keeps the picture it embeds; an MKV does not use chosen_cover below.
    chosen_cover = None if matroska else chosen_cover
    # No poster supplied for an MP4/MOV: reuse the picture already inside the file, so the sidecar poster matches the embedded one.
    if not matroska and 'poster.jpg' not in art and 'poster.png' not in art and not removing:
        # All cover pictures embedded in the source (list of bytes).
        pictures = file_pictures(source)
        # Take the first one if it is a JPEG (FF D8) or a PNG (its 8-byte signature).
        if pictures and pictures[0].startswith((b'\xff\xd8', b'\x89PNG\r\n\x1a\n')):
            # Name it poster.jpg or poster.png by its real format.
            art['poster.jpg' if pictures[0].startswith(b'\xff\xd8') else 'poster.png'] = pictures[0]
    # The poster in use (JPEG preferred); None when there is none. Used only for the checks and aliases that follow.
    cover = art.get('poster.jpg') or art.get('poster.png')
    # Add alias names (folder, backdrop, landscape, logo) that other library software looks for.
    art = artwork_aliases(art)
    # Check every artwork name before anything is written; the name becomes a file name, so only known roles are allowed.
    for name in art:
        # Allowed: poster, folder, fanart, backdrop, landscape, clearlogo, logo, or seasonNN-poster / season-specials-poster, as .jpg or .png.
        if not re.fullmatch(r'(?:(?:poster|folder|fanart|backdrop|landscape|clearlogo|logo)|season(?:[0-9]{2,3}|-specials)-poster)\.(?:jpg|png)', name):
            # Plain sentence for the person.
            raise ValueError('Unrecognised artwork role.')
        # Season posters make sense only for TV.
        if name.startswith('season') and record['type'] != 'episode':
            # Plain sentence for the person.
            raise ValueError('Season art belongs in a TV package.')
    # job_control.staging makes a private scratch folder beside the output (same drive, so the final move is cheap) and removes it afterwards.
    with job_control.staging('.library-package-', output.parent) as scratch:
        # The package is assembled in a "package" folder inside the scratch folder.
        staging = Path(scratch, 'package')
        # Create it.
        staging.mkdir()
        # The media file keeps its original name inside the package.
        target = staging / source.name
        # The size of the file the checks read, so each check learns how fast this Mac reads (#405).
        media_bytes = source.stat().st_size
        # The first tenth of the package's bar is the copy of the media file; the checks share the rest in the order the
        # code reaches them. A Matroska package fingerprints the packets of both files; an MP4 or MOV package moves the
        # index to the front and compares the boxes. Each name says what is being done.
        steps = check_steps.Sequence(0.10, 1.0, [
            ('writing the catalog tags into the copy', 1 if matroska else 2, None)]
            + ([('comparing tracks, chapters and tags with the original', 1, None),
                ('fingerprinting every packet of the original', 4, media_bytes),
                ('fingerprinting every packet of the tagged copy', 4, media_bytes)] if matroska else
               ([('moving the index to the front and checking every sample', 4, media_bytes)] if faststart else [])
               + [('comparing the file boxes with the original', 2, media_bytes)])
            + ([] if matroska else [('comparing tracks, chapters, tags and pictures with the original', 1, None)])
            + [('writing artwork, sidecars and the manifest', 1, None)]
            + ([('making the trickplay preview', 5, media_bytes)] if preview else []))
        # The copy is the first step of the package's bar (0 to 10 percent of it).
        copying = check_steps.start('copying the media file into the package', 0.0, 0.10, media_bytes)
        # cp -c asks macOS for a copy-on-write clone (instant, no extra space on APFS) and falls back to a real copy where that is not possible. Progress is 90% to 91% of the whole job.
        room_for_the_copy(source, target, media_bytes)
        copy_with_progress(['/bin/cp', '-c', str(source), str(target)], source, target,
                           lambda value: check_steps.units(value, 1.0))
        # The copy is done.
        check_steps.finish(copying)
        # Writing the tags is the first of the checks' steps.
        steps.next()
        # MKV branch: edit with MKVToolNix.
        if matroska:
            # write_matroska returns the (level, tag name) pairs it replaced and whether it changed the segment title.
            # cover_swapped fills with the names of any cover pictures the file held that the new large poster replaced.
            cover_swapped = []
            replaced, retitled = write_matroska(
                target, record, Path(scratch), matroska_tools, track_names=track_selectors,
                track_properties=property_selectors, edited_fields=edited_fields, resolution=resolution,
                custom=custom, cover=mkv_cover, cover_replaced=cover_swapped, remove_cover=removing)
            # Say in the Run Log what happened to the cover picture (D-381). The original file is untouched; only this copy changed.
            if note and removing:
                # Plain words: what went, or that there was none.
                note('The cover picture (' + ', '.join(cover_swapped) + ') was removed from the saved copy. The original file itself was not edited.'
                     if cover_swapped else 'The file had no cover picture to remove.')
            if note and mkv_cover:
                # An old cover was swapped for the new large poster.
                if cover_swapped:
                    # Plain words, naming what was replaced.
                    note('This file already had a cover picture (' + ', '.join(cover_swapped) + '). The new large poster replaced it in the '
                         'saved copy. The original file itself was not edited.')
                # No cover before: one was added.
                else:
                    # Plain words.
                    note('The large poster was added to the saved copy as its cover picture.')
            # The comparison of tracks, chapters and tags reads only the headers, so it comes before the two reads of
            # every packet: a detail the tagged copy cannot keep is then known at once (#521).
            steps.next()
            # Names of anything the tagged copy no longer holds, ignoring what the job changed on purpose. (walrus := assigns and tests in one step.)
            if lost := _matroska_edit_losses(source, target, before, track_names, track_properties, replaced,
                                             retitled, custom, cover_names={'cover.jpg', 'cover.png', *cover_swapped}
                                             if cover_touched else ()):
                # Say exactly what would be lost; nothing is published.
                raise ValueError(f'The tagged copy would not keep: {", ".join(lost)}. Nothing was saved.')
            # The third item of matroska_tools is a function that hashes every media packet of a file.
            packet_hashes = matroska_tools[2]
            # Fingerprint the original's packets first, then the tagged copy's: they must be the same.
            steps.next()
            # The original's packet fingerprints.
            original_packets = packet_hashes(source)
            # The tagged copy's come next.
            steps.next()
            # Header-only edits must leave every packet identical; any difference means the media data changed.
            # The tagged copy's fingerprints.
            copy_packets = packet_hashes(target)
            # With a cover swap, attached pictures are not media packets: their bytes are checked as attachments above (D-381).
            if cover_touched:
                # The attached picture streams of the source and of the tagged copy, found by their disposition.
                pictures = lambda movie: {stream['index'] for stream in movie['streams'] if stream.get('disposition', {}).get('attached_pic')}
                # Leave them out of both sets of fingerprints.
                original_packets = {index: value for index, value in original_packets.items() if index not in pictures(before)}
                # Same for the copy, read from its own probe because its picture streams differ.
                copy_packets = {index: value for index, value in copy_packets.items() if index not in pictures(probe(target))}
            # The fingerprints of the media tracks must be the same.
            if original_packets != copy_packets:
                # Plain sentence for the person.
                raise ValueError('Media packet verification failed after Matroska tagging.')
        # MP4 / MOV branch: edit the boxes directly.
        else:
            # Write the Apple-style tags (title, date, plot, quality code and so on) and the cover into the movie index.
            write_mp4(target, record, resolution, chosen_cover, edited_fields=edited_fields, custom=custom,
                      drop_front_cover=replacing or removing)
            # Read the titles of the SOURCE movie index, to decide whether a title box must be written.
            with source.open('rb') as file:
                # movie_titles looks inside the movie children (index 2 of the tuple).
                titles = movie_titles(mp4_movie_index(file)[2])
            # Write the title when the file already carries one and the person edited it or the record's title differs.
            if titles and ('title' in edited_fields or record['title'] not in titles):
                # Updates the movie-level title box.
                write_mp4_title(target, record['title'])
            # Track titles were requested.
            if track_selectors:
                # relocate=True lets the index move to the end of the file when it grows (allowed here because the media is verified afterwards).
                write_mp4_track_names(target, track_selectors, relocate=True)
            # Track property edits (flags, alternate groups and so on); an empty dict changes nothing.
            write_mp4_track_properties(target, {
                track: {**property_selectors.get(track, {}), **mark_selectors.get(track, {})}
                for track in {*property_selectors, *mark_selectors}})
            # The caller supplied the fast-start step (move the index to the front).
            if faststart:
                # faststart is the worker's fast-start step: it checks every sample and keeps the file as it is, with
                # a note in the Run Log, when there is no room or the file cannot be rewritten (D-116).
                # The fast-start step is the next of the checks; its own count of samples checked goes to it.
                steps.next()
                # Run the fast-start step.
                faststart(target, lambda value: check_steps.units(value, 1.0))
            # The box comparison is the next step (the fast-start step is skipped when there is none).
            steps.next()
            # Prove every media data (mdat) box has the same bytes as in the source.
            verify_media_boxes(source, target)
            # Then the comparison of tracks, tags and pictures.
            steps.next()
            # Optional conversion callable applied to the staged file.
            if transform:
                # Runs in place on the staged copy.
                transform(target)
        # Probe the finished media file for the "after" picture.
        after = probe(target)
        # Caller-supplied extra check of the property edits.
        if verify_track_properties:
            # Expected to raise when the properties were not stored.
            verify_track_properties(target)
        # Read the MeedyaMeta fields back from the written file.
        if custom:
            custom['verify'](target, after)
        # MKV tagging leaves attached pictures alone, so each must still be there with the same name.
        if matroska:
            # attached(movie): the tag dicts (file name, mime type) of each attached picture stream, as a list.
            # The cover pictures swapped on purpose (D-381) are left out on both sides; the cover is checked by name below.
            swapped = {'cover.jpg', 'cover.png', *cover_swapped} if cover_touched else set()
            # The same list, without the swapped names (ffprobe stores the attachment's name under 'filename', in any capital letters).
            attached = lambda movie: [stream.get('tags') for stream in movie['streams']
                                      if stream.get('disposition', {}).get('attached_pic')
                                      and str((stream.get('tags') or {}).get('filename', '')).lower() not in {name.lower() for name in swapped}]
            # Compare the lists before and after.
            if attached(before) != attached(after):
                # Plain sentence for the person.
                raise ValueError('An attached cover picture changed during packaging.')
        # Compare track metadata after accounting for the fields the user chose to edit.
        # media(p, verify_titles=False): the list of comparable stream dicts of probe result p, with the edited fields removed.
        # With verify_titles=True it also checks that each requested title was really written.
        def media(p, verify_titles=False):
            # One comparable dict per real track.
            tracks = []
            # Walk the streams.
            for stream in p['streams']:
                # Attached pictures are checked separately above and by the cover checks.
                if stream.get('disposition', {}).get('attached_pic'):
                    # Not a track to compare.
                    continue
                # Copy of the stream facts without 'index', since a rewrite may renumber streams.
                comparable = {k: v for k, v in stream.items() if k != 'index'}
                # A sound mark this save changed is expected to differ in the track's tags.
                if stream['index'] in marked_tracks:
                    marks = marked_tracks[stream['index']]['remove']
                    tags = {k: v for k, v in comparable.get('tags', {}).items() if k.casefold() not in marks}
                    if tags:
                        comparable['tags'] = tags
                    else:
                        comparable.pop('tags', None)
                # The property edits requested for this stream.
                updates = track_properties.get(stream['index'], {})
                # Lower-cased names of the text tags (description, comment, source) the job wrote; case-insensitive because tag names vary in case.
                text_tags = {name.casefold() for key, name in MKV_TRACK_TEXT_TAGS.items() if key in updates}
                # Only streams the job edited need their tags adjusted before comparing.
                if stream['index'] in track_names or 'language' in updates or text_tags:
                    # Where the title lives: MKV 'title' tag; MP4 handler name or name box.
                    title_keys = {'title'} if matroska else {'handler_name', 'name'}
                    # Tags to ignore: the title when it was edited, plus the written text tags.
                    excluded = (title_keys if stream['index'] in track_names else set()) | text_tags
                    # A language change also changes the IETF (BCP 47) language tag.
                    if 'language' in updates:
                        # |= adds both names to the exclusion set.
                        excluded |= {'language', 'language_ietf'}
                    # Keep only the tags that were not deliberately changed. Start from comparable's tags, which already
                    # have any changed sound mark taken out: the app changes the mark and the title in one save.
                    tags = {k: v for k, v in comparable.get('tags', {}).items() if k.casefold() not in excluded}
                    # Put back what is left, or remove the key when nothing is left so both sides look alike.
                    if tags:
                        # Replace with the filtered tags.
                        comparable['tags'] = tags
                    # No tags remain.
                    else:
                        # pop with a default avoids a KeyError when the stream had no tags.
                        comparable.pop('tags', None)
                    # On the "after" file, also prove each requested title was stored.
                    if verify_titles and stream['index'] in track_names:
                        # Lower-cased tag names so 'TITLE' and 'title' match.
                        written = {k.casefold(): v for k, v in stream.get('tags', {}).items()}
                        # MKV stores the title in 'title'; MP4 in the handler name.
                        key = 'title' if matroska else 'handler_name'
                        # The stored text must equal what was asked for.
                        if written.get(key) != track_names[stream['index']]:
                            # Plain sentence for the person.
                            raise ValueError('Track title readback failed.')
                # When property edits were requested, the disposition flags they change must be left out of the comparison.
                if track_properties:
                    # MKV: the flags named in the edits (intersection of sets); MP4: every flag the writer can change.
                    edited_flags = set(updates) & MKV_EDITABLE_FLAGS.keys() if matroska else {
                        'default', 'original', 'descriptions', 'visual_impaired', 'dub', 'forced', 'hearing_impaired'
                    }
                    # Rebuild the disposition without those flags.
                    comparable['disposition'] = {k: v for k, v in stream.get('disposition', {}).items()
                                                 if k not in edited_flags}
                # Add this track to the list.
                tracks.append(comparable)
            # The list for comparison.
            return tracks
        # Expected tracks: the source's, minus the edited fields.
        expected = media(before)
        # A conversion step may turn FLAC audio into another codec, so FLAC tracks are not expected to be unchanged.
        if transform:
            # Drop them from the expectation.
            expected = [s for s in expected if s.get('codec_name') != 'flac']
        # Tracks must match (and titles must read back), and the chapters must be identical.
        if expected != media(after, verify_titles=True) or before.get('chapters') != after.get('chapters'):
            # Plain sentence for the person.
            raise ValueError('Track or chapter verification failed.')
        # More MP4-only proofs.
        if not matroska:
            # The fallback links and groups of the finished file.
            output_fallbacks, output_groups = mp4_fallbacks(target)
            # Source links, except those whose track a conversion removed (owner not in the output groups).
            expected_fallbacks = {owner: fallback for owner, fallback in source_fallbacks.items()
                                  if not transform or owner in output_groups}
            # Every track that is an owner or a target of a link.
            linked_tracks = set(expected_fallbacks) | set(expected_fallbacks.values())
            # When the person edited properties (including groups), the old links are not expected to stay, so the check is skipped.
            if not property_selectors and (
                    # The links must be identical, and every linked track keeps its alternate group.
                    output_fallbacks != expected_fallbacks or any(output_groups.get(track) != source_groups.get(track)
                                                                 for track in linked_tracks)):
                # Plain sentence for the person.
                raise ValueError('The audio fallback links or alternate groups changed during packaging.')
            # Read the Apple tags back from the finished file.
            tags = read_apple_tags(target)
            # hdvd is the iTunes "HD video" quality code; it must match the quality class. If the title was edited it must read back too (b'\xa9nam' is the title atom).
            if (tags.get(b'hdvd') != video_quality_code(record, resolution)
                    or ('title' in edited_fields and tags.get(b'\xa9nam') != record['title'])):
                # Plain sentence for the person.
                raise ValueError('Apple tag or cover readback failed.')
            # A new or cleared EIDR must read back as asked (D-623).
            if 'eidr' in record.get('ids', {}) and tags.get('MeedyaMeta:EIDRId', '') != record['ids']['eidr']:
                raise ValueError('Apple tag or cover readback failed.')
            # Compare the cover pictures of the source and the result with the chosen cover.
            verify_cover_pictures(source, target, chosen_cover, dropped_front=replacing or removing)
        # Caller only wants the media file, with no sidecars.
        if media_only:
            # The checks are over.
            steps.done()
            # A request to stop waits while the folder is made and the file moved in, so a stop cannot leave an empty folder.
            with job_control.unstoppable():
                # Create the output folder (refuses if it appeared meanwhile).
                output.mkdir()
                # Move the media file in; rename is cheap because both are on the same drive.
                target.rename(output / target.name)
            # Report the video size.
            return resolution
        # The sidecars are the next step.
        steps.next()
        # The NFO is named after the media file, e.g. "Film.nfo".
        filename_nfo = target.stem + '.nfo'
        # Names written so far, for the manifest (no generic "movie.nfo": it clashes when films share a folder, D-616). With the
        # switch off nothing is written, so an .nfo already beside the video is left as it is (D-622).
        nfo_names = []
        if save_nfo_choice(save_nfo):
            (staging / filename_nfo).write_bytes(nfo(record))
            nfo_names.append(filename_nfo)
        # The pictures this package holds, under their staged names (the final names are given when the files are placed).
        pictures = pictures_to_write(art, record, video_named)
        # Write every picture into the package (names were validated above, so they cannot contain a path).
        for name, contents in pictures.items():
            (staging / name).write_bytes(contents)
        # Synology Video Station sidecar, named "<media file>.vsmeta".
        synology = target.name + '.vsmeta'
        # Write its bytes (embeds the JPEG poster when there is one).
        (staging / synology).write_bytes(vsmeta(record, art))
        # The Plex match hint (None for a movie).
        matching = plex_hint(record, target.name)
        # Only episodes have one.
        if matching:
            # Hidden file name; Plex reads it from the folder.
            (staging / '.plexmatch').write_text(matching, encoding='utf-8')
        # Optional trick-play (scrubbing preview) images, written to "<name>.trickplay" using the finished file's probe result.
        # The trickplay preview is a step of its own when it is asked for.
        if preview:
            # Name it and give it its share of the bar.
            steps.next()
        # Run the preview step when asked for, otherwise no preview.
        preview_info = preview(target, staging / (target.stem + '.trickplay'), after) if preview else None
        # The manifest records what the package holds so later tools can check it.
        manifest = {'schema_version': 1, 'media': target.name, 'metadata': record,
                    'video': resolution, 'artwork': sorted(pictures), 'nfo_aliases': nfo_names, 'vsmeta': synology}
        # Layout facts (fast-start, index offset) exist for MP4 only.
        if not matroska:
            # movie_layout raises for fragmented MP4.
            manifest['mp4_layout'] = movie_layout(target)
        # Name the Plex file only when it was written.
        if matching:
            # Relative file name.
            manifest['plexmatch'] = '.plexmatch'
        # Likewise for trick-play.
        if preview_info:
            # Whatever description the preview step returned.
            manifest['trickplay'] = preview_info
        # ensure_ascii=False keeps real characters (accents) readable; indent=2 for people; trailing newline for editors. The file is written as UTF-8 explicitly, whatever the platform default is.
        (staging / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        # The original subtitle files go in as "<video name>.<language>.<ending>", straight beside the video (D-554). The working folder
        # (text-recognition drafts, review files, its own manifest) is not copied: it is for the job only.
        if subtitle_sidecars and Path(subtitle_sidecars).is_dir():
            # Copy each original under its final name.
            subtitle_names = subtitle_files.stage(subtitle_sidecars, staging, target.name)
            # Record them in the package manifest, so later tools know the files belong to the video.
            if subtitle_names:
                # Rewrite the manifest with the list added.
                manifest['subtitle_files'] = subtitle_names
                (staging / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        # A package in its own folder gets its final names here; a flat one is named by publish_flat_package.
        if not flat:
            renamed = {name: final_picture_name(name, target.stem) for name in pictures}
            for name, final in renamed.items():
                if final != name:
                    (staging / name).rename(staging / final)
            manifest['artwork'] = sorted(set(renamed.values()))
            # Checksums, as for a flat publish (D-619).
            manifest['artwork_sha256'] = {name: file_digest(staging / name) for name in manifest['artwork']}
            (staging / (target.stem + MANIFEST_SUFFIX)).write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
            (staging / 'manifest.json').unlink()
        # Every check of the package is over; the bar stands at the end of its share.
        steps.done()
        # Reserve the output directory without ever replacing existing files.
        # A request to stop waits while the finished folder is put in place. Inside: mkdir() without exist_ok fails when the
        # folder already exists, so nothing is replaced; then each finished item is moved in with a same-drive rename.
        with job_control.unstoppable():
            output.mkdir()  # Make the package folder: mkdir (without exist_ok) fails if it exists, so nothing is replaced.
            # Move each finished item into the output folder.
            for item in staging.iterdir():
                # rename is a same-drive move, so each item appears whole.
                item.rename(output / item.name)
    # The staging folder is removed by the with-statement; report the video size.
    return resolution


# publish_sidecar(staged, destination): put a small package file in place WITHOUT ever taking it out of the package (D-399).
# A hard link is used when the drive has them. On a drive without hard links the file is COPIED (never moved), so the staged
# package stays whole and an undo or a kept "(not published)" folder still holds every file. Never replaces an existing name:
# FileExistsError is raised, as publish_file does. A half-written copy is removed again.
def publish_sidecar(staged, destination):
    # The cheap way first: a second name for the same data.
    try:
        # Link it.
        os.link(staged, destination)
        # Done.
        return
    # Inspect why it failed.
    except OSError as error:
        # Anything but "this drive has no hard links" (a name already taken, no room) is a real problem.
        if error.errno not in NO_HARD_LINKS:
            # Keep the original error.
            raise
    # 'xb' creates the name and fails with FileExistsError if it exists, so nothing is ever replaced.
    with Path(staged).open('rb') as source, Path(destination).open('xb') as copy:
        # Copy the bytes; a failure leaves a partial file that is removed below.
        try:
            # In pieces, so a large file is not held in memory.
            shutil.copyfileobj(source, copy)
        # Any failure, including a request to stop.
        except BaseException:
            # Close first so the name can be removed.
            copy.close()
            # Remove the half-written copy; the staged file was never touched.
            Path(destination).unlink()
            # Report the original problem.
            raise
    # Keep the times and permissions of the original, as copy2 does. A drive that refuses this (a network share) still has the
    # whole file, so the refusal must not fail the publish or leave a finished file looking unpublished.
    try:
        # Copy the times and permissions.
        shutil.copystat(staged, destination)
    # A refusal to set them is not a failure of the copy.
    except OSError:
        # Carry on with the copy as it is.
        pass


# keep_unpublished_package(package, parent, stem): when publishing failed, keep the checked package beside the destination (D-395)
# in a folder "<stem> (not published)" (numbered when that name is taken) and put `.plexignore` and `.ignore` files into it, so
# Plex, Jellyfin and Synology do not list the second copy of the media as a duplicate (D-399). Returns the folder's path.
# Raises OSError when the folder cannot be moved; the caller then leaves everything where it is. A failure to write an ignore file
# never undoes the move: the package is kept either way, and the list of names that could not be written is returned as well.
def keep_unpublished_package(package, parent, stem):
    # The first name beside the destination that is not used yet.
    saved = Path(parent) / f'{stem} (not published)'
    # Add a number when that is taken.
    number = 2
    # Find a free name (a broken link counts as taken).
    while os.path.lexists(saved):
        # Next number.
        saved = Path(parent) / f'{stem} (not published) {number}'
        # Count up.
        number += 1
    # One rename (same drive), so the checked work survives the working folder's removal.
    Path(package).rename(saved)
    # The ignore files that could not be written.
    failed = []
    # Plex reads .plexignore, Jellyfin and others read .ignore; "*" means everything in the folder.
    for name in ('.plexignore', '.ignore'):
        # A failure is reported, never raised.
        try:
            # Written new: never over a file that is already in the package.
            with (saved / name).open('x', encoding='utf-8') as handle:
                # The pattern that skips every file and sub-folder.
                handle.write('*\n')
        # Could not write it.
        except OSError:
            # Remember it for the Run Log.
            failed.append(name)
    # Where it is, and what could not be written.
    return saved, failed


# VIDEO_ENDINGS: file endings counted as "a video" when deciding whether a shared folder holds only one title (D-555).
VIDEO_ENDINGS = ('.mkv', '.mp4', '.m4v', '.mov', '.avi', '.ts', '.m2ts', '.mts', '.webm', '.wmv', '.mpg', '.mpeg', '.flv', '.ogv', '.iso',
                 '.vob', '.3gp', '.mk3d', '.divx', '.rmvb', '.m2v', '.mxf', '.asf')


# holds_other_titles(output, stem, media_name): whether a folder holds another title's video, directly or in a sub-folder (a library root
# of several titles). The same film under another ending is this title. Hidden folders (this run's own working folder ".meedya-job-...")
# are not other titles. An unreadable folder counts as True, so nothing is ever replaced or removed on a guess. Never raises.
def holds_other_titles(output, stem, media_name):
    try:
        names = os.listdir(output)
    except OSError:
        return True
    if any(name.lower().endswith(VIDEO_ENDINGS) and name != media_name and Path(name).stem != stem and not (output / name).is_dir() for name in names):
        return True
    return any(holds_videos(output / name) for name in names if not name.startswith('.') and (output / name).is_dir() and not (output / name).is_symlink())


# folder_is_one_title(output, stem, media_name, record): whether "folder.jpg" may be written, because the folder belongs to one title or one
# season (D-616): this is the only video there; or, for a film, the folder's name holds a year in brackets and every video's name starts
# with it (versions of one film); or, for an episode, the folder is this season's folder.
def folder_is_one_title(output, stem, media_name, record):
    if not holds_other_titles(output, stem, media_name):
        return True
    if record.get('type') == 'episode':
        try:
            season = int(record.get('season'))
        except (TypeError, ValueError):
            return False
        return season_folder_name(output.name, season)
    if not re.search(r'\((?:19|20)[0-9]{2}\)', output.name):
        return False
    try:
        videos = [name for name in os.listdir(output) if name.lower().endswith(VIDEO_ENDINGS) and not (output / name).is_dir()]
    except OSError:
        return False
    return all(name.lower().startswith(output.name.lower()) for name in videos + [media_name])


# season_folder_name(name, season): whether a folder name says it is this season: "Season N" or "Series N" (with or without leading zeros,
# capitals ignored); "Specials" or "Season 0" / "Season 00" for season 0.
def season_folder_name(name, season):
    if season == 0 and name.strip().lower() == 'specials':
        return True
    found = re.fullmatch(r'(?:season|series) *([0-9]+)', name.strip(), re.IGNORECASE)
    return bool(found) and int(found.group(1)) == season


# holds_videos(folder): whether a folder holds a video file directly inside it or in any folder below it (D-556). Input: a folder. Output: True
# or False. An unreadable folder counts as False. Never raises. Only a small number of levels is searched, so a huge tree costs little.
def holds_videos(folder, depth=3):
    # Too deep to look further.
    if depth <= 0:
        # Not found.
        return False
    # The entries.
    try:
        # List them.
        entries = list(os.scandir(folder))
    # Unreadable: no evidence.
    except OSError:
        # Not found.
        return False
    # Each entry in turn.
    for entry in entries:
        # A video by its ending.
        if entry.name.lower().endswith(VIDEO_ENDINGS) and not entry.is_dir(follow_symlinks=False):
            # Found.
            return True
    # Then the folders below (never through a link).
    for entry in entries:
        # A real folder.
        if entry.is_dir(follow_symlinks=False) and holds_videos(entry.path, depth - 1):
            # Found.
            return True
    # None.
    return False


# earlier_subtitle_names(output, stem): the subtitle file names this title's EARLIER packages saved beside the video, taken from its earlier
# manifests (the plain manifest.json when it names this title, and "<stem>.manifest.json"). Only a file named there is the title's own and may be
# replaced (D-555). Input: the folder and the media name without its ending. Output: a set of names (empty when nothing is known). Never raises.
def earlier_subtitle_names(output, stem):
    # The names found.
    found = set()
    # The two places an earlier manifest can be.
    for file_name in ('manifest.json', f'{stem}.manifest.json'):
        # A plain file only.
        path = output / file_name
        # Not there, or a link: nothing.
        if not path.is_file() or path.is_symlink():
            # Next file.
            continue
        # A damaged manifest lists nothing.
        try:
            # Its data.
            data = json.loads(path.read_text(encoding='utf-8'))
            # It must be about this title.
            if isinstance(data, dict) and isinstance(data.get('media'), str) and Path(data['media']).stem == stem:
                # The subtitle files it lists.
                found.update(name for name in data.get('subtitle_files', []) if isinstance(name, str))
        # Not readable.
        except (OSError, ValueError, AttributeError):
            # Lists nothing.
            pass
    # The names.
    return found


# earlier_manifests(output, stem): the data of this title's earlier manifests: "<stem>.manifest.json" and the plain "manifest.json"
# (builds 105 to 115), each only when it is a plain file that names this media file. Output: a dict of file name -> data. Never raises.
def earlier_manifests(output, stem):
    found = {}
    for file_name in ('manifest.json', stem + MANIFEST_SUFFIX):
        path = output / file_name
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get('media'), str) and Path(data['media']).stem == stem:
            found[file_name] = data
    return found


# listed_files(data): the picture and match-hint names one manifest says it saved.
def listed_files(data):
    names = data.get('artwork', [])
    names = {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()
    if isinstance(data.get('plexmatch'), str):
        names.add(data['plexmatch'])
    return names


# file_digest(path): the SHA-256 of a file's bytes, or None when it cannot be read. https://docs.python.org/3/library/hashlib.html
def file_digest(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


# same_bytes(first, second): True or False, or None when either file cannot be read (the save then leaves the file alone).
def same_bytes(first, second):
    try:
        return filecmp.cmp(first, second, shallow=False)
    except OSError:
        return None


# size_on_disk(path): the (width, height) of a picture file, or None when it cannot be read or understood.
def size_on_disk(path):
    try:
        return picture_size(Path(path).read_bytes())
    except OSError:
        return None


# has_more_pixels(old, new): True only when both pictures' sizes are known and the file `old` has more pixels than the file `new`.
def has_more_pixels(old, new):
    first, second = size_on_disk(old), size_on_disk(new)
    return bool(first and second and first[0] * first[1] > second[0] * second[1])


# has_picture(target): whether a picture is already there under this name with any picture ending.
def has_picture(target):
    return any(os.path.lexists(target.with_suffix('.' + ending)) for ending in ('jpg', 'jpeg', 'png', 'webp'))


# recorded_digests(manifests): the checksums the manifests recorded for the pictures they saved: name -> set of SHA-256 texts.
def recorded_digests(manifests):
    found = {}
    for data in manifests.values():
        records = data.get('artwork_sha256')
        for name, digest in records.items() if isinstance(records, dict) else ():
            if isinstance(digest, str):
                found.setdefault(name, set()).add(digest)
    return found


# proven_pictures(output, manifests, staged): the listed pictures that are really the app's own AND unchanged (D-619). A listing alone is
# not proof: builds 105 to 115 also listed pictures they had only kept. Inputs: the folder, this title's earlier manifests, the checksums
# of the pictures this run saves. A name with a recorded checksum counts only while the file still matches it. A manifest from before
# checksums were recorded counts a name only when it says it replaced that picture, or the file holds the same bytes as one saved now.
# Output: a set of names ("../name" for a season poster in the show's folder). Never raises.
def proven_pictures(output, manifests, staged):
    records = recorded_digests(manifests)
    checksummed = any(isinstance(data.get('artwork_sha256'), dict) for data in manifests.values())
    proven = set()
    for data in manifests.values():
        season = data.get('season_artwork')
        names = listed_files(data) | {name for name in season if isinstance(name, str)} if isinstance(season, list) else listed_files(data)
        replaced = data.get('replaced_artwork')
        replaced = replaced if isinstance(replaced, list) and not checksummed else []
        for name in names:
            digest = file_digest(output.parent / name[3:] if name.startswith('../') else output / name)
            if digest is None:
                continue
            if name in records:
                if digest in records[name]:
                    proven.add(name)
            elif digest in staged or name in replaced:
                proven.add(name)
    return proven


# show_key(text): a show or folder name reduced to its letters and digits, without a year, "[...]" or "{...}", so the two can be compared.
def show_key(text):
    text = re.sub(r'\([0-9]{4}\)|\[[^\]]*\]|\{[^}]*\}', ' ', str(text))
    return ''.join(letter for letter in text.casefold() if letter.isalnum())


# season_poster_targets(output, record, ending, video_named): where a season's poster is saved (D-616). Inputs: the episode's folder, the
# metadata record, the picture's ending (".jpg" or ".png") and whether to add the names Plex and Infuse look for. Output: a list of
# (folder, file name). The series folder is used only when we are sure of it: the output folder's name says it is this season and its
# parent is a real folder named after the show. Kodi, Jellyfin and Emby read "seasonNN-poster" there; Plex reads "SeasonNN" in the season
# folder; Infuse reads "<season folder's name>-poster" in the series folder (nothing for specials). Otherwise only "seasonNN-poster" beside
# the episode. Two names that differ only in capitals are one name on many drives, so only one is written.
def season_poster_targets(output, record, ending, video_named):
    season = int(record['season'])
    role = f'season{season:02d}-poster' if season else 'season-specials-poster'
    parent = output.parent
    if not (season_folder_name(output.name, season) and parent != output and parent.is_dir() and not parent.is_symlink()
            and show_key(record.get('show', '')) and show_key(parent.name) == show_key(record.get('show', ''))):
        return [(output, role + ending)]
    targets = [(parent, role + ending)]
    if video_named and season:
        targets += [(output, f'Season{season:02d}{ending}'), (parent, f'{output.name}-poster{ending}')]
    elif video_named:
        targets.append((output, role + ending))
    unique = {}
    for folder, name in targets:
        unique.setdefault((folder, name.lower()), (folder, name))
    return list(unique.values())


# SUBTITLE_NAME_PATTERN: the part of a subtitle file name of ours after "<stem>.": language code, optional number, optional crop-adjusted or
# sing-along marker, ending.
SUBTITLE_NAME_PATTERN = re.compile(r'^(?P<code>[A-Za-z0-9_-]+)(?:\.(?P<num>\d+))?(?P<mid>\.crop-adjusted|\.singalong-notes|\.singalong)?\.(?P<end>[A-Za-z0-9]+)$')


# subtitle_slot(stem, name): which track slot an original-subtitle file name stands for (D-556). Inputs: the media name without its ending and a
# file name. Output: (language code in lower case, number, kind) or None when the name is not one of ours. "Film.en.sup" and "Film.en.mks"
# share the slot ("en", 1, ""); "Film.en.2.sup" is ("en", 2, ""). A sing-along file has its own slot per kind ("en", 1, ".singalong.ass"),
# so publishing only "Film.en.sup" never sends an earlier sing-along file to the Trash (#768).
def subtitle_slot(stem, name):
    # Only names of this title.
    if not name.startswith(stem + '.'):
        # Not ours.
        return None
    # Split.
    found = SUBTITLE_NAME_PATTERN.match(name[len(stem) + 1:])
    # Not a name we made.
    if not found:
        # No slot.
        return None
    # Only a sing-along file is its own kind; every other ending of a track is one and the same track.
    kind = found.group('mid') + '.' + found.group('end') if (found.group('mid') or '').startswith('.singalong') else ''
    # The slot.
    return (found.group('code').lower(), int(found.group('num') or 1), kind)


# plan_subtitle_names(staging, output, stem, listed_before): decide the final name of each staged original-subtitle file (D-555, which refines
# D-554). A file of that name already in the folder that this title's earlier manifest lists is this title's own and is replaced by the caller.
# A file that is NOT listed there may be the person's own, so it is never replaced: when it holds the same bytes the staged one is not published
# (it is already there), otherwise the whole track (its .idx and .sub pair too) takes the next free number ("Film.en.2.sup") and BOTH files stay.
# Inputs: the staging folder, the destination folder, the media name without its ending, the set from earlier_subtitle_names. Output:
# (final, skip, renumbered): final maps staged name to final name, skip is the set of staged names not published because the same file is
# there, renumbered the list of new names that were numbered because another file was in the way.
def plan_subtitle_names(staging, output, stem, listed_before):
    # The staged subtitle names, found by the manifest the package wrote.
    try:
        # The list.
        staged_names = [name for name in json.loads((staging / 'manifest.json').read_text(encoding='utf-8')).get('subtitle_files', []) if isinstance(name, str)]
    # No usable manifest: nothing to plan.
    except (OSError, ValueError, AttributeError):
        # Nothing.
        return {}, set(), []
    # Names in the folder, in lower case, so capitals never hide a clash on a drive that ignores them.
    try:
        # The listing.
        present = {name.lower() for name in os.listdir(output)}
    # An unreadable folder: nothing is in the way as far as we can tell.
    except OSError:
        # Empty.
        present = set()
    # Pattern of the part after "<stem>.": code, optional number, optional crop-adjusted marker, ending.
    pattern = SUBTITLE_NAME_PATTERN
    # Staged names grouped by track: (code lower case, number).
    groups = {}
    # Names that do not fit the pattern are kept as they are.
    final = {name: name for name in staged_names}
    # Group the rest.
    for name in staged_names:
        # Only names of this title.
        if not name.startswith(stem + '.'):
            # Kept as it is.
            continue
        # Split.
        found = pattern.match(name[len(stem) + 1:])
        # Not a name we made.
        if not found:
            # Kept as it is.
            continue
        # The track's key.
        groups.setdefault((found.group('code').lower(), int(found.group('num') or 1)), []).append((name, found))
    # Names every staged group will use (so two groups never meet).
    used = {name.lower() for name in staged_names}
    # Staged names not published, and names made by numbering.
    skip, renumbered = set(), []
    # One track at a time.
    for (code, number), members in sorted(groups.items()):
        # Names of this track that are in the way: there, not this title's own earlier file.
        # A notes file never counts: a different one is kept and ours is left out (below), so it cannot number a track (D-619).
        in_the_way = [name for name, _ in members if os.path.lexists(output / name) and name not in listed_before
                      and not name.endswith(subtitle_files.NOTES)]
        # Nothing in the way.
        if not in_the_way:
            # Next track.
            continue
        # The same bytes already there for every file that is in the way: those are saved already.
        same = all(os.path.lexists(output / name) and (output / name).is_file() and not (output / name).is_symlink()
                   and subtitle_files.same_content(staging / name, output / name) for name, _ in members if name in in_the_way)
        # Only those are left out; the rest of the track (for example new sing-along files beside an identical ".sup") keeps its number.
        if same:
            # Not published again.
            skip.update(in_the_way)
            # Next track.
            continue
        # The names this track would have under a given number (a small helper: same code, number, middle part and ending).
        def numbered(value):
            # One new name per staged file of the track.
            return {name: f'{stem}.{found.group("code")}.{value}{found.group("mid") or ""}.{found.group("end")}' for name, found in members}
        # Go through the numbers already in use: a whole group there with the same content as this track is this track's copy from an earlier run (D-557).
        value, hit = number + 1, None
        # Only numbers that exist in the folder.
        while any(new.lower() in present for new in numbered(value).values()):
            # The names with this number.
            trial = numbered(value)
            # Same bytes for every member, no staged file claims a name, and all are plain files.
            if not any(new.lower() in used for new in trial.values()) and all((output / new).is_file() and not (output / new).is_symlink() and subtitle_files.same_content(staging / name, output / new) for name, new in trial.items() if not name.endswith(subtitle_files.NOTES)):
                # Found the copy.
                hit = trial
                break
            # Next number.
            value += 1
        # A matching copy that no manifest lists (a person's, or an earlier run's whose manifest is not here): already saved, not published again.
        if hit and not all(new in listed_before for new in hit.values()):
            # Skip all the members.
            skip.update(name for name, _ in members)
            # Next track.
            continue
        # A matching copy this title's earlier manifest lists: keep its number so the same track keeps the same name.
        if hit:
            # Publish to that number.
            final.update(hit)
            # Those names are used.
            used.update(new.lower() for new in hit.values())
            # Reported.
            renumbered.extend(hit.values())
            # Next track.
            continue
        # The next free number for the whole track.
        candidate = number + 1
        # Count up until none of the track's names is taken.
        while True:
            # The names with this number.
            trial = {name: f'{stem}.{found.group("code")}.{candidate}{found.group("mid") or ""}.{found.group("end")}' for name, found in members}
            # One of our own earlier numbered files (listed in the earlier manifest) is reused, so the same track keeps its number run after run.
            if all(new in listed_before for new in trial.values()) and not any(new.lower() in used for new in trial.values()):
                # Use it; the caller swaps it in whole.
                break
            # Free in the folder and not used by another staged file.
            if not any(new.lower() in present or new.lower() in used for new in trial.values()):
                # Use it.
                break
            # Try the next number.
            candidate += 1
        # Record the new names.
        final.update(trial)
        # They are used now.
        used.update(new.lower() for new in trial.values())
        # And reported.
        renumbered.extend(trial.values())
    # A notes file under a name already taken by a file that is not this title's own: ours is not published.
    skip.update(name for name in staged_names if name.endswith(subtitle_files.NOTES) and final[name] not in listed_before
                and os.path.lexists(output / final[name]))
    # The three results.
    return final, skip, renumbered


# retired_names(output, stem, media_name, saved): the files earlier builds saved for this title under names no longer used that may now
# go to the Trash (D-616). Nothing is ever retired unless an earlier manifest of this title lists it and its replacement is saved.
# (1) The plain pictures and "manifest.json" of builds 105 to 115 need ALL of: the plain manifest names this media file, lists the file
#     (the manifest itself need not), the replacement was saved this run, and no other title's video is in the folder.
# (2) "<stem>-backdrop", "<stem>-logo", "<stem>-folder" and "<stem>.plexmatch": listed by this title's manifest and, for pictures, the
#     replacement saved.
# (3) "<stem>.<ending>": listed, not wanted by this run (the setting is off), and the "-poster" or "-thumb" picture saved.
# A picture also has to be PROVEN the app's own and unchanged (proven_pictures, D-619), and it is not retired when it has more pixels
# than its replacement. Anything else is KEPT and, when it looks like ours, named in the Run Log. A name the folder does not hold under
# exactly that spelling is ignored. Inputs: the folder, the media name without its ending, the media file name, the files this run saves
# or finds already there (name -> a file holding what will be under that name), the proven names. Output: (retire, keep): lists of names.
def retired_names(output, stem, media_name, saved, proven):
    try:
        present = set(os.listdir(output))
    except OSError:
        return [], []
    manifests = earlier_manifests(output, stem)
    listed = set().union(*(listed_files(data) for data in manifests.values())) if manifests else set()
    plain_listed = listed_files(manifests['manifest.json']) if 'manifest.json' in manifests else set()
    retire, keep = [], []
    endings = ('jpg', 'jpeg', 'png', 'webp')

    def here(name):
        return name in present and name not in saved and (output / name).is_file() and not (output / name).is_symlink()

    def saved_as(*bases):
        return [saved[f'{base}.{ending}'] for base in bases for ending in endings if f'{base}.{ending}' in saved]

    # A picture goes only when it is proven ours, a replacement is saved and no replacement is smaller than it.
    def may_go(name, replacements):
        return name in proven and bool(replacements) and not any(has_more_pixels(output / name, new) for new in replacements)

    # (1) Builds 105 to 115: plain names.
    alone = not holds_other_titles(output, stem, media_name)
    for role, replacements in (('poster', ('-poster', '-thumb')), ('fanart', ('-fanart',)), ('backdrop', ('-fanart',)),
                               ('landscape', ('-landscape',)), ('clearlogo', ('-clearlogo',)), ('logo', ('-clearlogo',))):
        for ending in endings:
            name = f'{role}.{ending}'
            if here(name) and name in plain_listed:
                if alone and may_go(name, saved_as(*(stem + suffix for suffix in replacements))):
                    retire.append(name)
                else:
                    keep.append(name)
    if here('manifest.json') and 'manifest.json' in manifests:
        if alone and stem + MANIFEST_SUFFIX in saved:
            retire.append('manifest.json')
        else:
            keep.append('manifest.json')
    # (2) Media-named copies that are no longer made.
    for suffix, replacement in (('-backdrop', stem + '-fanart'), ('-logo', stem + '-clearlogo'), ('-folder', 'folder')):
        for ending in endings:
            name = f'{stem}{suffix}.{ending}'
            if here(name):
                (retire if may_go(name, saved_as(replacement)) else keep).append(name)
    name = stem + '.plexmatch'
    if here(name):
        (retire if name in listed else keep).append(name)
    # (3) The copy named exactly after the video, when this run no longer wants it.
    for ending in endings:
        name = f'{stem}.{ending}'
        if here(name) and name in listed:
            (retire if may_go(name, saved_as(stem + '-poster', stem + '-thumb')) else keep).append(name)
    return retire, keep


# publish_flat_package(staging, output, media_name, publish_media=None): publish a finished package's files straight into a
# shared folder (no sub-folder), without overwriting anything that belongs to another title.
# Publish staged files without overwriting another title's media or artwork.
# staging is the folder made by package(); output the destination folder; media_name the media file's name; publish_media an
# optional callable that places the media file (default: publish_file). Files that would clash are renamed with the media's stem.
# A shared .plexmatch file is merged by adding only the new lines. If anything fails, everything published so far is removed and the error re-raised.
# This media file's OWN sidecars from an earlier run (names starting "<stem>." or "<stem>-", including the "<stem>.trickplay" folder
# and the manifest) are replaced by the new ones (D-395): each old one is kept aside until everything has succeeded and then handed to
# trash (a callable taking one path, for example the system Trash), and on any failure every old one is put back exactly as it was.
# Errors: FileExistsError or OSError from publishing, ValueError if the shared Plex file changed meanwhile. Side effects: writes into output.
def publish_flat_package(staging, output, media_name, publish_media=None, note=None, replace_roles=(), trash=None, video_named=None):
    """Publish staged files without overwriting another title's media or artwork."""
    # Season pictures (season39-poster.jpg, season-specials-poster.png) belong to the whole season, so they keep their bare
    # name (D-375). A picture of that name already in the folder is kept, never replaced and never removed on an undo.
    season_art = re.compile(r'season(?:[0-9]{2,3}|-specials)-poster\.(?:jpg|png)')
    # Season pictures left alone because the folder already had one of that name (and no new lookup was done for it).
    kept = []
    # Pictures a new lookup replaces (D-376): names of the folder's pictures that are swapped for the new ones, and the old ones
    # kept because they have more pixels. `replace_roles` are the roles fetched by this run's lookup; each also covers its aliases.
    roles = set(replace_roles)
    # The other pictures made from the poster follow it.
    if 'poster' in roles:
        roles.update(('folder', 'thumb', 'videonamed'))
    # Final names of pictures to swap in whole (staged name -> final name).
    swaps = {}
    # Final names of old pictures kept because they have more pixels.
    kept_larger = []
    # This media file's own sidecar FOLDERS from an earlier run that the new ones replace (staged name -> final name), and the
    # names of every own file or folder replaced by this rule, for the Run Log (D-395).
    dir_swaps, earlier_run = {}, []
    # The media file name without extension, used as a prefix for files that would collide with other titles' files.
    stem = Path(media_name).stem
    # Paths published so far, so they can be removed if a later step fails.
    published = []
    # The manifest inside the staging folder.
    manifest_path = staging / 'manifest.json'
    # Read it, because file names inside it must be updated to the names actually used.
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    # Maps each staged file name to the name it will have in output.
    names = {}
    # Staged season pictures that were not published because the folder already had them.
    kept_names = {}
    # Pictures already in the folder that this title did not save, so they were kept (D-616).
    kept_theirs = []
    # The listed pictures that are still exactly what the app saved: only these are this title's own (D-616, D-619).
    listed_art = proven_pictures(output, earlier_manifests(output, stem),
                                 {file_digest(staging / name) for name in manifest['artwork']} - {None})
    # The checksums earlier saves recorded, carried into the new manifest so a picture the person changed stays known as changed.
    # A damaged manifest may hold something other than a name-to-checksum list there; it is passed over.
    earlier_records = {name: digest for data in earlier_manifests(output, stem).values() if isinstance(data.get('artwork_sha256'), dict)
                       for name, digest in data['artwork_sha256'].items()}
    # Set when a .plexmatch of another show or season is there, so this episode's hint is not saved.
    plex_left_out = False
    # Whether to also save the season poster under the names Plex and Infuse look for (the setting; on unless switched off).
    video_named = video_named_choice(video_named)
    # A season poster that goes into the show's own folder as well (D-616): staged name -> list of (folder, name). Such a picture is not
    # published by the ordinary steps below and is listed under "season_artwork", not "artwork".
    series_posters = {}
    record = manifest.get('metadata') or {}
    for staged in list(manifest['artwork']):
        if not season_art.fullmatch(staged):
            continue
        try:
            targets = season_poster_targets(output, record, '.' + staged.rsplit('.', 1)[1], video_named)
        except (KeyError, TypeError, ValueError):
            continue
        if any(folder != output for folder, _ in targets):
            series_posters[staged] = targets
            manifest['artwork'].remove(staged)
    season_kept, season_failed = [], []
    # Becomes (path, old bytes, merged bytes) when an existing .plexmatch is to be extended.
    plex_update = None
    # The subtitle files this title's earlier packages listed (its own, so replaceable), and where each staged subtitle file will go (D-555).
    listed_before = earlier_subtitle_names(output, stem)
    # Final names, the ones not published because the same file is there, and the ones numbered because another file was in the way.
    subtitle_final, subtitle_skip, subtitle_numbered = plan_subtitle_names(staging, output, stem, listed_before)
    # Decide the final name of each staged item.
    for item in staging.iterdir():
        # The media itself is published last, and a generic movie.nfo would clash with other movies' (the file-named NFO is enough).
        if item.name == media_name or (item.name == 'movie.nfo' and stem != 'movie') or item.name in series_posters:
            # Not in the list of names (a series-folder season poster is placed by its own step).
            continue
        # An original subtitle file (D-554): published under the name planned above; the person's own file of the same name is never replaced.
        if item.name in subtitle_final:
            # Already there with the same bytes: nothing to publish.
            if item.name in subtitle_skip:
                # Next item.
                continue
            # The planned name.
            name = subtitle_final[item.name]
            # This title's own earlier file (named in its earlier manifest) is swapped in whole; the old one goes to the Trash.
            if os.path.lexists(output / name) and name in listed_before and (output / name).is_file() and not (output / name).is_symlink():
                # Swap.
                swaps[item.name] = name
                # Named in the Run Log.
                earlier_run.append(name)
            # Published by the loop below.
            names[item.name] = name
            # Next item.
            continue
        # A picture, and the name it has beside the video (D-616). The manifest is "<name>.manifest.json".
        picture = item.name in manifest['artwork']
        if item == manifest_path:
            name = stem + MANIFEST_SUFFIX
        elif picture:
            name = final_picture_name(item.name, stem)
        else:
            name = item.name
        # A .plexmatch already in the output folder may belong to other episodes: merge instead of replace.
        if item.name == '.plexmatch' and os.path.lexists(output / name):
            # The existing file.
            target = output / name
            # Merge only into a plain file, never through a symlink.
            if target.is_file() and not target.is_symlink():
                # What is there now.
                previous = target.read_bytes()
                # What this package wants to add.
                incoming = item.read_bytes()
                # Split into lines, keeping each file's own text.
                old_lines, new_lines = previous.splitlines(), incoming.splitlines()
                # The header lines (title, season, tvdbid) are all lines except the per-episode "ep: " lines.
                old_headers = [line for line in old_lines if not line.startswith(b'ep: ')]
                # Same for the new file.
                new_headers = [line for line in new_lines if not line.startswith(b'ep: ')]
                # Merge only when the title and season lines (the first two) agree and one header set contains the other.
                if (old_headers[:2] == new_headers[:2]
                        and (set(old_headers).issubset(new_headers) or set(new_headers).issubset(old_headers))):
                    # Every line of the existing file stays exactly as it is, including the user's own lines and its
                    # line endings; only lines it does not have yet are added at the end (R9).
                    known = {line.strip() for line in old_lines}
                    # New lines not already present (compared without surrounding spaces).
                    additions = [line for line in new_lines if line.strip() not in known]
                    # Use the file's own line ending (Windows CR LF if it has one, otherwise LF).
                    newline = b'\r\n' if b'\r\n' in previous else b'\n'
                    # Start from the existing bytes.
                    merged = previous
                    # Only touch the file when there is something to add.
                    if additions:
                        # If the last line has no line ending, add one first so the new lines start on their own line.
                        if merged and not merged.endswith((b'\n', b'\r')):
                            # Append the line ending.
                            merged += newline
                        # dict.fromkeys removes duplicate lines but keeps order; join them and end with a line ending.
                        merged += newline.join(dict.fromkeys(additions)) + newline
                    # Record the update only when the content really changes.
                    if merged != previous:
                        # Applied later, after the other files are published.
                        plex_update = target, previous, merged
                    # The staged .plexmatch is handled; do not publish it as a file of its own.
                    continue
            # Not mergeable (different show or season, or not a plain file): Plex reads only the exact name ".plexmatch", so there is no
            # other name to give it. The existing file is left as it is (D-616).
            plex_left_out = True
            continue
        # The folder's own picture only where the folder belongs to one title or one season (D-616).
        if picture:
            role = item.name.rsplit('.', 1)[0]
            if role == 'folder' and not folder_is_one_title(output, stem, media_name, manifest.get('metadata') or {}):
                continue
            target = output / name
            if os.path.lexists(target):
                # A link or a folder is never replaced.
                if not target.is_file() or target.is_symlink():
                    kept_theirs.append(name)
                    continue
                # The same picture: nothing to do (listed again only when it was already this title's).
                same = same_bytes(item, target)
                if same:
                    kept_names[item.name] = name
                    continue
                # A picture that cannot be read is left alone, and the save goes on.
                if same is None:
                    kept_theirs.append(name)
                    continue
                ours, fetched = name in listed_art, role in roles
                season = bool(season_art.fullmatch(item.name))
                # Without a lookup a picture already there is never replaced (D-621, the owner's decision).
                if not fetched:
                    (kept if season else kept_theirs).append(name)
                    if season or ours:
                        kept_names[item.name] = name
                    continue
                # The folder's own picture is replaced only when the app saved it.
                if not ours and role == 'folder':
                    kept_theirs.append(name)
                    continue
                known = bool(size_on_disk(target) and size_on_disk(item))
                smaller = has_more_pixels(target, item)
                # A larger old picture stays; one that is not ours also stays when the sizes cannot be compared.
                if smaller or (not ours and not known):
                    if smaller:
                        kept_larger.append(name)
                    else:
                        kept_theirs.append(name)
                    kept_names[item.name] = name
                    continue
                # Replaced: swapped in whole, and the old one goes to the Trash (D-395, D-399).
                swaps[item.name] = name
                earlier_run.append(name)
            # Without a lookup only a missing picture is added: one of another file type under the same name counts as there (D-621).
            elif role not in roles and has_picture(target):
                continue
            names[item.name] = name
            continue
        # This media file's own sidecar from an earlier run (D-395): the name starts with this file's stem, and what is there is a
        # plain file or a plain folder (never a link) of the same kind as the new one. The new one replaces it; the old one is kept
        # aside until the whole publish has worked. Another title's files and season pictures never match.
        if (name.startswith((stem + '.', stem + '-')) and not season_art.fullmatch(item.name) and os.path.lexists(output / name)
                and not (output / name).is_symlink() and (output / name).is_dir() == item.is_dir()
                and ((output / name).is_dir() or (output / name).is_file())):
            # A folder is moved aside and a new one made; a file is swapped in whole.
            (dir_swaps if item.is_dir() else swaps)[item.name] = name
            # Named in the Run Log.
            earlier_run.append(name)
            # Published by the swap below.
            names[item.name] = name
            # Next item.
            continue
        # A season picture already in the folder is kept as it is: it is not published again and an undo never touches it.
        if season_art.fullmatch(item.name) and os.path.lexists(output / name):
            # Remember it for the manifest and the notes.
            kept.append(name)
            # Still listed in the manifest under its bare name.
            kept_names[item.name] = name
            # Not published.
            continue
        # Remember the final name for this staged item.
        names[item.name] = name
    # Two staged files can end up with ONE final name (for example "fanart.jpg", which becomes "<name>-fanart.jpg", and a staged
    # "<name>-fanart.jpg" of its own). The name is published once: the file already named after the media wins, otherwise the
    # first by name. The other is dropped from the list but still counted as that final name, so the manifest stays right.
    same_name = []
    # Group the staged names by the final name they would get.
    by_final = {}
    # Every staged name that will be published.
    for staged_name, final_name in names.items():
        # Add it to its group. Capitals are ignored, as most Mac and Windows drives ignore them (a video called "Folder.mkv").
        by_final.setdefault(final_name.lower(), []).append(staged_name)
    # Only the groups with more than one file need a decision.
    for group in by_final.values():
        # One file: nothing to do.
        if len(group) < 2:
            # Next group.
            continue
        # The file named after the video first, then the one that already carries its final name, then the others in name order.
        group.sort(key=lambda staged_name: (not names[staged_name].startswith((stem + '.', stem + '-')),
                                            staged_name != names[staged_name], staged_name))
        final_name = names[group[0]]
        # The first is published; the rest are not.
        for dropped in group[1:]:
            # Not published again.
            del names[dropped]
            # Not swapped in either.
            swaps.pop(dropped, None)
            # Nor a folder swap.
            dir_swaps.pop(dropped, None)
            # Still listed in the manifest under the one name that is published.
            kept_names[dropped] = final_name
        # Named in the Run Log.
        same_name.append(final_name)
    # Old pictures of the same role and name but another file type (for example an old poster.png beside a new poster.jpg) are no longer used
    # (D-380). Only after a lookup (D-621): one proven ours and unchanged goes, and never one with more pixels than the new one.
    different_type, larger_twins = [], []
    for staged in manifest['artwork']:
        # The final name this run gives the picture, or the one it already has there.
        final = names.get(staged) or kept_names.get(staged)
        if not final or staged.rsplit('.', 1)[0] not in roles:
            continue
        # The file holding what will be under that name.
        new_file = staging / staged if staged in names else output / final
        # The final name split into its base and extension.
        base, _, extension = final.rpartition('.')
        # Every other picture type the app may have written earlier.
        for other in ('jpg', 'jpeg', 'png', 'webp'):
            # The old twin: a plain file (never a link), proven ours, and not a name this run publishes itself (#581).
            twin = f'{base}.{other}'
            if (other != extension.lower() and twin not in different_type + larger_twins and twin not in names.values()
                    and twin in listed_art and (output / twin).is_file() and not (output / twin).is_symlink()):
                (larger_twins if has_more_pixels(output / twin, new_file) else different_type).append(twin)
    # Files earlier builds saved under names no longer used (D-616). A replacement counts as there when this run publishes it or the
    # folder already holds it.
    saved_files = {name: output / name for name in kept_names.values()}
    saved_files.update({final: staging / staged for staged, final in names.items()})
    # Old names are tidied only after a lookup; without one nothing already there is touched (D-621).
    retired, retired_kept = retired_names(output, stem, media_name, saved_files, listed_art) if roles else ([], [])
    # A twin is handled by its own step, so it is not named twice.
    retired = [name for name in retired if name not in different_type]
    retired_kept = [name for name in retired_kept if name not in different_type + larger_twins]
    # The staged picture names, before they are rewritten, so only pictures are listed as replaced pictures.
    staged_art = set(manifest['artwork'])
    # Rewrite the manifest's file lists with the final names.
    # dict.fromkeys keeps the order and lists a name once, even when two staged pictures share a final name.
    # The manifest lists only files this app saved, now or earlier (D-616): a kept file that is not this title's own is never listed.
    saved_names = set(names.values())
    manifest['artwork'] = list(dict.fromkeys(
        name for name in (names.get(staged) or kept_names.get(staged) for staged in manifest['artwork'])
        if name and (name in saved_names or name in listed_art)))
    # The manifest lists the subtitle files under the names they really have (numbered ones). A file left as it was because the SAME file was
    # already there is not listed: it may be the person's own, and a later run must never send it to the Trash (D-556).
    made_subtitles = list(dict.fromkeys(subtitle_final.get(name, name) for name in manifest.get('subtitle_files', []) if name not in subtitle_skip))
    # Tracks (language and number) this run publishes a file for, and the names it publishes.
    made_slots = {subtitle_slot(stem, name) for name in made_subtitles} - {None}
    # Subtitle files this title's earlier package listed that are not made again. A file is sent to the Trash only when this run publishes a
    # REPLACEMENT for the same track under another name (another ending, say); one that is merely not made this time stays, because a job
    # whose source is the finished file (an MP4 cannot hold picture subtitles) makes none, and the file is still the only copy (D-556).
    old_subtitles, carried_subtitles = [], []
    # Each earlier name, in order.
    for name in sorted(listed_before):
        # Made again under the same name: nothing to decide.
        if name in made_subtitles or name in names.values():
            # Next.
            continue
        # Only a plain file of this title that is still there.
        if not (name.startswith(stem + '.') and '/' not in name and (output / name).is_file() and not (output / name).is_symlink()):
            # Gone or not a file we can touch: not listed again.
            continue
        # Replaced: this run publishes another file for the same track.
        if subtitle_slot(stem, name) in made_slots:
            # To the Trash, where it can be got back.
            old_subtitles.append(name)
        # Otherwise it stays and is listed again.
        else:
            # Kept.
            carried_subtitles.append(name)
    # The new manifest lists what this run made and what it kept.
    if made_subtitles or carried_subtitles or 'subtitle_files' in manifest:
        # Written back.
        manifest['subtitle_files'] = made_subtitles + carried_subtitles
    # Old misnamed season pictures from an earlier run of this media file (named in its earlier manifest) are not used any more.
    unused = []
    # The earlier manifests of this media file, if any: the plain manifest.json that names it, and an old "<stem>.manifest.json".
    for earlier_name in ('manifest.json', f'{stem}.manifest.json'):
        # Read it only as a plain file.
        earlier = output / earlier_name
        # Not there or a link: next.
        if not earlier.is_file() or earlier.is_symlink():
            # Next file.
            continue
        # A damaged or odd manifest is ignored.
        try:
            # Its data.
            earlier_data = json.loads(earlier.read_text(encoding='utf-8'))
            # It must be about this title (another title's manifest lists another title's pictures).
            if earlier_data.get('media') and Path(earlier_data['media']).stem != stem:
                # Not ours.
                continue
            # Its artwork names.
            old_names = earlier_data.get('artwork', [])
        # Not readable: nothing to say.
        except (OSError, ValueError, AttributeError, TypeError):
            # No names.
            old_names = []
        # A name that is the media's prefix followed by a season picture name, and still exists.
        unused += [old for old in old_names if isinstance(old, str) and old.startswith(stem + '-')
                   and season_art.fullmatch(old[len(stem) + 1:]) and (output / old).is_file() and old not in unused]
    # Add the old different-type pictures (named once, never deleted).
    unused = unused + [old for old in different_type if old not in unused]
    # Say what was replaced and what was kept in the saved manifest.
    if any(old in staged_art for old in swaps):
        # The names that are swapped for new pictures.
        manifest['replaced_artwork'] = sorted(name for old, name in swaps.items() if old in staged_art)
    # Old pictures kept because they have more pixels.
    if kept_larger:
        # The names.
        manifest['kept_larger_artwork'] = list(kept_larger)
    # Old leftovers that are no longer used (never deleted).
    if unused:
        # The names.
        manifest['unused_old_artwork'] = unused
    # Say in the saved manifest which season pictures were already there and so were kept.
    if kept:
        # The names, for any later tool.
        manifest['kept_existing_artwork'] = list(kept)
    # NFO files not published (generic movie.nfo) are dropped from the list.
    manifest['nfo_aliases'] = [names[name] for name in manifest['nfo_aliases'] if name in names]
    # No hint was saved for this episode: the manifest does not claim one.
    if plex_left_out:
        manifest.pop('plexmatch', None)
    # A hidden name in `folder` that nothing uses yet (so an earlier run's kept copy is never overwritten).
    def free_hidden_name(folder, base):
        # The plain name first, then numbered ones.
        candidate, number = folder / base, 2
        # Count up until the name is free (a broken link counts as taken).
        while os.path.lexists(candidate):
            # Next number.
            candidate = folder / f'{base}-{number}'
            # Count.
            number += 1
        # The free name.
        return candidate
    # Replaced pictures (path, backup of the old one) and temporary new files, for an undo.
    swapped, pending_names = [], []
    # Old sidecar folders moved aside (path, hidden name beside it), and the hidden name used for each.
    moved_aside = []
    # From here on, any failure undoes what was published.
    try:
        # The season posters of a season folder inside the show's folder (D-616), first, so the manifest can list what was really saved.
        saved_posters = []
        # A video named like a season poster ("Season01.mkv") keeps its own picture under that name.
        taken_names = {name.lower() for name in names.values()}
        for staged, targets in series_posters.items():
            item = staging / staged
            for folder, name in targets:
                if folder == output and name.lower() in taken_names:
                    continue
                target = folder / name
                shown = name if folder == output else '../' + name
                if os.path.lexists(target):
                    plain = target.is_file() and not target.is_symlink()
                    same = same_bytes(item, target) if plain else False
                    if same:
                        if shown in listed_art:
                            saved_posters.append(shown)
                        continue
                    # In the season folder a lookup done now may replace it (D-376); in the show's folder nothing is ever replaced.
                    if folder == output and plain and same is not None and staged.rsplit('.', 1)[0] in roles:
                        if size_on_disk(target) and size_on_disk(item) and not has_more_pixels(target, item):
                            pending = target.with_name('.' + target.name + '.new')
                            pending_names.append(pending)
                            shutil.copyfile(item, pending)
                            backup = staging / f'.replaced-{len(swapped)}'
                            keep_copy(target, backup)
                            os.replace(pending, target)
                            swapped.append((target, backup))
                            earlier_run.append(target.name)
                            saved_posters.append(shown)
                            continue
                    season_kept.append(shown)
                    continue
                if staged.rsplit('.', 1)[0] not in roles and has_picture(target):
                    continue
                try:
                    publish_sidecar(item, target)
                except FileExistsError:
                    season_kept.append(shown)
                # A show folder that cannot be written to does not fail the job.
                except OSError:
                    if folder == output:
                        raise
                    season_failed.append(name)
                else:
                    published.append(target)
                    saved_posters.append(shown)
        if saved_posters:
            manifest['season_artwork'] = saved_posters
        # A checksum for each picture listed, so a later run can tell whether it is still the one saved (D-619).
        staged_for = {final: staging / staged for staged, final in names.items()}
        digests = {name: file_digest(staged_for.get(name, output / name)) for name in manifest['artwork']}
        for staged, targets in series_posters.items():
            for folder, name in targets:
                shown = name if folder == output else '../' + name
                if shown in saved_posters:
                    digests[shown] = file_digest(staging / staged)
        manifest['artwork_sha256'] = {**earlier_records, **{name: digest for name, digest in digests.items() if digest}}
        # Save the updated manifest back in staging, to be published with the rest.
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        # Publish every item under its final name.
        for old, name in names.items():
            # Source in staging and its destination in output.
            item, target = staging / old, output / name
            # An own sidecar folder from an earlier run (D-395): moved to a hidden name beside it, never deleted, then replaced.
            if old in dir_swaps:
                # The hidden name (kept in the same folder so the move is one rename).
                aside = free_hidden_name(output, f'.replaced-{staging.parent.name}-d{len(moved_aside)}')
                # Moved aside; nothing is deleted.
                os.rename(target, aside)
                # Remembered for an undo, and for the Trash once everything has worked.
                moved_aside.append((target, aside))
                # The new folder takes its place.
                target.mkdir()
                # Removed again if a later step fails.
                published.append(target)
                # Copy the contents in.
                shutil.copytree(item, target, dirs_exist_ok=True)
            # A sub-folder (such as subtitles or trick-play).
            elif item.is_dir():
                # mkdir without exist_ok refuses an existing folder, so another title's folder is not merged into.
                target.mkdir()
                # Recorded first so it is removed if the copy fails.
                published.append(target)
                # Copy the contents in (dirs_exist_ok because the folder was just created).
                shutil.copytree(item, target, dirs_exist_ok=True)
            # A picture this run's lookup replaces: written beside the old one, then swapped in whole.
            elif old in swaps:
                # The hidden new file beside the old one.
                pending = target.with_name('.' + target.name + '.new')
                # Remember it first so an undo removes it.
                pending_names.append(pending)
                # Full copy of the staged file.
                shutil.copyfile(item, pending)
                # The old file is kept under a second name in staging, for an undo.
                backup = staging / f'.replaced-{len(swapped)}'
                # Hard link or copy.
                keep_copy(target, backup)
                # One atomic step: the name holds either the old picture or the new one.
                os.replace(pending, target)
                # Remembered for an undo.
                swapped.append((target, backup))
            # A plain file.
            else:
                # Link into place, or COPY on a drive without hard links, so the staged package stays whole (D-399).
                try:
                    publish_sidecar(item, target)
                # A season picture that appeared a moment ago is kept too; any other clash is an error.
                except FileExistsError as clash:
                    # Anything but a season picture is a real clash: say in plain words which file, and keep the original error attached.
                    if not season_art.fullmatch(old):
                        # The message is shown to the person, so it names the file and says what it means.
                        raise FileExistsError(clash.errno, f'The destination folder already has a file named "{name}" that does not '
                                              'belong to this title, so it was not replaced and the package was not published') from clash
                    # Kept, and never in `published`.
                    kept.append(name)
                # Published by this run: remember it for a possible undo.
                else:
                    published.append(target)
        # Extend the shared .plexmatch last of the sidecars.
        if plex_update:
            # What was decided earlier.
            target, previous, merged = plex_update
            # Refuse if somebody changed or replaced the file since it was read.
            if target.is_symlink() or target.read_bytes() != previous:
                # Plain sentence for the person.
                raise ValueError('The shared Plex match file changed during publication.')
            # The merged text is written beside first, then swapped in atomically.
            pending = staging / '.plexmatch-pending'
            # Write the merged bytes.
            pending.write_bytes(merged)
            # Where the old version is kept in case the rest fails.
            backup = staging / '.plexmatch-backup'
            # Hard link or copy of the current file.
            keep_copy(target, backup)
            # os.replace swaps the file in one atomic step.
            os.replace(pending, target)
        # The media file is published last, so a package without media is never visible.
        media = staging / media_name
        # The caller may supply its own placement (for example one that also records the file).
        if publish_media:
            # Use it.
            publish_media(media)
        # Default placement.
        else:
            # Link or move without replacing.
            publish_file(media, output / media_name)
        # The media is in place, so the publish has worked: a log line that cannot be written must never undo it (D-399).
        def say(text):
            # Try the caller's note.
            try:
                # The Run Log line.
                note(text)
            # Only a log line failed.
            except Exception:
                # Nothing more to do.
                pass
        # Say what was replaced, kept or no longer used (the Run Log lines, when the caller gave one).
        if note and earlier_run:
            # Names only, each once.
            say(f'Replaced {len(set(earlier_run))} files from an earlier run: ' + ', '.join(sorted(set(earlier_run))) + '.')
        # Two files of this run had the same name: said once, so nothing looks missing.
        if note and same_name:
            # Sentence.
            say('Two files of this package had the same name, so it was published once: ' + ', '.join(sorted(same_name)) + '.')
        # The same note lines for pictures and season pictures.
        if note:
            # Replaced.
            if manifest.get('replaced_artwork'):
                # Sentence.
                say(('Replaced the earlier picture with the newly fetched one: ' if roles else 'Replaced the earlier picture with the new one: ')
                     + ', '.join(manifest['replaced_artwork']) + '.')
            # Kept because larger.
            if kept_larger:
                # Sentence.
                say('Kept the earlier picture because it has more pixels than the new one: ' + ', '.join(kept_larger) + '.')
            # Old leftovers.
            # Old pictures of a different file type go to the Trash further down when a Trash is available (D-417); only the
            # others, and all of them when there is no Trash, are named here for the person to delete.
            named = [old for old in unused if not (trash and old in different_type)]
            # Anything left to name.
            if named:
                # Sentence.
                say('No longer used (you can delete it): ' + ', '.join(named) + '.')
        # Say which season pictures were kept (the Run Log line, when the caller gave one).
        if kept and note:
            # The sentence for the person.
            say('Kept the existing season picture and did not replace it: ' + ', '.join(kept) + '.')
        # Everything else has worked and been reported. The Trash step is the very LAST step, so a failure before it never leaves an old file in the Trash with the new ones undone (D-399). The old sidecars of the earlier run are handed to the Trash (a failure here never undoes the publish).
        leftover = []
        # Old files kept in staging by the swap, and old folders kept aside beside the new ones.
        old_things = [(target.name, backup) for target, backup in swapped if target.name in earlier_run] + [
            (target.name, aside) for target, aside in moved_aside]
        # Without a trash callable the old files stay where they are (the staging folder) and the folders beside the new ones.
        if trash:
            # Each old one goes under its own name inside a hidden folder, so the Trash shows what it was.
            holder = staging / '.earlier-run'
            # Folder for the names. If it cannot be made, each old one takes the same fallback as one that cannot reach the Trash:
            # it is kept beside the new ones under a hidden name and listed, so the working folder's removal never loses it (#579).
            holder_made = True
            try:
                # Make it.
                holder.mkdir(exist_ok=True)
            # A full disk or a refusal.
            except OSError:
                # No holder: every old one goes straight to the fallback below.
                holder_made = False
            # One at a time, so one failure does not stop the others.
            for index, (name, where) in enumerate(old_things):
                # Where it is until it is moved.
                parked = where
                # A failure leaves that old one where it is and says so.
                try:
                    # No holder folder: skip to the fallback.
                    if not holder_made:
                        raise OSError('no holder folder')
                    # Its own sub-folder keeps equal names apart.
                    (holder / str(index)).mkdir()
                    # Under its real name.
                    parked = holder / str(index) / name
                    # Moved into the holder.
                    shutil.move(str(where), str(parked))
                    # To the Trash.
                    trash(parked)
                # Could not be moved to the Trash.
                except Exception:
                    # Kept beside the new ones under a hidden name, so the working folder's removal never loses it.
                    try:
                        # Wherever it is now (moved already or not), it goes to a hidden name in the destination folder.
                        shutil.move(str(parked), str(free_hidden_name(output, f'.replaced-{staging.parent.name}-{index}-{name}')))
                    # Even that failed: it stays where it is.
                    except Exception:
                        # Nothing more can be done here.
                        pass
                    # Named so the person can remove it.
                    leftover.append(name)
        # The old ones have left their places for good when a Trash was given: nothing after this may undo the publish.
        if trash:
            # Files.
            swapped.clear()
            # Folders.
            moved_aside.clear()
            # The new files are final too: a failure of the last note must not remove them.
            published.clear()
            # Nothing is left to clean up.
            pending_names.clear()
            # The shared Plex file is final as well.
            plex_update = None
        # The old picture of the same role in another file type (poster.png after a new poster.jpg) is no longer used: it goes to the
        # Trash, where it can be got back (D-417, which supersedes D-380 in part). Only the exact names found above, in this same folder,
        # are touched, and only while each is still a plain file. If the Trash refuses, the picture stays and the Run Log says so.
        # Moves exact names of the folder to the Trash, one at a time. Returns (moved, kept because the Trash refused, left alone).
        def send_to_trash(candidates):
            # Moved to the Trash.
            trashed_pictures = []
            # Kept because the Trash refused.
            kept_pictures = []
            # Left alone because it had turned into a link or was gone by the time the Trash step came.
            left_alone = []
            # One at a time, so one refusal does not stop the others.
            for twin in candidates:
                # The old file's place in the destination folder.
                old_picture = output / twin
                # Only a plain file is moved; a link, a folder or a missing file is left alone.
                try:
                    # Check again at the last moment.
                    if not old_picture.is_file() or old_picture.is_symlink():
                        # Nothing to do for this one, but say so (#581): it changed or went before the Trash step.
                        left_alone.append(twin)
                        continue
                    # To the Trash.
                    trash(old_picture)
                    # Done.
                    trashed_pictures.append(twin)
                # The Trash refused or failed: the file is still where it was.
                except Exception:
                    # Kept.
                    kept_pictures.append(twin)
            # The three lists.
            return trashed_pictures, kept_pictures, left_alone
        if trash and different_type:
            # Move them.
            trashed_pictures, kept_pictures, left_alone = send_to_trash(different_type)
            # Say what happened (a failure to write a log line never undoes the publish).
            if note and trashed_pictures:
                # Sentence.
                say('Moved the old picture to the Trash because the new one has a different file type (you can get it back from the Trash): ' + ', '.join(trashed_pictures) + '.')
            # Ones that changed or vanished before the Trash step.
            if note and left_alone:
                say('Left the old picture alone because it had changed or gone before it could be moved to the Trash: ' + ', '.join(left_alone) + '.')
            # Kept ones.
            if note and kept_pictures:
                # Sentence.
                say('Could not move the old picture to the Trash, so it was kept where it was (it is no longer used, and you can delete it): ' + ', '.join(kept_pictures) + '.')
        # Files earlier builds saved under names no longer used (D-616): to the Trash, never deleted.
        if trash and retired:
            # Move them.
            trashed_old, kept_old, left_old = send_to_trash(retired)
            # Said once each way.
            if note and trashed_old:
                say('Moved files that an earlier version saved under names that are no longer used to the Trash (you can get them back from the Trash): ' + ', '.join(trashed_old) + '.')
            # Ones that changed or vanished.
            if note and left_old:
                say('Left these old files alone because they had changed or gone before they could be moved to the Trash: ' + ', '.join(left_old) + '.')
            # Kept ones.
            if note and kept_old:
                say('Could not move these old files to the Trash, so they were kept where they were (the names are no longer used, and you can delete them): ' + ', '.join(kept_old) + '.')
        # Without a Trash the old names are only named, never touched.
        elif note and retired:
            # Sentence.
            say('No longer used (you can delete them): ' + ', '.join(retired) + '.')
        # Subtitle files this title's earlier package listed and this run no longer makes: to the Trash, where they can be got back.
        if trash and old_subtitles:
            # Move them.
            trashed_subs, kept_subs, left_subs = send_to_trash(old_subtitles)
            # Said once each way.
            if note and trashed_subs:
                say('Moved subtitle files that an earlier run saved and this run replaced or no longer lists to the Trash (you can get them back from the Trash): ' + ', '.join(trashed_subs) + '.')
            # Kept or changed ones.
            if note and (kept_subs or left_subs):
                say('Kept these older subtitle files where they were: ' + ', '.join(kept_subs + left_subs) + '.')
        # Without a Trash they are only named.
        elif note and old_subtitles:
            # Sentence.
            say('No longer made by this run (you can delete them): ' + ', '.join(old_subtitles) + '.')
        # Subtitle files an earlier run saved that this run did not make: kept, and said so (D-556).
        if note and carried_subtitles:
            # Sentence.
            say('Kept these subtitle files that an earlier run saved (this run did not make them): ' + ', '.join(carried_subtitles) + '.')
        # A different notes file already there is kept, and ours is not saved (D-619).
        # Only a file that is really there: a track skipped as an identical numbered copy has no file under the plain name.
        kept_notes = [subtitle_final[name] for name in subtitle_skip if name.endswith(subtitle_files.NOTES)
                      and os.path.lexists(output / subtitle_final[name]) and not same_bytes(staging / name, output / subtitle_final[name])]
        if note and kept_notes:
            say('A different notes file was already there, so it was kept and the new sing-along notes were not saved: '
                + ', '.join(sorted(kept_notes)) + '.')
        # A twin of another file type that is bigger than the new picture stays.
        if note and larger_twins:
            say('Kept the older picture of another file type because it has more pixels than the new one: ' + ', '.join(larger_twins) + '.')
        # Subtitle files that took a number because another file of the name was in the way (it may be the person's own).
        if note and subtitle_numbered:
            # Sentence.
            say('Another file already had the name, so both were kept and these subtitle files were numbered: ' + ', '.join(subtitle_numbered) + '.')
        # Old prefixed names that may be the person's own or another title's, and so were not touched (D-555).
        if note and retired_kept:
            # Sentence.
            say('Kept these older files, because they cannot be shown to be the app\'s own and unchanged, their replacement was not saved or is smaller, or the folder holds another title (they may be yours): ' + ', '.join(retired_kept) + '.')
        # Pictures already in the folder that were kept (D-616).
        if note and kept_theirs:
            say('Kept the file that was already in the folder under the same name and did not replace it (it may be yours, and pictures '
                'are only replaced after you look the title up): ' + ', '.join(kept_theirs) + '.')
        # Season posters that were not saved.
        if note and season_kept:
            say('Kept the season poster that was already there and did not replace it (names starting ../ are in the show\'s folder): '
                + ', '.join(season_kept) + '.')
        if note and season_failed:
            say('Could not save the season poster in the show\'s folder: ' + ', '.join(season_failed) + '.')
        # The Plex hint that could not be added.
        if note and plex_left_out:
            say('The folder\'s .plexmatch belongs to another show or season, or could not be extended, so it was left as it is and this '
                'episode\'s hint was not added.')
        # Old ones that could not be moved to the Trash.
        if note and leftover:
            # Sentence; the work is finished, so a failure to write it down is ignored by say().
            say('Could not move these old files to the Trash (they are kept beside the new ones under a hidden name starting with .replaced-): ' + ', '.join(leftover) + '.')
    # Anything, including a cancel, undoes the work.
    except BaseException:
        # Runs one undo step; a step that fails never stops the later ones.
        def attempt(step, *arguments):
            # Try it.
            try:
                # Do the step.
                step(*arguments)
            # Carry on with the next step.
            except Exception:
                # Nothing more can be done for this one.
                pass
        # Restores one replaced picture: atomic when possible, a copy on a drive that cannot rename across.
        def put_back(backup, target):
            # Back in place whole.
            try:
                # Atomic restore.
                os.replace(backup, target)
            # Different drive.
            except OSError:
                # Copy it back.
                shutil.copyfile(backup, target)
        # Put every replaced picture back as it was, and remove unfinished new files.
        for target, backup in reversed(swapped):
            # Each in its own try.
            attempt(put_back, backup, target)
        # Unfinished new files.
        for pending in pending_names:
            # Remove it when it is still there.
            if pending.exists():
                # Gone.
                attempt(pending.unlink)
        # Put the old .plexmatch back only if our merged version is what is there now (nobody else changed it).
        if plex_update and (staging / '.plexmatch-backup').is_file():
            # Ignore the old bytes; only the merged bytes are needed for the comparison.
            target, _, merged = plex_update
            # Plain file whose content is exactly what we wrote.
            if target.is_file() and not target.is_symlink() and target.read_bytes() == merged:
                # Restore the backup atomically.
                attempt(os.replace, staging / '.plexmatch-backup', target)
        # Remove what this call published, newest first, so folders are emptied before their parents.
        for path in reversed(published):
            # A folder tree or a single file.
            attempt(shutil.rmtree if path.is_dir() else path.unlink, *((path,) if path.is_dir() else ()))
        # Put every old sidecar folder back under its own name (the new one was removed just above).
        for target, aside in reversed(moved_aside):
            # Only when it is still where it was put.
            if os.path.lexists(aside):
                # Back in place.
                attempt(os.rename, aside, target)
        # Report the original problem.
        raise


# The total bytes held in the media boxes (mdat payloads) of a file, read from the box headers only. Input: a path. Output: int.
def media_bytes(path):
    # Read-only; no media data is read.
    with Path(path).open('rb') as file:
        # Sum the payload of every media box.
        return sum(size - header for kind, offset, size, header in find_boxes(file, 0, file.seek(0, 2)) if kind == b'mdat')


# True when 'after' bytes of media data are enough for a file that had 'before': nothing is lost, or only a little (no more than
# 1 MiB, or no more than 1 percent). It does not depend on any sample size in the tables, so a wrong size field cannot hide a loss
# (S1, D-597). Inputs: the two totals. Output: bool.
def media_bytes_kept(before, after):
    # What the new file lacks.
    lost = before - after
    # Nothing lost, or a tiny share.
    return lost <= 1 << 20 or lost <= before * 0.01


# True when both files hold the same samples in every track (sizes and bytes), wherever they lie. A file the sample check
# cannot read is not the same. Used by verify_media_boxes after a time-ordered rewrite (D-594).
def _same_samples(source, target):
    # The sample check lives in mp4_edits, which imports this module, so it is imported here.
    import mp4_edits
    # Both files must be readable, and equal.
    try:
        # The media boxes of the new file must not hold less than the old ones (independent of every size in the tables:
        # a wrong sample size cannot hide dropped bytes, S1, D-597).
        if not media_bytes_kept(media_bytes(source), media_bytes(target)):
            # Something was lost.
            return False
        # Per-track sample sizes and digests.
        return mp4_edits._digest_tracks(source) == mp4_edits._digest_tracks(target)
    # An unreadable file is a difference.
    except (ValueError, KeyError, IndexError, struct.error, OSError):
        # Not the same.
        return False


# verify_media_boxes(source, target): prove the media data (mdat boxes) of two MP4/MOV files are byte for byte the same.
# Compare media box payloads byte for byte after index-only edits.
# Raises ValueError when the number or sizes of the media boxes differ or any byte differs. Reads both files in 8 MiB pieces so
# even very large files fit in memory. Read-only.
def verify_media_boxes(source, target):
    # Get media-region offsets and sizes without loading the regions into memory.
    # payloads(file): list of (start offset of the payload, payload length) for every mdat box, header excluded.
    def payloads(file):
        # find_boxes yields (type, offset, total size, header size); file.seek(0, 2) gives the end position.
        return [(offset + header, size - header) for kind, offset, size, header
                in find_boxes(file, 0, file.seek(0, 2)) if kind == b'mdat']
    # Both files open read-only; a and b are the source and target.
    with Path(source).open('rb') as a, Path(target).open('rb') as b:
        # Where each media payload is, in each file.
        original, updated = payloads(a), payloads(b)
        # There must be media, and the list of lengths must match (offsets may differ because the index moved).
        if not original or [n for _, n in original] != [n for _, n in updated]:
            # The web-optimised step may have stored the samples of all tracks in time order (D-594): then the boxes differ
            # but every sample must be the same. Nothing else may differ.
            if original and _same_samples(source, target):
                # Same samples, new places.
                return
            # Plain sentence for the person.
            raise ValueError('Media box sizes changed unexpectedly.')
        # Compare each pair of payloads.
        for (x, remaining), (y, _) in zip(original, updated):
            # Position both files at the start of this payload.
            a.seek(x)
            # Same for the target.
            b.seek(y)
            # Read in chunks until nothing remains.
            while remaining:
                # At most 8 MiB per round.
                count = min(8 * 1024 * 1024, remaining)
                # Read from the source.
                left = a.read(count)
                # A short read (file shorter than its box claims) or any different byte fails.
                if len(left) != count or left != b.read(count):
                    # Stored in another order (D-594)? Then every track's samples must still be the same.
                    if _same_samples(source, target):
                        # Same samples, new places.
                        return
                    # Plain sentence for the person.
                    raise ValueError('Media bytes changed unexpectedly.')
                # Count down what is left of this payload.
                remaining -= count


# movie_layout(path): report where the movie index (moov) sits and whether the file is "fast start" (index before the media).
# Report the index location and whether the file is fast start.
# Returns {'fast_start': bool, 'movie_index_offset_bytes': int, 'movie_index_size_bytes': int}. Raises ValueError for a
# fragmented MP4 (it has moof boxes), and (through the single-item unpacking) for a file that does not have exactly one moov.
# Read-only. Why: a fast-start file can begin playing before it has fully downloaded.
def movie_layout(path):
    # Read-only.
    with Path(path).open('rb') as file:
        # All top-level boxes as (type, offset, size, header size).
        entries = list(find_boxes(file, 0, file.seek(0, 2)))
    # "index," unpacks a one-item list and raises ValueError unless there is exactly one moov box.
    index, = [item for item in entries if item[0] == b'moov']
    # A moof box means the file is fragmented, which this module does not tag.
    if any(item[0] == b'moof' for item in entries):
        # Plain sentence for the person.
        raise ValueError('Fragmented MP4 needs a different tagging backend.')
    # fast_start is True when moov starts before the first mdat; offsets and sizes are reported in bytes.
    return {'fast_start': index[1] < next(item[1] for item in entries if item[0] == b'mdat'),
            'movie_index_offset_bytes': index[1], 'movie_index_size_bytes': index[2]}
