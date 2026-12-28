# Tests that the whole copy of 3D video keeps its Nero-style chapter list ('chpl' box) (issue #481, build 78 package B).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Measured on this Mac (macOS 27): the AppleAudioCopy whole copy keeps a 'chpl' chapter box in the movie's user data for MP4
to MP4, but drops the whole user data (so the chapters) when the copy is MOV, or when the source is MOV. These tests run the
real job route on generated two-view files and prove the chapters are the original's afterwards, and that the check refuses
a copy whose chapters differ. Tests that need swiftc, ffprobe or an MV-HEVC encoder are skipped with the reason."""
# Why this test exists: the Avatar file holds 3 chapters in a 'chpl' box; a copy that silently lost them would say "Saved and verified".
# Standard-library imports: struct (box numbers), subprocess (running tools), sys (import path), tempfile (scratch folder),
# unittest (framework), pathlib (paths), json (ffprobe's answer).
import json
# struct writes the numbers of the chapter box.
import struct
# subprocess runs the copier and ffprobe.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
import unittest.mock
# Path builds file paths.
from pathlib import Path

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
from two_view_fixtures import lib, ROOT  # noqa: E402
import two_view_copy  # noqa: E402
from test_two_view_copy import JobRunner, FFPROBE, PICTURES, tree  # noqa: E402

# Chapter titles written into the generated source.
TITLES = ['One', 'Two', 'Three']


# A Nero-style chapter box. Input: the titles. Output: the whole box; chapters start 1 second apart (the times are in 100-nanosecond units).
def chpl_box(titles):
    # Version 1, flags 0, one reserved byte, then the count.
    body = b'\x01\x00\x00\x00' + b'\x00' + struct.pack('>I', len(titles))
    # Each chapter: its start time then a length byte and the title.
    for number, title in enumerate(titles):
        # The title bytes.
        text = title.encode()
        # Add the chapter.
        body += struct.pack('>Q', number * 10_000_000) + bytes([len(text)]) + text
    # The box.
    return lib.box(b'chpl', body)


# Add a user data box holding a chapter box to the movie index of a file, in place. Input: the path.
def add_chapters(path):
    # Append the box to the movie's children.
    fixtures.edit_index(path, lambda movie: [*movie, (b'udta', chpl_box(TITLES))])


# The chapter box payload of a file, or None. Input: the path.
def chapters_of(path):
    # Read the movie index and look in its user data.
    return two_view_copy.chapter_box(two_view_copy.read_movie(path)[2])


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# Protects the guarantee that a 3D file's chapter list survives the whole copy in each container pairing. Failure means chapters would be lost while the job said it verified the copy.
class ChapterJobTests(JobRunner):
    @classmethod
    # Runs once: builds the generator and the copier from this checkout and makes one MP4 and one MOV source with chapters. Skips the class when this Mac cannot encode MV-HEVC.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The generator (skips the class if it cannot be built).
        generator = fixtures.build_generator(cls.folder)
        # The copier, from this checkout's source.
        cls.helper = fixtures.build_swift(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.folder / 'AppleAudioCopy', True)
        # One source per container, each with the chapter box.
        cls.source = {}
        # Each container.
        for extension in ('mp4', 'mov'):
            # The generated two-view file.
            path = fixtures.make_two_view(generator, cls.folder / f'chapters.{extension}', PICTURES)
            # Make it look like the owner's file.
            fixtures.like_owner_file(path)
            # Add the chapters.
            add_chapters(path)
            # Keep it.
            cls.source[extension] = path

    # The chapter titles and start seconds ffprobe reads from a file. Output: list of (start, title).
    def probed(self, path):
        # Ask for the chapters as JSON.
        out = subprocess.run([FFPROBE, '-v', 'error', '-show_chapters', '-of', 'json', str(path)], capture_output=True, text=True).stdout
        # Pair each start (as a number) with its title.
        return [(round(float(item['start_time']), 2), item['tags'].get('title')) for item in json.loads(out).get('chapters', [])]

    # Scenario: save each source to each container through the real job. The saved file must hold the very same chapter box, and ffprobe must list the three chapters. Failure means chapters are lost (macOS drops them for MOV output and MOV input).
    def test_the_chapters_survive_every_container_pairing(self):
        # Every pairing of source and output container.
        for source, extension in (('mp4', 'mp4'), ('mp4', 'mov'), ('mov', 'mp4')):
            # Name the pairing in a failure.
            with self.subTest(source=source, output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.source[source], extension)
                # It must be saved.
                self.assertTrue(output.is_file(), printed[-800:])
                # The chapter box is the original's, byte for byte.
                self.assertEqual(chapters_of(output), chapters_of(self.source[source]), printed[-800:])
                # Another reader sees the same three chapters.
                self.assertEqual(self.probed(output), [(0.0, 'One'), (1.0, 'Two'), (2.0, 'Three')], printed[-800:])

    # Scenario: the raw macOS copy MP4 to MP4 keeps the chapter box byte for byte (the measurement behind the issue). Failure means a future macOS changed that and the put-back is now doing the work for MP4 too.
    def test_the_raw_macos_copy_keeps_the_box_for_mp4_to_mp4(self):
        # Where the raw copy is written.
        copy = self.folder / 'raw.mp4'
        # Copy every track with the macOS tool alone.
        subprocess.run([str(self.helper), 'copy', str(self.source['mp4']), str(copy), 'all'], check=True, capture_output=True)
        # The box is the same.
        self.assertEqual(chapters_of(copy), chapters_of(self.source['mp4']))

    # Scenario: the put-back is switched off. The check must then stop the job and save nothing for a pairing where macOS drops the box. Failure means a copy that lost its chapters could be saved.
    def test_without_the_put_back_the_job_saves_nothing(self):
        # Replace the chapter put-back by one that does nothing.
        with unittest.mock.patch.object(two_view_copy, 'put_back_chapters', return_value=False):
            # MP4 to MOV is where macOS drops the user data.
            output, printed, status = self.run_job(self.source['mp4'], 'mov')
        # Nothing is published.
        self.assertFalse(output.exists(), printed[-800:])
        # The job reports a failure.
        self.assertNotEqual(status, 0, printed[-800:])


# Protects the logic that needs no encoder: the put-back and the check on small hand-built files.
class ChapterLogicTests(unittest.TestCase):
    # A scratch folder per test.
    def setUp(self):
        # Created and removed with the test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep the path.
        self.folder = Path(folder.name)

    # Write a hand-built two-view file, optionally with a chapter box (None leaves out the user data), and return its path.
    def make(self, name, titles=None, other=b''):
        # The path.
        path = self.folder / name
        # Write the bytes.
        path.write_bytes(tree())
        # Add the user data when asked.
        if titles is not None or other:
            # The boxes it holds.
            body = (chpl_box(titles) if titles is not None else b'') + other
            # Append it to the movie index.
            fixtures.edit_index(path, lambda movie: [*movie, (b'udta', body)])
        # The path.
        return path

    # Scenario: a copy that lost its chapters, or holds other ones, is refused; the same chapters pass; a source without chapters asks for nothing. Failure means the check would let chapters change.
    def test_the_check_compares_the_chapter_boxes(self):
        # The original with three chapters.
        original = self.make('a.mp4', TITLES)
        # The same chapters pass.
        two_view_copy.verify_two_view_copy(original, self.make('same.mp4', TITLES))
        # No user data at all is refused.
        with self.assertRaisesRegex(RuntimeError, 'chapters'):
            # The copy has none.
            two_view_copy.verify_two_view_copy(original, self.make('none.mp4'))
        # Different chapters are refused.
        with self.assertRaisesRegex(RuntimeError, 'chapters'):
            # The copy has other titles.
            two_view_copy.verify_two_view_copy(original, self.make('other.mp4', ['One', 'Two', 'Four']))
        # A source with no chapters needs nothing from the copy.
        two_view_copy.verify_two_view_copy(self.make('plain.mp4'), self.make('plain2.mp4', TITLES))

    # Scenario: carry_descriptions writes the chapters into a copy with no user data, and into one whose user data holds other boxes, keeping those. Failure means the put-back loses the chapters or the other user data.
    def test_carry_descriptions_puts_the_chapters_back(self):
        # The original.
        original = self.make('a.mp4', TITLES)
        # A copy with no user data, and a copy whose user data holds another box and old chapters.
        for name, kwargs in (('empty.mp4', {}), ('other.mp4', {'titles': ['Old'], 'other': lib.box(b'XTRA', b'abc')})):
            # Name the copy in a failure.
            with self.subTest(copy=name):
                # Build it.
                copy = self.make(name, **kwargs)
                # Run the put-back.
                two_view_copy.carry_descriptions(original, copy)
                # The chapters are the original's now.
                self.assertEqual(chapters_of(copy), chapters_of(original))
                # The check passes.
                two_view_copy.verify_two_view_copy(original, copy)
                # The other user data box is still there.
                if 'other' in kwargs:
                    # Look in the copy's user data.
                    udta = dict(lib.atoms(dict(two_view_copy.read_movie(copy)[2])[b'udta']))
                    # It is kept.
                    self.assertEqual(udta[b'XTRA'], b'abc')


if __name__ == '__main__':
    unittest.main()
