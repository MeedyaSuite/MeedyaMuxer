# Hostile, oversized and fuzz tests for the .meedyameta reader: the generated cases of the shared vectors, no network, no write (#409).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A hostile .meedyameta file must never crash, hang, write anything, or reach the network (spec 16.7, D-257).

The `generated` cases of tests/vectors/meedyameta/index.json are built here, because storing them would make the
repository large: a 1 GiB sparse file, 70 MiB of tags, items over each size ceiling, 65 entries, a FIFO, a link, deep
nesting. A seeded mutation fuzzer then damages the valid vectors thousands of times; every result must be a plain
refusal or a normal read, inside a time limit. Set MEEDYAMETA_QUICK=1 to skip the one 256 MiB case (g04).

HOME and TMPDIR should be scratch folders when this runs (the test makes its own temporary folders in TMPDIR)."""
# base64 builds the data strings of the big items.
import base64
# hashlib gives the keys of the big items.
import hashlib
# json builds the small documents.
import json
# os makes the FIFO, the sparse file and the link.
import os
# Path builds paths.
from pathlib import Path
# random with a fixed seed makes the fuzzer repeatable.
import random
# resource and subprocess measure the peak memory of the biggest cases in a child process.
import resource
import subprocess
# shutil removes the scratch folders.
import shutil
# socket is patched to prove nothing opens a connection.
import socket
# sys.path lets the test import the worker modules.
import sys
# tempfile makes scratch folders.
import tempfile
# time measures how long each case takes.
import time
# unittest and mock are the test framework.
import unittest
from unittest import mock

# The worker modules live in src/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The reader under test.
import meedyameta as reader

# Where the vectors are.
VECTORS = Path(__file__).resolve().parents[1] / 'tests' / 'vectors' / 'meedyameta'
# The smallest valid file, used as the base of the generated cases.
V01 = json.loads((VECTORS / 'valid' / 'v01-minimal.meedyameta').read_text(encoding='utf-8'))
# Skip the slowest case when asked.
QUICK = os.environ.get('MEEDYAMETA_QUICK') == '1'
# The time any single hostile case may take, in seconds.
LIMIT = 60.0


def refused_reason(path):
    """The reason a file is refused as a whole, or None when it is read. Raises anything else (that would be a bug)."""
    # Open and, when it opens, also check the items.
    try:
        # Context manager closes the file.
        with reader.open_manifest(path) as manifest:
            # Items are checked one at a time.
            manifest.item_report()
        # Read normally.
        return None
    # A plain refusal.
    except reader.MetaRefused as refused:
        # Its reason.
        return refused.reason


def write_document(path, doc, item=None):
    """Write `doc` as JSON; when `item` is (key, mime, size, head, role) an asset of that many bytes is streamed into `assets`.

    The item is `head` followed by zero bytes, written in chunks so no test holds a quarter of a gigabyte in memory. The
    entry's first picture is made to point at it. Returns the path."""
    # No item: plain JSON.
    if item is None:
        # Write it.
        Path(path).write_text(json.dumps(doc), encoding='utf-8')
        # Done.
        return path
    # The item's facts.
    mime, size, head, role = item
    # Hash the bytes first (head then zeros) in chunks.
    digest = hashlib.sha256(head)
    # How many zeros follow the head.
    left = size - len(head)
    # A zero block.
    block = bytes(1024 * 1024)
    # Hash the zeros.
    while left > 0:
        # A piece.
        piece = min(left, len(block))
        # Hash it.
        digest.update(block[:piece])
        # Count down.
        left -= piece
    # The key.
    key = 'sha256:' + digest.hexdigest()
    # The entry's picture.
    doc = json.loads(json.dumps(doc))
    # Point the first picture at the item.
    doc['entries'][0]['pictures'] = [{'role': role, 'asset': key}]
    # The record text up to the data.
    head_text = json.dumps(doc)[:-1] + ', "assets": {"%s": {"type": "%s", "bytes": %d, "encoding": "base64", "data": "' % (key, mime, size)
    # Write the file.
    with open(path, 'wb') as out:
        # The document so far.
        out.write(head_text.encode('utf-8'))
        # Base64 of head + zeros in multiples of 3 bytes.
        pending = head
        # Left to write after the head.
        left = size - len(head)
        # Loop until all bytes are written.
        while True:
            # Top up to a multiple of three using zeros.
            take = min(left, 3 * 262_144 - len(pending))
            # Add zeros.
            pending += bytes(take)
            # Count down.
            left -= take
            # The last piece may be any length; others are multiples of 3.
            out.write(base64.b64encode(pending))
            # Nothing left.
            if left <= 0:
                # Stop.
                break
            # Next piece starts empty.
            pending = b''
        # Close the record, the pool and the document.
        out.write(b'"}}}')
    # Done.
    return path


class GeneratedCases(unittest.TestCase):
    """The `generated` cases of the index, each built here."""

    # One scratch folder per test class.
    @classmethod
    def setUpClass(cls):
        # A private folder in TMPDIR.
        cls.folder = Path(tempfile.mkdtemp(prefix='mm-hostile-'))

    # Remove it afterwards.
    @classmethod
    def tearDownClass(cls):
        # Delete it and everything in it (it was made by this test).
        shutil.rmtree(cls.folder, ignore_errors=True)

    def check(self, name, path, reason):
        # Time the case.
        started = time.monotonic()
        # The outcome.
        found = refused_reason(path)
        # It must be the expected reason.
        self.assertEqual(found, reason, name)
        # And fast enough.
        self.assertLess(time.monotonic() - started, LIMIT, name)

    def test_g01_file_over_the_ceiling_is_refused_from_its_size_alone(self):
        # A sparse file of 1 GiB plus one byte: it uses almost no disk.
        path = self.folder / 'g01.meedyameta'
        # Create it.
        with open(path, 'wb') as file:
            # Seek past the end and write one byte.
            file.seek(1024 ** 3)
            # The last byte.
            file.write(b'x')
        # Refused before any byte is read: the time proves it.
        started = time.monotonic()
        # The reason.
        self.check('g01', path, 'too-large')
        # Under a second: nothing was read.
        self.assertLess(time.monotonic() - started, 1.0)

    def test_g02_seventy_mebibytes_of_tags_is_metadata_too_large(self):
        # 1,200 tags of 60,000 characters each is about 69 MiB.
        doc = json.loads(json.dumps(V01))
        # Fill the tags.
        doc['entries'][0]['tags'] = [{'scope': {'kind': 'file'}, 'name': 'T%d' % i, 'values': [{'text': 'x' * 60000}]} for i in range(1200)]
        # Write.
        self.check('g02', write_document(self.folder / 'g02.meedyameta', doc), 'metadata-too-large')

    def test_g03_a_still_over_fifty_million_bytes_is_item_too_large(self):
        # A JPEG signature followed by zeros, 50,000,001 bytes long, with the right key and size.
        path = write_document(self.folder / 'g03.meedyameta', V01, ('image/jpeg', 50_000_001, b'\xff\xd8\xff\xe0', 'cover-front'))
        # The file itself is fine; the item is refused.
        with reader.open_manifest(path) as manifest:
            # The one problem.
            problems = manifest.item_report()
        # Exactly this reason.
        self.assertEqual([reason for _, _, reason in problems], ['item-too-large'])

    @unittest.skipIf(QUICK, 'MEEDYAMETA_QUICK=1')
    def test_g04_animated_art_over_256_mebibytes_is_item_too_large(self):
        # An ISO base media file header (ftyp, brand isom) followed by zeros: 268,435,457 bytes.
        head = b'\x00\x00\x00\x14ftypisom\x00\x00\x02\x00isom'
        # Write it in chunks.
        path = write_document(self.folder / 'g04.meedyameta', V01, ('video/mp4', 268_435_457, head, 'cover-animated'))
        # Check.
        with reader.open_manifest(path) as manifest:
            # The problems.
            problems = manifest.item_report()
        # Refused by size.
        self.assertEqual([reason for _, _, reason in problems], ['item-too-large'])
        # Remove the big file now.
        os.unlink(path)

    def test_an_escaped_quote_in_asset_data_refuses_the_whole_file_at_once(self):
        # A valid document, then one asset's data gets a backslash-quote, which another JSON parser would read as an escaped quote.
        doc = json.loads(json.dumps(V01))
        # One asset whose data holds a backslash and then a quote (an escaped quote to any other JSON parser).
        key = 'sha256:' + '0' * 64
        # The record (the data is not valid base64 either way; the backslash must be refused first, as a whole-file fault).
        doc['assets'] = {key: {'type': 'image/jpeg', 'bytes': 4, 'encoding': 'base64', 'data': 'AAAA' + chr(92) + '"BBBB'}}
        # Write as plain JSON text.
        path = write_document(self.folder / 'backslash.meedyameta', doc)
        # Refused as not JSON, as a whole.
        self.assertEqual(refused_reason(path), 'bad-json')
        # The same with a long run of data first, so the backslash is met after several reads of the file.
        doc['assets'][key]['data'] = 'A' * 3_000_000 + chr(92) + '"BBBB'
        # Write it.
        path = write_document(self.folder / 'backslash-late.meedyameta', doc)
        # Refused too.
        self.assertEqual(refused_reason(path), 'bad-json')

    def test_g05_sixty_five_entries_is_too_many(self):
        # Copy the entry 65 times with different ids and fingerprints.
        doc = json.loads(json.dumps(V01))
        # The copies.
        entries = []
        # Make them.
        for i in range(1, 66):
            # A copy.
            entry = json.loads(json.dumps(V01['entries'][0]))
            # A new id.
            entry['entryId'] = '%032x' % i
            # A new fingerprint.
            entry['media']['fingerprint']['value'] = hashlib.sha256(str(i).encode()).hexdigest()
            # Add.
            entries.append(entry)
        # Store.
        doc['entries'] = entries
        # Check.
        self.check('g05', write_document(self.folder / 'g05.meedyameta', doc), 'too-many')

    def test_g06_one_hundred_thousand_and_one_chapters_is_too_many(self):
        # One edition.
        doc = json.loads(json.dumps(V01))
        # The chapters, as small as the schema allows.
        chapters = [{'uid': None, 'start': i, 'end': None} for i in range(100_001)]
        # The edition.
        doc['entries'][0]['editions'] = [{'uid': None, 'chapters': chapters}]
        # Check.
        self.check('g06', write_document(self.folder / 'g06.meedyameta', doc), 'too-many')

    def test_g07_chapters_nested_seventeen_deep_are_too_deep(self):
        # Build the nesting from the inside out.
        chapter = {'uid': None, 'start': 0, 'end': None}
        # Sixteen more levels make seventeen.
        for _ in range(16):
            # Wrap.
            chapter = {'uid': None, 'start': 0, 'end': None, 'children': [chapter]}
        # The document.
        doc = json.loads(json.dumps(V01))
        # One edition.
        doc['entries'][0]['editions'] = [{'uid': None, 'chapters': [chapter]}]
        # Check.
        self.check('g07', write_document(self.folder / 'g07.meedyameta', doc), 'too-deep')

    def test_g08_a_fifo_is_refused_without_hanging(self):
        # A named pipe where the manifest should be.
        path = self.folder / 'Clip.meedyameta'
        # Make it.
        os.mkfifo(path)
        # A reader that blocks would hang here; the time limit proves it does not.
        self.check('g08', path, 'not-regular-file')

    def test_g09_a_symbolic_link_is_never_followed(self):
        # A link to a perfectly valid manifest.
        target = self.folder / 'target.meedyameta'
        # Copy v01 there.
        target.write_bytes((VECTORS / 'valid' / 'v01-minimal.meedyameta').read_bytes())
        # The link.
        link = self.folder / 'link.meedyameta'
        # Make it.
        os.symlink(target, link)
        # Refused as not a regular file.
        self.check('g09', link, 'not-regular-file')
        # The target itself still opens.
        self.assertIsNone(refused_reason(target))

    def test_g09b_a_folder_is_refused(self):
        # A folder named like a manifest.
        path = self.folder / 'dir.meedyameta'
        # Make it.
        path.mkdir()
        # Refused.
        self.check('g09b', path, 'not-regular-file')

    def test_g10_one_hundred_thousand_open_brackets_are_found_by_the_scan(self):
        # 100,000 levels of [ then ].
        path = self.folder / 'g10.meedyameta'
        # Write it.
        path.write_bytes(b'[' * 100_000 + b']' * 100_000)
        # Refused as too deep, quickly, and without a recursion error.
        self.check('g10', path, 'too-deep')

    def test_g11_a_uid_above_two_to_the_64_is_a_schema_violation(self):
        # Start from v10 (largest allowed values).
        doc = json.loads((VECTORS / 'valid' / 'v10-limits-edge.meedyameta').read_text(encoding='utf-8'))
        # The first edition's uid becomes 2^64.
        doc['entries'][0]['editions'][0]['uid'] = '18446744073709551616'
        # Check.
        self.check('g11', write_document(self.folder / 'g11.meedyameta', doc), 'schema-violation')

    def test_a_hostile_file_never_writes_anything_and_never_touches_the_network(self):
        # Copy every vector into a folder, note the folder's state, read them all, and compare.
        work = self.folder / 'noop'
        # Make the folder.
        work.mkdir()
        # Copy the stored vectors.
        for path in sorted((VECTORS / 'valid').glob('*.meedyameta')) + sorted((VECTORS / 'hostile').glob('*.meedyameta')):
            # Same name.
            (work / path.name).write_bytes(path.read_bytes())

        # The state of the folder: names, sizes and modification times in nanoseconds.
        def state():
            # One tuple per entry.
            return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in work.iterdir())
        # Before.
        before = state()
        # Any connection attempt is a failure.
        def forbidden(*_args, **_kwargs):
            # Fail loudly.
            raise AssertionError('a reader opened a network connection')
        # Patch the ways to open one.
        with mock.patch.object(socket.socket, 'connect', forbidden), mock.patch.object(socket, 'create_connection', forbidden), \
                mock.patch.object(socket, 'getaddrinfo', forbidden):
            # Read each file and check its items.
            for path in sorted(work.glob('*.meedyameta')):
                # Any outcome except a crash is fine.
                refused_reason(path)
        # After: nothing was added, removed or changed.
        self.assertEqual(state(), before)

    def test_the_largest_cases_stay_within_a_memory_bound(self):
        # Measure the peak memory of a fresh process that reads the 69 MiB metadata case and the 50 MB item case.
        doc = json.loads(json.dumps(V01))
        # 69 MiB of tags.
        doc['entries'][0]['tags'] = [{'scope': {'kind': 'file'}, 'name': 'T%d' % i, 'values': [{'text': 'x' * 60000}]} for i in range(1200)]
        # Write the first file.
        first = write_document(self.folder / 'mem1.meedyameta', doc)
        # The second file: a valid 30 MB still picture, so the item is fully decoded and hashed.
        second = write_document(self.folder / 'mem2.meedyameta', V01, ('image/jpeg', 30_000_000, b'\xff\xd8\xff\xe0', 'cover-front'))
        # The child program: read, check, and print its own peak resident size.
        program = ('import sys, resource; sys.path.insert(0, %r); import meedyameta as r\n'
                   'try:\n'
                   '    with r.open_manifest(sys.argv[1]) as m: m.item_report()\n'
                   'except r.MetaRefused: pass\n'
                   'print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)\n') % str(Path(reader.__file__).parent)
        # Run it for each file.
        for path, bound in ((first, 200 * 1024 * 1024), (second, 200 * 1024 * 1024)):
            # A fresh interpreter, isolated from the environment.
            done = subprocess.run(['/usr/bin/python3', '-I', '-c', program, str(path)], capture_output=True, text=True, timeout=120)
            # It ran.
            self.assertEqual(done.returncode, 0, done.stderr)
            # macOS reports bytes.
            peak = int(done.stdout.strip())
            # Within the bound: the metadata part (up to 64 MiB) plus one item, not the whole file times a factor.
            self.assertLess(peak, bound, f'{path.name}: peak {peak / 2**20:.0f} MiB')


class Fuzzing(unittest.TestCase):
    """A seeded mutation fuzzer: damaged copies of the valid vectors are refused plainly or read, never crash, never hang."""

    def mutate(self, data, rng):
        # One of several kinds of damage.
        kind = rng.randrange(8)
        # An empty file is returned as is.
        if not data:
            # Nothing to damage.
            return data
        # A random position.
        at = rng.randrange(len(data))
        # Flip one byte.
        if kind == 0:
            # New value.
            return data[:at] + bytes([rng.randrange(256)]) + data[at + 1:]
        # Delete a range.
        if kind == 1:
            # Up to 40 bytes.
            return data[:at] + data[at + rng.randrange(1, 40):]
        # Insert random bytes.
        if kind == 2:
            # Up to 20 bytes.
            return data[:at] + bytes(rng.randrange(256) for _ in range(rng.randrange(1, 20))) + data[at:]
        # Truncate.
        if kind == 3:
            # Cut off.
            return data[:at]
        # Duplicate a range.
        if kind == 4:
            # A range.
            end = min(len(data), at + rng.randrange(1, 200))
            # Repeat it.
            return data[:end] + data[at:end] + data[end:]
        # Insert a long run of digits.
        if kind == 5:
            # Anywhere.
            return data[:at] + b'9' * rng.choice((17, 400, 5000)) + data[at:]
        # Insert a run of brackets.
        if kind == 6:
            # Open or close brackets.
            return data[:at] + rng.choice((b'[', b'{', b']', b'}')) * rng.choice((1, 70, 3000)) + data[at:]
        # Insert an escape or a quote.
        return data[:at] + rng.choice((b'\\', b'"', b'\\u', b'\\ud800', b'\\"', b'\\\\')) + data[at:]

    def test_mutated_vectors_never_crash_or_hang(self):
        # The same seed every run.
        rng = random.Random(20261207)
        # A scratch folder.
        folder = Path(tempfile.mkdtemp(prefix='mm-fuzz-'))
        # Clean up afterwards.
        try:
            # The valid vectors and a few hostile ones are the seeds.
            seeds = [p.read_bytes() for p in sorted((VECTORS / 'valid').glob('*.meedyameta')) + sorted((VECTORS / 'hostile').glob('i0[1-9]*.meedyameta'))]
            # The file the mutants are written to.
            path = folder / 'fuzz.meedyameta'
            # The slowest single case.
            slowest = 0.0
            # Count outcomes for a sanity check.
            refused = read = 0
            # Several thousand mutants.
            for _ in range(3000):
                # Pick a seed and damage it once or twice.
                data = rng.choice(seeds)
                # One to two mutations.
                for _ in range(rng.choice((1, 1, 2))):
                    # Damage.
                    data = self.mutate(data, rng)
                # Write the mutant.
                path.write_bytes(data)
                # Time it.
                started = time.monotonic()
                # Any exception other than a refusal fails the test.
                outcome = refused_reason(path)
                # Elapsed.
                slowest = max(slowest, time.monotonic() - started)
                # Count.
                if outcome is None:
                    # Read.
                    read += 1
                # Refused.
                else:
                    # Count.
                    refused += 1
            # Every case was quick.
            self.assertLess(slowest, 10.0)
            # The fuzzer really exercised both paths.
            self.assertGreater(refused, 100)
            # Some mutants (damage inside text) still read.
            self.assertGreater(read, 10)
        # Always remove the scratch folder.
        finally:
            # Delete it.
            shutil.rmtree(folder, ignore_errors=True)

    def test_every_possible_cut_of_a_small_file_is_refused_plainly(self):
        # Cut v01 at every length: each is cut-off JSON, refused for a reason, never an exception.
        data = (VECTORS / 'valid' / 'v01-minimal.meedyameta').read_bytes()
        # A scratch folder.
        folder = Path(tempfile.mkdtemp(prefix='mm-cut-'))
        # Clean up afterwards.
        try:
            # The file.
            path = folder / 'cut.meedyameta'
            # Every length below the full size (the full file minus its final newline is complete JSON, so it reads).
            for length in range(0, len(data.rstrip())):
                # Write the cut.
                path.write_bytes(data[:length])
                # A reason, and a plain one.
                self.assertIn(refused_reason(path), reader.FILE_REASONS)
        # Remove.
        finally:
            # Delete.
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
