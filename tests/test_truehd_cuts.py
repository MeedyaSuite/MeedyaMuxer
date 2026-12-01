# Check that a section cut from a TrueHD clip starts its sound on a major sync packet (run plan P14, #42).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""TrueHD resynchronises only at major sync packets, about every 16 packets. FFmpeg drops the packets before the
first one when it is given a stream that starts anywhere else, so a cut must start the sound on one itself.

The clips are generated here with FFmpeg's own TrueHD encoder and joined with MKVToolNix, in a temporary folder.
Nothing is played and no real recording is used.
"""
from fractions import Fraction
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

media.SOUND.setdefault('truehd', ('-c:a', 'truehd', '-strict', '-2'))
RATE = media.KINDS[media.H264][1]
# 30000/1001 pictures a second, so that a keyframe (every 30 pictures, at 1.001 s) falls between major syncs.
PICTURES = Fraction(30000, 1001)


def packet(pts, key=False):
    return {'pts': Fraction(pts), 'duration': Fraction(1, 1200), 'key': key, 'hash': str(pts)}


class MajorSyncPlanTests(unittest.TestCase):
    def test_a_cut_keeps_nothing_before_the_first_major_sync_packet(self):
        track = [packet(Fraction(n, 1200), n % 16 == 0) for n in range(200)]
        kept = worker.section_sound(track, 1, Fraction(21, 1200), None, (), (), False, False, {1})
        self.assertEqual(kept[0], 32)
        self.assertEqual(kept[-1], 199)
        # Other sound is not touched, and a section that is not cut at its start keeps every packet.
        self.assertEqual(worker.section_sound(track, 1, Fraction(21, 1200), None, (), (), False, False)[0], 21)
        self.assertEqual(worker.section_sound(track, 1, None, None, (), (), False, False, {1})[0], 0)

    def test_no_major_sync_packet_at_all_keeps_nothing(self):
        self.assertEqual(worker.from_major_sync([packet(n) for n in range(5)], [1, 2, 3]), [])


@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('truehd')
                     and media.has_encoder('libx264'), 'FFmpeg with TrueHD and x264, and MKVToolNix are needed')
class TrueHdJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = [media.make_clip(cls.folder / f'truehd-{n}.mkv', media.H264, n, codec='truehd',
                                     picture_rate=PICTURES) for n in range(3)]

    def test_a_cut_section_starts_its_sound_on_a_major_sync_packet(self):
        clip = self.clips[0]
        movie = worker.join_probe(clip)
        for first in (True, False):
            staged, _ = worker.trim_join_clip(clip, movie, Fraction(1001, 1000), Fraction(3003, 1000),
                                              self.folder / f'section-{first}', first_section=first)
            part = worker.read_clip_packets(staged)
            picture = min(p['pts'] for p in part[0])
            self.assertTrue(part[1][0]['key'])
            # The sound starts within 16 packets (13.4 ms) after the first picture, and not before it.
            self.assertGreaterEqual(part[1][0]['pts'], picture)
            self.assertLess(part[1][0]['pts'] - picture, Fraction(16, 1200) + Fraction(2, 1000))

    def test_trimmed_truehd_sections_join_into_mkv_in_step(self):
        output = self.folder / 'joined.mkv'
        job = {'sources': list(map(str, self.clips)), 'destination': str(output),
               'trims': [{'start': '1.001', 'end': '3.003'}] * 3}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        self.assertEqual([t['codec_name'] for t in worker.join_probe(output)['streams']], ['h264', 'truehd'])
        shown = sorted(p['pts'] for p in worker.read_clip_packets(output)[0])
        self.assertEqual(len(shown), 180)
        joined = media.timed_sound(output, RATE)
        for number, clip in enumerate(self.clips):
            source = media.timed_sound(clip, RATE)
            at = float(shown[number * 60])
            # The first 14 ms of each section are silent, so look from 50 ms on. 30 pictures is 1.001 s.
            [row] = media.sound_lags([(source, round(1.001 * RATE))], joined, RATE, [at], (0.05, 0.8, 1.9))
            for offset, lag, difference in row:
                self.assertLessEqual(abs(lag), 1, f'section {number + 1} at {offset} s: {lag:.3f} ms')
                self.assertEqual(difference, 0)


if __name__ == '__main__':
    unittest.main()
