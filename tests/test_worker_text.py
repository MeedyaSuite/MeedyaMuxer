# Text printed by MediaInfo reaches the Properties tab whole, whatever characters a title holds (#351).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A GENERATED file carries a track title with a bullet, middle dot, dashes, curly quotes, accents, CJK and emoji. The
Swift check starts the real MediaInfo with no language setting (as a Finder-opened app does) and with the app's
environment. HOME and TMPDIR must be scratch folders when this runs."""
# Path builds file names.
from pathlib import Path
# shutil.which finds the tools on PATH.
import shutil
# Runs FFmpeg, swiftc and the compiled check.
import subprocess
# Throwaway folder.
import tempfile
# The test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# The source folder.
SRC = ROOT / 'src'
# Swift compiler path or None.
SWIFTC = shutil.which('swiftc')
# FFmpeg path or None.
FFMPEG = shutil.which('ffmpeg')
# MediaInfo path or None.
MEDIAINFO = shutil.which('mediainfo')
# The machine type (arm64 or x86_64), needed so swiftc builds for the right CPU.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# A track title full of awkward characters: a bullet, middle dot, en dash, curly quotes, an
# accent, Japanese text and an emoji. If any is mangled on the way, the test fails.
TITLE = 'SDH / English [•] CEA-708 · – “q” é 日本 \U0001F600'


# Protects (#351): pinned source text showing the Properties tab starts MediaInfo with a UTF-8
# setting and reads its output through WorkerText, not through a decoder that would replace
# bad bytes. A failure means non-ASCII titles can show as garbage.
class Source(unittest.TestCase):
    # Scenario: read the Swift sources and check the wiring: the environment helper is used, the
    # line reader goes through WorkerText.text(, String(decoding:) is not used in that block, the app
    # uses PropertiesWorker.lines, and the build script compiles WorkerText.swift.
    def test_properties_report_starts_mediainfo_with_a_utf8_setting_and_reads_it_whole(self):
        # Source of the Properties reader.
        reading = (SRC / 'apple' / 'PropertiesReading.swift').read_text(encoding='utf-8')
        # Source of the app.
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # MediaInfo is started with an environment made by WorkerText from the base environment.
        self.assertIn('WorkerText.environment(base)', reading)
        # Where the line reader begins.
        start = reading.index('static func lines(')
        # Look at the next 1200 characters, which cover that function.
        block = reading[start:start + 1200]
        # It decodes through the shared helper.
        self.assertIn('WorkerText.text(', block)
        # It must not use the lossy built-in decoding.
        self.assertNotIn('String(decoding:', block)
        # The Properties tab must use that reader and not the decoding line reader.
        # The Properties tab reads the worker through that reader, not through the decoding line reader.
        # The app calls the reader on the process output pipe.
        self.assertIn('PropertiesWorker.lines(output.fileHandleForReading)', app)
        # The build script compiles WorkerText.swift into the app.
        self.assertIn('WorkerText.swift', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


# Protects (#351): the real chain from a file with an awkward track title, through MediaInfo,
# to the app's reader, gives the title back exactly. A failure means the Properties tab
# mangles titles. Skipped without swiftc, ffmpeg and mediainfo.
@unittest.skipUnless(SWIFTC and FFMPEG and MEDIAINFO, 'swiftc, ffmpeg and mediainfo are needed')
class Real(unittest.TestCase):
    # Scenario: make a 1-second silent AAC file whose audio title is TITLE, compile the Swift
    # check with WorkerText, run it against MediaInfo and the file, and require its 'DONE' output.
    def test_a_generated_title_reaches_the_report_exactly(self):
        # Throwaway folder for the media and compiled program.
        with tempfile.TemporaryDirectory() as folder:
            # Path of the media file.
            media = Path(folder, 'title.mp4')
            # Run FFmpeg to generate 1 s of silent mono audio at 8 kHz as AAC...
            made = subprocess.run(
                [FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=8000:cl=mono', '-t', '1', '-c:a', 'aac',
                 '-metadata:s:a:0', 'title=' + TITLE, str(media)], capture_output=True, text=True, timeout=120)
            # FFmpeg must succeed.
            self.assertEqual(made.returncode, 0, made.stderr)
            # Where the compiled check goes.
            program = Path(folder, 'worker-text-check')
            # Compile WorkerText.swift and the check program with swiftc for this CPU, using a module cache
            # in the folder (arguments: parse as library, Swift 5, target macOS 13).
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'apple' / 'WorkerText.swift'), str(ROOT / 'tests' / 'worker_text_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # Compilation must succeed; the last 3000 characters of errors are shown if not.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the check with the MediaInfo path, the media file and the expected title.
            ran = subprocess.run([str(program), MEDIAINFO, str(media), TITLE], capture_output=True, text=True, timeout=120)
            # It must exit 0.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # It printed DONE, meaning every character matched.
            self.assertIn('DONE', ran.stdout, ran.stdout)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
