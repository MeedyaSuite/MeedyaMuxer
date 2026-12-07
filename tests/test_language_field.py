# The Language box: suggestions as you type, the labelled Choose… button and full tags (#367, D-220).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The window cannot be clicked here, so what is checked is what can be: the worker's lists (full tags, three-letter
codes), the ranking of the suggestions and the list's keys (tests/language_field_check.swift, built with the app's
chapter files and no window), and the real Language box hosted in a window that is never shown (its picture, with the labelled button, can be saved with MEEDYA_LAYOUT_PICTURES). Nothing is typed by a
person: the two steps for the owner are on issue #275.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import language_tags as tags
import preference_guard

SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'LanguageSuggestionField.swift',
         'ChapterPictures.swift', 'TrimPlayer.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift')


class WorkerLists(unittest.TestCase):
    def test_full_tags_hold_the_tags_the_owner_asked_for_and_each_is_valid(self):
        listed = {item['tag']: item for item in tags.lists()['tags']}
        for tag in ('pt-BR', 'zh-Hant', 'sr-Latn-RS', 'en-GB', 'zh-Hant-TW', 'es-419'):
            self.assertIn(tag, listed)
        self.assertEqual(listed['pt-BR']['name'], 'Portuguese (Brazil)')
        for tag, item in listed.items():
            with self.subTest(tag=tag):
                self.assertTrue(tags.check(tag))
                self.assertEqual(tags.canonical(tag), tag)
                self.assertTrue(item['name'])
        self.assertEqual(len(listed), len(tags.lists()['tags']), 'no tag is listed twice')

    def test_the_new_fields_are_additive(self):
        reply = tags.lists()
        self.assertEqual(set(reply), {'fileDate', 'tags', 'languages', 'scripts', 'regions', 'variants'})
        english = next(item for item in reply['languages'] if item['subtag'] == 'en')
        self.assertEqual(english['codes'], ['eng'])
        chinese = next(item for item in reply['languages'] if item['subtag'] == 'zh')
        self.assertEqual(chinese['codes'], ['chi', 'zho'])
        for key in ('subtag', 'name', 'native'):
            self.assertIn(key, english)

    def test_english_comes_before_the_english_creoles_in_the_worker_order(self):
        names = [item['name'] for item in tags.lists()['languages'] if item['name'].casefold().startswith('english')]
        self.assertEqual(names[0], 'English')

    def test_the_lists_are_built_quickly(self):
        import time
        started = time.time()
        tags.full_tags.cache_clear()
        tags.full_tags()
        self.assertLess(time.time() - started, 5)


class Wiring(unittest.TestCase):
    def test_the_new_file_is_in_the_build_list_and_the_box_uses_it(self):
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        self.assertIn('"$sources/LanguageSuggestionField.swift"', line)
        editor = (SRC / 'ChapterEditor.swift').read_text(encoding='utf-8')
        self.assertIn('LanguageSuggestionField(', editor)
        self.assertIn('Button("Choose…")', editor)
        self.assertNotIn('chevron.down.circle', editor)

    def test_the_box_is_an_appkit_field_because_macos_13_has_no_swiftui_key_handling(self):
        text = (SRC / 'LanguageSuggestionField.swift').read_text(encoding='utf-8')
        self.assertNotIn('onKeyPress', text)
        for needed in ('NSViewRepresentable', 'NSTextFieldDelegate', 'moveDown', 'moveUp', 'insertNewline', 'cancelOperation',
                       'announcementRequested'):
            self.assertIn(needed, text)

    def test_the_check_never_brings_a_window_forward(self):
        text = (ROOT / 'tests' / 'language_field_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealCode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        root = Path(holder.name).resolve()
        (root / 'main.swift').write_text((ROOT / 'tests' / 'language_field_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        cls.lists = root / 'lists.json'
        cls.lists.write_text(json.dumps(tags.lists()), encoding='utf-8')
        cls.program = root / 'language-field-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             '-module-cache-path', str(root / 'cache'), *[str(SRC / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=900)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])

    def run_mode(self, mode):
        ran = preference_guard.run(self, [self.program, mode, self.lists], timeout=300)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-1500:])
        self.assertTrue(ran.stdout.rstrip().endswith('PASSED'), ran.stdout)

    def test_the_suggestions_are_ranked_as_documented(self):
        self.run_mode('rank')

    def test_the_lists_keys_and_the_box_delegate_behave(self):
        self.run_mode('model')

    def test_the_real_box_has_its_text_field_and_a_labelled_choose_button(self):
        self.run_mode('layout')


if __name__ == '__main__':
    unittest.main()
