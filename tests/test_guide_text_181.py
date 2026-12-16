# Guide text in other code tables and with control bytes (#181 point 1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg on generated recordings. The cases are those the independent review found (R7, #181)."""
# Standard-library imports: dates, JSON parsing, paths, ffmpeg lookup, subprocesses, temp dirs, unittest, mocks.
from datetime import datetime, timezone  # UTC times for the fake guide clock
# json parses ffprobe's tag output.
import json
# Path builds file paths inside the temp folder.
from pathlib import Path
# shutil.which looks for ffmpeg and ffprobe on the PATH.
import shutil
# subprocess runs ffprobe to read the tags back.
import subprocess
# sys.path is extended below.
import sys
# tempfile makes the scratch folder for the generated recordings.
import tempfile
# unittest is the standard test framework.
import unittest
# patch replaces a function temporarily, used to simulate the guide reader failing.
from unittest.mock import patch

# Make the project's src/ folder and this tests/ folder importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# tests/ goes on the import path as well, so the fixture module is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# fixtures = test helpers that build fake broadcast recordings; guide = the module under test; worker = the copy pipeline.
import broadcast_fixtures as fixtures
# Test helpers that build fake broadcast recordings.
import broadcast_guide as guide
# The module under test.
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are on PATH; used to skip the real-FFmpeg tests otherwise.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Fixed start time for the fake programme (UTC) so the generated guide data is repeatable.
START = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)


# Builds one DVB short-event descriptor (tag 0x4D, EN 300 468): language 'eng', then a length byte and the
# name bytes, then a length byte and the description bytes. Raw bytes let tests choose the code table.
def event(name, text):
    # Descriptor body = language + len(name) + name + len(text) + text; tag 0x4D marks a short event.
    return fixtures.descriptor(0x4D, b'eng' + bytes([len(name)]) + name + bytes([len(text)]) + text)


# Protects guide.decode_text, which turns the raw bytes of a broadcast programme guide into text. Real
# broadcasts use several code tables and sometimes junk; a regression would show garbled titles or let
# control bytes into file tags (#181 point 1).
class DecodeTests(unittest.TestCase):
    # Scenario: text that starts with the leading byte of each wide code table (0x11 UTF-16, 0x12 Korean,
    # 0x13 simplified Chinese, 0x14 traditional Chinese). A failure means non-Latin guide text is unreadable.
    def test_wide_tables_are_read(self):
        # 0x11 = UTF-16 big-endian table: must round-trip plain English.
        self.assertEqual(guide.decode_text(b'\x11' + 'News at Ten'.encode('utf-16-be')), 'News at Ten')
        # 0x12 = EUC-KR table: Korean text.
        self.assertEqual(guide.decode_text(b'\x12' + '뉴스'.encode('euc-kr')), '뉴스')
        # 0x13 = GB2312 table: simplified Chinese.
        self.assertEqual(guide.decode_text(b'\x13' + '新闻'.encode('gb2312')), '新闻')
        # 0x14 = Big5 table: traditional Chinese.
        self.assertEqual(guide.decode_text(b'\x14' + '新聞'.encode('big5')), '新聞')

    # Scenario: bytes in a table the code cannot read. A failure means garbage guessed from unknown bytes
    # would be shown to the user as a title instead of an empty string.
    def test_unreadable_text_is_dropped_not_guessed(self):
        # 0x1f introduces an encoding that is not supported (Freesat-style compressed text): expect ''.
        self.assertEqual(guide.decode_text(b'\x1f\x01\x9a\x00\x3c'), '')
        # 0x0e is a reserved table selector, so the whole text is rejected rather than guessed.
        self.assertEqual(guide.decode_text(b'\x0e abc'), '')

    # Scenario: NUL, ESC and BEL bytes mixed into text, plus carriage return (\r) and 0x8a (the DVB
    # line-break code). A failure means control bytes leak into tags, or the line break is lost.
    def test_control_characters_go_and_the_new_line_stays(self):
        # NUL, ESC, BEL and \r are removed, and 0x8a becomes a newline, so the result is 'abc' + 'd\ne'.
        self.assertEqual(guide.decode_text(b'a\x00b\x1b\x07c\rd\x8ae'), 'abc' + 'd\ne')

    # Scenario: 10000 bytes of input. A failure means huge guide text could bloat file tags past MAX_TEXT.
    def test_text_is_cut_to_a_limit(self):
        # Output length must be capped at exactly guide.MAX_TEXT characters.
        self.assertEqual(len(guide.decode_text(b'x' * 10000)), guide.MAX_TEXT)


# Protects the whole path from a broadcast recording (.ts) with guide data to the title tag of the copied
# .mkv/.mp4, using real FFmpeg. A regression means guide titles go missing or a bad guide stops the copy
# (cases found by the independent review R7, #181). Skipped when FFmpeg is not installed.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class CopyTests(unittest.TestCase):
    # Builds one plain 2-second recording shared by every test in the class (slow to make, so made once).
    @classmethod
    def setUpClass(cls):
        # TemporaryDirectory object kept on the class so tearDownClass can delete it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path form of the temp folder where all generated media lives.
        cls.folder = Path(cls.holder.name)
        # The recording without any guide data; tests add guide tables to copies of it.
        cls.plain = cls.folder / 'plain.ts'
        # Generate a 2-second transport stream with fixtures (uses ffmpeg).
        fixtures.make_recording(cls.plain, seconds=2)

    # Deletes the temp folder and everything generated in it.
    @classmethod
    def tearDownClass(cls):
        # Remove the temp folder.
        cls.holder.cleanup()

    # Helper: returns the container-level tags of a file as a dict, read with ffprobe (JSON output).
    def tags(self, path):
        # Run ffprobe quietly (-v error), asking only for format tags, as JSON; capture text output.
        text = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', str(path)],
                              capture_output=True, text=True).stdout
        # Parse the JSON; a file with no tags has no 'tags' key, so default to an empty dict.
        return json.loads(text)['format'].get('tags', {})

    # Helper: makes a recording whose guide holds one event (name, text), copies it with the real copy
    # routine into the given container extension, and returns the tags with lower-cased keys.
    # The source recording is built once per label; each call writes a new uniquely numbered output.
    def copy(self, label, name, text, extension):
        # Guide-bearing source recording named after the label.
        source = self.folder / f'{label}.ts'
        # Build it only on first use (the .mkv and .mp4 cases share it).
        if not source.exists():
            # One event starting at START, lasting 60 s, running status 4 (running), with one descriptor.
            fixtures.add_guide(self.plain, source, events=[(START, 60, 4, [event(name, text)])])
        # Unique output name: the count of files already present avoids clashes between calls.
        out = self.folder / f'{label}-{len(list(self.folder.iterdir()))}{extension}'
        # Run the real copy; the lambda discards progress lines and the data sidecar file is switched off.
        worker.copy_plain(source, out, lambda line: None, data_sidecar=False)
        # Lower-case the keys because MKV and MP4 muxers differ in tag-name capitalisation.
        return {key.lower(): value for key, value in self.tags(out).items()}

    # Scenario: guide titles written in UTF-16, Big5 and GB2312, copied to both MKV and MP4. A failure
    # means non-Latin programme titles are lost or mangled in the output file's title tag.
    def test_titles_in_other_tables_reach_the_tags(self):
        # Each row: label, name bytes, description bytes, and the title expected in the tag.
        for label, name, text, wanted in (
                ('ucs2', b'\x11' + 'News at Ten'.encode('utf-16-be'), b'\x11' + 'Headlines'.encode('utf-16-be'),
                 'News at Ten'),
                ('big5', b'\x14' + '新聞'.encode('big5'), b'\x14' + '天氣'.encode('big5'), '新聞'),
                ('gb2312', b'\x13' + '新闻'.encode('gb2312'), b'x', '新闻')):
            # Both containers store tags differently, so each must be checked.
            for extension in ('.mkv', '.mp4'):
                # subTest reports each label/container pair separately instead of stopping at the first failure.
                with self.subTest(label=label, extension=extension):
                    # The title tag must equal the decoded programme name.
                    self.assertEqual(self.copy(label, name, text, extension).get('title'), wanted)

    # Scenario: guide text that cannot be decoded, and text full of control bytes. A failure means a
    # bad guide aborts the copy, or control characters get into the file's tags.
    def test_unreadable_and_control_text_never_stops_the_copy(self):
        # 'freesat' = undecodable text; 'ctrl' = NUL, ESC, CR/LF and BEL embedded in the strings.
        for label, name, text in (('freesat', b'\x1f\x01\x9a\x00\x3c\x81', b'\x1f\x02\x00\x00\x41'),
                                  ('ctrl', b'Evil\x00Name\x1b[31m\r\nX', b'Desc\x07')):
            # Check both output containers.
            for extension in ('.mkv', '.mp4'):
                # Report each combination separately.
                with self.subTest(label=label, extension=extension):
                    # Copy must succeed (an exception here would fail the test) and return the tags.
                    tags = self.copy(label, name, text, extension)
                    # Only the control-byte case has a known expected title.
                    if label == 'ctrl':
                        # NUL and ESC bytes are dropped but '[31m' stays; the CR LF pair ends up as one newline.
                        self.assertEqual(tags.get('title'), 'EvilName[31m\nX')
                    # No tag value may contain a control character other than the newline.
                    for value in tags.values():
                        # No value may hold a control character below 32, except the newline.
                        self.assertFalse([char for char in value if ord(char) < 32 and char != '\n'], value)

    # Scenario: the guide reader raises an error part-way (simulated with a mock). A failure means a
    # guide fault would abort the whole copy, or the guide title would still appear.
    def test_a_failure_in_the_guide_drops_only_the_guide_tags(self):
        # A recording that does carry guide data.
        source = self.folder / 'failing.ts'
        # Add one ordinary event to the recording.
        fixtures.add_guide(self.plain, source, events=[(START, 60, 4, [event(b'Name', b'Text')])])
        # Make guide.read_file raise RuntimeError for the duration of the copy.
        with patch.object(guide, 'read_file', side_effect=RuntimeError('broken')):
            # Destination file for the copy.
            out = self.folder / 'failing.mkv'
            # The copy must still finish (no exception escapes).
            worker.copy_plain(source, out, lambda line: None, data_sidecar=False)
        # The media file was produced despite the guide fault.
        self.assertTrue(out.exists())
        # But the title tag must be absent, since the guide could not be read.
        self.assertNotIn('title', {key.lower() for key in self.tags(out)})


# Allows running this file directly with python3.
if __name__ == '__main__':
    # Run the tests when the file is executed directly.
    unittest.main()
