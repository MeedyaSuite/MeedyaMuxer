# Surround marks in a join (issue #793, D-630, D-631): real joins of made-up clips, every frame's mark read back.
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import audio_reencode as reencode
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg')


class PureRules(unittest.TestCase):
    def test_the_mark_needs_the_whole_track(self):
        stereo, five = {'channels': 2, 'channel_layout': 'stereo'}, {'channels': 6, 'channel_layout': '5.1(side)'}
        for stated in (1, 2):
            self.assertNotIn('dsur_mode', worker.join_true_marks({'dsur_mode': stated}, five, stereo, 'mix', False))
        self.assertEqual(worker.join_true_marks({'dsur_mode': 2}, five, stereo, 'mix', True)['dsur_mode'], 2)
        seven = {'channels': 8, 'channel_layout': '7.1'}
        self.assertNotIn('dsurex_mode', worker.join_true_marks({'dsurex_mode': 2}, seven, five, 'mix', False))
        self.assertEqual(worker.join_true_marks({'dsurex_mode': 2}, seven, five, 'mix', True)['dsurex_mode'], 2)
        self.assertEqual(worker.join_true_marks({'dsurex_mode': 3}, seven, five, 'mix', False)['dsurex_mode'], 3)

    def test_surround_ex_not_stated_and_unfolded_conversions_need_the_whole_track(self):
        five = {'channels': 6, 'channel_layout': '5.1(side)'}
        seven = {'channels': 8, 'channel_layout': '7.1'}
        self.assertNotIn('dsurex_mode', worker.join_true_marks({'dsurex_mode': 1}, seven, five, 'mix', False))
        self.assertNotIn('dsurex_mode', worker.join_true_marks({'dsurex_mode': 2}, five, five, 'mix', False))
        self.assertEqual(worker.join_true_marks({'dsurex_mode': 2}, five, five, 'mix', True)['dsurex_mode'], 2)

    def test_a_join_queued_before_the_choice_keeps_the_plain_mix(self):
        with patch.dict(os.environ, {'MEEDYA_DOWNMIX_BEFORE_CHOICE': '1'}):
            self.assertEqual(worker.join_speaker_mode({'speakers': 'mix'}), 'mix-plain')
            self.assertEqual(worker.join_speaker_mode({'speakers': 'keep'}), 'keep')
        with patch.dict(os.environ, {'MEEDYA_DOWNMIX_BEFORE_CHOICE': ''}):
            self.assertEqual(worker.join_speaker_mode({'speakers': 'mix'}), 'mix')

    def test_an_unknown_downmix_word_is_reported_as_a_job_failure(self):
        failures = []
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(worker, 'start_run_log', return_value=(Path(folder) / 'run.log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: failures.append(str(error))), \
                patch('sys.stdout', new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                worker.run_native_job({'downmix_style': 'sideways', 'source': folder + '/a.mkv', 'destination': folder + '/b.mkv'})
        self.assertIn('downmix choice', ' '.join(failures))

    def test_the_picture_shape_copy_name_ignores_capitals(self):
        self.assertIn("path.name.casefold() != 'declared.mkv'", Path(worker.__file__).read_text())

    def test_an_unknown_speaker_word_is_refused(self):
        self.assertEqual(worker.join_speaker_mode({}), 'keep')
        with self.assertRaises(ValueError):
            worker.join_speaker_mode({'speakers': 'sideways'})


@unittest.skipUnless(FFMPEG, 'needs ffmpeg')
class RealJoins(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def clip(self, name, layout, seconds, codec='ac3', extra=()):
        path = self.folder / name
        rate = () if codec == 'flac' else ('-b:a', '448k')
        subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', f'testsrc=size=128x72:rate=25:d={seconds}',
                        '-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.1:d={seconds},aformat=channel_layouts={layout}',
                        '-c:v', 'libx264', '-bf', '0', '-pix_fmt', 'yuv420p', '-c:a', codec, *rate, *extra, str(path)],
                       check=True)
        return path

    def join(self, clips, speakers='mix', setting='dsur_mode'):
        """Join into MKV, matching the first clip and agreeing to what is listed. Returns the mark of every frame as runs."""
        movies = [worker.join_probe(path) for path in clips]
        durations = [Fraction(movie['format']['duration']) for movie in movies]
        result = worker.check_join_clips(clips, movies, durations, speakers, '.mkv')
        option = next((o for o in result['options'] if o['reference'] == 0), None)
        self.assertIsNotNone(option, result['differences'])
        output = self.folder / 'joined.mkv'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{} for _ in clips],
               'convertAudioTo': 0, 'speakers': speakers, 'acceptedLosses': [item['id'] for item in option['losses']]}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                raise AssertionError(printed.getvalue()[-3000:]) from None
        frames = reencode.packets(FFMPEG, shutil.which('ffprobe'), output, 1, 'ac3', count=100000)
        runs = []
        for frame in frames:
            mark = reencode.read_frame(frame, 'ac3').get(setting)
            if not runs or runs[-1] != mark:
                runs.append(mark)
        return runs, printed.getvalue()

    def film(self, *mark):
        return self.clip('film.mkv', 'stereo', 4, extra=mark)

    def surround(self):
        return self.clip('surround.mkv', '5.1(side)', 2)

    def test_marked_film_and_folded_clip_are_marked_throughout(self):
        runs, printed = self.join([self.film('-dsur_mode', 'on'), self.surround()])
        self.assertEqual(runs, [2])
        self.assertIn('Marked as Dolby Surround', printed)

    def test_plain_fold_is_not_marked(self):
        runs, _ = self.join([self.film('-dsur_mode', 'on'), self.surround()], 'mix-plain')
        self.assertEqual(runs, [2, 0])

    def test_an_unmarked_part_leaves_the_folded_clip_unmarked(self):
        clips = [self.film('-dsur_mode', 'on'), self.clip('plain.mkv', 'stereo', 2), self.surround()]
        runs, printed = self.join(clips)
        self.assertEqual(runs, [2, 0])
        self.assertIn('Not marked as Dolby Surround', printed)

    def test_a_film_saying_not_surround_is_not_copied_onto_folded_sound(self):
        runs, _ = self.join([self.film('-dsur_mode', 'off'), self.surround()])
        self.assertEqual(runs, [1, 0])

    def test_unmarked_film_gets_no_mark(self):
        runs, printed = self.join([self.film(), self.surround()])
        self.assertNotIn(2, runs)
        self.assertIn('Not marked as Dolby Surround', printed)

    def test_seven_one_into_a_surround_ex_film(self):
        film = self.clip('film.mkv', '5.1(side)', 4, extra=('-dsurex_mode', 'on'))
        seven = self.clip('seven.mkv', '7.1', 2, codec='flac')
        runs, printed = self.join([film, seven], setting='dsurex_mode')
        self.assertEqual(runs, [2])
        self.assertIn('Marked as Surround EX', printed)

    def test_seven_one_into_a_film_saying_not_surround_ex(self):
        film = self.clip('film.mkv', '5.1(side)', 4, extra=('-dsurex_mode', 'off'))
        seven = self.clip('seven.mkv', '7.1', 2, codec='flac')
        runs, _ = self.join([film, seven], setting='dsurex_mode')
        self.assertEqual(runs, [1, None])  # the folded clip states nothing

    def test_a_clips_own_surround_ex_mark_is_never_dropped_in_silence(self):
        clips = [self.clip('film.mkv', '5.1(side)', 4, extra=('-dsurex_mode', 'on')),
                 self.clip('plus.mkv', '5.1(side)', 2, codec='eac3', extra=('-dsurex_mode', 'on')),
                 self.clip('unmarked.mkv', '5.1(side)', 2)]
        movies = [worker.join_probe(path) for path in clips]
        durations = [Fraction(movie['format']['duration']) for movie in movies]
        result = worker.check_join_clips(clips, movies, durations, 'keep', '.mkv')
        self.assertIsNone(next((o for o in result['options'] if o['reference'] == 0), None))
        self.assertIn('Surround EX', ' '.join(result['differences']))


if __name__ == '__main__':
    unittest.main()
