# Typed trim times: the Swift port of the worker's reading rules, and the Time/Frame conversion (D-540, #452).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/trim_text_cases.json holds shared vectors. This file runs them against the worker's own functions (parse_clip_time,
parse_frame_number, join_job_trims); the Swift check (tests/trim_text_check.swift, built with src/apple/TrimText.swift and
src/apple/TrimPlayer.swift) runs the same file against the Swift port, so the two cannot drift apart. Skipped without swiftc."""
# json reads the shared vectors.
import json
# shutil.which finds swiftc on PATH.
import shutil
# subprocess compiles and runs the Swift check.
import subprocess
# sys edits the import search path.
import sys
# tempfile: a scratch folder for the compiled program.
import tempfile
# unittest: the standard test framework.
import unittest
# Path: object-style file paths.
from pathlib import Path

# Repository root: this file is in tests/.
ROOT = Path(__file__).resolve().parents[1]
# Put the worker and the shared helpers on the path.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The worker module whose functions the vectors describe.
import remux_helper as worker

# The shared vectors.
CASES_PATH = ROOT / 'tests' / 'trim_text_cases.json'
CASES = json.loads(CASES_PATH.read_text(encoding='utf-8'))
# The Swift files the check is built from (TrimPlayer.swift needs the others).
FILES = ('TrimText.swift', 'TrimPlayer.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ChapterPlayer.swift', 'ChapterModel.swift', 'LossNotice.swift',
         'ResizableSheet.swift', 'SettingsStore.swift')
# The Mac's CPU name, for the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Turn a worker value into the vectors' form: None, ['time', seconds] or ['frame', n].
def as_vector(value):
    # Nothing typed.
    if value is None:
        return None
    # A frame number is marked by the worker's own type.
    if isinstance(value, worker.FrameNumber):
        return ['frame', int(value)]
    # Anything else is a time (an exact fraction of a second).
    return ['time', float(value)]


# Whether two vector values are the same (times within a nanosecond).
def same(a, b):
    # Both empty.
    if a is None or b is None:
        return a is b
    return a[0] == b[0] and abs(a[1] - b[1]) <= 1e-9 * max(1, abs(a[1]))


# Protects the vectors: they must describe what the worker really does, or the Swift port would be checked against a fiction.
class VectorsMatchTheWorker(unittest.TestCase):
    # Scenario: every time text is read (or refused) exactly as the vectors say.
    def test_time_texts(self):
        for case in CASES['parse_time']:
            with self.subTest(text=case['in']):
                if 'error' in case:
                    with self.assertRaises(ValueError) as caught:
                        worker.parse_clip_time(case['in'])
                    self.assertEqual(str(caught.exception), case['error'])
                else:
                    self.assertTrue(same(as_vector(worker.parse_clip_time(case['in'])), case['value']))

    # Scenario: every frame text is read (or refused) exactly as the vectors say.
    def test_frame_texts(self):
        for case in CASES['parse_frame']:
            with self.subTest(text=case['in']):
                if 'error' in case:
                    with self.assertRaises(ValueError) as caught:
                        worker.parse_frame_number(case['in'])
                    self.assertEqual(str(caught.exception), case['error'])
                else:
                    self.assertTrue(same(as_vector(worker.parse_frame_number(case['in'])), case['value']))

    # Scenario: a job's trims are read (or refused) exactly as the vectors say.
    def test_job_trims(self):
        for case in CASES['join_trims']:
            with self.subTest(trims=case['trims'], count=case['count']):
                job = {} if case['trims'] is None else {'trims': case['trims']}
                if 'error' in case:
                    with self.assertRaises(ValueError) as caught:
                        worker.join_job_trims(job, case['count'])
                    self.assertEqual(str(caught.exception), case['error'])
                else:
                    got = [[as_vector(a), as_vector(b)] for a, b in worker.join_job_trims(job, case['count'])]
                    self.assertEqual(len(got), len(case['result']))
                    for mine, want in zip(got, case['result']):
                        self.assertTrue(same(mine[0], want[0]) and same(mine[1], want[1]), (mine, want))

    # Scenario: the sentences the boxes show beside a typed time are the worker's own words (the worker raises them while cutting).
    def test_the_check_sentences_are_the_workers(self):
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        for sentence in ('The end time must be after the start time.', 'The start time is past the end of the clip (',
                         'Frame {int(value)} is past the end of the clip, which has {len(shown)} frames.',
                         'The end frame must not be before the start frame.', 'The start and end times do not match the clip list.'):
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, source)
        # The check cases name only sentences the worker can say (the ones with numbers are built from templates above).
        for case in CASES['check']:
            for note in (case['startNote'], case['endNote']):
                if note and note.startswith(('Could not read', 'The end time must be after the start')):
                    self.assertIn(note.split('"')[0] if note.startswith('Could not read') else note, source)


# Skip if swiftc is missing, because the Swift check is compiled here.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
# Protects the Swift port: a failure means a box could accept text the worker refuses, or refuse text it accepts.
class SwiftPort(unittest.TestCase):
    # Scenario: the Swift port gives the same answers on every vector, and Time and Frame convert without losing a frame.
    def test_the_swift_check_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(Path(folder, 'cache')), *[str(ROOT / 'src' / 'apple' / name) for name in FILES],
                 str(ROOT / 'tests' / 'trim_text_check.swift'), '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program), str(CASES_PATH)], capture_output=True, text=True, timeout=300)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
