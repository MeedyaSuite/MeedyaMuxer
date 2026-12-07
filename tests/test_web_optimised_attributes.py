# Tests that a web-optimised rewrite (moving the MP4 index to the front of the file so it can
# start playing before it has fully downloaded) keeps the file's permissions, extended
# attributes (Finder tags and comment) and modification time. Review point S1 of #225.
# Part of the project test suite; uses real FFmpeg-made clips and the macOS xattr tool.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A web-optimised rewrite keeps the file's permissions, flags, Finder tags and comments (S1 of the review of #225)."""
# os.chmod, os.utime and os.stat set and read permissions and times.
import os
# shutil.copyfile duplicates the clip and shutil.which finds xattr.
import shutil
# Runs the xattr command-line tool.
import subprocess
# Used to extend sys.path.
import sys
# Makes the throwaway folders.
import tempfile
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# Make src importable.
sys.path.insert(0, str(ROOT / 'src'))
# Make the shared fixtures importable.
sys.path.insert(0, str(ROOT / 'tests'))
# Helpers that generate clips and run FFmpeg (noqa E402: the import must follow the sys.path change).
import media_fixtures as media  # noqa: E402
# Imported for parity with the sibling tests; not used directly in this file.
import mp4_edits  # noqa: E402
# The remux worker (probe, layout_step, replace_verified_source, file_revision).
import remux_helper as worker  # noqa: E402
# The module under test: the in-place web-optimising step (optimise).
import web_optimised  # noqa: E402

# Short name for the metadata library the worker already imported.
library = worker.library
# Name of the extended attribute holding Finder tags (a binary property list).
TAGS = 'com.apple.metadata:_kMDItemUserTags'
# Name of the extended attribute holding the Finder comment.
COMMENT = 'com.apple.metadata:kMDItemFinderComment'


# Helper: writes an extended attribute with the xattr tool (-w). Raises if xattr fails.
def setx(path, name, value):
    # Run xattr -w name value path; the value is plain text here, not a real property list, which is fine because only equality is checked.
    subprocess.run(['xattr', '-w', name, value, str(path)], check=True)


# Helper: reads an extended attribute as text (xattr -p), trimming the newline. Raises if absent.
def getx(path, name):
    # Run xattr -p and return its standard output without surrounding white space.
    return subprocess.run(['xattr', '-p', name, str(path)], check=True, capture_output=True, text=True).stdout.strip()


# Protects: optimising a file for web playback (and a library save of the same file) must
# not lose its Finder tags, comment, permission bits or modified time. A failure means
# users' file organisation is wiped by a rewrite. Skipped without FFmpeg and xattr.
@unittest.skipUnless(media.FFMPEG and shutil.which('xattr'), 'FFmpeg and the xattr tool are needed')
class AttributeTests(unittest.TestCase):
    @classmethod
    # Makes one 2-second MP4 once, as a stream copy 'tail.mp4' every test copies.
    def setUpClass(cls):
        # Self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # Generate a 2-second H.264 clip.
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        # Path of the copy used as the template.
        cls.tail = cls.folder / 'tail.mp4'
        # Stream-copy it; FFmpeg's MP4 muxer writes the moov index at the end (not fast start), so it is a file that optimising will really change.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)

    # Helper: copies the template and stamps it with tags, comment, mode 600 and a fixed old
    # modified time. Returns the path.
    def marked(self, name):
        # Where the marked copy goes.
        path = self.folder / name
        # Copy only the bytes (no attributes), so everything on the copy was set by this helper.
        shutil.copyfile(self.tail, path)
        # Set the Finder tags attribute.
        setx(path, TAGS, 'bplist-tags')
        # Set the Finder comment attribute.
        setx(path, COMMENT, 'bplist-comment')
        # Owner read/write only: an unusual mode that a rewrite could lose (the default is 644).
        os.chmod(path, 0o600)
        # Set access and modified times to 1,500,000,000 s after 1970 (July 2017), written in nanoseconds.
        os.utime(path, ns=(1_500_000_000 * 10**9, 1_500_000_000 * 10**9))
        # Return the stamped file.
        return path

    # Helper: asserts all four stamps are still on the file; the failing line names which was lost.
    def assert_kept(self, path):
        # Finder tags unchanged.
        self.assertEqual(getx(path, TAGS), 'bplist-tags')
        # Finder comment unchanged.
        self.assertEqual(getx(path, COMMENT), 'bplist-comment')
        # Permission bits (mask 0o777 drops the file-type bits) still 600.
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        # Modified time unchanged to the nanosecond.
        self.assertEqual(os.stat(path).st_mtime_ns, 1_500_000_000 * 10**9)

    # Scenario: optimise a stamped file in place. It must report 'done', now have fast start,
    # and keep all four stamps. A failure means the in-place rewrite drops attributes.
    def test_optimise_keeps_mode_extended_attributes_and_time(self):
        # A stamped copy.
        path = self.marked('direct.mp4')
        # Run the optimiser with the setting on; 'done' means it rewrote the file.
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # The index now sits before the media data.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # All stamps survived.
        self.assert_kept(path)

    # Scenario: the metadata library's package() writes an edited copy of a stamped file with
    # fast start kept. The tags, comment and mode must reach the copy. A failure means saving
    # metadata strips the user's Finder tags.
    def test_a_library_package_of_a_marked_file_keeps_them(self):
        # A stamped source.
        source = self.marked('source.mp4')
        # Read its metadata record.
        record = library.from_embedded(source, worker.probe)
        # Change the title so a real rewrite is needed.
        record['title'] = 'New title'
        # Destination folder.
        out = self.folder / 'package'
        # Write the packaged copy, asking for fast start to be kept.
        library.package(source, out, record, worker.probe, faststart=worker.layout_step(keep_fast_start=True))
        # The copy keeps the source's file name inside the folder.
        packaged = out / source.name
        # Fast start is on.
        self.assertTrue(library.movie_layout(packaged)['fast_start'])
        # Finder tags copied.
        self.assertEqual(getx(packaged, TAGS), 'bplist-tags')
        # Finder comment copied.
        self.assertEqual(getx(packaged, COMMENT), 'bplist-comment')
        # Mode copied.
        self.assertEqual(os.stat(packaged).st_mode & 0o777, 0o600)


# Protects: replacing a source file with its verified new version keeps the old file's tags
# and mode. A failure means in-place replacement strips attributes. Skipped without xattr.
@unittest.skipUnless(shutil.which('xattr'), 'the xattr tool is needed')
class ReplacedSourceTests(unittest.TestCase):
    # Scenario: two tiny files ('old' and 'new'); the old one carries tags and mode 600. After
    # replace_verified_source the old name holds the new bytes yet the old attributes.
    def test_replacing_a_source_with_a_verified_file_keeps_its_attributes(self):
        # Throwaway folder.
        with tempfile.TemporaryDirectory() as name:
            # The original and the staged replacement.
            source, staged = Path(name, 'a.mp4'), Path(name, 'staged.mp4')
            # Original content: three bytes.
            source.write_bytes(b'old')
            # Replacement content.
            staged.write_bytes(b'new')
            # Tag the original.
            setx(source, TAGS, 'bplist-tags')
            # Give the original mode 600.
            os.chmod(source, 0o600)
            # Replace it, passing the file's revision stamp so the worker can confirm nothing changed it meanwhile.
            worker.replace_verified_source(staged, source, worker.file_revision(source))
            # The content is the new one.
            self.assertEqual(source.read_bytes(), b'new')
            # The tags are still there.
            self.assertEqual(getx(source, TAGS), 'bplist-tags')
            # The mode is still 600.
            self.assertEqual(os.stat(source).st_mode & 0o777, 0o600)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
