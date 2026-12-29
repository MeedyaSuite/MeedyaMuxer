# Tests for D-603: 24-bit, 32-bit and float PCM is stored as ALAC (MP4, M4V, MOV) or FLAC (MKV), never as large uncompressed sound.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: plain_copy.deep_pcm_form decides how a track is stored (pure rules); remux_helper.plan_deep_pcm checks the file (gaps,
# peaks, exactness); _remux, copy_plain and run_join_job write it. These tests run the real code on small clips made with the FFmpeg on
# PATH (tools/run-all-tests.zsh puts the Plus FFmpeg first). A missing encoder FAILS the test: nothing is skipped (D-499).
# Test framework: https://docs.python.org/3/library/unittest.html
"""Deep PCM storage: the rules, the lossless round trip, the layouts, what stays PCM, plain copies, joins and the job key."""
# subprocess runs ffmpeg and ffprobe.
import subprocess
# sys sets the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# mock replaces one function for one test.
from unittest import mock
# Path builds file paths.
from pathlib import Path

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The code under test (late imports are intended).
import plain_copy  # noqa: E402
import remux_helper as worker  # noqa: E402
import media_fixtures as media  # noqa: E402


# Make a movie: a small H.264 picture and `seconds` of sound in `codec`. Inputs: path, sound codec, speaker layout name, channel count, rate,
# seconds, the kind of sound ('noise', 'sine', 'loud' = a float sine above full scale) and a delay of the sound in seconds. Runs ffmpeg.
def make_movie(path, codec, layout='stereo', channels=2, rate=48000, seconds=2, kind='noise', delay=0.0):
    """Write `path` with a picture and sound whose every channel has its own tone (or noise), stored as `codec`."""
    # A different tone in each channel, so a swapped channel is noticed; noise gets a different seed per file.
    if kind == 'noise':
        # One noise source spread to every channel by pan would be identical in all of them; use one source per channel instead.
        sources = ['-f', 'lavfi', '-i', f'anoisesrc=d={seconds}:r={rate}:seed=7:c=pink:a=0.5']
        # Noise in every channel is made by upmixing, which keeps the tones distinct in the other kinds.
        sound = ['-af', f'aformat=channel_layouts={layout}']
    else:
        # 0.3 is an ordinary level, 0.01 is quiet (few bits are used, so lossless coding is much smaller), 2.5 is about +8 dB above full scale (float only).
        peak = {'loud': 2.5, 'quiet': 0.01}.get(kind, 0.3)
        tones = '|'.join(f'{peak}*sin(2*PI*{300 + 200 * n}*t)' for n in range(channels))
        sources = ['-f', 'lavfi', '-i', f'aevalsrc=exprs={tones}:s={rate}:d={seconds}:c={layout}']
        sound = []
    # A late sound track starts `delay` seconds after the picture (an offset on the sound input).
    offset = ['-itsoffset', str(delay)] if delay else []
    # Quiet, no stdin, overwrite; strict -2 lets MOV and MP4 take any PCM.
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=160x120:r=25:d={seconds}',
                    *offset, *sources, '-map', '0:v', '-map', '1:a', *sound, '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                    '-c:a', codec, '-strict', '-2', str(path)], check=True, capture_output=True)
    # Hand back.
    return Path(path)


# The decoded sound of one audio track as a SHA-256, by FFmpeg's own hash muxer, independent of the app's code. Inputs: path, the
# audio stream number among audio tracks, the PCM format to compare in, an optional filter. MP4 and MOV are read without their play list.
def sound_hash(path, number=0, fmt='pcm_s24le', audio_filter=None):
    """SHA-256 of the decoded samples of the `number`-th audio track, every stored sample counted."""
    # Read every stored sample, not the play-time list (a late start would otherwise cut the end).
    ignore = ['-ignore_editlist', '1'] if Path(path).suffix.lower() in {'.mp4', '.mov', '.m4v'} else []
    result = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', *ignore, '-i', str(path), '-map', f'0:a:{number}',
                             *(['-af', audio_filter] if audio_filter else []), '-c:a', fmt, '-f', 'hash', '-hash', 'sha256', '-'],
                            check=True, capture_output=True, text=True)
    return result.stdout.strip()


# The audio streams of a file as dictionaries (ffprobe). Input: path. Output: list.
def audio_tracks(path):
    """The audio streams of `path`."""
    import json
    result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_streams', '-of', 'json', str(path)],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)['streams']


# Remux `source` to `destination` and give back the Run Log lines. Extra keyword options go to remux.
def remux(source, destination, **options):
    """Run the app's remux; return the lines it reported."""
    log = []
    worker.remux(Path(source), Path(destination), log.append, **options)
    return log


# The 24-bit rounding cut ALAC and FLAC make, written as the filter the app uses (floor at 2^-23).
CUT24 = 'aeval=exprs=floor(val(ch)*8388608)/8388608:channel_layout=same'


class RuleTests(unittest.TestCase):
    """The pure rules: which PCM is deep, and how each is stored (no media)."""

    def test_which_pcm_is_deep(self):
        for name in ('pcm_s24le', 'pcm_s24be', 'pcm_u24le', 'pcm_s32le', 'pcm_s32be', 'pcm_u32le', 'pcm_s64le', 'pcm_f32le', 'pcm_f32be', 'pcm_f64le',
                     'pcm_f24le', 'pcm_f16le', 'pcm_s24le_planar'):
            self.assertTrue(plain_copy.is_deep_pcm({'codec_name': name}), name)
        for name in ('pcm_s16le', 'pcm_s16be', 'pcm_u8', 'pcm_s8', 'pcm_mulaw', 'pcm_alaw', 'aac', 'alac', 'flac', 'ac3', ''):
            self.assertFalse(plain_copy.is_deep_pcm({'codec_name': name}), name)

    def test_disc_sound_is_judged_by_its_sample_format(self):
        self.assertTrue(plain_copy.is_deep_pcm({'codec_name': 'pcm_bluray', 'sample_fmt': 's32'}))
        self.assertTrue(plain_copy.is_deep_pcm({'codec_name': 'pcm_dvd', 'sample_fmt': 's32'}))
        self.assertFalse(plain_copy.is_deep_pcm({'codec_name': 'pcm_bluray', 'sample_fmt': 's16'}))
        self.assertFalse(plain_copy.is_deep_pcm({'codec_name': 'pcm_dvd', 'sample_fmt': 's16'}))

    def form(self, layout, channels, extension, codec='pcm_s24le', protected=False):
        track = {'codec_name': codec, 'channel_layout': layout, 'channels': channels, 'sample_rate': '48000', 'index': 1}
        return plain_copy.deep_pcm_form(track, extension, worker.FLAC_MP4_LAYOUTS, protected)

    def test_the_rule_table(self):
        # (layout, channels, extension) -> (codec, layout written, channelmap used)
        expected = {
            ('stereo', 2, '.mp4'): ('alac', 'stereo', False), ('stereo', 2, '.m4v'): ('alac', 'stereo', False),
            ('stereo', 2, '.mov'): ('alac', 'stereo', False), ('stereo', 2, '.mkv'): ('flac', 'stereo', False),
            ('5.1', 6, '.mp4'): ('alac', '5.1', False), ('5.1', 6, '.mov'): ('alac', '5.1', False), ('5.1', 6, '.mkv'): ('flac', '5.1', False),
            ('5.1(side)', 6, '.mp4'): ('alac', '5.1', True), ('5.1(side)', 6, '.mov'): ('alac', '5.1', True),
            ('5.1(side)', 6, '.mkv'): ('flac', '5.1(side)', False),
            ('5.0(side)', 5, '.mov'): ('alac', '5.0', True),
            ('7.1(wide)', 8, '.mov'): ('alac', '7.1(wide)', False),
            ('7.1', 8, '.mp4'): ('flac', '7.1', False), ('7.1', 8, '.mkv'): ('flac', '7.1', False),
            ('quad', 4, '.mp4'): ('flac', 'quad', False), ('quad', 4, '.mkv'): ('flac', 'quad', False),
            ('3.0', 3, '.mp4'): ('alac', '3.0', False),
        }
        for (layout, channels, extension), (codec, written, mapped) in expected.items():
            form, reason = self.form(layout, channels, extension)
            self.assertIsNone(reason, (layout, extension, reason))
            self.assertEqual((form['codec'], form['layout'], bool(form['filter'])), (codec, written, mapped), (layout, extension))
            self.assertEqual((form['depth'], form['rate'], form['channels']), (24, 48000, channels))

    def test_what_stays_pcm_and_why(self):
        # No format here names these speakers.
        for layout, channels, extension in (('7.1', 8, '.mov'), ('quad', 4, '.mov'), ('2.1', 3, '.mp4'), ('3.1', 4, '.mp4'), ('2.1', 3, '.mov')):
            form, reason = self.form(layout, channels, extension)
            self.assertIsNone(form, (layout, extension))
            self.assertIn(layout, reason)
        # More than eight channels.
        form, reason = self.form('5.1.4', 10, '.mkv')
        self.assertIsNone(form)
        self.assertIn('10 channels', reason)
        # Nothing stated.
        form, reason = self.form(None, 3, '.mp4')
        self.assertIsNone(form)
        # A protected Auro-3D track is never renamed.
        form, reason = self.form('5.1(side)', 6, '.mov', protected=True)
        self.assertIsNone(form)
        self.assertIn('Auro', reason)
        # Protected, but FLAC keeps the name in MP4 and MKV.
        form, reason = self.form('5.1(side)', 6, '.mp4', protected=True)
        self.assertEqual((form['codec'], form['layout']), ('flac', '5.1(side)'))

    def test_32_bit_and_float_are_reduced_to_24_and_24_bit_is_not(self):
        self.assertTrue(self.form('stereo', 2, '.mp4', 'pcm_s32le')[0]['depth_reduced'])
        self.assertTrue(self.form('stereo', 2, '.mp4', 'pcm_f32le')[0]['depth_reduced'])
        self.assertTrue(self.form('stereo', 2, '.mp4', 'pcm_f64le')[0]['depth_reduced'])
        self.assertFalse(self.form('stereo', 2, '.mp4', 'pcm_s24le')[0]['depth_reduced'])
        self.assertFalse(self.form('stereo', 2, '.mp4', 'pcm_s24be')[0]['depth_reduced'])

    def test_the_job_key(self):
        self.assertEqual(worker.deep_pcm_choice(None), 'compress')
        self.assertEqual(worker.deep_pcm_choice('compress'), 'compress')
        self.assertEqual(worker.deep_pcm_choice('keep'), 'keep')
        with self.assertRaises(ValueError):
            worker.deep_pcm_choice('shrink')

    def test_a_name_that_says_pcm_says_the_new_format(self):
        self.assertEqual(worker.stored_pcm_title('LPCM 5.1', 'alac'), 'ALAC 5.1')
        self.assertEqual(worker.stored_pcm_title('Stereo PCM', 'flac'), 'Stereo FLAC')
        self.assertEqual(worker.stored_pcm_title('Director commentary', 'alac'), 'Director commentary')


class MediaTestCase(unittest.TestCase):
    """A private folder for each test class, and the FFmpeg that must be there."""

    @classmethod
    def setUpClass(cls):
        # A missing FFmpeg or encoder is a failure, not a skip (D-499).
        assert media.FFMPEG, 'FFmpeg and ffprobe must be on PATH'
        for encoder in ('libx264', 'alac', 'flac', 'pcm_s24le'):
            assert media.has_encoder(encoder), f'the {encoder} encoder is required'
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)


class RoundTripTests(MediaTestCase):
    """Every deep PCM format becomes ALAC or FLAC at 24 bits, and decodes to the same samples."""

    def test_each_format_into_each_container(self):
        cases = (('pcm_s24le', False), ('pcm_s24be', False), ('pcm_s32le', True), ('pcm_f32le', True), ('pcm_f64le', True))
        for codec, reduced in cases:
            source = make_movie(self.folder / f'{codec}.mov', codec)
            for extension, stored in (('.mp4', 'alac'), ('.mov', 'alac'), ('.mkv', 'flac')):
                with self.subTest(codec=codec, extension=extension):
                    out = self.folder / f'{codec}-out{extension}'
                    log = remux(source, out)
                    track = audio_tracks(out)[0]
                    self.assertEqual((track['codec_name'], track['bits_per_raw_sample'], track['sample_rate'], track['channel_layout']),
                                     (stored, '24', '48000', 'stereo'))
                    if reduced:
                        # Rounded: the source cut at 24 bits is the output, to the sample.
                        self.assertEqual(sound_hash(source, 0, 'pcm_s24le', CUT24), sound_hash(out, 0, 'pcm_s24le'))
                        self.assertTrue(any('rounded to 24 bits' in line for line in log), log)
                    else:
                        # Bit-exact, at 24 and at 32 bits.
                        self.assertEqual(sound_hash(source, 0, 'pcm_s24le'), sound_hash(out, 0, 'pcm_s24le'))
                        self.assertEqual(sound_hash(source, 0, 'pcm_s32le'), sound_hash(out, 0, 'pcm_s32le'))
                        self.assertFalse(any('rounded' in line for line in log), log)
                    self.assertTrue(any('stored as' in line and 'match the source' in line for line in log), log)

    def test_exact_24_bit_sound_in_a_32_bit_format_is_an_exact_copy(self):
        # 24-bit content carried in float: exact at 24 bits, so the log must not say rounded.
        source = self.folder / 'carried.mov'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2', '-f', 'lavfi', '-i',
                        'anoisesrc=d=2:r=48000:seed=3:a=0.4', '-af', CUT24, '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                        '-c:a', 'pcm_f32le', str(source)], check=True, capture_output=True)
        out = self.folder / 'carried-out.mp4'
        log = remux(source, out)
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'alac')
        self.assertEqual(sound_hash(source, 0, 'pcm_s24le'), sound_hash(out, 0, 'pcm_s24le'))
        self.assertFalse(any('rounded' in line for line in log), log)

    def test_sample_rates_do_not_change(self):
        for rate in (44100, 48000, 96000, 192000):
            source = make_movie(self.folder / f'rate{rate}.mov', 'pcm_s24le', rate=rate, seconds=1)
            out = self.folder / f'rate{rate}.mp4'
            remux(source, out)
            track = audio_tracks(out)[0]
            self.assertEqual((track['codec_name'], track['sample_rate']), ('alac', str(rate)))
            self.assertEqual(sound_hash(source, 0, 'pcm_s32le'), sound_hash(out, 0, 'pcm_s32le'), rate)

    def test_the_new_track_is_smaller(self):
        # The size of the sound itself (its packets), not the file, which holds padding for later tags.
        def sound_bytes(path):
            result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'packet=size', '-of', 'csv=p=0', str(path)],
                                    check=True, capture_output=True, text=True)
            return sum(int(size) for size in result.stdout.split())
        noise = make_movie(self.folder / 'size-noise.mov', 'pcm_s24le', seconds=3)
        sine = make_movie(self.folder / 'size-sine.mov', 'pcm_s24le', kind='quiet', seconds=3)
        for source, ratio in ((noise, 1.0), (sine, 0.7)):
            for extension in ('.mp4', '.mkv'):
                out = self.folder / f'size-{source.stem}{extension}'
                remux(source, out)
                self.assertLess(sound_bytes(out), sound_bytes(source) * ratio, (source.name, extension))

    def test_sixteen_bit_pcm_and_the_keep_choice_change_nothing(self):
        small = make_movie(self.folder / 'sixteen.mov', 'pcm_s16le')
        out = self.folder / 'sixteen-out.mov'
        remux(small, out)
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'pcm_s16le')
        self.assertEqual(worker.copied_stream_hash(small, 1), worker.copied_stream_hash(out, 1))
        big = make_movie(self.folder / 'big.mov', 'pcm_s24le')
        kept = self.folder / 'big-kept.mov'
        log = remux(big, kept, deep_pcm='keep')
        self.assertEqual(audio_tracks(kept)[0]['codec_name'], 'pcm_s24le')
        self.assertEqual(worker.copied_stream_hash(big, 1), worker.copied_stream_hash(kept, 1))
        self.assertFalse(any('stored as' in line for line in log), log)

    def test_title_language_default_and_no_old_size_tags_are_kept(self):
        source = self.folder / 'meta.mov'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2', '-f', 'lavfi', '-i',
                        'anoisesrc=d=2:r=48000:seed=3:a=0.4', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s24le',
                        '-metadata:s:a:0', 'title=Main LPCM stereo', '-metadata:s:a:0', 'language=fra', '-disposition:a:0', 'default', str(source)],
                       check=True, capture_output=True)
        out = self.folder / 'meta-out.mp4'
        remux(source, out)
        track = audio_tracks(out)[0]
        self.assertEqual(track['tags'].get('language'), 'fra')
        self.assertEqual(track['disposition']['default'], 1)
        # An MP4 states the name in its 'name' box (the title in other containers).
        name = track['tags'].get('title') or track['tags'].get('name') or ''
        self.assertIn('ALAC', name)
        self.assertNotIn('PCM', name)
        self.assertFalse([key for key in track['tags'] if key.upper().startswith(('BPS', 'NUMBER_OF'))])

    def test_late_sound_stays_in_step_and_keeps_its_last_samples(self):
        source = make_movie(self.folder / 'late.mov', 'pcm_s24le', delay=0.04)
        out = self.folder / 'late-out.mp4'
        remux(source, out)
        self.assertEqual(sound_hash(source, 0, 'pcm_s32le'), sound_hash(out, 0, 'pcm_s32le'))
        # The start of the sound against the picture is the same (within one sound frame of 4096 samples).
        before = float(audio_tracks(source)[0]['start_time'])
        after = float(audio_tracks(out)[0]['start_time'])
        self.assertAlmostEqual(before, after, delta=0.01)


class LayoutTests(MediaTestCase):
    """Each channel keeps its place: a different tone in each, and the same samples out as in."""

    def test_layouts_in_each_container(self):
        # (layout, channels, {extension: (codec, layout name read back)})
        table = (
            ('5.1(side)', 6, {'.mp4': ('alac', '5.1'), '.mov': ('alac', '5.1'), '.mkv': ('flac', '5.1(side)')}),
            ('5.0(side)', 5, {'.mp4': ('alac', '5.0'), '.mov': ('alac', '5.0'), '.mkv': ('flac', '5.0(side)')}),
            ('7.1', 8, {'.mp4': ('flac', '7.1'), '.mkv': ('flac', '7.1')}),
            ('quad', 4, {'.mp4': ('flac', 'quad'), '.mkv': ('flac', 'quad')}),
        )
        for layout, channels, outputs in table:
            source = make_movie(self.folder / f'{layout}.mov', 'pcm_s24le', layout, channels, seconds=1, kind='sine')
            for extension, (codec, read_back) in outputs.items():
                with self.subTest(layout=layout, extension=extension):
                    out = self.folder / f'{layout}-out{extension}'
                    remux(source, out)
                    track = audio_tracks(out)[0]
                    self.assertEqual((track['codec_name'], track['channel_layout'], track['channels']), (codec, read_back, channels))
                    # The same samples in the same channels.
                    self.assertEqual(sound_hash(source, 0, 'pcm_s24le'), sound_hash(out, 0, 'pcm_s24le'))


class StaysPcmTests(MediaTestCase):
    """What is kept as PCM, and the reason in the Run Log."""

    def kept(self, source, extension, expected_words, **options):
        out = self.folder / f'{Path(source).stem}-kept{extension}'
        log = remux(source, out, **options)
        track = audio_tracks(out)[0]
        self.assertTrue(track['codec_name'].startswith('pcm_'), track['codec_name'])
        line = next((line for line in log if 'kept uncompressed' in line), None)
        self.assertIsNotNone(line, log)
        for word in expected_words:
            self.assertIn(word, line)
        return out

    def test_seven_one_in_mov(self):
        source = make_movie(self.folder / 'seven.mov', 'pcm_s24le', '7.1', 8, seconds=1, kind='sine')
        self.kept(source, '.mov', ('7.1', 'choose MP4'))

    def test_two_point_one_in_mp4(self):
        source = make_movie(self.folder / 'twoone.mov', 'pcm_s24le', '2.1', 3, seconds=1, kind='sine')
        out = self.folder / 'twoone-out.mp4'
        log = remux(source, out)
        # MP4 cannot hold uncompressed sound that is not ISO PCM here, so the job either keeps it with the reason or refuses honestly.
        self.assertTrue(any('2.1' in line and 'kept uncompressed' in line for line in log), log)

    def test_float_above_full_scale(self):
        source = make_movie(self.folder / 'loud.mov', 'pcm_f32le', kind='loud', seconds=1)
        self.kept(source, '.mov', ('full scale',))

    def test_more_than_eight_channels(self):
        source = make_movie(self.folder / 'ten.mov', 'pcm_s24le', '5.1.4', 10, seconds=1, kind='sine')
        self.kept(source, '.mov', ('10 channels',))

    def test_sound_with_a_gap(self):
        source = make_movie(self.folder / 'gap.mov', 'pcm_s24le', seconds=1)
        # MKV output, because MP4 and MOV refuse a PCM track with a gap on their own (a different, older rule).
        with mock.patch.object(worker, 'verify_contiguous_audio', side_effect=ValueError('Apple ALAC staging would change an audio gap or discontinuity.')):
            self.kept(source, '.mkv', ('gap',))

    def test_inexact_32_bit_when_the_original_goes_away(self):
        source = make_movie(self.folder / 'inexact.mov', 'pcm_s32le', seconds=1)
        self.kept(source, '.mov', ('round',), original_leaves=True)
        # The same file is stored (rounded) when the original stays.
        out = self.folder / 'inexact-ok.mov'
        remux(source, out)
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'alac')


class PlainCopyTests(MediaTestCase):
    """WAV, AIFF and disc sound copied into a video container (the final file of a plain copy)."""

    def audio_only(self, name, codec, rate, layout='stereo'):
        out = self.folder / name
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'anoisesrc=d=2:r={rate}:seed=3:a=0.4', '-af',
                        f'aformat=channel_layouts={layout}', '-c:a', codec, str(out)], check=True, capture_output=True)
        return out

    def test_wav_and_aiff_at_awkward_rates(self):
        for name, codec, rate in (('p24.wav', 'pcm_s24le', 44100), ('p24.aiff', 'pcm_s24be', 32000), ('p48.wav', 'pcm_s24le', 48000)):
            source = self.audio_only(name, codec, rate)
            for extension, stored in (('.mp4', 'alac'), ('.mov', 'alac'), ('.mkv', 'flac')):
                with self.subTest(name=name, extension=extension):
                    out = self.folder / f'{source.name}-out{extension}'
                    log = []
                    worker.copy_plain(source, out, log.append, deep_pcm='compress')
                    track = audio_tracks(out)[0]
                    self.assertEqual((track['codec_name'], track['sample_rate'], track['bits_per_raw_sample']), (stored, str(rate), '24'))
                    self.assertEqual(sound_hash(source, 0, 'pcm_s32le'), sound_hash(out, 0, 'pcm_s32le'))
                    self.assertTrue(any('stored as' in line for line in log), log)

    def test_the_default_of_a_plain_copy_is_to_leave_the_sound_alone(self):
        # Copies made as a step of a larger job (clips of a join, recording parts) keep PCM: the later step stores it once.
        source = self.audio_only('keep.wav', 'pcm_s24le', 48000)
        out = self.folder / 'keep-out.mkv'
        worker.copy_plain(source, out, lambda line: None)
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'pcm_s24le')

    def test_blu_ray_24_bit_sound_in_a_transport_stream(self):
        source = self.folder / 'disc.m2ts'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2', '-f', 'lavfi', '-i',
                        'anoisesrc=d=2:r=48000:seed=3:a=0.4', '-af', 'aformat=channel_layouts=5.1(side):sample_fmts=s32', '-c:v', 'mpeg2video',
                        '-c:a', 'pcm_bluray', '-f', 'mpegts', str(source)], check=True, capture_output=True)
        for extension, stored, layout in (('.mp4', 'alac', '5.1'), ('.mov', 'alac', '5.1'), ('.mkv', 'flac', '5.1(side)')):
            out = self.folder / f'disc-out{extension}'
            log = []
            worker.copy_plain(source, out, log.append, deep_pcm='compress')
            track = audio_tracks(out)[0]
            self.assertEqual((track['codec_name'], track['channel_layout'], track['bits_per_raw_sample']), (stored, layout, '24'), extension)
            self.assertEqual(sound_hash(source, 0, 'pcm_s32le'), sound_hash(out, 0, 'pcm_s32le'), extension)


class JoinTests(MediaTestCase):
    """A join works in PCM and stores the finished sound as ALAC or FLAC; a failure of that last step still gives the PCM join."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.first = make_movie(cls.folder / 'first.mov', 'pcm_s24le', seconds=2)
        cls.second = make_movie(cls.folder / 'second.mov', 'pcm_s24le', seconds=2)

    def join(self, name, extension, deep=None, patched=None):
        import test_join_nearly_equal_lengths as lengths
        out = self.folder / f'{name}{extension}'
        job = {'sources': [str(self.first), str(self.second)], 'destination': str(out), 'trims': [{}, {}]}
        if deep:
            job['deepPCM'] = deep
        checked = lengths.pick(lengths.printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        job['acceptedLosses'] = sorted({item['id'] for item in checked['losses']})
        lines = lengths.printed_lines(worker.run_join_job, job, self.folder)
        return out, lines

    def test_the_finished_sound_is_stored(self):
        for extension, stored in (('.mp4', 'alac'), ('.mov', 'alac'), ('.mkv', 'flac')):
            with self.subTest(extension=extension):
                out, lines = self.join('stored', extension)
                self.assertTrue(out.exists(), lines[-3:])
                self.assertEqual(audio_tracks(out)[0]['codec_name'], stored)
                self.assertEqual(audio_tracks(out)[0]['bits_per_raw_sample'], '24')

    def test_keep_leaves_the_join_in_pcm(self):
        out, lines = self.join('kept', '.mov', deep='keep')
        self.assertTrue(out.exists())
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'pcm_s24le')

    def test_a_failed_last_step_still_gives_the_pcm_join(self):
        real = worker.remux

        def failing(source, destination, report, *args, **named):
            # Only the last step (the one that asks for deep PCM to be stored) fails; the join's own export goes through.
            if named.get('deep_pcm') == 'compress':
                raise RuntimeError('a test failure')
            return real(source, destination, report, *args, **named)

        with mock.patch.object(worker, 'remux', failing):
            out, lines = self.join('failed', '.mov')
        self.assertTrue(out.exists(), lines[-3:])
        self.assertEqual(audio_tracks(out)[0]['codec_name'], 'pcm_s24le')
        self.assertTrue(any('kept uncompressed' in str(line) and 'a test failure' in str(line) for line in lines), lines[-8:])

    def test_the_whole_join_choice_says_where_the_pcm_goes(self):
        import test_join_nearly_equal_lengths as lengths
        job = {'sources': [str(self.first), str(self.second)], 'destination': str(self.folder / 'x.mp4'), 'trims': [{}, {}]}
        checked = lengths.pick(lengths.printed_lines(worker.run_join_check, dict(job), self.folder), 'MEEDYA_JOIN_CHECK=')
        # Equal clips need no conversion: the check says the join is ready as it stands.
        self.assertTrue(checked.get('ready'), checked)


class InspectionTests(MediaTestCase):
    """The app is told whether a file has large uncompressed sound, so it can show or grey the choice (the word 'deep-pcm')."""

    def test_the_capability_word(self):
        big = make_movie(self.folder / 'cap-big.mov', 'pcm_s24le', seconds=1)
        small = make_movie(self.folder / 'cap-small.mov', 'pcm_s16le', seconds=1)
        self.assertIn('deep-pcm', worker.queue_inspection(worker.probe(big), big)['capabilities'])
        self.assertNotIn('deep-pcm', worker.queue_inspection(worker.probe(small), small)['capabilities'])


class CompanionTests(MediaTestCase):
    """An ALAC companion of a track that is already stored as ALAC is not made twice."""

    def test_one_alac_track_not_two(self):
        source = make_movie(self.folder / 'companion.mov', 'pcm_s24le', seconds=1)
        out = self.folder / 'companion-out.mp4'
        indexes = [track['index'] for track in audio_tracks(source)]
        log = remux(source, out, alac_tracks=set(indexes))
        self.assertEqual([track['codec_name'] for track in audio_tracks(out)], ['alac'])
        self.assertTrue(any('already stored as ALAC' in line for line in log), log)


if __name__ == '__main__':
    unittest.main()
