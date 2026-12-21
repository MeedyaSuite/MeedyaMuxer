# Tests for the central "what each join target carries" table and its gate (#661, D-485 to D-488, plan stage 1).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The gate only decides; these tests feed it probed-track dicts and frame settings and check the plain reasons and the
listed losses. One test checks the table's speaker lists against the real FFmpeg encoders when FFmpeg is installed."""
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import audio_reencode as reencode


def track(**changes):
    """A probed Dolby Digital 5.1(side) track at 48 kHz with the given differences."""
    return dict({'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1(side)', 'sample_rate': '48000'}, **changes)


# Settings a plain Dolby Digital 5.1 track states: ordinary dialogue level and -3 dB downmix levels, nothing special.
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106', 'copyright': 0}


class GateTests(unittest.TestCase):
    def test_every_target_in_the_table_has_every_feature(self):
        for target, entry in reencode.JOIN_TARGET_CARRIES.items():
            self.assertEqual(set(entry['carries']), set(reencode.UNIQUE_FEATURES), target)

    def test_plain_dolby_to_dts_is_allowed_with_listed_losses(self):
        result = reencode.join_target_gate(track(), PLAIN, 'dts')
        self.assertTrue(result['allowed'], result['reasons'])
        self.assertEqual([item['heading'] for item in result['losses']],
                         ['Re-encoded', 'Dynamic range compression values'])

    def test_dolby_to_dolby_and_lossless_targets(self):
        for target in ('ac3', 'eac3', 'flac', 'pcm_s24le'):
            self.assertTrue(reencode.join_target_gate(track(), PLAIN, target)['allowed'], target)
        lossless = reencode.join_target_gate(track(), PLAIN, 'flac')
        self.assertNotIn('Re-encoded', [item['heading'] for item in lossless['losses']])

    def test_unknown_target_is_refused(self):
        result = reencode.join_target_gate(track(), PLAIN, 'mp3')
        self.assertFalse(result['allowed'])
        self.assertTrue(result['reasons'])

    def test_spatial_sound_is_refused_for_every_target(self):
        for profile in ('Dolby Digital Plus + Dolby Atmos', 'DTS:X', 'DTS-UHD P2'):
            for target in reencode.JOIN_TARGET_CARRIES:
                result = reencode.join_target_gate(track(profile=profile), PLAIN, target)
                self.assertFalse(result['allowed'], (profile, target))
                self.assertIn('spatial or object sound', result['reasons'][0])
        self.assertFalse(reencode.join_target_gate(track(codec_name='iamf'), {}, 'flac')['allowed'])

    def test_dialogue_level_blocks_dts_but_is_a_listed_loss_for_uncompressed_targets(self):
        settings = dict(PLAIN, dialnorm=-27)
        self.assertTrue(reencode.join_target_gate(track(), settings, 'ac3')['allowed'])
        result = reencode.join_target_gate(track(), settings, 'dts')
        self.assertFalse(result['allowed'])
        self.assertIn('dialogue level (-27 dB)', result['reasons'][0])
        for target in ('flac', 'pcm_s16le'):
            result = reencode.join_target_gate(track(), settings, target)
            self.assertTrue(result['allowed'], target)
            self.assertEqual(result['reasons'], [])
            self.assertIn('Dialogue level', [item['heading'] for item in result['losses']])

    def test_uncompressed_targets_list_every_lost_label_but_still_refuse_spatial(self):
        settings = dict(PLAIN, dsur_mode=2, surround_mixlev='0.500000', copyright=1)
        result = reencode.join_target_gate(track(), settings, 'pcm_s24le')
        self.assertTrue(result['allowed'], result['reasons'])
        headings = [item['heading'] for item in result['losses']]
        for heading in ('Dolby Surround mark', 'Downmix levels', 'Service type, mixing level, room type or copyright mark'):
            self.assertIn(heading, headings)
        self.assertFalse(reencode.join_target_gate(track(profile='Dolby Atmos'), settings, 'pcm_s24le')['allowed'])

    def test_marks_block_dts_but_dolby_keeps_them(self):
        for key, value, words in (('dsur_mode', 2, 'Dolby Surround'), ('dheadphone_mode', 2, 'Headphone'),
                                  ('dsurex_mode', 2, 'Surround EX'), ('es_matrix', True, 'DTS-ES')):
            settings = dict(PLAIN, **{key: value})
            self.assertTrue(reencode.join_target_gate(track(), settings, 'eac3')['allowed'], key)
            result = reencode.join_target_gate(track(), settings, 'dts')
            self.assertFalse(result['allowed'], key)
            self.assertIn(words, ' '.join(result['reasons']))

    def test_downmix_and_extra_details(self):
        self.assertFalse(reencode.join_target_gate(track(), dict(PLAIN, surround_mixlev='0.500000'), 'dts')['allowed'])
        self.assertFalse(reencode.join_target_gate(track(), dict(PLAIN, dmix_mode=2), 'dts')['allowed'])
        self.assertTrue(reencode.join_target_gate(track(), dict(PLAIN, surround_mixlev='0.500000'), 'ac3')['allowed'])
        for key, value in (('audio_service_type', 3), ('mixing_level', 90), ('room_type', 1), ('copyright', 1)):
            self.assertFalse(reencode.join_target_gate(track(), dict(PLAIN, **{key: value}), 'dts')['allowed'], key)
            self.assertTrue(reencode.join_target_gate(track(), dict(PLAIN, **{key: value}), 'ac3')['allowed'], key)

    def test_night_mode_alone_never_blocks(self):
        # The reader has no key for it: an ordinary track with dynamic range values is simply allowed, loss listed.
        result = reencode.join_target_gate(track(), PLAIN, 'dts')
        self.assertTrue(result['allowed'])
        self.assertIn('Night mode', ' '.join(item['effect'] for item in result['losses']))

    def test_layout_and_rate_limits(self):
        back = reencode.join_target_gate(track(channel_layout='5.1'), PLAIN, 'dts')
        self.assertFalse(back['allowed'])
        self.assertIn('speaker arrangement', back['reasons'][0])
        self.assertFalse(reencode.join_target_gate(track(channels=8, channel_layout='7.1'), PLAIN, 'ac3')['allowed'])
        self.assertTrue(reencode.join_target_gate(track(channels=8, channel_layout='7.1'), {}, 'flac')['allowed'])
        self.assertFalse(reencode.join_target_gate(track(sample_rate='96000'), PLAIN, 'dts')['allowed'])
        self.assertTrue(reencode.join_target_gate(track(sample_rate='96000'), PLAIN, 'flac')['allowed'])
        stereo = track(channels=2, channel_layout=None)
        self.assertTrue(reencode.join_target_gate(stereo, {}, 'dts')['allowed'])

    def test_several_reasons_are_all_given(self):
        result = reencode.join_target_gate(track(channel_layout='5.1'), dict(PLAIN, dialnorm=-27, dsurex_mode=2), 'dts')
        self.assertEqual(len(result['reasons']), 3)

    def test_lossless_source_has_no_second_compression_loss(self):
        result = reencode.join_target_gate(track(codec_name='flac'), {}, 'dts')
        self.assertTrue(result['allowed'])
        self.assertEqual(result['losses'], [])

    def test_unique_features_reads_what_the_readers_state(self):
        self.assertEqual(reencode.unique_features(PLAIN), {})
        self.assertEqual(reencode.unique_features({'lt_rt': True}).keys(), {'surround_mark'})


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg is not installed')
class TableMatchesEncoderTests(unittest.TestCase):
    def layouts(self, encoder):
        """The speaker arrangements FFmpeg says an encoder takes."""
        text = subprocess.run([shutil.which('ffmpeg'), '-hide_banner', '-h', f'encoder={encoder}'],
                              capture_output=True, text=True).stdout
        line = next((l for l in text.splitlines() if 'Supported channel layouts' in l), '')
        return set(line.split(':', 1)[1].split()) if line else None

    def test_dts_layouts_match_the_encoder(self):
        found = self.layouts('dca')
        if found is None:
            self.skipTest('this FFmpeg has no DTS encoder')
        self.assertEqual(found, set(reencode.JOIN_TARGET_CARRIES['dts']['layouts']))

    def test_dolby_layouts_are_taken_by_the_encoder(self):
        found = self.layouts('ac3')
        # The encoder also lists unnamed layouts ('2 channels (FC+LFE)'), which the table leaves out on purpose.
        self.assertTrue(set(reencode.JOIN_TARGET_CARRIES['ac3']['layouts']) <= found)


if __name__ == '__main__':
    unittest.main()
