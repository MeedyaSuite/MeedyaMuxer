# Proves the Run Log's first line always carries the build number, even when a launch path passes only the version.
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import remux_helper  # noqa: E402


class VersionLine(unittest.TestCase):
    # The chapter editor passes "v0.29.0" alone: the build must still be found in Info.plist.
    def test_version_without_build_gets_the_build_from_info_plist(self):
        info = {'CFBundleShortVersionString': '0.30.0', 'CFBundleVersion': '81'}
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v0.30.0', 'MEEDYA_APP_BUILD': ''}), \
                mock.patch('plistlib.load', return_value=info), mock.patch('builtins.open', mock.mock_open(read_data=b'')):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer v0.30.0 · build 81')

    # A version text that already carries the build is left alone.
    def test_version_with_build_is_kept(self):
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': 'v0.30.0 · build 81 (built 20261211-1)', 'MEEDYA_APP_BUILD': ''}):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer v0.30.0 · build 81 (built 20261211-1)')

    # With no environment the plist gives both.
    def test_no_environment_uses_the_plist(self):
        info = {'CFBundleShortVersionString': '0.30.0', 'CFBundleVersion': '81'}
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': '', 'MEEDYA_APP_BUILD': ''}), \
                mock.patch('plistlib.load', return_value=info), mock.patch('builtins.open', mock.mock_open(read_data=b'')):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer v0.30.0 · build 81')


if __name__ == '__main__':
    unittest.main()
