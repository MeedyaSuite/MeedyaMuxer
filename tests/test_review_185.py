# The fixes for the independent review of the #183 and triage fixes (#185). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))
# Move every sound packet from 1 s on 0.1 s later: a hole of 100 ms inside the clip.
HOLE = "setts=pts='if(gte(PTS,1/TB),PTS+0.1/TB,PTS)':dts='if(gte(DTS,1/TB),DTS+0.1/TB,DTS)'"


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SoundHoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clip_with_hole(self, name, codec):
        whole = media.make_clip(self.folder / f'{name}-whole.mkv', media.H264, 0, seconds=3, codec=codec)
        holed = self.folder / f'{name}.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', whole, '-map', '0', '-c', 'copy',
                  '-bsf:a', HOLE, holed)
        return holed

    def refused(self, clips, extension):
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        with self.assertRaises(AssertionError) as caught:
            sections_joined([(clip, None, None) for clip in clips], output)
        self.assertFalse(output.exists())
        return str(caught.exception)

    def test_185_a_hole_inside_a_pcm_clip_is_refused_not_joined_with_the_sound_moved(self):
        clips = [self.clip_with_hole(f'pcm{n}', 'pcm') for n in range(2)]
        for extension in ('mov', 'mp4'):
            with self.subTest(extension=extension):
                self.assertIn('Choose MKV output', self.refused(clips, extension))

    def test_185_a_hole_inside_an_aac_clip_is_refused_too(self):
        clips = [self.clip_with_hole(f'aac{n}', 'aac') for n in range(2)]
        for extension in ('mov', 'mp4'):
            with self.subTest(extension=extension):
                self.assertIn('Choose MKV output', self.refused(clips, extension))

    def test_185_pcm_that_stops_100_ms_early_is_refused_but_4_and_10_ms_still_join(self):
        early = [media.make_clip(self.folder / f'early{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                 sound_seconds=2.9) for n in range(2)]
        self.assertIn('Choose MKV output', self.refused(early, 'mov'))
        for short in (2.996, 2.99):
            clips = [media.make_clip(self.folder / f'short{short}-{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                     sound_seconds=short) for n in range(2)]
            output = self.folder / f'short{short}.mov'
            self.assertIn('Joined and verified 2 clip(s)', sections_joined([(c, None, None) for c in clips], output))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class UnsortedChapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=6)

    def test_127_chapters_stored_out_of_order_are_refused_for_mp4_and_mov_not_dropped(self):
        source = media.add_text(self.base, self.folder / 'unsorted.mkv',
                                chapters=[(3000, 4500, 'Two'), (1500, 3000, 'One'), (4500, 6000, 'Three')])
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'unsorted.{extension}'
                with self.assertRaisesRegex(ValueError, 'stored out of order'):
                    worker.remux(source, output, lambda _: None)
                self.assertFalse(output.exists())

    def test_127_chapters_in_order_still_copy(self):
        source = media.add_text(self.base, self.folder / 'sorted.mkv',
                                chapters=[(1500, 3000, 'One'), (3000, 4500, 'Two'), (4500, 6000, 'Three')])
        output = self.folder / 'sorted.mp4'
        worker.remux(source, output, lambda _: None)
        self.assertEqual([worker.user_tags(c).get('title') for c in worker.probe(output)['chapters']],
                         ['One', 'Two', 'Three'])


if __name__ == '__main__':
    unittest.main()
