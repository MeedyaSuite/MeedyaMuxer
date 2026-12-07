# Round trips for chapter times in every writer and export: what is read back equals what the editor showed (D-235, #390 WP2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played. Each test saves a time that
needs rounding, reads the file back and asserts the time equals chapters.saved_time exactly (MP4 within 1 ns)."""
# Fraction is imported but not used in this file (NOTE: leftover import). shutil copies a clip, subprocess runs
# mkvmerge/mkvextract, tempfile makes a scratch folder for the whole class.
from fractions import Fraction
# Path builds file paths for the scratch clips and the src folder.
from pathlib import Path
# shutil.copy duplicates the base clip for the Run Log test.
import shutil
# subprocess runs mkvmerge and mkvextract for the export test.
import subprocess
# sys.path is extended below so the product modules can be imported.
import sys
# tempfile.TemporaryDirectory is the class-wide scratch folder.
import tempfile
# unittest supplies TestCase, skipUnless and the runner.
import unittest

# src/ holds the product modules under test; tests/ holds the shared fixture helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Also put the tests folder on the path so the shared fixture modules import by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Product modules: file import/export, MP4 chapter writer, saver, the document model and the MP4 box reader; the
# fixture modules build real clips with FFmpeg and MKVToolNix.
import chapter_files
# Shared fixtures: build real clips with FFmpeg and MKVToolNix and say whether those tools exist.
import chapter_fixtures as fx
# MP4 chapter-track writer under test (tick conversion and the Nero chpl box).
import chapter_mp4
# Saver front end whose apply_to_output writes a chapter list into a finished output.
import chapter_save
# Test helper wrapping the same save and read path the app uses.
import chapter_saving as saving
# The chapter document model, including the rounding rule saved_time.
import chapters
# Helpers that run FFmpeg and ask whether an encoder exists.
import media_fixtures as media
# Reader for MP4 boxes, used here to parse the Nero chapter list back.
import mp4_edits

# Nanoseconds per second, taken from the module so the tests use the same constant.
NS = chapters.NS
# A picture time of a 24000/1001 clip (picture 100) in nanoseconds, and a time exactly half a tick after one second.
PICTURE = 4_170_833_333
# 1 s plus 50,000 ns: a tick is 1/90000 s (11,111 ns), so this is exactly 4.5 ticks, the rounding boundary of the MP4 chapter clock.
HALF_TICK = 1 * NS + 50_000
# Nine-place time text with 123 ns beyond a thousandth, used to prove Matroska keeps every nanosecond.
PRECISE = '0:00:04.174000123'
# One plain chapter, so the same file can be an MKV or a WebM (WebM refuses hidden chapters and set names).
PLAIN_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Chapters><EditionEntry><ChapterAtom><ChapterUID>1</ChapterUID><ChapterTimeStart>00:00:01.000000000</ChapterTimeStart>
<ChapterDisplay><ChapterString>First</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay></ChapterAtom>
</EditionEntry></Chapters>
'''


# Helper: one chapter name entry as the chapter document stores it (text plus language code).
def name(text, language='en'):
    # Return a plain dict, the shape the chapter document uses for a chapter name.
    return {'name': text, 'language': language}


# Helper: the first set's top-level chapter whose first name is `wanted`; StopIteration (a test error) if none.
def by_name(document, wanted):
    """The top-level chapter of the first set called `wanted`."""
    # next() takes the first match from the generator and raises StopIteration when no chapter has that name.
    return next(c for c in document['editions'][0]['chapters'] if c['names'][0]['name'] == wanted)


# WriterRoundTripTests protects the rule (D-235, #390 WP2) that what a user sees in the editor is what is read back
# from the saved file: each test writes chapters with a time that needs rounding into a real generated file, reads the
# file back with the same reader the app uses, and compares with chapters.saved_time. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class WriterRoundTripTests(unittest.TestCase):
    @classmethod
    # Once per class: a scratch folder (removed when the class finishes), a counter for per-test folders, and one
    # 6-second base clip that every test copies or re-encodes.
    def setUpClass(cls):
        # Scratch folder object; cleanup is registered so it is removed even if a test fails.
        folder = tempfile.TemporaryDirectory()
        # Remove the scratch folder when the class finishes, even if a test fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the scratch folder path on the class so every test can build its own sub-folder under it.
        cls.root = Path(folder.name)
        # Counter used to give each test its own sub-folder.
        cls.number = 0
        # The 6-second base clip (MP4) that the tests copy or re-encode.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    # Runs before each test: gives it its own folder and a Saver so tests cannot see each other's files.
    def setUp(self):
        # Per test: bump the shared counter, make a fresh sub-folder so tests cannot see each other's files, and create
        # a Saver (the same save path the app uses) working in it.
        WriterRoundTripTests.number += 1
        # One folder per test, named from the counter.
        self.folder = self.root / f'case{self.number}'
        # Create it; this raises if it already exists, which would signal a counter bug.
        self.folder.mkdir()
        # The Saver used by the test to save and read chapters.
        self.saver = saving.Saver(self.folder)

    # Helper: re-encode the base clip's sound only into mp3, flac or opus, dropping chapters, and return its path.
    def sound(self, extension):
        """A sound-only file with no chapters."""
        # Build the output path from the requested extension.
        path = self.folder / f'sound.{extension}'
        # Encoder name FFmpeg needs for each extension.
        codec = {'mp3': 'libmp3lame', 'flac': 'flac', 'opus': 'libopus'}[extension]
        # -vn drops the picture; -map_chapters -1 copies no chapters from the source; -nostdin stops FFmpeg waiting on input.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-vn', '-c:a', codec,
                  '-map_chapters', '-1', path)
        # Hand the finished sound file to the test.
        return path

    # Helper: make a chapter-free WebM from the base clip, or skip the calling test when VP9 or Opus is not available.
    def webm(self):
        """A WebM (VP9 and Opus) with no chapters, or the test is skipped when those encoders are missing."""
        # Output path of the WebM clip.
        path = self.folder / 'clip.webm'
        # Skip rather than fail: a missing encoder is a machine limit, not a product fault.
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            # Skip the calling test (not fail it): a missing encoder is a machine limit, not a product fault.
            self.skipTest('VP9 and Opus are needed')
        # Encode picture as VP9 at 200 kbit/s and sound as Opus, the codecs WebM allows.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', path)
        # Hand the WebM path to the test.
        return path

    # Helper: build a change function for Saver.save that adds the (start, end, title) rows as top-level chapters,
    # creating the first set when the file has none.
    def add(self, *rows):
        """A change function that adds these (start, end or None, title) chapters to a fresh first set."""
        # The saver calls this with the file's current chapter document and lets it edit it in place.
        def change(document):
            # New chapter records for each row (end None means no explicit end).
            made = [chapters.new_chapter(start, [name(title)], end=end) for start, end, title in rows]
            # If a set already exists add to it, otherwise create a default set holding the new chapters.
            if document['editions']:
                # Extend the existing first set in place.
                document['editions'][0]['chapters'].extend(made)
            else:
                # Create a default first set holding the new chapters, with True meaning it is the default set.
                document['editions'].append(chapters.new_edition(made, True))
        # Return the inner function so the saver can call it with the file's document.
        return change

    # Matroska: nothing is rounded ------------------------------------------------------------------------------

    # Scenario: save a nanosecond-precise chapter (123 ns past a thousandth) into an MKV and a WebM and read it back.
    # Failure means Matroska output is being rounded, so a user's exact time would silently change.
    def test_mkv_and_webm_keep_every_nanosecond(self):
        # The time in whole nanoseconds.
        exact = chapters.parse_time(PRECISE)
        # Run the same scenario for both Matroska containers.
        for extension in ('mkv', 'webm'):
            # subTest reports each extension separately and carries on after a failure in one.
            with self.subTest(extension=extension):
                # MKV: a clip carrying one plain chapter made from XML (so it already is Matroska); WebM: a fresh chapter-free WebM.
                path = fx.with_xml(self.folder, PLAIN_XML, f'precise.{extension}', source=self.base) \
                    if extension == 'mkv' else self.webm()
                # Add a first chapter at 0 and the precise one, then save into the file.
                self.saver.save(path, self.add((0, None, 'Start'), (exact, None, 'Precise')))
                # Read the file back and find the precise chapter.
                found = by_name(self.saver.read(path)[0], 'Precise')
                # Exactly the nanoseconds that were put in.
                self.assertEqual(found['start'], exact)
                # And saved_time agrees that Matroska rounds nothing.
                self.assertEqual(found['start'], chapters.saved_time(exact, extension))

    # MP4, M4A and MOV: the chapter track's own 90,000-a-second clock --------------------------------------------

    # Scenario: for MP4, MOV and M4A, save chapters at 0, half a tick after 1 s, and a real picture time, then read back.
    # Each must equal the rounded saved time within 1 ns, and the half tick must go to the later tick. Failure means the
    # MP4 chapter track disagrees with the editor's rounding rule.
    def test_mp4_m4a_and_mov_read_back_the_saved_time_to_the_nanosecond(self):
        # Run the same scenario for each MP4-family container.
        for extension in ('mp4', 'mov', 'm4a'):
            # Separate report line per extension.
            with self.subTest(extension=extension):
                # Output file path for this extension.
                target = self.folder / f'none.{extension}'
                # M4A is sound only, so drop the picture for it.
                extra = ['-vn'] if extension == 'm4a' else []
                # Copy every stream without re-encoding (-c copy) into the new container, with no chapters yet.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', *extra, '-c',
                          'copy', target)
                # Write three chapters: at 0, exactly half a tick after 1 s, and a 24000/1001 picture time.
                self.saver.save(target, self.add((0, None, 'One'), (HALF_TICK, None, 'Half'), (PICTURE, None, 'Picture')))
                # Read the chapters back from the saved file.
                document = self.saver.read(target)[0]
                # Check the two times that needed rounding.
                for title, stored in (('Half', HALF_TICK), ('Picture', PICTURE)):
                    # What the rounding rule says the file should now hold.
                    saved = chapters.saved_time(stored, extension)
                    # A tick is 11,111 ns, so reading ticks back gives the saved time to within one nanosecond.
                    self.assertAlmostEqual(by_name(document, title)['start'], saved, delta=1, msg=title)
                # The halfway time went to the LATER tick: 90,005 ticks, not the even 90,004.
                # Direct check of the tick conversion used by the MP4 writer.
                self.assertEqual(chapter_mp4.ticks(HALF_TICK), 90_005)

    # Scenario: write a Nero-style chpl box (chapter list kept in 100-nanosecond units) and read its start times back.
    # Failure means the Nero list rounds differently from the other MP4 chapter track, so players would disagree.
    def test_the_older_nero_list_holds_the_time_in_hundred_nanosecond_units_rounded_the_same_way(self):
        # Three chapters: 0, exactly half a unit past 10,000,000 units, and just under half a unit past 20,000,000.
        rows = [(0, None, {'und': 'One'}), (1_000_000_050, None, {'und': 'Two'}), (2_000_000_049, None, {'und': 'Three'})]
        # Build the box bytes.
        box = chapter_mp4.chpl_box(rows)
        # Parse them again; box[8:] skips the 8-byte box header (size and type).
        _, entries = mp4_edits.nero_chapters(box[8:])
        # 1,000,000,050 ns is exactly 10,000,000.5 units and goes later; 2,000,000,049 ns is below halfway.
        # Starts in 100 ns units: the half goes later (10,000,001), the one below half stays (20,000,000).
        self.assertEqual([start for start, _ in entries], [0, 10_000_001, 20_000_000])

    # MP3, FLAC and Ogg: thousandths of a second ----------------------------------------------------------------

    # Scenario: an MP3 chapter whose start is on a half thousandth and whose end is 1 ns short of a half. Both must read
    # back as the rounded thousandth. Failure means MP3 (ID3) chapters are written with the wrong precision.
    def test_mp3_start_and_end_are_rounded_to_the_thousandth_and_read_back_equal(self):
        # A chapter-free MP3 to write into.
        path = self.sound('mp3')
        # Start 1.1745 s (rounds up to 1.175); end 2.500499999 s (rounds down to 2.500).
        start, end = 1_174_500_000, 2_500_499_999
        # Save the rounded chapter plus a following one.
        self.saver.save(path, self.add((start, end, 'Rounded'), (3 * NS, None, 'Next')))
        # Read the chapter back.
        found = by_name(self.saver.read(path)[0], 'Rounded')
        # Start matches the rounding rule, and the literal value.
        self.assertEqual(found['start'], chapters.saved_time(start, 'mp3'))
        # Literal 1.175 s: the half-thousandth start rounded up, pinned independently of saved_time.
        self.assertEqual(found['start'], 1_175_000_000)
        # End matches the rounding rule, and the literal value.
        self.assertEqual(found['end'], chapters.saved_time(end, 'mp3'))
        # The end 2.500499999 s must round down, so 2.500 s in nanoseconds.
        self.assertEqual(found['end'], 2_500_000_000)

    # Scenario: FLAC and Ogg Opus keep chapters as CHAPTERnnn=time comment lines. Save two times that need rounding and
    # check the raw comment text and the read-back start. Failure means those formats hold unrounded or wrongly formatted times.
    def test_flac_and_ogg_comments_hold_the_rounded_thousandth(self):
        # (file extension, rounding family) pairs.
        for extension, kind in (('flac', 'flac'), ('opus', 'ogg')):
            # Report each file type separately.
            with self.subTest(extension=extension):
                # A chapter-free sound file of that type.
                path = self.sound(extension)
                # Chapter 1 rounds up to 1.175; chapter 2 (3.0004 s) rounds down to 3.000.
                self.saver.save(path, self.add((1_174_500_000, None, 'Rounded'), (3 * NS + 400_000, None, 'Down')))
                # The tag lines that look like chapter entries.
                comments = [line for line in chapter_files.vorbis_comments(path) if '=' in line
                            and line.upper().startswith('CHAPTER')]
                # The raw text holds the rounded thousandths.
                self.assertIn('CHAPTER001=0:00:01.175', comments)
                # Second line is the 3.0004 s chapter rounded down to 3.000.
                self.assertIn('CHAPTER002=0:00:03.000', comments)
                # Reading through the app's reader gives the same rounded start.
                document = self.saver.read(path)[0]
                # Chapter 1 reads back as saved_time says for this format family.
                self.assertEqual(by_name(document, 'Rounded')['start'], chapters.saved_time(1_174_500_000, kind))

    # Exports ---------------------------------------------------------------------------------------------------

    # Scenario: export an OGM text list, let mkvmerge build an MKV from it, extract the chapters with mkvextract and read
    # them. Failure means the OGM export's rounding differs from what real tools make of it.
    def test_an_ogm_export_read_by_mkvmerge_gives_the_rounded_times(self):
        # A two-chapter document: 1.1745 s (rounds up) and 3.0004 s (rounds down).
        document = {'editions': [chapters.new_edition([chapters.new_chapter(1_174_500_000, [name('A')]),
                                                       chapters.new_chapter(3_000_400_000, [name('B')])], True)]}
        # The OGM text the app would write.
        text = chapters.export_ogm(document)
        # Write it to a file mkvmerge can read.
        listing = self.folder / 'chapters.txt'
        # Write the OGM text to disk as UTF-8 so mkvmerge can read it.
        listing.write_text(text, encoding='utf-8')
        # Where mkvmerge writes the result.
        made = self.folder / 'ogm.mkv'
        # Build an MKV from the base clip with those chapters; check=True raises if mkvmerge fails.
        subprocess.run([fx.MKVMERGE, '-o', str(made), '--chapters', str(listing), str(self.base)], check=True,
                       capture_output=True)
        # Extract the chapters as Matroska XML bytes.
        xml = subprocess.run([fx.MKVEXTRACT, str(made), 'chapters'], check=True, capture_output=True).stdout
        # Parse the XML into a chapter document.
        read = chapters.from_matroska_xml(xml)
        # Compare all read-back chapter starts at once.
        self.assertEqual([c['start'] for c in read['editions'][0]['chapters']],
                         # The starts equal the rounding rule's answer for OGM, and also the literal values 1.175 s and 3.000 s.
                         [chapters.saved_time(1_174_500_000, 'ogm'), chapters.saved_time(3_000_400_000, 'ogm')])
        # Pin the literal rounded values too, so a wrong saved_time rule would also be caught.
        self.assertEqual([c['start'] for c in read['editions'][0]['chapters']], [1_175_000_000, 3_000_000_000])

    # Scenario: a plain-text export of a time with 123 ns past a thousandth must import back exactly (it switches to nine
    # places). Failure means the plain export loses precision. No tools needed.
    def test_a_plain_export_with_a_fine_time_is_imported_back_exactly(self):
        # Two chapters: 0 and a time 123 ns past a thousandth, which the plain format must keep exactly.
        document = {'editions': [chapters.new_edition([chapters.new_chapter(0, [name('A')]),
                                                       chapters.new_chapter(1_174_000_123, [name('B')])], True)]}
        # Export then import.
        again = chapters.parse_plain(chapters.export_plain(document))
        # Starts must survive the export and import round trip unchanged.
        self.assertEqual([c['start'] for c in again['editions'][0]['chapters']], [0, 1_174_000_123])

    # The Run Log ------------------------------------------------------------------------------------------------

    # Scenario: write an edited chapter list into an MP4 and an MP3 through apply_to_output (the whole-output path) and
    # collect the Run Log lines. Exactly one line must say times were rounded. Failure means the user is not told, or is told
    # more than once.
    def test_the_run_log_says_it_once_when_edited_chapters_are_written_into_an_output(self):
        # Run the scenario for a video container and a sound container.
        for extension in ('mp4', 'mp3'):
            # Report each extension separately.
            with self.subTest(extension=extension):
                # MP3 needs a sound file; MP4 uses a copy of the base clip.
                if extension == 'mp3':
                    # The MP3 case needs a sound-only file.
                    path = self.sound('mp3')
                else:
                    # Output file for the MP4 case.
                    path = self.folder / 'out.mp4'
                    # Copy the base clip to the output so there is a real file to write chapters into.
                    shutil.copy(self.base, path)
                # Three chapters; the second and third have off-grid times. Origin mkv means the list came from a Matroska file.
                document = {'origin': 'mkv', 'editions': [chapters.new_edition(
                    [chapters.new_chapter(0, [name('One')]), chapters.new_chapter(1_000_500_000 + 50_000, [name('Two')]),
                     chapters.new_chapter(3_000_400_000 + 20_000, [name('Three')])], True, uid=5)]}
                # Give every chapter and set a unique id, as the app does before saving.
                chapters.fill_uids(document)
                # Run Log lines collected here.
                lines = []
                # Apply the chapters; say= receives each Run Log line.
                chapter_save.apply_to_output(path, document, fx.TOOLS, say=lines.append)
                # Count the rounding lines: exactly one.
                self.assertEqual(len([line for line in lines if 'rounded to the nearest' in line]), 1, lines)

    # Scenario: two MP3 chapters 0.3 ms apart would be the same chapter once rounded to thousandths. The save must raise
    # ValueError and leave the file byte for byte unchanged. Failure means a damaging save went through.
    def test_a_save_that_would_merge_two_chapters_is_refused_before_anything_is_written(self):
        # A chapter-free MP3 to try to save into.
        path = self.sound('mp3')
        # Hash of the file before the attempt.
        before = saving.sha(path)
        # The saver refuses before writing anything.
        with self.assertRaises(ValueError):
            # Two starts 300,000 ns (0.3 ms) apart both round to the same thousandth, so the save must refuse.
            self.saver.save(path, self.add((1 * NS, None, 'A'), (1 * NS + 300_000, None, 'B')))
        # The hash is the same, so nothing was written.
        self.assertEqual(saving.sha(path), before)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
