# The bottom-right label shows the version and the build number (D-224); the build time stays for support.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A source check: the label is built from CFBundleVersion, not from the build time, and the build time is still
on the label's tooltip and in the Run Log and report version line."""
# Path builds the file name.
from pathlib import Path
# The test framework.
import unittest

# The app's Swift source as text; every check here is a text search (the app is not run).
SRC = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


# Protects (D-224): the version label at the bottom right shows the version and build number
# (taken from CFBundleVersion), while the build time stays available for support. A failure
# means the label shows a date or other made-up id instead of the build number, or support
# loses the build time. Pinned-text checks on Swift source.
class Label(unittest.TestCase):
    # Helper: the Swift source of the appVersion definition only, from its declaration up to
    # the appBuildTime declaration. Raises ValueError if either marker is renamed.
    def label_source(self):
        # Where the label's definition begins.
        start = SRC.index('private let appVersion: String = {')
        # Up to the next definition.
        return SRC[start:SRC.index('private let appBuildTime', start)]

    # Scenario: the label code reads CFBundleVersion, formats 'v<version> · build <number>' and
    # no longer uses MacRemuxBuildID. A failure means the displayed number is not the build number.
    def test_the_label_uses_the_build_number_not_the_build_time(self):
        # The label's source.
        text = self.label_source()
        # It reads the bundle's build number.
        self.assertIn('CFBundleVersion', text)
        # The display format (Swift string interpolation) is exactly this.
        self.assertIn('v\\(version) · build \\(number)', text)
        # The time-based build id is not used for the label.
        self.assertNotIn('MacRemuxBuildID', text)

    # Scenario: the build time is still read, shown on the tooltip, passed to the worker as
    # the version detail in every place the version is set, and the label text and tooltip exist.
    # A failure means support text loses the build time.
    def test_the_build_time_is_kept_for_support(self):
        # The build time key is still read somewhere in the app.
        self.assertIn('"MacRemuxBuildID"', SRC)
        # A '(built <time>)' text is formed from it.
        self.assertIn('(built \\($0))', SRC)
        # Every place that sets the worker's version variable must use appVersionDetail (which
        # carries the build time): count of those assignments...
        self.assertEqual(SRC.count('environment["MEEDYA_APP_VERSION"] = appVersionDetail'),
                         # ...must equal the count of all assignments, so none uses the plain label.
                         SRC.count('environment["MEEDYA_APP_VERSION"]'))
        # The label shows the appVersion text.
        self.assertIn('Text(appVersion)', SRC)
        # The tooltip shows the build time.
        self.assertIn('.help(appBuildTime', SRC)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
