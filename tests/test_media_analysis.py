# Exercise the whole-file figures shown on the Properties tab.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for whole-file media analysis. No media tools needed."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import media_analysis as analysis


def frame(bits):
    """Pad a string of bits into a Dolby frame header."""
    return int(bits.ljust(512, '0'), 2).to_bytes(64, 'big')


class BitRateTests(unittest.TestCase):
    def test_only_complete_stretches_count(self):
        timed = [(n * 0.5, 1000 if n < 2 else 500, 0.5) for n in range(5)]
        found = analysis.window_rates(timed, 1)
        self.assertEqual(found, [(16000.0, 0), (8000.0, 1)])
        self.assertEqual(analysis.window_rates(timed, 10), [])

    def test_gaps_and_overlaps(self):
        gaps, overlaps, typical = analysis.timing_breaks([(0, .04), (.04, .04), (.2, .04), (.21, .04), (.25, .04)])
        self.assertEqual((len(gaps), len(overlaps)), (1, 1))
        self.assertAlmostEqual(typical, .04)


class DolbyTests(unittest.TestCase):
    def test_compression_words(self):
        self.assertAlmostEqual(analysis.compr_decibels(0), -0.0, places=2)
        self.assertAlmostEqual(analysis.dynrng_decibels(0), 0.0, places=2)
        self.assertAlmostEqual(analysis.compr_decibels(0x80), -48.16, places=2)
        self.assertAlmostEqual(analysis.dynrng_decibels(0x80), -24.08, places=2)

    def test_reads_ac3_stereo_settings(self):
        # 48 kHz, 224 kb/s, bsid 8, stereo, dialnorm 27, compr present, then dynrng present in block 0.
        bits = ('0000101101110111' + '0' * 16 + '00' + '010110' + '01000' + '000' + '010' + '00' + '0' + '11011'
                + '1' + '00000000' + '0' + '0' + '00' + '0' + '0' + '0' + '00' + '00' + '1' + '00000000')
        found, length = analysis.read_dolby_frame(frame(bits))
        self.assertEqual((found['dialnorm'], found['kbps'], length), (-27, 224, 896))
        self.assertAlmostEqual(found['compr'], 0.0, places=2)
        self.assertAlmostEqual(found['dynrng'], 0.0, places=2)

    def test_rejects_other_data(self):
        self.assertIsNone(analysis.read_dolby_frame(bytes(64)))

    def test_reports_format_changes(self):
        base = {'format': 'AC-3', 'rate': 48000, 'mode': 2, 'lfe': 0, 'kbps': 224, 'dialnorm': -27, 'compr': None,
                'dynrng': 1.0}
        report = '\n'.join(analysis.dolby_report([(0, base), (1, dict(base, mode=7, lfe=1, kbps=448))]))
        self.assertIn('Format changes               : 1', report)
        self.assertIn('from 0:00:01.000: AC-3 3/2 + LFE', report)
        self.assertIn('compr (heavy compression)    : not present', report)


if __name__ == '__main__':
    unittest.main()
