# The window-free parts of streaming the chapter helper's output, built and run as a small Swift program (#294, S4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Builds src/apple/ChapterWorkerStream.swift and src/apple/OutputPump.swift with tests/chapter_stream_check.swift, runs it, and checks
that BuildApp.command compiles the new file into the app and that ChapterWorker.stream uses the batcher and the reader.
Skipped without swiftc."""
# Standard-library imports: Path for file paths, re for counting text matches, shutil.which to find swiftc,
# subprocess to run the compiler and the built program, tempfile for a scratch build folder.
from pathlib import Path
# re is used to count how many times waitUntilExit() appears.
import re
# shutil.which finds swiftc on the PATH so the build test can be skipped without it.
import shutil
# subprocess runs uname, the Swift compiler and the built program.
import subprocess
# tempfile gives a scratch build folder that is deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest

# Repository root: this file is tests/<name>.py, so parents[1] is the folder above tests/.
ROOT = Path(__file__).resolve().parents[1]
# Machine architecture (arm64 or x86_64) so swiftc is told to build for the machine it runs on.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# StreamCheck protects the window-free streaming code (line splitting, output batching, reply reading) that the
# chapter editor uses to show helper output as it arrives. It compiles the real Swift sources together with a small
# check program and runs it, so a behaviour change in those Swift files fails here without needing the app window.
# Skipped when swiftc is absent because nothing can be built then.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class StreamCheck(unittest.TestCase):
    # Scenario: build the Swift sources plus tests/chapter_stream_check.swift and run the result. A build failure means
    # the Swift no longer compiles standalone; a non-zero exit or a missing DONE line means one of its checks failed.
    def test_lines_batches_and_the_answer(self):
        # A scratch folder holds the compiled program and the Swift module cache, and is removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled check program will be written.
            program = Path(folder, 'chapter-stream-check')
            # Compile with xcrun swiftc; -parse-as-library because the sources have no top-level code, Swift 5 mode,
            # warnings hidden, and a private module cache so the build does not touch the user's caches.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(ROOT / 'src' / 'apple' / 'ChapterWorkerStream.swift'), str(ROOT / 'src' / 'apple' / 'OutputPump.swift'),
                 str(ROOT / 'tests' / 'chapter_stream_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # A non-zero compiler exit fails the test and shows the last 3000 characters of the compiler's complaint.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program that was just built; its own checks exit non-zero on failure.
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # The program's exit status must be 0; its output is shown on failure to say which check failed.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # The program prints DONE only after every check ran, so a silent early exit is also caught.
            self.assertIn('DONE', ran.stdout)


# Wiring protects the connection between the streaming code and the real app, which the standalone check above cannot
# see: that the build script compiles the new file in, and that the chapter worker actually uses the new pieces.
class Wiring(unittest.TestCase):
    # Scenario: read BuildApp.command and find the swiftc line that builds the app. Failure means
    # ChapterWorkerStream.swift would be left out of the app and the app build would fail to link.
    def test_the_new_file_is_compiled_into_the_app(self):
        # The build script as text.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The first line that both names the app's main source file and has -o (the swiftc compile command).
        line = next(line for line in build.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # The compile line must list the new Swift file, in quotes, as written in the script.
        self.assertIn('"$apple_src/ChapterWorkerStream.swift"', line)

    # Scenario: take the text of ChapterWorker.stream and check it names the batcher, the reply reader, the line splitter,
    # the process registry calls and the stop flag, and waits for exit exactly once. Failure means the streaming path
    # was changed so output is no longer batched, a launched helper is not registered for cancel, or it can wait twice.
    def test_the_stream_function_uses_the_batcher_and_the_reader(self):
        # The editor source as text.
        text = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        # Cut from the start of the stream function to the end of the file, then stop at the next documented function.
        body = text[text.index('static func stream('):]
        # Cut the text again at the next function (`lines`, the disc listing launch, which has its own wait) so only the
        # stream function's own body is searched.
        body = body[:body.index('static func lines(')]
        # Each name is a piece of the design: batching, reply reading, line splitting, cancel registration, stop flag.
        for needed in ('OutputBatcher', 'ChapterReplyReader', 'ChapterLineSplitter', 'registry.add(running)',
                       'registry.remove(running)', 'running.stopped'):
            # Fail if this piece of the design is missing from the function body.
            self.assertIn(needed, body)
        # Exactly one waitUntilExit call: a second blocking wait could deadlock or hide the real exit status.
        self.assertEqual(len(re.findall(r'waitUntilExit\(\)', body)), 1)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests when the file is executed directly.
    unittest.main()
