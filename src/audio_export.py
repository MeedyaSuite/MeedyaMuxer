# Save the audio of a media file as M4A, MP3 or OGG without re-encoding it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Which audio-only outputs a file can have, and the verified copy that writes them.

A format is offered according to the formats of the file's audio tracks. Nothing is ever
re-encoded. M4A and OGG keep every track they can hold and name the rest. MP3 holds exactly one
track, so it is offered only when the file has a single MP3 track.
"""
from fractions import Fraction
from pathlib import Path

# Output extension: (muxer, audio formats it can take, most tracks it can hold).
AUDIO_OUTPUTS = {
    '.m4a': ('ipod', ('aac', 'alac', 'ac3', 'eac3'), None),
    '.mp3': ('mp3', ('mp3',), 1),
    '.ogg': ('ogg', ('opus', 'vorbis', 'flac'), None),
    '.flac': ('flac', ('flac',), 1),
}
# Tags that every one of these formats can carry and that must survive.
KEPT_TAGS = ('title', 'artist', 'album', 'album_artist', 'composer', 'genre')
# Tags FFmpeg writes itself or that describe the old container.
CONTAINER_TAGS = {'major_brand', 'minor_version', 'compatible_brands', 'encoder', 'creation_time'}
# Source types Apple's frameworks can read, which Apple spatial audio (APAC) needs.
APPLE_SOURCES = {'.m4a', '.m4v', '.mp4', '.mov', '.qta'}
# Largest difference in length that is only rounding between container clocks, in seconds.
TOLERANCE = Fraction(1, 10)


def audio_tracks(movie):
    return [stream for stream in movie['streams'] if stream['codec_type'] == 'audio']


def cover_pictures(movie):
    return [stream for stream in movie['streams']
            if stream['codec_type'] == 'video' and stream.get('disposition', {}).get('attached_pic')]


def _format_name(track):
    return str(track.get('codec_name', 'unknown')).upper().replace('_', ' ')


def is_apac(track):
    return track.get('codec_name') == 'apple_apac' or track.get('codec_tag_string') == 'apac'


def has_apac(movie):
    return any(map(is_apac, audio_tracks(movie)))


def plan(movie, extension, source_type=None):
    """Return the tracks to copy and what would be left out. Raise when the format cannot be used."""
    _, formats, limit = AUDIO_OUTPUTS[extension]
    name = extension[1:].upper()
    tracks = audio_tracks(movie)
    if not tracks:
        raise RuntimeError(f'{name} needs an audio track.')
    if has_apac(movie):
        # Only Apple's copy keeps spatial audio playable. It takes every audio track together.
        if extension != '.m4a' or source_type not in APPLE_SOURCES:
            raise RuntimeError('Apple spatial audio (APAC) can only be copied to M4A, from M4A, MP4, MOV or QTA.')
        others = [track for track in tracks if not is_apac(track) and track.get('codec_name') not in formats]
        if others:
            raise RuntimeError(f'M4A cannot hold the {_format_name(others[0])} track beside the spatial audio.')
        formats = formats + tuple(track.get('codec_name') for track in tracks if is_apac(track))
    if limit == 1 and len(tracks) > 1:
        raise RuntimeError(f'{name} holds one audio track, and this file has {len(tracks)}.')
    kept = [track for track in tracks if track.get('codec_name') in formats]
    if not kept:
        found = ', '.join(sorted({_format_name(track) for track in tracks}))
        takes = ', '.join(value.upper() for value in formats)
        raise RuntimeError(f'{name} takes {takes} without re-encoding. This file has {found}.')
    left_out = [f'audio track {number} ({_format_name(track)})'
                for number, track in enumerate(tracks, 1) if track not in kept]
    covers = cover_pictures(movie)
    if any(stream['codec_type'] == 'video' and stream not in covers for stream in movie['streams']):
        left_out.insert(0, 'the picture')
    if any(stream['codec_type'] == 'subtitle' for stream in movie['streams']):
        left_out.append('subtitles')
    # FLAC keeps the cover as a picture block and OGG as a METADATA_BLOCK_PICTURE comment (D-131); one cover each.
    if len(covers) > 1:
        left_out.append('all but the first cover picture')
    # The chapter list is kept in a text track of the movie, so that track is not left out.
    chapters = movie.get('chapters') and extension == '.m4a'
    if any(stream['codec_type'] not in {'video', 'audio', 'subtitle'}
           and not (chapters and stream.get('codec_tag_string') in {'text', 'tx3g'}) for stream in movie['streams']):
        left_out.append('attachments and data tracks')
    return kept, left_out


def global_tags(movie, tracks):
    """The file's own tags. OGG records them on its tracks, so read the first track as well."""
    tags = {}
    for source in ([tracks[0].get('tags', {})] if tracks else []) + [movie.get('format', {}).get('tags', {})]:
        tags.update({key.lower(): value for key, value in source.items()
                     if key.lower() not in CONTAINER_TAGS and not key.startswith('_')})
    for key in ('language', 'handler_name', 'vendor_id', 'duration'):
        tags.pop(key, None)
    return tags


def lost_tags(before, after, extension, source_type=None):
    """Names of source tags the new file does not repeat. The check below only insists on the main ones."""
    kept, _ = plan(before, extension, source_type)
    old, new = global_tags(before, kept), global_tags(after, audio_tracks(after))
    return sorted(key for key, value in old.items() if new.get(key) != value)


# The 21 picture types of FLAC and ID3 (RFC 9639 section 8.8), in order; FFmpeg names a picture's type in its `comment` tag.
PICTURE_TYPES = ('Other', "32x32 pixels 'file icon' (PNG only)", 'Other file icon', 'Cover (front)', 'Cover (back)',
                 'Leaflet page', 'Media (e.g. label side of CD)', 'Lead artist/lead performer/soloist', 'Artist/performer',
                 'Conductor', 'Band/Orchestra', 'Composer', 'Lyricist/text writer', 'Recording location', 'During recording',
                 'During performance', 'Movie/video screen capture', 'A bright coloured fish', 'Illustration',
                 'Band/artist logotype', 'Publisher/Studio logotype')


def picture_type(stream):
    """The picture type number (0 to 20) the source gave the cover picture `stream`, else 3 (front cover)."""
    name = str((stream or {}).get('tags', {}).get('comment', '')).strip().lower()
    for number, known in enumerate(PICTURE_TYPES):
        if name == known.lower():
            return number
    return 3


def flac_picture_block(data, width, height, mime, kind=3):
    """The FLAC picture block (RFC 9639 section 8.8): what an OGG file carries, base64 coded, in its METADATA_BLOCK_PICTURE
    comment. `kind` is the picture type (3, front cover, unless the source said another)."""
    import struct
    mime = mime.encode('ascii')
    return (struct.pack('>I', kind) + struct.pack('>I', len(mime)) + mime + struct.pack('>I', 0)
            + struct.pack('>IIII', width, height, 24, 0) + struct.pack('>I', len(data)) + data)


def comment_file(path, data, width, height, mime, kind=3):
    """Write the metadata file that gives an OGG file its cover picture (a METADATA_BLOCK_PICTURE comment): the FFmpeg
    metadata text format, one line."""
    import base64
    block = flac_picture_block(data, width, height, mime, kind)
    Path(path).write_text(';FFMETADATA1\nMETADATA_BLOCK_PICTURE=' + base64.b64encode(block).decode('ascii') + '\n')


def command(ffmpeg, source, partial, movie, extension, cover=None):
    """`cover`: None, or {'data', 'width', 'height', 'mime', 'path' (FLAC and M4A: a file that holds `data`), 'comment' (OGG: the
    metadata file of `comment_file`)}: the one cover picture to write when it is not simply copied from the source's picture
    track (a converted cover; OGG's comment always), or {'omit': True}: write no cover picture at all."""
    muxer, _, _ = AUDIO_OUTPUTS[extension]
    kept, _ = plan(movie, extension)
    # FFmpeg's M4A writer refuses Dolby Digital Plus, which its MP4 writer accepts.
    if extension == '.m4a' and any(track.get('codec_name') == 'eac3' for track in kept):
        muxer = 'mp4'
    omit = bool(cover and cover.get('omit'))   # a cover that could not be read is left out, not copied
    covers = [] if extension == '.ogg' or omit else cover_pictures(movie)[:1]
    arguments = [ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-i', str(source)]
    from_file = bool(cover and extension in ('.flac', '.m4a') and cover.get('path'))
    if from_file:
        arguments.extend(('-i', str(cover['path'])))
        covers = []
    # OGG carries the cover in a comment too long for a command line (a megabyte), so it goes in through a metadata file.
    comment = bool(cover and extension == '.ogg' and cover.get('comment'))
    if comment:
        arguments.extend(('-f', 'ffmetadata', '-i', str(cover['comment'])))
    for stream in kept + covers:
        arguments.extend(('-map', f'0:{stream["index"]}'))
    if from_file:
        arguments.extend(('-map', '1:v:0'))
        covers = [cover]
    arguments.extend(('-c', 'copy', '-map_metadata', '0', '-map_chapters', '0'))
    if covers:
        arguments.extend(('-disposition:v:0', 'attached_pic'))
    if extension == '.mp3':
        arguments.extend(('-id3v2_version', '3'))
    if comment:
        arguments.extend(('-map_metadata:s:a:0', '1:g'))
    if extension == '.ogg':
        for position in range(len(kept)):
            for key, value in global_tags(movie, kept).items():
                arguments.extend((f'-metadata:s:a:{position}', f'{key}={value}'))
    # FFmpeg does not write OGG chapters for FLAC, so give them in the usual comment form.
    if extension == '.ogg' and kept[0].get('codec_name') == 'flac':
        for number, chapter in enumerate(movie.get('chapters', [])):
            milliseconds = max(round(Fraction(chapter['start_time']) * 1000), 0)
            seconds, milliseconds = divmod(milliseconds, 1000)
            stamp = f'{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}.{milliseconds:03}'
            title = chapter.get('tags', {}).get('title', f'Chapter {number + 1}')
            for position in range(len(kept)):
                arguments.extend((f'-metadata:s:a:{position}', f'CHAPTER{number:03}={stamp}',
                                  f'-metadata:s:a:{position}', f'CHAPTER{number:03}NAME={title}'))
    return arguments + ['-f', muxer, '-n', str(partial)]


def verify(before, after, extension, source_hashes, output_hashes, source_type=None):
    """Every kept track must hold the same compressed audio, and the main tags and chapters must remain."""
    kept, left_out = plan(before, extension, source_type)
    written = audio_tracks(after)
    if len(written) != len(kept):
        raise RuntimeError('The output does not have the expected number of audio tracks.')
    for number, (old, new) in enumerate(zip(kept, written), 1):
        # FFmpeg misreads the channel count of spatial audio in M4A. Decoding it is checked separately.
        for field in ('codec_name', 'sample_rate') + (() if is_apac(old) else ('channels',)):
            if old.get(field) != new.get(field):
                raise RuntimeError(f'Audio track {number} changed its {field.replace("_", " ")}.')
        if source_hashes.get(old['index']) is None or source_hashes[old['index']] != output_hashes.get(new['index']):
            raise RuntimeError(f'Audio track {number} does not hold the same compressed audio.')
    lengths = [Fraction(value) for value in (before['format'].get('duration'), after['format'].get('duration')) if value]
    # A source with video or other audio may be longer than the tracks that were kept.
    # A bare audio stream states no length; FFmpeg only estimates one from its size.
    estimated = before['format'].get('format_name') in {'aac', 'ac3', 'eac3', 'dts', 'truehd', 'mlp'}
    if len(lengths) == 2 and not estimated and (lengths[1] - lengths[0] > TOLERANCE
                              or not left_out and lengths[0] - lengths[1] > TOLERANCE):
        raise RuntimeError('The output has a different length.')
    old_tags, new_tags = global_tags(before, kept), global_tags(after, written)
    lost = [key for key in KEPT_TAGS if key in old_tags and old_tags[key] != new_tags.get(key)]
    if lost:
        raise RuntimeError(f'The output lost these tags: {", ".join(lost)}.')
    if extension not in {'.mp3', '.flac'} and len(after.get('chapters', [])) < len(before.get('chapters', [])):
        raise RuntimeError('The output lost chapters.')
