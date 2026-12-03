# Import and export of chapter lists: Matroska XML, OGM, CUE and plain lists (package C2, D-092).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Text only: nothing here runs a program or opens a media file."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapters

NS = chapters.NS
OGM = 'CHAPTER01=00:00:00.000\nCHAPTER01NAME=Intro\nCHAPTER02=00:01:02.500\nCHAPTER02NAME=Main part\n'


def names(document):
    return [c['names'][0]['name'] for c in document['editions'][0]['chapters']]


def starts(document):
    return [c['start'] for c in document['editions'][0]['chapters']]


class ImportTests(unittest.TestCase):
    def test_ogm(self):
        document = chapters.parse_ogm(OGM)
        self.assertEqual(names(document), ['Intro', 'Main part'])
        self.assertEqual(starts(document), [0, 62_500_000_000])
        self.assertTrue(document['editions'][0]['default'])

    def test_ogm_with_a_byte_order_mark_and_windows_line_endings(self):
        data = b'\xef\xbb\xbf' + OGM.replace('\n', '\r\n').encode('utf-8')
        self.assertEqual(names(chapters.parse_ogm(data)), ['Intro', 'Main part'])

    def test_ogm_names_may_be_missing_and_lines_out_of_order(self):
        document = chapters.parse_ogm('CHAPTER02=00:00:05.000\nCHAPTER01=00:00:00.000\nCHAPTER01NAME=A\n')
        self.assertEqual(starts(document), [0, 5 * NS])
        self.assertEqual(names(document), ['A', ''])

    def test_ogm_unicode_names(self):
        text = 'CHAPTER01=00:00:00.000\nCHAPTER01NAME=第一章 – début\n'
        self.assertEqual(names(chapters.parse_ogm(text.encode('utf-8'))), ['第一章 – début'])

    def test_cue_uses_75ths_of_a_second(self):
        cue = ('FILE "a.wav" WAVE\n  TRACK 01 AUDIO\n    TITLE "One"\n    INDEX 01 00:00:00\n'
               '  TRACK 02 AUDIO\n    TITLE "Two"\n    INDEX 00 03:20:00\n    INDEX 01 03:20:37\n')
        document = chapters.parse_cue(cue)
        self.assertEqual(names(document), ['One', 'Two'])
        self.assertEqual(starts(document)[1], round((200 + 37 / 75) * NS))
        self.assertEqual(starts(document)[1], 200_493_333_333)

    def test_cue_refuses_bad_frames_and_a_cue_with_no_tracks(self):
        with self.assertRaises(ValueError):
            chapters.parse_cue('TRACK 01 AUDIO\n INDEX 01 00:00:80\n')
        with self.assertRaises(ValueError):
            chapters.parse_cue('REM nothing here\n')

    def test_plain_list(self):
        document = chapters.parse_plain('0:00 Intro\n1:02:03.5 - Long part\n[2:00:00] End\r\n\n')
        self.assertEqual(names(document), ['Intro', 'Long part', 'End'])
        self.assertEqual(starts(document), [0, 3723 * NS + 500_000_000, 7200 * NS])

    def test_import_text_by_kind_and_guess(self):
        self.assertEqual(chapters.guess_kind(OGM.encode()), 'ogm')
        self.assertEqual(chapters.guess_kind(b'<Chapters/>'), 'xml')
        self.assertEqual(chapters.guess_kind(b'  TRACK 01 AUDIO\n'), 'cue')
        self.assertEqual(chapters.guess_kind(b'0:00 x'), 'plain')
        self.assertEqual(len(chapters.import_text(fx.RICH, 'xml')['editions']), 2)
        self.assertEqual(chapters.import_text(fx.RICH, 'xml')['origin'], 'xml')
        with self.assertRaises(ValueError):
            chapters.import_text('x', 'mp3')

    def test_the_language_given_is_used(self):
        self.assertEqual(chapters.parse_plain('0:00 x', 'fr')['editions'][0]['chapters'][0]['names'][0]['language'], 'fr')

    def test_bad_input_is_refused_with_a_reason(self):
        for parser, bad in ((chapters.parse_ogm, 'CHAPTER01=soon\n'), (chapters.parse_ogm, 'hello\n'),
                            (chapters.parse_ogm, 'CHAPTER01=0:00\nCHAPTER01=0:01\n'),
                            (chapters.parse_ogm, 'CHAPTER01NAME=x\n'), (chapters.parse_ogm, ''),
                            (chapters.parse_plain, 'no time here\n'), (chapters.parse_plain, '\n\n'),
                            (chapters.parse_ogm, b'\xff\xfeC\x00H\x00'), (chapters.parse_ogm, b'\xe9\xe9\xe9'),
                            (chapters.parse_ogm, 'CHAPTER01=0:00\x00\n')):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parser(bad)
        with self.assertRaises(ValueError) as caught:
            chapters.parse_ogm(b'\xff\xfeC\x00')
        self.assertIn('UTF-8', str(caught.exception))

    def test_a_huge_input_is_refused(self):
        with self.assertRaises(ValueError):
            chapters.parse_plain(b'0:00 x\n' * (chapters.MAX_TEXT // 6 + 10))


class ExportTests(unittest.TestCase):
    def document(self):
        return chapters.from_matroska_xml(fx.RICH)

    def test_ogm_export_round_trips_the_top_level_of_the_first_set(self):
        text = chapters.export_ogm(self.document())
        self.assertIn('CHAPTER01=0:00:01.000', text)
        again = chapters.parse_ogm(text)
        self.assertEqual(names(again), ['One', 'Two hidden', 'Three disabled'])
        self.assertEqual(starts(again), [NS, 2_500_000_000, 3 * NS])

    def test_plain_export_round_trips(self):
        again = chapters.parse_plain(chapters.export_plain(self.document()))
        self.assertEqual(starts(again), [NS, 2_500_000_000, 3 * NS])

    def test_xml_export_round_trips_everything(self):
        document = self.document()
        again = chapters.from_matroska_xml(chapters.export_xml(document).encode('utf-8'))
        self.assertEqual(again, document)

    def test_nothing_to_export_is_refused(self):
        with self.assertRaises(ValueError):
            chapters.export_ogm({'editions': []})


class JobTests(unittest.TestCase):
    def test_import_and_export_jobs_use_files_and_never_replace(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'list.txt'
            source.write_text(OGM, encoding='utf-8')
            result = chapter_files.import_job({'path': str(source), 'language': 'en'})
            self.assertEqual(result['kind'], 'ogm')
            self.assertNotEqual(result['document']['editions'][0]['uid'], 0)
            target = folder / 'out.xml'
            wrote = chapter_files.export_job({'document': result['document'], 'kind': 'xml', 'path': str(target)})
            self.assertGreater(wrote['bytes'], 100)
            self.assertEqual(len(chapters.from_matroska_xml(target.read_bytes())['editions'][0]['chapters']), 2)
            with self.assertRaises(FileExistsError):
                chapter_files.export_job({'document': result['document'], 'kind': 'xml', 'path': str(target)})
            with self.assertRaises(ValueError):
                chapter_files.import_job({'path': str(folder / 'missing.txt')})
            with self.assertRaises(ValueError):
                chapter_files.import_job({'path': str(source), 'language': 'zz-nope'})
            with self.assertRaises(ValueError):
                chapter_files.export_job({'document': result['document'], 'kind': 'doc', 'path': str(folder / 'x')})
            json.dumps(result)


if __name__ == '__main__':
    unittest.main()
