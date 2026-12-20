"""Pins the Settings switch for cloud and network second-eye checks (D-298) between the Swift app and the Python worker.

The GUI cannot be clicked in a test, so this reads the Swift source text: the one environment key name must be the same in the
worker and the app, the setting must default to on, appear in Settings, and be passed at every worker launch that reads a file.
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src')
KEY = 'MEEDYA_CHECK_REMOTE_SECOND_VIEWS'


# Read a source file as text.
def read(name):
    with open(os.path.join(SRC, 'apple' if name.endswith('.swift') else 'engine', name), encoding='utf-8') as handle:
        return handle.read()


# Tests that the key name agrees between worker and app and that every launch passes it.
class RemoteSwitchWiring(unittest.TestCase):
    # The worker reads the same key the app sends.
    def test_worker_key_matches(self):
        sys.path.insert(0, os.path.join(SRC, 'engine'))
        import video_preservation
        self.assertEqual(video_preservation.REMOTE_CHECK_KEY, KEY)
        self.assertIn('"%s"' % KEY, read('ChapterPictures.swift'))

    # The setting type defaults to on and builds a "1"/"0" value.
    def test_setting_defaults_on(self):
        text = read('ChapterPictures.swift')
        self.assertIn('enum RemoteSecondViewSetting', text)
        self.assertIn('as? Bool ?? true', text.split('enum RemoteSecondViewSetting')[1].split('}')[0])
        self.assertIn('isOn ? "1" : "0"', text)

    # Settings shows the toggle with the owner's wording and a download warning.
    def test_settings_toggle(self):
        text = read('MacRemuxHelperApp.swift')
        self.assertIn('Toggle("Check cloud and network files for a missing second eye"', text)
        self.assertIn('may download it', text)
        self.assertIn('RemoteSecondViewSetting.key', text)

    # Every place that starts the worker on a file gives it the key.
    def test_every_launch_passes_key(self):
        app = read('MacRemuxHelperApp.swift')
        for flag in ('--auro-tracks', '--auro-detect', '--queue-inspect'):
            block = app.split('"%s"' % flag)[1][:1800]
            self.assertIn('RemoteSecondViewSetting', block, flag)
        self.assertIn('environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn', app)
        self.assertIn('RemoteSecondViewSetting', read('PropertiesReading.swift'))
        self.assertEqual(read('ChapterEditor.swift').count('RemoteSecondViewSetting.environmentKey'), 3)  # reply, stream and lines (disc listing) launches


if __name__ == '__main__':
    unittest.main()
