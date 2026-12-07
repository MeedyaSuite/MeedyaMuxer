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

    def test_a_non_utf8_locale_and_a_non_ascii_name_still_work(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder).resolve()
            clip = root / 'Café – 日本語.mkv'
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=1', '-c:v', 'mpeg4',
                            str(clip)], check=True, timeout=120)
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(root), 'TMPDIR': str(root), 'PYTHONPATH': str(ROOT / 'src'),
                   'LC_ALL': 'C', 'LANG': 'C', 'PYTHONUTF8': '0', 'PYTHONCOERCECLOCALE': '0',
                   'MEEDYA_PROPERTIES_CACHE': str(root / 'cache')}
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--properties', str(clip)],
                                  capture_output=True, timeout=180, env=env)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-2000:])
            names = [l.split(b'=', 1)[1].decode('utf-8') for l in done.stdout.splitlines() if l.startswith(b'MEEDYA_PROPERTIES_FILE=')]
            self.assertEqual(len(names), 2)
            final = json.loads(Path(names[-1]).read_text(encoding='utf-8'))
            self.assertEqual(final['file']['name'], 'Café – 日本語.mkv')
            self.assertGreater(len(final['raw']['mediainfoText'].splitlines()), 3)   # real lines, not one escaped line
            self.assertTrue(final['raw']['ffprobeText'].lstrip().startswith('{'))

    def test_a_folder_is_refused_with_one_plain_line(self):
        with tempfile.TemporaryDirectory() as holder:
            done = subprocess.run([PYTHON, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--properties', holder],
                                  capture_output=True, text=True, timeout=60,
                                  env={'PATH': os.environ.get('PATH', ''), 'HOME': holder, 'TMPDIR': holder})
            self.assertEqual(done.returncode, 2)
            self.assertTrue(done.stdout.startswith('MEEDYA_PROPERTIES_ERROR='))


import json as _json
import threading
import properties_ours as ours
import chapter_files
import remux_helper as worker


class ReviewFixes(Base):
    """What the Opus review of 854a8d5 found (S3, S4 and the locale)."""

    def audio(self, **stream):
        movie = {'streams': [{'index': 0, 'codec_type': 'audio', 'channels': 2, **stream}]}
        return ours.audio_facts(worker, movie)['streams'].get('0', {})

    def test_a_title_naming_atmos_on_stereo_aac_is_only_a_hint(self):
        found = self.audio(codec_name='aac', tags={'title': 'English - Dolby Atmos'})
        self.assertNotIn('audio.spatial', found)
        self.assertIn('Dolby Atmos', found['audio.title_hint'])
        found = self.audio(codec_name='aac', tags={'handler_name': 'DTS:X mix'})
        self.assertNotIn('audio.spatial', found)

    def test_a_profile_or_codec_still_proves_spatial_audio(self):
        self.assertEqual(self.audio(codec_name='eac3', profile='Dolby Digital Plus + Dolby Atmos')['audio.spatial'], ['Dolby Atmos'])
        self.assertEqual(self.audio(codec_name='iamf')['audio.spatial'], ['IAMF'])
        self.assertEqual(self.audio(codec_name='pcm_s16le', channel_layout='ambisonic 1')['audio.spatial'], ['Ambisonics'])

    def test_missing_light_levels_are_not_stated_and_not_zero(self):
        class Fake:
            @staticmethod
            def analyze_movie_hdr(path, movie):
                return {0: {'formats': [], 'content_light': {'max_cll': 1000}}}
        found = ours.hdr_facts(Fake, '/x', {})['streams']['0']
        self.assertEqual(found['video.maxcll'], '1000 cd/m2')
        self.assertEqual(found['video.maxfall'], 'not stated')

    def test_matroska_tracks_are_matched_by_kind_and_place_not_by_position(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}, {'index': 1, 'codec_type': 'video'}]}
        listing = {'tracks': [{'type': 'video', 'properties': {'language': 'und'}},
                              {'type': 'audio', 'properties': {'language_ietf': 'fr-CA', 'default_track': True}}]}

        def fake(argv, limit, cap, env, name):
            return read.ToolResult('done', out=_json.dumps(listing).encode())
        found = ours.matroska_facts(fake, 'mkvmerge', '/x.mkv', movie)['streams']
        self.assertEqual(found['0'], {'audio.language': 'fr-CA', 'audio.flags': ['default']})
        self.assertEqual(found['1'], {'video.language': 'und'})

    def test_a_kind_with_a_different_count_in_the_two_programs_is_skipped(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}]}
        listing = {'tracks': [{'type': 'audio', 'properties': {'language': 'eng'}}, {'type': 'audio', 'properties': {'language': 'fra'}}]}
        found = ours.matroska_facts(lambda *a: read.ToolResult('done', out=_json.dumps(listing).encode()), 'm', '/x', movie)
        self.assertEqual(found['streams'], {})

    def slow_check(self, pidfile, seconds=47):
        """A check that starts its own program the way the HDR, caption and chapter checks do (subprocess.run)."""
        script = self.root / 'slow.py'
        script.write_text(f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep({seconds})\n")

        def check():
            subprocess.run([PYTHON, str(script)], timeout=seconds + 5)
            return {}
        return check

    def plan_with(self, check, limit):
        probe = self.script('probe.py', 'import json; print(json.dumps({"streams": [], "format": {}}))')
        return {'ffprobe': probe, 'mediainfo': None, 'make_checks': lambda movie, info: [('slow', check, limit)],
                'cache': None, 'versions': {}}

    def test_a_program_a_check_started_itself_is_stopped_with_the_read(self):
        pidfile = self.root / 'pid.txt'
        started = time.monotonic()
        read.read_properties(str(self.media), self.plan_with(self.slow_check(pidfile), 1), lambda name: None,
                             limits={'overall': 2})
        self.assertLess(time.monotonic() - started, 10)
        pid = int(pidfile.read_text())
        for _ in range(40):
            if not pids_alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(pids_alive(pid), 'the check\'s own program was left running')

    def test_the_chapter_reader_has_no_limit_outside_a_properties_read(self):
        """Listing the packet times of a very large file (frame_times and the chapter picture jobs) may take as long as it takes."""
        self.assertEqual(chapter_files._run.__defaults__, (None, None))
        slow = self.root / 'slow2.py'
        slow.write_text('import time\ntime.sleep(2)\nprint("late")\n')
        with chapter_files.bounded(limit=1, cap=1024):
            with self.assertRaises(ValueError):
                chapter_files._run([PYTHON, str(slow)])
        self.assertEqual(chapter_files._run([PYTHON, str(slow)]).strip(), b'late')   # not bounded again afterwards
        seen = []
        saved = chapter_files.read_document
        chapter_files.read_document = lambda path, tools: seen.append(getattr(chapter_files._bounds, 'values', None)) or ({}, {})
        try:
            worker.read_chapter_document('/x')
        finally:
            chapter_files.read_document = saved
        self.assertEqual(seen, [(chapter_files.RUN_LIMIT, chapter_files.RUN_CAP)])   # the Properties read is bounded

    def test_no_program_is_started_after_the_read_has_stopped(self):
        pidfile = self.root / 'second.txt'
        second = self.root / 'second.py'
        second.write_text(f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep(47)\n")
        first = self.root / 'first.py'
        first.write_text('import time\ntime.sleep(47)\n')

        def check():
            subprocess.run([PYTHON, str(first)])          # stopped by the read's end
            time.sleep(0.5)                                # a check that wakes up late...
            subprocess.run([PYTHON, str(second)])          # ...and tries to start another program
            return {}
        self.addCleanup(lambda: (read._tracking.update(worker=False, stopping=False, count=0), setattr(subprocess, 'Popen', read._real_popen)))
        read.worker_mode()
        read.read_properties(str(self.media), self.plan_with(check, 1), lambda name: None, limits={'overall': 2})
        time.sleep(2)
        self.assertFalse(pidfile.exists(), 'a program was started after the read stopped')

    def test_the_chapter_reader_stops_a_program_that_runs_on_or_prints_too_much(self):
        script = self.root / 'loud.py'
        script.write_text("import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n    sys.stdout.flush()\n")
        with self.assertRaises(ValueError) as caught:
            chapter_files._run([PYTHON, str(script)], limit=20, cap=1024 * 1024)
        self.assertIn('printed more than', str(caught.exception))
        sleeper = self.root / 'sleeper.py'
        sleeper.write_text('import time\ntime.sleep(30)\n')
        started = time.monotonic()
        with self.assertRaises(ValueError):
            chapter_files._run([PYTHON, str(sleeper)], limit=1)
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(chapter_files._run([PYTHON, '-c', 'print("ok")']).strip(), b'ok')

    def test_stopping_never_waits_for_ever_on_the_list_of_programs(self):
        holding = threading.Event()

        def hold():
            with read.children_lock:
                holding.set()
                time.sleep(4)
        thread = threading.Thread(target=hold, daemon=True)
        thread.start()
        holding.wait(2)
        started = time.monotonic()
        read.stop_all()
        self.assertLess(time.monotonic() - started, 2.5)
        thread.join()

    def test_the_locale_is_stated_for_every_program_whatever_the_parent_has(self):
        script = self.script('env.py', 'import os; print(os.environ.get("LC_ALL"), os.environ.get("LANG"))')
        saved = {k: os.environ.get(k) for k in ('LC_ALL', 'LANG')}
        os.environ['LC_ALL'] = os.environ['LANG'] = 'C'
        try:
            result = read.run_tool(script)
            self.assertEqual(result.out.decode().split(), ['en_US.UTF-8', 'en_US.UTF-8'])
            read.track_programs(True)
            try:
                out = subprocess.run(script, capture_output=True, text=True).stdout
            finally:
                read.track_programs(False)
            self.assertEqual(out.split(), ['en_US.UTF-8', 'en_US.UTF-8'])
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == '__main__':
    unittest.main()
