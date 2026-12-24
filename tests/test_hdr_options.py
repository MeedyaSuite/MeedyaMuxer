# Source checks of the adaptive HDR section (D-549, D-552): one Add Dolby Vision switch, options hidden when they cannot apply.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The file-kind table itself is run by tests/option_rules_check.swift (see test_option_rules.py). These checks keep the screen and
the job on the one adaptive path: the two old source-specific switches are gone, HDRShown decides what is shown, the job carries
the worker's three Dolby Vision sources and the measured HDR10+ key, and the docs describe the section."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from swift_source import app_source

APP = app_source() + '\n' + (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


# The adaptive HDR section.
class AdaptiveHDR(unittest.TestCase):
    # Scenario: the two old switches are gone and the one add switch is used everywhere. A failure means the old pair could return.
    def test_one_add_switch_replaces_the_two(self):
        for old in ('dolbyVisionFromHDR10Plus', 'dolbyVisionFromHDR10', 'Add Dolby Vision 8.1 from HDR10+', 'Add Dolby Vision 8.1 from HDR10"', 'showsApplicableChecksOnly'):
            self.assertNotIn(old, APP, old)
        self.assertIn('var addDolbyVision = false', APP)
        self.assertIn('HDRShown.of(facts, everyTrack: everyTrack)', APP)

    # Scenario: the labels are exactly the owner's (D-549), with no "scene data" in the HDR10+ label.
    def test_labels(self):
        hdr = (ROOT / 'src' / 'apple' / 'HDROptions.swift').read_text(encoding='utf-8')
        for label in ('Add Dolby Vision 8.1 (from HDR10+)', 'Add Dolby Vision 8.1 (from HDR10)', 'Add Dolby Vision 8.4 (from HLG)',
                      'Add Dolby Vision (8.1 or 8.4, to suit each file)', 'Keep HDR10 Base', 'Keep HLG Base', 'Keep SDR Base'):
            self.assertIn(label, hdr, label)
        self.assertNotIn('scene data', hdr)
        self.assertIn('This video is not HDR.', APP)
        self.assertIn('Kept as it is. ', APP)

    # Scenario: the job carries the HLG source and the measured HDR10+ key, written for every track.
    def test_the_job_carries_hlg_and_measured_hdr10plus(self):
        self.assertIn('let add_hdr10plus: Bool', APP)
        self.assertIn('"dv84-from-hlg": "hlg"', APP)
        self.assertIn('DV 8.4 from HLG', APP)

    # Scenario: the guide describes the section.
    def test_guide(self):
        for words in ('ONE **Add Dolby Vision** switch', 'Add Dolby Vision 8.4 (from HLG)', 'This video is not HDR.', 'Kept as it is'):
            self.assertIn(words, GUIDE, words)

    # Scenario: the new files are in the build list.
    def test_build_list(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('HDROptions.swift', build)


if __name__ == '__main__':
    unittest.main()
