# Tests of "Fix streaming layout": judging a file's layout (layout_state) and repairing it in place (layout_repair), D-596.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""layout_state names the layout of a file; repair() fixes a bad one losslessly, leaves a fine one alone and refuses the rest."""
# builtins is patched to prove a placeholder is never opened.
import builtins
# os sets a scratch home and reads file facts.
import os
# stat gives the file flags.
import stat
# struct packs the hand-made boxes.
import struct
# sys sets the import path.
import sys
# unittest is the test framework.
import unittest
# tempfile makes the scratch home.
import tempfile
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import file_claims  # noqa: E402
import job_control  # noqa: E402
import layout_repair  # noqa: E402
import layout_repair_fixtures as fixtures  # noqa: E402
import mp4_edits  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402
import output_names  # noqa: E402
import video_preservation  # noqa: E402
from test_mp4_layout_interleave import picture_and_sound  # noqa: E402


# What layout_state says for each kind of file.
@unittest.skipUnless(fixtures.READY, 'FFmpeg with x264 is needed')
class LayoutStateTests(unittest.TestCase):
    # The shared files.
    @classmethod
    def setUpClass(cls):
        cls.files = fixtures.Files()

    # Remove them.
    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    # A file with the index at the end.
    def test_index_at_the_end(self):
        state, words = mp4_edits.layout_state(self.files.clip)
        self.assertEqual(state, 'index at end')
        self.assertIn('end', words)

    # Index first, data in playing order, and no spare room after the index: still fine.
    def test_index_first_without_reserve_is_fine(self):
        self.assertEqual(mp4_edits.reserve_after_index(self.files.fine), 0)
        self.assertEqual(mp4_edits.layout_state(self.files.fine)[0], 'fine')

    # Index first, but a subtitle block far from the picture.
    def test_subtitle_data_far_from_the_picture_is_spread(self):
        state, words = mp4_edits.layout_state(self.files.spread)
        self.assertEqual(state, 'spread')
        self.assertIn('far from the picture', words)

    # Index first, tables the code cannot read: not called fine.
    def test_unreadable_tables_are_cannot_tell(self):
        with patch.object(mp4_edits, '_layout_tracks', side_effect=struct.error('unusual')):
            self.assertEqual(mp4_edits.layout_state(self.files.fine)[0], 'cannot tell')

    # Fragmented files are not supported.
    def test_fragmented_is_not_supported(self):
        state, words = mp4_edits.layout_state(self.files.fragmented)
        self.assertEqual(state, 'not supported')
        self.assertIn('fragment', words)

    # A file with an index but no media data is not supported.
    def test_no_media_is_not_supported(self):
        path = self.files.root / 'empty.mp4'
        path.write_bytes(struct.pack('>I4s', 16, b'ftyp') + b'isom\0\0\0\0' + struct.pack('>I4s', 8, b'moov'))
        self.assertEqual(mp4_edits.layout_state(path)[0], 'not supported')

    # layout_state writes nothing.
    def test_judging_changes_nothing(self):
        before = self.files.spread.read_bytes()
        mp4_edits.layout_state(self.files.spread)
        self.assertEqual(self.files.spread.read_bytes(), before)


# Everything repair() does and refuses, on real small files in scratch folders.
@unittest.skipUnless(fixtures.READY, 'FFmpeg with x264 is needed')
class RepairTests(unittest.TestCase):
    # The shared files.
    @classmethod
    def setUpClass(cls):
        cls.files = fixtures.Files()

    # Remove them.
    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    # A scratch home (so claims never touch the real one) and a list of what repair said.
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        patched = patch.dict(os.environ, {'HOME': scratch.name})
        patched.start()
        self.addCleanup(patched.stop)
        self.said = []

    # Names beside a file, to prove nothing is left behind.
    def names(self, path):
        return sorted(item.name for item in Path(path).parent.iterdir())

    # A bad file is fixed: same samples, same time, same permissions, nothing left behind.
    def test_a_file_with_the_index_at_the_end_is_fixed_losslessly(self):
        path = self.files.copy(self.files.tail)
        os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
        os.chmod(path, 0o640)
        samples = probe.sample_hashes(path)
        mixed = picture_and_sound(path)
        result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'fixed', result)
        self.assertEqual(probe.top_kinds(path)[:2], ['ftyp', 'moov'])
        self.assertEqual(mp4_edits.layout_state(path)[0], 'fine')
        self.assertEqual(probe.sample_hashes(path), samples)
        self.assertEqual(picture_and_sound(path), mixed)
        self.assertEqual(os.stat(path).st_mtime_ns, 1_600_000_000_000_000_000)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        self.assertEqual(self.names(path), [path.name])

    # The spread case (index first, data far away) is fixed too.
    def test_a_file_with_spread_data_is_fixed(self):
        path = self.files.copy(self.files.spread)
        samples = probe.sample_hashes(path)
        self.assertEqual(layout_repair.repair(path, self.said.append).state, 'fixed')
        self.assertEqual(mp4_edits.layout_state(path)[0], 'fine')
        self.assertEqual(probe.sample_hashes(path), samples)

    # A fine file is not rewritten: the same file (inode) and bytes.
    def test_a_fine_file_is_left_alone(self):
        path = self.files.copy(self.files.fine)
        before, data = os.stat(path), path.read_bytes()
        self.assertEqual(layout_repair.repair(path, self.said.append).state, 'fine')
        self.assertEqual(os.stat(path).st_ino, before.st_ino)
        self.assertEqual(path.read_bytes(), data)

    # A file the code cannot judge is left alone and not called fine.
    def test_a_file_that_cannot_be_judged_is_skipped_not_fine(self):
        path = self.files.copy(self.files.fine)
        with patch.object(mp4_edits, '_layout_tracks', side_effect=struct.error('unusual')):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'cannot tell'))

    # Not enough room: failed, original untouched.
    def test_no_room_fails_and_changes_nothing(self):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        result = layout_repair.repair(path, self.said.append, free_bytes=0)
        self.assertEqual(result.state, 'failed')
        self.assertIn('free', result.reason)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.names(path), [path.name])

    # A copy that fails the sample comparison is thrown away.
    def test_a_failed_comparison_keeps_the_original(self):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        with patch.object(mp4_edits, '_check_fast_start', side_effect=ValueError('the samples differ')):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'failed')
        self.assertIn('samples differ', result.reason)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.names(path), [path.name])

    # When the time-ordered writer refuses and the old move leaves the problem, the copy is thrown away.
    def test_a_refused_time_ordered_writer_that_leaves_the_problem_keeps_the_original(self):
        path = self.files.copy(self.files.spread)
        data = path.read_bytes()
        with patch.object(mp4_edits, '_write_time_ordered', side_effect=ValueError('unusual tables')):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'failed')
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.names(path), [path.name])

    # The file changed while the copy was being made: nothing is replaced.
    def test_a_change_during_the_rewrite_keeps_the_original(self):
        path = self.files.copy(self.files.tail)
        real = mp4_edits.make_fast_start

        # Make the file differ right after the rewrite, as another program saving to it would.
        def changing(source, target, *arguments, **keywords):
            written = real(source, target, *arguments, **keywords)
            with open(source, 'ab') as file:
                file.write(b'\0')
            return written
        with patch.object(mp4_edits, 'make_fast_start', changing):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'failed')
        self.assertIn('changed while', result.reason)
        self.assertEqual(self.names(path), [path.name])

    # Files with two names are skipped.
    def test_a_hard_link_is_skipped(self):
        path = self.files.copy(self.files.tail)
        other = path.with_name('other-name.mp4')
        os.link(path, other)
        data = path.read_bytes()
        result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'hard link'))
        self.assertIn('two names', result.reason)
        self.assertEqual(path.read_bytes(), data)

    # A Finder-locked file is skipped.
    def test_a_locked_file_is_skipped(self):
        path = self.files.copy(self.files.tail)
        os.chflags(path, stat.UF_IMMUTABLE)
        self.addCleanup(lambda: os.chflags(path, 0))
        self.assertEqual(layout_repair.repair(path, self.said.append).code, 'locked')

    # A folder that cannot be written to is skipped.
    def test_an_unwritable_folder_is_skipped(self):
        path = self.files.copy(self.files.tail)
        os.chmod(path.parent, 0o500)
        self.addCleanup(lambda: os.chmod(path.parent, 0o700))
        self.assertEqual(layout_repair.repair(path, self.said.append).code, 'not writable')

    # A link is skipped, and so are hidden names, leftovers, other types and folders.
    def test_links_hidden_names_and_other_types_are_skipped(self):
        path = self.files.copy(self.files.tail)
        link = path.with_name('link.mp4')
        link.symlink_to(path)
        self.assertEqual(layout_repair.repair(link, self.said.append).code, 'link')
        for name, code in (('.hidden.mp4', 'hidden'), ('.meedya-old.mp4', 'hidden'), ('.mm-1a2b.tmp', 'hidden'),
                           ('film.mkv', 'type'), ('film.mp4.sidecar', 'type')):
            other = path.with_name(name)
            other.write_bytes(path.read_bytes()[:64])
            self.assertEqual(layout_repair.repair(other, self.said.append).code, code, name)

    # A cloud placeholder is never opened or read: only its flags are looked at.
    def test_a_cloud_placeholder_is_skipped_and_never_opened(self):
        path = self.files.copy(self.files.tail)
        opened = []
        real_open = builtins.open
        real_os_open = os.open

        # Record every path opened while repair runs.
        def spy(name, *arguments, **keywords):
            opened.append(str(name))
            return real_open(name, *arguments, **keywords)

        def spy_os(name, *arguments, **keywords):
            opened.append(str(name))
            return real_os_open(name, *arguments, **keywords)
        with patch.object(layout_repair, '_flags', return_value=video_preservation.DATALESS_FLAG), \
                patch.object(builtins, 'open', spy), patch.object(os, 'open', spy_os):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'cloud only'))
        self.assertIn('only in the cloud', result.reason)
        self.assertNotIn(str(path), opened)

    # The stub name a cloud service leaves for a file that is not on this Mac.
    def test_a_cloud_stub_name_is_skipped(self):
        path = self.files.copy(self.files.tail)
        stub = path.with_name('.Film.mp4.icloud')
        stub.write_bytes(b'stub')
        self.assertEqual(layout_repair.repair(stub, self.said.append).code, 'cloud only')

    # A file in a synced cloud folder is skipped without being read.
    def test_a_file_in_a_cloud_folder_is_skipped(self):
        folder = self.files.root / 'Library' / 'CloudStorage' / 'Dropbox'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'film.mp4'
        path.write_bytes(self.files.tail.read_bytes())
        result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'cloud folder'))
        self.assertIn('synced cloud folder', result.reason)

    # Another MeedyaMuxer job holds the file.
    def test_a_file_claimed_elsewhere_is_skipped(self):
        path = self.files.copy(self.files.tail)
        error = file_claims.ClaimedElsewhere('This file (film.mp4) is being used by another MeedyaMuxer job.')
        with patch.object(file_claims, 'claim', side_effect=error):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'in use'))
        self.assertIn('being used', result.reason)

    # The working folder kind is listed, so a leftover is found by clean-up (D-147).
    def test_the_working_folder_is_a_listed_kind(self):
        self.assertIn('.meedya-layout-', job_control.KINDS)

    # ---- D-606: network drives, change time, creation date, plain words ----

    # A network drive is no longer skipped: the repair runs and the file is fixed (the file system name is patched; a real NAS was NOT tried).
    def test_a_network_drive_is_repaired(self):
        for kind in ('smbfs', 'nfs', 'afpfs', 'webdav'):
            path = self.files.copy(self.files.tail)
            samples = probe.sample_hashes(path)
            with patch.object(output_names, 'filesystem_type', return_value=kind):
                self.assertIsNone(layout_repair.refusal(path), kind)
                result = layout_repair.repair(path, self.said.append)
            self.assertEqual(result.state, 'fixed', (kind, result))
            self.assertEqual(mp4_edits.layout_state(path)[0], 'fine')
            self.assertEqual(probe.sample_hashes(path), samples)
            # The set-aside original and the working folder are both gone.
            self.assertEqual(self.names(path), [path.name], kind)

    # On a network drive the final file is checked again after the swap; if it does not match, the original comes back.
    def test_a_network_swap_that_does_not_check_out_puts_the_original_back(self):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        real = layout_repair._edges
        calls = []

        # The first call (the checked copy) is true; the second (the final file) pretends the drive returned other bytes.
        def edges(name):
            calls.append(name)
            found = real(name)
            return found if len(calls) == 1 else (found[0], found[1], 'x', found[3])
        with patch.object(output_names, 'filesystem_type', return_value='smbfs'), patch.object(layout_repair, '_edges', edges):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('failed', 'not repaired'))
        self.assertIn('original was put back', result.reason)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.names(path), [path.name])

    # A drive that refuses the swap leaves the original where it was.
    def test_a_network_drive_that_refuses_the_rename_keeps_the_original(self):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        with patch.object(output_names, 'filesystem_type', return_value='nfs'), \
                patch.object(os, 'rename', side_effect=OSError(5, 'Input/output error', str(path))):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'failed')
        self.assertNotIn('Errno', result.reason)
        self.assertNotIn(str(path), result.reason)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.names(path), [path.name])

    # A disk of a kind the action does not know is skipped with its own true reason; a cloud folder keeps its own.
    def test_an_unknown_kind_of_disk_is_skipped_with_a_true_reason(self):
        path = self.files.copy(self.files.tail)
        data = path.read_bytes()
        with patch.object(output_names, 'filesystem_type', return_value='fusefs'):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'other disk'))
        self.assertEqual(result.reason, "on a disk of a kind this action doesn't know (fusefs); skipped")
        with patch.object(output_names, 'filesystem_type', return_value=''):
            self.assertIn('(unknown)', layout_repair.refusal(path)[1])
        self.assertEqual(path.read_bytes(), data)

    # An edit that puts the modified time back is still noticed, through the change time.
    def test_an_edit_that_restores_the_modified_time_is_noticed(self):
        path = self.files.copy(self.files.tail)
        real = mp4_edits.make_fast_start

        # After the rewrite, change one byte (same size) and set the modified time back.
        def sneaky(source, target, *arguments, **keywords):
            written = real(source, target, *arguments, **keywords)
            before = os.stat(source)
            with open(source, 'r+b') as file:
                file.seek(40)
                old = file.read(1)
                file.seek(40)
                file.write(bytes([old[0] ^ 0xFF]))
            os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
            return written
        with patch.object(mp4_edits, 'make_fast_start', sneaky):
            data_before = path.read_bytes()
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('failed', 'changed'))
        # The original is intact apart from the edit that was made behind the repair's back.
        self.assertEqual(len(path.read_bytes()), len(data_before))
        self.assertEqual(self.names(path), [path.name])

    # The creation date is kept (macOS).
    @unittest.skipUnless(sys.platform == 'darwin', 'creation dates are read through macOS')
    def test_the_creation_date_is_kept(self):
        path = self.files.copy(self.files.tail)
        # Setting an old modified time pulls the creation date back to it on macOS.
        os.utime(path, ns=(1_500_000_000_000_000_000, 1_500_000_000_000_000_000))
        born = layout_repair._creation_date(path)
        self.assertEqual(born[0], 1_500_000_000)
        result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'fixed', result)
        self.assertEqual(layout_repair._creation_date(path), born)
        self.assertNotIn('creation date', result.reason)

    # A file with no read permission is skipped with the true reason, not "folder is not writable".
    def test_an_unreadable_file_is_skipped_as_unreadable(self):
        path = self.files.copy(self.files.tail)
        os.chmod(path, 0)
        self.addCleanup(lambda: os.chmod(path, 0o644))
        result = layout_repair.repair(path, self.said.append)
        self.assertEqual((result.state, result.code), ('skipped', 'unreadable'))
        self.assertIn('cannot be read', result.reason)

    # A system error never reaches the person as raw text with a file name.
    def test_system_errors_are_put_in_plain_words(self):
        path = self.files.copy(self.files.tail)
        error = PermissionError(13, 'Permission denied', str(path.parent / '.meedya-layout-abc' / 'x.mp4'))
        with patch.object(mp4_edits, 'make_fast_start', side_effect=error):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'failed')
        self.assertNotIn('Errno', result.reason)
        self.assertNotIn('.meedya-layout', result.reason)
        self.assertIn('does not allow', result.reason)

    # When the rewrite could not put the tracks in playing order, the result says the order was not checked.
    def test_a_note_about_the_track_order_reaches_the_result(self):
        path = self.files.copy(self.files.tail)
        real = mp4_edits.make_fast_start

        # Say what the real rewrite says when it cannot re-order the tracks.
        def noting(source, target, reserve=0, update_progress=None, about_to_write=None, note=None):
            note('The tracks could not be put in playing order (unusual tables), so they stay in their old order.')
            return real(source, target, reserve, update_progress, about_to_write, None)
        with patch.object(mp4_edits, 'make_fast_start', noting):
            result = layout_repair.repair(path, self.said.append)
        self.assertEqual(result.state, 'fixed', result)
        self.assertIn('note: The tracks could not be put in playing order', result.reason)

    # Words for system errors.
    def test_the_error_words(self):
        import errno
        for number, text in ((errno.EACCES, 'does not allow'), (errno.ENOSPC, 'disk is full'), (errno.EROFS, 'read-only'),
                             (errno.EIO, 'read or write error'), (errno.ETIMEDOUT, 'connection')):
            self.assertIn(text, layout_repair._words(OSError(number, 'x', '/secret/name.mp4')))
        self.assertNotIn('/secret', layout_repair._words(OSError(errno.EXDEV, 'x', '/secret/name.mp4')))


if __name__ == '__main__':
    unittest.main()
