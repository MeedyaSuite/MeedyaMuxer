"""The chapter editor's sessions, built with the app's chapter files and run with no window.

What it holds: Undo is kept per tab (Command-Z in one tab never changes another), closing a tab or the editor leaves no undo
step behind (Undo after a close used to crash the app), and a list cannot change while it is being saved, and a reread of the
saved file never throws the person's newer edits away.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWIFTC = shutil.which('swiftc')
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'TrimPlayer.swift',
         'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Sessions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        root = Path(holder.name).resolve()
        (root / 'main.swift').write_text((ROOT / 'tests' / 'chapter_session_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        cls.program = root / 'session-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             '-module-cache-path', str(root / 'cache'), *[str(ROOT / 'src' / name) for name in FILES],
             str(root / 'main.swift'), '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])

    def run_mode(self, mode):
        done = subprocess.run([str(self.program), mode], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, f'exit {done.returncode}\n{done.stdout}{done.stderr}')
        self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)

    def test_undo_is_per_tab_and_closing_leaves_no_step_behind(self):
        self.run_mode('undo')

    def test_a_generated_edition_is_one_undo_step_and_a_new_default_takes_the_flag(self):
        self.run_mode('generate')

    def test_a_list_cannot_change_while_locked_and_a_reread_keeps_newer_edits(self):
        self.run_mode('locked')

    def test_closing_and_quitting_are_blocked_only_by_a_save_and_a_hung_read_can_be_stopped(self):
        self.run_mode('stop')

    def test_the_sweep_of_old_picture_folders_leaves_the_folder_of_an_open_tab(self):
        self.run_mode('sweep')


if __name__ == '__main__':
    unittest.main()
