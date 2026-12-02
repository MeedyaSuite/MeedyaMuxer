# Check the worker tidy items of #195 (B7), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small checks on generated data. Each test names the item of #195 it covers."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

ROOT = Path(__file__).resolve().parents[1]


class FailedReadsFailClosed(unittest.TestCase):
    def test_a_failed_subtitle_probe_is_not_read_as_no_text_subtitles(self):  # item 4
        with patch.object(worker, 'run', side_effect=RuntimeError('ffprobe failed')):
            with self.assertRaisesRegex(ValueError, r'clip\.mp4 could not be read.*Nothing was joined'):
                worker.has_mov_text(Path('clip.mp4'))

    def test_a_good_probe_still_answers(self):
        with patch.object(worker, 'run', return_value='mov_text\n'):
            self.assertTrue(worker.has_mov_text(Path('clip.mp4')))
        with patch.object(worker, 'run', return_value='subrip\n'):
            self.assertFalse(worker.has_mov_text(Path('clip.mp4')))


class ToolErrorsKeepTheToolsOwnText(unittest.TestCase):
    def test_a_failed_ffmpeg_shows_its_own_message_not_a_guess_about_subtitles(self):  # item 5
        error = worker.command_failure('/x/ffmpeg', 183, 'Invalid data found when processing input\n')
        text = str(error)
        self.assertIn('exited with status 183', text)
        self.assertIn('Invalid data found when processing input', text)
        self.assertNotIn('subtitle', text.lower())


@unittest.skipUnless(shutil.which('swiftc') and media.FFMPEG, 'swiftc and FFmpeg are needed')
class AppleCopyKeepsTheChapterLink(unittest.TestCase):
    def test_a_chapter_list_only_the_picture_pointed_to_is_pointed_to_from_the_sound(self):  # item 6
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            helper = folder / 'AppleAudioCopy'
            built = subprocess.run([shutil.which('swiftc'), '-O', '-parse-as-library', '-module-cache-path',
                                    str(folder / 'cache'), str(ROOT / 'src' / 'AppleAudioCopy.swift'), '-o', str(helper)],
                                   capture_output=True, text=True)
            if built.returncode:
                self.skipTest(f'AppleAudioCopy did not build: {built.stderr[-200:]}')
            (folder / 'chapters.txt').write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n'
                                                 '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Two\n')
            source = folder / 'source.mov'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=2',
                      '-f', 'lavfi', '-i', 'sine=duration=2', '-i', folder / 'chapters.txt', '-map', '0', '-map', '1',
                      '-map_metadata', '2', '-c:v', 'mpeg4', '-c:a', 'aac', source)
            data = bytearray(source.read_bytes())
            first = data.find(b'tref')
            second = data.find(b'tref', first + 4)
            self.assertGreater(second, first, 'FFmpeg should link the chapters from the picture and the sound')
            # Make only the picture's link remain, as Apple's own files have it.
            data[second:second + 4] = b'free'
            source.write_bytes(data)
            output = folder / 'sound.mov'
            subprocess.run([str(helper), 'copy', str(source), str(output), 'audio'], check=True, capture_output=True)
            self.assertEqual(output.read_bytes().count(b'chap'), 1, 'the copied sound must point to the chapter list')


class HevcSetupWithTrailingBytes(unittest.TestCase):
    def data(self, mark):
        parameter = b'abc'
        return (bytes([1]) + bytes(21) + bytes([1]) + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big')
                + parameter)

    def test_trailing_bytes_are_compared_as_they_are_and_the_mark_is_still_cleared(self):  # item 7
        from video_preservation import hevc_configuration_without_completeness as cleared
        marked, plain = self.data(0x80) + b'\x07\x08', self.data(0) + b'\x07\x08'
        self.assertEqual(cleared(marked), plain)
        self.assertNotEqual(cleared(marked), cleared(self.data(0x80) + b'\x07\x09'))
        self.assertIsNone(cleared(self.data(0)[:-1]))


@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge'), 'FFmpeg and MKVToolNix are needed')
class MotionJpegRange(unittest.TestCase):
    def make(self, folder, name, pix_fmt):
        path = folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=1',
                  '-c:v', 'mjpeg', '-strict', 'unofficial', '-pix_fmt', pix_fmt, '-color_range',
                  'tv' if pix_fmt == 'yuv420p' else 'pc', path)
        return path

    def test_limited_range_motion_jpeg_is_refused_for_mov_and_kept_for_mkv_and_full_range(self):  # item 8
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            limited, full = self.make(folder, 'limited.mkv', 'yuv420p'), self.make(folder, 'full.mkv', 'yuvj420p')
            with self.assertRaisesRegex(ValueError, r'limited range, which MOV cannot say.*Choose MKV'):
                worker.remux(limited, folder / 'limited.mov', lambda _: None)
            self.assertFalse((folder / 'limited.mov').exists())
            worker.remux(full, folder / 'full.mov', lambda _: None)
            self.assertTrue((folder / 'full.mov').exists())
            worker.remux(limited, folder / 'limited.mp4', lambda _: None)
            self.assertTrue((folder / 'limited.mp4').exists())


if __name__ == '__main__':
    unittest.main()
