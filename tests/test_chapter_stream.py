# The window-free parts of streaming the chapter helper's output, built and run as a small Swift program (#294, S4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Builds src/ChapterWorkerStream.swift and src/OutputPump.swift with tests/chapter_stream_check.swift, runs it, and checks
that BuildApp.command compiles the new file into the app and that ChapterWorker.stream uses the batcher and the reader.
Skipped without swiftc."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class StreamCheck(unittest.TestCase):
    def test_lines_batches_and_the_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'chapter-stream-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(ROOT / 'src' / 'ChapterWorkerStream.swift'), str(ROOT / 'src' / 'OutputPump.swift'),
                 str(ROOT / 'tests' / 'chapter_stream_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


class Wiring(unittest.TestCase):
    def test_the_new_file_is_compiled_into_the_app(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        line = next(line for line in build.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        self.assertIn('"$sources/ChapterWorkerStream.swift"', line)

    def test_the_stream_function_uses_the_batcher_and_the_reader(self):
        text = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        body = text[text.index('static func stream('):]
        body = body[:body.index('\n    /// Run a command with a JSON job')]
        for needed in ('OutputBatcher', 'ChapterReplyReader', 'ChapterLineSplitter', 'registry.add(running)',
                       'registry.remove(running)', 'running.stopped'):
            self.assertIn(needed, body)
        self.assertEqual(len(re.findall(r'waitUntilExit\(\)', body)), 1)


if __name__ == '__main__':
    unittest.main()
