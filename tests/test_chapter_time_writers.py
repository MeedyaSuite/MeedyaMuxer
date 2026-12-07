# Round trips for chapter times in every writer and export: what is read back equals what the editor showed (D-235, #390 WP2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played. Each test saves a time that
needs rounding, reads the file back and asserts the time equals chapters.saved_time exactly (MP4 within 1 ns)."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_save
import chapter_saving as saving
import chapters
import media_fixtures as media
import mp4_edits

NS = chapters.NS
# A picture time of a 24000/1001 clip (picture 100) in nanoseconds, and a time exactly half a tick after one second.
PICTURE = 4_170_833_333
HALF_TICK = 1 * NS + 50_000
PRECISE = '0:00:04.174000123'
# One plain chapter, so the same file can be an MKV or a WebM (WebM refuses hidden chapters and set names).
PLAIN_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Chapters><EditionEntry><ChapterAtom><ChapterUID>1</ChapterUID><ChapterTimeStart>00:00:01.000000000</ChapterTimeStart>
<ChapterDisplay><ChapterString>First</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay></ChapterAtom>
</EditionEntry></Chapters>
'''


def name(text, language='en'):
    return {'name': text, 'language': language}


def by_name(document, wanted):
    """The top-level chapter of the first set called `wanted`."""
    return next(c for c in document['editions'][0]['chapters'] if c['names'][0]['name'] == wanted)


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class WriterRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    def setUp(self):
        WriterRoundTripTests.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def sound(self, extension):
        """A sound-only file with no chapters."""
        path = self.folder / f'sound.{extension}'
        codec = {'mp3': 'libmp3lame', 'flac': 'flac', 'opus': 'libopus'}[extension]
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-vn', '-c:a', codec,
                  '-map_chapters', '-1', path)
        return path

    def webm(self):
        """A WebM (VP9 and Opus) with no chapters, or the test is skipped when those encoders are missing."""
        path = self.folder / 'clip.webm'
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', path)
        return path

    def add(self, *rows):
        """A change function that adds these (start, end or None, title) chapters to a fresh first set."""
        def change(document):
            made = [chapters.new_chapter(start, [name(title)], end=end) for start, end, title in rows]
            if document['editions']:
                document['editions'][0]['chapters'].extend(made)
            else:
                document['editions'].append(chapters.new_edition(made, True))
        return change

    # Matroska: nothing is rounded ------------------------------------------------------------------------------

    def test_mkv_and_webm_keep_every_nanosecond(self):
        exact = chapters.parse_time(PRECISE)
        for extension in ('mkv', 'webm'):
            with self.subTest(extension=extension):
                path = fx.with_xml(self.folder, PLAIN_XML, f'precise.{extension}', source=self.base) \
                    if extension == 'mkv' else self.webm()
                self.saver.save(path, self.add((0, None, 'Start'), (exact, None, 'Precise')))
                found = by_name(self.saver.read(path)[0], 'Precise')
                self.assertEqual(found['start'], exact)
                self.assertEqual(found['start'], chapters.saved_time(exact, extension))

    # MP4, M4A and MOV: the chapter track's own 90,000-a-second clock --------------------------------------------

    def test_mp4_m4a_and_mov_read_back_the_saved_time_to_the_nanosecond(self):
        for extension in ('mp4', 'mov', 'm4a'):
            with self.subTest(extension=extension):
                target = self.folder / f'none.{extension}'
                extra = ['-vn'] if extension == 'm4a' else []
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', *extra, '-c',
                          'copy', target)
                self.saver.save(target, self.add((0, None, 'One'), (HALF_TICK, None, 'Half'), (PICTURE, None, 'Picture')))
                document = self.saver.read(target)[0]
                for title, stored in (('Half', HALF_TICK), ('Picture', PICTURE)):
                    saved = chapters.saved_time(stored, extension)
                    # A tick is 11,111 ns, so reading ticks back gives the saved time to within one nanosecond.
                    self.assertAlmostEqual(by_name(document, title)['start'], saved, delta=1, msg=title)
                # The halfway time went to the LATER tick: 90,005 ticks, not the even 90,004.
                self.assertEqual(chapter_mp4.ticks(HALF_TICK), 90_005)

    def test_the_older_nero_list_holds_the_time_in_hundred_nanosecond_units_rounded_the_same_way(self):
        rows = [(0, None, {'und': 'One'}), (1_000_000_050, None, {'und': 'Two'}), (2_000_000_049, None, {'und': 'Three'})]
        box = chapter_mp4.chpl_box(rows)
        _, entries = mp4_edits.nero_chapters(box[8:])
        # 1,000,000,050 ns is exactly 10,000,000.5 units and goes later; 2,000,000,049 ns is below halfway.
        self.assertEqual([start for start, _ in entries], [0, 10_000_001, 20_000_000])

    # MP3, FLAC and Ogg: thousandths of a second ----------------------------------------------------------------

    def test_mp3_start_and_end_are_rounded_to_the_thousandth_and_read_back_equal(self):
        path = self.sound('mp3')
        start, end = 1_174_500_000, 2_500_499_999
        self.saver.save(path, self.add((start, end, 'Rounded'), (3 * NS, None, 'Next')))
        found = by_name(self.saver.read(path)[0], 'Rounded')
        self.assertEqual(found['start'], chapters.saved_time(start, 'mp3'))
        self.assertEqual(found['start'], 1_175_000_000)
        self.assertEqual(found['end'], chapters.saved_time(end, 'mp3'))
        self.assertEqual(found['end'], 2_500_000_000)

    def test_flac_and_ogg_comments_hold_the_rounded_thousandth(self):
        for extension, kind in (('flac', 'flac'), ('opus', 'ogg')):
            with self.subTest(extension=extension):
                path = self.sound(extension)
                self.saver.save(path, self.add((1_174_500_000, None, 'Rounded'), (3 * NS + 400_000, None, 'Down')))
                comments = [line for line in chapter_files.vorbis_comments(path) if '=' in line
                            and line.upper().startswith('CHAPTER')]
                self.assertIn('CHAPTER001=0:00:01.175', comments)
                self.assertIn('CHAPTER002=0:00:03.000', comments)
                document = self.saver.read(path)[0]
                self.assertEqual(by_name(document, 'Rounded')['start'], chapters.saved_time(1_174_500_000, kind))

    # Exports ---------------------------------------------------------------------------------------------------

    def test_an_ogm_export_read_by_mkvmerge_gives_the_rounded_times(self):
        document = {'editions': [chapters.new_edition([chapters.new_chapter(1_174_500_000, [name('A')]),
                                                       chapters.new_chapter(3_000_400_000, [name('B')])], True)]}
        text = chapters.export_ogm(document)
        listing = self.folder / 'chapters.txt'
        listing.write_text(text, encoding='utf-8')
        made = self.folder / 'ogm.mkv'
        subprocess.run([fx.MKVMERGE, '-o', str(made), '--chapters', str(listing), str(self.base)], check=True,
                       capture_output=True)
        xml = subprocess.run([fx.MKVEXTRACT, str(made), 'chapters'], check=True, capture_output=True).stdout
        read = chapters.from_matroska_xml(xml)
        self.assertEqual([c['start'] for c in read['editions'][0]['chapters']],
                         [chapters.saved_time(1_174_500_000, 'ogm'), chapters.saved_time(3_000_400_000, 'ogm')])
        self.assertEqual([c['start'] for c in read['editions'][0]['chapters']], [1_175_000_000, 3_000_000_000])

    def test_a_plain_export_with_a_fine_time_is_imported_back_exactly(self):
        document = {'editions': [chapters.new_edition([chapters.new_chapter(0, [name('A')]),
                                                       chapters.new_chapter(1_174_000_123, [name('B')])], True)]}
        again = chapters.parse_plain(chapters.export_plain(document))
        self.assertEqual([c['start'] for c in again['editions'][0]['chapters']], [0, 1_174_000_123])

    # The Run Log ------------------------------------------------------------------------------------------------

    def test_the_run_log_says_it_once_when_edited_chapters_are_written_into_an_output(self):
        for extension in ('mp4', 'mp3'):
            with self.subTest(extension=extension):
                if extension == 'mp3':
                    path = self.sound('mp3')
                else:
                    path = self.folder / 'out.mp4'
                    shutil.copy(self.base, path)
                document = {'origin': 'mkv', 'editions': [chapters.new_edition(
                    [chapters.new_chapter(0, [name('One')]), chapters.new_chapter(1_000_500_000 + 50_000, [name('Two')]),
                     chapters.new_chapter(3_000_400_000 + 20_000, [name('Three')])], True, uid=5)]}
                chapters.fill_uids(document)
                lines = []
                chapter_save.apply_to_output(path, document, fx.TOOLS, say=lines.append)
                self.assertEqual(len([line for line in lines if 'rounded to the nearest' in line]), 1, lines)

    def test_a_save_that_would_merge_two_chapters_is_refused_before_anything_is_written(self):
        path = self.sound('mp3')
        before = saving.sha(path)
        with self.assertRaises(ValueError):
            self.saver.save(path, self.add((1 * NS, None, 'A'), (1 * NS + 300_000, None, 'B')))
        self.assertEqual(saving.sha(path), before)


if __name__ == '__main__':
    unittest.main()
