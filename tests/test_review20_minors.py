# Review R20 minors: advice that cannot help is not given.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Path builds file paths portably.
from pathlib import Path
# sys.path is edited below so project modules can be imported.
import sys
# unittest is the standard test framework.
import unittest

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Module under test: holds the open-GOP advice text.
import picture_shapes
# Module under test: holds the join advice constants.
import remux_helper as worker


# Protects review R20 minor items: advice must only be given when it can help. A hint that tells the user to
# save as MKV when they already chose MKV, or advice about closed GOPs for codecs where it does not apply, would be
# confusing noise.
class Advice(unittest.TestCase):
    # Scenario: ask for the open-GOP hint for HEVC, MPEG-2 and H.264. Expectation: empty for the first two (no advice),
    # and for H.264 it mentions closed groups of pictures but never says MKV. A failure means wrong-codec or circular advice.
    def test_the_open_group_advice_is_h264_only_and_never_says_save_as_mkv(self):
        # HEVC gets no hint.
        self.assertEqual(picture_shapes.open_gop_hint('hevc'), '')
        # MPEG-2 gets no hint.
        self.assertEqual(picture_shapes.open_gop_hint('mpeg2video'), '')
        # Only H.264 gets a hint; fetch it.
        hint = picture_shapes.open_gop_hint('h264')
        # The hint names the real remedy.
        self.assertIn('closed groups of pictures', hint)
        # The hint must not suggest MKV (see the join advice for that).
        self.assertNotIn('MKV', hint)

    # Scenario: inspect the two advice constants. Expectation: the MKV version never mentions MKV, the general one does.
    # A failure means a user already joining to MKV is told to choose MKV.
    def test_a_join_to_mkv_is_not_told_to_choose_mkv(self):
        # The advice used when MKV is already the output must not mention MKV.
        self.assertNotIn('MKV', worker.JOIN_INVENTORY_ADVICE_FOR_MKV)
        # The general advice still says to choose MKV.
        self.assertIn('Choose MKV', worker.JOIN_INVENTORY_ADVICE)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
