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


def make_two_sound_clip(path, tracks, seconds=4):
    """A clip of `seconds` seconds with one sound track for each (encoder, layout, channels) in `tracks`, a tone of 300 + 200 * n Hz on channel n."""
    command = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}']
    for _, layout, channels in tracks:
        tones = '|'.join(f'0.2*sin(2*PI*{300 + 200 * n}*t)' for n in range(channels))
        command += ['-f', 'lavfi', '-i', f'aevalsrc=exprs={tones}:s=48000:d={seconds}:c={layout}']
    command += ['-map', '0:v']
    for number in range(len(tracks)):
        command += ['-map', f'{number + 1}:a']
    command += ['-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', '-color_range', 'tv', '-colorspace', 'bt709',
                '-color_primaries', 'bt709', '-color_trc', 'bt709']
    for number, (codec, _, _) in enumerate(tracks):
        command += [f'-c:a:{number}', codec] + ([f'-b:a:{number}', '640k'] if codec in ('ac3', 'eac3') else [])
        command += [f'-metadata:s:a:{number}', 'language=' + ('eng', 'fra')[number]]
    subprocess.run(command + [str(path)], check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class UntouchedPcmKeepsItsLabelTests(unittest.TestCase):
    """A PCM track the join does not convert keeps the speaker layout its MP4 or MOV source stated, and an unstated odd-sized PCM track is refused."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def run_join(self, clips, extension, name, answer=None, extra=None):
        """Check and then run a join of `clips`; (check dict, refusal reason or None, output path). `answer` is the whole-join sound answer."""
        out = self.folder / f'{name}{extension}'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips]}
        job.update(extra or {})
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next((o for o in checked['options'] if o['reference'] == answer), None) if answer is not None else None
        if answer is not None:
            if option is None:
                return checked, 'not offered', out
            job['convertAudioTo'] = answer
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | ({i['id'] for i in option['losses']} if option else set()))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        return checked, (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def test_second_pcm_track_keeps_its_label_when_the_first_is_converted(self):
        """AC-3 3.0 and E-AC-3 3.0 are made PCM; the PCM second track (7.1(wide), 6.0, 5.1(side), 3.0) is copied and must keep its label and order."""
        for extension in ('.mov', '.mp4'):
            for layout, channels in (('7.1(wide)', 8), ('6.0', 6), ('5.1(side)', 6), ('3.0', 3)):
                with self.subTest(extension=extension, layout=layout):
                    name = 'second-' + layout.replace('(', '_').replace(')', '')
                    clips = [make_two_sound_clip(self.folder / f'{name}-{codec}.mov', [(codec, '3.0', 3), ('pcm_s24le', layout, channels)])
                             for codec in ('ac3', 'eac3')]
                    _, reason, out = self.run_join(clips, extension, name + extension.strip('.'), worker.LOSSLESS_AUDIO)
                    self.assertTrue(out.exists(), reason)
                    audio = [t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio']
                    self.assertEqual((audio[0]['channels'], audio[0].get('channel_layout')), (3, '3.0'))
                    self.assertEqual((audio[1]['channels'], audio[1].get('channel_layout')), (channels, layout))
                    self.assertEqual(self.track_tones(out, 1, channels), list(range(channels)))

    def track_tones(self, path, stream, channels):
        """For each channel of sound track number `stream` (from 0) of `path`, which source channel's tone it carries (300 + 200 * n Hz)."""
        raw = subprocess.run([worker.tool('ffmpeg'), '-v', 'error', '-i', str(path), '-map', f'0:a:{stream}', '-t', '1', '-f', 'f32le', '-c:a',
                              'pcm_f32le', '-'], capture_output=True, check=True).stdout
        import array
        import math
        samples = array.array('f')
        samples.frombytes(raw[:len(raw) // 4 * 4])
        return [max(range(channels), key=lambda k: abs(sum(
            v * complex(math.cos(2 * math.pi * (300 + 200 * k) * i / 48000), math.sin(2 * math.pi * (300 + 200 * k) * i / 48000))
            for i, v in enumerate(samples[c::channels][4800:9600])))) for c in range(channels)]

    def test_paired_pcm_track_keeps_its_label(self):
        """Paired tracks (a layout is given) are arranged first; the copied 7.1(wide) PCM track must not lose its label there."""
        first = make_two_sound_clip(self.folder / 'pair-a.mov', [('pcm_s24le', '7.1(wide)', 8), ('ac3', 'stereo', 2)])
        second = make_two_sound_clip(self.folder / 'pair-b.mov', [('pcm_s24le', '7.1(wide)', 8)], seconds=5)
        rows = [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]
        _, reason, out = self.run_join([first, second], '.mov', 'paired', extra={'layout': rows})
        self.assertTrue(out.exists(), reason)
        audio = [t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio']
        self.assertEqual((audio[0]['channels'], audio[0].get('channel_layout')), (8, '7.1(wide)'))
        self.assertEqual(self.track_tones(out, 0, 8), list(range(8)))

    def test_wide_seven_one_with_plain_seven_one_is_refused(self):
        """7.1(wide) and 7.1 are different speaker layouts of the same size: they are not merged under one label."""
        first = make_two_sound_clip(self.folder / 'w-a.mov', [('ac3', 'stereo', 2), ('pcm_s24le', '7.1(wide)', 8)])
        second = make_two_sound_clip(self.folder / 'w-b.mov', [('eac3', 'stereo', 2), ('pcm_s24le', '7.1', 8)])
        _, reason, out = self.run_join([first, second], '.mov', 'wide-vs-plain', worker.LOSSLESS_AUDIO)
        self.assertFalse(out.exists())

    def test_unstated_three_and_four_channel_pcm_is_refused_early_and_by_the_job(self):
        """A PCM track with 3 or 4 channels and no stated layout (from an MKV) is refused by the check (no PCM offer) and not made by the job, in MKV, MOV and MP4."""
        for codec, layout, channels, suffix in (('ac3', '2.1', 3, '.mkv'), ('pcm_s24le', 'quad', 4, '.mov')):
            for extension in ('.mkv', '.mov', '.mp4'):
                with self.subTest(channels=channels, extension=extension):
                    name = f'unstated{channels}{extension.strip(".")}'
                    stated = make_layout_clip(self.folder / f'{name}-stated{suffix}', layout, channels, codec)
                    unstated = make_layout_clip(self.folder / f'{name}-pcm.mkv', layout, channels, 'pcm_s16le')
                    checked, reason, out = self.run_join([stated, unstated], extension, name, worker.LOSSLESS_AUDIO)
                    self.assertEqual(reason, 'not offered', 'the check must not offer PCM')
                    self.assertFalse(out.exists())
                    self.assertTrue(any('does not say which speaker each channel is for' in line
                                        for line in checked['differences'] + checked.get('why', [])), checked)
                    # The job is also refused when it is forced past the check, and nothing is made.
                    job = {'sources': [str(stated), str(unstated)], 'destination': str(out), 'trims': [{}, {}], 'convertAudioTo': worker.LOSSLESS_AUDIO,
                           'acceptedLosses': sorted({i['id'] for i in checked['losses']})}
                    printed_lines(worker.run_join_job, job, self.folder)
                    self.assertFalse(out.exists())

    def test_the_backstop_refuses_an_unstated_three_channel_track(self):
        """join_unstated_pcm_reason: refuses unstated 3 and 4 channel PCM; allows stated ones, 6 and 8 channels, and non-PCM."""
        self.assertTrue(worker.join_unstated_pcm_reason({'codec_name': 'pcm_s24le', 'channels': 3, 'channel_layout': None}))
        self.assertTrue(worker.join_unstated_pcm_reason({'codec_name': 'pcm_s16le', 'channels': 4, 'channel_layout': 'unknown'}))
        self.assertIsNone(worker.join_unstated_pcm_reason({'codec_name': 'pcm_s24le', 'channels': 3, 'channel_layout': '3.0'}))
        self.assertIsNone(worker.join_unstated_pcm_reason({'codec_name': 'pcm_s24le', 'channels': 6, 'channel_layout': None}))
        self.assertIsNone(worker.join_unstated_pcm_reason({'codec_name': 'ac3', 'channels': 3, 'channel_layout': None}))


if __name__ == '__main__':
    unittest.main()
