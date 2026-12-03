# The fixes for the independent review of #185 (#197). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import library_metadata
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))
OUT_OF_ORDER = [(3000, 4500, 'Two'), (1500, 3000, 'One'), (4500, 6000, 'Three')]
# Move every sound packet from 1 s on 0.1 s later: a hole of 100 ms inside the clip.
HOLE = "setts=pts='if(gte(PTS,1/TB),PTS+0.1/TB,PTS)':dts='if(gte(DTS,1/TB),DTS+0.1/TB,DTS)'"
LATE = "setts=pts='PTS+0.2/TB':dts='DTS+0.2/TB'"
SAME_START = [(0, 2000, 'Zero'), (2000, 4000, 'First'), (2000, 6000, 'Second')]


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class ChapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = [media.make_clip(cls.folder / f'base{n}.mp4', media.H264, n, seconds=6) for n in range(2)]
        cls.unsorted = media.add_text(cls.base[0], cls.folder / 'unsorted.mkv', chapters=OUT_OF_ORDER)
        cls.same = media.add_text(cls.base[0], cls.folder / 'same.mkv', chapters=SAME_START)
        cls.good = media.add_text(cls.base[1], cls.folder / 'good.mkv',
                                  chapters=[(0, 3000, 'A'), (3000, 6000, 'B')])

    def join_refused(self, clips, extension):
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        with self.assertRaises(AssertionError) as caught:
            sections_joined([(clip, None, None) for clip in clips], output)
        self.assertFalse(output.exists())
        return str(caught.exception)

    def test_197_a_join_refuses_a_clip_whose_chapters_are_stored_out_of_order(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                message = self.join_refused([self.unsorted, self.good], extension)
                self.assertIn('unsorted.mkv', message)
                self.assertIn('out of order', message)

    def test_197_a_join_refuses_a_clip_with_two_chapters_at_the_same_time(self):
        for extension in ('mkv', 'mp4'):
            with self.subTest(extension=extension):
                message = self.join_refused([self.good, self.same], extension)
                self.assertIn('same.mkv', message)
                self.assertIn('quietly lose', message)

    def test_197_chapters_in_order_still_join(self):
        other = media.add_text(self.base[0], self.folder / 'other.mkv', chapters=[(0, 2000, 'X'), (2000, 6000, 'Y')])
        output = self.folder / 'fine.mp4'
        self.assertIn('Joined and verified 2 clip(s)',
                      sections_joined([(self.good, None, None), (other, None, None)], output))

    def test_197_the_ffmpeg_fallback_does_not_publish_a_join_whose_chapters_mkvtoolnix_refused(self):
        # With the up-front check switched off, the MKVToolNix route finds the chapters lost; the FFmpeg route, which
        # would measure against FFmpeg's own short list, must not then save the join.
        def unchecked(sources, movies=None):
            return [worker.read_matroska_chapters(s, worker.matroska_chapter_tools()[0]) for s in sources]
        output = self.folder / 'fallback.mkv'
        with patch.object(worker, 'check_joinable_chapters', unchecked), self.assertRaises(AssertionError) as caught:
            sections_joined([(self.unsorted, None, None), (self.good, None, None)], output)
        self.assertFalse(output.exists())
        self.assertIn('unsorted.mkv', str(caught.exception))
        self.assertNotIn('Appending with FFmpeg', str(caught.exception))

    def test_197_remux_to_mp4_and_mov_refuses_chapters_that_start_together_before_writing(self):
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'same.{extension}'
                seen = []
                with self.assertRaisesRegex(ValueError, 'start at the same time|stores 3 chapter'):
                    worker.remux(self.same, output, seen.append)
                self.assertFalse(output.exists())
                self.assertFalse(any(self.folder.glob(f'*{output.name}*partial*')))

    def test_197_remux_checks_the_chapters_before_anything_is_written(self):
        # Every step that goes on to write is after check_native_video_compatibility.
        with patch.object(worker, 'check_native_video_compatibility', side_effect=AssertionError('went on')):
            with self.assertRaisesRegex(ValueError, 'out of order'):
                worker.remux(self.unsorted, self.folder / 'early.mp4', lambda _: None)

    def test_197_remux_refuses_mp4_when_mkvtoolnix_is_missing_and_the_mkv_has_chapters(self):
        with patch.object(worker, 'mkv_tool_path', lambda name: None):
            output = self.folder / 'missing-tools.mp4'
            with self.assertRaisesRegex(ValueError, 'MKVToolNix'):
                worker.remux(self.good, output, lambda _: None)
            self.assertFalse(output.exists())

    def test_197_remux_without_chapters_does_not_need_mkvtoolnix(self):
        plain = media.add_text(self.base[1], self.folder / 'plain.mkv')
        output = self.folder / 'plain.mp4'
        with patch.object(worker, 'mkv_tool_path', lambda name: None):
            worker.remux(plain, output, lambda _: None)
        self.assertTrue(output.exists())


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SoundHoleTests(unittest.TestCase):
    """A hole inside a clip's compressed sound would slide later sound earlier in an MP4 or MOV join (#197 S3)."""
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        media.SOUND.setdefault('mp2', ('-c:a', 'mp2', '-b:a', '192k'))

    def clip(self, name, codec, number=0, hole=None, ext='.mkv'):
        whole = media.make_clip(self.folder / f'{name}-whole{ext}', media.H264, number, seconds=3, codec=codec)
        if not hole:
            return whole
        out = self.folder / f'{name}{ext}'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', whole, '-map', '0', '-c', 'copy',
                  '-bsf:a', hole, out)
        return out

    def join(self, clips, extension, trims=None):
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        return output, sections_joined([(c, *(trims or (None, None))) for c in clips], output)

    def test_197_a_hole_inside_a_clip_is_refused_in_mp4_and_mov_for_every_sound_format(self):
        for codec in ('ac3', 'eac3', 'mp3', 'mp2', 'dts', 'aac'):
            if not media.has_encoder({'ac3': 'ac3', 'eac3': 'eac3', 'mp3': 'libmp3lame', 'mp2': 'mp2',
                                      'dts': 'dca', 'aac': 'aac'}[codec]):
                continue
            clips = [self.clip(f'{codec}{n}', codec, n, hole=HOLE) for n in range(2)]
            for extension in ('mp4', 'mov'):
                with self.subTest(codec=codec, extension=extension):
                    output = self.folder / f'refused-{codec}.{extension}'
                    with self.assertRaises(AssertionError) as caught:
                        sections_joined([(c, None, None) for c in clips], output)
                    self.assertFalse(output.exists())
                    if codec == 'mp2' and extension == 'mp4':
                        # MP4 cannot hold MP2 at all, which is said first (D-099).
                        self.assertIn('MP2 sound, which MP4 cannot keep', str(caught.exception))
                    else:
                        self.assertIn('Choose MKV output', str(caught.exception))
                    self.assertIn(f'{codec}0.mkv', str(caught.exception))

    def test_197_a_hole_does_not_stop_an_mkv_join(self):
        clips = [self.clip(f'mkvac3{n}', 'ac3', n, hole=HOLE) for n in range(2)]
        output, text = self.join(clips, 'mkv')
        self.assertIn('Joined and verified 2 clip(s)', text)

    def test_197_ordinary_clips_still_join_to_mp4_and_mov(self):
        phone = [self.clip(f'phone{n}', 'aac', n, ext='.mp4') for n in range(2)]
        rewritten = []
        for n, source in enumerate(phone):
            out = self.folder / f'rewritten{n}.mkv'
            media.run('mkvmerge', '-q', '-o', out, source)
            rewritten.append(out)
        late = []
        for n in range(2):
            out = self.folder / f'late{n}.mkv'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip(f'late{n}', 'aac', n),
                      '-map', '0', '-c', 'copy', '-bsf:a', LATE, out)
            late.append(out)
        for label, clips in (('phone', phone), ('mkvmerge', rewritten), ('late', late)):
            for extension in ('mp4', 'mov'):
                with self.subTest(clips=label, extension=extension):
                    self.assertIn('Joined and verified 2 clip(s)', self.join(clips, extension)[1])


class CatalogRedirectTests(unittest.TestCase):
    START = 'https://api.themoviedb.org/3/search'

    def follow(self, target):
        request = urllib.request.Request(self.START, headers={'Authorization': 'Bearer secret'})  # noqa: S310
        return library_metadata.StayOnServer().redirect_request(request, None, 302, 'Found', {}, target)

    def test_197_a_redirect_with_a_user_name_or_a_backslash_before_an_at_sign_is_refused(self):
        for target in ('https://evil.example\\@api.themoviedb.org/x', 'https://user:pw@api.themoviedb.org/x',
                       'https://api.themoviedb.org@evil.example/x'):
            with self.subTest(target=target), self.assertRaises(urllib.error.HTTPError):
                self.follow(target)

    def test_197_a_redirect_to_another_port_is_refused_and_the_same_port_is_followed(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.follow('https://api.themoviedb.org:8443/x')
        with self.assertRaises(urllib.error.HTTPError):
            self.follow('https://api.themoviedb.org:notaport/x')
        self.assertEqual(self.follow('https://api.themoviedb.org:443/x').full_url, 'https://api.themoviedb.org:443/x')
        self.assertEqual(self.follow('https://api.themoviedb.org/other').full_url, 'https://api.themoviedb.org/other')


if __name__ == '__main__':
    unittest.main()
