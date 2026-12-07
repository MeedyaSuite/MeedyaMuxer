# The app passes the web-optimised setting to every helper that can save a file (review problem 6).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is Swift and is not launched here, so this is a source-level contract: the chapter editor's helper launch
sets MEEDYA_WEB_OPTIMISED from the same setting as the main worker launch. The worker treats a missing value as on, so a
launch that forgot it would rewrite files with the setting off; what the worker then does with 0 is tested in
test_chapters_save_mp4.py."""
# os for the environment dictionary, Path for file paths, re for the pattern below, sys for the import path,
# patch.dict to change environment variables only for the length of one with-block.
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

# Repository root (one level above tests/).
ROOT = Path(__file__).resolve().parents[1]
# Put src/ first on the import path so the worker module web_optimised can be imported.
sys.path.insert(0, str(ROOT / 'src'))
import web_optimised

# Matches the Swift line that sets MEEDYA_WEB_OPTIMISED to "1" or "0" from the one shared setting (either the old
# RemuxSettings name or WebOptimisedSetting.isOn); \s* allows any spacing so reformatting the Swift does not break it.
SETTING = re.compile(r'environment\["MEEDYA_WEB_OPTIMISED"\]\s*=\s*(?:RemuxSettings\.makesWebOptimised|WebOptimisedSetting\.isOn)'
                     r'\s*\?\s*"1"\s*:\s*"0"')


# WebOptimisedReachesTheWorkers protects the web-optimised setting (saving MP4 with the index at the front) from
# being silently dropped on the way to a helper process. The app is Swift and cannot be launched in a test, so the
# class reads the Swift source for the launch code, and runs the Python worker's own reader of the value.
class WebOptimisedReachesTheWorkers(unittest.TestCase):
    # Helper (not a test): return up to 4000 characters of source from where a function signature starts, which is
    # enough to cover that function's body without parsing Swift.
    def function_body(self, source, signature):
        # Position of the signature text; ValueError here means the Swift function was renamed.
        start = source.index(signature)
        return source[start:start + 4000]

    def test_the_main_worker_launch_passes_the_setting(self):
        # Scenario: the main worker launch code in the app source. Failure means the main worker would start without
        # the setting and a user's "off" choice would be ignored (the worker treats a missing value as on).
        source = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertRegex(source, SETTING)

    # Scenario: check the app defines one shared reading of the setting and that the type it reads lives in
    # ChapterPictures.swift. Failure means the two launches could read different sources and disagree.
    def test_both_launches_read_the_one_setting(self):
        app = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('static var makesWebOptimised: Bool { WebOptimisedSetting.isOn }', app)
        self.assertIn('enum WebOptimisedSetting', (ROOT / 'src' / 'ChapterPictures.swift').read_text(encoding='utf-8'))

    # Scenario: look inside ChapterWorker.reply (the chapter editor's helper launch). The setting must be put in the
    # environment, the environment must be attached to the process, and only then may the process run. Failure means
    # the chapter editor's save would rewrite files with the setting ignored.
    def test_the_chapter_helper_launch_passes_the_setting_before_it_starts_the_process(self):
        source = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        # Text of the reply function (about 4000 characters from its signature).
        body = self.function_body(source, 'static func reply(script: URL, mode: String')
        # Find the line that sets the variable, or None if the launch forgot it.
        match = SETTING.search(body)
        # Fail with a message naming the function if the setting line is absent.
        self.assertIsNotNone(match, 'ChapterWorker.reply does not pass MEEDYA_WEB_OPTIMISED')
        # Order check 1: set the value before the environment is given to the process.
        self.assertLess(match.start(), body.index('worker.environment = environment'))
        # Order check 2: give the environment to the process before it is started (changes after run() have no effect).
        self.assertLess(body.index('worker.environment = environment'), body.index('worker.run()'))

    # Scenario: call web_optimised.enabled() with the variable set to 0, set to 1 and absent. Failure means the Python
    # side reads the value differently from what the Swift side sends, in particular that a missing value is no longer
    # treated as on, which would silently change how files are saved.
    def test_the_worker_reads_the_value_and_a_missing_value_means_on(self):
        # Temporary environment with the value "0": the worker must report web optimising as off.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '0'}):
            self.assertFalse(web_optimised.enabled())
        # Value "1": on.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}):
            self.assertTrue(web_optimised.enabled())
        # No change at first (patch.dict restores the environment afterwards); remove the variable, then a missing
        # value must mean on.
        with patch.dict(os.environ):
            os.environ.pop('MEEDYA_WEB_OPTIMISED', None)
            self.assertTrue(web_optimised.enabled())


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    unittest.main()
