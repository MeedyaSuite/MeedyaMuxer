# Staging check of cut sections compares sound packet lengths, and the copy-unchanged run is skipped when it cannot pass (#468).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Made-up packet tables and stand-in tools only: no media files and no FFmpeg are needed."""
# Fraction gives exact times.
from fractions import Fraction
# Path builds file locations.
from pathlib import Path
# sys.path is edited below so src/ imports.
import sys
# unittest is the test framework.
import unittest
# patch replaces worker functions inside with-blocks.
from unittest.mock import patch

# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# remux_helper is the worker whose checks are under test.
import remux_helper as worker


# One made-up packet as read_clip_packets would give it.
def packet(pts, duration, padding=0):
    # The fields the staging check reads; the hash is the same for the source and the written packet.
    return {'pts': Fraction(pts), 'duration': Fraction(duration), 'hash': 'h', 'padding': padding, 'skip': 0, 'key': True}


# Protects the sound-length check of verify_staged_packets: a zero length written for a packet fails staging. Failure means a wrong length passes unseen.
class SoundLengthTests(unittest.TestCase):
    # Scenario: a table for one sound track, with the written copy's lengths changed. Input: the written lengths.
    def run_check(self, written, wanted=None, padding=(0, 0), sound=(0,)):
        # The source's packets: three of 20 ms, the last as given.
        wanted = wanted or [packet(0, '0.02'), packet('0.02', '0.02'), packet('0.04', '0.02', padding[0])]
        # The written file's packets, one per source packet, with the lengths given.
        table = {0: [packet(pts, length, padding[1] if number == 2 else 0)
                     for number, (pts, length) in enumerate(zip(('0', '0.02', '0.04'), written))]}
        # Run the check on the made-up table.
        worker.verify_staged_packets({0: wanted}, 'unused', {0: 0}, table, sound=sound)

    # Scenario: the same lengths. Failure means a good section is refused.
    def test_equal_lengths_pass(self):
        # No error.
        self.run_check(('0.02', '0.02', '0.02'))

    # Scenario: a length of zero in the middle. Failure means MKVToolNix 104's fault passes staging.
    def test_a_zero_length_fails(self):
        # The refusal names the length.
        with self.assertRaisesRegex(ValueError, 'length of a sound packet'):
            self.run_check(('0.02', '0', '0.02'))

    # Scenario: a length that is 5 ms off. Failure means a changed length passes.
    def test_a_changed_length_fails(self):
        # The refusal names the length.
        with self.assertRaisesRegex(ValueError, 'length of a sound packet'):
            self.run_check(('0.02', '0.025', '0.02'))

    # Scenario: a padded last packet stated longer by the writer (7 ms in the source, 20 ms written, measured with FFmpeg's cut). Failure means every cut that ends in padded sound is refused.
    def test_a_padded_last_packet_may_differ_but_not_be_zero(self):
        # Different but above zero: allowed.
        self.run_check(('0.02', '0.02', '0.02'), wanted=[packet(0, '0.02'), packet('0.02', '0.02'), packet('0.04', '0.007', 648)],
                       padding=(648, 648))
        # Zero: refused.
        with self.assertRaisesRegex(ValueError, 'length of a sound packet'):
            self.run_check(('0.02', '0.02', '0'), wanted=[packet(0, '0.02'), packet('0.02', '0.02'), packet('0.04', '0.007', 648)],
                           padding=(648, 648))

    # Scenario: the track is not named as sound (a subtitle). Failure means the length check reaches tracks it was not asked about.
    def test_other_tracks_are_not_compared_by_length(self):
        # No error although a length is zero.
        self.run_check(('0.02', '0', '0.02'), sound=())

    # Scenario: the source states no length (MPEG-TS style). Failure means such a source is refused.
    def test_a_source_without_lengths_is_not_compared(self):
        # No error.
        self.run_check(('0.02', '0', '0.02'), wanted=[packet(0, 0), packet('0.02', 0), packet('0.04', 0)])


# Protects copy_run_cannot_pass: the copy-unchanged run is skipped only for a cut Opus join, MKVToolNix 104 and a padded sound end before the last part. Failure means a good join is refused or a doomed run is made.
class SkipTests(unittest.TestCase):
    # Scenario helper: the answer for the given facts. Input: version, padding of the first part's last packet, whether Opus is cut.
    def answer(self, version=(104, 0), padding=648, cut=True):
        # The probes: one Opus sound track each.
        part = {'streams': [{'codec_type': 'audio', 'codec_name': 'opus', 'index': 1}]}
        # The clips' probes carry the cut fact.
        clip = {'opus_pre_roll': {1: 0.08}} if cut else {}
        # Stand-ins for the version and the padding reads.
        with patch.object(worker, 'mkv_tool_version', return_value=version), \
                patch.object(worker, 'last_end_padding', return_value=('opus', padding)):
            # Two parts, so the first has a join point after it.
            return worker.copy_run_cannot_pass('mkvmerge', [Path('a'), Path('b')], [part, part], [clip, clip])

    # Scenario: the measured case. Failure means the double write is made.
    def test_skipped_for_104_with_padded_sound(self):
        # True means skip.
        self.assertTrue(self.answer())

    # Scenario: no padding. Failure means a join that can pass is refused.
    def test_not_skipped_without_padding(self):
        # False means make the run.
        self.assertFalse(self.answer(padding=0))

    # Scenario: another MKVToolNix version. Failure means a fixed version is assumed broken.
    def test_not_skipped_for_other_versions(self):
        # Newer, older and unknown.
        for version in ((105, 0), (103, 0), None):
            # Name the case in a failure.
            with self.subTest(version=version):
                # False means make the run.
                self.assertFalse(self.answer(version=version))

    # Scenario: no Opus is cut. Failure means other joins lose their copy-unchanged run.
    def test_not_skipped_when_no_opus_is_cut(self):
        # False means make the run.
        self.assertFalse(self.answer(cut=False))


if __name__ == '__main__':
    unittest.main()
