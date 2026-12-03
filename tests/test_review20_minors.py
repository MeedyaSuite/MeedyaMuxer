# Review R20 minors: advice that cannot help is not given.
# Copyright © 2026 MWBM Partners. All rights reserved.
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import picture_shapes
import remux_helper as worker


class Advice(unittest.TestCase):
    def test_the_open_group_advice_is_h264_only_and_never_says_save_as_mkv(self):
        self.assertEqual(picture_shapes.open_gop_hint('hevc'), '')
        self.assertEqual(picture_shapes.open_gop_hint('mpeg2video'), '')
        hint = picture_shapes.open_gop_hint('h264')
        self.assertIn('closed groups of pictures', hint)
        self.assertNotIn('MKV', hint)

    def test_a_join_to_mkv_is_not_told_to_choose_mkv(self):
        self.assertNotIn('MKV', worker.JOIN_INVENTORY_ADVICE_FOR_MKV)
        self.assertIn('Choose MKV', worker.JOIN_INVENTORY_ADVICE)


if __name__ == '__main__':
    unittest.main()
