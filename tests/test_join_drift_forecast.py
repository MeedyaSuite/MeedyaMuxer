# Regression tests for the sound drift forecast of an MP4 or MOV join (D-496, D-497): the forecast made at the check must agree with the layout
# made from the staged files, per-track answers must carry the drift of the combination, and PCM that runs past its pictures must be written.
# Real (small, synthetic) clips made with FFmpeg; skipped where FFmpeg with the needed encoders or mkvmerge is missing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The forecast reads the packets the staging keeps; per-track answers carry combined drift; PCM past its pictures is verified in samples."""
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
import mp4_edits
import remux_helper as worker
import test_join_per_track as per_track

# How each sound format is made for a test clip.
FORMATS = {
    'ac3': ['-c:a', 'ac3', '-b:a', '448k'],
    'dts': ['-c:a', 'dca', '-strict', '-2', '-b:a', '768k'],
    'mp3': ['-c:a', 'libmp3lame', '-b:a', '192k'],
    'pcm': ['-c:a', 'pcm_s16le'],
}


def make_clip(path, seconds, tracks, lengths=None, seed=0):
    """A clip of `seconds` of 25 fps picture (a keyframe every second) with one click-track sound per (format, 5.1 or stereo) in `tracks`.

    lengths: sound length in seconds for the track numbers it names (default: as long as the picture)."""
    inputs, maps, codecs = ['-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}'], ['-map', '0:v'], []
    for number, (kind, layout) in enumerate(tracks):
        pitch = 2000 + 700 * number + 100 * seed
        wave = f'if(gte(t,0.2)*lt(mod(t-0.2,0.4),0.004),0.7*sin(2*PI*{pitch}*t),0)'.replace(',', '\\,')
        five = layout == '5.1'
        length = (lengths or {}).get(number, seconds)
        inputs += ['-f', 'lavfi', '-i', f"aevalsrc={'|'.join([wave] * (6 if five else 2))}:s=48000:c={'5.1(side)' if five else 'stereo'}:d={length}"]
        maps += ['-map', f'{number + 1}:a']
        options = FORMATS[kind]
        for index in range(0, len(options), 2):
            codecs += [f'{options[index]}:{number}' if options[index].endswith(':a') else options[index], options[index + 1]]
        codecs += [f'-metadata:s:a:{number}', f'language={["eng", "fra", "deu"][number]}']
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', *inputs, *maps, '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p',
                    '-flags', '+cgop', *codecs, str(path)], check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class ForecastTests(unittest.TestCase):
    """Real clips, joined into MP4: the forecast of the check against the layout of the staged files and the finished file."""

    A, D, M, P = ('ac3', '5.1'), ('dts', '5.1'), ('mp3', 'stereo'), ('pcm', 'stereo')

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clips(self, name, specs):
        """Clips from (seconds, tracks, sound lengths) specs."""
        return [make_clip(self.folder / f'{name}-{n}.mov', seconds, tracks, lengths, n) for n, (seconds, tracks, lengths) in enumerate(specs)]

    def job(self, name, clips, limit, mode, trims=None, extra=None):
        """A join job into MP4 with the drift limit and what to do above it."""
        output = self.folder / f'{name}-out.mp4'
        output.unlink(missing_ok=True)
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': trims or [{} for _ in clips],
               'mp4SoundDriftLimitMs': limit, 'mp4OverLimit': mode, **(extra or {})}
        return job, output

    def printed_by(self, action, job):
        """Run the check or the join; returns the printed text. The check's JSON line is parsed into 'check' by `checked`."""
        output = Path(job['destination'])
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'FAILURE {stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                action(job)
            except SystemExit:
                pass
        return printed.getvalue()

    def checked(self, job):
        """The check's answer as a dict (None when it failed), and its printed text."""
        text = self.printed_by(worker.run_join_check, job)
        line = next((each for each in text.splitlines() if each.startswith('MEEDYA_JOIN_CHECK=')), None)
        return (json.loads(line.split('=', 1)[1]) if line else None), text

    def joined(self, job):
        """Run the join with a spy on the layout the staged files give; returns (printed text, the staged sections' sound facts)."""
        real, staged = worker.join_layout_sections, []

        def spy(*args, **kwargs):
            """Keep what the layout works from."""
            sections = real(*args, **kwargs)
            staged.append([[(sound['codec'], sound['packets'], float(sound['lead'])) for sound in section['sound']] for section in sections])
            return sections

        with patch.object(worker, 'join_layout_sections', spy):
            text = self.printed_by(worker.run_join_job, job)
        return text, staged[-1] if staged else None

    def forecast_facts(self, job):
        """What the check's forecast says each clip's sound holds: [[(codec, packets, lead seconds)]] for each clip."""
        sources = [Path(each) for each in job['sources']]
        movies = [worker.join_probe(path) for path in sources]
        trims = worker.join_job_trims(job, len(sources))
        return [[(sound['codec'], sound['packets'], float(sound['lead']))
                 for sound in worker.predict_clip_section(path, movie, trim, [])['sound']]
                for path, movie, trim in zip(sources, movies, trims)]

    def assert_same_facts(self, forecast, staged):
        """The forecast and the staged sections agree on packets exactly and on where each track starts to within a millisecond."""
        self.assertEqual(len(forecast), len(staged))
        for number, (wanted, found) in enumerate(zip(forecast, staged), 1):
            for (codec, packets, lead), (codec2, packets2, lead2) in zip(wanted, found):
                self.assertEqual((codec, packets), (codec2, packets2), f'clip {number}')
                self.assertAlmostEqual(lead, lead2, delta=0.0011, msg=f'clip {number} {codec}')

    def test_the_forecast_reads_the_packets_the_staging_keeps_in_four_clips_with_a_trim(self):
        """Four clips (2, 3, 2.6, 2.2 s; Dolby Digital 5.1 and MP3; clip 2 from 1 s) at limit 10 with Refuse: the file is made (8 ms)."""
        clips = self.clips('four', [(2, [self.A, self.M], None), (3, [self.A, self.M], None), (2.6, [self.A, self.M], None),
                                    (2.2, [self.A, self.M], None)])
        job, output = self.job('four', clips, 10, 'refuse', trims=[{}, {'start': '1'}, {}, {}])
        forecast = self.forecast_facts(job)
        text, staged = self.joined(job)
        self.assertTrue(output.exists(), text[-1500:])
        self.assert_same_facts(forecast, staged)
        self.assertNotIn('16 ms', text)
        self.assertIn('predicted up to 8 ms, measured up to 8 ms', text)

    def test_the_forecast_counts_the_mp3_priming_packet_before_the_first_picture(self):
        """An untrimmed MP3 starts 23 ms before its first picture: the forecast has it too (it was +1 ms before)."""
        clips = self.clips('mp3', [(2, [self.A, self.M], None), (2, [self.A, self.M], None)])
        job, _ = self.job('mp3', clips, 20, 'refuse')
        lead = self.forecast_facts(job)[0][1][2]
        self.assertAlmostEqual(lead, -0.023, delta=0.001)

    def test_a_made_dts_and_a_made_dolby_track_are_forecast_as_the_staged_files_hold_them(self):
        """Two converted tracks (Dolby Digital to DTS and DTS to Dolby Digital): the forecast is about 11 ms, not 16, and equals the layout."""
        clips = self.clips('two', [(2.5, [self.A, self.D], None), (3, [self.D, self.A], None)])
        job, output = self.job('two', clips, 5, 'ask')
        checked, _ = self.checked(job)
        self.assertIsNotNone(checked)
        # Every track's answer carries the drift of the whole combination, so the app can ask (Ask each time).
        menus = checked['tracks']
        self.assertEqual(len(menus), 2)
        recommended = {menu['output']: next(each for each in menu['options'] if each['recommended']) for menu in menus}
        self.assertTrue(any(each['drift'] for each in recommended.values()), 'no per-track answer carried a drift figure')
        # Answer the way the app does: the recommended answer of each track, and agree to the drifts those answers show.
        job['convertAudioTracks'] = {str(key): value['reference'] for key, value in recommended.items()}
        job['agreedDrift'] = sorted({item['id'] for value in recommended.values() for item in value['drift']})
        job['acceptedLosses'] = sorted({item['id'] for value in recommended.values() for item in value['losses']})
        text, staged = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])
        ms = [int(item.split(': ')[-1].split(' ms')[0]) for item in job['agreedDrift']]
        self.assertTrue(ms and max(ms) in (11, 12), ms)
        self.assertNotIn('not agreed', text)

    def test_a_kept_track_beside_a_made_dts_offers_the_drift_at_the_check(self):
        """Dolby Digital 5.1 beside DTS 5.1 with MP3 kept, English made DTS, limit 5, Ask: the answer carries its drift figure."""
        clips = self.clips('conv', [(3, [self.A, self.M], None), (3, [self.D, self.M], None)])
        job, _ = self.job('conv', clips, 5, 'ask')
        checked, _ = self.checked(job)
        self.assertIsNotNone(checked)
        drifts = [item for option in checked['options'] for item in option['drift']]
        self.assertTrue(drifts, 'the check offered no drift figure')

    def test_pcm_that_runs_past_its_pictures_is_written_and_checked(self):
        """A PCM track 3.06 s long beside 3 s of pictures loses 60 ms of samples: the file is written and verified in samples."""
        clips = self.clips('pcmlong', [(3, [self.A, self.P], {1: 3.06}), (3, [self.A, self.P], None)])
        job, output = self.job('pcmlong', clips, 20, 'refuse')
        text, staged = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])
        self.assertNotIn('changed a packet', text)
        self.assert_same_facts(self.forecast_facts(job), staged)

    def test_dolby_sound_that_stops_early_beside_pcm_is_forecast_as_the_layout_finds_it(self):
        """Dolby Digital stopping at 2.92 s of 3 s beside PCM: forecast and layout agree (-17 ms) and the file is made."""
        clips = self.clips('early', [(3, [self.A, self.P], {0: 2.92}), (3, [self.A, self.P], None)])
        job, output = self.job('early', clips, 20, 'refuse')
        forecast = self.forecast_facts(job)
        text, staged = self.joined(job)
        self.assertTrue(output.exists(), text[-1800:])
        self.assert_same_facts(forecast, staged)

    def test_the_refusal_at_the_check_does_not_say_would_twice(self):
        """Over the early cap: 'Joining into MP4 or MOV would put ... would be' is one 'would' now, and there is no double space."""
        clips = self.clips('cap', [(3, [self.A, self.P], {0: 2.85}), (3, [self.A, self.P], None)])
        job, _ = self.job('cap', clips, 20, 'refuse')
        _, text = self.checked(job)
        self.assertIn('would be 81 ms early', text)
        self.assertNotIn('would put the', text)
        self.assertNotIn('  sound', text)


class PcmBytesTests(unittest.TestCase):
    """_same_pcm compares a PCM stream's bytes once the left-out samples are taken from the original."""

    def test_the_bytes_compare_with_the_samples_taken_out(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        original, written = Path(folder.name) / 'a.bin', Path(folder.name) / 'b.bin'
        data = bytes(range(200))
        original.write_bytes(data)
        # Two bytes a sample; samples 10 up to 30 are left out (bytes 20 up to 60).
        written.write_bytes(data[:20] + data[60:])
        packets = [{'stream_index': 1, 'pos': 0, 'size': 120}, {'stream_index': 1, 'pos': 120, 'size': 80}]
        after = [{'stream_index': 1, 'pos': 0, 'size': 160}]
        self.assertTrue(mp4_edits._same_pcm(original, written, packets, after, 1, 2, [(10, 30)]))
        self.assertFalse(mp4_edits._same_pcm(original, written, packets, after, 1, 2, [(10, 29)]))


if __name__ == '__main__':
    unittest.main()
