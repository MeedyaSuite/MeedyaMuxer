# Tests for the single AAC quality setting (D-384, #514): the level table, the arguments for each level and encoder, and
# the Run Log line. FDK is not installed on this Mac, so the FDK side is checked on the arguments only.
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

# src/ first on the import path so the module under test loads.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

import remux_helper as rh


class AacQualityTests(unittest.TestCase):
    # Scenario: the table has one Apple value per FDK level, from the measured rates, and a higher level never gives a
    # lower-quality (larger -q) Apple value.
    def test_table_shape(self):
        self.assertEqual(rh.APPLE_Q_FOR_FDK_LEVEL, {'1': 10, '2': 8, '3': 4, '4': 3, '5': 1})
        values = [rh.APPLE_Q_FOR_FDK_LEVEL[str(level)] for level in range(1, 6)]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertTrue(all(0 <= value <= 14 for value in values))
        self.assertEqual(sorted(rh.FDK_RATE_PER_CHANNEL), ['1', '2', '3', '4', '5'])

    # Scenario: Apple's arguments use true VBR at the matched value for every level.
    def test_apple_arguments_each_level(self):
        for level, q in rh.APPLE_Q_FOR_FDK_LEVEL.items():
            self.assertEqual(rh.aac_encoder_args('aac_at', 'a', level),
                             ('-c:a', 'aac_at', '-aac_at_mode:a', 'vbr', '-q:a', str(q)))

    # Scenario: FDK's arguments are true VBR at the level itself.
    def test_fdk_arguments_each_level(self):
        for level in '12345':
            self.assertEqual(rh.aac_encoder_args('libfdk_aac', '1', level),
                             ('-c:1', 'libfdk_aac', '-profile:1', 'aac_low', '-vbr:1', level))

    # Scenario: the setting is clamped, so a bad value reads as 3 and gives the level 3 Apple value.
    def test_bad_level_reads_as_three(self):
        with unittest.mock.patch.dict(os.environ, {'MEEDYA_FDK_VBR': '9'}):
            self.assertEqual(rh.fdk_vbr_mode(), '3')
        self.assertEqual(rh.aac_encoder_args('aac_at', 'a', '9')[-1], '4')

    # Scenario: the Run Log names the encoder and the level.
    def test_run_log_line(self):
        self.assertEqual(rh.aac_copy_log_line('libfdk_aac', '3'), 'AAC copy: FDK AAC-LC VBR level 3')
        self.assertEqual(rh.aac_copy_log_line('aac_at', '3'), 'AAC copy: Apple AAC at its level 4, matching FDK level 3')
        self.assertEqual(rh.aac_copy_log_line('aac_at', '5'), 'AAC copy: Apple AAC at its level 1, matching FDK level 5')


if __name__ == '__main__':
    unittest.main()
