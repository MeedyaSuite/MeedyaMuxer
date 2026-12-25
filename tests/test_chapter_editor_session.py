# The chapter editor's per-tab sessions (undo, locking, saving), checked by a window-less Swift program.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""The chapter editor's sessions, built with the app's chapter files and run with no window.

What it holds: Undo is kept per tab (Command-Z in one tab never changes another), closing a tab or the editor leaves no undo
step behind (Undo after a close used to crash the app), and a list cannot change while it is being saved, and a reread of the
saved file never throws the person's newer edits away.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# shutil.which finds the Swift compiler on PATH.
import shutil
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# subprocess runs swiftc and the compiled check program.
import subprocess
# tempfile makes the scratch folder for the build.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path

# The repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parent.parent
# The Swift compiler, or None (then the class is skipped).
SWIFTC = shutil.which('swiftc')
# The app's Swift files the session code depends on; compiled together with the check program, no window is opened.
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift',
         'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')
# The CPU type (arm64 or x86_64) for the swiftc target triple.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Protects the editor's per-tab session rules (undo, locking while saving, close and quit, picture folder sweep).
# The rules are in Swift; this class builds tests/chapter_session_check.swift with the app files and runs one mode per test.
# A failure means a user-facing bug could return, such as Undo after closing a tab crashing the app.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Sessions(unittest.TestCase):
    # Builds the check program once for all tests.
    @classmethod
    def setUpClass(cls):
        # A scratch folder for the build; removed when the class finishes.
        holder = tempfile.TemporaryDirectory()
        # Delete the scratch build folder when the whole class finishes, not after each test.
        cls.addClassCleanup(holder.cleanup)
        # Resolve symlinks so the compiler sees one stable folder path.
        root = Path(holder.name).resolve()
        # Copy the check source as main.swift: swiftc treats a file with that name as the program's entry point.
        (root / 'main.swift').write_text((ROOT / 'tests' / 'chapter_session_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        # Where the compiled program will be.
        cls.program = root / 'session-check'
        # Compile the app files plus main.swift into one executable, using a scratch module cache.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             '-module-cache-path', str(root / 'cache'), *[str(ROOT / 'src' / src_folder(name) / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        # A failed build aborts the class with the compiler's message.
        if built.returncode:
            # Show the end of the compiler output; the full text can be very long.
            raise RuntimeError(built.stderr[-3000:])

    # Runs the check program in one mode and asserts it exited 0 and printed PASSED as its last line.
    # Input: mode name. Fails the test with the program's output if either check fails; times out after 120 seconds.
    def run_mode(self, mode):
        # Run the compiled check program with the mode word as its only argument.
        done = subprocess.run([str(self.program), mode], capture_output=True, text=True, timeout=120)
        # Non-zero exit means a Swift assertion failed or the program crashed.
        self.assertEqual(done.returncode, 0, f'exit {done.returncode}\n{done.stdout}{done.stderr}')
        # PASSED is printed last only when every check in the mode ran.
        self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)

    # Scenario: mode "undo". A failure means Undo leaks between tabs or leaves a step behind after a close.
    def test_undo_is_per_tab_and_closing_leaves_no_step_behind(self):
        # undo mode: per-tab undo history.
        self.run_mode('undo')

    # Scenario: mode "generate". A failure means making an edition takes more than one Undo or the default flag is not moved.
    def test_a_generated_edition_is_one_undo_step_and_a_new_default_takes_the_flag(self):
        # generate mode: creating an edition counts as one undo step.
        self.run_mode('generate')

    # Scenario: mode "suggest". A failure means adding suggested chapters takes more than one Undo or is named wrongly.
    def test_suggested_chapters_are_added_in_one_undo_step(self):
        # suggest mode: adding several suggested chapters counts as one undo step.
        self.run_mode('suggest')

    # Scenario: mode "locked". A failure means the list can change mid-save or a reread throws away newer edits.
    def test_a_list_cannot_change_while_locked_and_a_reread_keeps_newer_edits(self):
        # locked mode: edits are refused while a save is running.
        self.run_mode('locked')

    # Scenario: mode "stop". A failure means closing or quitting is blocked by something other than a save,
    # or a stuck read cannot be stopped.
    def test_closing_and_quitting_are_blocked_only_by_a_save_and_a_hung_read_can_be_stopped(self):
        # stop mode: close and quit are blocked only by a save, and a hung read can be stopped.
        self.run_mode('stop')

    # Scenario: mode "sweep". A failure means old picture folders are cleaned including one an open tab still uses.
    def test_the_sweep_of_old_picture_folders_leaves_the_folder_of_an_open_tab(self):
        # sweep mode: the old picture folder clean-up spares a folder in use.
        self.run_mode('sweep')

    # Scenario: mode "folders" (#553 item 3). A failure means the remux picture folder copies the wrong pictures, overwrites on restore,
    # or release removes a folder that is not a remux picture folder.
    def test_the_remux_picture_folder_keeps_restores_and_releases_safely(self):
        # folders mode: preserve, restore and release.
        self.run_mode('folders')

    # Scenario: mode "delete" (D-346). A failure means deleting a chapter leaves a gap, renumbers custom names, touches an
    # ordered or linked set, or takes more than one Undo step.
    def test_deleting_chapters_closes_the_gap_and_keeps_generated_names_in_order(self):
        # delete mode: the plain-list delete rules.
        self.run_mode('delete')

    # Scenario: mode "rename" (build 84, P16). A failure means renaming from the list changes other names, takes more than one
    # Undo step, or works on a locked list.
    def test_renaming_a_chapter_from_the_list_changes_only_its_main_name(self):
        # rename mode: the in-place rename rules.
        self.run_mode('rename')

    # Scenario: mode "losses" (D-347). A failure means the loss box shows for cosmetic-only items, or is skipped for a
    # non-cosmetic or unknown-severity item.
    def test_the_loss_box_is_skipped_only_when_every_lost_item_is_cosmetic(self):
        # losses mode: the box decision.
        self.run_mode('losses')

    # Scenario: mode "ends" (D-369). A failure means the remux editor stops filling a missing chapter end from the next start,
    # fills an in-place edit or an ordered set, makes the filled list look changed, or lets Undo remove it.
    def test_remux_editor_fills_missing_chapter_ends_and_in_place_does_not(self):
        # ends mode: the rule and the two purposes.
        self.run_mode('ends')

    # Scenario: mode "blank" (D-394). A failure means a very short blank chapter is kept, or a chapter the person renamed, edited,
    # gave a picture to, or that is too long, with sub-chapters or the only one left is removed, or a gap is left, or the
    # setting is wrong, or the removal is more than one undo step.
    def test_very_short_blank_chapters_are_removed_and_nothing_else(self):
        # blank mode: the rule, the setting and the session step.
        self.run_mode('blank')


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the class above.
    unittest.main()
