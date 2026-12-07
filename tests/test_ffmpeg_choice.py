# Which FFmpeg is in use, the supported range, the notice for a newer one, and the override folder (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.
from pathlib import Path
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import ffmpeg_choice
import media_analysis
import remux_helper as worker


def fake_ffmpeg(folder, banner):
    path = Path(folder, 'ffmpeg')
    path.write_text(f'#!/bin/sh\necho "{banner}"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    Path(folder, 'ffprobe').write_text('#!/bin/sh\n')
    Path(folder, 'ffprobe').chmod(0o755)
    return str(path)


class VersionTests(unittest.TestCase):
    def test_versions_are_read_from_the_first_line(self):
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version 9.1 Copyright (c) 2000-2026'), (9, 1, 0))
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version n9.0.2 Copyright'), (9, 0, 2))
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version 9.1.1-tessus https://x'), (9, 1, 1))
        self.assertIsNone(ffmpeg_choice.parse_version('ffmpeg version N-123456-gabcdef Copyright'))
        self.assertIsNone(ffmpeg_choice.parse_version(''))

    def test_the_notice_is_only_for_a_version_newer_than_the_newest_tested(self):
        with tempfile.TemporaryDirectory() as folder:
            for banner, notice in (('ffmpeg version 9.0.2 Copyright', False), ('ffmpeg version 9.1 Copyright', False),
                                   ('ffmpeg version 9.1.3 Copyright', False), ('ffmpeg version 9.2 Copyright', True),
                                   ('ffmpeg version 10.0 Copyright', True), ('ffmpeg version 8.1 Copyright', True),
                                   ('ffmpeg version N-5-gabc Copyright', True)):
                path = fake_ffmpeg(folder, banner)
                ffmpeg_choice._versions.clear()
                lines = ffmpeg_choice.describe(path)
                with self.subTest(banner=banner):
                    self.assertEqual(len(lines) > 1 or 'could not be recognised' in lines[0], notice, lines)
                    if notice:
                        self.assertIn('every job is still checked', ' '.join(lines).lower())

    def test_the_notice_never_blocks(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'progress') as said, \
                patch.object(worker, 'tool', lambda name: fake_ffmpeg(folder, 'ffmpeg version 99.0 Copyright')):
            ffmpeg_choice._versions.clear()
            worker.report_ffmpeg_choice()
        self.assertIn('has not been tested', ' '.join(call.args[0] for call in said.call_args_list))

    def test_an_unreadable_version_banner_never_stops_a_job(self):
        broken = UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte')
        with patch.object(ffmpeg_choice.subprocess, 'run', side_effect=broken):
            ffmpeg_choice._versions.clear()
            self.assertIsNone(ffmpeg_choice.installed_version('/no/ffmpeg'))
        with patch.object(ffmpeg_choice, 'describe', side_effect=broken), patch.object(worker, 'tool', lambda name: '/x'):
            worker.report_ffmpeg_choice()  # must return quietly, not raise
        ffmpeg_choice._versions.clear()


class OverrideTests(unittest.TestCase):
    def test_the_override_folder_is_used_first_by_the_worker_and_the_analysis(self):
        with tempfile.TemporaryDirectory() as folder:
            fake_ffmpeg(folder, 'ffmpeg version 9.0.2 Copyright')
            with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: folder}):
                self.assertEqual(worker.tool('ffmpeg'), str(Path(folder, 'ffmpeg')))
                self.assertEqual(worker.tool('ffprobe'), str(Path(folder, 'ffprobe')))
                self.assertEqual(media_analysis.find('ffmpeg'), str(Path(folder, 'ffmpeg')))

    def test_a_missing_or_wrong_override_falls_back_to_the_installed_copy(self):
        with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: '/no/such/folder'}):
            self.assertIsNone(ffmpeg_choice.override_directory())
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: folder}):
            # A folder with no ffmpeg in it: the normal search decides, as before.
            self.assertNotEqual(worker.find_tool('ffmpeg', (folder,)), str(Path(folder, 'ffmpeg')))


if __name__ == '__main__':
    unittest.main()
