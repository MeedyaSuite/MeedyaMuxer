# Generated files with chapters for the chapter editor's tests (packages C1 to C5). Nothing here uses real media.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: shared test fixtures. Chapter tests (test_chapter_*.py, test_chapters_*.py) import this module as 'fx'
# to get Matroska chapter XML samples (RICH, ORDERED, LINKED, ORDERED_SWAPPED), a flat chapter list (FLAT), the paths of the
# media tools (TOOLS, HAVE_MKV) and helpers that build real small MKV and MP4 files with those chapters (with_xml, flat_mp4).
# The sound and pictures come from media_fixtures (FFmpeg test patterns), so no real recording is involved. Matroska chapter
# format: https://www.matroska.org/technical/chapters.html
from pathlib import Path  # builds the fixture file paths
# shutil finds tools on the PATH and copies files.
import shutil
# subprocess runs mkvmerge and FFmpeg.
import subprocess
# sys.path is extended below so the shared fixtures can be imported.
import sys

# Put src/ on the import path so tests can import the app's own modules; parents[1] is the project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Also the tests folder itself, so media_fixtures can be imported by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# media_fixtures: the shared FFmpeg clip generator (make_clip, add_text, run).
import media_fixtures as media

# Paths of the three MKVToolNix programs (mkvmerge builds MKV, mkvextract reads parts out, mkvpropedit edits in place); None for any that is missing.
MKVMERGE, MKVEXTRACT, MKVPROPEDIT = (shutil.which(name) for name in ('mkvmerge', 'mkvextract', 'mkvpropedit'))
# Every external program the worker may be handed. ffprobe and ffmpeg may be None; tests that need them check first.
TOOLS = {'ffprobe': shutil.which('ffprobe'), 'ffmpeg': media.FFMPEG, 'mkvextract': MKVEXTRACT,
         'mkvpropedit': MKVPROPEDIT, 'mkvmerge': MKVMERGE}
# True only when all three MKVToolNix programs exist; MKV tests skip when it is False.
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

# A pair of editions for the ordered-chapter tests: the first is 'ordered' (EditionFlagOrdered=1: chapters define what plays and in which order), the second a plain edition.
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
# LINKED is ORDERED with an extra ChapterSegmentUID inserted after the first chapter's UID. str.replace is used so the two samples stay in step.
LINKED = ORDERED.replace('<ChapterUID>9101</ChapterUID>', '<ChapterUID>9101</ChapterUID>\n'
                         '      <ChapterSegmentUID format="hex">00112233445566778899aabbccddeeff</ChapterSegmentUID>')

# An ordered set of the file's own parts played out of file order: B (2 to 4 s) first, then A (0 to 2 s).
# ORDERED_SWAPPED replaces the first chapter (Part A, 0-2 s) with Part B (2-4 s) then Part A (0-2 s): same two parts, reversed play order.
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

# A simple two-chapter list in the (start ms, end ms, title) form that media.add_text takes: Intro 0-1.5 s and Main 1.5-4 s.
FLAT = [(0, 1500, 'Intro'), (1500, 4000, 'Main')]


# Runs an external command and returns its standard output as bytes; raises CalledProcessError on failure.
# Thin wrapper over media_fixtures.run so tests using fx need not import both.
def run(*arguments):
    # Delegate to the shared runner (which converts every argument to text).
    return media.run(*arguments)


# Makes a small generated video clip in the folder. Inputs: folder, file name (its extension picks the container), codec
# kind, length in seconds and whether to add sound. Output: the path. Side effect: runs FFmpeg.
def clip(folder, name='base.mp4', kind=media.H264, seconds=4, sound=True):
    # Number 0 picks the first of the generated variants of that kind; the rest of the settings are the shared defaults.
    return media.make_clip(Path(folder) / name, kind, 0, seconds=seconds, sound=sound)


# Builds a Matroska file whose chapters are exactly the XML given, so tests can check how each construct is read or saved.
# Inputs: folder, chapter XML text, output name, optional source clip (made if omitted) and its length. Output: the MKV path.
# Side effects: writes the XML and the MKV into the folder; runs mkvmerge (check=True raises if it fails).
def with_xml(folder, xml, name='rich.mkv', source=None, seconds=4):
    """An MKV made by mkvmerge from a generated clip with this chapter XML."""
    # Use the clip given, or make a short MP4 one named after the target.
    source = source or clip(folder, f'src-{name}.mp4', seconds=seconds)
    # The chapter XML is saved next to the output.
    document = Path(folder) / f'{name}.xml'
    # UTF-8, because the XML declares UTF-8.
    document.write_text(xml, encoding='utf-8')
    # The finished MKV path.
    target = Path(folder) / name
    # mkvmerge: -o output, --chapters reads the XML file; the clip is the input. capture_output keeps its messages out of the test log.
    subprocess.run([MKVMERGE, '-o', str(target), '--chapters', str(document), str(source)], check=True,
                   capture_output=True)
    # Return the path of the new file.
    return target


# Builds an MP4, MOV or M4A (by file name) with chapters written by FFmpeg: a text chapter track plus a Nero 'chpl' list.
# Inputs: folder, name, chapters as (start ms, end ms, title) and an optional source clip. Output: the path.
# Side effects: makes helper files in the folder and runs FFmpeg.
def flat_mp4(folder, name='flat.mp4', chapters=FLAT, source=None):
    """An MP4 (or MOV or M4A, by name) with FFmpeg's own chapter track and Nero list."""
    # Use the clip given, or make a short MP4 one.
    source = source or clip(folder, f'src-{name}.mp4')
    # First put the chapters in a Matroska copy; FFmpeg turns Matroska chapters into MP4 chapter data when it remuxes.
    mkv = media.add_text(source, Path(folder) / f'{name}.mkv', chapters=chapters)
    # The finished file path.
    target = Path(folder) / name
    # An .m4a is audio only, so drop the video with -vn; other types keep every stream.
    extra = ['-vn'] if target.suffix == '.m4a' else []
    # FFmpeg: quiet (-v error), no keyboard input (-nostdin), overwrite (-y); copy all streams (-map 0, -c copy) and carry the chapters over (-map_chapters 0); extra is empty or -vn.
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mkv, '-map', '0', *extra, '-map_chapters', '0', '-c', 'copy',
        target)
    # The finished file path.
    return target
