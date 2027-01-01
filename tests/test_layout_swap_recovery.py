# Tests of the network-drive swap when the drive reports an error for a step that really happened (D-609).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A connection that drops after the server did a rename must never leave a film hidden and unnamed or called "not changed"."""
# errno: the error number of a lost connection.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import errno
# os: file operations that the tests wrap.
import os
# shutil: disk usage is patched for the WebDAV case.
import shutil
# sys: import path.
import sys
# tempfile: scratch home.
import tempfile
# unittest: the framework.
import unittest
# collections: stand-in for the disk usage tuple.
import collections
# Path: file paths.
from pathlib import Path
# patch: replace functions for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import layout_repair  # noqa: E402
import layout_repair_fixtures as fixtures  # noqa: E402
import leftovers  # noqa: E402
import output_names  # noqa: E402
import remux_helper as worker  # noqa: E402
from test_layout_worker import marker, run_in_process  # noqa: E402

# What disk_usage gives back.
Usage = collections.namedtuple('Usage', 'total used free')
# Keep the real operations.
REAL_RENAME, REAL_REPLACE = os.rename, os.replace


# True for the hidden original's name.
def hidden(name):
    return Path(name).name.startswith(layout_repair.HIDDEN_ORIGINAL)


# A rename that works and then reports a lost connection, for the moves named in `which` ('aside' = original to hidden name,
# 'in' = copy to the real name), or that fails without doing anything.
def lossy_rename(which, did=True):
    def rename(source, target, *args, **kwargs):
        kind = 'aside' if hidden(target) else 'in'
        if kind not in which:
            return REAL_RENAME(source, target, *args, **kwargs)
        if did:
            REAL_RENAME(source, target, *args, **kwargs)
        raise OSError(errno.ETIMEDOUT, 'timed out')
    return rename


# A replace of the hidden original back over the real name that works and then reports an error, or only fails.
def lossy_replace(did=True):
    def replace(source, target, *args, **kwargs):
        if hidden(source):
            if did:
                REAL_REPLACE(source, target, *args, **kwargs)
            raise OSError(errno.ETIMEDOUT, 'timed out')
        return REAL_REPLACE(source, target, *args, **kwargs)
    return replace


@unittest.skipUnless(fixtures.READY, 'FFmpeg with x264 is needed')
class SwapRecoveryTests(unittest.TestCase):
    # The shared files.
    @classmethod
    def setUpClass(cls):
        cls.files = fixtures.Files()

    # Remove them.
    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    # A scratch home, so claims never touch the real one.
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        patched = patch.dict(os.environ, {'HOME': scratch.name})
        patched.start()
        self.addCleanup(patched.stop)
        self.said = []

    # Repair a copy on a pretend SMB drive with the given patches; return (path, original bytes, result).
    def run_repair(self, *patches):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        started = [patch.object(output_names, 'filesystem_type', return_value='smbfs'), *patches]
        for item in started:
            item.start()
        try:
            result = layout_repair.repair(path, self.said.append)
        finally:
            for item in reversed(started):
                item.stop()
        return path, data, result

    # The names in the folder that belong to the app's hidden originals.
    def hidden_names(self, path):
        return [item.name for item in Path(path).parent.iterdir() if item.name.startswith(layout_repair.HIDDEN_ORIGINAL)]

    # The rename to the hidden name happens, then the connection drops: the film is put back and the message does not say "not changed".
    def test_a_set_aside_that_really_happened_is_undone(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'aside'})))
        self.assertEqual(result.state, 'failed')
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.hidden_names(path), [])
        self.assertNotIn('was not changed', result.reason)
        self.assertIn('original was put back', result.reason)

    # The same, and the way back also fails: the message names the hidden file and the real name, and the file is there.
    def test_a_set_aside_that_cannot_be_undone_is_named(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'aside'})),
                                             patch.object(layout_repair.os, 'replace', lossy_replace(did=False)))
        self.assertEqual(result.state, 'failed')
        names = self.hidden_names(path)
        self.assertEqual(len(names), 1)
        self.assertEqual((path.parent / names[0]).read_bytes(), data)
        self.assertIn(names[0], result.reason)
        self.assertIn(f'rename it back to {path.name}', result.reason)
        self.assertNotIn('was not changed', result.reason)
        self.assertTrue(layout_repair.says_where_original_is(result.reason))

    # The hidden name carries the film's own name, so a person (and Plex's tidy-up) can tell what it is.
    def test_the_hidden_name_holds_the_films_own_name(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'aside'})),
                                             patch.object(layout_repair.os, 'replace', lossy_replace(did=False)))
        name = self.hidden_names(path)[0]
        self.assertEqual(layout_repair.real_name_of(name), path.name)

    # A rename that fails without doing anything is checked and may say the file was not changed.
    def test_a_refused_set_aside_is_verified_unchanged(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'aside'}, did=False)))
        self.assertEqual(path.read_bytes(), data)
        self.assertIn('the file was not changed', result.reason)

    # The copy is renamed in and the connection drops: the original is put back over it.
    def test_a_move_in_that_really_happened_is_undone(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'in'})))
        self.assertEqual(result.state, 'failed')
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.hidden_names(path), [])
        self.assertIn('original was put back', result.reason)

    # The check of the final file fails, the put-back reports an error but really worked: the message says it is in place.
    def test_a_put_back_that_worked_despite_an_error_is_not_called_hidden(self):
        real = layout_repair._edges
        calls = []

        # The second look at the file pretends other bytes came back.
        def edges(name):
            calls.append(name)
            found = real(name)
            return found if len(calls) == 1 else (found[0], found[1], 'x', found[3])
        path, data, result = self.run_repair(patch.object(layout_repair, '_edges', edges),
                                             patch.object(layout_repair.os, 'replace', lossy_replace(did=True)))
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.hidden_names(path), [])
        self.assertIn('original was put back', result.reason)
        self.assertNotIn('hidden', result.reason)

    # The same put-back really failing: the original stays hidden and the message names it.
    def test_a_put_back_that_failed_names_the_hidden_original(self):
        real = layout_repair._edges
        calls = []

        # The second look at the file pretends other bytes came back.
        def edges(name):
            calls.append(name)
            found = real(name)
            return found if len(calls) == 1 else (found[0], found[1], 'x', found[3])
        path, data, result = self.run_repair(patch.object(layout_repair, '_edges', edges),
                                             patch.object(layout_repair.os, 'replace', lossy_replace(did=False)))
        names = self.hidden_names(path)
        self.assertEqual(len(names), 1)
        self.assertIn(names[0], result.reason)
        self.assertIn(f'rename it back to {path.name}', result.reason)

    # The clean-up names a hidden original and never removes it, even with a working folder beside it.
    def test_the_clean_up_names_a_hidden_original_and_keeps_it(self):
        path, data, result = self.run_repair(patch.object(layout_repair.os, 'rename', lossy_rename({'aside'})),
                                             patch.object(layout_repair.os, 'replace', lossy_replace(did=False)))
        names = self.hidden_names(path)
        said = []
        leftovers.tidy(path.parent, said.append)
        self.assertTrue(any(f'hidden original found: {names[0]}' in line and f'rename it back to {path.name}' in line
                            for line in said), said)
        self.assertEqual(self.hidden_names(path), names)
        self.assertEqual((path.parent / names[0]).read_bytes(), data)

    # A hidden name without the film's name (too long) still gets named, with "its own name".
    def test_a_hidden_original_without_a_name_is_still_named(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / f'{layout_repair.HIDDEN_ORIGINAL}abc123.mp4').write_bytes(b'x')
        said = []
        self.assertEqual(leftovers.report_hidden_originals(folder, said.append), 1)
        self.assertIn('rename it back to its own name', said[0])

    # A very long film name falls back to the short hidden name.
    def test_a_very_long_name_falls_back(self):
        long = Path('/x') / ('a' * 250 + '.mp4')
        self.assertLessEqual(len(layout_repair.hidden_name(long).name.encode()), layout_repair.NAME_LIMIT)

    # A drive that says its total is 0 (some WebDAV drives) is "unknown", not "no room".
    def test_a_total_of_zero_is_not_no_room(self):
        path = self.files.copy(self.files.tail)
        with patch.object(shutil, 'disk_usage', return_value=Usage(0, 0, 0)), \
                patch.object(output_names, 'filesystem_type', return_value='webdav'):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'fixed', result)
        self.assertIn('free space of the drive could not be read', result.reason)

    # A real small total with no free space is still "no room".
    def test_no_free_space_with_a_real_total_is_no_room(self):
        path = self.files.copy(self.files.tail)
        with patch.object(shutil, 'disk_usage', return_value=Usage(1000, 1000, 0)):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('failed', 'no room'))

    # The check gives no free-space figure for a drive that reports a total of 0, so the sheet cannot warn about "no room".
    def test_the_check_gives_no_free_figure_for_a_total_of_zero(self):
        path = self.files.copy(self.files.tail)
        with patch.object(shutil, 'disk_usage', return_value=Usage(0, 0, 0)):
            printed, _ = run_in_process(worker.run_layout_scan, [str(path)])
        scan = marker(printed, 'MEEDYA_LAYOUT_SCAN')
        self.assertEqual(scan['needsFix'], 1)
        self.assertEqual(scan['free'], [])

    # The words for the Run Log: "not changed" is added only when the reason does not say where the original is.
    def test_the_not_changed_sentence_rule(self):
        self.assertFalse(layout_repair.says_where_original_is('the disk is full'))
        self.assertTrue(layout_repair.says_where_original_is('x; the original was put back'))
        self.assertTrue(layout_repair.says_where_original_is('x; the file was not changed'))
        self.assertTrue(layout_repair.says_where_original_is('x; the original is hidden in the same folder as y'))


if __name__ == '__main__':
    unittest.main()
