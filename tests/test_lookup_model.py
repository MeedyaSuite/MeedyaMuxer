# The Look Up & Tag window (D-537, J16) and the cover picture row (D-544, J17): the rules, and the wiring a Swift check cannot run.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/lookup_model_check.swift is built with the window's rules and run with no window. Skipped without swiftc.

The wiring tests read the app source as text, because nothing here opens a window.
"""
# shutil.which finds swiftc on PATH.
import shutil
# sys edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# Path: object-style file paths.
from pathlib import Path

# Put tests/ on the path for the shared build helper and the source reader.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The shared helper that compiles Swift files with a check program and runs it.
import test_completion_action as harness
# The app source, joined from every file it is split into.
from swift_source import app_source

# The repository root and the build script.
ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / 'BuildApp.command').read_text()
APPLE = ROOT / 'src' / 'apple'
SRC = app_source()
SESSION = (APPLE / 'LookUpSession.swift').read_text()
WINDOW = (APPLE / 'LookUpWindow.swift').read_text()
CALL = (APPLE / 'EngineCall.swift').read_text()
COVER = (APPLE / 'CoverPicture.swift').read_text()


# Skip if swiftc is missing, because this test compiles Swift.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
# Protects the window's data and rules: a failure means a catalogue answer is misread, a forged line is believed, the save job is wrong,
# or a cover could be sent that the checks would refuse.
class LookUpRulesProgram(unittest.TestCase):
    # Scenario: every fixed case passes.
    def test_the_fixed_cases_pass(self):
        # Build the check against the rules and run it.
        harness.build_and_run(self, ['LookUpModel.swift', 'EngineLines.swift', 'CoverRules.swift', 'CatalogQuestion.swift',
                                     'CatalogChoices.swift', 'SettingsStore.swift', 'ResizableSheet.swift'], 'lookup_model_check.swift')


# Protects the wiring: the new files are built, the worker is run safely, and the old route is still there.
class LookUpWiring(unittest.TestCase):
    # Scenario: every new file is in the build script and in the source reader the other tests use.
    def test_new_files_are_built(self):
        for name in ('EngineLines', 'EngineCall', 'CoverRules', 'CoverPicture', 'LookUpModel', 'LookUpSession', 'LookUpWindow'):
            self.assertIn(f'"$apple_src/{name}.swift"', BUILD)
            self.assertIn(f"'{name}.swift'", (ROOT / 'tests' / 'swift_source.py').read_text())

    # Scenario: the worker is told the run's token and the answers are read only with it.
    def test_only_the_runs_own_lines_are_read(self):
        self.assertIn('"runToken": token', CALL)
        self.assertIn('--settings-input', CALL)
        self.assertIn('EngineLines.answer(name, token: token, in: lines)', CALL)
        self.assertIn('result.answer("MEEDYA_CATALOG_SEARCH")', SESSION)
        self.assertIn('result.answer("MEEDYA_CATALOG_DETAIL")', SESSION)
        self.assertIn('result.answer("MEEDYA_CATALOG_PICTURE")', SESSION)
        self.assertIn('EngineCall.answer("MEEDYA_SAVED", token: token', SESSION)
        self.assertIn('CatalogChoices.remember(line: line, token: token', SESSION)

    # Scenario: every worker run can be stopped, and nothing runs on the main thread.
    def test_runs_can_be_stopped_and_are_off_the_main_thread(self):
        self.assertIn('stop: SeparateStop?', CALL)
        self.assertIn('Task.detached(priority: .userInitiated)', CALL)
        self.assertIn('stops.append(hold)', SESSION)
        self.assertIn('func windowClosed()', SESSION)
        self.assertIn('hold.request()', SESSION)

    # Scenario: preview folders are deleted as soon as the picture is loaded and again at the end, and only our own ones.
    def test_preview_folders_are_deleted(self):
        self.assertIn('deletePreview(picture.folder)', SESSION)
        self.assertIn('deleteAllPreviews()', SESSION)
        self.assertIn('isOurPreviewFolder', COVER)
        self.assertIn('Self.deletePreview(folder: folder)', COVER)

    # Scenario: Escape closes the window, VoiceOver gets labels, and a save in progress is not dropped without asking.
    def test_window_behaviour(self):
        self.assertIn('.keyboardShortcut(.cancelAction)', WINDOW)
        self.assertGreaterEqual(WINDOW.count('.accessibilityLabel('), 6)
        self.assertIn('func windowShouldClose', WINDOW)
        self.assertIn('Stop and Close', WINDOW)
        self.assertNotIn('onKeyPress', WINDOW + COVER)

    # Scenario: the old pop-up route is still there, and the new window is one more button beside it.
    def test_old_route_stays(self):
        self.assertIn('Button("Look Up & Tag…", action: workflow.searchAndTag)', SRC)
        self.assertIn('Button("Look Up & Tag in a Window…", action: workflow.openLookUpWindow)', SRC)
        self.assertIn('LookUpWindows.show(source: source, script: script)', SRC)

    # Scenario: a cover change is kept in the draft, counts as an edit, and travels in the same edits JSON; the row is on the tab.
    def test_cover_is_wired_into_the_metadata_tab(self):
        self.assertIn('@Published var cover: CoverChoice = .keep', SRC)
        self.assertIn('|| cover.isChange', SRC)
        self.assertIn('cover = .keep', SRC)
        self.assertIn('var cover: CoverRequest? = nil', SRC)
        self.assertIn('cover: metadataDraft.cover.request)', SRC)
        self.assertIn('CoverPictureRow(model: coverModel, choice: $draft.cover', SRC)
        self.assertIn('"--cover-read"', COVER)
        self.assertIn('allowedContentTypes = [.png, .jpeg]', COVER)


if __name__ == '__main__':
    unittest.main()
