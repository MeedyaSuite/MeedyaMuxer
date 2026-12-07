# Tests for the package P5 fixes of issue #440 (Swift files, C and tools): each test fails on the code before the fix.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How it fits: the Swift programs are compiled with swiftc into a scratch folder and run; nothing opens a window and nothing
# touches the real settings. FFmpeg is used for one picture-shape test and is skipped when missing.
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# The repository folder, and the source and tools folders in it.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
TOOLS = ROOT / 'tools'
# swiftc and ffmpeg, or None when this machine lacks them (the tests that need them are then skipped).
SWIFTC = shutil.which('swiftc')
FFMPEG = shutil.which('ffmpeg')
# The CPU type for the swiftc target triple.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
sys.path.insert(0, str(TOOLS))


# Compiles Swift files into a scratch folder and returns the program path; the folder is removed by the test's cleanup.
# case is the running TestCase; files the Swift paths; library says whether to pass -parse-as-library.
def compile_swift(case, files, library=True):
    folder = tempfile.mkdtemp(prefix='p5-440-')
    case.addCleanup(shutil.rmtree, folder, True)
    program = Path(folder, 'program')
    command = ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
               '-module-cache-path', str(Path(folder, 'cache')), *[str(f) for f in files], '-o', str(program)]
    if library:
        command.insert(2, '-parse-as-library')
    built = subprocess.run(command, capture_output=True, text=True, timeout=140)
    case.assertEqual(built.returncode, 0, built.stderr[-3000:])
    return program


# Protects the trim player's preview picture: the preview must be square-pixel whatever the clip's pixel shape.
class PreviewShapeTests(unittest.TestCase):
    # Pulls the scale filter out of TrimPlayer.swift so the test runs the filter the app really uses.
    def filter_text(self):
        source = (SRC / 'TrimPlayer.swift').read_text(encoding='utf-8')
        found = re.search(r'select \+ "(scale=\'trunc\(iw\*max\(sar,1\).*?)", "-c:v"', source)
        self.assertIsNotNone(found, 'the preview filter was not found')
        return found.group(1).replace('\\(width)', '640')

    # Scenario: the filter handles pixels taller than wide (SAR below 1, as on NTSC DVD). Failure: such a preview is about 10 percent too wide.
    def test_the_filter_squares_pixels_that_are_taller_than_wide(self):
        self.assertIn('min(sar,1)', self.filter_text())

    # Scenario: a real clip with SAR 8:9 decodes to square pixels. Failure: the picture keeps a non-square shape.
    @unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
    def test_a_clip_with_tall_pixels_previews_with_square_pixels(self):
        folder = tempfile.mkdtemp(prefix='p5-440-')
        self.addCleanup(shutil.rmtree, folder, True)
        clip = Path(folder, 'clip.mp4')
        made = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=720x480:rate=5', '-frames:v', '2',
                               '-vf', 'setsar=8/9', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip)], capture_output=True, text=True, timeout=60)
        self.assertEqual(made.returncode, 0, made.stderr)
        picture = Path(folder, 'out.png')
        ran = subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(clip), '-vf', self.filter_text(), '-frames:v', '1', str(picture)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        shape = subprocess.run([shutil.which('ffprobe') or 'ffprobe', '-v', 'error', '-show_entries', 'stream=width,height,sample_aspect_ratio',
                                '-of', 'csv=p=0', str(picture)], capture_output=True, text=True, timeout=60).stdout.strip()
        width, height, ratio = shape.split(',')
        # 720x480 at 8:9 is 720x540 in square pixels, which the width limit takes to 640x480.
        self.assertEqual((int(width), int(height)), (640, 480))
        self.assertIn(ratio, ('1:1', 'N/A'))


# Protects the Swift fixes that have a window-less check program.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class SwiftCheckTests(unittest.TestCase):
    # Scenario: a clock set back does not give time back to the finish countdown. Failure: the wait would be extended.
    def test_a_clock_set_back_does_not_extend_the_countdown(self):
        program = compile_swift(self, [SRC / 'CompletionAction.swift', SRC / 'SettingsStore.swift', ROOT / 'tests' / 'p5_440_countdown_check.swift'])
        ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn('DONE', ran.stdout)

    # Scenario: removing a chapter at a position outside the list is refused. Failure: the app would crash.
    def test_removing_a_chapter_outside_the_list_is_refused(self):
        program = compile_swift(self, [SRC / 'ChapterModel.swift', SRC / 'LossNotice.swift', SRC / 'SettingsStore.swift', ROOT / 'tests' / 'p5_440_remove_check.swift'])
        ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn('DONE', ran.stdout)

    # Scenario: the picture reader is started without its folder. Failure: it crashed with an index error instead of a usage line.
    def test_pgs_ocr_without_its_folder_says_how_to_use_it(self):
        program = compile_swift(self, [SRC / 'pgs_ocr.swift'], library=False)
        ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 2)
        self.assertIn('usage', ran.stderr)

    # Scenario: applecheck is given a track number that is not a number. Failure: it was read as track 0.
    def test_applecheck_refuses_a_sound_track_that_is_not_a_number(self):
        program = compile_swift(self, [TOOLS / 'applecheck.swift'])
        ran = subprocess.run([str(program), 'no-such-file', str(Path(tempfile.gettempdir(), 'p5-440-unused')), 'abc'],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 1)
        self.assertIn('SOUND', ran.stderr)


# Protects the source text of fixes that cannot be run on their own.
class SourceTextTests(unittest.TestCase):
    # Scenario: the output pump tests the same prefixes as its published list. Failure: the two could drift apart.
    def test_the_output_pump_uses_its_prefix_list(self):
        text = (SRC / 'OutputPump.swift').read_text(encoding='utf-8')
        self.assertIn('static let coalesced = [progressPrefix, stepPrefix, statisticsPrefix, beatPrefix]', text)
        self.assertNotIn('line.hasPrefix("MEEDYA_PROGRESS=")', text)

    # Scenario: the helper TrashOriginal is signed with --force like the other helpers. Failure: signing could fail on the compiler's own signature.
    def test_trash_original_is_signed_with_force(self):
        self.assertIn('"${sign[@]}" --force "$bundle/Contents/MacOS/TrashOriginal"', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))

    # Scenario: the installed-copy check refuses two unreadable ticket files. Failure: nil == nil passed.
    def test_two_unreadable_tickets_do_not_match(self):
        text = (SRC / 'InstallPlace.swift').read_text(encoding='utf-8')
        self.assertIn('let copyTicket = try? Data(contentsOf: copy.appendingPathComponent(ticket))', text)


# Protects the language registry updater's size limit.
class RegistryLimitTests(unittest.TestCase):
    # Scenario: a reply over the byte limit, made of two-byte characters, is refused for its size. Failure: it was measured in characters.
    def test_the_size_limit_counts_bytes(self):
        import update_language_registry as updater

        class Reply:
            # A reply object that can be used in a with-statement and hands out its bytes.
            def __init__(self, raw): self.raw = raw
            def __enter__(self): return self
            def __exit__(self, *details): return False
            def read(self, count): return self.raw[:count]
        raw = ('é' * (updater.MAX_BYTES // 2 + 10)).encode('utf-8')
        with mock.patch.object(updater.urllib.request, 'urlopen', return_value=Reply(raw)):
            with self.assertRaises(ValueError) as caught:
                updater.main([])
        self.assertIn('larger than expected', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
