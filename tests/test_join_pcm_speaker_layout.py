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
import unittest.mock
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
        job = {'deepPCM': 'keep', 'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{}, {}]}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next((o for o in checked['options'] if o['reference'] == worker.LOSSLESS_AUDIO), None)
        if option is None:
            return str(checked.get('why') or checked.get('differences')), out
        job['convertAudioTo'] = worker.LOSSLESS_AUDIO
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        lines = printed_lines(worker.run_join_job, job, self.folder)
        return (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def tone_order(self, path, channels, track=0):
        """For each output channel, which source channel's tone it carries (one tone per channel, 300 + 200 * n Hz)."""
        raw = subprocess.run([worker.tool('ffmpeg'), '-v', 'error', '-i', str(path), '-map', f'0:a:{track}', '-t', '1', '-f', 'f32le', '-c:a', 'pcm_f32le', '-'],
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
        job = {'deepPCM': 'keep', 'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips]}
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


def make_tracks_clip(path, tracks, seconds=5):
    """A clip with several sound tracks; `tracks` is a list of (codec, layout, channels). Each track's channel n carries a tone of 300 + 200 * n Hz."""
    command = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}']
    for codec, layout, channels in tracks:
        tones = '|'.join(f'0.2*sin(2*PI*{300 + 200 * n}*t)' for n in range(channels))
        command += ['-f', 'lavfi', '-i', f'aevalsrc=exprs={tones}:s=48000:d={seconds}:c={layout}']
    command += ['-map', '0:v'] + [part for i in range(len(tracks)) for part in ('-map', f'{i + 1}:a')]
    command += ['-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', '-color_range', 'tv', '-colorspace', 'bt709',
                '-color_primaries', 'bt709', '-color_trc', 'bt709']
    for i, (codec, _, _) in enumerate(tracks):
        command += [f'-c:a:{i}', codec, f'-metadata:s:a:{i}', 'language=' + ('eng', 'fra', 'deu')[i]] + (['-b:a:%d' % i, '640k'] if codec in ('ac3', 'eac3') else [])
    subprocess.run(command + [str(path)], check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class StatedPcmMeetsUnstatedPcmTests(unittest.TestCase):
    """R1: stated 5.1 and 7.1 PCM from MOV joins with silence, with unstated PCM from MKV (either order) and with PCM converted in the other clip."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.helper = PcmInMovAndMp4Tests('test_each_layout_is_made_with_its_label_and_order')

    def run_join(self, name, clips, extension, answer=None, layout=None):
        """Join `clips` to `extension`; the (refusal reason, output path). `layout` is a plan for the sound rows, `answer` a conversion choice."""
        out = self.folder / f'{name}{extension}'
        job = {'deepPCM': 'keep', 'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips]}
        if layout:
            job['layout'] = layout
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        losses = {i['id'] for i in checked['losses']}
        if answer is not None:
            option = next((o for o in checked['options'] if o['reference'] == answer), None)
            if option is None:
                return 'not offered', out
            job['convertAudioTo'] = answer
            losses |= {i['id'] for i in option['losses']}
        job['acceptedLosses'] = sorted(losses)
        lines = printed_lines(worker.run_join_job, job, self.folder)
        return (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def audio(self, out):
        """The sound tracks of the output as (codec, channels, layout)."""
        return [(t['codec_name'], t['channels'], t.get('channel_layout')) for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio']

    def check_made(self, reason, out, layout, channels, first=0):
        """The file was made and its sound track `first` is PCM in `layout` with the tones in order."""
        self.assertTrue(out.exists(), reason)
        track = self.audio(out)[first]
        self.assertTrue(track[0].startswith('pcm_'))
        self.assertEqual(track[1:], (channels, layout))
        self.assertEqual(self.helper.tone_order(out, channels, first), list(range(channels)))

    def test_silence_made_for_a_clip_without_the_track(self):
        """Clip 1 has stated PCM and a Dolby track, clip 2 only the Dolby track: the PCM track gets silence with the right label."""
        for layout, channels in (('5.1', 6), ('7.1', 8)):
            for extension in ('.mov', '.mp4'):
                with self.subTest(layout=layout, extension=extension):
                    one = make_tracks_clip(self.folder / f'a1-{layout}.mov', [('pcm_s24le', layout, channels), ('ac3', 'stereo', 2)])
                    two = make_tracks_clip(self.folder / f'a2-{layout}.mov', [('ac3', 'stereo', 2)])
                    reason, out = self.run_join(f'a-{layout}', [one, two], extension, layout=[{'type': 'audio', 'template': [0, 1], 'cells': [1, None]}])
                    self.check_made(reason, out, layout, channels)

    def test_paired_with_unstated_pcm_in_either_order(self):
        """Stated PCM in a MOV clip pairs with unstated PCM of the same 5.1 or 7.1 in an MKV clip, in either order."""
        for layout, channels in (('5.1', 6), ('7.1', 8)):
            mov = make_tracks_clip(self.folder / f'b1-{layout}.mov', [('pcm_s24le', layout, channels), ('ac3', 'stereo', 2)])
            mkv = make_tracks_clip(self.folder / f'b2-{layout}.mkv', [('pcm_s24le', layout, channels)])
            for order, clips in (('mov-first', [mov, mkv]), ('mkv-first', [mkv, mov])):
                for extension in ('.mov', '.mp4'):
                    with self.subTest(layout=layout, order=order, extension=extension):
                        reason, out = self.run_join(f'b-{layout}-{order}', clips, extension,
                                                    layout=[{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}])
                        self.check_made(reason, out, layout, channels)

    def test_converted_first_track_with_copied_second_pcm_track(self):
        """First track converted to PCM, second PCM track copied, one clip MOV (stated) and one MKV (unstated), in either order."""
        for layout, channels in (('5.1', 6), ('7.1', 8)):
            mov = make_tracks_clip(self.folder / f'c1-{layout}.mov', [('ac3', 'stereo', 2), ('pcm_s24le', layout, channels)], 6)
            mkv = make_tracks_clip(self.folder / f'c2-{layout}.mkv', [('eac3', 'stereo', 2), ('pcm_s24le', layout, channels)])
            for order, clips in (('mov-first', [mov, mkv]), ('mkv-first', [mkv, mov])):
                for extension in ('.mov', '.mp4'):
                    with self.subTest(layout=layout, order=order, extension=extension):
                        reason, out = self.run_join(f'c-{layout}-{order}', clips, extension, answer=worker.LOSSLESS_AUDIO)
                        self.check_made(reason, out, layout, channels, first=1)

    def test_wide_seven_one_against_unstated_is_refused(self):
        """7.1(wide) stated in one clip and unstated in the other would be played with the wrong speakers, so the join is refused."""
        mov = make_tracks_clip(self.folder / 'w1.mov', [('pcm_s24le', '7.1(wide)', 8), ('ac3', 'stereo', 2)])
        mkv = make_tracks_clip(self.folder / 'w2.mkv', [('pcm_s24le', '7.1(wide)', 8)])
        for extension in ('.mov', '.mp4'):
            with self.subTest(extension=extension):
                reason, out = self.run_join('w', [mov, mkv], extension, layout=[{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}])
                self.assertFalse(out.exists())

    def test_signature_leniency_only_for_guessed_layouts(self):
        """join_signatures_agree (D-586): unstated agrees with 5.0, 5.1 and 7.1 (what a player guesses) and, since D-592, with 5.0(side) and 5.1(side), but not with 7.1(wide) or 3.0;
        two stated layouts agree when they are in the same row of PCM_GUESSED_RIGHT_LAYOUTS; only PCM."""
        base = {'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'sample_rate': '48000'}
        agree = worker.join_signatures_agree
        for layout, channels, expected in (('5.0', 5, True), ('5.1', 6, True), ('7.1', 8, True), ('7.1(wide)', 8, False), ('3.0', 3, False),
                                           ('5.1(side)', 6, True), ('5.0(side)', 5, True), ('quad', 4, False)):
            stated = dict(base, channels=channels, channel_layout=layout)
            unstated = dict(base, channels=channels, channel_layout=None)
            self.assertEqual((agree(stated, unstated), agree(unstated, stated)), (expected, expected), layout)
        # Two stated layouts: the same speakers under two names agree; different speakers of the same count do not; 3 and 4 channels never do.
        for first, second, channels, expected in (('5.1', '5.1(side)', 6, True), ('5.0', '5.0(side)', 5, True), ('7.1', '7.1(wide)', 8, False),
                                                  ('3.0', '3.0(back)', 3, False), ('3.0', '2.1', 3, False), ('quad', 'quad(side)', 4, False),
                                                  ('5.1', '6.0', 6, False)):
            one, two = dict(base, channels=channels, channel_layout=first), dict(base, channels=channels, channel_layout=second)
            self.assertEqual((agree(one, two), agree(two, one)), (expected, expected), (first, second))
        self.assertFalse(agree(dict(base, codec_name='flac', channels=6, channel_layout='5.1'), dict(base, codec_name='flac', channels=6, channel_layout=None)))
        self.assertFalse(agree(dict(base, codec_name='flac', channels=6, channel_layout='5.1'), dict(base, codec_name='flac', channels=6, channel_layout='5.1(side)')))

    def test_exact_match_is_preferred_when_aligning_tracks(self):
        """A clip with a stated 5.1 and an unstated 6-channel PCM track: each baseline track takes the track that says it exactly, not an error."""
        def track(index, layout):
            return {'index': index, 'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 6, 'sample_rate': '48000', 'channel_layout': layout}
        movie = {'streams': [track(0, None), track(1, '5.1')]}
        baseline = [worker.join_track_signature(t) for t in (track(0, '5.1'), track(1, None))]
        aligned = worker.align_join_tracks(Path('x.mov'), movie, baseline, quiet=True)
        self.assertEqual([t['index'] for t in aligned['streams']], [1, 0])


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class MkvMustNotLoseAPcmLabelTests(unittest.TestCase):
    """D-584: joining MOV clips that hold PCM with a layout MKV cannot state into an MKV is refused (by the check and by the job), not made with the label gone."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clips(self, layout, channels, name, codec='pcm_s24le', extension='.mov'):
        """Two clips (4 and 5 seconds) with one PCM sound track of `layout`."""
        return [make_layout_clip(self.folder / f'{name}-{n}{extension}', layout, channels, codec) for n in (1, 2)]

    def run_both(self, clips, extension, name, answer=None):
        """Check and run the join; (check lines, refusal reason of the job or None, output path)."""
        out = self.folder / f'{name}{extension}'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips], 'acceptDetailLoss': True}
        lines = printed_lines(worker.run_join_check, dict(job), self.folder)
        checked = pick(lines, 'MEEDYA_JOIN_CHECK=')
        refused_early = pick(lines, 'MEEDYA_JOIN_REFUSED=')
        if answer is not None and checked:
            option = next((o for o in checked['options'] if o['reference'] == answer), None)
            if option is None:
                return refused_early, 'not offered', out
            job['convertAudioTo'] = answer
            job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        elif checked:
            job['acceptedLosses'] = sorted(i['id'] for i in checked['losses'])
        done = printed_lines(worker.run_join_job, job, self.folder)
        return refused_early, (pick(done, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def test_three_zero_and_wide_seven_one_are_refused_in_mkv_and_made_in_mov(self):
        for layout, channels in (('3.0', 3), ('7.1(wide)', 8)):
            with self.subTest(layout=layout):
                name = 'mkvlost-' + layout.replace('(', '_').replace(')', '')
                clips = self.clips(layout, channels, name)
                early, reason, out = self.run_both(clips, '.mkv', name)
                self.assertFalse(out.exists())
                self.assertIn('MOV or MP4', str(early) + str(reason))
                self.assertIn(f'laid out as {layout}', str(early))
                self.assertIn(f'laid out as {layout}', str(reason))
                _, reason, out = self.run_both(clips, '.mov', name)
                self.assertTrue(out.exists(), reason)

    def test_usual_layouts_are_still_made_in_mkv(self):
        for layout, channels in (('5.1', 6), ('5.1(side)', 6), ('5.0', 5), ('stereo', 2)):
            with self.subTest(layout=layout):
                name = 'mkvfine-' + layout.replace('(', '_').replace(')', '')
                _, reason, out = self.run_both(self.clips(layout, channels, name), '.mkv', name)
                self.assertTrue(out.exists(), reason)

    def test_a_clip_that_states_no_layout_is_still_made(self):
        """PCM 5.1 that an MKV states nothing for (read back unstated) joins into MKV as before."""
        clips = [make_layout_clip(self.folder / f'unst-{n}.mkv', '5.1', 6, 'pcm_s16le') for n in (1, 2)]
        _, reason, out = self.run_both(clips, '.mkv', 'unst')
        self.assertTrue(out.exists(), reason)

    def test_three_zero_converted_to_flac_is_still_made(self):
        """A 3.0 PCM clip next to a Dolby clip: the PCM clip's track is converted to FLAC, so nothing is lost."""
        clips = [make_layout_clip(self.folder / 'conv-a.mov', '3.0', 3, 'pcm_s24le'), make_layout_clip(self.folder / 'conv-b.mkv', '3.0', 3, 'flac')]
        _, reason, out = self.run_both(clips, '.mkv', 'conv', worker.LOSSLESS_FLAC)
        self.assertTrue(out.exists(), reason)

    def test_the_backstop_refuses_when_the_early_check_is_skipped(self):
        """The job refuses by itself, once its conversions are planned, if the early check says nothing."""
        clips = self.clips('3.0', 3, 'backstop')
        out = self.folder / 'backstop.mkv'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{}, {}], 'acceptDetailLoss': True}
        original = worker.join_mkv_pcm_blockers
        worker.join_mkv_pcm_blockers = lambda *args, **kwargs: []
        try:
            lines = printed_lines(worker.run_join_job, job, self.folder)
        finally:
            worker.join_mkv_pcm_blockers = original
        self.assertFalse(out.exists())
        self.assertIn('laid out as 3.0', (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason', ''))

    def test_the_helper_judges_conversions(self):
        """A converted track is not lost; an unconverted one is; MOV and MP4 outputs never lose."""
        track = {'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 3, 'channel_layout': '3.0', 'index': 1}
        movie = {'streams': [track]}
        self.assertTrue(worker.join_mkv_pcm_label_lines([Path('a.mov')], [movie], None, '.mkv'))
        self.assertEqual(worker.join_mkv_pcm_label_lines([Path('a.mov')], [movie], [[(track, dict(track, codec_name='flac'))]], '.mkv'), [])
        self.assertTrue(worker.join_mkv_pcm_label_lines([Path('a.mov')], [movie], [[(track, dict(track))]], '.mkv'))
        self.assertEqual(worker.join_mkv_pcm_label_lines([Path('a.mov')], [movie], None, '.mov'), [])


def make_video_layout_clip(path, layout, channels, video, seconds=5):
    """A clip of `seconds` seconds with `video` ('hevc' or 'h264') and one PCM sound track of `layout`, a tone of 300 + 200 * n Hz on channel n."""
    tones = '|'.join(f'0.2*sin(2*PI*{300 + 200 * n}*t)' for n in range(channels))
    codec = ['-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params', 'keyint=25:min-keyint=25:log-level=error'] if video == 'hevc' else ['-c:v', 'libx264', '-g', '25']
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}', '-f', 'lavfi', '-i',
                    f'aevalsrc=exprs={tones}:s=48000:d={seconds}:c={layout}', '-map', '0:v', '-map', '1:a', *codec, '-pix_fmt', 'yuv420p',
                    '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-c:a', 'pcm_s24le', str(path)],
                   check=True, capture_output=True)
    return path


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class TrimmedPcmKeepsItsLabelTests(unittest.TestCase):
    """D-585: a trimmed or staged MOV or MP4 clip with PCM keeps its stated speaker layout after the temporary copy, and the join is made."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.helper = PcmInMovAndMp4Tests('test_each_layout_is_made_with_its_label_and_order')

    def test_trimmed_clips_are_made_with_the_right_label_and_order(self):
        for video in ('hevc', 'h264'):
            for layout, channels in (('5.1', 6), ('5.1(side)', 6), ('7.1(wide)', 8), ('3.0', 3)):
                with self.subTest(video=video, layout=layout):
                    name = f'trim-{video}-' + layout.replace('(', '_').replace(')', '')
                    clips = [make_video_layout_clip(self.folder / f'{name}-{n}.mov', layout, channels, video) for n in (1, 2)]
                    out = self.folder / f'{name}-out.mov'
                    job = {'deepPCM': 'keep', 'sources': [str(c) for c in clips], 'destination': str(out), 'acceptDetailLoss': True,
                           'trims': [{'start': '1', 'end': '4'}, {'start': '1', 'end': '4'}]}
                    lines = printed_lines(worker.run_join_job, job, self.folder)
                    self.assertTrue(out.exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))
                    track = next(t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio')
                    self.assertEqual((track['channels'], track.get('channel_layout')), (channels, layout))
                    self.assertEqual(self.helper.tone_order(out, channels), list(range(channels)))

    def test_staging_an_hevc_mov_with_three_zero_keeps_the_label(self):
        """stage_for_append on its own: the temporary MKV copy of an HEVC MOV with 3.0 PCM is accepted and still says 3.0."""
        clip = make_video_layout_clip(self.folder / 'stage-hevc.mov', '3.0', 3, 'hevc')
        sources = [clip.resolve()]
        movies = worker.read_join_inputs(sources)
        (self.folder / 'staged').mkdir()
        parts, described = worker.stage_for_append(sources, list(sources), movies, self.folder / 'staged')
        track = next(t for t in described[0]['streams'] if t['codec_type'] == 'audio')
        self.assertEqual((track['channels'], track['channel_layout']), (3, '3.0'))

    def test_restore_acts_for_every_output(self):
        """join_restore_pcm_layouts has no output argument: a stated layout of the right size is put back whatever the output."""
        source = {'codec_name': 'pcm_s24le', 'channels': 3, 'channel_layout': '3.0'}
        result = {'streams': [{'channel_layout': 'unknown'}]}
        worker.join_restore_pcm_layouts(result, [(source, 0)])
        self.assertEqual(result['streams'][0]['channel_layout'], '3.0')


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PcmFilmMeetsDolbyClipTests(unittest.TestCase):
    """D-586 (#736): a film with PCM 5.1 and a clip with Dolby Digital 5.1 are joined in either order and with either one longer, in MOV and MP4."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def run_join(self, name, clips, extension, answer):
        """Check then run; (reason, out)."""
        out = self.folder / f'{name}{extension}'
        job = {'deepPCM': 'keep', 'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips], 'acceptDetailLoss': True}
        lines = printed_lines(worker.run_join_check, dict(job), self.folder)
        checked = pick(lines, 'MEEDYA_JOIN_CHECK=')
        if not checked:
            return str(pick(lines, 'MEEDYA_JOIN_REFUSED=')), out
        option = next((o for o in checked['options'] if o['reference'] == answer), None)
        if option is None:
            return 'not offered: ' + str(checked.get('why') or checked.get('differences')), out
        job['convertAudioTo'] = answer
        job['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
        done = printed_lines(worker.run_join_job, job, self.folder)
        return (pick(done, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'), out

    def test_pcm_film_and_dolby_clip_in_both_orders_and_lengths(self):
        for extension in ('.mov', '.mp4'):
            for film_first in (True, False):
                for film_longer in (True, False):
                    with self.subTest(extension=extension, film_first=film_first, film_longer=film_longer):
                        name = f'film{extension.strip(".")}-{int(film_first)}{int(film_longer)}'
                        film = make_tracks_clip(self.folder / f'{name}-film.mov', [('pcm_s24le', '5.1', 6)], 6 if film_longer else 4)
                        clip = make_tracks_clip(self.folder / f'{name}-clip.mov', [('ac3', '5.1', 6)], 4 if film_longer else 6)
                        clips = [film, clip] if film_first else [clip, film]
                        reason, out = self.run_join(name, clips, extension, worker.LOSSLESS_AUDIO)
                        self.assertTrue(out.exists(), reason)
                        track = next(t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio')
                        self.assertTrue(str(track['codec_name']).startswith('pcm_'))
                        self.assertEqual(track['channels'], 6)

    def test_unstated_five_zero_pcm_with_stated_five_zero_mov(self):
        """PCM 5.0 from an MKV (no layout stated) joined with PCM 5.0 from a MOV (stated), in both orders, is made."""
        for extension in ('.mov', '.mp4'):
            for first_stated in (True, False):
                with self.subTest(extension=extension, first_stated=first_stated):
                    name = f'five{extension.strip(".")}{int(first_stated)}'
                    stated = make_tracks_clip(self.folder / f'{name}-stated.mov', [('pcm_s24le', '5.0', 5)], 4)
                    unstated = make_tracks_clip(self.folder / f'{name}-unstated.mkv', [('pcm_s24le', '5.0', 5)], 5)
                    out = self.folder / f'{name}-out{extension}'
                    clips = [stated, unstated] if first_stated else [unstated, stated]
                    job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{}, {}], 'acceptDetailLoss': True}
                    checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
                    self.assertTrue(checked is not None and checked['ready'], checked)
                    lines = printed_lines(worker.run_join_job, job, self.folder)
                    self.assertTrue(out.exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class OfferedChoicesAreMadeTests(unittest.TestCase):
    """D-587 (#740 b, c; #737): a choice the check offers is made by the job; the choices that always failed are no longer offered."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def offers(self, name, specs, extension):
        """Check then run every offered answer of a join of clips made from `specs` ((file name, tracks, seconds)); {option label: (made, reason)}.

        A join that is ready (nothing to choose) gives {'ready': (True, None)}; one refused by the check gives {'refused': (False, reason)}."""
        clips = [make_tracks_clip(self.folder / f'{name}-{file}', tracks, seconds) for file, tracks, seconds in specs]
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / f'{name}{extension}'), 'trims': [{} for _ in clips],
               'acceptDetailLoss': True}
        lines = printed_lines(worker.run_join_check, dict(job), self.folder)
        checked = pick(lines, 'MEEDYA_JOIN_CHECK=')
        self.last_check = checked
        if not checked:
            return {'refused': (False, str(pick(lines, 'MEEDYA_JOIN_REFUSED=')))}
        if checked['ready']:
            return {'ready': (True, None)}
        found = {}
        for option in checked['options']:
            run = dict(job, convertAudioTo=option['reference'], destination=str(self.folder / f'{name}-{option["reference"]}{extension}'))
            run['acceptedLosses'] = sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']})
            done = printed_lines(worker.run_join_job, run, self.folder)
            found[option['label']] = (Path(run['destination']).exists(), (pick(done, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason'))
        return found

    def assert_all_made(self, found):
        """Every offered choice was made."""
        for label, (made, reason) in found.items():
            self.assertTrue(made, f'{label}: {reason}')

    def test_different_speakers_of_the_same_size_are_not_offered_as_lossless(self):
        for name, other in (('b1', '3.0(back)'), ('b2', '2.1')):
            with self.subTest(other=other):
                found = self.offers(name, [('a.mov', [('ac3', '3.0', 3)], 4), ('b.mov', [('pcm_s24le', other, 3)], 5)], '.mkv')
                self.assert_all_made(found)
                self.assertNotIn('Convert to lossless FLAC', found)
                self.assertNotIn('Convert to lossless PCM', found)

    def test_wide_seven_one_against_unstated_seven_one_offers_nothing_that_fails(self):
        for extension in ('.mkv', '.mov'):
            with self.subTest(extension=extension):
                found = self.offers('c-wide' + extension.strip('.'), [('a.mkv', [('pcm_s24le', '7.1', 8)], 4), ('b.mov', [('pcm_s24le', '7.1(wide)', 8)], 4)], extension)
                self.assert_all_made(found)
                self.assertFalse(any('FLAC' in label for label in found), found)

    def test_match_is_not_offered_for_pcm_an_mkv_cannot_label(self):
        found = self.offers('c1', [('a.mov', [('ac3', '3.0', 3)], 4), ('b.mov', [('pcm_s24le', '3.0', 3)], 5)], '.mkv')
        self.assert_all_made(found)
        self.assertFalse(any(label.startswith('Match b') for label in found), found)
        self.assertIn('Convert to lossless FLAC', found)

    def test_match_is_not_offered_for_unstated_three_channel_pcm(self):
        found = self.offers('c2', [('a.mkv', [('pcm_s24le', '3.0', 3)], 5), ('b.mov', [('ac3', '3.0', 3)], 4)], '.mkv')
        self.assert_all_made(found)
        self.assertFalse(any(label.startswith('Match a') for label in found), found)

    def test_choices_that_work_are_still_offered_and_made(self):
        """5.1 PCM with Dolby 5.1, and 5.0 PCM with Dolby 5.0 (the same speakers under two names), keep every choice they had."""
        for extension in ('.mkv', '.mov'):
            for layout, channels, codec in (('5.1', 6, 'ac3'), ('5.0', 5, 'ac3')):
                with self.subTest(extension=extension, layout=layout):
                    found = self.offers(f'ok-{layout}{extension.strip(".")}', [('a.mov', [('pcm_s24le', layout, channels)], 4), ('b.mov', [(codec, layout, channels)], 5)], extension)
                    self.assert_all_made(found)
                    self.assertIn('Convert to lossless PCM', found)
                    self.assertTrue(any(label.startswith('Match') for label in found), found)

    def test_the_pcm_refusal_names_flac_only_where_flac_works(self):
        """The 3.0 advice says 'Choose FLAC' for MKV; where FLAC is refused too the advice names MOV or MP4."""
        found = self.offers('adv', [('a.mov', [('ac3', '3.0', 3)], 4), ('b.mkv', [('flac', '3.0', 3)], 5)], '.mkv')
        self.assert_all_made(found)
        self.assertIn('Convert to lossless FLAC', found)
        self.assertNotIn('Convert to lossless PCM', found)
        self.assertTrue(any('Choose FLAC to keep it' in line for line in self.last_check['differences']), self.last_check['differences'])
        # FLAC refused too (different speakers of the same size): the advice names MOV or MP4 and never FLAC.
        found = self.offers('adv2', [('a.mov', [('ac3', '3.0', 3)], 4), ('b.mov', [('pcm_s24le', '3.0(back)', 3)], 5)], '.mkv')
        self.assertNotIn('Convert to lossless FLAC', found)
        lines = [line for line in self.last_check['differences'] if 'does not say which speaker' in line]
        self.assertTrue(lines and all('Choose MOV or MP4' in line and 'Choose FLAC' not in line for line in lines), self.last_check['differences'])

    def test_speaker_blocker_rule(self):
        """The new rule for PCM, FLAC and ALAC targets only: same count, different speakers; the same speakers under two names pass; Dolby targets are not judged."""
        def track(layout, channels, codec='ac3'):
            return {'codec_type': 'audio', 'codec_name': codec, 'channels': channels, 'channel_layout': layout, 'sample_rate': '48000'}
        source = Path('x.mov')
        blocker = worker.speaker_blocker
        for layout, other, channels in (('3.0', '2.1', 3), ('3.0', '3.0(back)', 3), ('7.1', '7.1(wide)', 8)):
            for codec in ('pcm_s24le', 'flac', 'alac'):
                self.assertTrue(blocker(source, track(layout, channels), track(other, channels, codec), 'keep'), (layout, other, codec))
            self.assertIsNone(blocker(source, track(layout, channels), track(other, channels, 'ac3'), 'keep'), (layout, other))
        for layout, other, channels in (('5.1', '5.1(side)', 6), ('5.0', '5.0(side)', 5), ('quad', 'quad(side)', 4), ('3.0', '3.0', 3)):
            self.assertIsNone(blocker(source, track(layout, channels), track(other, channels, 'pcm_s24le'), 'keep'), (layout, other))


# The two FFmpeg programs the list of unsupported upmixes was measured on: the one tests use, and the LGPL build when this checkout (or the main one) has it.
LGPL_FFMPEG_CANDIDATES = [base / 'build' / 'tool-builds' / 'b90-inputs-20261217' / 'ffmpeg-lgpl-9.1-macos-arm64' / 'bin' / 'ffmpeg-lgpl'
                          for base in (ROOT, *ROOT.parents)]


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class UnsupportedUpmixTests(unittest.TestCase):
    """D-588: a Mix between speakers that FFmpeg's surround filter cannot upmix gives a plain sentence and is not offered."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def track(self, layout):
        """A probe-like track of `layout` with the right channel count."""
        return {'codec_type': 'audio', 'codec_name': 'ac3', 'channels': len(worker.SPEAKERS[layout]), 'channel_layout': layout, 'sample_rate': '48000'}

    def test_the_list_is_what_ffmpeg_does(self):
        """Every upmix pair the filter is built for: the sentence is raised exactly for the pairs each FFmpeg refuses, and a supported pair gives a filter."""
        programs = [worker.tool('ffmpeg')] + [str(path) for path in LGPL_FFMPEG_CANDIDATES if path.exists()][:1]
        for layout, parts in worker.SPEAKERS.items():
            for wanted, wanted_parts in worker.SPEAKERS.items():
                if layout == 'mono' or not len(parts) < len(wanted_parts) or len(wanted_parts) <= 2:
                    continue
                refused = (layout, wanted) in worker.SURROUND_UNSUPPORTED_UPMIXES
                with self.subTest(layout=layout, wanted=wanted):
                    if refused:
                        with self.assertRaises(ValueError) as caught:
                            worker.speaker_filter(self.track(layout), self.track(wanted), 'mix')
                        self.assertIn(f'Unsupported upmix {layout} to {wanted}', str(caught.exception))
                    else:
                        self.assertTrue(worker.speaker_filter(self.track(layout), self.track(wanted), 'mix'))
                    for program in programs:
                        ran = subprocess.run([program, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', f'anullsrc=cl={layout}:r=48000', '-t', '0.2', '-af',
                                              f'surround=chl_in={layout}:chl_out={wanted}:win_size=4096', '-f', 'null', '-'], capture_output=True, text=True)
                        self.assertEqual(ran.returncode != 0, refused, (program, ran.stderr[:200]))

    def test_mono_is_judged_as_stereo(self):
        """A mono track is made stereo first, so mono to a pair the surround filter cannot make from stereo is refused by the same rule."""
        self.assertTrue(worker.speaker_filter(self.track('mono'), self.track('5.1'), 'mix'))
        self.assertNotIn(('stereo', '5.1'), worker.SURROUND_UNSUPPORTED_UPMIXES)

    def test_keep_mode_is_not_touched(self):
        """Keeping the speakers places each one and needs no surround filter: 5.0 into 5.1 still works."""
        self.assertTrue(worker.speaker_filter(self.track('5.0'), self.track('5.1'), 'keep'))

    def test_dolby_five_zero_with_mix_into_mkv_is_not_offered_and_the_job_says_why(self):
        clips = [make_tracks_clip(self.folder / 'mix-a.mkv', [('ac3', '5.0', 5)], 4), make_tracks_clip(self.folder / 'mix-b.mkv', [('ac3', '5.1', 6)], 5)]
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / 'mix-out.mkv'), 'trims': [{}, {}], 'speakers': 'mix', 'acceptDetailLoss': True}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        offered = [option['label'] for option in checked['options']]
        self.assertFalse(any(label.endswith('mix-b.mkv') for label in offered), offered)
        self.assertTrue(any('Unsupported upmix 5.0(side) to 5.1' in line for line in checked['differences'] + checked.get('why', [])), checked['differences'])
        # Forced past the check, the job refuses in plain words, with no FFmpeg error text, and writes nothing.
        job.update(convertAudioTo=1, acceptedLosses=sorted(item['id'] for item in checked['losses']))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        reason = (pick(lines, 'MEEDYA_JOIN_REFUSED=') or {}).get('reason', '')
        self.assertIn('Unsupported upmix 5.0(side) to 5.1', reason)
        self.assertNotIn('Error initializing', reason)
        self.assertFalse(Path(job['destination']).exists())

    def test_a_supported_upmix_with_mix_is_still_made(self):
        clips = [make_tracks_clip(self.folder / 'ok-a.mkv', [('ac3', 'stereo', 2)], 4), make_tracks_clip(self.folder / 'ok-b.mkv', [('ac3', '5.1', 6)], 5)]
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / 'ok-out.mkv'), 'trims': [{}, {}], 'speakers': 'mix', 'acceptDetailLoss': True}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next(o for o in checked['options'] if o['reference'] == worker.LOSSLESS_AUDIO)
        job.update(convertAudioTo=option['reference'], acceptedLosses=sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']}))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(Path(job['destination']).exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))


def channel_levels(path, track=0):
    """The level in dB (rounded) of each channel of sound track `track`, measured over one second after the first second: -120 means silent."""
    import array
    import math
    count = [t for t in worker.join_probe(path)['streams'] if t['codec_type'] == 'audio'][track]['channels']
    raw = subprocess.run([worker.tool('ffmpeg'), '-v', 'error', '-ss', '1', '-i', str(path), '-map', f'0:a:{track}', '-t', '1', '-f', 'f32le', '-c:a', 'pcm_f32le', '-'],
                         capture_output=True, check=True).stdout
    samples = array.array('f')
    samples.frombytes(raw[:len(raw) // 4 * 4])
    return [round(10 * math.log10(max(1e-12, sum(v * v for v in samples[c::count]) / max(1, len(samples[c::count]))))) for c in range(count)]


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class ConvertedPcmKeepsEverySpeakerTests(unittest.TestCase):
    """D-589: PCM from a trimmed or paired MOV clip, whose speaker layout only the plan knows, is converted with the real speakers: none goes silent."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.film = make_tracks_clip(cls.folder / 'film.mkv', [('ac3', '5.1(side)', 6)], 6)
        cls.film_pcm = make_tracks_clip(cls.folder / 'film-pcm.mov', [('pcm_s24le', '5.1(side)', 6)], 6)
        cls.stereo = make_tracks_clip(cls.folder / 'film-stereo.mkv', [('ac3', 'stereo', 2)], 6)
        cls.trims = [{'start': 1, 'end': 4}, {'start': 1, 'end': 4}]
        cls.paired = {'layout': [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]}

    def made(self, name, clips, extension, answer, trims=None, extra=None):
        """Check then run the join with `answer`; the output path, or fails the test with the reason."""
        out = self.folder / f'{name}{extension}'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': trims or [{} for _ in clips], 'acceptDetailLoss': True, **(extra or {})}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next((o for o in (checked or {}).get('options') or [] if o and o['reference'] == answer), None)
        self.assertIsNotNone(option, f'{name}{extension}: answer {answer} not offered: {checked}')
        job.update(convertAudioTo=answer, acceptedLosses=sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']}))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(out.exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))
        return out

    def test_every_speaker_survives_trim_and_pairing_into_dolby_5_1(self):
        """3.0 (centre) and quad(side) (surrounds) keep each speaker in its place in a 5.1(side) Dolby track, plain, trimmed and paired, in MOV and MKV."""
        for layout, channels, active in (('3.0', 3, (0, 1, 2)), ('quad(side)', 4, (0, 1, 4, 5))):
            clip = make_tracks_clip(self.folder / f'pcm-{layout[:4]}.mov', [('pcm_s24le', layout, channels)], 6)
            for extension in ('.mov', '.mkv'):
                for how, trims, extra in (('plain', None, None), ('trim', self.trims, None), ('pair', None, self.paired)):
                    with self.subTest(layout=layout, extension=extension, how=how):
                        out = self.made(f'{layout[:4]}-{how}', [clip, self.film], extension, 1, trims, extra)
                        levels = channel_levels(out)
                        for channel, level in enumerate(levels):
                            self.assertTrue(level > -30 if channel in active else level < -60, (channel, levels))

    def test_three_one_keeps_every_speaker_as_pcm_in_mov(self):
        """3.1 PCM (trimmed and paired) matched to PCM 5.1(side) keeps front left, right, centre and the bass channel."""
        clip = make_tracks_clip(self.folder / 'pcm-3.1.mov', [('pcm_s24le', '3.1', 4)], 6)
        for how, trims, extra in (('plain', None, None), ('trim', self.trims, None), ('pair', None, self.paired)):
            with self.subTest(how=how):
                out = self.made(f'three-one-{how}', [clip, self.film_pcm], '.mov', worker.LOSSLESS_AUDIO, trims, extra)
                levels = channel_levels(out)
                self.assertTrue(all(level > -30 for level in levels[:4]) and all(level < -60 for level in levels[4:]), levels)

    def test_the_centre_survives_a_downmix_and_an_upmix_of_a_trimmed_clip(self):
        """3.0 PCM with Mix: trimmed and paired give the same levels as the untouched clip, to stereo and to 5.1."""
        clip = make_tracks_clip(self.folder / 'pcm-mix.mov', [('pcm_s24le', '3.0', 3)], 6)
        for name, film in (('down', self.stereo), ('up', self.film)):
            plain = channel_levels(self.made(f'mix-{name}-plain', [clip, film], '.mkv', 1, None, {'speakers': 'mix'}))
            for how, trims, extra in (('trim', self.trims, None), ('pair', None, self.paired)):
                with self.subTest(film=name, how=how):
                    levels = channel_levels(self.made(f'mix-{name}-{how}', [clip, film], '.mkv', 1, trims, dict(extra or {}, speakers='mix')))
                    self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(levels, plain)), (levels, plain))

    def test_the_filter_states_a_restored_layout(self):
        """speaker_filter names the real speakers first for a track whose layout was restored, for keep, mix and an equal count; other tracks are untouched."""
        track = {'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 3, 'channel_layout': '3.0', 'restored_layout': True}
        plain = dict(track)
        del plain['restored_layout']
        five = {'codec_type': 'audio', 'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1(side)'}
        self.assertTrue(worker.speaker_filter(track, five, 'keep').startswith('channelmap=channel_layout=3.0,pan='))
        self.assertTrue(worker.speaker_filter(track, five, 'mix').startswith('channelmap=channel_layout=3.0,'))
        self.assertEqual(worker.speaker_filter(track, dict(five, channels=3, channel_layout='3.0'), 'keep'), 'channelmap=channel_layout=3.0')
        self.assertIsNone(worker.speaker_filter(plain, dict(five, channels=3, channel_layout='3.0'), 'keep'))
        self.assertTrue(worker.speaker_filter(plain, five, 'keep').startswith('pan='))


def make_same_language_clip(path, tracks, seconds=5):
    """A clip whose sound tracks are all English; `tracks` is a list of (codec, layout, channels, base Hz). Channel n of a track carries a tone of base + 200 * n Hz."""
    command = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}']
    for codec, layout, channels, base in tracks:
        tones = '|'.join(f'0.2*sin(2*PI*{base + 200 * n}*t)' for n in range(channels))
        command += ['-f', 'lavfi', '-i', f'aevalsrc=exprs={tones}:s=48000:d={seconds}:c={layout}']
    command += ['-map', '0:v'] + [part for i in range(len(tracks)) for part in ('-map', f'{i + 1}:a')]
    command += ['-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop', '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709',
                '-color_trc', 'bt709']
    for i, (codec, _, _, _) in enumerate(tracks):
        command += [f'-c:a:{i}', codec, f'-metadata:s:a:{i}', 'language=eng'] + (['-b:a:%d' % i, '640k'] if codec in ('ac3', 'eac3') else [])
    subprocess.run(command + [str(path)], check=True, capture_output=True)
    return path


def first_tone(path, track, seconds, choices=(300, 350)):
    """Which of `choices` (Hz) is the strongest tone on channel 0 of sound track `track` at `seconds` into the file."""
    import array
    import math
    raw = subprocess.run([worker.tool('ffmpeg'), '-v', 'error', '-ss', str(seconds), '-i', str(path), '-map', f'0:a:{track}', '-t', '0.6', '-af', 'pan=mono|c0=c0',
                          '-f', 'f32le', '-c:a', 'pcm_f32le', '-'], capture_output=True, check=True).stdout
    samples = array.array('f')
    samples.frombytes(raw[:len(raw) // 4 * 4])
    part = samples[4800:9600]
    return max(choices, key=lambda f: abs(sum(v * complex(math.cos(2 * math.pi * f * i / 48000), math.sin(2 * math.pi * f * i / 48000)) for i, v in enumerate(part))))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class PairedSameLanguageTracksStayPairedTests(unittest.TestCase):
    """D-591: two same-language tracks the person paired by position are joined as paired, even when another track says its layout in the very words."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.rows = {'layout': [{'type': 'audio', 'template': [0, x], 'cells': [x, x]} for x in (1, 2)]}
        P = 'pcm_s24le'
        cls.clips = {
            'a': make_same_language_clip(cls.folder / 'a.mov', [('ac3', '5.1', 6, 300), (P, '5.1', 6, 350)], 6),
            'b': make_same_language_clip(cls.folder / 'b.mov', [(P, '5.1', 6, 300), ('eac3', '5.1', 6, 350)], 5),
            'pp': make_same_language_clip(cls.folder / 'pp.mov', [(P, '5.1', 6, 300), (P, '5.1', 6, 350)], 6),
        }

    def joined(self, name, first, second):
        """Join the clips named `first` and `second` into MKV as PCM, paired 1 with 1 and 2 with 2; the output path (the test fails when it is refused)."""
        out = self.folder / f'{name}.mkv'
        job = {'sources': [str(self.clips[first]), str(self.clips[second])], 'destination': str(out), 'trims': [{}, {}], 'acceptDetailLoss': True, **self.rows}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        option = next((o for o in (checked or {}).get('options') or [] if o and o['reference'] == worker.LOSSLESS_AUDIO), None)
        self.assertIsNotNone(option, f'{name}: PCM not offered: {checked}')
        job.update(convertAudioTo=option['reference'], acceptedLosses=sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']}))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(out.exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))
        return out

    def test_paired_rows_are_not_crossed(self):
        """Row 1 is 300 Hz in both clips and row 2 is 350 Hz, at the start and after the join, whichever clip comes first and whichever formats are paired."""
        for name, first, second in (('cross', 'a', 'b'), ('cross-rev', 'b', 'a'), ('pp-b', 'pp', 'b'), ('pp-a', 'pp', 'a'), ('a-pp', 'a', 'pp')):
            with self.subTest(case=name):
                out = self.joined(name, first, second)
                for row, wanted in ((0, 300), (1, 350)):
                    self.assertEqual([first_tone(out, row, 1), first_tone(out, row, 7)], [wanted, wanted], (name, row))

    def test_a_paired_clip_is_matched_by_slot_and_an_unpaired_one_by_exact_words(self):
        """align_join_tracks: with slots the track placed in the slot is taken; without, the one that says the layout exactly."""
        def track(index, layout, slot=None):
            made = {'index': index, 'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 6, 'sample_rate': '48000', 'channel_layout': layout}
            return made if slot is None else dict(made, slot=slot)
        baseline = [worker.join_track_signature(t) for t in (track(0, '5.1'), track(1, None))]
        paired = worker.align_join_tracks(Path('x.mov'), {'streams': [track(0, None, 0), track(1, '5.1', 1)]}, baseline, quiet=True)
        self.assertEqual([t['index'] for t in paired['streams']], [0, 1])
        unpaired = worker.align_join_tracks(Path('x.mov'), {'streams': [track(0, None), track(1, '5.1')]}, baseline, quiet=True)
        self.assertEqual([t['index'] for t in unpaired['streams']], [1, 0])

    def test_the_slot_survives_the_conversion_of_a_track(self):
        """convert_join_audio copies the slot of each planned track onto the written one."""
        source = self.clips['a']
        movie = worker.mark_slots(worker.join_probe(source))
        target = dict(next(t for t in movie['streams'] if t['codec_name'] == 'ac3'), codec_name='pcm_s24le', bit_rate=None)
        track = next(t for t in movie['streams'] if t['codec_name'] == 'ac3')
        folder = self.folder / 'slots'
        # The losses the person would agree to in the real job are not the subject here.
        with unittest.mock.patch.object(worker, 'agree_to_losses'):
            _, result = worker.convert_join_audio(source, movie, [(track, target)], source, folder)
        self.assertEqual([t.get('slot') for t in result['streams']], [t.get('slot') for t in movie['streams']])


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class SideNamedPcmJoinsIntoMkvTests(unittest.TestCase):
    """D-592: PCM 5.1(side) and 5.0(side) from MOV, joined into MKV with an unstated clip, is made as it was before D-586: MKV states neither name."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.pair = {'layout': [{'type': 'audio', 'template': [0, 1], 'cells': [1, 1]}]}

    def made(self, name, clips, answer, extra=None):
        """Check, then run the join into MKV; the output path (the test fails when the choice is not offered or the job refuses)."""
        out = self.folder / f'{name}.mkv'
        job = {'sources': [str(c) for c in clips], 'destination': str(out), 'trims': [{} for _ in clips], 'acceptDetailLoss': True, **(extra or {})}
        checked = pick(printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        # No answer: the clips already hold the same sound, so the check offers nothing to convert and the join is made as it is.
        option = next((o for o in (checked or {}).get('options') or [] if o and o['reference'] == answer), None) if answer is not None else {'losses': []}
        self.assertIsNotNone(option, f'{name}: answer {answer} not offered: {checked}')
        job.update(acceptedLosses=sorted({i['id'] for i in checked['losses']} | {i['id'] for i in option['losses']}), **({} if answer is None else {'convertAudioTo': answer}))
        lines = printed_lines(worker.run_join_job, job, self.folder)
        self.assertTrue(out.exists(), pick(lines, 'MEEDYA_JOIN_REFUSED='))
        return out

    def test_the_fourteen_joins_are_made(self):
        """Per layout: a copied second PCM track beside a converted first track (both orders), PCM paired with PCM in MKV (both orders), with AC-3 (both orders), with FLAC."""
        P = 'pcm_s24le'
        for layout, channels in (('5.1(side)', 6), ('5.0(side)', 5)):
            key = layout.replace('(', '_').replace(')', '')
            a = make_tracks_clip(self.folder / f'a-{key}.mov', [('ac3', 'stereo', 2), (P, layout, channels)], 4)
            b = make_tracks_clip(self.folder / f'b-{key}.mkv', [('eac3', 'stereo', 2), (P, layout, channels)], 5)
            mov = make_tracks_clip(self.folder / f'c-{key}.mov', [(P, layout, channels)], 4)
            mkv = make_tracks_clip(self.folder / f'd-{key}.mkv', [(P, layout, channels)], 5)
            dolby = make_tracks_clip(self.folder / f'e-{key}.mkv', [('ac3', layout, channels)], 5)
            flac = make_tracks_clip(self.folder / f'f-{key}.mkv', [('flac', layout, channels)], 5)
            for name, clips, extra in (('second', [a, b], None), ('second-rev', [b, a], None), ('pair', [mov, mkv], self.pair), ('pair-rev', [mkv, mov], self.pair),
                                       ('ac3', [mov, dolby], self.pair), ('ac3-rev', [dolby, mov], self.pair), ('flac', [mov, flac], self.pair)):
                with self.subTest(layout=layout, case=name):
                    out = self.made(f'{name}-{key}', clips, None if name.startswith('pair') else worker.LOSSLESS_AUDIO, extra)
                    tracks = [t for t in worker.join_probe(out)['streams'] if t['codec_type'] == 'audio']
                    self.assertEqual(tracks[-1]['channels'], channels)

    def test_wide_seven_one_is_still_refused_against_unstated(self):
        """Only the same speakers under another name agree: 7.1(wide) against unstated 7.1 is not offered and is refused."""
        base = {'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'sample_rate': '48000', 'channels': 8}
        wide, unstated = dict(base, channel_layout='7.1(wide)'), dict(base, channel_layout=None)
        self.assertFalse(worker.join_signatures_agree(wide, unstated))
        for layout, channels in (('5.1(side)', 6), ('5.0(side)', 5)):
            stated, none = dict(base, channels=channels, channel_layout=layout), dict(base, channels=channels, channel_layout=None)
            self.assertTrue(worker.join_signatures_agree(stated, none) and worker.join_signatures_agree(none, stated), layout)


if __name__ == '__main__':
    unittest.main()
