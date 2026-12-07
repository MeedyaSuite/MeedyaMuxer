# Text printed by MediaInfo reaches the Properties tab whole, whatever characters a title holds (#351).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A GENERATED file carries a track title with a bullet, middle dot, dashes, curly quotes, accents, CJK and emoji. The
Swift check starts the real MediaInfo with no language setting (as a Finder-opened app does) and with the app's
environment. HOME and TMPDIR must be scratch folders when this runs."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
FFMPEG = shutil.which('ffmpeg')
MEDIAINFO = shutil.which('mediainfo')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
TITLE = 'SDH / English [•] CEA-708 · – “q” é 日本 \U0001F600'


class Source(unittest.TestCase):
    def test_properties_report_starts_mediainfo_with_a_utf8_setting_and_reads_it_whole(self):
        reading = (SRC / 'PropertiesReading.swift').read_text(encoding='utf-8')
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('WorkerText.environment(base)', reading)
        start = reading.index('static func lines(')
        block = reading[start:start + 1200]
        self.assertIn('WorkerText.text(', block)
        self.assertNotIn('String(decoding:', block)
        # The Properties tab reads the worker through that reader, not through the decoding line reader.
        self.assertIn('PropertiesWorker.lines(output.fileHandleForReading)', app)
        self.assertIn('WorkerText.swift', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


@unittest.skipUnless(SWIFTC and FFMPEG and MEDIAINFO, 'swiftc, ffmpeg and mediainfo are needed')
class Real(unittest.TestCase):
    def test_a_generated_title_reaches_the_report_exactly(self):
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder, 'title.mp4')
            made = subprocess.run(
                [FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=8000:cl=mono', '-t', '1', '-c:a', 'aac',
                 '-metadata:s:a:0', 'title=' + TITLE, str(media)], capture_output=True, text=True, timeout=120)
            self.assertEqual(made.returncode, 0, made.stderr)
            program = Path(folder, 'worker-text-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'WorkerText.swift'), str(ROOT / 'tests' / 'worker_text_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program), MEDIAINFO, str(media), TITLE], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout, ran.stdout)


if __name__ == '__main__':
    unittest.main()
