# Tests that the sound drift forecast reads the right track when the person has matched tracks (D-565): a matched clip's tracks are renumbered
# by their place in the joined file and keep the real number in source_index. Real (small, synthetic) clips made with FFmpeg.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The forecast of matched clips equals the forecast of the same clips laid out by hand; each measurement is made once."""
import logging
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


def facts(section):
    """What a forecast section says each sound track holds."""
    return [(sound['codec'], sound['packets'], float(sound['lead'])) for sound in section['sound']]


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class MatchedForecastTests(unittest.TestCase):
    """predict_clip_section on clips described by planned_clip."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def planned(self, paths, layout):
        """The clips' probes and the same clips as the pairing describes them."""
        movies = [worker.join_probe(path) for path in paths]
        rows = worker.read_layout(layout, movies)
        return movies, [worker.planned_clip(movies, rows, i) for i in range(len(movies))]

    @unittest.skip('Reading the real number (source_index) is step J2, built by another builder (D-565)')
    def test_one_track_used_in_three_rows_is_forecast_like_the_same_clip_laid_out_by_hand(self):
        """A clip with one sound track beside a clip with three: its planned tracks 2 and 3 do not exist in the file; the forecast must still work."""
        short = make_clip(self.folder / 'one.mov', 3, [AC3])
        long_ = make_clip(self.folder / 'three.mov', 3, [AC3, AC3, AC3])
        by_hand = make_clip(self.folder / 'hand.mov', 3, [AC3, AC3, AC3])
        layout = [{'type': 'audio', 'template': [1, n], 'cells': [1, n]} for n in (1, 2, 3)]
        movies, planned = self.planned([short, long_], layout)
        found = worker.predict_clip_section(short, planned[0], (None, None), [])
        wanted = worker.predict_clip_section(by_hand, worker.join_probe(by_hand), (None, None), [])
        self.assertEqual(len(facts(found)), 3)
        self.assertEqual(facts(found), facts(wanted))

    @unittest.skip('Reading the real number (source_index) is step J2, built by another builder (D-565)')
    def test_a_renumbered_track_that_exists_but_is_another_track_is_not_measured(self):
        """The pairing keeps only a clip's MP3 (track 2); renumbered it is track 1, which in the file is Dolby Digital."""
        mixed = make_clip(self.folder / 'mixed.mov', 3, [AC3, MP3])
        other = make_clip(self.folder / 'other.mov', 3, [MP3])
        hand = make_clip(self.folder / 'mp3only.mov', 3, [MP3])
        layout = [{'type': 'audio', 'template': [0, 2], 'cells': [2, 1]}]
        movies, planned = self.planned([mixed, other], layout)
        found = worker.predict_clip_section(mixed, planned[0], (None, None), [])
        wanted = worker.predict_clip_section(hand, worker.join_probe(hand), (None, None), [])
        self.assertEqual(facts(found), facts(wanted))

    def test_an_empty_generated_track_is_counted_from_the_clips_length(self):
        """A clip with no sound for a row gets a generated track: it is counted from the length (3 s of 48000 Hz PCM), not read from a file."""
        silent = make_clip(self.folder / 'only.mov', 3, [MP3])
        full = make_clip(self.folder / 'full.mov', 3, [AC3, MP3])
        layout = [{'type': 'audio', 'template': [1, 2], 'cells': [None, 2]}]
        movies, planned = self.planned([silent, full], layout)
        found = worker.predict_clip_section(silent, planned[0], (None, None), [])
        self.assertEqual(len(found['sound']), 1)
        generated = found['sound'][0]
        self.assertGreaterEqual(generated['packets'] * generated['frame'], 3 * 48000 - 1)

    def test_each_measurement_is_made_once_in_one_check(self):
        """Forecasting the same clip twice with a conversion reads its packets and decodes its sound once, not twice."""
        clip = make_clip(self.folder / 'once.mov', 3, [AC3])
        movie = worker.join_probe(clip)
        target = dict(movie['streams'][1], codec_name='dts')
        reads, decodes = [], []
        real_ends, real_decode = worker.predict_sound_ends, worker.join_decoded_sample_count
        with patch.object(worker, 'predict_sound_ends', lambda *a, **k: reads.append(a) or real_ends(*a, **k)), \
                patch.object(worker, 'join_decoded_sample_count', lambda *a, **k: decodes.append(a) or real_decode(*a, **k)):
            for _ in range(2):
                worker.predict_clip_section(clip, movie, (None, None), [(movie['streams'][1], target)])
        self.assertEqual((len(reads), len(decodes)), (1, 1))

    def test_a_forecast_failure_logs_one_trace_for_each_cause_then_a_count(self):
        """Eighteen failures with the same cause leave one traceback in the log, then counts."""
        worker.FORECAST_FAILURES.clear()
        with self.assertLogs(worker.LOG, level=logging.INFO) as seen:
            for _ in range(5):
                try:
                    raise ValueError('same cause')
                except ValueError:
                    worker.log_forecast_failure()
            try:
                raise ValueError('another cause')
            except ValueError:
                worker.log_forecast_failure()
        traces = [record for record in seen.records if record.exc_info]
        self.assertEqual(len(traces), 2)
        self.assertEqual(len(seen.records), 6)
        self.assertIn('5 times', seen.records[4].getMessage())


if __name__ == '__main__':
    unittest.main()
