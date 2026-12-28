# Tests for D-578: the join check and the join job measure each clip by the length of the section the person chose, so clips of nearly equal length cannot pass the check and then fail.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A 4 s Dolby Digital clip with a dialogue level and a 6 s PCM clip trimmed to nearly 4 s: what the check offers, the job makes."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track


def make_short(path, seconds, codec):
    """A `seconds` long clip (a keyframe every second) with one stereo sound track: Dolby Digital at dialogue level -24, or PCM."""
    sound = ['-c:a', 'ac3', '-b:a', '192k', '-dialnorm', '-24'] if codec == 'ac3' else ['-c:a', 'pcm_s16le']
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=440:r=48000:d={seconds}', '-map', '0:v', '-map', '1:a', '-ac', '2', '-c:v', 'libx264', '-g', '25',
                    '-pix_fmt', 'yuv420p', '-flags', '+cgop', *sound, '-metadata:s:a:0', 'language=eng', str(path)], check=True, capture_output=True)
    return path


def printed_lines(action, job, folder):
    """The lines `action(job)` prints, with the run log and failure report quietened."""
    with patch.object(worker, 'start_run_log', return_value=(folder / 'x.log', None)), patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure', lambda stage, error: print(f'FAILURE {stage}: {error}')), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            action(job)
        except SystemExit:
            pass
    return printed.getvalue().splitlines()


def pick(lines, mark):
    """The JSON after `mark=` on the first line that has it, or None."""
    return next((json.loads(line.split('=', 1)[1]) for line in lines if line.startswith(mark)), None)


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class NearlyEqualLengthTests(unittest.TestCase):
    """The clip the person chose to match is offered by the check exactly when the job will accept it."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.dolby = make_short(cls.folder / 'dolby.mkv', 4, 'ac3')
        cls.pcm = make_short(cls.folder / 'pcm.mkv', 6, 'pcm')

    def check_then_join(self, trim, extension, per_track=False):
        """(offered by the check, what the job made or its refusal reason) for matching the first clip (reference 0) with the PCM clip trimmed to `trim`."""
        job = {'sources': [str(self.dolby), str(self.pcm)], 'destination': str(self.folder / f'out{extension}'), 'trims': [{}, trim]}
        Path(job['destination']).unlink(missing_ok=True)
        answer = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        self.assertIsNotNone(answer)
        option = next((o for o in answer['options'] if o['reference'] == 0), None)
        if option is None:
            return False, None
        # The whole-join answer, or the same answer given for audio track 2 alone (the track that differs).
        job['convertAudioTracks' if per_track else 'convertAudioTo'] = {'2': 0} if per_track else 0
        job['acceptedLosses'] = sorted({item['id'] for item in answer['losses']} | {item['id'] for item in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        refusal = pick(lines, 'MEEDYA_JOIN_REFUSED=')
        return True, (Path(job['destination']).exists(), (refusal or {}).get('reason'), lines)

    def test_the_check_and_the_job_agree_for_clips_of_nearly_equal_length(self):
        for trim, extension in (({'start': '1.5', 'end': '5.3'}, '.mkv'), ({'start': '1.9', 'end': '5.8'}, '.mkv'),
                                ({'start': '1.9', 'end': '5.8'}, '.mov'), ({'start': '1.02', 'end': '5.0'}, '.mov')):
            with self.subTest(trim=trim, extension=extension):
                offered, result = self.check_then_join(trim, extension)
                self.assertTrue(offered, 'the check should offer the Dolby clip as the one to match')
                made, reason, lines = result
                self.assertTrue(made, f'{reason}\n' + '\n'.join(lines[-6:]))

    def test_the_same_holds_when_the_answer_is_given_for_one_track(self):
        offered, result = self.check_then_join({'start': '1.5', 'end': '5.3'}, '.mkv', per_track=True)
        self.assertTrue(offered)
        made, reason, lines = result
        self.assertTrue(made, f'{reason}\n' + '\n'.join(lines[-6:]))

    def test_the_job_measures_the_chosen_sections_not_the_cut_copies(self):
        """The lengths the plan carries are the ones the check works out from the originals and the trims."""
        movies = [worker.join_probe(self.dolby), worker.join_probe(self.pcm)]
        sections = worker.join_section_durations(movies, [(None, None), (Fraction(3, 2), Fraction(53, 10))])
        self.assertEqual([round(float(x), 1) for x in sections], [4.0, 3.8])
        self.assertTrue(worker.join_matched_is_longest(sections, 0))
        self.assertEqual(worker.join_shorter_clips(sections, 0), {1})


if __name__ == '__main__':
    unittest.main()
