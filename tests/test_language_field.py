# The Language box: suggestions as you type, the labelled Choose… button and full tags (#367, D-220).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The window cannot be clicked here, so what is checked is what can be: the worker's lists (full tags, three-letter
codes), the ranking of the suggestions and the list's keys (tests/language_field_check.swift, built with the app's
chapter files and no window), and the real Language box hosted in a window that is never shown (its picture, with the labelled button, can be saved with MEEDYA_LAYOUT_PICTURES). Nothing is typed by a
person: the two steps for the owner are on issue #275.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# json: serialises the worker's lists so the compiled Swift check can read them from a file.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds swiftc on PATH; None means the compiled tests are skipped.
import shutil
# subprocess: runs uname and the Swift compiler.
import subprocess
# sys: edits the import search path.
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# tempfile: scratch folder for the compiled check program.
import tempfile
# unittest: the standard test framework.
import unittest

# Repository root: this file is in tests/, so two levels up from the file is the project folder.
ROOT = Path(__file__).resolve().parents[1]
# Put src/ first on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the path too, for the shared test helper preference_guard.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker module that builds the language lists and validates tags.
import language_tags as tags
# Test helper that runs a program while guarding the owner's real preferences.
import preference_guard

# Folder holding the app's Swift and Python sources.
SRC = ROOT / 'src'
# Full path to swiftc, or None when no Swift compiler is installed.
SWIFTC = shutil.which('swiftc')
# CPU architecture name (arm64 or x86_64) used as the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# Text of the build script, read so a test can check the new Swift file is in the compile list.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# The Swift files the check program is compiled with: the Language box and everything it needs, but no app window.
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift', 'LanguageSuggestionField.swift',
         'ChapterPictures.swift', 'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')


# Protects the Python worker's language lists that feed the Language box. If these break, the box would offer
# invalid or missing tags, or the Swift app would fail to read the list reply.
class WorkerLists(unittest.TestCase):
    # Scenario: ask the worker for its full tag list. A failure means a tag the owner asked for is missing, a listed
    # tag is invalid or not in canonical form, or a tag appears twice.
    def test_full_tags_hold_the_tags_the_owner_asked_for_and_each_is_valid(self):
        # Index the listed tags by tag text so each can be looked up directly.
        listed = {item['tag']: item for item in tags.lists()['tags']}
        # Each of these is a tag the owner specifically asked to see offered.
        for tag in ('pt-BR', 'zh-Hant', 'sr-Latn-RS', 'en-GB', 'zh-Hant-TW', 'es-419'):
            # The requested tag must be in the list.
            self.assertIn(tag, listed)
        # The display name must be the human wording, not the raw tag.
        self.assertEqual(listed['pt-BR']['name'], 'Portuguese (Brazil)')
        # Check every listed tag, not just the requested ones.
        for tag, item in listed.items():
            # subTest reports each failing tag separately instead of stopping at the first.
            with self.subTest(tag=tag):
                # Every listed tag must pass the worker's own validity check.
                self.assertTrue(tags.check(tag))
                # It must already be in canonical capitalisation, so saving it never rewrites it.
                self.assertEqual(tags.canonical(tag), tag)
                # Every entry needs a name to show in the list.
                self.assertTrue(item['name'])
        # A dictionary keyed by tag shrinks if a tag repeats, so equal lengths prove no duplicates.
        self.assertEqual(len(listed), len(tags.lists()['tags']), 'no tag is listed twice')

    # Scenario: inspect the shape of the list reply. A failure means a field the Swift side reads was renamed or
    # removed, or the three-letter codes are wrong (older app versions rely on the old fields staying).
    def test_the_new_fields_are_additive(self):
        # The whole reply the app receives.
        reply = tags.lists()
        # Exactly these top-level keys: the old ones plus the new tags, with nothing surprising.
        self.assertEqual(set(reply), {'fileDate', 'tags', 'languages', 'scripts', 'regions', 'variants'})
        # Find the English entry (generator expression with next() stops at the first match).
        english = next(item for item in reply['languages'] if item['subtag'] == 'en')
        # English has one three-letter code.
        self.assertEqual(english['codes'], ['eng'])
        # Find the Chinese entry.
        chinese = next(item for item in reply['languages'] if item['subtag'] == 'zh')
        # Chinese has two codes, the bibliographic chi and the terminology zho, in that order.
        self.assertEqual(chinese['codes'], ['chi', 'zho'])
        # Each language entry must keep these three keys.
        for key in ('subtag', 'name', 'native'):
            # The key must be present on the English entry.
            self.assertIn(key, english)

    # Scenario: list every language whose name starts with English. A failure means plain English is no longer the
    # first of them, so typing "english" would suggest a creole first.
    def test_english_comes_before_the_english_creoles_in_the_worker_order(self):
        # Names starting with "english", case-insensitively (casefold), in list order.
        names = [item['name'] for item in tags.lists()['languages'] if item['name'].casefold().startswith('english')]
        # The first match must be plain English.
        self.assertEqual(names[0], 'English')

    # Scenario: throw away the cache and rebuild the full tag list. A failure means building takes over five
    # seconds, which would make the Language box feel frozen the first time it opens.
    def test_the_lists_are_built_quickly(self):
        # Imported here because only this test needs it.
        import time
        # Remember the start time.
        started = time.time()
        # Empty the lru_cache so the next call does the real work.
        tags.full_tags.cache_clear()
        # Build the list once, uncached.
        tags.full_tags()
        # Elapsed time must stay under five seconds.
        self.assertLess(time.time() - started, 5)


# Protects the wiring by source text: the new Swift file is built into the app and used by the editor, and it stays an
# AppKit field. A failure means the box exists in source but is not actually part of the shipped app.
class Wiring(unittest.TestCase):
    # Scenario: read the build script and the editor source. A failure means the file is not compiled into the app,
    # the editor does not use the box, or the labelled button is missing (or the old unlabelled icon returned).
    def test_the_new_file_is_in_the_build_list_and_the_box_uses_it(self):
        # The compile command line that builds the app (the one naming the main file and an output).
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # The new file must be on that compile line, or the app would not build with it.
        self.assertIn('"$apple_src/LanguageSuggestionField.swift"', line)
        # Source of the chapter editor, where the box is placed.
        editor = (SRC / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        # The editor must create the new box.
        self.assertIn('LanguageSuggestionField(', editor)
        # The button must carry the text label "Choose…" so people can find it.
        self.assertIn('Button("Choose…")', editor)
        # The old icon-only button must be gone.
        self.assertNotIn('chevron.down.circle', editor)

    # Scenario: read the Swift source of the box. A failure means someone switched to the SwiftUI onKeyPress modifier
    # (not available on macOS 13, the minimum supported) or dropped a key or accessibility hook the box needs.
    def test_the_box_is_an_appkit_field_because_macos_13_has_no_swiftui_key_handling(self):
        # Full text of the box's source file.
        text = (SRC / 'apple' / 'LanguageSuggestionField.swift').read_text(encoding='utf-8')
        # onKeyPress needs macOS 14, so it must not appear.
        self.assertNotIn('onKeyPress', text)
        # These names prove the AppKit wrapper, the arrow/Return/Escape handlers and the spoken announcements exist.
        for needed in ('NSViewRepresentable', 'NSTextFieldDelegate', 'moveDown', 'moveUp', 'insertNewline', 'cancelOperation',
                       'announcementRequested'):
            # Each required name must be present.
            self.assertIn(needed, text)

    # Scenario: read the Swift check program's source. A failure means the check could now put a window in front of
    # the owner while they work, which this suite promises never to do.
    def test_the_check_never_brings_a_window_forward(self):
        # Source text of the compiled check.
        text = (ROOT / 'tests' / 'language_field_check.swift').read_text(encoding='utf-8')
        # Calls that would show a window or open a modal dialog.
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', 'runModal'):
            # None of them may appear.
            self.assertNotIn(forbidden, text)
        # The program must declare itself a background-only app so no Dock icon or window can appear.
        self.assertIn('setActivationPolicy(.prohibited)', text)


# Protects the real Swift code: compiles the Language box with the app's own files and runs it in three modes
# (ranking, key handling, layout). Skipped without a Swift compiler. A failure means the box misbehaves.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealCode(unittest.TestCase):
    # Compile the check program once for the whole class (compiling is slow). Raises RuntimeError with the compiler
    # output if the build fails, so every test then reports the cause.
    @classmethod
    def setUpClass(cls):
        # Scratch folder that deletes itself.
        holder = tempfile.TemporaryDirectory()
        # Register deletion for when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path (symlinks removed) of the scratch folder.
        root = Path(holder.name).resolve()
        # Copy the check source to main.swift, the name swiftc treats as the program entry file.
        (root / 'main.swift').write_text((ROOT / 'tests' / 'language_field_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        # File the Swift program reads its language lists from.
        cls.lists = root / 'lists.json'
        # Write the worker's real lists so Swift and Python agree on the data.
        cls.lists.write_text(json.dumps(tags.lists()), encoding='utf-8')
        # Where the compiled program is placed.
        cls.program = root / 'language-field-check'
        # Compile with the app's Swift files, a stand-in settings store and main.swift (timeout 900 s).
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             '-module-cache-path', str(root / 'cache'), *[str(SRC / src_folder(name) / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=900)
        # A non-zero exit means the compile failed; show the last part of the compiler output.
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])

    # Run the compiled program in one mode and assert it exits 0 and prints PASSED as its last line.
    # mode: 'rank', 'model' or 'layout'. Uses the guard so real preferences are never touched.
    def run_mode(self, mode):
        # Run with a 300 second cap.
        ran = preference_guard.run(self, [self.program, mode, self.lists], timeout=300)
        # Exit code 0 means every check inside the program passed.
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-1500:])
        # The program prints PASSED last only if it reached the end.
        self.assertTrue(ran.stdout.rstrip().endswith('PASSED'), ran.stdout)

    # Scenario: run the ranking mode. A failure means suggestions come in the wrong order for typed text.
    def test_the_suggestions_are_ranked_as_documented(self):
        # Run the program's ranking checks.
        self.run_mode('rank')

    # Scenario: run the model mode. A failure means the list's keys (arrows, Return, Escape) or the text field's
    # delegate behave wrongly.
    def test_the_lists_keys_and_the_box_delegate_behave(self):
        # Run the program's key and delegate checks.
        self.run_mode('model')

    # Scenario: host the real box in a hidden window. A failure means the text field or the labelled Choose button
    # is missing or mis-sized.
    def test_the_real_box_has_its_text_field_and_a_labelled_choose_button(self):
        # Run the program's layout checks.
        self.run_mode('layout')


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
