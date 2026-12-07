# The bottom-right label shows the version and the build number (D-224); the build time stays for support.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A source check: the label is built from CFBundleVersion, not from the build time, and the build time is still
on the label's tooltip and in the Run Log and report version line."""
from pathlib import Path
import unittest

SRC = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


class Label(unittest.TestCase):
    def label_source(self):
        start = SRC.index('private let appVersion: String = {')
        return SRC[start:SRC.index('private let appBuildTime', start)]

    def test_the_label_uses_the_build_number_not_the_build_time(self):
        text = self.label_source()
        self.assertIn('CFBundleVersion', text)
        self.assertIn('v\\(version) · build \\(number)', text)
        self.assertNotIn('MacRemuxBuildID', text)

    def test_the_build_time_is_kept_for_support(self):
        self.assertIn('"MacRemuxBuildID"', SRC)
        self.assertIn('(built \\($0))', SRC)
        self.assertEqual(SRC.count('environment["MEEDYA_APP_VERSION"] = appVersionDetail'),
                         SRC.count('environment["MEEDYA_APP_VERSION"]'))
        self.assertIn('Text(appVersion)', SRC)
        self.assertIn('.help(appBuildTime', SRC)


if __name__ == '__main__':
    unittest.main()
