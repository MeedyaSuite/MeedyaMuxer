# Import and export of chapter lists: Matroska XML, OGM, CUE and plain lists (package C2, D-092).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Text only: nothing here runs a program or opens a media file."""
# json checks a result can be serialised; tempfile makes a scratch folder for the file-based jobs.
# json: used at the end to prove the job result can be turned into JSON text.
import json  # serialisation check at the end
# Path: object-style file paths, used to find src/ and to build scratch file names.
from pathlib import Path
# sys: its import path list is extended below.
import sys
# tempfile: makes a scratch folder that is deleted afterwards.
import tempfile
# unittest: the test framework.
import unittest

# src/ holds the product modules under test; tests/ holds the shared fixture helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Also put tests/ on the path so the shared fixture module chapter_fixtures can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# chapter_files runs the import and export jobs, chapter_fixtures (fx) supplies sample chapter XML, chapters holds the parsers.
import chapter_files
# Sample chapter XML (fx.RICH) and builders shared with other chapter tests.
import chapter_fixtures as fx
# The parsers and exporters under test.
import chapters

# Nanoseconds per second, taken from the module.
NS = chapters.NS
# A small OGM chapter list (CHAPTERnn=time and CHAPTERnnNAME=title lines): Intro at 0 and Main part at 1 min 2.5 s.
OGM = 'CHAPTER01=00:00:00.000\nCHAPTER01NAME=Intro\nCHAPTER02=00:01:02.500\nCHAPTER02NAME=Main part\n'


# Helper: the first name of each top-level chapter in the first set, in order.
def names(document):
    # Each top-level chapter's first name entry, taken from the first set (edition) of the document.
    return [c['names'][0]['name'] for c in document['editions'][0]['chapters']]


# Helper: the start time (nanoseconds) of each top-level chapter in the first set, in order.
def starts(document):
    # Each top-level chapter's start time in nanoseconds, from the first set.
    return [c['start'] for c in document['editions'][0]['chapters']]


# ImportTests protects the text importers (OGM, CUE sheet, plain list, format guessing): they must read the formats people
# really have, including odd encodings, and refuse bad or oversized input with a ValueError that gives a reason. Text
# only: no program is run and no media file is opened.
class ImportTests(unittest.TestCase):
    # Scenario: parse a normal OGM list. Failure means names, times or the default flag of the single set are wrong.
    def test_ogm(self):
        # Parse the sample text into a chapter document.
        document = chapters.parse_ogm(OGM)
        # Both names must come through in file order.
        self.assertEqual(names(document), ['Intro', 'Main part'])
        # Start times: 0 and 1 min 2.5 s = 62.5 s = 62,500,000,000 ns.
        self.assertEqual(starts(document), [0, 62_500_000_000])
        # A single imported set is marked as the default set.
        self.assertTrue(document['editions'][0]['default'])

    # Scenario: the list arrives as bytes with a UTF-8 byte order mark (EF BB BF, added by some Windows editors) and CR LF line
    # endings. Failure means such files from Windows tools would be refused or get a garbled first name.
    def test_ogm_with_a_byte_order_mark_and_windows_line_endings(self):
        # BOM bytes first, then the text with Windows line endings, encoded as UTF-8.
        data = b'\xef\xbb\xbf' + OGM.replace('\n', '\r\n').encode('utf-8')
        # Parsing bytes (not text) must strip the BOM and the CR characters and give the same names.
        self.assertEqual(names(chapters.parse_ogm(data)), ['Intro', 'Main part'])

    # Scenario: chapter 2 is listed before chapter 1 and has no name. Chapters must be sorted by number and the missing name
    # become an empty string. Failure means order depends on line order or a missing name crashes the import.
    def test_ogm_names_may_be_missing_and_lines_out_of_order(self):
        # Lines out of order; chapter 2 has no NAME line.
        document = chapters.parse_ogm('CHAPTER02=00:00:05.000\nCHAPTER01=00:00:00.000\nCHAPTER01NAME=A\n')
        # Sorted by chapter number: 0 first, then 5 s.
        self.assertEqual(starts(document), [0, 5 * NS])
        # The missing NAME line becomes an empty string, not an error.
        self.assertEqual(names(document), ['A', ''])

    # Scenario: names with Chinese characters, an en dash and an accented letter must come through unchanged. Failure means
    # non-ASCII names are damaged on import.
    def test_ogm_unicode_names(self):
        # A name in several scripts (non-ASCII characters are intended here).
        text = 'CHAPTER01=00:00:00.000\nCHAPTER01NAME=第一章 – début\n'
        # The CJK characters, en dash and accent must survive the UTF-8 round trip exactly.
        self.assertEqual(names(chapters.parse_ogm(text.encode('utf-8'))), ['第一章 – début'])

    # Scenario: a CUE sheet with INDEX 00 and INDEX 01 for track 2. CUE times are minutes:seconds:frames at 75 frames per
    # second, and INDEX 01 (where the track really starts) must be used, not INDEX 00 (the pre-gap). Failure means chapter
    # times are off by up to a second or use the pre-gap.
    def test_cue_uses_75ths_of_a_second(self):
        # A two-track CUE sheet; track 2 has a pre-gap at 03:20:00 and starts at 03:20:37 (37 frames).
        cue = ('FILE "a.wav" WAVE\n  TRACK 01 AUDIO\n    TITLE "One"\n    INDEX 01 00:00:00\n'
               '  TRACK 02 AUDIO\n    TITLE "Two"\n    INDEX 00 03:20:00\n    INDEX 01 03:20:37\n')
        # Parse it.
        document = chapters.parse_cue(cue)
        # Track titles are read in order.
        self.assertEqual(names(document), ['One', 'Two'])
        # 200 s plus 37/75 s, in nanoseconds.
        self.assertEqual(starts(document)[1], round((200 + 37 / 75) * NS))
        # The same value written out, so the formula itself is also checked.
        self.assertEqual(starts(document)[1], 200_493_333_333)

    # Scenario: a frame count of 80 (a second only has 75) and a CUE with no tracks must both raise ValueError. Failure means
    # invalid sheets are imported as nonsense or as an empty list.
    def test_cue_refuses_bad_frames_and_a_cue_with_no_tracks(self):
        # First sheet: the bad frame count must be refused.
        with self.assertRaises(ValueError):
            # 80 frames cannot exist at 75 frames per second.
            chapters.parse_cue('TRACK 01 AUDIO\n INDEX 01 00:00:80\n')
        # Second sheet: no tracks at all must be refused.
        with self.assertRaises(ValueError):
            # A comment only: no tracks to import.
            chapters.parse_cue('REM nothing here\n')

    # Scenario: a plain text list with m:ss, h:mm:ss.s, a leading dash, square brackets and a Windows line ending plus a blank
    # line. Failure means a commonly pasted format (for example a video description) is not understood.
    def test_plain_list(self):
        # Three entries written in three different styles.
        document = chapters.parse_plain('0:00 Intro\n1:02:03.5 - Long part\n[2:00:00] End\r\n\n')
        # The three styles are all read and their separators (dash, brackets) stripped from the names.
        self.assertEqual(names(document), ['Intro', 'Long part', 'End'])
        # 0, 1 h 2 min 3.5 s (3723.5 s) and 2 h.
        self.assertEqual(starts(document), [0, 3723 * NS + 500_000_000, 7200 * NS])

    # Scenario: guess_kind picks the format from the text itself, and import_text imports a named kind (XML keeps two sets and
    # records the origin). An unknown kind (mp3) must raise ValueError. Failure means the importer picks the wrong parser.
    def test_import_text_by_kind_and_guess(self):
        # OGM text, XML root element, a CUE TRACK line and a plain time line each map to their format.
        self.assertEqual(chapters.guess_kind(OGM.encode()), 'ogm')
        # Text starting with CHAPTER01= is recognised as OGM.
        self.assertEqual(chapters.guess_kind(b'<Chapters/>'), 'xml')
        # A TRACK line marks a CUE sheet.
        self.assertEqual(chapters.guess_kind(b'  TRACK 01 AUDIO\n'), 'cue')
        # A bare time followed by a title falls through to the plain-list format.
        self.assertEqual(chapters.guess_kind(b'0:00 x'), 'plain')
        # The rich sample has two sets, and the origin records that the list came from XML.
        self.assertEqual(len(chapters.import_text(fx.RICH, 'xml')['editions']), 2)
        # The origin field remembers the source format for the app.
        self.assertEqual(chapters.import_text(fx.RICH, 'xml')['origin'], 'xml')
        # An unknown kind must be refused with a ValueError.
        with self.assertRaises(ValueError):
            # mp3 is not an importable kind.
            chapters.import_text('x', 'mp3')

    # Scenario: import a plain line with language 'fr'; the chapter name must carry that language. Failure means the language
    # chosen in the app is ignored and names are labelled with the default.
    def test_the_language_given_is_used(self):
        # The name's language tag must be the one passed in, 'fr', not the default.
        self.assertEqual(chapters.parse_plain('0:00 x', 'fr')['editions'][0]['chapters'][0]['names'][0]['language'], 'fr')

    # Scenario: ten malformed inputs (unreadable time, no chapter lines, duplicate chapter number, a name with no time, empty
    # text, UTF-16 and Latin-1 bytes that are not UTF-8, a NUL character) must each raise ValueError, and the UTF-16 message
    # must mention UTF-8 so the user knows what to do. Failure means bad files are accepted or produce a confusing error.
    def test_bad_input_is_refused_with_a_reason(self):
        # (parser, bad input) pairs; each must be refused.
        for parser, bad in ((chapters.parse_ogm, 'CHAPTER01=soon\n'), (chapters.parse_ogm, 'hello\n'),
                            (chapters.parse_ogm, 'CHAPTER01=0:00\nCHAPTER01=0:01\n'),
                            (chapters.parse_ogm, 'CHAPTER01NAME=x\n'), (chapters.parse_ogm, ''),
                            (chapters.parse_plain, 'no time here\n'), (chapters.parse_plain, '\n\n'),
                            (chapters.parse_ogm, b'\xff\xfeC\x00H\x00'), (chapters.parse_ogm, b'\xe9\xe9\xe9'),
                            (chapters.parse_ogm, 'CHAPTER01=0:00\x00\n')):
            # subTest reports each failing input on its own.
            with self.subTest(bad=bad):
                # Each bad input must raise ValueError; subTest keeps going so every failure is reported.
                with self.assertRaises(ValueError):
                    # Run the parser on the bad input (this call must raise).
                    parser(bad)
        # A UTF-16 file (starts FF FE) must be refused with advice.
        with self.assertRaises(ValueError) as caught:
            # Only the start of a UTF-16 file is needed to trigger the refusal.
            chapters.parse_ogm(b'\xff\xfeC\x00')
        # The message names UTF-8, the encoding that is accepted.
        self.assertIn('UTF-8', str(caught.exception))

    # Scenario: input larger than chapters.MAX_TEXT (the size limit) must raise ValueError. Failure means a huge file could use
    # memory and time without limit.
    def test_a_huge_input_is_refused(self):
        # Oversized input must be refused before it is parsed.
        with self.assertRaises(ValueError):
            # Each line is 6 bytes, so this repeats enough lines to exceed the limit.
            chapters.parse_plain(b'0:00 x\n' * (chapters.MAX_TEXT // 6 + 10))


# ExportTests protects the exporters: what the app writes out must read back (OGM and plain keep only top-level chapters of
# the first set, XML keeps everything).
class ExportTests(unittest.TestCase):
    # Helper: the rich sample chapter document (two sets, hidden and disabled chapters) parsed from Matroska XML.
    def document(self):
        # Parse the shared rich sample (two sets, hidden and disabled chapters) from Matroska XML.
        return chapters.from_matroska_xml(fx.RICH)

    # Scenario: export the rich sample as OGM, check the first line, and import the text again. Failure means names or times
    # change on the way out and back in.
    def test_ogm_export_round_trips_the_top_level_of_the_first_set(self):
        # The OGM text.
        text = chapters.export_ogm(self.document())
        # Times are written as h:mm:ss.mmm; the first chapter is at 1 s.
        self.assertIn('CHAPTER01=0:00:01.000', text)
        # Import it back.
        again = chapters.parse_ogm(text)
        # OGM keeps only the first set's top-level chapters, so the names are the three top-level ones.
        self.assertEqual(names(again), ['One', 'Two hidden', 'Three disabled'])
        # Times 1 s, 2.5 s and 3 s, in nanoseconds.
        self.assertEqual(starts(again), [NS, 2_500_000_000, 3 * NS])

    # Scenario: export as a plain list and import it back; start times must be the same. Failure means the plain export is lossy.
    def test_plain_export_round_trips(self):
        # Export then re-parse as a plain list.
        again = chapters.parse_plain(chapters.export_plain(self.document()))
        # The round trip keeps all three start times.
        self.assertEqual(starts(again), [NS, 2_500_000_000, 3 * NS])

    # Scenario: export as Matroska XML and parse it back; the whole document must be equal. Failure means a field (uids,
    # flags, extra data) is lost in the XML export.
    def test_xml_export_round_trips_everything(self):
        # The sample document to export.
        document = self.document()
        # Export to text, encode as UTF-8 bytes and parse.
        again = chapters.from_matroska_xml(chapters.export_xml(document).encode('utf-8'))
        # Full equality: nothing (uids, flags, extra data) was lost on the way out and back.
        self.assertEqual(again, document)

    # Scenario: a document with no sets cannot be exported; it must raise ValueError instead of writing an empty file.
    def test_nothing_to_export_is_refused(self):
        # A document with no sets has nothing to write, so export must raise.
        with self.assertRaises(ValueError):
            # Empty list of sets passed to the OGM exporter.
            chapters.export_ogm({'editions': []})


# JobTests protects the file-based jobs the app calls (import_job and export_job): they read and write real files in a
# scratch folder, never overwrite an existing file, and give clear errors.
class JobTests(unittest.TestCase):
    # Scenario: import an OGM file, export it as XML, check the file, then try to export over it again and try three bad jobs.
    # Failure means a job overwrites a user's file, accepts a missing file, an unknown language, or an unknown export kind.
    def test_import_and_export_jobs_use_files_and_never_replace(self):
        # Scratch folder, removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # TemporaryDirectory gives a string; wrap it as a Path so the / operator builds file paths.
            folder = Path(folder)
            # The OGM list written as a file.
            source = folder / 'list.txt'
            # Write the sample OGM text to disk, so the job reads a real file.
            source.write_text(OGM, encoding='utf-8')
            # Import it; the result holds the kind that was guessed and the document.
            result = chapter_files.import_job({'path': str(source), 'language': 'en'})
            # The format was recognised as OGM.
            self.assertEqual(result['kind'], 'ogm')
            # Set ids were filled in (0 would mean none).
            self.assertNotEqual(result['document']['editions'][0]['uid'], 0)
            # Where the XML export goes.
            target = folder / 'out.xml'
            # Export; the answer says how many bytes were written.
            wrote = chapter_files.export_job({'document': result['document'], 'kind': 'xml', 'path': str(target)})
            # More than a token amount was written.
            self.assertGreater(wrote['bytes'], 100)
            # Reading the file back gives the two chapters.
            self.assertEqual(len(chapters.from_matroska_xml(target.read_bytes())['editions'][0]['chapters']), 2)
            # A second export to the same path must refuse rather than overwrite.
            with self.assertRaises(FileExistsError):
                # Second export to the same path: the job must refuse to overwrite.
                chapter_files.export_job({'document': result['document'], 'kind': 'xml', 'path': str(target)})
            # Missing file case follows.
            with self.assertRaises(ValueError):
                # Importing a file that does not exist is a ValueError.
                chapter_files.import_job({'path': str(folder / 'missing.txt')})
            # Unknown language case follows.
            with self.assertRaises(ValueError):
                # An unknown language code is refused.
                chapter_files.import_job({'path': str(source), 'language': 'zz-nope'})
            # Unsupported export kind case follows.
            with self.assertRaises(ValueError):
                # An unsupported export kind is refused.
                chapter_files.export_job({'document': result['document'], 'kind': 'doc', 'path': str(folder / 'x')})
            # The result must be JSON-serialisable because the worker prints it for the app.
            json.dumps(result)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run this file's tests through unittest when started directly.
    unittest.main()
