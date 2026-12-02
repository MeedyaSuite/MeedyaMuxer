# Make Matroska files that use every advanced feature a copy must keep (D-058, #130).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small generated files only. Nothing here uses real recordings or plays anything."""
from pathlib import Path
import shutil
import subprocess

TOOLS = {name: shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'mkvmerge', 'mkvpropedit', 'mkvextract')}
MISSING = [name for name, found in TOOLS.items() if not found]
SEGMENT_UID = '0x11 0x22 0x33 0x44 0x55 0x66 0x77 0x88 0x99 0xaa 0xbb 0xcc 0xdd 0xee 0xff 0x01'
OTHER_UID = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'
TRACK_UIDS = (1001, 1002, 1003, 1004, 1005)
ATTACHMENT_UIDS = (7001, 7002, 7003)


def run(*arguments):
    result = subprocess.run(list(map(str, arguments)), capture_output=True)
    # MKVToolNix reports warnings with status 1.
    if result.returncode > (1 if 'mkv' in Path(str(arguments[0])).name else 0):
        raise RuntimeError(f'{arguments[0]} failed: {(result.stderr or result.stdout).decode(errors="replace")}')
    return result.stdout


def has_encoder(name):
    return not MISSING and f' {name} '.encode() in run(TOOLS['ffmpeg'], '-hide_banner', '-encoders')


def _atom(uid, start, end, names, inner='', extra=''):
    shown = ''.join(
        f'<ChapterDisplay><ChapterString>{text}</ChapterString><ChapterLanguage>{old}</ChapterLanguage>'
        f'<ChapLanguageIETF>{new}</ChapLanguageIETF>{country}</ChapterDisplay>'
        for text, old, new, country in names)
    return (f'<ChapterAtom><ChapterUID>{uid}</ChapterUID><ChapterTimeStart>00:00:0{start}</ChapterTimeStart>'
            f'<ChapterTimeEnd>00:00:0{end}</ChapterTimeEnd>{extra}{shown}{inner}</ChapterAtom>')


def chapter_document():
    """Three editions: default, hidden and ordered, with nested, hidden, disabled and linked chapters."""
    plain = lambda text: [(text, 'eng', 'en', '')]
    first = (
        '<EditionEntry><EditionUID>501</EditionUID><EditionFlagDefault>1</EditionFlagDefault>'
        '<EditionFlagHidden>0</EditionFlagHidden>'
        '<EditionDisplay><EditionString>Theatrical cut</EditionString><EditionLanguageIETF>en-GB</EditionLanguageIETF>'
        '</EditionDisplay><EditionDisplay><EditionString>Kinofassung</EditionString>'
        '<EditionLanguageIETF>de</EditionLanguageIETF></EditionDisplay>'
        + _atom(11, '0.000', '1.200',
                [('Opening', 'eng', 'en-GB', '<ChapterCountry>gb</ChapterCountry>'),
                 ('Anfang', 'ger', 'de', '<ChapterCountry>de</ChapterCountry>')],
                inner=_atom(111, '0.000', '0.600', plain('Titles'),
                            inner=_atom(1111, '0.100', '0.400', plain('Logo')))
                + _atom(112, '0.600', '1.200', plain('Prologue'), extra='<ChapterFlagHidden>1</ChapterFlagHidden>'),
                extra='<ChapterStringUID>opening-1</ChapterStringUID><ChapterSkipType>1</ChapterSkipType>'
                      '<ChapterPhysicalEquiv>60</ChapterPhysicalEquiv>')
        + _atom(12, '1.200', '2.200', plain('Middle'), extra='<ChapterFlagEnabled>0</ChapterFlagEnabled>')
        + _atom(13, '2.200', '3.000', plain('End'),
                extra='<ChapterTrack><ChapterTrackNumber>1001</ChapterTrackNumber></ChapterTrack>')
        + '</EditionEntry>')
    second = ('<EditionEntry><EditionUID>502</EditionUID><EditionFlagHidden>1</EditionFlagHidden>'
              '<EditionDisplay><EditionString>Hidden extras</EditionString></EditionDisplay>'
              + _atom(21, '0.000', '3.000', plain('Extras')) + '</EditionEntry>')
    linked = '0x' + ' 0x'.join(OTHER_UID[at:at + 2] for at in range(0, 32, 2))
    third = ('<EditionEntry><EditionUID>503</EditionUID><EditionFlagOrdered>1</EditionFlagOrdered>'
             '<EditionDisplay><EditionString>Director order</EditionString></EditionDisplay>'
             + _atom(31, '2.000', '3.000', plain('Last scene first'))
             + _atom(32, '0.000', '1.000', plain('From another file'),
                     extra=f'<ChapterSegmentUID format="hex">{OTHER_UID}</ChapterSegmentUID>'
                           '<ChapterSegmentEditionUID>999</ChapterSegmentEditionUID>')
             + _atom(33, '1.000', '2.000', plain('Menu'),
                     extra='<ChapterProcess><ChapterProcessCodecID>1</ChapterProcessCodecID>'
                           '<ChapterProcessPrivate format="hex">30</ChapterProcessPrivate>'
                           '<ChapterProcessCommand><ChapterProcessTime>1</ChapterProcessTime>'
                           '<ChapterProcessData format="hex">3001000000000000</ChapterProcessData>'
                           '</ChapterProcessCommand></ChapterProcess>')
             + '</EditionEntry>')
    del linked
    return f'<?xml version="1.0" encoding="UTF-8"?><Chapters>{first}{second}{third}</Chapters>'


def tag_document(tracks):
    """Tags with every target type, several targets, nested entries, languages and binary values."""
    def simple(name, value, extra='', inner=''):
        return f'<Simple><Name>{name}</Name><String>{value}</String>{extra}{inner}</Simple>'

    def tag(targets, *entries):
        return f'<Tag><Targets>{targets}</Targets>{"".join(entries)}</Tag>'

    levels = ((70, 'COLLECTION'), (60, 'SEASON'), (50, 'MOVIE'), (40, 'PART'), (30, 'CHAPTER'),
              (20, 'SCENE'), (10, 'SHOT'))
    found = [tag(f'<TargetTypeValue>{value}</TargetTypeValue><TargetType>{word}</TargetType>',
                 simple(f'LEVEL_{value}', f'Value at level {value}')) for value, word in levels]
    found.append(tag('<TargetTypeValue>50</TargetTypeValue>',
                     simple('TITLE', 'Tag title'),
                     simple('ARTIST', 'Someone', inner=simple('SORT_WITH', 'One, Some',
                                                              inner=simple('NOTE', 'Third level'))),
                     simple('COMMENT', 'Bonjour', '<TagLanguage>fre</TagLanguage>'
                                       '<TagLanguageIETF>fr-CA</TagLanguageIETF><DefaultLanguage>0</DefaultLanguage>'),
                     '<Simple><Name>FINGERPRINT</Name><Binary format="hex">00ff10</Binary></Simple>'))
    found.append(tag('<EditionUID>501</EditionUID>', simple('COMMENT', 'About the first edition')))
    found.append(tag('<EditionUID>503</EditionUID>', simple('TITLE', 'The reordered edition')))
    found.append(tag('<ChapterUID>11</ChapterUID>', simple('COMMENT', 'About the opening')))
    found.append(tag('<ChapterUID>111</ChapterUID><ChapterUID>112</ChapterUID>',
                     simple('ARTIST', 'Two chapters', inner=simple('SORT_WITH', 'Chapters, Two'))))
    found.append(tag('<AttachmentUID>7002</AttachmentUID>', simple('COMMENT', 'About the notes')))
    for position, uid in enumerate(tracks):
        found.append(tag(f'<TrackUID>{uid}</TrackUID>', simple('COMMENT', f'About track {position + 1}')))
    found.append(tag(f'<TargetTypeValue>30</TargetTypeValue><TrackUID>{tracks[0]}</TrackUID>'
                     '<ChapterUID>12</ChapterUID>', simple('KEYWORDS', 'track and chapter')))
    return f'<?xml version="1.0" encoding="UTF-8"?><Tags>{"".join(found)}</Tags>'


def segment_document():
    return ('<?xml version="1.0" encoding="UTF-8"?><Info><SegmentFamily format="hex">'
            '0102030405060708090a0b0c0d0e0f10</SegmentFamily><ChapterTranslate>'
            '<ChapterTranslateEditionUID>501</ChapterTranslateEditionUID>'
            '<ChapterTranslateCodec>1</ChapterTranslateCodec>'
            '<ChapterTranslateID format="hex">aabbccdd</ChapterTranslateID></ChapterTranslate></Info>')


def raw_tracks(folder, alpha=True):
    """Elementary streams with FFmpeg: H.264, VP9 with transparency, Opus, AC-3, SubRip and ASS."""
    ffmpeg = TOOLS['ffmpeg']
    picture = ('-f', 'lavfi', '-i', 'testsrc2=s=128x96:r=25:d=3')
    sound = ('-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=2.9905')
    video = folder / 'video.mkv'
    run(ffmpeg, '-v', 'error', '-y', *picture, '-vf', 'setparams=color_primaries=bt709:color_trc=bt709:'
        'colorspace=bt709,format=yuv420p', '-c:v', 'libx264', '-bf', '2', '-g', '25', video)
    parts = [video]
    if alpha and has_encoder('libvpx-vp9'):
        transparent = folder / 'alpha.mkv'
        run(ffmpeg, '-v', 'error', '-y', *picture, '-vf', 'format=yuva420p', '-c:v', 'libvpx-vp9',
            '-pix_fmt', 'yuva420p', transparent)
        parts.append(transparent)
    audio = folder / 'opus.mkv'
    run(ffmpeg, '-v', 'error', '-y', *sound, '-ac', '2', '-c:a', 'libopus', audio)
    second = folder / 'ac3.ac3'
    run(ffmpeg, '-v', 'error', '-y', *sound, '-ac', '2', '-c:a', 'ac3', '-b:a', '192k', second)
    text = folder / 'words.srt'
    text.write_text('1\n00:00:00,200 --> 00:00:01,200\nHello\n\n2\n00:00:01,500 --> 00:00:02,500\nWorld\n\n',
                    encoding='utf-8')
    return [*parts, audio, second, text]


def pgs_stream(path, shown_at=((0.2, 1.0), (1.4, 2.4))):
    """A small PGS subtitle stream: two pictures, each shown and then cleared (at the times given)."""
    def number(value, width=2):
        return value.to_bytes(width, 'big')

    def segment(time, kind, data=b''):
        return b'PG' + number(int(time * 90000), 4) + bytes(4) + bytes((kind,)) + number(len(data)) + data

    found = bytearray()
    window = bytes((1, 0)) + number(16) + number(16) + number(64) + number(16)
    for count, (start, end) in enumerate(shown_at):
        # Sixteen lines of one colour, which compresses well.
        lines = bytes((0, 0x80 | 60, 1, 0, 0)) * 16
        shown = number(128) + number(96) + bytes((0x10,)) + number(count * 2) + bytes((0x80, 0, 0, 1))
        shown += number(0) + bytes(2) + number(16) + number(16)
        picture = number(0) + bytes((0, 0xC0)) + number(len(lines) + 4, 3) + number(60) + number(16) + lines
        found += segment(start, 0x16, shown) + segment(start, 0x17, window)
        found += segment(start, 0x14, bytes((0, 0, 1, 235, 128, 128, 255))) + segment(start, 0x15, picture)
        found += segment(start, 0x80)
        cleared = number(128) + number(96) + bytes((0x10,)) + number(count * 2 + 1) + bytes((0, 0, 0, 0))
        found += segment(end, 0x16, cleared) + segment(end, 0x17, window) + segment(end, 0x80)
    path.write_bytes(found)
    return path


def disc_subtitle_matroska(path):
    """A picture, sound, PGS and VobSub as mkvmerge stores them: both subtitles compressed.

    The sound is compressed too, and laced, to exercise both.
    """
    folder = path.parent / f'{path.stem}-parts'
    folder.mkdir()
    video, sound = folder / 'video.mkv', folder / 'sound.ac3'
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=128x96:r=25:d=3', '-c:v',
        'libx264', '-pix_fmt', 'yuv420p', video)
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=r=48000:d=2.9905', '-c:a', 'ac3', sound)
    pgs = pgs_stream(folder / 'words.sup')
    vobsub = folder / 'vobsub.mkv'
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-i', pgs, '-c:s', 'dvdsub', vobsub)
    run(TOOLS['mkvmerge'], '--quiet', '-o', path, video, '--compression', '0:zlib', sound, pgs, vobsub)
    return path


def rich_matroska(path, alpha=True):
    """One file with editions, linked chapters, tags, attachments, segment links and many track properties."""
    folder = path.parent / f'{path.stem}-parts'
    folder.mkdir()
    parts = raw_tracks(folder, alpha)
    has_alpha = len(parts) == 5
    names = ('font.ttf', 'notes.txt', 'cover.jpg')
    (folder / names[0]).write_bytes(b'\0\1\0\0' + bytes(range(256)))
    (folder / names[1]).write_text('Notes kept with the file.\n', encoding='utf-8')
    run(TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=32x32', '-frames:v', '1',
        '-update', '1', folder / names[2])
    for name, text in (('chapters.xml', chapter_document()), ('info.xml', segment_document())):
        (folder / name).write_text(text, encoding='utf-8')
    command = [TOOLS['mkvmerge'], '--quiet', '-o', path, '--title', 'Segment title',
               '--date', '2020-05-04T03:02:01Z', '--segment-uid', SEGMENT_UID,
               '--link-to-previous', OTHER_UID, '--link-to-next', OTHER_UID[::-1],
               '--segmentinfo', folder / 'info.xml', '--chapters', folder / 'chapters.xml']
    video = ('--track-name', '0:Main picture', '--language', '0:en-US', '--display-dimensions', '0:16x9',
             '--cropping', '0:2,4,6,8', '--field-order', '0:1', '--stereo-mode', '0:1',
             '--colour-matrix-coefficients', '0:9', '--colour-range', '0:1', '--colour-transfer-characteristics',
             '0:16', '--colour-primaries', '0:9', '--max-content-light', '0:1000', '--max-frame-light', '0:400',
             '--chromaticity-coordinates', '0:0.708,0.292,0.17,0.797,0.131,0.046',
             '--white-colour-coordinates', '0:0.3127,0.329', '--max-luminance', '0:1000',
             '--min-luminance', '0:0.005', '--chroma-siting', '0:1,2', '--projection-type', '0:0',
             '--projection-pose-yaw', '0:0', '--projection-pose-pitch', '0:0', '--projection-pose-roll', '0:90',
             '--original-flag', '0:1', '--track-enabled-flag', '0:1')
    command += [*video, parts[0]]
    position = 1
    if has_alpha:
        command += ['--track-name', '0:Transparent picture', '--default-track-flag', '0:0', parts[position]]
        position += 1
    command += ['--track-name', '0:Opus sound', '--language', '0:zh-Hant-TW', '--hearing-impaired-flag', '0:1',
                '--commentary-flag', '0:1', '--default-track-flag', '0:1', parts[position],
                '--track-name', '0:Described sound', '--language', '0:pt-BR', '--sync', '0:480',
                '--visual-impaired-flag', '0:1', '--default-track-flag', '0:0', '--forced-display-flag', '0:0',
                parts[position + 1],
                '--track-name', '0:Words', '--language', '0:sr-Latn', '--compression', '0:zlib',
                '--forced-display-flag', '0:1', '--text-descriptions-flag', '0:1', '--default-track-flag', '0:0',
                parts[position + 2]]
    command += ['--attachment-description', 'A font', '--attachment-mime-type', 'font/ttf',
                '--attach-file', folder / names[0],
                '--attachment-description', 'Notes', '--attachment-mime-type', 'text/plain',
                '--attach-file', folder / names[1],
                '--attachment-mime-type', 'image/jpeg', '--attach-file', folder / names[2]]
    run(*command)
    uids = TRACK_UIDS[:5 if has_alpha else 4]
    edit = [TOOLS['mkvpropedit'], '--quiet', path, '--edit', 'info', '--set', 'segment-filename=this.mkv',
            '--set', 'prev-filename=before.mkv', '--set', 'next-filename=after.mkv']
    for number, uid in enumerate(uids, 1):
        edit += ['--edit', f'track:{number}', '--set', f'track-uid={uid}']
    edit += ['--edit', 'track:1', '--set', 'codec-name=Advanced video', '--set', 'aspect-ratio-type=2',
             '--set', 'interlaced=1']
    audio = 2 if not has_alpha else 3
    edit += ['--edit', f'track:{audio + 1}', '--set', 'emphasis=1', '--set', 'output-sampling-frequency=48000']
    for number, (name, uid) in enumerate(zip(names, ATTACHMENT_UIDS), 1):
        edit += ['--attachment-uid', uid, '--update-attachment', f'name:{name}']
    run(*edit)
    (folder / 'tags.xml').write_text(tag_document(uids), encoding='utf-8')
    run(TOOLS['mkvpropedit'], '--quiet', path, '--tags', f'all:{folder / "tags.xml"}')
    return path
