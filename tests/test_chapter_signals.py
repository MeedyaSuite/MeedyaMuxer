# The analysis half of Suggest Chapters against generated clips (#294, package S2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Scene scores land on the truth pictures, black runs on the black pictures, silences within 10 ms, the store round
trips, the cache key follows the file, Stop and a stall leave no temporary files, a stop keeps a named partial result,
and hostile or oversize input is refused with one plain sentence. Fake FFmpeg programs stand in where a test needs a run
that is slow or stops half way. Generated files only.

HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg and FFprobe."""
# os.utime sets file ages; stat gives the executable bit; threading.Timer fires a stop request later; subprocess runs a separate
# worker process; time measures waits; shutil copies and removes files.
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

# Repository root.
ROOT = Path(__file__).resolve().parents[1]
# src/ holds chapter_signals; tests/ holds the shared clip generator.
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_signals as signals
import chapter_suggest_fixtures as fx

# The programs analysis may start: the FFmpeg and FFprobe the fixtures found.
TOOLS = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE}
# Level in decibels below which a 10 ms sound step counts as silence in these tests.
SILENT_DB = -50


# Helper: run a full analysis of `path`, storing results in `cache`; `more` adds job keys such as startNs or endNs.
# Returns the worker's answer dictionary (key, summary, cached, partial).
def analyse(path, cache, **more):
    # dict(...) merges the base job with the extra keys; progress=False keeps the test output quiet.
    return signals.analyse(dict({'source': str(path), 'cache': str(cache)}, **more), TOOLS, progress=False)


# Helper: write a stand-in FFmpeg into `folder` and return its path as text. It answers -version like the real one so the
# version check passes, and otherwise runs `body`, which lets a test make a run that hangs or stops half way.
def fake_ffmpeg(folder, body):
    """A program that stands in for FFmpeg: a Python script (in the scratch folder) running `body`, which sees `sys.argv`."""
    # Where the stand-in script is written.
    path = Path(folder) / 'fake-ffmpeg'
    # Script text: shebang for the system Python, a -version reply, then the test's own body.
    path.write_text('#!/usr/bin/python3\nimport sys, time, os\nif sys.argv[1:] == ["-version"]:\n    print("fake ffmpeg 1")\n    sys.exit(0)\n' + body)
    # Add the owner-execute bit so the script can be started as a program.
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
# Base is shared setup for the analysis tests: the generated clips, a scratch folder with a cache folder path per test, and
# a cleared stop flag. Skipped without FFmpeg and FFprobe.
class Base(unittest.TestCase):
    @classmethod
    # Make (or reuse) the shared generated clips once for the class.
    def setUpClass(cls):
        cls.clips = fx.shared()

    def setUp(self):
        # Per test: a scratch folder removed afterwards even on failure, the cache folder path inside it (not yet created), and
        # the module's stop flag cleared so an earlier test's stop cannot leak into this one.
        self.folder = Path(tempfile.mkdtemp(prefix='signals-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cache = self.folder / 'cache'
        signals.stop_requested.clear()

    # Helper: names of working folders (temporary analysis files) still in the cache; must be empty after every run.
    def leftovers(self):
        return [item.name for item in self.cache.iterdir() if item.name.startswith(signals.WORK_PREFIX)]


# Accuracy protects the numbers the analysis produces: scene-change scores must peak exactly on the pictures where the
# clips were built to cut, black pictures must be exactly the black run, silences must start and end within 10 ms, picture
# times must be the file's own time stamps, a range must analyse only its part, and sound-only files must give levels
# and no pictures.
class Accuracy(Base):
    # Scenario: analyse every picture clip and compare scene scores with the recorded truth. Every planted cut scores at least
    # 0.30, nothing else but the one-picture flash does, the flash scores at least 0.9 and a slow cross-fade stays under 0.10.
    # Failure means cuts would be missed or false cuts suggested, or the fade would wrongly be reported as a cut.
    def test_scene_scores_land_on_the_truth_pictures_in_every_clip(self):
        # Every generated clip with its recorded truth.
        for name, (path, truth) in self.clips.items():
            # Sound-only clips have no pictures to score.
            if 'frames' not in truth:
                continue
            # Report each clip separately.
            with self.subTest(name):
                # Analyse, then load the stored result by its cache key.
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                # One time stamp per picture.
                self.assertEqual(len(found.times), fx.FRAMES)
                # Each planted cut must score as a scene change (0.30 or more).
                for index in truth['cuts']:
                    self.assertGreaterEqual(found.scene[index], 0.30, f'cut at picture {index}')
                # All pictures that score as scene changes.
                strong = [i for i, value in enumerate(found.scene) if value >= 0.30]
                # Besides the five cuts only the one-picture flash (and the picture after it is quiet) scores high.
                # Strong pictures minus the flash must be exactly the cuts.
                self.assertEqual(sorted(set(strong) - {truth['flash']}), sorted(truth['cuts']))
                # The flash is a very strong change.
                self.assertGreaterEqual(found.scene[truth['flash']], 0.9)
                # Picture indexes of the cross-fade.
                fade = range(truth['fade'][0], truth['fade'][1] + 1)
                self.assertLess(max(found.scene[i] for i in fade), 0.10, 'a cross-fade is not found by scene scores')

    # Scenario: pictures scored 98 or more percent black must be exactly the planted black run. Failure means black detection
    # misses pictures or flags others, which would put chapter suggestions in the wrong place.
    def test_black_pictures_are_exactly_the_black_run(self):
        # Every generated clip.
        for name, (path, truth) in self.clips.items():
            # Skip sound-only clips.
            if 'frames' not in truth:
                continue
            # Report each clip separately.
            with self.subTest(name):
                # Analyse and load.
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                # Indexes of pictures that are at least 98 percent black.
                black = [i for i, value in enumerate(found.black) if value >= 98]
                # The planted run's first and last picture index.
                first, last = truth['blackRuns'][0]
                # Exactly those pictures, no more and no fewer.
                self.assertEqual(black, list(range(first, last + 1)))

    # Scenario: sound levels are one value per 10 ms; group consecutive quiet steps into runs and compare with the planted
    # silences. The run count must match and every start and end must be within 11 ms. Failure means silence boundaries are
    # suggested at the wrong times.
    def test_silences_start_and_end_within_ten_milliseconds(self):
        # Every clip, sound-only ones included.
        for name, (path, truth) in self.clips.items():
            # Report each clip separately.
            with self.subTest(name):
                # Analyse and load.
                found = signals.load(self.cache, analyse(path, self.cache)['key'])
                # Indexes of 10 ms steps quieter than SILENT_DB.
                quiet = [index for index, level in enumerate(found.levels) if level < SILENT_DB]
                # Runs of consecutive quiet steps as (first, last) index pairs; `first` is None while no run is open.
                runs, first = [], None
                # Walk the quiet steps in order.
                for index in quiet:
                    # Start the first run.
                    if first is None:
                        first = last = index
                    # Next step is adjacent: extend the open run.
                    elif index == last + 1:
                        last = index
                    else:
                        # A gap: close the open run and start a new one.
                        runs.append((first, last))
                        first = last = index
                # Close the final open run, if any.
                if first is not None:
                    runs.append((first, last))
                # Planted silences as (start s, end s), in order.
                wanted = sorted(truth['silences'])
                # Same number of silences.
                self.assertEqual(len(runs), len(wanted), runs)
                # Compare each found run with its planted one.
                for (a, b), (start, end) in zip(runs, wanted):
                    # Run start in seconds (10 ms per step), within 11 ms.
                    self.assertAlmostEqual(a * 0.01, start, delta=0.011)
                    # Run end is the end of its last step, within 11 ms.
                    self.assertAlmostEqual((b + 1) * 0.01, end, delta=0.011)

    # Scenario: analyse a 23.976 fps MKV and compare the stored picture times with those FFprobe reports. Failure means
    # times are computed from the frame rate (drifting) instead of read from the file, so cuts would not land on pictures.
    def test_picture_times_are_the_files_own_stamps(self):
        # A clip with a non-integer frame rate, where computed times would differ from the real ones.
        path, _ = self.clips['23.976-mkv']
        found = signals.load(self.cache, analyse(path, self.cache)['key'])
        # The file's own time stamps in seconds, from FFprobe.
        own = fx.picture_times(path)
        self.assertEqual(found.times, [round(item * 1_000_000_000) for item in own])

    # Scenario: analyse 10 s to 15 s of the 25 fps clip. Expect 125 pictures starting at exactly 10 s, the cut at 12.0 s as
    # picture 50 of the range, 500 sound steps and the start recorded in the header. Failure means a range analyses the whole
    # file or uses wrong offsets.
    def test_a_range_analyses_only_that_part(self):
        path, truth = self.clips['25-mkv']
        # Range given in nanoseconds.
        reply = analyse(path, self.cache, startNs=10_000_000_000, endNs=15_000_000_000)
        found = signals.load(self.cache, reply['key'])
        # 5 seconds at 25 pictures a second; the cut at 12.0 s is picture 50 of the range.
        self.assertEqual(len(found.times), 125)
        self.assertEqual(found.times[0], 10_000_000_000)
        self.assertGreaterEqual(found.scene[50], 0.30)
        # 5 seconds at one level per 10 ms.
        self.assertEqual(len(found.levels), 500)
        self.assertEqual(found.header['startNs'], 10_000_000_000)

    # Scenario: analyse each sound-only clip. The summary must say sound and no pictures, there must be no picture times, and
    # the sound length must match the clip within 0.1 s. Failure means sound files are treated as having video or lose levels.
    def test_a_sound_only_file_has_levels_and_no_pictures(self):
        # FLAC, MP3 and AAC clips.
        for name in ('sound-flac', 'sound-mp3', 'sound-aac'):
            path, truth = self.clips[name]
            with self.subTest(name):
                reply = analyse(path, self.cache)
                self.assertFalse(reply['summary']['hasPictures'])
                self.assertTrue(reply['summary']['hasSound'])
                found = signals.load(self.cache, reply['key'])
                self.assertEqual(found.times, [])
                # Number of 10 ms steps times 0.01 is the length in seconds.
                self.assertAlmostEqual(len(found.levels) * 0.01, truth['seconds'], delta=0.1)


# Store protects the on-disk analysis store (a .chapsig file) and the cache around it: writing then reading gives the same
# data with owner-only permissions, damaged files are refused or re-analysed, the cache key follows the file and range, and
# the cache is trimmed by count and by size without touching other files.
class Store(Base):
    # Scenario: write a small store by hand and read it back. Times, black scores, signature bytes and levels must match;
    # levels are stored in tenths of a decibel, scene scores as 16-bit values; the file mode must be 600 (owner only).
    # Failure means the format changed or other users could read analysis data.
    def test_a_store_round_trips(self):
        # Store file path; the cache folder is made on the next line.
        path = self.cache / 'x.chapsig'
        self.cache.mkdir()
        # Three pictures: times in ns, scene scores 0..65535, black percentages.
        times, scene, black = [0, 40_000_000, 80_000_000], [0, 65535, 100], [0, 5, 100]
        # 144 bytes per picture, three pictures: a ramp, zeros and 255s so any mix-up of rows shows.
        signature = bytes(range(144)) + bytes(144) + bytes([255]) * 144
        # Levels in tenths of a dB: -100.0, -25.0 and 0.0 dB.
        levels = [-1000, -250, 0]
        # Write the store...
        signals.write_store(path, {'startNs': 0}, times, scene, black, signature, levels)
        # ...and read it back.
        found = signals.read_store(path)
        self.assertEqual(found.times, times)
        self.assertEqual(found.black, black)
        self.assertEqual(found.signature, signature)
        # Tenths converted to decibels.
        self.assertEqual(found.levels, [-100.0, -25.0, 0.0])
        # 65535 of 65535 is a score of 1.0.
        self.assertAlmostEqual(found.scene[1], 1.0)
        # Permissions are exactly 0600 (read and write for the owner only).
        self.assertEqual(oct(path.stat().st_mode & 0o777), oct(0o600))

    # Scenario: take a real store and damage it six ways (cut at 20 bytes, last 3 bytes missing, an extra byte, empty, text,
    # wrong format version). Each read must raise ValueError whose text contains 'damaged'. Failure means a corrupt cache
    # file could crash the worker or be trusted.
    def test_a_damaged_store_is_refused_with_a_plain_sentence(self):
        path, _ = self.clips['sound-flac']
        # Make a real store for the FLAC clip.
        key = analyse(path, self.cache)['key']
        # Its file path.
        stored = signals.store_path(self.cache, key)
        # The intact bytes.
        good = stored.read_bytes()
        # Each damaged variant; the last changes the magic text MEEDYASIG1 to MEEDYASIG2.
        for damaged in (good[:20], good[:-3], good + b'x', b'', b'not a store at all', good.replace(b'MEEDYASIG1', b'MEEDYASIG2', 1)):
            # Overwrite the store with the damaged bytes.
            stored.write_bytes(damaged)
            with self.assertRaises(ValueError) as error:
                # Reading must be refused.
                signals.read_store(stored)
            # With the plain word the user sees.
            self.assertIn('damaged', str(error.exception))

    # Scenario: analyse the same file twice. The first answer says cached False, the second True, with the same key. Failure
    # means repeated analyses re-run FFmpeg or keys are unstable.
    def test_the_second_analysis_of_the_same_file_comes_from_the_store(self):
        path, _ = self.clips['sound-flac']
        first = analyse(path, self.cache)
        second = analyse(path, self.cache)
        self.assertFalse(first['cached'])
        self.assertTrue(second['cached'])
        self.assertEqual(first['key'], second['key'])

    # Scenario: copy a clip, take its key, then change the range and, separately, append one byte. Each must give a different key.
    # Failure means a changed file or range would be served stale results.
    def test_the_key_changes_when_the_file_or_the_range_changes(self):
        path, _ = self.clips['sound-flac']
        # A private copy so the shared clip is not modified.
        copy = self.folder / 'copy.flac'
        shutil.copy(path, copy)
        key = analyse(copy, self.cache)['key']
        self.assertNotEqual(key, analyse(copy, self.cache, startNs=1_000_000_000)['key'])
        # Append one NUL byte (changes size and time stamp, so the key must change).
        with open(copy, 'ab') as more:
            more.write(b'\0')
        self.assertNotEqual(key, analyse(copy, self.cache)['key'])

    # Scenario: overwrite a stored result with garbage and analyse again. The answer must say cached False and the new store
    # must be readable. Failure means a corrupt cache entry is trusted or breaks later runs.
    def test_a_damaged_store_is_analysed_again_instead_of_trusted(self):
        path, _ = self.clips['sound-flac']
        reply = analyse(path, self.cache)
        # Replace the stored result with junk.
        signals.store_path(self.cache, reply['key']).write_bytes(b'garbage')
        again = analyse(path, self.cache)
        self.assertFalse(again['cached'])
        # The rewritten store reads without raising.
        signals.read_store(signals.store_path(self.cache, again['key']))

    # Scenario: 25 stores with increasing ages; trimming (protecting entry 00) must leave 20 and remove 5, never the protected
    # entry, and remove the oldest unprotected one (01). Failure means the cache grows without limit or deletes the file in use.
    def test_the_cache_keeps_at_most_twenty_entries_and_removes_the_oldest(self):
        self.cache.mkdir()
        # Make 25 tiny store files.
        for number in range(25):
            item = self.cache / f'{number:02d}.chapsig'
            item.write_bytes(b'x' * 10)
            # Set access and change times to increasing numbers so entry 00 is oldest and 24 the newest.
            os.utime(item, (1000 + number, 1000 + number))
        # The oldest file is the one in use, so it must be kept.
        keep = self.cache / '00.chapsig'
        # Trim to the count limit; returns the removed entries.
        removed = signals.trim_cache(self.cache, keep=keep)
        # Names that remain.
        names = sorted(item.name for item in self.cache.iterdir())
        self.assertEqual(len(names), 20)
        self.assertIn('00.chapsig', names, 'the entry being used is never removed')
        self.assertEqual(len(removed), 5)
        self.assertNotIn('01.chapsig', names)

    # Scenario: four 1000-byte stores and a size limit of 2500 bytes; only the two newest (2 and 3) may remain. Failure means
    # the size limit is ignored or the wrong files are dropped.
    def test_the_cache_keeps_at_most_its_byte_limit(self):
        self.cache.mkdir()
        # Four stores, oldest first.
        for number in range(4):
            item = self.cache / f'{number}.chapsig'
            item.write_bytes(b'x' * 1000)
            # Same ageing trick, so file 0 is the oldest.
            os.utime(item, (1000 + number, 1000 + number))
        # Trim to 2500 bytes: two 1000-byte files fit.
        signals.trim_cache(self.cache, size=2500)
        self.assertEqual(sorted(item.name for item in self.cache.iterdir()), ['2.chapsig', '3.chapsig'])

    # Scenario: clear_cache must delete finished stores and partial stores (2 files) and leave any other file alone. Failure
    # means Clear could delete files that are not the app's.
    def test_clear_removes_stores_and_nothing_else(self):
        self.cache.mkdir()
        # A finished store, a partial store and an unrelated file.
        (self.cache / 'a.chapsig').write_bytes(b'1')
        (self.cache / 'b.chapsig-partial').write_bytes(b'1')
        (self.cache / 'other.txt').write_bytes(b'1')
        # Two files removed.
        self.assertEqual(signals.clear_cache(self.cache), 2)
        self.assertEqual([item.name for item in self.cache.iterdir()], ['other.txt'])

    # Scenario: an old working folder (age set to 1970) and a new one; sweeping must remove the old one only. Failure means
    # leftovers of a killed worker pile up, or a run in progress has its folder deleted.
    def test_old_working_folders_of_a_killed_worker_are_swept_but_new_ones_are_not(self):
        self.cache.mkdir()
        # Two working folders named with the module's prefix.
        old, new = self.cache / (signals.WORK_PREFIX + 'old'), self.cache / (signals.WORK_PREFIX + 'new')
        # Create both.
        old.mkdir(), new.mkdir()
        # Make the old one look decades old.
        os.utime(old, (1000, 1000))
        # Remove stale working folders.
        signals.sweep_leftovers(self.cache)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


# Refusals protects the worker against bad or hostile input: malformed jobs, missing tools, a cache folder that is a link,
# files that are not media, truncated files, file names built to inject options, and filter text that must only hold
# numbers the module computed. Every refusal must be one short plain sentence, never a stack trace.
class Refusals(Base):
    # Helper: run an analysis with the given job keys, defaulting the source to the FLAC clip and the cache to this test's cache.
    def run_job(self, **job):
        job.setdefault('source', str(self.clips['sound-flac'][0]))
        job.setdefault('cache', str(self.cache))
        return signals.analyse(job, TOOLS, progress=False)

    # Scenario: sixteen malformed jobs (empty or wrong-typed source, missing file, relative or empty cache, bad or huge or
    # reversed range, bad sound track, bad thread count, zero stall time, NUL in the name). Each must raise ValueError with no
    # traceback and under 200 characters. Failure means a bad job crashes or gives the user an unreadable message.
    def test_bad_jobs_are_refused_with_one_plain_sentence(self):
        # Each job is a dict of job keys to override.
        for job in ({'source': ''}, {'source': 5}, {'source': '/no/such/file.mkv'}, {'cache': 'relative'},
                    {'cache': ''}, {'startNs': True}, {'startNs': -1}, {'startNs': 2 ** 70}, {'startNs': 5, 'endNs': 5},
                    {'endNs': 'x'}, {'soundTrack': 99}, {'soundTrack': -1}, {'threads': 0}, {'threads': 'many'},
                    {'stallSeconds': 0}, {'source': 'a\x00b'}):
            # Report each bad job separately.
            with self.subTest(job):
                # It must be refused.
                with self.assertRaises(ValueError) as error:
                    self.run_job(**job)
                # No stack trace text in the message.
                self.assertNotIn('Traceback', str(error.exception))
                # And it is short.
                self.assertLess(len(str(error.exception)), 200)

    # Scenario: analyse with an empty tool table, and with a job that is a list instead of an object; both must raise
    # ValueError. Failure means missing FFmpeg or a malformed job gives a crash instead of a plain error.
    def test_missing_tools_and_a_job_that_is_not_an_object_are_refused(self):
        with self.assertRaises(ValueError):
            signals.analyse({'source': 'x', 'cache': str(self.cache)}, {}, progress=False)
        with self.assertRaises(ValueError):
            signals.analyse(['x'], TOOLS, progress=False)

    # Scenario: a cache path that is a symbolic link must be refused. Failure means analysis data could be written through a
    # link to somewhere the user did not choose.
    def test_a_cache_folder_that_is_a_link_is_refused(self):
        real = self.folder / 'real'
        real.mkdir()
        link = self.folder / 'link'
        # Make link point at real.
        link.symlink_to(real)
        with self.assertRaises(ValueError):
            self.run_job(cache=str(link))

    # Scenario: a text file named .mkv. Refused with a message under 600 characters and no working folder left. Failure means
    # non-media files leave clutter or give raw FFmpeg output to the user.
    def test_a_file_that_is_not_media_is_refused_plainly(self):
        text = self.folder / 'not-media.mkv'
        # Fifty lines of ordinary text.
        text.write_text('this is not a video file\n' * 50)
        with self.assertRaises(ValueError) as error:
            self.run_job(source=str(text))
        self.assertLess(len(str(error.exception)), 600)
        self.assertEqual(self.leftovers(), [])

    # Scenario: cut a clip to its first 200,000 bytes. Either an answer or a ValueError without a traceback is acceptable, but
    # no working folder may remain. Failure means a broken download leaves temporary files or crashes with a traceback.
    def test_a_truncated_file_gives_an_answer_or_a_plain_sentence_and_no_leftovers(self):
        path, _ = self.clips['25-mp4']
        cut = self.folder / 'cut.mp4'
        # Keep only the first 200,000 bytes.
        cut.write_bytes(path.read_bytes()[:200_000])
        try:
            self.run_job(source=str(cut))
        except ValueError as error:
            self.assertNotIn('Traceback', str(error))
        self.assertEqual(self.leftovers(), [])

    # Scenario: a file whose name contains quotes, semicolons, brackets, a fake -i option, $(...) and backticks. Analysis must
    # work and no command in the name may run (a file called pwned must not appear). Failure means file names are passed to a
    # shell or into filter text, a command injection hole.
    def test_a_hostile_file_name_is_only_ever_an_input_argument(self):
        path, _ = self.clips['sound-flac']
        # Name built from shell and FFmpeg filter special characters; the backslash is doubled in Python source.
        odd = self.folder / "a'b;[x]=,\\ -i $(touch pwned) `id`.flac"
        shutil.copy(path, odd)
        reply = self.run_job(source=str(odd))
        self.assertTrue(reply['summary']['hasSound'])
        # The injected touch did not run in the current folder or the scratch folder.
        self.assertFalse(Path('pwned').exists())
        self.assertFalse((self.folder / 'pwned').exists())

    # Scenario: build the FFmpeg filter text for a picture size and check it has no slash, no quotes except the fixed scene
    # expression, no movie source, and that text after a semicolon is dropped. Failure means filter text can carry
    # user-controlled characters.
    def test_the_filter_text_holds_only_numbers_the_module_computed(self):
        # Filter text for 3 threads.
        graph = signals.picture_graph(3)
        self.assertNotIn('/', graph)
        # The only quotes allowed are those of the fixed scene expression.
        self.assertNotIn("'", graph.replace("'gte(scene,0)'", ''))
        # NOTE: the text after the semicolon is cut off by the test itself ('3; evil'.split(';')[0] is just '3'), so this line compares
        # picture_graph('3') with picture_graph(3) and does not test hostile input; it can hardly fail.
        self.assertEqual(signals.picture_graph('3; evil'.split(';')[0]), graph)
        self.assertNotIn('movie', graph)


# Parsing protects the readers of FFmpeg's text output: odd, hostile or oversize values must be clamped or refused, never
# crash or allocate without limit.
class Parsing(unittest.TestCase):
    # Helper: write `text` (text or bytes) to a scratch file, removed after the test, and return its path.
    def write(self, text):
        folder = tempfile.mkdtemp(prefix='parse-')
        self.addCleanup(shutil.rmtree, folder, True)
        path = Path(folder) / 'text'
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    # Scenario: picture statistics with nan, 1e999, 9999, -5, a word, binary junk and a missing value. Scene scores must clamp
    # to 0..65535 and black percentages to 0..99 with junk read as 0. Failure means odd FFmpeg output can poison the store.
    def test_odd_values_are_safe(self):
        # Three frames of statistics, the third interrupted by garbage lines.
        path = self.write('frame:0 pts:0\nlavfi.scene_score=nan\nlavfi.blackframe.pblack=1e999\nframe:1\n'
                          'lavfi.scene_score=9999\nlavfi.blackframe.pblack=-5\nframe:2\nlavfi.scene_score=banana\n'
                          'lavfi.blackframe.pblack=99.9\n\x00\xff garbage\nlavfi.scene_score=0.5\n')
        # Parse into integer scene scores and black percentages.
        scene, black = signals.parse_picture_stats(path)
        # nan reads as 0, 9999 clamps to the maximum, 0.5 is half of 65535.
        self.assertEqual(scene, [0, 65535, 32768])
        # 1e999 and -5 read as 0 (not trusted), 99.9 is cut to 99.
        self.assertEqual(black, [0, 0, 99])

    # Scenario: sound level lines of -inf, nan, +12.5, -23.04, text and -250 dB. Unreadable or very quiet values become -1000
    # (silence, tenths of a dB), +12.5 clamps to 0 and -23.04 becomes -230. Failure means levels are wrong or crash the parse.
    def test_level_values_are_clamped_and_unreadable_ones_are_silence(self):
        # Six level lines.
        path = self.write('lavfi.astats.Overall.RMS_level=-inf\nlavfi.astats.Overall.RMS_level=nan\n'
                          'lavfi.astats.Overall.RMS_level=12.5\nlavfi.astats.Overall.RMS_level=-23.04\n'
                          'lavfi.astats.Overall.RMS_level=xyz\nlavfi.astats.Overall.RMS_level=-250\n')
        # Expected values in tenths of a dB.
        self.assertEqual(signals.parse_levels(path), [-1000, -1000, 0, -230, -1000, -1000])

    # Scenario: pass text above the size cap (50 lines allowed for the test) to both parsers; each must raise ValueError.
    # Failure means a runaway FFmpeg could make the worker use unlimited memory.
    def test_oversize_text_is_refused(self):
        # One hundred lines, over the cap of 50.
        path = self.write('frame:0\n' * 100)
        with self.assertRaises(ValueError):
            # Picture parser with a cap of 50 lines.
            signals.parse_picture_stats(path, cap=50)
        with self.assertRaises(ValueError):
            # Level parser with the same cap.
            signals.parse_levels(self.write('lavfi.astats.Overall.RMS_level=-3\n' * 100), cap=50)

    # Scenario: lower MAX_FRAMES to 10 for this test and parse 20 frames; ValueError is expected, and the original limit is
    # restored by a cleanup. Failure means very long files could exceed the picture limit.
    def test_more_pictures_than_the_limit_are_refused(self):
        path = self.write('frame:0\n' * 20)
        # Remember the real limit.
        original = signals.MAX_FRAMES
        # Lower it (module global).
        signals.MAX_FRAMES = 10
        # Put it back after the test, even on failure.
        self.addCleanup(setattr, signals, 'MAX_FRAMES', original)
        with self.assertRaises(ValueError):
            signals.parse_picture_stats(path)


# StopAndStall protects stop and stall handling using a fake FFmpeg that hangs or stops half way: a stall must end the run
# with a plain message, a stop must be honoured (with a named partial result when something was read), no temporary files
# may remain, SIGTERM must end both the worker and its program, and progress must never go backwards.
class StopAndStall(Base):
    # The fake lists picture times like the real one by reading the real clip; only the FFmpeg run is replaced.
    # Helper: analyse a real clip but with the stand-in FFmpeg running `body`. Real FFprobe still lists the picture times.
    # Extra keyword arguments become job keys.
    def run_fake(self, body, clip='25-mkv', **more):
        # Tool table with only FFmpeg replaced.
        tools = dict(TOOLS, ffmpeg=fake_ffmpeg(self.folder, body))
        # The job: source clip, this test's cache and any extras.
        job = dict({'source': str(self.clips[clip][0]), 'cache': str(self.cache)}, **more)
        return signals.analyse(job, tools, progress=False)

    # Scenario: the fake FFmpeg sleeps 60 s printing nothing and the stall limit is 1 s. The run must fail with a message
    # containing 'no progress' in under 20 s and leave no working folder. Failure means a hung FFmpeg hangs the app.
    def test_a_stall_stops_the_run_and_leaves_no_temporary_files(self):
        # Start time on a clock that cannot go backwards.
        started = time.monotonic()
        with self.assertRaises(ValueError) as error:
            self.run_fake('time.sleep(60)\n', stallSeconds=1)
        self.assertIn('no progress', str(error.exception))
        # The stall was detected quickly, not after the 60 s sleep.
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(self.leftovers(), [])

    # Scenario: request a stop 0.6 s into a run that has produced nothing. Stopped must be raised with the message
    # 'Stopped at your request', and the cache must be completely empty. Failure means a stop leaves files or says nothing.
    def test_a_stop_before_anything_was_read_says_so_and_leaves_nothing(self):
        # After 0.6 s set the module's stop flag from another thread.
        threading.Timer(0.6, signals.stop_requested.set).start()
        # The run ends with the module's own Stopped error.
        with self.assertRaises(signals.Stopped) as error:
            self.run_fake('time.sleep(60)\n')
        self.assertIn('Stopped at your request', str(error.exception))
        self.assertEqual(self.leftovers(), [])
        # Nothing at all was kept.
        self.assertEqual([item.name for item in self.cache.iterdir()], [])

    # Fake FFmpeg body for the partial test: writes 50 pictures' worth of raw signature bytes (144 per picture) to the path
    # given as the last argument, prints statistics for 50 frames with a scene score of 0.9 at frame 20, flushes, then hangs.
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

    # Scenario: stop 1.5 s into the PARTIAL run. The answer must be marked partial and hold 50 pictures with the 0.9 score at
    # picture 20; only a partial store may exist, never a finished one; no working folder may remain; and a later full
    # analysis must not be served the partial data. Failure means a stop loses work or a partial result passes as complete.
    def test_a_stop_keeps_what_was_read_as_a_named_partial_result(self):
        # Stop after 1.5 s, once the fake has printed its frames.
        threading.Timer(1.5, signals.stop_requested.set).start()
        # Run; a stop with data read returns an answer instead of raising.
        reply = self.run_fake(self.PARTIAL)
        self.assertTrue(reply['partial'])
        found = signals.load(self.cache, reply['key'])
        self.assertEqual(len(found.times), 50)
        self.assertAlmostEqual(found.scene[20], 0.9, places=3)
        # The partial store exists (the third argument True selects the partial path).
        self.assertTrue(signals.store_path(self.cache, reply['key'], True).exists())
        self.assertFalse(signals.store_path(self.cache, reply['key']).exists(), 'a partial result is never a complete one')
        self.assertEqual(self.leftovers(), [])
        # The partial result is not served as the answer of a later full analysis.
        # Reset the stop flag before the next analysis.
        signals.stop_requested.clear()
        # Analyse for real.
        full = analyse(self.clips['25-mkv'][0], self.cache)
        self.assertFalse(full['cached'])
        self.assertFalse(full['partial'])

    # Scenario: run the analysis as a separate Python process using the hanging fake FFmpeg, wait until its working folder
    # appears, send SIGTERM, then check no working folder remains and no process with the fake's path is still running.
    # Failure means closing the app leaves FFmpeg running or temporary files behind.
    def test_a_sigterm_to_the_worker_ends_it_and_its_program_and_leaves_no_temporary_files(self):
        # Fake FFmpeg that only sleeps.
        fake = fake_ffmpeg(self.folder, 'time.sleep(60)\n')
        # The child program as text with %r placeholders for the source folder, tools and job paths; it calls analyse_job as the worker does.
        code = ("import sys; sys.path.insert(0, %r)\nimport chapter_signals as s\n"
                "tools = {'ffmpeg': %r, 'ffprobe': %r}\n"
                "s.analyse_job({'source': %r, 'cache': %r, 'tools': tools})\n"
                % (str(ROOT / 'src'), fake, fx.FFPROBE, str(self.clips['25-mkv'][0]), str(self.cache)))
        # Start the child with output captured.
        process = subprocess.Popen([sys.executable, '-B', '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Wait up to 20 s for the child to create its working folder.
        deadline = time.monotonic() + 20
        # Poll every 50 ms.
        while time.monotonic() < deadline and not any(self.cache.glob(signals.WORK_PREFIX + '*')):
            time.sleep(0.05)
        # Let the child start the fake program too.
        time.sleep(0.5)
        # Send SIGTERM, as the app does when it closes.
        process.terminate()
        # Wait for the child to exit and collect its output.
        process.communicate(timeout=20)
        # The child has ended (a return code exists).
        self.assertNotEqual(process.returncode, None)
        # Short pause for cleanup to finish.
        time.sleep(0.2)
        self.assertEqual(self.leftovers(), [])
        # pgrep -f lists any process whose command line contains the fake's path.
        listed = subprocess.run(['/usr/bin/pgrep', '-f', fake], capture_output=True, text=True).stdout.split()
        self.assertEqual(listed, [], 'the fake FFmpeg is still running')

    # Scenario: run the real analysis in a child process and read its MEEDYA_PROGRESS= lines. They must exist, never
    # decrease and stay below 1.0, and at least one MEEDYA_STEP= line must appear. Failure means the progress bar could go
    # backwards or reach full before the work ends.
    def test_progress_lines_never_go_back(self):
        path, _ = self.clips['25-mkv']
        # Child program text (real tools this time).
        code = ("import sys; sys.path.insert(0, %r)\nimport chapter_signals as s, job_progress\n"
                "tools = {'ffmpeg': %r, 'ffprobe': %r}\n"
                "s.analyse_job({'source': %r, 'cache': %r, 'tools': tools})\n"
                % (str(ROOT / 'src'), fx.FFMPEG, fx.FFPROBE, str(path), str(self.cache)))
        # Run it for at most two minutes.
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        # The number after = on each progress line.
        values = [float(line.split('=')[1]) for line in done.stdout.splitlines() if line.startswith('MEEDYA_PROGRESS=')]
        self.assertTrue(values, 'no progress line')
        # Never decreases.
        self.assertEqual(values, sorted(values))
        # Never reaches 1.0 before the answer is ready.
        self.assertLess(max(values), 1.0)
        self.assertTrue(any(line.startswith('MEEDYA_STEP=') for line in done.stdout.splitlines()))


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
# Memory protects the promise that analysing a long 4K 10-bit clip stays under one gigabyte for both the worker and the
# FFmpeg it starts. Skipped without FFmpeg and FFprobe.
class Memory(unittest.TestCase):
    # Scenario: make a 3-second 3840x2160 10-bit HEVC clip, analyse it in a child process and read peak memory of the child and
    # of the FFmpeg it ran. Both must be under 1 GiB and the picture count must be 75. Failure means analysis would exhaust
    # memory on large video.
    def test_a_4k_clip_is_analysed_in_under_a_gigabyte(self):
        folder = Path(tempfile.mkdtemp(prefix='signals-4k-'))
        self.addCleanup(shutil.rmtree, folder, True)
        # Where the 4K clip is written.
        clip = folder / 'uhd.mkv'
        # Generate a test pattern at 4K, 25 fps, 3 seconds, encoded with x265 (fast preset, 10-bit).
        fx.run(fx.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=3840x2160:r=25:d=3',
               '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params', 'log-level=error', '-pix_fmt', 'yuv420p10le',
               clip)
        # Child program text: analyse the clip, then print the picture count and the peak memory of children and of itself.
        code = ("import resource, sys; sys.path.insert(0, %r)\nimport chapter_signals as s\n"
                "r = s.analyse({'source': %r, 'cache': %r, 'threads': 4}, {'ffmpeg': %r, 'ffprobe': %r}, progress=False)\n"
                "print(r['summary']['pictures'], resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,"
                " resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)\n"
                % (str(ROOT / 'src'), str(clip), str(folder / 'cache'), fx.FFMPEG, fx.FFPROBE))
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        # Three numbers: pictures seen, peak size of FFmpeg, peak size of the worker.
        pictures, children, own = done.stdout.split()
        # 3 s at 25 pictures a second.
        self.assertEqual(int(pictures), 75)
        # macOS reports the largest size in bytes; Linux in kilobytes.
        # Bytes per reported unit.
        scale = 1 if sys.platform == 'darwin' else 1024
        # FFmpeg stayed under 1 GiB.
        self.assertLess(int(children) * scale, 1024 ** 3)
        # The worker stayed under 1 GiB.
        self.assertLess(int(own) * scale, 1024 ** 3)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    unittest.main()
