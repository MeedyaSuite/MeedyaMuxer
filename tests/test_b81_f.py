# Build 81 review minors (#494): damaged Info.plist, answer channel limited to --job and --join, season-0 fallback failure.
import os
import sys
import unittest
import xml.parsers.expat
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import remux_helper  # noqa: E402


class Minors(unittest.TestCase):
    def test_damaged_plist_gives_unknown_version(self):
        with mock.patch.dict(os.environ, {'MEEDYA_APP_VERSION': ''}), \
                mock.patch('plistlib.load', side_effect=xml.parsers.expat.ExpatError('bad')), \
                mock.patch('builtins.open', mock.mock_open(read_data=b'x')):
            self.assertEqual(remux_helper.app_version_line(), 'MeedyaMuxer (version unknown)')

    def test_answer_channel_only_for_job_and_join(self):
        text = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('request.first == "--job" || request.first == "--join"', text)
        self.assertIn('CatalogNeed.asksInApp(arguments: arguments)', text)

    def test_season_zero_failure_is_not_a_failed_search(self):
        text = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        at = text.index("library.tvdb_episodes(token, row['tvdb_id'], 0, number)")
        self.assertIn('except (OSError, ValueError, KeyError):', text[at:at + 200])


if __name__ == '__main__':
    unittest.main()
