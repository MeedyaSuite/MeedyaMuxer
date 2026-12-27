# Tests for D-580: a join of DTS 5.1 and Dolby Digital 5.1 clips with PCM chosen is made, although a Matroska working copy cannot state the PCM's speaker layout.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing. Run with MEEDYA_FFMPEG_DIR set to the
# app's own FFmpeg folder (it must hold programs called ffmpeg and ffprobe) to test with that one; without it the installed FFmpeg is used.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""PCM and FLAC answers for two 5.1 clips in different Dolby/DTS formats: the check offers them and the job makes them."""
import subprocess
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


def make_layout_clip(path, layout, channels, codec):
    """A 4-second clip with one sound track of `channels` channels in speaker layout `layout`, in `codec` (an ffmpeg encoder name)."""
    tones = '|'.join(f'0.2*sin(2*PI*{300 + 200 * n}*t)' for n in range(channels))
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=4', '-f', 'lavfi', '-i',
                    f'aevalsrc=exprs={tones}:s=48000:d=4:c={layout}', '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-g', '25',
                    '-pix_fmt', 'yuv420p', '-flags', '+cgop', '-c:a', codec, '-b:a', '640k', str(path)], check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PcmUnusualLayoutTests(unittest.TestCase):
    """PCM is refused for layouts a player would guess wrongly from the channel count (D-582); FLAC still keeps them."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def check(self, layout, channels):
        """The whole-join check for an AC-3 clip and an E-AC-3 clip of `layout`."""
        name = layout.replace('(', '_').replace(')', '')
        clips = [make_layout_clip(self.folder / f'{name}-{codec}.mkv', layout, channels, codec) for codec in ('ac3', 'eac3')]
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / f'{name}.mkv'), 'trims': [{}, {}]}
        return job, pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')

    def test_three_zero_and_quad_side_refuse_pcm_and_still_offer_flac(self):
        for layout, channels in (('3.0', 3), ('quad(side)', 4)):
            with self.subTest(layout=layout):
                job, checked = self.check(layout, channels)
                offered = [o['reference'] for o in checked['options']]
                self.assertNotIn(worker.LOSSLESS_AUDIO, offered)
                self.assertIn(worker.LOSSLESS_FLAC, offered)
                self.assertTrue(any('Uncompressed PCM cannot keep the' in line for line in checked['differences'] + checked.get('why', [])))
                self.assertFalse(any(o['recommended'] and o['reference'] == worker.LOSSLESS_AUDIO for o in checked['options']))

    def test_flac_for_three_zero_is_made(self):
        job, checked = self.check('3.0', 3)
        option = next(o for o in checked['options'] if o['reference'] == worker.LOSSLESS_FLAC)
        job['convertAudioTo'] = worker.LOSSLESS_FLAC
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(Path(job['destination']).exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))

    def test_which_layouts_a_player_guesses_right(self):
        """5.0, 5.1 and ordinary 7.1 are allowed unstated; 3.0, quad(side), 3.1 and 7.1(wide) are not; a count mismatch is not."""
        right = worker.join_target_layout_is_guessed_right
        for layout, channels in (('5.0', 5), ('5.0(side)', 5), ('5.1', 6), ('5.1(side)', 6), ('7.1', 8), ('mono', 1), ('stereo', 2)):
            self.assertTrue(right({'channel_layout': layout, 'channels': channels}), layout)
        for layout, channels in (('3.0', 3), ('quad(side)', 4), ('3.1', 4), ('3.0(back)', 3), ('7.1(wide)', 8), ('2.1', 3), ('5.1', 8)):
            self.assertFalse(right({'channel_layout': layout, 'channels': channels}), layout)


if __name__ == '__main__':
    unittest.main()
