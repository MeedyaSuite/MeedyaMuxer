# Tests for FFmpeg's built-in AAC encoder as the LAST resort after FDK and Apple's (D-593): the order tried, the arguments
# it gets, the one-time retry when Apple's encoder fails, and the Run Log sentence. No real ffmpeg is needed: the encoder
# lookups are replaced by fakes. The last section runs REAL encodes with the Plus FFmpeg (D-499) through small wrapper
# programs that hide or break Apple's encoder.
import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

# src/ first on the import path so the module under test loads.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

import remux_helper as rh


# Builds fake lookups for a pretend ffmpeg that has only the named encoders. Input: the set of encoder names that exist.
# Returns the two replacements (encoder_layouts, probe) for the real functions.
def fake_encoders(present):
    # Like encoder_layouts: raises when the encoder is missing, otherwise lists stereo (the built-in one lists none).
    def layouts(encoder, ffmpeg=None):
        if encoder not in present:
            raise RuntimeError(f'The current FFmpeg build does not provide the {encoder} encoder.')
        return set() if encoder == 'aac' else {'mono', 'stereo', '5.1'}
    # Like highest_aac_rate: a test encode that works for any present encoder.
    def probe(ffmpeg, encoder, maximum, layout, sample_format, mode):
        return 48000
    return layouts, probe


class AacLastResortTests(unittest.TestCase):
    # Scenario: clear the cached lookups so each test starts clean.
    def setUp(self):
        rh.available_aac_encoder.cache_clear()
        self.addCleanup(rh.available_aac_encoder.cache_clear)

    # Runs available_aac_encoder against a pretend ffmpeg that has `present` encoders. Returns the chosen encoder name.
    def choose(self, present, preferred='libfdk_aac'):
        layouts, probe = fake_encoders(present)
        with unittest.mock.patch.object(rh, 'encoder_layouts', layouts), \
                unittest.mock.patch.object(rh, 'highest_aac_rate', probe), \
                unittest.mock.patch.object(rh, 'tool', lambda name: '/fake/ffmpeg'), \
                unittest.mock.patch.object(rh, 'fdk_ffmpeg', lambda: '/fake/ffmpeg-fdk'):
            return rh.available_aac_encoder(preferred, '3')

    # Scenario: FDK is present, so it is used first.
    def test_fdk_first(self):
        self.assertEqual(self.choose({'libfdk_aac', 'aac_at', 'aac'})[1], 'libfdk_aac')

    # Scenario: no FDK but Apple's is present: Apple's, never the built-in one.
    def test_apple_before_builtin(self):
        self.assertEqual(self.choose({'aac_at', 'aac'})[1], 'aac_at')

    # Scenario: Apple's preferred and present, built-in also present: Apple's.
    def test_apple_preferred_stays_ahead_of_builtin(self):
        self.assertEqual(self.choose({'aac_at', 'aac'}, 'aac_at')[1], 'aac_at')

    # Scenario: neither FDK nor Apple's: the built-in encoder is the last resort, with its tested layouts.
    def test_builtin_when_neither(self):
        ffmpeg, encoder, layouts = self.choose({'aac'})
        self.assertEqual(encoder, 'aac')
        self.assertEqual(layouts, rh.NATIVE_AAC_LAYOUTS)
        self.assertIn('stereo', layouts)

    # Scenario: an ffmpeg with no AAC encoder at all still fails plainly, naming all three.
    def test_none_at_all(self):
        with self.assertRaises(RuntimeError) as caught:
            self.choose(set())
        for name in ('Fraunhofer FDK AAC', 'Apple AudioToolbox AAC', 'FFmpeg built-in AAC'):
            self.assertIn(name, str(caught.exception))

    # Scenario: the built-in encoder has a display name and is the last in the order.
    def test_names_and_order(self):
        self.assertEqual(list(rh.AAC_ENCODER_NAMES), ['libfdk_aac', 'aac_at', 'aac'])
        self.assertEqual(rh.AAC_ENCODER_NAMES['aac'], 'FFmpeg built-in AAC')

    # Scenario: the built-in encoder gets a fixed rate per channel for each level, the two-loop coder, never -q or -vbr.
    def test_builtin_arguments(self):
        for level, rate in rh.FDK_RATE_PER_CHANNEL.items():
            self.assertEqual(rh.aac_encoder_args('aac', 'a', level, 2),
                             ('-c:a', 'aac', '-aac_coder:a', 'twoloop', '-b:a', f'{rate * 2}k'))
        args = rh.aac_encoder_args('aac', '3', '3', 6)
        self.assertEqual(args[-1], '312k')
        self.assertNotIn('-q:3', args)
        self.assertNotIn('-vbr:3', args)

    # Scenario: the other two encoders' arguments are unchanged by the new channel count.
    def test_other_arguments_unchanged(self):
        self.assertEqual(rh.aac_encoder_args('aac_at', 'a', '3', 6), ('-c:a', 'aac_at', '-aac_at_mode:a', 'vbr', '-q:a', '4'))
        self.assertEqual(rh.aac_encoder_args('libfdk_aac', 'a', '3', 6),
                         ('-c:a', 'libfdk_aac', '-profile:a', 'aac_low', '-vbr:a', '3'))

    # Scenario: each encoder's lead-in is the measured one.
    def test_priming(self):
        self.assertEqual([rh.aac_priming_samples(name) for name in ('libfdk_aac', 'aac_at', 'aac')], [2048, 2112, 1024])

    # Scenario: the Run Log line for a built-in copy names the encoder and level.
    def test_run_log_line(self):
        self.assertEqual(rh.aac_copy_log_line('aac', '3'),
                         'AAC copy: FFmpeg built-in AAC at a fixed rate of 52 kbit/s per channel, matching FDK level 3')

    # Scenario: a failed Apple encode of a true-VBR track is rewritten for the built-in encoder, sized by channels.
    def test_retry_vbr_track(self):
        command = ['ffmpeg', '-i', 'a.mov', '-c:0', 'copy', '-c:1', 'aac_at', '-aac_at_mode:1', 'vbr', '-q:1', '4', '-f', 'mp4']
        new, swapped = rh.native_aac_retry(command, '[aac_at @ 0x1] AudioToolbox error', {1: 6})
        self.assertEqual(swapped, {1})
        self.assertEqual(new, ['ffmpeg', '-i', 'a.mov', '-c:0', 'copy', '-c:1', 'aac', '-aac_coder:1', 'twoloop',
                               '-b:1', '312k', '-f', 'mp4'])

    # Scenario: a track with a chosen rate keeps that rate and drops only Apple's options.
    def test_retry_chosen_rate_track(self):
        command = ['ffmpeg', '-c:2', 'aac_at', '-aac_at_mode:2', 'cvbr', '-b:2', '128k']
        new, swapped = rh.native_aac_retry(command, '[aost#0:2/aac_at @ 0x1] Error while opening encoder for output stream #0:2', {2: 2})
        self.assertEqual(new, ['ffmpeg', '-c:2', 'aac', '-aac_coder:2', 'twoloop', '-b:2', '128k'])

    # Scenario: a full disk, or a command with no Apple AAC track, is never retried.
    def test_retry_refused_when_not_apple_encoder(self):
        apple = ['ffmpeg', '-c:1', 'aac_at', '-aac_at_mode:1', 'vbr', '-q:1', '4']
        self.assertIsNone(rh.native_aac_retry(apple, 'No space left on device', {1: 2}))
        self.assertIsNone(rh.native_aac_retry(['ffmpeg', '-c:1', 'libfdk_aac'], 'aac_at failed', {1: 2}))

    # Scenario: the REAL full-disk text of build 112 names the stream 'aost#0:2/aac_at'; it must not trigger a retry.
    def test_full_disk_text_is_not_retried(self):
        apple = ['ffmpeg', '-c:2', 'aac_at', '-aac_at_mode:2', 'vbr', '-q:2', '4']
        real = ('[aost#0:2/aac_at @ 0x600001234] Error submitting a packet to the muxer: No space left on device\n'
                '[out#0/mp4 @ 0x6000012] Error muxing a packet\nConversion failed!')
        self.assertIsNone(rh.native_aac_retry(apple, real, {2: 6}))
        for text in ('Error writing trailer: Input/output error', 'Permission denied', 'Error during demuxing'):
            self.assertIsNone(rh.native_aac_retry(apple, '[aac_at @ 0x1] ' + text, {2: 2}), text)

    # Scenario: an E-AC-3 opening failure in a command that also has an Apple AAC track does not blame Apple.
    def test_other_encoder_opening_error_is_not_retried(self):
        command = ['ffmpeg', '-c:1', 'eac3', '-c:2', 'aac_at', '-aac_at_mode:2', 'vbr', '-q:2', '4']
        text = '[aost#0:1/eac3 @ 0x1] Error while opening encoder for output stream #0:1 - maybe incorrect parameters'
        self.assertIsNone(rh.native_aac_retry(command, text, {2: 2}))
        # The same opening failure on Apple's own stream, or a line owned by Apple's encoder, is retried.
        self.assertIsNotNone(rh.native_aac_retry(command, text.replace('eac3', 'aac_at'), {2: 2}))
        self.assertIsNotNone(rh.native_aac_retry(command, '[aac_at @ 0x1] could not start', {2: 2}))

    # Scenario: FFmpeg's built-in encoder only takes 'fltp'; the probe, the plan and the retry all use it.
    def test_builtin_encoder_gets_fltp(self):
        self.assertEqual(rh.aac_sample_format('aac', 's16'), 'fltp')
        self.assertEqual(rh.aac_sample_format('aac', 'u8'), 'fltp')
        self.assertEqual(rh.aac_sample_format('aac_at', 's16'), 's16')
        command = ['ffmpeg', '-c:1', 'aac_at', '-aac_at_mode:1', 'vbr', '-q:1', '4', '-ar:1', '48000', '-sample_fmt:1', 's16']
        new, _ = rh.native_aac_retry(command, '[aac_at @ 0x1] failed', {1: 2})
        self.assertEqual(new[new.index('-sample_fmt:1') + 1], 'fltp')
        with unittest.mock.patch.object(rh, 'selected_aac_encoder', lambda: ('/f', 'aac', set(rh.NATIVE_AAC_LAYOUTS))), \
                unittest.mock.patch.object(rh, 'aac_rate', lambda rate, layout, fmt: rate):
            plan, reason = rh.companion_parameters(
                {'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1(side)', 'sample_rate': '48000',
                 'sample_fmt': 'fltp'}, 'aac', set(rh.NATIVE_AAC_LAYOUTS))
        self.assertEqual(plan['sample_format'], 'fltp')
        # The layout is renamed to what the file reads back as, so the layout check agrees.
        self.assertEqual(plan['layout'], '5.1')

    # Scenario: the sentence the Run Log gets is the plain one the owner asked for.
    def test_log_wording(self):
        self.assertEqual(rh.APPLE_AAC_FAILED_LINE, "Apple's AAC encoder failed, FFmpeg's built-in encoder was used instead.")


# The Plus FFmpeg of the internal test build: it has every encoder, so the tests run against it (D-499).
MAIN = Path(os.environ.get('MEEDYA_TEST_BUILD', '/Users/lance.manasse/Projects/Coding & Development/Source Code/MWBM Partners Ltd/'
                           'GitHub/MeedyaSuite/MacRemuxHelper/build/test/MeedyaMuxerPlus.app/Contents/MacOS'))
REAL_FFMPEG, REAL_FFPROBE = MAIN / 'ffmpeg-fdk', MAIN / 'ffprobe-fdk'

# The wrapper program put in front of the real ffmpeg. Mode 'missing': Apple's and Fraunhofer's encoders are hidden from
# '-encoders' and refused. Mode 'fail-once': Apple's encode (the real job, which has '-progress') fails once with the real
# FFmpeg error text and a marker file is written, so the second run is let through.
WRAPPER = '''#!/usr/bin/python3
import os, sys
real, mode, marker = sys.argv[0] + '.real', open(sys.argv[0] + '.mode').read().strip(), sys.argv[0] + '.marker'
args = sys.argv[1:]
if mode == 'missing' and ('aac_at' in args or 'libfdk_aac' in args or any(a.startswith('encoder=') and a.split('=')[1] in ('aac_at', 'libfdk_aac') for a in args)):
    sys.stderr.write('Unknown encoder\\n'); sys.exit(1)
if mode == 'fail-once' and 'aac_at' in args and '-progress' in args and not os.path.exists(marker):
    open(marker, 'w').close()
    sys.stderr.write('[aost#0:2/aac_at @ 0x6000] Error while opening encoder - maybe incorrect parameters such as bit_rate\\n[aac_at @ 0x6000] AudioToolbox failed\\nConversion failed!\\n'); sys.exit(234)
if mode == 'disk-full' and 'aac_at' in args and '-progress' in args:
    sys.stderr.write('[aost#0:2/aac_at @ 0x6000] Error submitting a packet to the muxer: No space left on device\\n'); sys.exit(234)
if mode == 'missing' and '-encoders' in args:
    out = os.popen(' '.join(["'%s'" % a for a in [real] + args])).read()
    sys.stdout.write(''.join(l + '\\n' for l in out.splitlines() if ' aac_at ' not in l and ' libfdk_aac ' not in l))
    sys.exit(0)
os.execv(real, [real] + args)
'''


# Makes a folder for MEEDYA_FFMPEG_DIR holding the wrapper as ffmpeg and the real ffprobe. Inputs: folder, mode. No return.
def make_wrapped_ffmpeg(folder, mode):
    wrapper = Path(folder) / 'ffmpeg'
    wrapper.write_text(WRAPPER)
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    (Path(folder) / 'ffmpeg.real').symlink_to(REAL_FFMPEG)
    (Path(folder) / 'ffmpeg.mode').write_text(mode)
    (Path(folder) / 'ffprobe').symlink_to(REAL_FFPROBE)


# Real encodes through the whole job with the Plus FFmpeg. The Plus build is required: a missing one FAILS (not skips),
# because the project rule is that these tests run against it.
class RealEncodeTests(unittest.TestCase):
    # Scenario: the Plus FFmpeg of the test build must exist.
    def test_plus_ffmpeg_present(self):
        self.assertTrue(REAL_FFMPEG.is_file() and REAL_FFPROBE.is_file(),
                        f'The Plus FFmpeg is missing at {MAIN}; the real-encode tests need it (D-499).')

    # Runs one AAC-companion job on a source of the given layout with the wrapper in `mode`. Returns the output's audio
    # streams and the Run Log lines.
    def job(self, layout, mode):
        with tempfile.TemporaryDirectory(prefix='d593-') as folder:
            root = Path(folder)
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            make_wrapped_ffmpeg(bin_dir, mode)
            source = root / 'in.mkv'
            channels = {'stereo': 2, '5.1(side)': 6}[layout]
            subprocess.run([str(REAL_FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=25:duration=2',
                            '-f', 'lavfi', '-i', f'anoisesrc=c=pink:r=48000:d=2,aformat=channel_layouts={layout}',
                            '-c:v', 'mpeg4', '-c:a', 'ac3', '-b:a', '448k', str(source)], check=True)
            output = root / 'out.mp4'
            lines = []
            job = {'source': str(source), 'destination': str(output), 'subtitles': False, 'aac': True,
                   'audio_changes': True, 'titles': []}
            with unittest.mock.patch.dict(os.environ, {'MEEDYA_FFMPEG_DIR': str(bin_dir), 'MEEDYA_AAC_ENCODER': 'aac_at'}):
                rh.available_aac_encoder.cache_clear()
                try:
                    # Collect the Run Log lines and the failure reason, and keep the protocol lines off the test output.
                    with unittest.mock.patch.object(rh, 'progress', lambda text, *a, **k: lines.append(str(text))), \
                            unittest.mock.patch.object(rh, 'report_failure', lambda stage, error: lines.append(f'FAILED: {error}')), \
                            contextlib.redirect_stdout(io.StringIO()):
                        try:
                            rh.run_native_job(job, batch=True)
                        # The job reports its failure and exits; the reason is in `lines`.
                        except SystemExit:
                            pass
                finally:
                    rh.available_aac_encoder.cache_clear()
            if not output.exists():
                return None, None, lines
            probe = subprocess.run([str(REAL_FFPROBE), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(output)],
                                   capture_output=True, text=True, check=True).stdout
            import json
            data = json.loads(probe)
            audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
            self.assertEqual(channels, audio[0]["channels"])
            return audio, float(data['format']['duration']), lines

    # Scenario: Apple's encoder is absent: stereo and 5.1(side) AAC companions are still made by the built-in encoder.
    def test_apple_missing_makes_builtin_companions(self):
        for layout in ('stereo', '5.1(side)'):
            with self.subTest(layout=layout):
                audio, duration, lines = self.job(layout, 'missing')
                self.assertEqual([s['codec_name'] for s in audio], ['ac3', 'aac'])
                self.assertEqual(audio[1]['channels'], audio[0]['channels'])
                self.assertEqual(audio[1]['channel_layout'], 'stereo' if layout == 'stereo' else '5.1')
                self.assertAlmostEqual(duration, 2.0, delta=0.15)

    # Scenario: Apple's encode fails once with the real FFmpeg text: the retry with the built-in encoder succeeds.
    def test_retry_after_apple_failure_succeeds(self):
        for layout in ('stereo', '5.1(side)'):
            with self.subTest(layout=layout):
                audio, duration, lines = self.job(layout, 'fail-once')
                self.assertEqual([s['codec_name'] for s in audio], ['ac3', 'aac'])
                self.assertEqual(audio[1]['channels'], audio[0]['channels'])
                self.assertAlmostEqual(duration, 2.0, delta=0.15)
                self.assertIn(rh.APPLE_AAC_FAILED_LINE, lines)

    # Scenario: a full disk during the job is reported as a full disk and never retried.
    def test_full_disk_reports_the_real_reason(self):
        audio, duration, lines = self.job('stereo', 'disk-full')
        self.assertIsNone(audio)
        self.assertTrue(any(line.startswith('FAILED:') and 'No space left on device' in line for line in lines), lines)
        self.assertNotIn(rh.APPLE_AAC_FAILED_LINE, lines)


if __name__ == '__main__':
    unittest.main()
