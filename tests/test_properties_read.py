# Reading a file for Properties: parallel tools, time limits, output caps, partial results, revisions and the cache (P2).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Fake programs (small Python scripts that sleep, print too much, fail or print broken JSON) prove the limits, the cap, the
process-group kill and the partial result. The end-to-end test runs the real command on generated media and is skipped
without FFmpeg, FFprobe and MediaInfo. HOME and TMPDIR must be scratch folders when this runs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import properties_read as read
import properties_model as model

PYTHON = '/usr/bin/python3'
FIXTURES = ROOT / 'tests' / 'fixtures' / 'properties'


def pids_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class Base(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.media = self.root / 'clip.mkv'
        self.media.write_bytes(b'not really media')

    def script(self, name, body):
        path = self.root / name
        path.write_text(body, encoding='utf-8')
        return [PYTHON, str(path)]

    def fixture(self, case, name):
        return (FIXTURES / case / name).read_text(encoding='utf-8')

    def printer(self, name, text):
        holder = self.root / (name + '.txt')
        holder.write_text(text, encoding='utf-8')
        return self.script(name + '.py', f'import sys\nsys.stdout.write(open({str(holder)!r}, encoding="utf-8").read())\n')

    def plan(self, **more):
        plan = {'ffprobe': self.printer('ff', self.fixture('mkv_hdr10', 'ffprobe.json')),
                'mediainfo': self.printer('mi', self.fixture('mkv_hdr10', 'mediainfo.json')),
                'mediainfo_text': self.printer('mit', 'text report'),
                'mediainfo_full': self.printer('mif', 'full text report'),
                'versions': {'ffprobe': '9.1', 'mediainfo': '26.10', 'ours': '71'}, 'cache': str(self.root / 'cache'),
                'build': '71'}
        plan.update(more)
        return plan

    def run_read(self, plan, limits=None):
        published, said = [], []
        built = read.read_properties(str(self.media), plan, published.append, said.append, limits)
        return built, [json.loads(Path(p).read_text(encoding='utf-8')) for p in published], said


class RunTool(Base):
    def test_a_program_that_sleeps_is_stopped_with_everything_it_started(self):
        marker = self.root / 'child.pid'
        argv = self.script('sleeper.py', f'import subprocess, time\nchild = subprocess.Popen(["/bin/sleep", "60"])\n'
                                         f'open({str(marker)!r}, "w").write(str(child.pid))\ntime.sleep(60)\n')
        started = time.monotonic()
        result = read.run_tool(argv, limit=1)
        self.assertEqual(result.state, 'timedOut')
        self.assertLess(time.monotonic() - started, 8)
        self.assertIn('did not finish within 1 s', result.message)
        time.sleep(0.5)
        self.assertFalse(pids_alive(int(marker.read_text())), 'the child of the stopped program is still running')

    def test_a_program_that_prints_too_much_is_stopped_at_the_cap(self):
        argv = self.script('flood.py', 'import sys\nwhile True:\n    sys.stdout.write("x" * 100000)\n    sys.stdout.flush()\n')
        result = read.run_tool(argv, limit=20, cap=1_000_000)
        self.assertEqual(result.state, 'failed')
        self.assertIn('more than', result.message)
        self.assertLessEqual(len(result.out), 1_100_000)

    def test_a_failing_program_says_what_it_said(self):
        result = read.run_tool(self.script('bad.py', 'import sys\nsys.stderr.write("first\\nit broke\\n")\nsys.exit(3)\n'))
        self.assertEqual(result.state, 'failed')
        self.assertIn('it broke', result.message)

    def test_a_missing_program_is_missing_not_a_crash(self):
        self.assertEqual(read.run_tool([str(self.root / 'nothing')]).state, 'missing')

    def test_broken_json_marks_the_source_failed(self):
        result = read.run_tool(self.script('junk.py', 'print("{not json")\n'))
        value, shown = read.parse_json(result, 'FFprobe')
        self.assertIsNone(value)
        self.assertEqual(shown.state, 'failed')
        value, shown = read.parse_json(read.run_tool(self.script('list.py', 'print("[1]")\n')), 'FFprobe')
        self.assertIsNone(value)


class Reading(Base):
    def test_two_revisions_are_published_through_files_and_the_model_is_complete(self):
        checks = lambda movie, info: [('audio kind', lambda: {'streams': {'1': {'audio.spatial': ['Dolby Atmos']}}}, 5)]
        built, revisions, said = self.run_read(self.plan(make_checks=checks))
        self.assertEqual([r['revision'] for r in revisions], [1, 2])
        self.assertEqual(revisions[0]['sources'][0]['state'], 'running')
        self.assertEqual(built['sources'][0]['state'], 'done')
        self.assertEqual({s['id']: s['state'] for s in built['sources']},
                         {'ours': 'done', 'mediainfo': 'done', 'ffprobe': 'done', 'scan': 'notRun'})
        self.assertIn('Atmos', [b['text'] for s in built['sections'] for b in s['badges']])
        self.assertEqual(built['raw']['mediainfoText'], 'text report')
        self.assertEqual(built['raw']['mediainfoFullText'], 'full text report')
        self.assertTrue(any('our checks 1 of 1' in line for line in said))
        self.assertEqual(built['file']['name'], 'clip.mkv')

    def test_a_check_that_hangs_is_named_and_the_rest_still_arrives(self):
        started = time.monotonic()
        hang = lambda: time.sleep(30)
        checks = lambda movie, info: [('HDR', hang, 1), ('audio kind', lambda: {'streams': {'1': {'audio.compression': 'Lossless'}}}, 5)]
        built, revisions, _ = self.run_read(self.plan(make_checks=checks))
        self.assertLess(time.monotonic() - started, 10)
        ours = built['sources'][0]
        self.assertEqual(ours['state'], 'timedOut')
        self.assertIn('Our HDR check did not finish within 1 s', ours['message'])
        self.assertTrue(any('Our checks did not finish' in n['text'] for n in built['notices']))
        self.assertEqual(len(revisions), 2)

    def test_a_check_that_fails_is_named_and_nothing_else_stops(self):
        def broken():
            raise RuntimeError('mkvmerge said no')
        built, _, _ = self.run_read(self.plan(make_checks=lambda m, i: [('Matroska details', broken, 5)]))
        self.assertEqual(built['sources'][0]['state'], 'failed')
        self.assertIn('mkvmerge said no', built['sources'][0]['message'])

    def test_ffprobe_hanging_gives_a_partial_model_from_mediainfo(self):
        hang = self.script('hang.py', 'import time\ntime.sleep(60)\n')
        started = time.monotonic()
        built, revisions, _ = self.run_read(self.plan(ffprobe=hang), limits={'tool': 1})
        self.assertLess(time.monotonic() - started, 10)
        states = {s['id']: s['state'] for s in built['sources']}
        self.assertEqual(states['ffprobe'], 'timedOut')
        self.assertEqual(states['mediainfo'], 'done')
        self.assertTrue([s for s in built['sections'] if s['kind'] == 'video'])

    def test_mediainfo_not_installed_is_said(self):
        built, _, _ = self.run_read(self.plan(mediainfo=None, mediainfo_text=None, mediainfo_full=None))
        self.assertEqual({s['id']: s['state'] for s in built['sources']}['mediainfo'], 'missing')

    def test_both_tools_failing_still_publishes_one_revision_that_says_so(self):
        bad = self.script('bad2.py', 'import sys\nsys.exit(1)\n')
        built, revisions, _ = self.run_read(self.plan(ffprobe=bad, mediainfo=bad))
        self.assertEqual(len(revisions), 1)
        self.assertTrue(any('could not read' in n['text'] for n in built['notices']))

    def test_a_folder_or_a_relative_path_is_refused_in_plain_words(self):
        with self.assertRaises(ValueError):
            read.read_properties(str(self.root), self.plan(), print)
        with self.assertRaises(ValueError):
            read.read_properties('clip.mkv', self.plan(), print)
        with self.assertRaises(ValueError):
            read.read_properties('-rf', self.plan(), print)
        with self.assertRaises(ValueError):
            read.read_properties('/dev/null', self.plan(), print)


class Cache(Base):
    def cache_files(self):
        return sorted(p.name for p in (self.root / 'cache').glob('*.json') if not p.name.startswith('run-'))

    def test_a_complete_result_is_cached_and_used_again(self):
        built, _, _ = self.run_read(self.plan(make_checks=lambda m, i: [('audio kind', lambda: {}, 5)]))
        self.assertEqual(len(self.cache_files()), 1)
        calls = []
        again, revisions, _ = self.run_read(self.plan(ffprobe=self.script('count.py', 'import sys\nsys.exit(9)\n')))
        self.assertEqual([r['revision'] for r in revisions], [2])
        self.assertTrue(again['cached'])
        self.assertEqual(again['summary'], built['summary'])

    def test_the_cache_misses_after_the_file_changes_or_a_tool_is_upgraded(self):
        self.run_read(self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)]))
        self.media.write_bytes(b'changed contents')
        os.utime(self.media, (1, 1))
        self.run_read(self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)]))
        self.assertEqual(len(self.cache_files()), 2)
        newer = self.plan(make_checks=lambda m, i: [('a', lambda: {}, 5)])
        newer['versions'] = {**newer['versions'], 'mediainfo': '27.0'}
        self.run_read(newer)
        self.assertEqual(len(self.cache_files()), 3)

    def test_failed_or_timed_out_sources_are_never_cached(self):
        self.run_read(self.plan(ffprobe=self.script('bad3.py', 'import sys\nsys.exit(1)\n')))
        self.assertEqual(self.cache_files(), [])
        hang = lambda: time.sleep(30)
        self.run_read(self.plan(make_checks=lambda m, i: [('HDR', hang, 1)]))
        self.assertEqual(self.cache_files(), [])

    def test_the_cache_is_bounded_and_removes_the_least_recently_used(self):
        folder = self.root / 'bounded'
        folder.mkdir()
        for number in range(8):
            path = folder / (f'{number:064x}.json')
            path.write_text('{"schema": 1}' + ' ' * 100, encoding='utf-8')
            os.utime(path, (1000 + number, 1000 + number))
        (folder / 'notes.json').write_text('keep me', encoding='utf-8')
        removed = read.prune(folder, entries=5, size=10 ** 9)
        self.assertEqual(removed, 3)
        left = sorted(p.name for p in folder.iterdir())
        self.assertIn('notes.json', left)
        self.assertEqual(len(left), 6)
        self.assertNotIn(f'{0:064x}.json', left)
        self.assertIn(f'{7:064x}.json', left)
        read.prune(folder, entries=100, size=250)
        self.assertLess(len([p for p in folder.iterdir() if len(p.name) == 69]), 3)

    def test_a_damaged_or_foreign_cache_entry_is_ignored(self):
        folder = self.root / 'cache'
        folder.mkdir()
        status = os.stat(self.media)
        key = read.identity(str(self.media), status, self.plan()['versions'], '71')
        (folder / f'{key}.json').write_text('{ not json', encoding='utf-8')
        built, revisions, _ = self.run_read(self.plan())
        self.assertEqual(revisions[0]['revision'], 1)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mediainfo'),
                     'FFmpeg, FFprobe and MediaInfo are needed')
class EndToEnd(unittest.TestCase):
    def test_the_command_on_generated_media(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            clip = root / 'clip.mkv'
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2', '-f', 'lavfi',
                            '-i', 'sine=frequency=440:d=2', '-c:v', 'mpeg4', '-c:a', 'aac', str(clip)], check=True, timeout=120)
            home, scratch = root / 'home', root / 'tmp'
            home.mkdir()
            scratch.mkdir()
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'TMPDIR': str(scratch), 'PYTHONPATH': str(ROOT / 'src'),
                   'MEEDYA_PROPERTIES_CACHE': str(root / 'cache'), 'MEEDYA_APP_BUILD': 'test'}
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--properties', str(clip)],
                                  capture_output=True, text=True, timeout=180, env=env)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-2000:])
            names = [line.split('=', 1)[1] for line in done.stdout.splitlines() if line.startswith('MEEDYA_PROPERTIES_FILE=')]
            self.assertEqual(len(names), 2, done.stdout)
            for line in done.stdout.splitlines():
                self.assertLess(len(line), 2000)
            final = json.loads(Path(names[-1]).read_text(encoding='utf-8'))
            self.assertEqual(final['schema'], model.SCHEMA)
            self.assertEqual({s['id']: s['state'] for s in final['sources']}['ffprobe'], 'done')
            self.assertEqual({s['id']: s['state'] for s in final['sources']}['mediainfo'], 'done')
            self.assertTrue([s for s in final['sections'] if s['kind'] == 'video'])
            self.assertTrue(final['raw']['mediainfoText'])
            again = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--properties', str(clip)],
                                   capture_output=True, text=True, timeout=180, env=env)
            self.assertEqual(len([l for l in again.stdout.splitlines() if l.startswith('MEEDYA_PROPERTIES_FILE=')]), 1)

    def test_a_folder_is_refused_with_one_plain_line(self):
        with tempfile.TemporaryDirectory() as holder:
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--properties', holder],
                                  capture_output=True, text=True, timeout=60,
                                  env={'PATH': os.environ.get('PATH', ''), 'HOME': holder, 'TMPDIR': holder})
            self.assertEqual(done.returncode, 2)
            self.assertTrue(done.stdout.startswith('MEEDYA_PROPERTIES_ERROR='))


if __name__ == '__main__':
    unittest.main()
