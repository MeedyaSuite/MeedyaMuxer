# Generated files with chapters for the chapter editor's tests (packages C1 to C5). Nothing here uses real media.
# Copyright © 2026 MWBM Partners. All rights reserved.
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media

MKVMERGE, MKVEXTRACT, MKVPROPEDIT = (shutil.which(name) for name in ('mkvmerge', 'mkvextract', 'mkvpropedit'))
TOOLS = {'ffprobe': shutil.which('ffprobe'), 'ffmpeg': media.FFMPEG, 'mkvextract': MKVEXTRACT,
         'mkvpropedit': MKVPROPEDIT, 'mkvmerge': MKVMERGE}
HAVE_MKV = bool(MKVMERGE and MKVEXTRACT and MKVPROPEDIT)

# Two sets; the first has nesting, two languages on one chapter, a hidden and a disabled chapter; a first chapter at
# one second and gaps. Ends are inside a four-second clip.
RICH = """<?xml version="1.0" encoding="UTF-8"?>
<Chapters>
  <EditionEntry>
    <EditionUID>1111</EditionUID>
    <EditionFlagDefault>1</EditionFlagDefault>
    <EditionFlagHidden>0</EditionFlagHidden>
    <EditionDisplay><EditionString>Main cut</EditionString><EditionLanguageIETF>en</EditionLanguageIETF></EditionDisplay>
    <ChapterAtom>
      <ChapterUID>101</ChapterUID>
      <ChapterTimeStart>00:00:01.000000000</ChapterTimeStart>
      <ChapterTimeEnd>00:00:02.000000000</ChapterTimeEnd>
      <ChapterDisplay><ChapterString>One</ChapterString><ChapterLanguage>eng</ChapterLanguage><ChapLanguageIETF>en</ChapLanguageIETF></ChapterDisplay>
      <ChapterDisplay><ChapterString>Un</ChapterString><ChapterLanguage>fre</ChapterLanguage><ChapLanguageIETF>fr</ChapLanguageIETF></ChapterDisplay>
      <ChapterAtom>
        <ChapterUID>1011</ChapterUID>
        <ChapterTimeStart>00:00:01.200000000</ChapterTimeStart>
        <ChapterTimeEnd>00:00:01.800000000</ChapterTimeEnd>
        <ChapterDisplay><ChapterString>One-sub</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
      </ChapterAtom>
    </ChapterAtom>
    <ChapterAtom>
      <ChapterUID>102</ChapterUID>
      <ChapterFlagHidden>1</ChapterFlagHidden>
      <ChapterTimeStart>00:00:02.500000000</ChapterTimeStart>
      <ChapterDisplay><ChapterString>Two hidden</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
    <ChapterAtom>
      <ChapterUID>103</ChapterUID>
      <ChapterFlagEnabled>0</ChapterFlagEnabled>
      <ChapterTimeStart>00:00:03.000000000</ChapterTimeStart>
      <ChapterDisplay><ChapterString>Three disabled</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
  </EditionEntry>
  <EditionEntry>
    <EditionUID>2222</EditionUID>
    <EditionFlagDefault>0</EditionFlagDefault>
    <EditionFlagHidden>0</EditionFlagHidden>
    <ChapterAtom>
      <ChapterUID>201</ChapterUID>
      <ChapterTimeStart>00:00:00.500000000</ChapterTimeStart>
      <ChapterDisplay><ChapterString>Second set</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
  </EditionEntry>
</Chapters>
"""

ORDERED = """<?xml version="1.0" encoding="UTF-8"?>
<Chapters>
  <EditionEntry>
    <EditionUID>9001</EditionUID>
    <EditionFlagDefault>0</EditionFlagDefault>
    <EditionFlagHidden>0</EditionFlagHidden>
    <EditionFlagOrdered>1</EditionFlagOrdered>
    <ChapterAtom>
      <ChapterUID>9101</ChapterUID>
      <ChapterTimeStart>00:00:00.000000000</ChapterTimeStart>
      <ChapterTimeEnd>00:00:02.000000000</ChapterTimeEnd>
      <ChapterDisplay><ChapterString>Part A</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
  </EditionEntry>
  <EditionEntry>
    <EditionUID>9002</EditionUID>
    <EditionFlagDefault>1</EditionFlagDefault>
    <EditionFlagHidden>0</EditionFlagHidden>
    <ChapterAtom>
      <ChapterUID>9201</ChapterUID>
      <ChapterTimeStart>00:00:00.000000000</ChapterTimeStart>
      <ChapterDisplay><ChapterString>Plain</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
  </EditionEntry>
</Chapters>
"""

# The same set with a segment link in its first chapter: it pulls in part of another file, so it stays read-only (D-238).
LINKED = ORDERED.replace('<ChapterUID>9101</ChapterUID>', '<ChapterUID>9101</ChapterUID>\n'
                         '      <ChapterSegmentUID format="hex">00112233445566778899aabbccddeeff</ChapterSegmentUID>')

# An ordered set of the file's own parts played out of file order: B (2 to 4 s) first, then A (0 to 2 s).
ORDERED_SWAPPED = ORDERED.replace("""      <ChapterTimeStart>00:00:00.000000000</ChapterTimeStart>
      <ChapterTimeEnd>00:00:02.000000000</ChapterTimeEnd>
      <ChapterDisplay><ChapterString>Part A</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>""", """      <ChapterTimeStart>00:00:02.000000000</ChapterTimeStart>
      <ChapterTimeEnd>00:00:04.000000000</ChapterTimeEnd>
      <ChapterDisplay><ChapterString>Part B</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>
    <ChapterAtom>
      <ChapterUID>9102</ChapterUID>
      <ChapterTimeStart>00:00:00.000000000</ChapterTimeStart>
      <ChapterTimeEnd>00:00:02.000000000</ChapterTimeEnd>
      <ChapterDisplay><ChapterString>Part A</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay>
    </ChapterAtom>""")

FLAT = [(0, 1500, 'Intro'), (1500, 4000, 'Main')]


def run(*arguments):
    return media.run(*arguments)


def clip(folder, name='base.mp4', kind=media.H264, seconds=4, sound=True):
    return media.make_clip(Path(folder) / name, kind, 0, seconds=seconds, sound=sound)


def with_xml(folder, xml, name='rich.mkv', source=None, seconds=4):
    """An MKV made by mkvmerge from a generated clip with this chapter XML."""
    source = source or clip(folder, f'src-{name}.mp4', seconds=seconds)
    document = Path(folder) / f'{name}.xml'
    document.write_text(xml, encoding='utf-8')
    target = Path(folder) / name
    subprocess.run([MKVMERGE, '-o', str(target), '--chapters', str(document), str(source)], check=True,
                   capture_output=True)
    return target


def flat_mp4(folder, name='flat.mp4', chapters=FLAT, source=None):
    """An MP4 (or MOV or M4A, by name) with FFmpeg's own chapter track and Nero list."""
    source = source or clip(folder, f'src-{name}.mp4')
    mkv = media.add_text(source, Path(folder) / f'{name}.mkv', chapters=chapters)
    target = Path(folder) / name
    extra = ['-vn'] if target.suffix == '.m4a' else []
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mkv, '-map', '0', *extra, '-map_chapters', '0', '-c', 'copy',
        target)
    return target
