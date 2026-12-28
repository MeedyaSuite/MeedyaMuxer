# Tests for FFmpeg's built-in AAC encoder as the LAST resort after FDK and Apple's (D-593): the order tried, the arguments
# it gets, the one-time retry when Apple's encoder fails, and the Run Log sentence. No real ffmpeg is needed: the encoder
# lookups are replaced by fakes.
import os
import sys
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
        new, swapped = rh.native_aac_retry(command, 'Error while opening encoder for output stream #0:2', {2: 2})
        self.assertEqual(new, ['ffmpeg', '-c:2', 'aac', '-aac_coder:2', 'twoloop', '-b:2', '128k'])

    # Scenario: a full disk, or a command with no Apple AAC track, is never retried.
    def test_retry_refused_when_not_apple_encoder(self):
        apple = ['ffmpeg', '-c:1', 'aac_at', '-aac_at_mode:1', 'vbr', '-q:1', '4']
        self.assertIsNone(rh.native_aac_retry(apple, 'No space left on device', {1: 2}))
        self.assertIsNone(rh.native_aac_retry(['ffmpeg', '-c:1', 'libfdk_aac'], 'aac_at failed', {1: 2}))

    # Scenario: the sentence the Run Log gets is the plain one the owner asked for.
    def test_log_wording(self):
        self.assertEqual(rh.APPLE_AAC_FAILED_LINE, "Apple's AAC encoder failed, FFmpeg's built-in encoder was used instead.")


if __name__ == '__main__':
    unittest.main()
