# Guide text in other code tables and with control bytes (#181 point 1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg on generated recordings. The cases are those the independent review found (R7, #181)."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import broadcast_guide as guide
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
START = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)


def event(name, text):
    return fixtures.descriptor(0x4D, b'eng' + bytes([len(name)]) + name + bytes([len(text)]) + text)


class DecodeTests(unittest.TestCase):
    def test_wide_tables_are_read(self):
        self.assertEqual(guide.decode_text(b'\x11' + 'News at Ten'.encode('utf-16-be')), 'News at Ten')
        self.assertEqual(guide.decode_text(b'\x12' + '뉴스'.encode('euc-kr')), '뉴스')
        self.assertEqual(guide.decode_text(b'\x13' + '新闻'.encode('gb2312')), '新闻')
        self.assertEqual(guide.decode_text(b'\x14' + '新聞'.encode('big5')), '新聞')

    def test_unreadable_text_is_dropped_not_guessed(self):
        self.assertEqual(guide.decode_text(b'\x1f\x01\x9a\x00\x3c'), '')
        self.assertEqual(guide.decode_text(b'\x0e abc'), '')

    def test_control_characters_go_and_the_new_line_stays(self):
        self.assertEqual(guide.decode_text(b'a\x00b\x1b\x07c\rd\x8ae'), 'abc' + 'd\ne')

    def test_text_is_cut_to_a_limit(self):
        self.assertEqual(len(guide.decode_text(b'x' * 10000)), guide.MAX_TEXT)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class CopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        cls.plain = cls.folder / 'plain.ts'
        fixtures.make_recording(cls.plain, seconds=2)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def tags(self, path):
        text = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', str(path)],
                              capture_output=True, text=True).stdout
        return json.loads(text)['format'].get('tags', {})

    def copy(self, label, name, text, extension):
        source = self.folder / f'{label}.ts'
        if not source.exists():
            fixtures.add_guide(self.plain, source, events=[(START, 60, 4, [event(name, text)])])
        out = self.folder / f'{label}-{len(list(self.folder.iterdir()))}{extension}'
        worker.copy_plain(source, out, lambda line: None, data_sidecar=False)
        return {key.lower(): value for key, value in self.tags(out).items()}

    def test_titles_in_other_tables_reach_the_tags(self):
        for label, name, text, wanted in (
                ('ucs2', b'\x11' + 'News at Ten'.encode('utf-16-be'), b'\x11' + 'Headlines'.encode('utf-16-be'),
                 'News at Ten'),
                ('big5', b'\x14' + '新聞'.encode('big5'), b'\x14' + '天氣'.encode('big5'), '新聞'),
                ('gb2312', b'\x13' + '新闻'.encode('gb2312'), b'x', '新闻')):
            for extension in ('.mkv', '.mp4'):
                with self.subTest(label=label, extension=extension):
                    self.assertEqual(self.copy(label, name, text, extension).get('title'), wanted)

    def test_unreadable_and_control_text_never_stops_the_copy(self):
        for label, name, text in (('freesat', b'\x1f\x01\x9a\x00\x3c\x81', b'\x1f\x02\x00\x00\x41'),
                                  ('ctrl', b'Evil\x00Name\x1b[31m\r\nX', b'Desc\x07')):
            for extension in ('.mkv', '.mp4'):
                with self.subTest(label=label, extension=extension):
                    tags = self.copy(label, name, text, extension)
                    if label == 'ctrl':
                        self.assertEqual(tags.get('title'), 'EvilName[31m\nX')
                    for value in tags.values():
                        self.assertFalse([char for char in value if ord(char) < 32 and char != '\n'], value)
        
    def test_a_failure_in_the_guide_drops_only_the_guide_tags(self):
        source = self.folder / 'failing.ts'
        fixtures.add_guide(self.plain, source, events=[(START, 60, 4, [event(b'Name', b'Text')])])
        with patch.object(guide, 'read_file', side_effect=RuntimeError('broken')):
            out = self.folder / 'failing.mkv'
            worker.copy_plain(source, out, lambda line: None, data_sidecar=False)
        self.assertTrue(out.exists())
        self.assertNotIn('title', {key.lower() for key in self.tags(out)})


if __name__ == '__main__':
    unittest.main()
