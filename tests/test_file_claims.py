# Check the claims that keep separate copies of MeedyaMuxer off each other's files (D-326).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: real processes race for src/engine/file_claims.py claims, and the real worker is started on a claimed file to show
# that every entry point refuses before it does anything. HOME is a scratch folder throughout; nothing real is touched.
"""Two copies never work on the same file; a crashed copy never leaves one blocked."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC / 'engine'))
import file_claims  # noqa: E402
import leftovers  # noqa: E402

# A throwaway process: waits for the "go" file, tries one claim, says how it went, and (if it won) holds it until the
# "done" file appears. argv: src folder, go file, done file, path, role.
RACER = '''
import os, sys, time
sys.path.insert(0, sys.argv[1])
import file_claims
while not os.path.exists(sys.argv[2]):
    time.sleep(0.001)
try:
    with file_claims.claim([sys.argv[4]], sys.argv[5], 'a join'):
        print('claimed', flush=True)
        while not os.path.exists(sys.argv[3]):
            time.sleep(0.005)
except file_claims.ClaimedElsewhere as error:
    print('refused ' + str(error), flush=True)
'''


# A scratch HOME for each test, and helpers that start racers in it.
class ClaimCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        home = self.base / 'home'
        home.mkdir()
        patched = patch.dict(os.environ, {'HOME': str(home), 'TMPDIR': str(self.base)})
        patched.start()
        self.addCleanup(patched.stop)
        for name in ('MEEDYA_INSTANCE', 'MEEDYA_COPY', 'MEEDYA_OTHER_COPIES'):
            os.environ.pop(name, None)

    def racer(self, go, done, path, role='source', launch='', copy=''):
        env = dict(os.environ, MEEDYA_INSTANCE=launch, MEEDYA_COPY=copy)
        process = subprocess.Popen([sys.executable, '-B', '-c', RACER, str(SRC / 'engine'), str(go), str(done), str(path), role],
                                   stdout=subprocess.PIPE, text=True, env=env)

        def end():
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()
        self.addCleanup(end)
        return process

    # Two processes, released together, over many rounds. Returns nothing; asserts one wins and one is refused.
    def race(self, first, second, role, rounds=20):
        for number in range(rounds):
            go, done = self.base / f'go-{role}-{number}', self.base / f'done-{role}-{number}'
            pair = [self.racer(go, done, first, role, 'one', '1'), self.racer(go, done, second, role, 'two', '2')]
            time.sleep(0.05)
            go.touch()
            said = [process.stdout.readline() for process in pair]
            done.touch()
            for process in pair:
                process.wait(timeout=10)
            self.assertEqual(sorted(line.split()[0] for line in said), ['claimed', 'refused'], said)


class ClaimTests(ClaimCase):
    def test_two_processes_race_for_one_source(self):
        source = self.base / 'film.mkv'
        source.touch()
        self.race(source, source, 'source')

    def test_two_processes_race_for_one_output_name_in_different_spellings(self):
        # Capitals, and an accent written as one character or two.
        first = self.base / unicodedata.normalize('NFC', 'Café Film.mkv')
        second = self.base / unicodedata.normalize('NFD', 'CAFÉ FILM.mkv')
        self.race(first, second, 'output')

    def test_a_claim_is_free_after_its_holder_is_killed(self):
        source = self.base / 'film.mkv'
        source.touch()
        go = self.base / 'go'
        go.touch()
        holder = self.racer(go, self.base / 'never', source, launch='one', copy='2')
        self.assertEqual(holder.stdout.readline().strip(), 'claimed')
        with self.assertRaises(file_claims.ClaimedElsewhere) as refused:
            with file_claims.claim([source], 'source', 'a remux'):
                pass
        self.assertEqual(str(refused.exception), 'This file (film.mkv) is being used by MeedyaMuxer copy 2 (a join). '
                         'Nothing was changed. Try again when that job has finished.')
        self.assertEqual(file_claims.held_by_other(source)['copy'], 2)
        holder.send_signal(signal.SIGKILL)
        holder.wait(timeout=10)
        self.assertIsNone(file_claims.held_by_other(source))
        with file_claims.claim([source], 'source', 'a remux'):
            pass
        self.assertEqual(list(file_claims.folder().iterdir()), [])

    def test_a_worker_keeps_the_file_after_its_app_has_died(self):
        source = self.base / 'film.mkv'
        source.touch()
        go = self.base / 'go'
        go.touch()
        app = self.racer(go, self.base / 'never', source, launch='one', copy='2')
        self.assertEqual(app.stdout.readline().strip(), 'claimed')
        worker = self.racer(go, self.base / 'never', source, launch='one', copy='2')
        self.assertEqual(worker.stdout.readline().strip(), 'claimed')
        app.kill()
        app.wait(timeout=10)
        self.assertEqual(file_claims.held_by_other(source)['copy'], 2)
        with self.assertRaises(file_claims.ClaimedElsewhere):
            with file_claims.claim([source], 'source', 'a remux'):
                pass
        worker.kill()
        worker.wait(timeout=10)
        with file_claims.claim([source], 'source', 'a remux'):
            pass
        self.assertEqual(list(file_claims.folder().iterdir()), [])

    def test_a_claims_folder_that_cannot_be_used_does_not_fail_the_job(self):
        library = Path(os.environ['HOME'], 'Library')
        library.touch()
        said = io.StringIO()
        with contextlib.redirect_stdout(said), file_claims.claim([self.base / 'a', self.base / 'b'], 'source', 'a join'):
            pass
        self.assertEqual(said.getvalue().count('files could not be claimed'), 1)

    def test_a_disk_that_cannot_lock_does_not_fail_the_job(self):
        said = io.StringIO()
        with patch.object(file_claims.fcntl, 'flock', side_effect=OSError(45, 'Operation not supported')), \
                contextlib.redirect_stdout(said), file_claims.claim([self.base / 'a'], 'source', 'a join'):
            pass
        self.assertEqual(said.getvalue().count('files could not be claimed'), 1)

    def test_the_same_copy_carries_on_and_does_not_take_over(self):
        source = self.base / 'film.mkv'
        source.touch()
        go = self.base / 'go'
        go.touch()
        holder = self.racer(go, self.base / 'never', source, launch='one', copy='1')
        self.assertEqual(holder.stdout.readline().strip(), 'claimed')
        os.environ['MEEDYA_INSTANCE'] = 'one'
        with file_claims.claim([source], 'source', 'a remux'):
            pass
        # Leaving did not remove the holder's claim.
        os.environ['MEEDYA_INSTANCE'] = 'two'
        self.assertIsNotNone(file_claims.held_by_other(source))

    def test_a_file_listed_twice_does_not_refuse_itself(self):
        source = self.base / 'film.mkv'
        source.touch()
        link = self.base / 'again.mkv'
        link.symlink_to(source)
        with file_claims.claim_all([(source, 'source'), (link, 'source'), (self.base / 'FILM.mkv', 'output')], 'a join'):
            # One file claimed once: the claim and this process's own worker claim.
            self.assertEqual(len(list(file_claims.folder().iterdir())), 2)

    def test_all_claims_are_taken_or_none(self):
        free, busy = self.base / 'free.mkv', self.base / 'busy.mkv'
        go = self.base / 'go'
        go.touch()
        holder = self.racer(go, self.base / 'never', busy, 'output', 'one', '2')
        self.assertEqual(holder.stdout.readline().strip(), 'claimed')
        with self.assertRaises(file_claims.ClaimedElsewhere) as refused:
            with file_claims.claim([free, busy], 'source', 'a join'):
                pass
        self.assertEqual(str(refused.exception), "The name busy.mkv is being used by copy 2's job. "
                         'Nothing was changed. Choose another name.')
        self.assertIsNone(file_claims.held_by_other(free))

    def test_a_held_claim_that_cannot_be_read_refuses(self):
        source = self.base / 'film.mkv'
        file_claims.folder().mkdir(parents=True)
        place = file_claims.folder() / f'{file_claims.key(source)}.claim'
        for content in (b'', b'not json', b'[1]', b'{"pid": 999999999, "launch": "one"}'):
            place.write_bytes(content)
            descriptor = os.open(place, os.O_RDWR)
            try:
                file_claims.fcntl.flock(descriptor, file_claims.fcntl.LOCK_EX)
                os.environ['MEEDYA_INSTANCE'] = 'one'
                with patch.object(file_claims, 'READ_WAIT', 0.1), self.assertRaises(file_claims.ClaimedElsewhere):
                    with file_claims.claim([source], 'source', 'a remux'):
                        pass
                self.assertEqual(file_claims.held_by_other(source), {})
            finally:
                os.close(descriptor)


# The leftover check while another copy is open.
class LeftoverTests(ClaimCase):
    def test_an_unmarked_folder_counts_as_in_use_while_another_copy_is_open(self):
        folder = self.base / '.meedya-job-abc'
        folder.mkdir()
        old = time.time() - leftovers.UNMARKED_AGE - 60
        os.utime(folder, (old, old))
        self.assertFalse(leftovers.describe(folder)['inUse'])
        os.environ['MEEDYA_OTHER_COPIES'] = '1'
        self.assertTrue(leftovers.describe(folder)['inUse'])
        self.assertEqual(leftovers.sweep([leftovers.describe(folder)], self.fail), [])
        with self.assertRaises(ValueError):
            leftovers.move_to_trash(folder, self.fail)


# The real worker, started on a file another "copy" (this test process) holds.
class WorkerEntryTests(ClaimCase):
    def run_worker(self, *arguments, settings=None):
        extra = ['--settings-input'] if settings is not None else []
        given = json.dumps(dict({'key': '', 'pin': ''}, **settings)) + '\n' if settings is not None else ''
        env = dict(os.environ, MEEDYA_INSTANCE='other-launch', MEEDYA_COPY='2')
        return subprocess.run([sys.executable, '-B', str(SRC / 'engine' / 'remux_helper.py'), *extra, *arguments], input=given,
                              capture_output=True, text=True, env=env, timeout=120)

    def test_every_entry_point_that_works_on_a_file_refuses_a_claimed_one(self):
        source = self.base / 'film.mkv'
        source.write_bytes(b'not a film')
        output = str(self.base / 'out.mkv')
        cases = {
            'remux': (['--job', json.dumps({'source': str(source), 'destination': output})], None),
            'batch remux': (['--batch', '--job', json.dumps({'source': str(source), 'destination': output})], None),
            'join': (['--join', json.dumps({'sources': [str(source), str(source)], 'destination': output})], None),
            'metadata': (['--metadata', str(source)], None),
            'metadata save': (['--metadata-edit', str(source)], {'metadataEdits': '{}'}),
            'look-up and tag': (['--metadata-lookup', json.dumps({'source': str(source), 'destination': str(self.base)})], None),
            'chapter save': (['--save-chapters', json.dumps({'source': str(source)})], None),
            'advanced': ([str(source)], None),
        }
        with file_claims.claim([source], 'source', 'a join'):
            for name, (arguments, settings) in cases.items():
                with self.subTest(name):
                    done = self.run_worker(*arguments, settings=settings)
                    self.assertEqual(done.returncode, file_claims.CLAIMED_STATUS, done.stdout + done.stderr)
                    self.assertIn('This file (film.mkv) is being used by', done.stderr)
                    self.assertEqual(done.stdout, '')
        self.assertEqual(source.read_bytes(), b'not a film')
        self.assertEqual(sorted(path.name for path in self.base.iterdir()), ['film.mkv', 'home'])

    def test_the_worker_refuses_a_claimed_output_name(self):
        source, output = self.base / 'film.mkv', self.base / 'out.mkv'
        source.touch()
        with file_claims.claim([output], 'output', 'a remux'):
            done = self.run_worker('--job', json.dumps({'source': str(source), 'destination': str(output)}))
        self.assertEqual(done.returncode, file_claims.CLAIMED_STATUS, done.stderr)
        self.assertIn('The name out.mkv is being used by', done.stderr)
        # The source claim taken before the refusal was let go.
        self.assertIsNone(file_claims.held_by_other(source))


if __name__ == '__main__':
    unittest.main()
