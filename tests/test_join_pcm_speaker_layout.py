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
                    '-pix_fmt', 'yuv420p', '-flags', '+cgop', '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709',
                    '-color_trc', 'bt709', '-c:a', codec, '-b:a', '640k', str(path)], check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PcmUnusualLayoutTests(unittest.TestCase):
    """PCM into a Matroska file is refused for layouts a player would guess wrongly (D-582); into MP4 and MOV it is made (D-583)."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def check(self, layout, channels, extension):
        """The whole-join check for an AC-3 clip and an E-AC-3 clip of `layout`, joined to a file ending `extension`."""
        name = layout.replace('(', '_').replace(')', '')
        clips = [make_layout_clip(self.folder / f'{name}-{codec}.mkv', layout, channels, codec) for codec in ('ac3', 'eac3')]
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / f'{name}{extension}'), 'trims': [{}, {}]}
        return job, pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')

    def test_three_zero_and_quad_side_refuse_pcm_in_mkv_and_still_offer_flac(self):
        for layout, channels in (('3.0', 3), ('quad(side)', 4)):
            with self.subTest(layout=layout):
                job, checked = self.check(layout, channels, '.mkv')
                offered = [o['reference'] for o in checked['options']]
                self.assertNotIn(worker.LOSSLESS_AUDIO, offered)
                self.assertIn(worker.LOSSLESS_FLAC, offered)
                self.assertTrue(any('does not say which speaker each channel is for' in line
                                    for line in checked['differences'] + checked.get('why', [])))
                self.assertFalse(any(o['recommended'] and o['reference'] == worker.LOSSLESS_AUDIO for o in checked['options']))

    def test_flac_for_three_zero_is_made(self):
        job, checked = self.check('3.0', 3, '.mkv')
        option = next(o for o in checked['options'] if o['reference'] == worker.LOSSLESS_FLAC)
        job['convertAudioTo'] = worker.LOSSLESS_FLAC
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(Path(job['destination']).exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))

    def test_which_layouts_a_player_guesses_right(self):
        """In a Matroska file 5.0, 5.1 and ordinary 7.1 are allowed unstated; 3.0, quad(side), 3.1 and 7.1(wide) are not; a count mismatch is not."""
        right = worker.join_target_layout_is_guessed_right
        for layout, channels in (('5.0', 5), ('5.0(side)', 5), ('5.1', 6), ('5.1(side)', 6), ('7.1', 8), ('mono', 1), ('stereo', 2)):
            self.assertTrue(right({'channel_layout': layout, 'channels': channels}), layout)
        for layout, channels in (('3.0', 3), ('quad(side)', 4), ('3.1', 4), ('3.0(back)', 3), ('7.1(wide)', 8), ('2.1', 3), ('5.1', 8)):
            self.assertFalse(right({'channel_layout': layout, 'channels': channels}), layout)
            self.assertFalse(right({'channel_layout': layout, 'channels': channels}, '.mkv'), layout)

    def test_mp4_and_mov_state_every_named_layout_so_nothing_is_guessed(self):
        """An MP4 or MOV file states the layout, so every named layout of the right size is allowed there; a count mismatch is not."""
        right = worker.join_target_layout_is_guessed_right
        for extension in ('.mp4', '.mov'):
            for layout, channels in (('3.0', 3), ('3.0(back)', 3), ('quad(side)', 4), ('3.1', 4), ('7.1(wide)', 8), ('5.0(side)', 5), ('5.1', 6)):
                self.assertTrue(right({'channel_layout': layout, 'channels': channels}, extension), (extension, layout))
            self.assertFalse(right({'channel_layout': '3.0', 'channels': 4}, extension))
            self.assertFalse(right({'channel_layout': None, 'channels': 3}, extension))


# Layout, channel count and the layout ffprobe reports for it (AC-3 and E-AC-3 write 5.0 as 5.0(side)).
MOV_LAYOUTS = (('3.0', 3), ('3.0(back)', 3), ('quad(side)', 4), ('3.1', 4), ('7.1(wide)', 8), ('5.0(side)', 5))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PcmInMovAndMp4Tests(unittest.TestCase):
    """PCM for the unusual layouts is made into MOV and MP4 with the right stated layout and the right channel order (D-583)."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def join(self, layout, channels, extension, lossy=False):
        """Join two clips of `layout` to `extension` with PCM chosen; the (refusal reason, output path).

        The clips are a FLAC and a PCM clip (lossless, so every tone survives; AC-3 would also stop at 5.1 channels), or with `lossy` an AC-3
        and an E-AC-3 clip, which the join converts to PCM itself."""
        name = layout.replace('(', '_').replace(')', '') + ('-lossy' if lossy else '')
        # The two clips.
        clips = ([make_layout_clip(self.folder / f'{name}-ac3.mkv', layout, channels, 'ac3'),
                  make_layout_clip(self.folder / f'{name}-eac3.mkv', layout, channels, 'eac3')] if lossy else
                 [make_layout_clip(self.folder / f'{name}-flac.mkv', layout, channels, 'flac'),
                  make_layout_clip(self.folder / f'{name}-pcm.mov', layout, channels, 'pcm_s24le')])
        out = self.folder / f'{name}-out{extension}'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{}, {}]}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next((o for o in checked['options'] if o['reference'] == worker.LOSSLESS_AUDIO), None)
        if option is None:
            return str(checked.get('why') or checked.get('differences')), out
        job['convertAudioTo'] = worker.LOSSLESS_AUDIO
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        return (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def tone_order(self, path, channels):
        """For each output channel, which source channel's tone it carries (one tone per channel, 300 + 200 * n Hz)."""
        raw = subprocess.run([worker.tool('ffmpeg'), '-v', 'error', '-i', str(path), '-t', '1', '-f', 'f32le', '-c:a', 'pcm_f32le', '-'],
                             capture_output=True, check=True).stdout
        import array
        import math
        samples = array.array('f')
        samples.frombytes(raw[:len(raw) // 4 * 4])
        found = []
        for channel in range(channels):
            part = samples[channel::channels][4800:9600]
            found.append(max(range(channels), key=lambda k: abs(sum(
                v * complex(math.cos(2 * math.pi * (300 + 200 * k) * i / 48000), math.sin(2 * math.pi * (300 + 200 * k) * i / 48000))
                for i, v in enumerate(part)))))
        return found

    def test_each_layout_is_made_with_its_label_and_order(self):
        for extension in ('.mov', '.mp4'):
            for layout, channels in MOV_LAYOUTS:
                with self.subTest(extension=extension, layout=layout):
                    reason, out = self.join(layout, channels, extension)
                    self.assertTrue(out.exists(), reason)
                    track = next(t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio')
                    self.assertTrue(str(track['codec_name']).startswith('pcm_'))
                    self.assertEqual((track['channels'], track.get('channel_layout')), (channels, layout))
                    self.assertEqual(self.tone_order(out, channels), list(range(channels)))

    def test_converted_dolby_clips_are_made_as_pcm_with_their_label(self):
        """AC-3 and E-AC-3 clips (5.0 is really 5.0(side) there, and 5.1(side) must not be called 5.1) are made as PCM in MOV and MP4."""
        for extension in ('.mov', '.mp4'):
            for layout, channels in (('3.0', 3), ('quad(side)', 4), ('3.0(back)', 3), ('5.0(side)', 5), ('5.1(side)', 6)):
                with self.subTest(extension=extension, layout=layout):
                    reason, out = self.join(layout, channels, extension, lossy=True)
                    self.assertTrue(out.exists(), reason)
                    track = next(t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio')
                    self.assertTrue(str(track['codec_name']).startswith('pcm_'))
                    self.assertEqual((track['channels'], track.get('channel_layout')), (channels, layout))


if __name__ == '__main__':
    unittest.main()
