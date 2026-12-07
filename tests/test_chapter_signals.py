# The analysis half of Suggest Chapters against generated clips (#294, package S2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Scene scores land on the truth pictures, black runs on the black pictures, silences within 10 ms, the store round
trips, the cache key follows the file, Stop and a stall leave no temporary files, a stop keeps a named partial result,
and hostile or oversize input is refused with one plain sentence. Fake FFmpeg programs stand in where a test needs a run
that is slow or stops half way. Generated files only.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_signals as signals
import chapter_suggest_fixtures as fx

TOOLS = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE}
SILENT_DB = -50


def analyse(path, cache, **more):
    return signals.analyse(dict({'source': str(path), 'cache': str(cache)}, **more), TOOLS, progress=False)


def fake_ffmpeg(folder, body):
    """A program that stands in for FFmpeg: a Python script (in the scratch folder) running `body`, which sees `sys.argv`."""
    path = Path(folder) / 'fake-ffmpeg'
    path.write_text('#!/usr/bin/python3\nimport sys, time, os\nif sys.argv[1:] == ["-version"]:\n    print("fake ffmpeg 1")\n    sys.exit(0)\n' + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clips = fx.shared()

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='signals-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cache = self.folder / 'cache'
        signals.stop_requested.clear()

    def leftovers(self):
        return [item.name for item in self.cache.iterdir() if item.name.startswith(signals.WORK_PREFIX)]


class Accuracy(Base):
    def test_scene_scores_land_on_the_truth_pictures_in_every_clip(self):
        for name, (path, truth) in self.clips.items():
            if 'frames' not in truth:
                continue
            with self.subTest(name):
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                self.assertEqual(len(found.times), fx.FRAMES)
                for index in truth['cuts']:
                    self.assertGreaterEqual(found.scene[index], 0.30, f'cut at picture {index}')
                strong = [i for i, value in enumerate(found.scene) if value >= 0.30]
                # Besides the five cuts only the one-picture flash (and the picture after it is quiet) scores high.
                self.assertEqual(sorted(set(strong) - {truth['flash']}), sorted(truth['cuts']))
                self.assertGreaterEqual(found.scene[truth['flash']], 0.9)
                fade = range(truth['fade'][0], truth['fade'][1] + 1)
                self.assertLess(max(found.scene[i] for i in fade), 0.10, 'a cross-fade is not found by scene scores')

    def test_black_pictures_are_exactly_the_black_run(self):
        for name, (path, truth) in self.clips.items():
            if 'frames' not in truth:
                continue
            with self.subTest(name):
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                black = [i for i, value in enumerate(found.black) if value >= 98]
                first, last = truth['blackRuns'][0]
                self.assertEqual(black, list(range(first, last + 1)))

    def test_silences_start_and_end_within_ten_milliseconds(self):
        for name, (path, truth) in self.clips.items():
            with self.subTest(name):
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                quiet = [index for index, level in enumerate(found.levels) if level < SILENT_DB]
                runs, first = [], None
                for index in quiet:
                    if first is None:
                        first = last = index
                    elif index == last + 1:
                        last = index
                    else:
                        runs.append((first, last))
                        first = last = index
                if first is not None:
                    runs.append((first, last))
                wanted = sorted(truth['silences'])
                self.assertEqual(len(runs), len(wanted), runs)
                for (a, b), (start, end) in zip(runs, wanted):
                    self.assertAlmostEqual(a * 0.01, start, delta=0.011)
                    self.assertAlmostEqual((b + 1) * 0.01, end, delta=0.011)

    def test_picture_times_are_the_files_own_stamps(self):
        path, _ = self.clips['23.976-mkv']
        found = signals.load(self.cache, analyse(path, self.cache)['key'])
        own = fx.picture_times(path)
        self.assertEqual(found.times, [round(item * 1_000_000_000) for item in own])

    def test_a_range_analyses_only_that_part(self):
        path, truth = self.clips['25-mkv']
        reply = analyse(path, self.cache, startNs=10_000_000_000, endNs=15_000_000_000)
        found = signals.load(self.cache, reply['key'])
        # 5 seconds at 25 pictures a second; the cut at 12.0 s is picture 50 of the range.
        self.assertEqual(len(found.times), 125)
        self.assertEqual(found.times[0], 10_000_000_000)
        self.assertGreaterEqual(found.scene[50], 0.30)
        self.assertEqual(len(found.levels), 500)
        self.assertEqual(found.header['startNs'], 10_000_000_000)

    def test_a_sound_only_file_has_levels_and_no_pictures(self):
        for name in ('sound-flac', 'sound-mp3', 'sound-aac'):
            path, truth = self.clips[name]
            with self.subTest(name):
                reply = analyse(path, self.cache)
                self.assertFalse(reply['summary']['hasPictures'])
                self.assertTrue(reply['summary']['hasSound'])
                found = signals.load(self.cache, reply['key'])
                self.assertEqual(found.times, [])
                self.assertAlmostEqual(len(found.levels) * 0.01, truth['seconds'], delta=0.1)


class Store(Base):
    def test_a_store_round_trips(self):
        path = self.cache / 'x.chapsig'
        self.cache.mkdir()
        times, scene, black = [0, 40_000_000, 80_000_000], [0, 65535, 100], [0, 5, 100]
        signature = bytes(range(144)) + bytes(144) + bytes([255]) * 144
        levels = [-1000, -250, 0]
        signals.write_store(path, {'startNs': 0}, times, scene, black, signature, levels)
        found = signals.read_store(path)
        self.assertEqual(found.times, times)
        self.assertEqual(found.black, black)
        self.assertEqual(found.signature, signature)
        self.assertEqual(found.levels, [-100.0, -25.0, 0.0])
        self.assertAlmostEqual(found.scene[1], 1.0)
        self.assertEqual(oct(path.stat().st_mode & 0o777), oct(0o600))

    def test_a_damaged_store_is_refused_with_a_plain_sentence(self):
        path, _ = self.clips['sound-flac']
        key = analyse(path, self.cache)['key']
        stored = signals.store_path(self.cache, key)
        good = stored.read_bytes()
        for damaged in (good[:20], good[:-3], good + b'x', b'', b'not a store at all', good.replace(b'MEEDYASIG1', b'MEEDYASIG2', 1)):
            stored.write_bytes(damaged)
            with self.assertRaises(ValueError) as error:
                signals.read_store(stored)
            self.assertIn('damaged', str(error.exception))

    def test_the_second_analysis_of_the_same_file_comes_from_the_store(self):
        path, _ = self.clips['sound-flac']
        first = analyse(path, self.cache)
        second = analyse(path, self.cache)
        self.assertFalse(first['cached'])
        self.assertTrue(second['cached'])
        self.assertEqual(first['key'], second['key'])

    def test_the_key_changes_when_the_file_or_the_range_changes(self):
        path, _ = self.clips['sound-flac']
        copy = self.folder / 'copy.flac'
        shutil.copy(path, copy)
        key = analyse(copy, self.cache)['key']
        self.assertNotEqual(key, analyse(copy, self.cache, startNs=1_000_000_000)['key'])
        with open(copy, 'ab') as more:
            more.write(b'\0')
        self.assertNotEqual(key, analyse(copy, self.cache)['key'])

    def test_a_damaged_store_is_analysed_again_instead_of_trusted(self):
        path, _ = self.clips['sound-flac']
        reply = analyse(path, self.cache)
        signals.store_path(self.cache, reply['key']).write_bytes(b'garbage')
        again = analyse(path, self.cache)
        self.assertFalse(again['cached'])
        signals.read_store(signals.store_path(self.cache, again['key']))

    def test_the_cache_keeps_at_most_twenty_entries_and_removes_the_oldest(self):
        self.cache.mkdir()
        for number in range(25):
            item = self.cache / f'{number:02d}.chapsig'
            item.write_bytes(b'x' * 10)
            os.utime(item, (1000 + number, 1000 + number))
        keep = self.cache / '00.chapsig'
        removed = signals.trim_cache(self.cache, keep=keep)
        names = sorted(item.name for item in self.cache.iterdir())
        self.assertEqual(len(names), 20)
        self.assertIn('00.chapsig', names, 'the entry being used is never removed')
        self.assertEqual(len(removed), 5)
        self.assertNotIn('01.chapsig', names)

    def test_the_cache_keeps_at_most_its_byte_limit(self):
        self.cache.mkdir()
        for number in range(4):
            item = self.cache / f'{number}.chapsig'
            item.write_bytes(b'x' * 1000)
            os.utime(item, (1000 + number, 1000 + number))
        signals.trim_cache(self.cache, size=2500)
        self.assertEqual(sorted(item.name for item in self.cache.iterdir()), ['2.chapsig', '3.chapsig'])

    def test_clear_removes_stores_and_nothing_else(self):
        self.cache.mkdir()
        (self.cache / 'a.chapsig').write_bytes(b'1')
        (self.cache / 'b.chapsig-partial').write_bytes(b'1')
        (self.cache / 'other.txt').write_bytes(b'1')
        self.assertEqual(signals.clear_cache(self.cache), 2)
        self.assertEqual([item.name for item in self.cache.iterdir()], ['other.txt'])

    def test_old_working_folders_of_a_killed_worker_are_swept_but_new_ones_are_not(self):
        self.cache.mkdir()
        old, new = self.cache / (signals.WORK_PREFIX + 'old'), self.cache / (signals.WORK_PREFIX + 'new')
        old.mkdir(), new.mkdir()
        os.utime(old, (1000, 1000))
        signals.sweep_leftovers(self.cache)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


class Refusals(Base):
    def run_job(self, **job):
        job.setdefault('source', str(self.clips['sound-flac'][0]))
        job.setdefault('cache', str(self.cache))
        return signals.analyse(job, TOOLS, progress=False)

    def test_bad_jobs_are_refused_with_one_plain_sentence(self):
        for job in ({'source': ''}, {'source': 5}, {'source': '/no/such/file.mkv'}, {'cache': 'relative'},
                    {'cache': ''}, {'startNs': True}, {'startNs': -1}, {'startNs': 2 ** 70}, {'startNs': 5, 'endNs': 5},
                    {'endNs': 'x'}, {'soundTrack': 99}, {'soundTrack': -1}, {'threads': 0}, {'threads': 'many'},
                    {'stallSeconds': 0}, {'source': 'a\x00b'}):
            with self.subTest(job):
                with self.assertRaises(ValueError) as error:
                    self.run_job(**job)
                self.assertNotIn('Traceback', str(error.exception))
                self.assertLess(len(str(error.exception)), 200)

    def test_missing_tools_and_a_job_that_is_not_an_object_are_refused(self):
        with self.assertRaises(ValueError):
            signals.analyse({'source': 'x', 'cache': str(self.cache)}, {}, progress=False)
        with self.assertRaises(ValueError):
            signals.analyse(['x'], TOOLS, progress=False)

    def test_a_cache_folder_that_is_a_link_is_refused(self):
        real = self.folder / 'real'
        real.mkdir()
        link = self.folder / 'link'
        link.symlink_to(real)
        with self.assertRaises(ValueError):
            self.run_job(cache=str(link))

    def test_a_file_that_is_not_media_is_refused_plainly(self):
        text = self.folder / 'not-media.mkv'
        text.write_text('this is not a video file\n' * 50)
        with self.assertRaises(ValueError) as error:
            self.run_job(source=str(text))
        self.assertLess(len(str(error.exception)), 600)
        self.assertEqual(self.leftovers(), [])

    def test_a_truncated_file_gives_an_answer_or_a_plain_sentence_and_no_leftovers(self):
        path, _ = self.clips['25-mp4']
        cut = self.folder / 'cut.mp4'
        cut.write_bytes(path.read_bytes()[:200_000])
        try:
            self.run_job(source=str(cut))
        except ValueError as error:
            self.assertNotIn('Traceback', str(error))
        self.assertEqual(self.leftovers(), [])

    def test_a_hostile_file_name_is_only_ever_an_input_argument(self):
        path, _ = self.clips['sound-flac']
        odd = self.folder / "a'b;[x]=,\\ -i $(touch pwned) `id`.flac"
        shutil.copy(path, odd)
        reply = self.run_job(source=str(odd))
        self.assertTrue(reply['summary']['hasSound'])
        self.assertFalse(Path('pwned').exists())
        self.assertFalse((self.folder / 'pwned').exists())

    def test_the_filter_text_holds_only_numbers_the_module_computed(self):
        graph = signals.picture_graph(3)
        self.assertNotIn('/', graph)
        self.assertNotIn("'", graph.replace("'gte(scene,0)'", ''))
        self.assertEqual(signals.picture_graph('3; evil'.split(';')[0]), graph)
        self.assertNotIn('movie', graph)


class Parsing(unittest.TestCase):
    def write(self, text):
        folder = tempfile.mkdtemp(prefix='parse-')
        self.addCleanup(shutil.rmtree, folder, True)
        path = Path(folder) / 'text'
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def test_odd_values_are_safe(self):
        path = self.write('frame:0 pts:0\nlavfi.scene_score=nan\nlavfi.blackframe.pblack=1e999\nframe:1\n'
                          'lavfi.scene_score=9999\nlavfi.blackframe.pblack=-5\nframe:2\nlavfi.scene_score=banana\n'
                          'lavfi.blackframe.pblack=99.9\n\x00\xff garbage\nlavfi.scene_score=0.5\n')
        scene, black = signals.parse_picture_stats(path)
        self.assertEqual(scene, [0, 65535, 32768])
        self.assertEqual(black, [0, 0, 99])

    def test_level_values_are_clamped_and_unreadable_ones_are_silence(self):
        path = self.write('lavfi.astats.Overall.RMS_level=-inf\nlavfi.astats.Overall.RMS_level=nan\n'
                          'lavfi.astats.Overall.RMS_level=12.5\nlavfi.astats.Overall.RMS_level=-23.04\n'
                          'lavfi.astats.Overall.RMS_level=xyz\nlavfi.astats.Overall.RMS_level=-250\n')
        self.assertEqual(signals.parse_levels(path), [-1000, -1000, 0, -230, -1000, -1000])

    def test_oversize_text_is_refused(self):
        path = self.write('frame:0\n' * 100)
        with self.assertRaises(ValueError):
            signals.parse_picture_stats(path, cap=50)
        with self.assertRaises(ValueError):
            signals.parse_levels(self.write('lavfi.astats.Overall.RMS_level=-3\n' * 100), cap=50)

    def test_more_pictures_than_the_limit_are_refused(self):
        path = self.write('frame:0\n' * 20)
        original = signals.MAX_FRAMES
        signals.MAX_FRAMES = 10
        self.addCleanup(setattr, signals, 'MAX_FRAMES', original)
        with self.assertRaises(ValueError):
            signals.parse_picture_stats(path)


class StopAndStall(Base):
    # The fake lists picture times like the real one by reading the real clip; only the FFmpeg run is replaced.
    def run_fake(self, body, clip='25-mkv', **more):
        tools = dict(TOOLS, ffmpeg=fake_ffmpeg(self.folder, body))
        job = dict({'source': str(self.clips[clip][0]), 'cache': str(self.cache)}, **more)
        return signals.analyse(job, tools, progress=False)

    def test_a_stall_stops_the_run_and_leaves_no_temporary_files(self):
        started = time.monotonic()
        with self.assertRaises(ValueError) as error:
            self.run_fake('time.sleep(60)\n', stallSeconds=1)
        self.assertIn('no progress', str(error.exception))
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(self.leftovers(), [])

    def test_a_stop_before_anything_was_read_says_so_and_leaves_nothing(self):
        threading.Timer(0.6, signals.stop_requested.set).start()
        with self.assertRaises(signals.Stopped) as error:
            self.run_fake('time.sleep(60)\n')
        self.assertIn('Stopped at your request', str(error.exception))
        self.assertEqual(self.leftovers(), [])
        self.assertEqual([item.name for item in self.cache.iterdir()], [])

    PARTIAL = (
        "raw = sys.argv[-1]\n"
        "with open(raw, 'wb') as out:\n"
        "    out.write(bytes(144 * 50))\n"
        "for number in range(50):\n"
        "    print(f'frame:{number}    pts:{number}       pts_time:0')\n"
        "    print('lavfi.scene_score=0.9' if number == 20 else 'lavfi.scene_score=0.0')\n"
        "    print('lavfi.blackframe.pblack=0')\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n")

    def test_a_stop_keeps_what_was_read_as_a_named_partial_result(self):
        threading.Timer(1.5, signals.stop_requested.set).start()
        reply = self.run_fake(self.PARTIAL)
        self.assertTrue(reply['partial'])
        found = signals.load(self.cache, reply['key'])
        self.assertEqual(len(found.times), 50)
        self.assertAlmostEqual(found.scene[20], 0.9, places=3)
        self.assertTrue(signals.store_path(self.cache, reply['key'], True).exists())
        self.assertFalse(signals.store_path(self.cache, reply['key']).exists(), 'a partial result is never a complete one')
        self.assertEqual(self.leftovers(), [])
        # The partial result is not served as the answer of a later full analysis.
        signals.stop_requested.clear()
        full = analyse(self.clips['25-mkv'][0], self.cache)
        self.assertFalse(full['cached'])
        self.assertFalse(full['partial'])

    def test_a_sigterm_to_the_worker_ends_it_and_its_program_and_leaves_no_temporary_files(self):
        fake = fake_ffmpeg(self.folder, 'time.sleep(60)\n')
        code = ("import sys; sys.path.insert(0, %r)\nimport chapter_signals as s\n"
                "tools = {'ffmpeg': %r, 'ffprobe': %r}\n"
                "s.analyse_job({'source': %r, 'cache': %r, 'tools': tools})\n"
                % (str(ROOT / 'src'), fake, fx.FFPROBE, str(self.clips['25-mkv'][0]), str(self.cache)))
        process = subprocess.Popen([sys.executable, '-B', '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not any(self.cache.glob(signals.WORK_PREFIX + '*')):
            time.sleep(0.05)
        time.sleep(0.5)
        process.terminate()
        process.communicate(timeout=20)
        self.assertNotEqual(process.returncode, None)
        time.sleep(0.2)
        self.assertEqual(self.leftovers(), [])
        listed = subprocess.run(['/usr/bin/pgrep', '-f', fake], capture_output=True, text=True).stdout.split()
        self.assertEqual(listed, [], 'the fake FFmpeg is still running')

    def test_progress_lines_never_go_back(self):
        path, _ = self.clips['25-mkv']
        code = ("import sys; sys.path.insert(0, %r)\nimport chapter_signals as s, job_progress\n"
                "tools = {'ffmpeg': %r, 'ffprobe': %r}\n"
                "s.analyse_job({'source': %r, 'cache': %r, 'tools': tools})\n"
                % (str(ROOT / 'src'), fx.FFMPEG, fx.FFPROBE, str(path), str(self.cache)))
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        values = [float(line.split('=')[1]) for line in done.stdout.splitlines() if line.startswith('MEEDYA_PROGRESS=')]
        self.assertTrue(values, 'no progress line')
        self.assertEqual(values, sorted(values))
        self.assertLess(max(values), 1.0)
        self.assertTrue(any(line.startswith('MEEDYA_STEP=') for line in done.stdout.splitlines()))


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Memory(unittest.TestCase):
    def test_a_4k_clip_is_analysed_in_under_a_gigabyte(self):
        folder = Path(tempfile.mkdtemp(prefix='signals-4k-'))
        self.addCleanup(shutil.rmtree, folder, True)
        clip = folder / 'uhd.mkv'
        fx.run(fx.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=3840x2160:r=25:d=3',
               '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params', 'log-level=error', '-pix_fmt', 'yuv420p10le',
               clip)
        code = ("import resource, sys; sys.path.insert(0, %r)\nimport chapter_signals as s\n"
                "r = s.analyse({'source': %r, 'cache': %r, 'threads': 4}, {'ffmpeg': %r, 'ffprobe': %r}, progress=False)\n"
                "print(r['summary']['pictures'], resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,"
                " resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)\n"
                % (str(ROOT / 'src'), str(clip), str(folder / 'cache'), fx.FFMPEG, fx.FFPROBE))
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        pictures, children, own = done.stdout.split()
        self.assertEqual(int(pictures), 75)
        # macOS reports the largest size in bytes; Linux in kilobytes.
        scale = 1 if sys.platform == 'darwin' else 1024
        self.assertLess(int(children) * scale, 1024 ** 3)
        self.assertLess(int(own) * scale, 1024 ** 3)


if __name__ == '__main__':
    unittest.main()
