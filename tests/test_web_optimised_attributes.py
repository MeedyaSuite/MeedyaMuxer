"""A web-optimised rewrite keeps the file's permissions, flags, Finder tags and comments (S1 of the review of #225)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

library = worker.library
TAGS = 'com.apple.metadata:_kMDItemUserTags'
COMMENT = 'com.apple.metadata:kMDItemFinderComment'


def setx(path, name, value):
    subprocess.run(['xattr', '-w', name, value, str(path)], check=True)


def getx(path, name):
    return subprocess.run(['xattr', '-p', name, str(path)], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(media.FFMPEG and shutil.which('xattr'), 'FFmpeg and the xattr tool are needed')
class AttributeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        cls.tail = cls.folder / 'tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)

    def marked(self, name):
        path = self.folder / name
        shutil.copyfile(self.tail, path)
        setx(path, TAGS, 'bplist-tags')
        setx(path, COMMENT, 'bplist-comment')
        os.chmod(path, 0o600)
        os.utime(path, ns=(1_500_000_000 * 10**9, 1_500_000_000 * 10**9))
        return path

    def assert_kept(self, path):
        self.assertEqual(getx(path, TAGS), 'bplist-tags')
        self.assertEqual(getx(path, COMMENT), 'bplist-comment')
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(path).st_mtime_ns, 1_500_000_000 * 10**9)

    def test_optimise_keeps_mode_extended_attributes_and_time(self):
        path = self.marked('direct.mp4')
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assert_kept(path)

    def test_a_library_package_of_a_marked_file_keeps_them(self):
        source = self.marked('source.mp4')
        record = library.from_embedded(source, worker.probe)
        record['title'] = 'New title'
        out = self.folder / 'package'
        library.package(source, out, record, worker.probe, faststart=worker.layout_step(keep_fast_start=True))
        packaged = out / source.name
        self.assertTrue(library.movie_layout(packaged)['fast_start'])
        self.assertEqual(getx(packaged, TAGS), 'bplist-tags')
        self.assertEqual(getx(packaged, COMMENT), 'bplist-comment')
        self.assertEqual(os.stat(packaged).st_mode & 0o777, 0o600)


@unittest.skipUnless(shutil.which('xattr'), 'the xattr tool is needed')
class ReplacedSourceTests(unittest.TestCase):
    def test_replacing_a_source_with_a_verified_file_keeps_its_attributes(self):
        with tempfile.TemporaryDirectory() as name:
            source, staged = Path(name, 'a.mp4'), Path(name, 'staged.mp4')
            source.write_bytes(b'old')
            staged.write_bytes(b'new')
            setx(source, TAGS, 'bplist-tags')
            os.chmod(source, 0o600)
            worker.replace_verified_source(staged, source, worker.file_revision(source))
            self.assertEqual(source.read_bytes(), b'new')
            self.assertEqual(getx(source, TAGS), 'bplist-tags')
            self.assertEqual(os.stat(source).st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
