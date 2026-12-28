# The chapter editor's player and the trim player are generously sized (D-139): measured on the real views.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/player_layout_check.swift is built with the app's chapter and player files. It hosts the real chapter editor and
trim player in windows that are never ordered front, at the size each opens at on four screens, and reads the size of the
picture area the views themselves report. The clips are made here with FFmpeg's test pattern; nothing is played. Divider
settings are held in memory, and tests/preference_guard.py checks that nothing appeared in the real ~/Library/Preferences.

Set MEEDYA_LAYOUT_PICTURES to an existing folder to also save a picture of each window.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
# os reads the MEEDYA_LAYOUT_PICTURES environment variable.
import os
# Path builds file paths.
from pathlib import Path
# shutil.which finds swiftc and ffmpeg on PATH.
import shutil
# subprocess runs the Swift compiler, FFmpeg and the built check program.
import subprocess
# sys gives sys.path (import path) and sys.stderr (progress lines shown to the person running tests).
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# tempfile makes the scratch build folder.
import tempfile
# unittest is the test framework.
import unittest

# The repository root: this file is tests/test_player_layout.py, so parents[1] is the folder above tests/.
ROOT = Path(__file__).resolve().parents[1]
# Make the tests folder importable so the next line finds tests/preference_guard.py.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard.run() runs a program and fails the test if it left a real preference file behind.
import preference_guard

# Folder holding the app's Swift source files that the check is compiled with.
SRC = ROOT / 'src'
# Full path of swiftc, or None when the Swift compiler is not installed (the real-view tests are then skipped).
SWIFTC = shutil.which('swiftc')
# Full path of ffmpeg, or None when it is not installed.
FFMPEG = shutil.which('ffmpeg')
# The Mac's processor type (arm64 or x86_64), so swiftc builds for the machine running the test.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# The app source files that make up the chapter editor and trim player; the check links the real views, not copies.
FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift',
         'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift', 'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')


# Protects the "never shown" promise: a layout check that raised a window or played sound would disturb the person
# running the tests. It reads the check's Swift source as text, so it needs no compiler.
class NeverShown(unittest.TestCase):
    # Scenario: the check's source must contain none of the calls that bring a window forward, run a modal dialog or
    # start playback, and must set the prohibited activation policy. A failure means the check could pop windows up.
    def test_the_check_never_brings_a_window_forward_or_plays(self):
        # The Swift check's source, read as plain text.
        text = (ROOT / 'tests' / 'player_layout_check.swift').read_text(encoding='utf-8')
        # Calls that would show a window, steal focus, start playing or block on a dialog.
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps',
                          'togglePlay', 'runModal'):
            # Each must be absent from the source.
            self.assertNotIn(forbidden, text)
        # The app must run with no Dock icon or windows coming forward at all.
        self.assertIn('setActivationPolicy(.prohibited)', text)


# Protects the D-139 sizing rule (the video area is generously sized) by building the real views and measuring them. It
# is skipped when swiftc, ffmpeg or ffprobe is missing, so a machine without them still passes.
@unittest.skipUnless(SWIFTC and FFMPEG and shutil.which('ffprobe'), 'swiftc, FFmpeg and ffprobe are needed')
class RealViews(unittest.TestCase):
    # Builds the check program once and makes two test clips for all tests in this class.
    @classmethod
    def setUpClass(cls):
        # A scratch folder for the build; it is removed at class cleanup.
        holder = tempfile.TemporaryDirectory()
        # addClassCleanup runs once after the last test, even if setup fails part way.
        cls.addClassCleanup(holder.cleanup)
        # resolve() removes symlinks (macOS /var is a link to /private/var) so paths compare equal.
        root = Path(holder.name).resolve()
        # swiftc treats a file called main.swift as the program's top-level code, so the check is copied under that name.
        (root / 'main.swift').write_text((ROOT / 'tests' / 'player_layout_check.swift').read_text(encoding='utf-8'),
                                         encoding='utf-8')
        # Where the compiled check program will be written.
        cls.program = root / 'player-layout-check'
        # Compile the app's views plus the in-memory settings stand-in plus the check, for macOS 13.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
             # A private module cache keeps the build out of the real home folder.
             '-module-cache-path', str(root / 'cache'), *[str(SRC / src_folder(name) / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(cls.program)],
            # Swift compiles can be slow, so up to 15 minutes is allowed.
            capture_output=True, text=True, timeout=900)
        # A non-zero exit status means the compile failed.
        if built.returncode:
            # Show the last 3000 characters of the compiler's complaint so the cause is visible.
            raise RuntimeError(built.stderr[-3000:])
        # A 16:9 clip for the wide-screen cases.
        cls.clip = cls.make(root / 'wide.mp4', '1920x1080')
        # A smaller clip used by the decoding-width rules check.
        cls.narrow = cls.make(root / 'narrow.mp4', '1280x720')

    # Makes a 2-second FFmpeg test-pattern clip of the given size at the path and returns the path.
    @staticmethod
    def make(path, size):
        # testsrc2 is FFmpeg's built-in test picture; r=25 is 25 pictures a second, d=2 is two seconds.
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25:d=2', '-c:v', 'mpeg4', '-q:v', '3',
                        # check=True raises if FFmpeg fails, so a bad clip never reaches the tests.
                        str(path)], check=True, timeout=120)
        # The caller stores the path.
        return path

    # Runs the built check in one mode ("editor", "trim" or "rules") and asserts it reports PASSED.
    def run_mode(self, *arguments):
        # Optional folder in which the check saves a picture of each window.
        pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
        # The program path followed by the mode and its arguments.
        command = [self.program, *arguments]
        # Pictures are saved only when asked for, and never for the rules mode, which has no window.
        if pictures and arguments[0] != 'rules':
            # The trim mode has only a clip argument, so a '-' placeholder fills the slot the editor's script path would use (the check reads pictures from argument 4).
            if len(arguments) == 2:
                # Add the placeholder.
                command.append('-')
            # The pictures folder is always the last argument.
            command.append(pictures)
        # Run the program under the guard that fails if a real preference file is created.
        done = preference_guard.run(self, command, timeout=400)
        # Echo the program's measurement lines to stderr so the sizes are visible in the test log.
        sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines()
                                 if line.startswith(('MEASURED', 'DECODED', 'ERRORS'))))
        # A non-zero exit code is a failed check; the message carries the output.
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
        # The program ends by printing PASSED on its last line when every measurement was in range.
        self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)

    # Scenario: host the real chapter editor on four screen sizes with the wide clip. A failure means the picture area
    # got smaller than D-139 requires.
    def test_the_chapter_editor_gives_the_player_the_room(self):
        # The editor mode takes the clip and the worker script the editor starts (here the real remux_helper.py).
        self.run_mode('editor', self.clip, SRC / 'engine' / 'remux_helper.py')

    # Scenario: open the real trim player on four screen sizes. A failure means the trim player opens too small.
    def test_the_trim_player_opens_large(self):
        # Trim mode takes only the clip.
        self.run_mode('trim', self.clip)

    # Scenario: the rules mode with the narrower clip checks the decoding width and picture cache budget. A failure
    # means the player would decode pictures wider than needed or cache too many.
    def test_the_decoding_width_and_the_cache_budget(self):
        # Rules mode needs no window, just the clip.
        self.run_mode('rules', self.narrow)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
