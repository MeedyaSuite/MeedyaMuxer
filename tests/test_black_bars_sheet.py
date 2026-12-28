# Black Bars in This Video (#618 stage 5): what the app side may and may not do, checked from the Swift source (the app is never launched).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The sheet must never save by itself (D-133): only the Save Ticked Stretches action may call `--save-black-bars`, the tick boxes
start unticked, Keep as It Is is the default button, the helper runs through the tracked-process mechanism, and the worker commands
the sheet names exist in the engine."""
# re finds names in the source text; Path builds file locations; unittest is the test framework.
import re
import unittest
from pathlib import Path

# The repository root and the sources read as text.
ROOT = Path(__file__).resolve().parents[1]
SHEET = (ROOT / 'src' / 'apple' / 'BlackBarsInVideoSheet.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
ENGINE = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


# Source-level contract of the sheet.
class SheetContract(unittest.TestCase):
    # Scenario: the only call of --save-black-bars is inside save(), and save() is reached only from the Save Ticked Stretches button.
    def test_only_the_save_button_writes(self):
        self.assertEqual(SHEET.count('"--save-black-bars"'), 1)
        body = SHEET.split('func save() async {', 1)[1].split('/// Stop everything', 1)[0]
        self.assertIn('"--save-black-bars"', body)
        self.assertEqual(len(re.findall(r'model\.save\(\)', SHEET)), 1)
        button = re.search(r'Button\("Save Ticked Stretches"\)[^\n]*', SHEET).group(0)
        self.assertIn('model.save()', button)
        # Saving needs something ticked.
        self.assertIn('guard canSave else { return }', body)
        self.assertIn('.disabled(!model.canSave)', button)

    # Scenario: nothing is ticked at the start, and Keep as It Is is the Return-key button and saves nothing.
    def test_unticked_and_keep_is_default(self):
        self.assertIn('@Published var ticked = Set<Int64>()', SHEET)
        keep = re.search(r'Button\("Keep as It Is"[^\n]*', SHEET).group(0)
        self.assertIn('.keyboardShortcut(.defaultAction)', keep)
        self.assertIn('action: finish', keep)
        self.assertNotIn('.keyboardShortcut(.defaultAction)', re.search(r'Button\("Save Ticked Stretches"\)[^\n]*', SHEET).group(0))
        finish = SHEET.split('private func finish() {', 1)[1].split('}', 1)[0]
        self.assertNotIn('save', finish)

    # Scenario: the helper runs through ChapterWorker with the model as owner, so Stop, Cancel and closing end it; the picture folder is removed.
    def test_helper_is_tracked_and_stopped(self):
        self.assertIn('ChapterWorker.stream(script: script, mode: "--find-black-bars"', SHEET)
        self.assertIn('owner: self', SHEET)
        stop = SHEET.split('func stop() {', 1)[1]
        self.assertIn('ChapterWorker.stop(owner: self)', stop)
        self.assertIn('removeItem(at: pictureFolder)', stop)
        self.assertIn('.onDisappear { model.stop() }', SHEET)
        self.assertIn('func stopFinding() { ChapterWorker.stop(owner: self) }', SHEET)

    # Scenario: the words the plan fixes are in the sheet, and the button is on the Properties tab only for a file with video.
    def test_wording_and_button(self):
        for words in ('Black Bars in This Video', 'Save this stretch', 'Keep as It Is', 'Save Ticked Stretches',
                      'No stretches with black bars of 2 seconds or more were found.', 'The video itself is not changed.',
                      'The video itself was not changed.', 'of pictures agree.'):
            self.assertIn(words, SHEET, words)
        self.assertIn('Button("Find Black Bars…")', APP)
        self.assertIn('$0.kind == "video"', APP)

    # Scenario (#620): the sheet cannot be closed with Escape or a click outside while a save is running, so a save is never cut short.
    def test_a_save_cannot_be_dismissed(self):
        self.assertIn('.interactiveDismissDisabled(model.phase == .saving)', SHEET)

    # Scenario: the build copies the sheet in, and the worker knows both commands.
    def test_build_and_worker_know_the_sheet(self):
        self.assertIn('"$apple_src/BlackBarsInVideoSheet.swift"', BUILD)
        for command in ('--find-black-bars', '--save-black-bars'):
            self.assertIn(f"'{command}'", ENGINE)
            self.assertIn(command, SHEET)


if __name__ == '__main__':
    unittest.main()
