# Save the audio of a media file as M4A, MP3, OGG or FLAC without re-encoding it.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Where it fits: the worker (remux_helper.py) uses this module for the "audio export" job. The app first asks
# plan() which outputs a file can have, then command() builds the FFmpeg command, and verify() checks the written
# file against the source before the result is kept. FLAC output is handled here as well.

"""Which audio-only outputs a file can have, and the verified copy that writes them.

A format is offered according to the formats of the file's audio tracks. Nothing is ever
re-encoded. M4A and OGG keep every track they can hold and name the rest. MP3 holds exactly one
track, so it is offered only when the file has a single MP3 track. FLAC holds exactly one track,
so it is offered only when the file has a single FLAC track.
"""
# Fraction does exact rational arithmetic, so durations such as 1/10 of a second are compared without floating-point rounding (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction
# Path is used to write the small metadata file in comment_file (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# Output extension: (muxer, audio formats it can take, most tracks it can hold).
# The audio-only outputs offered. Each entry maps an extension to (FFmpeg muxer name, codec names that can be copied into it without re-encoding, the most tracks it can hold; None means no limit). 'ipod' is FFmpeg's muxer for M4A. See https://ffmpeg.org/ffmpeg-formats.html for muxers.
AUDIO_OUTPUTS = {
    # M4A: AAC, Apple Lossless, Dolby Digital (AC-3) and Dolby Digital Plus (E-AC-3).
    '.m4a': ('ipod', ('aac', 'alac', 'ac3', 'eac3'), None),
    # MP3 holds exactly one track.
    '.mp3': ('mp3', ('mp3',), 1),
    # OGG: Opus, Vorbis or FLAC audio.
    '.ogg': ('ogg', ('opus', 'vorbis', 'flac'), None),
    # FLAC holds one FLAC track.
    '.flac': ('flac', ('flac',), 1),
}
# Tags that every one of these formats can carry and that must survive.
# The tags verify() insists on keeping (only these are enforced; other tags are copied but not required).
KEPT_TAGS = ('title', 'artist', 'album', 'album_artist', 'composer', 'genre')
# Tags FFmpeg writes itself or that describe the old container.
# Tag names that describe the old container or that FFmpeg writes itself, so they are not compared as the person's own tags.
CONTAINER_TAGS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder', 'creation_time'}
# Source types Apple's frameworks can read, which Apple spatial audio (APAC) needs.
# File extensions Apple's frameworks can read (see AppleAudioCopy.swift); Apple spatial audio (APAC) can be copied only from these.
APPLE_SOURCES = {'.m4a', '.m4v', '.mp4', '.mov', '.qta'}
# Largest difference in length that is only rounding between container clocks, in seconds.
# One tenth of a second, as an exact Fraction.
TOLERANCE = Fraction(1, 10)


# Returns the audio streams of a probe result.
# movie is the dictionary from ffprobe's JSON output (https://ffmpeg.org/ffmpeg.html names the tools); 'streams' is its list of streams.
def audio_tracks(movie):
    # List comprehension: keep only the streams whose codec_type is 'audio'.
    return [stream for stream in movie['streams'] if stream['codec_type'] == 'audio']


# Returns the streams that are cover pictures: video streams whose disposition says attached_pic (a still image stored as a track, as in M4A and MP3 files).
def cover_pictures(movie):
    # List comprehension: video streams flagged attached_pic are cover pictures; .get(..., {}) copes with a missing disposition.
    return [stream for stream in movie['streams']
            if stream['codec_type'] == 'video' and stream.get('disposition', {}).get('attached_pic')]


# Words for a track's codec in messages: the codec name in capitals, underscores as spaces, or UNKNOWN.
def _format_name(track):
    # str() guards a missing or non-text name; upper() and replace() make it readable in a message, e.g. 'EAC3' or 'APPLE APAC'.
    return str(track.get('codec_name', 'unknown')).upper().replace('_', ' ')


# True for an Apple spatial audio (APAC) track, recognised by FFmpeg's codec name or the 'apac' tag.
def is_apac(track):
    # True by codec name or by the 'apac' codec tag (either may be missing).
    return track.get('codec_name') == 'apple_apac' or track.get('codec_tag_string') == 'apac'


# True when any audio track is APAC. map() applies is_apac to each track and any() stops at the first True.
def has_apac(movie):
    # map() applies is_apac to each audio track; any() is True at the first match.
    return any(map(is_apac, audio_tracks(movie)))


# Decides which tracks are copied. Pure function (no files touched). movie: probe result; extension: one of AUDIO_OUTPUTS; source_type: the source's extension, needed only for APAC. Returns (kept tracks, list of things left out in plain words). Raises RuntimeError with a message for the person when the format cannot hold the audio (this is how the app decides what to offer).
def plan(movie, extension, source_type=None):
    """Return the tracks to copy and what would be left out. Raise when the format cannot be used."""
    # Unpack the entry: the muxer is not needed here.
    _, formats, limit = AUDIO_OUTPUTS[extension]
    # Capital letters for messages, for example M4A.
    name = extension[1:].upper()
    # All audio tracks of the source.
    tracks = audio_tracks(movie)
    # A file with no audio cannot make an audio file.
    if not tracks:
        # No audio track: the person is told the file cannot become an audio file.
        raise RuntimeError(f'{name} needs an audio track.')
    # Spatial audio needs special handling.
    if has_apac(movie):
        # Only Apple's copy keeps spatial audio playable. It takes every audio track together.
        # The Apple copy tool can only write M4A and only reads Apple-family sources.
        if extension != '.m4a' or source_type not in APPLE_SOURCES:
            # APAC can only be copied by the Apple tool, so other targets or sources are refused.
            raise RuntimeError('Apple spatial audio (APAC) can only be copied to M4A, from M4A, MP4, MOV or QTA.')
        # Other audio tracks beside the spatial one must be of a kind M4A can hold, because the Apple tool copies them together.
        others = [track for track in tracks if not is_apac(track) and track.get('codec_name') not in formats]
        # One that cannot be held blocks the whole export (the first is named).
        if others:
            # Name the first track the target cannot hold.
            raise RuntimeError(f'M4A cannot hold the {_format_name(others[0])} track beside the spatial audio.')
        # Allow the APAC codec name(s) found in this file for the kept-track test below.
        formats = formats + tuple(track.get('codec_name') for track in tracks if is_apac(track))
    # A format with a one-track limit (MP3, FLAC) cannot take a multi-track file.
    if limit == 1 and len(tracks) > 1:
        # Tell the person how many tracks the one-track format would have to take.
        raise RuntimeError(f'{name} holds one audio track, and this file has {len(tracks)}.')
    # The tracks that can be copied as they are.
    kept = [track for track in tracks if track.get('codec_name') in formats]
    # Nothing can be copied without re-encoding: explain which formats the target takes and what the file has.
    if not kept:
        # Set comprehension removes repeats; sorted makes the message steady.
        found = ', '.join(sorted({_format_name(track) for track in tracks}))
        # The formats the target accepts, in capitals.
        takes = ', '.join(value.upper() for value in formats)
        # State which codecs the target accepts and which this file has.
        raise RuntimeError(f'{name} takes {takes} without re-encoding. This file has {found}.')
    # Names of audio tracks that cannot be kept (number from 1, with format).
    left_out = [f'audio track {number} ({_format_name(track)})'
                for number, track in enumerate(tracks, 1) if track not in kept]
    # Cover pictures are handled separately from pictures that are real video.
    covers = cover_pictures(movie)
    # A real video track is always left out of an audio export.
    if any(stream['codec_type'] == 'video' and stream not in covers for stream in movie['streams']):
        # Put it first in the list.
        left_out.insert(0, 'the picture')
    # Subtitles are not kept.
    if any(stream['codec_type'] == 'subtitle' for stream in movie['streams']):
        # Record that subtitles will not be copied, for the report to the person.
        left_out.append('subtitles')
    # FLAC keeps the cover as a picture block and OGG as a METADATA_BLOCK_PICTURE comment (D-131); one cover each.
    # Only one cover picture is written, so say the rest are left out.
    if len(covers) > 1:
        # Record that extra pictures are dropped.
        left_out.append('all but the first cover picture')
    # The chapter list is kept in a text track of the movie, so that track is not left out.
    # Chapters are kept in M4A in a text track; this is true (non-empty) only for M4A files that have chapters.
    chapters = movie.get('chapters') and extension == '.m4a'
    # Other streams (attachments, timed data) are left out, except the chapter text track kept for M4A (tagged 'text' or 'tx3g').
    if any(stream['codec_type'] not in {'video', 'audio', 'subtitle'}
           and not (chapters and stream.get('codec_tag_string') in {'text', 'tx3g'}) for stream in movie['streams']):
        # Record that other stream kinds (attachments, data) are dropped; text tracks that carry chapters are not counted.
        left_out.append('attachments and data tracks')
    # The tracks to copy and the plain-words list of what is left out.
    return kept, left_out


def global_tags(movie, tracks):
    """The file's own tags. OGG records them on its tracks, so read the first track as well."""
    # The result: tag name (lower case) to value.
    tags = {}
    # Two sources in order: the first track's tags (OGG keeps tags there), then the file's tags, which win when a name is in both because update() overwrites.
    for source in ([tracks[0].get('tags', {})] if tracks else []) + [movie.get('format', {}).get('tags', {})]:
        # Dictionary comprehension: lower-case each name, skip container tags and private names.
        tags.update({key.lower(): value for key, value in source.items()
                     if key.lower() not in CONTAINER_TAGS and not key.startswith('_')})
    # Remove facts about the track that are not tags the person set.
    for key in ('language', 'handler_name', 'vendor_id', 'duration'):
        # dict.pop with a default removes the key without an error when it is absent.
        tags.pop(key, None)
    # The remaining tags are the ones the person set.
    return tags


# Names of source tags that the new file does not repeat. before/after: probe results of the source and the output.
def lost_tags(before, after, extension, source_type=None):
    """Names of source tags the new file does not repeat. The check below only insists on the main ones."""
    # Which source tracks were copied; the left-out list is not needed.
    kept, _ = plan(before, extension, source_type)
    # The tags of the source's kept tracks and of all the output's tracks.
    old, new = global_tags(before, kept), global_tags(after, audio_tracks(after))
    # Tags whose value is missing or different in the output, in order.
    return sorted(key for key, value in old.items() if new.get(key) != value)


# The 21 picture types of FLAC and ID3 (RFC 9639 section 8.8), in order; FFmpeg names a picture's type in its `comment` tag.
PICTURE_TYPES = ('Other', "32x32 pixels 'file icon' (PNG only)", 'Other file icon', 'Cover (front)', 'Cover (back)',
                 'Leaflet page', 'Media (e.g. label side of CD)', 'Lead artist/lead performer/soloist', 'Artist/performer',
                 'Conductor', 'Band/Orchestra', 'Composer', 'Lyricist/text writer', 'Recording location', 'During recording',
                 'During performance', 'Movie/video screen capture', 'A bright coloured fish', 'Illustration',
                 'Band/artist logotype', 'Publisher/Studio logotype')


# Gives the picture type number of a cover stream: the position of its `comment` tag in PICTURE_TYPES, or 3 (front cover) when it is unknown.
def picture_type(stream):
    """The picture type number (0 to 20) the source gave the cover picture `stream`, else 3 (front cover)."""
    # The comment text of the stream (empty if there is no stream or no tag), without spaces and in lower case.
    name = str((stream or {}).get('tags', {}).get('comment', '')).strip().lower()
    # enumerate gives each type its number from 0.
    for number, known in enumerate(PICTURE_TYPES):
        # A match ignoring capitals.
        if name == known.lower():
            # Return the matching picture type number.
            return number
    # Front cover, the default.
    return 3


# Reads the colour depth (bits per pixel) of a JPEG or PNG from its header, for the FLAC picture block. JPEG: sample precision times the number of colour components. PNG: bit depth times the channels of its colour type (an indexed PNG counts its bit depth). Returns 24 when the picture cannot be read (the older fixed value), so a bad header never stops a write. Pure.
def picture_depth(data):
    """Bits per pixel of a JPEG or PNG read from its header, or 24 when it cannot be read."""
    # struct.unpack reads the PNG header numbers (https://docs.python.org/3/library/struct.html).
    import struct
    # PNG: the IHDR chunk follows the 8-byte signature; its bit depth is at offset 24 and its colour type at offset 25.
    if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 26:
        # Channels per colour type: 0 grey, 2 colour, 3 indexed (one index), 4 grey and alpha, 6 colour and alpha.
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(data[25])
        # A known colour type gives bit depth times channels.
        if channels and data[24] in (1, 2, 4, 8, 16):
            # Return it.
            return data[24] * channels
        # Unknown colour type: the old value.
        return 24
    # JPEG starts with FF D8; walk the segments to the start-of-frame segment.
    if data[:2] == b'\xff\xd8':
        # Scan from after the start marker.
        at = 2
        # A start-of-frame segment needs at least 10 bytes to hold precision and components.
        while at + 10 < len(data):
            # Not a marker: stop looking (damaged).
            if data[at] != 0xFF:
                # Give up.
                break
            # The marker type.
            marker = data[at + 1]
            # Markers without a length, or fill bytes: step over them.
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                # Fill byte FF advances by one; the others by two.
                at += 1 if marker == 0xFF else 2
                # Next.
                continue
            # Start-of-frame markers C0 to CF except C4, C8, CC: precision at +4, components at +9.
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                # Bits per sample times components.
                depth = data[at + 4] * data[at + 9]
                # A sane value, else the old one.
                return depth if depth > 0 else 24
            # Skip this segment (length includes its own two bytes).
            at += 2 + int.from_bytes(data[at + 2:at + 4], 'big')
    # Unreadable: the old fixed value.
    return 24


# Builds the FLAC PICTURE metadata block body (RFC 9639 section 8.8, https://www.rfc-editor.org/rfc/rfc9639.html) for a cover image. All numbers are big-endian 32-bit unsigned (struct format '>I'). Layout: picture type, length of the MIME text, MIME text, length of the description (0: none), width, height, colour depth (read from the picture by picture_depth; 24 when unreadable), number of colours (0: not indexed), length of the picture data, the data. Returns bytes.
def flac_picture_block(data, width, height, mime, kind=3):
    """The FLAC picture block (RFC 9639 section 8.8): what an OGG file carries, base64 coded, in its METADATA_BLOCK_PICTURE
    comment. `kind` is the picture type (3, front cover, unless the source said another)."""
    # struct.pack turns numbers into bytes (https://docs.python.org/3/library/struct.html); imported here because only this function uses it.
    import struct
    # The MIME type text (for example image/jpeg) as ASCII bytes.
    mime = mime.encode('ascii')
    # Join the fields in the order the specification gives. The colour depth is read from the picture; the colour count stays 0 (not indexed).
    return (struct.pack('>I', kind) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            + struct.pack('>IIII', width, height, picture_depth(data), 0) + struct.pack('>I', len(data)) + data)


# Writes the FFmpeg metadata file (format ffmetadata) holding the cover as a base64 METADATA_BLOCK_PICTURE line, because the value is too large for a command line. Side effect: creates or replaces the file at path.
def comment_file(path, data, width, height, mime, kind=3):
    """Write the metadata file that gives an OGG file its cover picture (a METADATA_BLOCK_PICTURE comment): the FFmpeg
    metadata text format, one line."""
    # base64 turns the picture block into text safe for a metadata line (https://docs.python.org/3/library/base64.html, https://www.rfc-editor.org/rfc/rfc4648.html).
    import base64
    # The binary picture block.
    block = flac_picture_block(data, width, height, mime, kind)
    # The ;FFMETADATA1 first line is the format's signature; then one KEY=value line.
    Path(path).write_text(';FFMETADATA1\nMETADATA_BLOCK_PICTURE=' + base64.b64encode(block).decode('ascii') + '\n')


# Builds the FFmpeg command line (a list of words, no shell) that copies the kept tracks to `partial`, a temporary file name. Streams are copied (-c copy), never re-encoded. Returns the list; raises RuntimeError through plan() when the format cannot be used. See https://ffmpeg.org/ffmpeg.html for the options.
def command(ffmpeg, source, partial, movie, extension, cover=None):
    """`cover`: None, or {'data', 'width', 'height', 'mime', 'path' (FLAC and M4A: a file that holds `data`), 'comment' (OGG: the
    metadata file of `comment_file`)}: the one cover picture to write when it is not simply copied from the source's picture
    track (a converted cover; OGG's comment always), or {'omit': True}: write no cover picture at all."""
    # The muxer name for -f.
    muxer, _, _ = AUDIO_OUTPUTS[extension]
    # The audio tracks to map. No source type is given, so a spatial-audio source raises here: those files go through the Apple copy tool instead.
    kept, _ = plan(movie, extension)
    # FFmpeg's M4A writer refuses Dolby Digital Plus, which its MP4 writer accepts.
    # Use the 'mp4' muxer in this case.
    if extension == '.m4a' and any(track.get('codec_name') == 'eac3' for track in kept):
        # Switch to the 'mp4' muxer for this case.
        muxer = 'mp4'
    # True when the caller asked for no cover at all.
    omit = bool(cover and cover.get('omit'))   # a cover that could not be read is left out, not copied
    # The cover streams to copy from the source: none for OGG (its cover goes in as a comment) or when omitted; otherwise only the first picture.
    covers = [] if extension == '.ogg' or omit else cover_pictures(movie)[:1]
    # Start: only errors are printed (-v error), any error stops FFmpeg (-xerror), it never reads the keyboard (-nostdin), and the source is input 0.
    arguments = [ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-i', str(source)]
    # True when the cover comes from a separate image file (FLAC and M4A).
    from_file = bool(cover and extension in ('.flac', '.m4a') and cover.get('path'))
    # Add the image as input 1 and do not copy the source's picture track.
    if from_file:
        # Add a second input: the cover image file.
        arguments.extend(('-i', str(cover['path'])))
        # Do not also copy a picture stream from the source.
        covers = []
    # OGG carries the cover in a comment too long for a command line (a megabyte), so it goes in through a metadata file.
    # True when the OGG cover is given as a metadata file.
    comment = bool(cover and extension == '.ogg' and cover.get('comment'))
    # Read that file as input 1 in ffmetadata format.
    if comment:
        # Add the metadata file as input 1 (the OGG cover comment).
        arguments.extend(('-f', 'ffmetadata', '-i', str(cover['comment'])))
    # Map (select) each kept audio stream and any copied cover stream from input 0 by stream index.
    for stream in kept + covers:
        # -map 0:N copies input 0 stream with index N.
        arguments.extend(('-map', f'0:{stream["index"]}'))
    # Map the image file's first video stream as the cover.
    if from_file:
        # Map the first video stream of input 1 (the image) as the cover.
        arguments.extend(('-map', '1:v:0'))
        # Remember that a cover will be written, for the disposition step.
        covers = [cover]
    # Copy streams without re-encoding; copy the file's tags and chapters from input 0.
    arguments.extend(('-c', 'copy', '-map_metadata', '0', '-map_chapters', '0'))
    # Mark the first video stream of the output as an attached picture (a cover), not a video.
    if covers:
        # Mark output video stream 0 as an attached picture.
        arguments.extend(('-disposition:v:0', 'attached_pic'))
    # ID3 version 2.3, which the widest range of players reads.
    if extension == '.mp3':
        # -id3v2_version 3 selects ID3v2.3.
        arguments.extend(('-id3v2_version', '3'))
    # Take the OGG file-level tags (including the picture) from the metadata file onto the first audio stream.
    if comment:
        # Copy the global tags from input 1 onto the first audio stream (-map_metadata:s:a:0 1:g).
        arguments.extend(('-map_metadata:s:a:0', '1:g'))
    # OGG keeps tags on each stream, so write the file's tags onto every kept track.
    if extension == '.ogg':
        # Each kept track's position in the output (a number from 0).
        for position in range(len(kept)):
            # One -metadata option per tag.
            for key, value in global_tags(movie, kept).items():
                # Write the tag onto this audio track (stream specifier s:a:N).
                arguments.extend((f'-metadata:s:a:{position}', f'{key}={value}'))
    # FFmpeg does not write OGG chapters for FLAC, so give them in the usual comment form.
    # Chapters for FLAC-in-OGG are written as CHAPTERnnn= and CHAPTERnnnNAME= comments on the track.
    if extension == '.ogg' and kept[0].get('codec_name') == 'flac':
        # Each chapter in order, numbered from 0.
        for number, chapter in enumerate(movie.get('chapters', [])):
            # Start time as whole milliseconds, never negative; Fraction keeps the arithmetic exact.
            milliseconds = max(round(Fraction(chapter['start_time']) * 1000), 0)
            # Split into seconds and the remaining milliseconds.
            seconds, milliseconds = divmod(milliseconds, 1000)
            # Format hh:mm:ss.mmm as the comment convention requires.
            stamp = f'{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}.{milliseconds:03}'
            # The chapter title, or Chapter N when it has none.
            title = chapter.get('tags', {}).get('title', f'Chapter {number + 1}')
            # Write the chapter on every kept track.
            for position in range(len(kept)):
                # CHAPTERnnn is the Vorbis-comment chapter timestamp and CHAPTERnnnNAME its title; both are written for this track.
                arguments.extend((f'-metadata:s:a:{position}', f'CHAPTER{number:03}={stamp}',
                                  f'-metadata:s:a:{position}', f'CHAPTER{number:03}NAME={title}'))
    # Finish: output format, and -n so FFmpeg never overwrites an existing file; the output is the temporary name.
    return arguments + ['-f', muxer, '-n', str(partial)]


# Checks the written file against the source; raises RuntimeError with a message for the person on the first failure. before/after: probe results; source_hashes/output_hashes: dictionaries from stream index to a hash of its compressed audio, made by the caller; source_type as in plan().
def verify(before, after, extension, source_hashes, output_hashes, source_type=None):
    """Every kept track must hold the same compressed audio, and the main tags and chapters must remain."""
    # What should have been copied, and what was knowingly left out.
    kept, left_out = plan(before, extension, source_type)
    # The audio tracks of the new file.
    written = audio_tracks(after)
    # The count must match.
    if len(written) != len(kept):
        # The output must hold as many audio tracks as were kept.
        raise RuntimeError('The output does not have the expected number of audio tracks.')
    # Pair each source track with its output track, numbering from 1 for messages.
    for number, (old, new) in enumerate(zip(kept, written), 1):
        # FFmpeg misreads the channel count of spatial audio in M4A. Decoding it is checked separately.
        # Fields that must be unchanged; channels are skipped for spatial audio.
        for field in ('codec_name', 'sample_rate') + (() if is_apac(old) else ('channels',)):
            # A changed field means the audio was altered.
            if old.get(field) != new.get(field):
                # Name the track and the field that changed (underscores shown as spaces).
                raise RuntimeError(f'Audio track {number} changed its {field.replace("_", " ")}.')
        # The compressed audio of the track must hash the same before and after; a missing hash also fails, so nothing passes unchecked.
        if source_hashes.get(old['index']) is None or source_hashes[old['index']] != output_hashes.get(new['index']):
            # Either hash is missing or they differ: not provably the same audio.
            raise RuntimeError(f'Audio track {number} does not hold the same compressed audio.')
    # Durations of source and output as exact numbers; one that is missing is skipped.
    lengths = [Fraction(value) for value in (before['format'].get('duration'), after['format'].get('duration')) if value]
    # A source with video or other audio may be longer than the tracks that were kept.
    # A bare audio stream states no length; FFmpeg only estimates one from its size.
    # True for a bare audio file format, whose length FFmpeg only estimates from its size.
    estimated = before['format'].get('format_name') in {'aac', 'ac3', 'eac3', 'dts', 'truehd', 'mlp'}
    # Lengths are compared only when both are known and not estimated. The output may not be more than TOLERANCE longer; and when nothing was left out it may not be shorter either (the python `and`/`or` precedence groups the second test with `not left_out`).
    if len(lengths) == 2 and not estimated and (lengths[1] - lengths[0] > TOLERANCE
                              or not left_out and lengths[0] - lengths[1] > TOLERANCE):
        # Reason for stopping: a different length means audio was lost or added.
        raise RuntimeError('The output has a different length.')
    # The tags of the source's kept tracks and of the output.
    old_tags, new_tags = global_tags(before, kept), global_tags(after, written)
    # Required tags that changed or vanished.
    lost = [key for key in KEPT_TAGS if key in old_tags and old_tags[key] != new_tags.get(key)]
    # Report them by name.
    if lost:
        # List the tag names that vanished.
        raise RuntimeError(f'The output lost these tags: {", ".join(lost)}.')
    # MP3 and FLAC cannot hold chapters; for the others the output must have at least as many as the source.
    if extension not in {'.mp3', '.flac'} and len(after.get('chapters', [])) < len(before.get('chapters', [])):
        # Fewer chapters than the source.
        raise RuntimeError('The output lost chapters.')
