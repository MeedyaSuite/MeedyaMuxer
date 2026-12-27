# Tests for D-580: a join of DTS 5.1 and Dolby Digital 5.1 clips with PCM chosen is made, although a Matroska working copy cannot state the PCM's speaker layout.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing. Run with MEEDYA_FFMPEG_DIR set to the
# app's own FFmpeg folder (it must hold programs called ffmpeg and ffprobe) to test with that one; without it the installed FFmpeg is used.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""PCM and FLAC answers for two 5.1 clips in different Dolby/DTS formats: the check offers them and the job makes them."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import test_join_per_track as per_track
from test_join_drift_forecast import make_clip
from test_join_nearly_equal_lengths import pick, printed_lines


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PcmSpeakerLayoutTests(unittest.TestCase):
    """The converted track's speaker layout is judged by its channel count when the working copy cannot state the layout."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.dts = make_clip(cls.folder / 'dts.mkv', 4, [('dts', '5.1'), ('mp3', 'stereo')], seed=5)
        cls.dolby = make_clip(cls.folder / 'ac3.mkv', 4, [('ac3', '5.1'), ('mp3', 'stereo')], seed=2)

    def made(self, answer, name):
        """The reason the job gave (None when none) and whether the file was made, for the whole-join `answer`."""
        out = self.folder / f'{name}.mkv'
        job = {'sources': [str(self.dts), str(self.dolby)], 'destination': str(out), 'trims': [{}, {}]}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next(o for o in checked['options'] if o['reference'] == answer)
        job['convertAudioTo'] = answer
        job['acceptedLosses'] = sorted({item['id'] for item in checked['losses']} | {item['id'] for item in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        return (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out.exists()

    def test_pcm_is_made(self):
        reason, exists = self.made(worker.LOSSLESS_AUDIO, 'pcm')
        self.assertTrue(exists, reason)

    def test_flac_is_made(self):
        reason, exists = self.made(worker.LOSSLESS_FLAC, 'flac')
        self.assertTrue(exists, reason)

    def test_the_joined_pcm_keeps_all_six_channels(self):
        self.made(worker.LOSSLESS_AUDIO, 'six')
        movie = worker.join_probe(self.folder / 'six.mkv')
        track = next(t for t in movie['streams'] if t['codec_type'] == 'audio')
        self.assertEqual((str(track['codec_name']).startswith('pcm_'), track['channels']), (True, 6))


if __name__ == '__main__':
    unittest.main()
