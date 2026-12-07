# Make Matroska files that use every advanced feature a copy must keep (D-058, #130).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits the project: the Matroska (MKV) copy tests need files that use every advanced feature a remux must
# keep: several chapter editions (default, hidden, ordered), nested and linked chapters, tags at every target level,
# attachments, segment links, and many track properties. No real media is used or played. This module builds such files
# with ffmpeg, mkvmerge and mkvpropedit (MKVToolNix) and offers them to the tests (for example rich_matroska() and
# disc_subtitle_matroska()). If a tool is missing, MISSING lists it so tests can skip. See also tests/media_fixtures.py.
"""Small generated files only. Nothing here uses real recordings or plays anything."""
# Path for object-style file paths.
from pathlib import Path
# shutil.which finds each tool on PATH.
import shutil
# subprocess runs the tools.
import subprocess

# Full path of each needed tool, or None when it is not installed (a dict comprehension).
TOOLS = {name: shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'mkvmerge', 'mkvpropedit', 'mkvextract')}
# Names of the tools that were not found; tests skip when this list is not empty.
MISSING = [name for name, found in TOOLS.items() if not found]
# A 16 byte Matroska SegmentUID written as space separated hex bytes (the form mkvmerge's --segment-uid accepts).
SEGMENT_UID = '0x11 0x22 0x33 0x44 0x55 0x66 0x77 0x88 0x99 0xaa 0xbb 0xcc 0xdd 0xee 0xff 0x01'
# A different segment UID (32 hex digits) used for the links to a previous and next file.
OTHER_UID = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'
# Fixed track UIDs, so tests can look tracks up by UID after mkvpropedit has set them.
TRACK_UIDS = (1001, 1002, 1003, 1004, 1005)
# Fixed attachment UIDs, for the same reason.
ATTACHMENT_UIDS = (7001, 7002, 7003)


# Helper: run a program and return its standard output bytes. Raises RuntimeError with the tool's own message on failure. Arguments are converted to str so paths work.
def run(*arguments):
    # Run it with stdout and stderr captured (no check=True: failure is judged below).
    result = subprocess.run(list(map(str, arguments)), capture_output=True)
    # MKVToolNix reports warnings with status 1.
    # Fail when the exit code is above the allowed value: 1 is tolerated for any program whose file name contains "mkv" (mkvmerge's warning status), 0 for all others.
    if result.returncode > (1 if 'mkv' in Path(str(arguments[0])).name else 0):
        # Raise with the program name and its error text (decode with errors="replace" so odd bytes never raise a second error).
        raise RuntimeError(f'{arguments[0]} failed: {(result.stderr or result.stdout).decode(errors="replace")}')
    # Return the standard output.
    return result.stdout


# Does this ffmpeg build have the named encoder? Needed because libvpx-vp9 is optional. Returns False when the tools are missing.
def has_encoder(name):
    # The encoder list prints names surrounded by spaces, so search for " name " in the bytes.
    return not MISSING and f' {name} '.encode() in run(TOOLS['ffmpeg'], '-hide_banner', '-encoders')


# Build the XML for one Matroska ChapterAtom (a chapter). uid: ChapterUID; start/end: seconds text like '0.000'; names: list of (text, old three-letter code, BCP 47 tag, extra country XML); inner: child chapters; extra: other flags and elements.
def _atom(uid, start, end, names, inner='', extra=''):
    # One ChapterDisplay element per name: the text, the old ISO 639-2 language code and the IETF (BCP 47) language.
    shown = ''.join(
        # Text and the legacy language code.
        f'<ChapterDisplay><ChapterString>{text}</ChapterString><ChapterLanguage>{old}</ChapterLanguage>'
        # The IETF language, then any country element; closes the display.
        f'<ChapLanguageIETF>{new}</ChapLanguageIETF>{country}</ChapterDisplay>'
        # The loop that builds each display.
        for text, old, new, country in names)
    # The chapter with its UID and start time (the 0 prefix makes 00:00:0S.mmm).
    return (f'<ChapterAtom><ChapterUID>{uid}</ChapterUID><ChapterTimeStart>00:00:0{start}</ChapterTimeStart>'
            # The end time, the extras, the displays and any nested chapters.
            f'<ChapterTimeEnd>00:00:0{end}</ChapterTimeEnd>{extra}{shown}{inner}</ChapterAtom>')


# Build the chapters XML: three editions, as described in the docstring. Returned as text for mkvmerge --chapters.
def chapter_document():
    """Three editions: default, hidden and ordered, with nested, hidden, disabled and linked chapters."""
    # Shortcut: a single English name list for a chapter title.
    plain = lambda text: [(text, 'eng', 'en', '')]
    # Edition 1: the default, visible "Theatrical cut" with two display names (English and German).
    first = (
        # Edition UID 501, flagged default.
        '<EditionEntry><EditionUID>501</EditionUID><EditionFlagDefault>1</EditionFlagDefault>'
        # Not hidden.
        '<EditionFlagHidden>0</EditionFlagHidden>'
        # Its English display name and language.
        '<EditionDisplay><EditionString>Theatrical cut</EditionString><EditionLanguageIETF>en-GB</EditionLanguageIETF>'
        # A German display name follows.
        '</EditionDisplay><EditionDisplay><EditionString>Kinofassung</EditionString>'
        # Language code of the German name.
        '<EditionLanguageIETF>de</EditionLanguageIETF></EditionDisplay>'
        # Chapter 11 "Opening" has two names and carries nested chapters.
        + _atom(11, '0.000', '1.200',
                # Its English (GB) name and country.
                [('Opening', 'eng', 'en-GB', '<ChapterCountry>gb</ChapterCountry>'),
                 # Its German name and country.
                 ('Anfang', 'ger', 'de', '<ChapterCountry>de</ChapterCountry>')],
                # Nested chapter 111 "Titles".
                inner=_atom(111, '0.000', '0.600', plain('Titles'),
                            # Nested inside it: chapter 1111 "Logo" (three levels deep).
                            inner=_atom(1111, '0.100', '0.400', plain('Logo')))
                # Chapter 112 "Prologue" is hidden.
                + _atom(112, '0.600', '1.200', plain('Prologue'), extra='<ChapterFlagHidden>1</ChapterFlagHidden>'),
                # Extra elements on chapter 11: a string UID, a skip type and a physical equivalent.
                extra='<ChapterStringUID>opening-1</ChapterStringUID><ChapterSkipType>1</ChapterSkipType>'
                      # The physical-equivalent value 60.
                      '<ChapterPhysicalEquiv>60</ChapterPhysicalEquiv>')
        # Chapter 12 "Middle" is disabled (ChapterFlagEnabled 0).
        + _atom(12, '1.200', '2.200', plain('Middle'), extra='<ChapterFlagEnabled>0</ChapterFlagEnabled>')
        # Chapter 13 "End" applies only to track 1001.
        + _atom(13, '2.200', '3.000', plain('End'),
                # Its track restriction.
                extra='<ChapterTrack><ChapterTrackNumber>1001</ChapterTrackNumber></ChapterTrack>')
        # Close the edition.
        + '</EditionEntry>')
    # Edition 2: hidden, with one chapter.
    second = ('<EditionEntry><EditionUID>502</EditionUID><EditionFlagHidden>1</EditionFlagHidden>'
              # Its display name.
              '<EditionDisplay><EditionString>Hidden extras</EditionString></EditionDisplay>'
              # The chapter "Extras".
              + _atom(21, '0.000', '3.000', plain('Extras')) + '</EditionEntry>')
    # The segment UID as hex bytes ("0x.. 0x..") built from OTHER_UID two digits at a time.
    linked = '0x' + ' 0x'.join(OTHER_UID[at:at + 2] for at in range(0, 32, 2))
    # Edition 3: ordered, meaning the chapter order defines playback order.
    third = ('<EditionEntry><EditionUID>503</EditionUID><EditionFlagOrdered>1</EditionFlagOrdered>'
             # Its display name.
             '<EditionDisplay><EditionString>Director order</EditionString></EditionDisplay>'
             # Chapter 31, "Last scene first", at the end of the timeline.
             + _atom(31, '2.000', '3.000', plain('Last scene first'))
             # Chapter 32 links to another file (ChapterSegmentUID) and edition.
             + _atom(32, '0.000', '1.000', plain('From another file'),
                     # The linked segment UID.
                     extra=f'<ChapterSegmentUID format="hex">{OTHER_UID}</ChapterSegmentUID>'
                           # The linked edition UID.
                           '<ChapterSegmentEditionUID>999</ChapterSegmentEditionUID>')
             # Chapter 33, "Menu", carries a chapter process (DVD-style command data).
             + _atom(33, '1.000', '2.000', plain('Menu'),
                     # The codec id and private data of the process.
                     extra='<ChapterProcess><ChapterProcessCodecID>1</ChapterProcessCodecID>'
                           # The private data.
                           '<ChapterProcessPrivate format="hex">30</ChapterProcessPrivate>'
                           # The command, with its time.
                           '<ChapterProcessCommand><ChapterProcessTime>1</ChapterProcessTime>'
                           # The command bytes.
                           '<ChapterProcessData format="hex">3001000000000000</ChapterProcessData>'
                           # Closing the process elements.
                           '</ChapterProcessCommand></ChapterProcess>')
             # Close the edition.
             + '</EditionEntry>')
    # The variable `linked` is not used again; this removes the name.
    del linked
    # The finished chapters document: XML header and the three editions inside a Chapters element.
    return f'<?xml version="1.0" encoding="UTF-8"?><Chapters>{first}{second}{third}</Chapters>'


# Build the tags XML. tracks: the track UIDs, so each track gets its own tag. Returns text for mkvpropedit --tags.
def tag_document(tracks):
    """Tags with every target type, several targets, nested entries, languages and binary values."""
    # Helper: one Simple tag (name and string value) with optional extras and nested Simple tags.
    def simple(name, value, extra='', inner=''):
        # The element text.
        return f'<Simple><Name>{name}</Name><String>{value}</String>{extra}{inner}</Simple>'

    # Helper: one Tag, with a Targets block and any entries.
    def tag(targets, *entries):
        # The element text with the entries joined.
        return f'<Tag><Targets>{targets}</Targets>{"".join(entries)}</Tag>'

    # Target type values with their names, from COLLECTION (70) down to SHOT (10).
    levels = ((70, 'COLLECTION'), (60, 'SEASON'), (50, 'MOVIE'), (40, 'PART'), (30, 'CHAPTER'),
              # The lower levels.
              (20, 'SCENE'), (10, 'SHOT'))
    # One tag per level, each with a value specific to that level.
    found = [tag(f'<TargetTypeValue>{value}</TargetTypeValue><TargetType>{word}</TargetType>',
                 # The tag value text and the loop over levels.
                 simple(f'LEVEL_{value}', f'Value at level {value}')) for value, word in levels]
    # A rich tag at the MOVIE level.
    found.append(tag('<TargetTypeValue>50</TargetTypeValue>',
                     # A title.
                     simple('TITLE', 'Tag title'),
                     # An artist with nested SORT_WITH and then a third level NOTE.
                     simple('ARTIST', 'Someone', inner=simple('SORT_WITH', 'One, Some',
                                                              # The third-level NOTE.
                                                              inner=simple('NOTE', 'Third level'))),
                     # A French (fre / fr-CA) COMMENT, not the default language.
                     simple('COMMENT', 'Bonjour', '<TagLanguage>fre</TagLanguage>'
                                       # The IETF language and default flag.
                                       '<TagLanguageIETF>fr-CA</TagLanguageIETF><DefaultLanguage>0</DefaultLanguage>'),
                     # A binary tag value (hex 00ff10).
                     '<Simple><Name>FINGERPRINT</Name><Binary format="hex">00ff10</Binary></Simple>'))
    # A tag aimed at edition 501.
    found.append(tag('<EditionUID>501</EditionUID>', simple('COMMENT', 'About the first edition')))
    # A tag aimed at edition 503.
    found.append(tag('<EditionUID>503</EditionUID>', simple('TITLE', 'The reordered edition')))
    # A tag aimed at chapter 11.
    found.append(tag('<ChapterUID>11</ChapterUID>', simple('COMMENT', 'About the opening')))
    # A tag aimed at two chapters at once.
    found.append(tag('<ChapterUID>111</ChapterUID><ChapterUID>112</ChapterUID>',
                     # Its entry.
                     simple('ARTIST', 'Two chapters', inner=simple('SORT_WITH', 'Chapters, Two'))))
    # A tag aimed at attachment 7002.
    found.append(tag('<AttachmentUID>7002</AttachmentUID>', simple('COMMENT', 'About the notes')))
    # One tag for each track UID.
    for position, uid in enumerate(tracks):
        # The tag about that track.
        found.append(tag(f'<TrackUID>{uid}</TrackUID>', simple('COMMENT', f'About track {position + 1}')))
    # A tag aimed at a track and a chapter together, at the CHAPTER level.
    found.append(tag(f'<TargetTypeValue>30</TargetTypeValue><TrackUID>{tracks[0]}</TrackUID>'
                     # The chapter target and the entry.
                     '<ChapterUID>12</ChapterUID>', simple('KEYWORDS', 'track and chapter')))
    # The finished tags document.
    return f'<?xml version="1.0" encoding="UTF-8"?><Tags>{"".join(found)}</Tags>'


# Build the segment info XML: a segment family and a chapter translation, as the "--segmentinfo" option of mkvmerge reads.
def segment_document():
    # Header and family start.
    return ('<?xml version="1.0" encoding="UTF-8"?><Info><SegmentFamily format="hex">'
            # Family bytes and the ChapterTranslate start.
            '0102030405060708090a0b0c0d0e0f10</SegmentFamily><ChapterTranslate>'
            # The edition it translates for.
            '<ChapterTranslateEditionUID>501</ChapterTranslateEditionUID>'
            # The codec (1 = DVD menu).
            '<ChapterTranslateCodec>1</ChapterTranslateCodec>'
            # The translation ID bytes.
            '<ChapterTranslateID format="hex">aabbccdd</ChapterTranslateID></ChapterTranslate></Info>')


# Make the elementary tracks: H.264 video, VP9 with transparency (only when the encoder exists and alpha is true), Opus, AC-3 and a SubRip subtitle. Returns the list of files. Side effect: writes the files into the folder.
def raw_tracks(folder, alpha=True):
    """Elementary streams with FFmpeg: H.264, VP9 with transparency, Opus, AC-3, SubRip and ASS."""
    # Path of the ffmpeg tool.
    ffmpeg = TOOLS['ffmpeg']
    # Picture input: a 128x96 test pattern at 25 frames per second for 3 seconds.
    picture = ('-f', 'lavfi', '-i', 'testsrc2=s=128x96:r=25:d=3')
    # Sound input: a 440 Hz tone, slightly shorter than the picture (2.9905 s) so the tracks do not end on the same instant.
    sound = ('-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=2.9905')
    # Output file for the video.
    video = folder / 'video.mkv'
    # H.264 video with bt709 colour tags, 4:2:0, two B-frames and a keyframe every 25 frames.
    run(ffmpeg, '-v', 'error', '-y', *picture, '-vf', 'setparams=color_primaries=bt709:color_trc=bt709:'
        # Continuation of the same ffmpeg call.
        'colorspace=bt709,format=yuv420p', '-c:v', 'libx264', '-bf', '2', '-g', '25', video)
    # The parts so far.
    parts = [video]
    # Add a transparent VP9 video only if requested and the encoder is installed.
    if alpha and has_encoder('libvpx-vp9'):
        # Output file.
        transparent = folder / 'alpha.mkv'
        # Encode VP9 with an alpha channel (yuva420p).
        run(ffmpeg, '-v', 'error', '-y', *picture, '-vf', 'format=yuva420p', '-c:v', 'libvpx-vp9',
            # Pixel format argument and output path.
            '-pix_fmt', 'yuva420p', transparent)
        # Add it.
        parts.append(transparent)
    # Opus audio file.
    audio = folder / 'opus.mkv'
    # Encode the tone as 2-channel Opus.
    run(ffmpeg, '-v', 'error', '-y', *sound, '-ac', '2', '-c:a', 'libopus', audio)
    # AC-3 file.
    second = folder / 'ac3.ac3'
    # Encode the tone as 192 kbit/s stereo AC-3.
    run(ffmpeg, '-v', 'error', '-y', *sound, '-ac', '2', '-c:a', 'ac3', '-b:a', '192k', second)
    # SubRip subtitle file.
    text = folder / 'words.srt'
    # Two cues: Hello and World.
    text.write_text('1\n00:00:00,200 --> 00:00:01,200\nHello\n\n2\n00:00:01,500 --> 00:00:02,500\nWorld\n\n',
                    # The file encoding.
                    encoding='utf-8')
    # Return video(s), Opus, AC-3 and the subtitle, in that order.
    return [*parts, audio, second, text]


# Make a PGS (Blu-ray picture subtitle) stream by hand. path: where to write; shown_at: (start, end) seconds for each picture. Returns the path.
def pgs_stream(path, shown_at=((0.2, 1.0), (1.4, 2.4))):
    """A small PGS subtitle stream: two pictures, each shown and then cleared (at the times given)."""
    # Helper: integer to big-endian bytes of the given width.
    def number(value, width=2):
        # int.to_bytes with 'big'.
        return value.to_bytes(width, 'big')

    # Helper: one PGS segment: "PG" magic, a 4 byte presentation timestamp in 90 kHz ticks, a 4 byte decode timestamp (zero), the segment type, a 2 byte length and the data.
    def segment(time, kind, data=b''):
        # Build the bytes as described.
        return b'PG' + number(int(time * 90000), 4) + bytes(4) + bytes((kind,)) + number(len(data)) + data

    # The output buffer.
    found = bytearray()
    # A window definition: id 1, size 16x16 at position (64,16).
    window = bytes((1, 0)) + number(16) + number(16) + number(64) + number(16)
    # For each picture to show...
    for count, (start, end) in enumerate(shown_at):
        # Sixteen lines of one colour, which compresses well.
        # A line: run of 60 pixels of palette index 1, each row 5 bytes, 16 rows.
        lines = bytes((0, 0x80 | 60, 1, 0, 0)) * 16
        # The composition: width 128, height 96, state, composition number, one object.
        shown = number(128) + number(96) + bytes((0x10,)) + number(count * 2) + bytes((0x80, 0, 0, 1))
        # The object position inside the composition.
        shown += number(0) + bytes(2) + number(16) + number(16)
        # The object data: run-length encoded pixels.
        picture = number(0) + bytes((0, 0xC0)) + number(len(lines) + 4, 3) + number(60) + number(16) + lines
        # Presentation composition and window segments at the start time.
        found += segment(start, 0x16, shown) + segment(start, 0x17, window)
        # The palette and the picture object segments.
        found += segment(start, 0x14, bytes((0, 0, 1, 235, 128, 128, 255))) + segment(start, 0x15, picture)
        # The end-of-display segment.
        found += segment(start, 0x80)
        # A second composition that clears the screen.
        cleared = number(128) + number(96) + bytes((0x10,)) + number(count * 2 + 1) + bytes((0, 0, 0, 0))
        # Clear at the end time, with window and end segments.
        found += segment(end, 0x16, cleared) + segment(end, 0x17, window) + segment(end, 0x80)
    # Write all bytes to the file.
    path.write_bytes(found)
    # Return the path.
    return path


# Make a Matroska with PGS and VobSub subtitles, both compressed, plus sound that is compressed and laced. Returns the path.
def disc_subtitle_matroska(path):
    # (The docstring below explains the sound.)
    """A picture, sound, PGS and VobSub as mkvmerge stores them: both subtitles compressed.

    The sound is compressed too, and laced, to exercise both.
    """
    # Working folder beside the output.
    folder = path.parent / f'{path.stem}-parts'
    # Create it (raises if it already exists).
    folder.mkdir()
    # Video and sound part files.
    video, sound = folder / 'video.mkv', folder / 'sound.ac3'
    # Encode a 3 second H.264 video.
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=128x96:r=25:d=3', '-c:v',
        # Pixel format and output.
        'libx264', '-pix_fmt', 'yuv420p', video)
    # Encode a tone as AC-3.
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=r=48000:d=2.9905', '-c:a', 'ac3', sound)
    # Build the PGS stream.
    pgs = pgs_stream(folder / 'words.sup')
    # Output name for the VobSub part.
    vobsub = folder / 'vobsub.mkv'
    # Convert the PGS into dvdsub (VobSub) with ffmpeg.
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-i', pgs, '-c:s', 'dvdsub', vobsub)
    # Mux everything with mkvmerge; zlib compression on the video track (track 0).
    run(TOOLS['mkvmerge'], '--quiet', '-o', path, video, '--compression', '0:zlib', sound, pgs, vobsub)
    # Return the path.
    return path


# Build one Matroska with editions, linked chapters, tags, attachments, segment links and many track properties; alpha=False skips the VP9 transparent track. Returns the path.
def rich_matroska(path, alpha=True):
    """One file with editions, linked chapters, tags, attachments, segment links and many track properties."""
    # Working folder beside the output.
    folder = path.parent / f'{path.stem}-parts'
    # Create it.
    folder.mkdir()
    # Make the elementary tracks.
    parts = raw_tracks(folder, alpha)
    # Five parts means the transparent track is present.
    has_alpha = len(parts) == 5
    # Attachment file names: font, notes, cover.
    names = ('font.ttf', 'notes.txt', 'cover.jpg')
    # A fake font file: a TrueType-like header plus all byte values.
    (folder / names[0]).write_bytes(b'\0\1\0\0' + bytes(range(256)))
    # A plain text note.
    (folder / names[1]).write_text('Notes kept with the file.\n', encoding='utf-8')
    # A red 32x32 JPEG cover made by ffmpeg.
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=32x32', '-frames:v', '1',
        # The JPEG output arguments.
        '-update', '1', folder / names[2])
    # Write the chapters and segment info XML files.
    for name, text in (('chapters.xml', chapter_document()), ('info.xml', segment_document())):
        # The content.
        (folder / name).write_text(text, encoding='utf-8')
    # The mkvmerge command: title, date, segment UID.
    command = [TOOLS['mkvmerge'], '--quiet', '-o', path, '--title', 'Segment title',
               # The date and segment UID.
               '--date', '2020-05-04T03:02:01Z', '--segment-uid', SEGMENT_UID,
               # Links to previous and next segments (the next uses the reversed UID).
               '--link-to-previous', OTHER_UID, '--link-to-next', OTHER_UID[::-1],
               # The segment info and chapters files.
               '--segmentinfo', folder / 'info.xml', '--chapters', folder / 'chapters.xml']
    # Video track options: name, language, display size, cropping, field order, stereo mode...
    video = ('--track-name', '0:Main picture', '--language', '0:en-US', '--display-dimensions', '0:16x9',
             # Cropping, field order and stereo mode.
             '--cropping', '0:2,4,6,8', '--field-order', '0:1', '--stereo-mode', '0:1',
             # Colour description: matrix, range and transfer characteristics.
             '--colour-matrix-coefficients', '0:9', '--colour-range', '0:1', '--colour-transfer-characteristics',
             # Primaries, content light level.
             '0:16', '--colour-primaries', '0:9', '--max-content-light', '0:1000', '--max-frame-light', '0:400',
             # Mastering display chromaticity.
             '--chromaticity-coordinates', '0:0.708,0.292,0.17,0.797,0.131,0.046',
             # White point and luminance.
             '--white-colour-coordinates', '0:0.3127,0.329', '--max-luminance', '0:1000',
             # Minimum luminance, chroma siting and projection.
             '--min-luminance', '0:0.005', '--chroma-siting', '0:1,2', '--projection-type', '0:0',
             # Projection pose angles.
             '--projection-pose-yaw', '0:0', '--projection-pose-pitch', '0:0', '--projection-pose-roll', '0:90',
             # Original-language flag and enabled flag.
             '--original-flag', '0:1', '--track-enabled-flag', '0:1')
    # Append the video options and the first part.
    command += [*video, parts[0]]
    # Track part index.
    position = 1
    # With a transparent track...
    if has_alpha:
        # ...add its options and file.
        command += ['--track-name', '0:Transparent picture', '--default-track-flag', '0:0', parts[position]]
        # Next part.
        position += 1
    # Opus sound: name, language zh-Hant-TW, hearing impaired and commentary flags, default.
    command += ['--track-name', '0:Opus sound', '--language', '0:zh-Hant-TW', '--hearing-impaired-flag', '0:1',
                # The default flag and part.
                '--commentary-flag', '0:1', '--default-track-flag', '0:1', parts[position],
                # Second sound (AC-3): name, Portuguese, delayed 480 ms.
                '--track-name', '0:Described sound', '--language', '0:pt-BR', '--sync', '0:480',
                # Flags for visually impaired, not default, not forced.
                '--visual-impaired-flag', '0:1', '--default-track-flag', '0:0', '--forced-display-flag', '0:0',
                # Its file.
                parts[position + 1],
                # Subtitle track named Words, Serbian Latin, zlib compressed.
                '--track-name', '0:Words', '--language', '0:sr-Latn', '--compression', '0:zlib',
                # Forced, text description and not default.
                '--forced-display-flag', '0:1', '--text-descriptions-flag', '0:1', '--default-track-flag', '0:0',
                # Its file.
                parts[position + 2]]
    # Attachments: font with description and MIME type.
    command += ['--attachment-description', 'A font', '--attachment-mime-type', 'font/ttf',
                # Attach the font.
                '--attach-file', folder / names[0],
                # Notes.
                '--attachment-description', 'Notes', '--attachment-mime-type', 'text/plain',
                # Attach the notes.
                '--attach-file', folder / names[1],
                # Cover: JPEG.
                '--attachment-mime-type', 'image/jpeg', '--attach-file', folder / names[2]]
    # Run mkvmerge.
    run(*command)
    # The track UIDs to set: five with the alpha track, four without.
    uids = TRACK_UIDS[:5 if has_alpha else 4]
    # mkvpropedit: segment, previous and next file names.
    edit = [TOOLS['mkvpropedit'], '--quiet', path, '--edit', 'info', '--set', 'segment-filename=this.mkv',
            # Next file name.
            '--set', 'prev-filename=before.mkv', '--set', 'next-filename=after.mkv']
    # For each track number...
    for number, uid in enumerate(uids, 1):
        # ...set its fixed UID.
        edit += ['--edit', f'track:{number}', '--set', f'track-uid={uid}']
    # Track 1 gets a codec name, an aspect ratio type and interlacing.
    edit += ['--edit', 'track:1', '--set', 'codec-name=Advanced video', '--set', 'aspect-ratio-type=2',
             # Interlaced flag.
             '--set', 'interlaced=1']
    # The audio track number (position of the first sound).
    audio = 2 if not has_alpha else 3
    # Set emphasis and output sampling frequency on the second audio track.
    edit += ['--edit', f'track:{audio + 1}', '--set', 'emphasis=1', '--set', 'output-sampling-frequency=48000']
    # Attachments: give each its fixed UID and file name.
    for number, (name, uid) in enumerate(zip(names, ATTACHMENT_UIDS), 1):
        # Update the attachment by UID.
        edit += ['--attachment-uid', uid, '--update-attachment', f'name:{name}']
    # Run mkvpropedit.
    run(*edit)
    # Write the tags document using the UIDs.
    (folder / 'tags.xml').write_text(tag_document(uids), encoding='utf-8')
    # Attach it with mkvpropedit.
    run(TOOLS['mkvpropedit'], '--quiet', path, '--tags', f'all:{folder / "tags.xml"}')
    # Return the path.
    return path
