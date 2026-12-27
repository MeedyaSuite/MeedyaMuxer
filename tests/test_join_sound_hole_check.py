# Tests that a hole in a clip's sound is found by the join check, not only by the join, and only in tracks that go into the joined file (D-564).
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The check refuses MP4 and MOV for a hole with 'Choose MKV output' (so the app offers Use MKV); MKV and left-out tracks pass; results carry."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track
from test_join_drift_forecast import make_clip

AC3, MP3 = ('ac3', '5.1'), ('mp3', 'stereo')


def with_hole(source, target, track):
    """A copy of `source` (an MKV or MOV) with three sound packets of audio track number `track` (from 0) dropped: a hole of about 0.1 s."""
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0', '-c', 'copy', f'-bsf:a:{track}',
                    "noise=drop='between(n,30,32)'", str(target)], check=True, capture_output=True)
    return target


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class SoundHoleCheckTests(unittest.TestCase):
    """run_join_check on real clips."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.good = make_clip(cls.folder / 'good.mov', 4, [AC3, MP3], seed=0)
        cls.other = make_clip(cls.folder / 'other.mov', 4, [AC3, MP3], seed=1)
        cls.holey = with_hole(make_clip(cls.folder / 'raw.mov', 4, [AC3, MP3], seed=2), cls.folder / 'holey.mkv', 0)

    def check(self, sources, extension, **extra):
        """The check's answer (None when refused), the refusal line's JSON (None when not refused) and the printed text."""
        job = {'sources': [str(path) for path in sources], 'destination': str(self.folder / f'out{extension}'), **extra}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'FAILURE {stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_check(job)
            except SystemExit:
                pass
        text = printed.getvalue()
        answer = next((json.loads(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK=')), None)
        refusal = next((json.loads(line.split('=', 1)[1]) for line in text.splitlines() if line.startswith('MEEDYA_JOIN_REFUSED=')), None)
        return answer, refusal, text

    def test_a_hole_is_refused_in_the_check_for_mp4_and_mov_with_use_mkv(self):
        for extension in ('.mp4', '.mov'):
            answer, refusal, text = self.check([self.good, self.holey], extension)
            self.assertIsNone(answer, text[-800:])
            self.assertIsNotNone(refusal, text[-800:])
            self.assertTrue(refusal['useMKV'])
            self.assertIn('holey.mkv: track 2', refusal['reason'])
            self.assertIn('has a hole', refusal['reason'])

    def test_the_same_clips_are_accepted_for_mkv(self):
        answer, refusal, text = self.check([self.good, self.holey], '.mkv')
        self.assertIsNone(refusal, text[-800:])
        self.assertIsNotNone(answer)

    def test_a_clean_pair_is_accepted_for_mov(self):
        answer, refusal, text = self.check([self.good, self.other], '.mov')
        self.assertIsNone(refusal, text[-800:])

    def test_a_hole_in_a_track_the_pairing_leaves_out_does_not_refuse(self):
        """The pairing carries only track 2 (MP3) of each clip, so the hole in track 1 (Dolby Digital) does not matter."""
        layout = [{'type': 'audio', 'template': [0, 2], 'cells': [2, 2]}]
        answer, refusal, text = self.check([self.good, self.holey], '.mov', layout=layout)
        self.assertIsNone(refusal, text[-800:])

    def test_a_hole_in_a_track_the_pairing_uses_refuses(self):
        layout = [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]
        answer, refusal, text = self.check([self.good, self.holey], '.mov', layout=layout)
        self.assertTrue(refusal and refusal['useMKV'], text[-800:])

    def test_one_read_finds_every_track_and_equals_the_per_track_finder(self):
        movie = worker.join_probe(self.holey)
        holes = worker.packet_sound_holes(self.holey, [1, 2])
        self.assertEqual(holes[1], worker.packet_sound_hole(self.holey, movie['streams'][1]))
        self.assertIsNotNone(holes[1])
        self.assertIsNone(holes[2])

    def test_carried_results_are_used_while_the_file_is_unchanged_and_dropped_when_it_changes(self):
        sources = [self.good, self.other]
        movies = [worker.join_probe(path) for path in sources]
        first = worker.check_join_sound_holes(sources, movies, [None, None])
        reads = []
        real = worker.packet_sound_holes
        with patch.object(worker, 'packet_sound_holes', lambda *a: reads.append(a) or real(*a)):
            worker.check_join_sound_holes(sources, movies, [None, None], first)
            self.assertEqual(reads, [])
            changed = [dict(first[0], size=first[0]['size'] + 1), first[1]]
            worker.check_join_sound_holes(sources, movies, [None, None], changed)
            self.assertEqual(len(reads), 1)

    def test_the_pcm_check_is_unchanged(self):
        """A clean PCM clip passes the same way as before (the PCM path is not read by the one-read finder)."""
        pcm = make_clip(self.folder / 'pcm.mov', 4, [('pcm', 'stereo')])
        movie = worker.join_probe(pcm)
        worker.check_join_sound_holes([pcm], [movie], [None])


if __name__ == '__main__':
    unittest.main()
