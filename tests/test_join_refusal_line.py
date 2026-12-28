# Tests for the machine-readable refusal line of the join check and the --clip-facts command (build 102, step J1).
# A failure means the app could not tell why a join check failed (it would only say "could not be compared"), could not offer a
# one-click switch to MKV, or could not read a clip's length and frame rate from its headers.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""MEEDYA_JOIN_REFUSED={"reason","kind","useMKV"} on every failed check, and --clip-facts' JSON list."""
# Standard library imports.
import ast
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# The project's engine and test folders first on the path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker

# The marker the app looks for.
MARK = 'MEEDYA_JOIN_REFUSED='


# Run the check for a job with the run log faked; returns (printed text, the parsed refusal dict or None).
def check(job, **patches):
    # Fake the log so no real log file is made.
    with patch.object(worker, 'start_run_log', return_value=(Path('/dev/null'), None)), patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure'), patch('sys.stdout', new_callable=io.StringIO) as printed:
        # Extra patches given by the test.
        stack = [patch.object(worker, name, value) for name, value in patches.items()]
        # Enter them all.
        for one in stack:
            one.start()
        # Always stop them.
        try:
            with unittest.TestCase().assertRaises(SystemExit):
                worker.run_join_check(job)
        finally:
            for one in stack:
                one.stop()
    # The refusal line, if printed.
    lines = [line for line in printed.getvalue().splitlines() if line.startswith(MARK)]
    # Parsed.
    return printed.getvalue(), (json.loads(lines[0][len(MARK):]) if lines else None)


# The refusal line for several failures, with small made-up clips.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg and FFprobe are required')
class RefusalLineTests(unittest.TestCase):
    # Two small MP4 clips and one MKV.
    @classmethod
    def setUpClass(cls):
        # Scratch folder.
        cls.held = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.held.name).resolve()
        # Clips made the way neighbouring join tests make them.
        cls.mp4 = [media.make_clip(cls.folder / f'{n}.mp4', number=n, seconds=2) for n in (1, 2)]
        cls.mkv = media.make_clip(cls.folder / 'a.mkv', number=3, seconds=2)

    # Clean up.
    @classmethod
    def tearDownClass(cls):
        cls.held.cleanup()

    # A job for the two MP4 clips into the given destination.
    def job(self, name):
        return {'sources': [str(path) for path in self.mp4], 'destination': str(self.folder / name)}

    # A drift forecast over the limit into MP4: format, and MKV is the way out.
    def test_mp4_over_limit_says_use_mkv(self):
        # The forecast says over the limit with the engine's own advice.
        forecast = {'over': True, 'reason': 'the sound could drift by 40 ms', 'advice': 'Choose MKV, or raise the limit.'}
        # The check is otherwise ready.
        ready = {'ready': True, 'differences': [], 'options': []}
        _, refusal = check({**self.job('o.mp4'), 'mp4SoundDriftLimitMs': 20}, check_join_clips=lambda *a, **k: ready,
                           predict_join_drift=lambda *a, **k: forecast)
        self.assertEqual((refusal['kind'], refusal['useMKV']), ('format', True))
        self.assertIn('Nothing was saved.', refusal['reason'])

    # Not enough room: space, never MKV.
    def test_space_refusal(self):
        def no_room(*a, **k):
            raise worker.NoRoom('Not enough free space left on Disk for the join: about 5 GB is needed.')
        _, refusal = check(self.job('o.mp4'), join_check_space=no_room)
        self.assertEqual((refusal['kind'], refusal['useMKV']), ('space', False))

    # A clip that cannot be read: clips.
    def test_unreadable_clip(self):
        bad = self.folder / 'bad.mp4'
        bad.write_bytes(b'this is not a movie' * 50)
        printed, refusal = check({'sources': [str(self.mp4[0]), str(bad)], 'destination': str(self.folder / 'o.mp4')})
        self.assertEqual((refusal['kind'], refusal['useMKV']), ('clips', False))
        # The ordinary stderr line is still printed or logged as today: the check still exits with status 1.
        self.assertTrue(refusal['reason'])

    # A missing file and an unsupported type are clips too.
    def test_missing_and_unsupported(self):
        _, missing = check({'sources': [str(self.folder / 'nothing.mp4')], 'destination': str(self.folder / 'o.mp4')})
        self.assertEqual(missing['kind'], 'clips')
        text = self.folder / 'a.txt'
        text.write_text('x')
        _, unsupported = check({'sources': [str(text)], 'destination': str(self.folder / 'o.mp4')})
        self.assertEqual(unsupported['kind'], 'clips')

    # A refusal line is one line of valid JSON, even with a newline in the message.
    def test_one_line(self):
        line = worker.join_refusal_line(ValueError('first\nsecond "quoted"'), '.mp4')
        self.assertEqual(line.count('\n'), 0)
        self.assertEqual(json.loads(line[len(MARK):])['kind'], 'other')


# Pure tests of the wording rules.
class WordingTests(unittest.TestCase):
    # useMKV for the engine's own advice, false when the output is MKV or the advice is about other formats.
    def test_use_mkv_cases(self):
        def flag(message, extension='.mp4'):
            return json.loads(worker.join_refusal_line(ValueError(message), extension)[len(MARK):])['useMKV']
        self.assertTrue(flag('This file contains MLP. Use MKV to retain it.'))
        self.assertTrue(flag('Sound could drift. Choose MKV.', '.mov'))
        self.assertTrue(flag('x has MP2 sound, which MP4 cannot keep as it is. Choose MKV or MOV, which keep it.'))
        self.assertTrue(flag('Subtitles cannot be joined in MP4.'))
        self.assertFalse(flag('Use MKV to retain it.', '.mkv'))
        self.assertFalse(flag('Choose MP4 or MOV, which keep each shape.', '.mkv'))
        self.assertFalse(flag('Use Set Up Tools to install MKVToolNix, which keeps them.'))
        self.assertFalse(flag('The clips differ in length.'))

    # Every message in the engine's source that tells the person to use or choose MKV gives useMKV true for a non-MKV output.
    def test_every_raised_message_naming_mkv_advice_gives_true(self):
        tree = ast.parse((ROOT / 'src' / 'engine' / 'remux_helper.py').read_text())
        found = 0
        # Every raise whose message is built from literal text.
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                # The literal pieces of the message, joined.
                text = ''.join(part.value for part in ast.walk(node.exc.args[0]) if isinstance(part, ast.Constant) and isinstance(part.value, str))
                # Only messages that tell the person to use/choose MKV.
                if any(phrase in text for phrase in ('Use MKV', 'Choose MKV', 'choose MKV', 'MKV as the output')):
                    found += 1
                    line = worker.join_refusal_line(ValueError(text), '.mp4')
                    with self.subTest(message=text[:70]):
                        # Messages that only say MKV in another sense (for example 'to MKV.') are not advice and are skipped above.
                        self.assertTrue(json.loads(line[len(MARK):])['useMKV'])
        # The scan found messages to check.
        self.assertGreater(found, 3)


# --clip-facts.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg and FFprobe are required')
class ClipFactsTests(unittest.TestCase):
    # Make an MKV, an MP4 and a TS from the same small clip.
    def test_facts_for_mkv_mp4_ts_and_unreadable(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            mkv = media.make_clip(folder / 'a.mkv', seconds=2)
            mp4 = media.make_clip(folder / 'a.mp4', kind=media.HEVC, seconds=2)
            ts = folder / 'a.ts'
            media.run('ffmpeg', '-v', 'error', '-y', '-i', mkv, '-c', 'copy', ts)
            bad = folder / 'bad.mkv'
            bad.write_bytes(b'nothing here' * 20)
            missing = folder / 'gone.mp4'
            # Through the real command line.
            done = subprocess.run([sys.executable, str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--clip-facts', *map(str, (mkv, mp4, ts, bad, missing))],
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            facts = json.loads(done.stdout.strip().splitlines()[-1])
            self.assertEqual([entry['path'] for entry in facts], [str(p) for p in (mkv, mp4, ts, bad, missing)])
            for entry in facts[:3]:
                self.assertAlmostEqual(entry['durationSeconds'], 2, delta=0.3)
            self.assertAlmostEqual(facts[0]['frameRate'], 30, places=2)
            self.assertAlmostEqual(facts[1]['frameRate'], 24000 / 1001, places=3)
            self.assertEqual(facts[1]['frameRateText'], '24000/1001')
            self.assertAlmostEqual(facts[2]['frameRate'], 30, places=2)
            # Unreadable and missing files give error entries, not a crash.
            for entry in facts[3:]:
                self.assertIn('error', entry)
                self.assertNotIn('durationSeconds', entry)


if __name__ == '__main__':
    unittest.main()
