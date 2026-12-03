# The app passes the web-optimised setting to every helper that can save a file (review problem 6).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is Swift and is not launched here, so this is a source-level contract: the chapter editor's helper launch
sets MEEDYA_WEB_OPTIMISED from the same setting as the main worker launch. The worker treats a missing value as on, so a
launch that forgot it would rewrite files with the setting off; what the worker then does with 0 is tested in
test_chapters_save_mp4.py."""
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import web_optimised

SETTING = re.compile(r'environment\["MEEDYA_WEB_OPTIMISED"\]\s*=\s*(?:RemuxSettings\.makesWebOptimised|WebOptimisedSetting\.isOn)'
                     r'\s*\?\s*"1"\s*:\s*"0"')


class WebOptimisedReachesTheWorkers(unittest.TestCase):
    def function_body(self, source, signature):
        start = source.index(signature)
        return source[start:start + 4000]

    def test_the_main_worker_launch_passes_the_setting(self):
        source = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertRegex(source, SETTING)

    def test_both_launches_read_the_one_setting(self):
        app = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('static var makesWebOptimised: Bool { WebOptimisedSetting.isOn }', app)
        self.assertIn('enum WebOptimisedSetting', (ROOT / 'src' / 'ChapterPictures.swift').read_text(encoding='utf-8'))

    def test_the_chapter_helper_launch_passes_the_setting_before_it_starts_the_process(self):
        source = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        body = self.function_body(source, 'static func reply(script: URL, mode: String')
        match = SETTING.search(body)
        self.assertIsNotNone(match, 'ChapterWorker.reply does not pass MEEDYA_WEB_OPTIMISED')
        self.assertLess(match.start(), body.index('worker.environment = environment'))
        self.assertLess(body.index('worker.environment = environment'), body.index('worker.run()'))

    def test_the_worker_reads_the_value_and_a_missing_value_means_on(self):
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '0'}):
            self.assertFalse(web_optimised.enabled())
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}):
            self.assertTrue(web_optimised.enabled())
        with patch.dict(os.environ):
            os.environ.pop('MEEDYA_WEB_OPTIMISED', None)
            self.assertTrue(web_optimised.enabled())


if __name__ == '__main__':
    unittest.main()
