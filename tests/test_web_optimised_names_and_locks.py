# Short temporary names, locked files, access-control entries and plain messages in the web-optimising step.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixes of 3 December 2026 for the review of #225. Generated clips only, in a temporary folder."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

library = worker.library


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class NameAndLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        cls.tail = cls.folder / 'tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)

    def copy(self, name):
        path = self.folder / name
        shutil.copyfile(self.tail, path)
        return path

    def temporaries(self, folder):
        return [p.name for p in Path(folder).iterdir() if p.name.startswith('.')]

    def test_a_name_of_241_characters_is_optimised(self):
        path = self.copy('L' * 241 + '.mp4')
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertEqual(self.temporaries(self.folder), [])

    def test_a_library_package_of_a_very_long_name_works(self):
        source = self.copy('K' * 241 + '.mp4')
        record = library.from_embedded(source, worker.probe)
        record['title'] = 'New title'
        out = self.folder / 'package'
        library.package(source, out, record, worker.probe, faststart=worker.layout_step(keep_fast_start=True))
        self.assertTrue(library.movie_layout(out / source.name)['fast_start'])

    @unittest.skipUnless(hasattr(os, 'chflags'), 'macOS file flags are needed')
    def test_a_locked_file_is_kept_and_leaves_nothing_behind(self):
        path = self.copy('locked.mp4')
        os.chflags(path, os.stat(path).st_flags | 0x2)  # UF_IMMUTABLE, what Finder's Locked box sets
        try:
            self.assertIn(web_optimised.optimise(path, setting=True), ('done', 'kept'))
            self.assertEqual([n for n in self.temporaries(self.folder) if n.startswith('.mm-')], [])
        finally:
            os.chflags(path, 0)

    @unittest.skipUnless(hasattr(os, 'chflags'), 'macOS file flags are needed')
    def test_flags_that_lock_are_not_copied_to_the_new_file(self):
        source, target = self.copy('flag-source.mp4'), self.copy('flag-target.mp4')
        os.chflags(source, 0x2 | 0x4)  # immutable and append-only
        try:
            library.copy_file_attributes(source, target)
            self.assertEqual(os.stat(target).st_flags & 0x6, 0)
        finally:
            os.chflags(source, 0)

    @unittest.skipUnless(shutil.which('chmod') and sys.platform == 'darwin', 'macOS access-control entries are needed')
    def test_access_control_entries_are_copied(self):
        source, target = self.copy('acl-source.mp4'), self.copy('acl-target.mp4')
        if subprocess.run(['chmod', '+a', 'everyone deny delete', str(source)], capture_output=True).returncode:
            self.skipTest('this folder cannot hold access-control entries')
        library.copy_file_attributes(source, target)
        listing = subprocess.run(['ls', '-le', str(target)], capture_output=True, text=True).stdout
        for path in (source, target):
            subprocess.run(['chmod', '-N', str(path)], check=False)
        self.assertIn('deny delete', listing)

    def test_a_message_has_one_full_stop(self):
        path = self.copy('message.mp4')
        said = []
        with mock.patch.object(mp4_edits, 'make_fast_start', side_effect=ValueError('Something went wrong.')):
            self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        self.assertTrue(said and '..' not in said[0], said)

    def test_cleanup_never_raises(self):
        with mock.patch('os.unlink', side_effect=PermissionError(1, 'no')):
            web_optimised.remove_quietly(self.folder / 'nothing-here')


if __name__ == '__main__':
    unittest.main()
