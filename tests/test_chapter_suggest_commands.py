# The two worker commands of Suggest Chapters, through the real worker program (#294, package S4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`--chapter-analyse` and `--chapter-suggest` are listed with the chapter commands, answer with one MEEDYA_CHAPTERS= line,
print progress while they run, fail with one plain `Chapters: ...` line, and agree with calling the modules directly.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_suggest_fixtures as fx
import remux_helper as worker


def run(mode, job):
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), mode, json.dumps(job)],
                          capture_output=True, text=True, timeout=300)
    return done


def answer(done):
    line = next(line for line in done.stdout.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
    return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))


class Listed(unittest.TestCase):
    def test_both_commands_are_chapter_commands(self):
        self.assertIn('--chapter-analyse', worker.CHAPTER_COMMANDS)
        self.assertIn('--chapter-suggest', worker.CHAPTER_COMMANDS)

    def test_both_modules_are_copied_into_the_app(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('chapter_signals.py', build)
        self.assertIn('chapter_suggest.py', build)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Answering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clips = fx.shared()

    def setUp(self):
        self.cache = tempfile.mkdtemp(prefix='suggest-commands-')
        self.addCleanup(shutil.rmtree, self.cache, True)

    def test_analyse_then_suggest_then_add(self):
        path, truth = self.clips['25-mp4']
        done = run('--chapter-analyse', {'source': str(path), 'cache': self.cache})
        self.assertEqual(done.returncode, 0, done.stderr)
        reply = answer(done)
        self.assertEqual(reply['summary']['pictures'], fx.FRAMES)
        self.assertFalse(reply['partial'])
        lines = done.stdout.splitlines()
        self.assertTrue(any(line.startswith('MEEDYA_PROGRESS=') for line in lines))
        self.assertTrue(lines[-1].startswith('MEEDYA_CHAPTERS='), 'the answer is the last line')
        settings = {'gapSceneSeconds': 1, 'gapSilenceSeconds': 1}
        done = run('--chapter-suggest', {'cache': self.cache, 'key': reply['key'], 'settings': settings, 'existing': []})
        self.assertEqual(done.returncode, 0, done.stderr)
        result = answer(done)
        found = {row['ns'] for row in result['rows']}
        for ns in truth['cutTimesNs']:
            self.assertIn(ns, found, 'a cut is suggested on its exact picture')
        self.assertNotIn(round(fx.picture_times(path)[truth['fade'][0]] * 1_000_000_000), found)
        # Adding the ticked rows is the same command with an action.
        document = {'editions': [{'uid': 1, 'default': True, 'hidden': False, 'ordered': False, 'names': [],
                                  'readOnly': False, 'readOnlyReason': None, 'raw': None, 'extra': [], 'chapters': []}]}
        rows = [{'ns': row['ns'], 'name': row['name']} for row in result['rows'] if row['ticked']]
        done = run('--chapter-suggest', {'action': 'add', 'document': document, 'edition': 0, 'rows': rows,
                                         'language': 'en', 'endNs': 56_000_000_000})
        self.assertEqual(done.returncode, 0, done.stderr)
        added = answer(done)['document']['editions'][0]['chapters']
        self.assertEqual(len(added), len(rows))
        self.assertEqual(added[-1]['end'], 56_000_000_000)

    def test_failures_are_one_plain_line_on_standard_error_and_a_failing_exit(self):
        for mode, job in (('--chapter-analyse', {'source': '/no/such/file.mkv', 'cache': self.cache}),
                          ('--chapter-analyse', {'source': 'x'}),
                          ('--chapter-suggest', {'cache': self.cache, 'key': 'abc'}),
                          ('--chapter-suggest', {'cache': self.cache, 'key': '../../etc'})):
            with self.subTest(mode=mode, job=job):
                done = run(mode, job)
                self.assertEqual(done.returncode, 1)
                lines = done.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, done.stderr)
                self.assertTrue(lines[0].startswith('Chapters: '))
                self.assertNotIn('Traceback', done.stderr)

    def test_a_job_that_is_not_an_object_is_refused(self):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--chapter-suggest', '[1]'],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertIn('Chapters: ', done.stderr)


if __name__ == '__main__':
    unittest.main()
