# Tests for putting track names back after a whole copy by macOS (issue #456 fault in build 74, #444, plan D-287, work package P2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that every whole copy keeps each track's name (the media handler name a player shows), in the MP4 and the QuickTime
(MOV) form, that a name which cannot be put back is put to the person, and that nothing is saved without their agreement.
The job tests run the real route (run_native_job) on generated files; the logic tests use small hand-built box trees and need
no encoder. A test that needs swiftc or an MV-HEVC encoder is skipped with the reason."""
# Why this test exists: build 74 copied files wholesale with macOS, which renamed every track ("English (SDH)" became "Core
# Media Text") and still said "Saved and verified". The job tests below fail on that code.
# Standard-library imports: shutil (finding FFprobe), sys (import path), tempfile (scratch folder), unittest (framework),
# pathlib (paths), patch (replace one function for one test).
import shutil
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test.
from unittest.mock import patch

# The tests folder holds the fixtures module and the first package's tests; make them importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
from two_view_fixtures import lib, ROOT  # noqa: E402
# The job runner and the name reader of the P1 tests are shared, not copied.
import test_two_view_copy as first  # noqa: E402
# The module under test and the worker.
import two_view_copy  # noqa: E402
import remux_helper as worker  # noqa: E402

# Path of FFprobe, or None.
FFPROBE = shutil.which('ffprobe')
# The names given to the sound and metadata tracks of the generated files; the video keeps the writer's own name.
NAMES = ['English (SDH)', 'Arabic']


# The names of the tracks of a file as FFprobe reports them, one per track, without the first (video) track whose name is the writer's. Output: list of text.
def named(path):
    # FFprobe's handler_name of every stream, in file order, from the P1 helper.
    return first.track_names(path)[1:]


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# Protects the promise that a whole copy keeps every track's name. Failure means a person's "English (SDH)" or "Arabic" track would be saved under a made-up name while the app says it was verified (build 74, #456).
class NameJobTests(first.JobRunner):
    @classmethod
    # Runs once: builds the generator and the copier from this checkout and makes named files. Skips the class when this Mac cannot encode MV-HEVC.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Build the generator (skips the class if the build fails).
        generator = fixtures.build_generator(cls.folder)
        # Build the copier from this checkout's source.
        cls.helper = fixtures.build_swift(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.folder / 'AppleAudioCopy', True)
        # A named file in each container, with sound and a timed-data track.
        cls.files = {}
        # Each container.
        for extension in ('mp4', 'mov'):
            # Make the file, then give the sound and the other tracks their names.
            path = fixtures.make_two_view(generator, cls.folder / f'named.{extension}', 24)
            # Names for the tracks after the video.
            fixtures.set_track_names(path, [None, *NAMES])
            # Keep it.
            cls.files[extension] = path

    # Scenario: save a named file to each container. Every track name must be the original's. Failure means a whole copy lost the names (the build 74 fault).
    def test_the_names_are_kept_in_every_pairing(self):
        # Every pairing of source and output container.
        for source, extension in (('mp4', 'mov'), ('mov', 'mp4'), ('mp4', 'mp4'), ('mov', 'mov')):
            # Name the pairing in a failure.
            with self.subTest(source=source, output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.files[source], extension)
                # It must be saved.
                self.assertTrue(output.is_file(), printed[-600:])
                # The names must equal the original's.
                self.assertEqual(named(output), named(self.files[source]), printed[-600:])

    # Scenario: the put-back is replaced by a function that does nothing. The names then differ, so the person is asked; with nobody to agree the job saves nothing and names the track. Failure means a lost name could be saved without a word.
    def test_a_name_that_is_not_put_back_is_put_to_the_person(self):
        # Replace the put-back with a no-op for this test.
        with patch.object(two_view_copy, 'carry_handler_names', return_value=[]):
            # MP4 to MOV renames the tracks.
            output, printed, status = self.run_job(self.files['mp4'], 'mov')
        # Nothing may be published.
        self.assertFalse(output.exists(), printed[-600:])
        # The job must report a failure.
        self.assertNotEqual(status, 0, printed[-600:])
        # The words name a track and its original name.
        self.assertIn('the name of track 2', printed, printed[-600:])


# A tiny two-track file: a video track and a sound track. Output: bytes of an MP4.
def pair():
    # A video track and a sound track with a few samples each.
    return fixtures.build_mp4([{'id': 1, 'handler': b'vide', 'entries': [(b'avc1', b'\x00' * 78)], 'samples': [b'a' * 8] * 3},
                               {'id': 2, 'handler': b'soun', 'entries': [(b'mp4a', b'\x00' * 28)], 'samples': [b'b' * 8] * 3}])


# Turn every media handler of a movie index into the QuickTime form: the component type 'mhlr' and a length-byte name. Input: the index children. Output: the new children.
def quick(movie):
    # The result.
    out = []
    # Each child of the index.
    for kind, payload in movie:
        # Only tracks have handlers.
        if kind == b'trak':
            # Rebuild the media box with the handler marked as a QuickTime media handler.
            children = []
            # Each child of the track.
            for name, body in lib.atoms(payload):
                # Only the media box holds the handler.
                if name == b'mdia':
                    # Its children, with the handler's component type set and its name emptied (a length byte of zero).
                    body = lib.encode_boxes([(inner, content[:4] + b'mhlr' + content[8:24] + b'\x00' if inner == b'hdlr' else content)
                                             for inner, content in lib.atoms(body)])
                # Keep the child.
                children.append((name, body))
            # The new track.
            payload = lib.encode_boxes(children)
        # Keep the child.
        out.append((kind, payload))
    # The new children.
    return out


# Protects the writing of names without an encoder: both forms, untouched files left alone, names that do not fit reported. Failure means names could be written in the wrong form (a wrong first character in QuickTime) or files rewritten for nothing.
class NameLogicTests(unittest.TestCase):
    # A scratch folder per test.
    def setUp(self):
        # Created and removed with the test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep the path.
        self.folder = Path(folder.name)

    # Make an original and a copy; names are written into each. Input: the original's names, the copy's names, and whether the copy uses the QuickTime form. Output: (original path, copy path).
    def files(self, old, new, quicktime=False):
        # Write the two files.
        original, copy = self.folder / 'a.mp4', self.folder / 'b.mov'
        # The same tracks in both.
        original.write_bytes(pair())
        # The copy.
        copy.write_bytes(pair())
        # Names for the original.
        fixtures.set_track_names(original, old)
        # The copy's handler boxes are turned into the QuickTime form when asked.
        if quicktime:
            # Change the component type of each handler to 'mhlr' (the form's marker) before the names go in.
            fixtures.edit_index(copy, quick)
        # The copy's names.
        fixtures.set_track_names(copy, new)
        # The two paths.
        return original, copy

    # The names of the tracks of a file as bytes, in file order. Input: the path. Output: list of bytes.
    def names(self, path):
        # The handler box of each track, turned into its name.
        return [two_view_copy.handler_name(two_view_copy.media_handler(children)) for children in two_view_copy.track_list(two_view_copy.read_movie(path)[2])]

    # Scenario: a copy with different names gets the original's, in MP4 form. Failure means the names are not put back.
    def test_mp4_names_are_put_back(self):
        # The original is named, the copy has the macOS names.
        original, copy = self.files(['Video', 'English (SDH)'], ['Core Media Video', 'Core Media Audio'])
        # Nothing is left unwritten.
        self.assertEqual(two_view_copy.carry_handler_names(original, copy), [])
        # The names read back as the original's.
        self.assertEqual(self.names(copy), [b'Video', b'English (SDH)'])

    # Scenario: the same in the QuickTime form, which holds a length byte before the name. Failure means a wrong first character.
    def test_quicktime_names_use_the_length_byte(self):
        # QuickTime copy of a named MP4 original.
        original, copy = self.files(['Video', 'English (SDH)'], ['Core Media Video', 'Core Media Audio'], True)
        # Put them back.
        self.assertEqual(two_view_copy.carry_handler_names(original, copy), [])
        # The names read back as the original's.
        self.assertEqual(self.names(copy), [b'Video', b'English (SDH)'])
        # The length byte is really there (the file is in the QuickTime form).
        handler = two_view_copy.media_handler(two_view_copy.track_list(two_view_copy.read_movie(copy)[2])[1])
        # The byte after the first 24 holds the name's size.
        self.assertEqual(handler[24], len('English (SDH)'))

    # Scenario: a name over 255 bytes cannot go into the QuickTime form. It must be reported, not cut short. Failure means a silently shortened name.
    def test_a_long_name_for_quicktime_is_reported(self):
        # A long name in an MP4 original (allowed there).
        original, copy = self.files(['x' * 300, 'ok'], ['a', 'b'], True)
        # The first track is reported, the second is written.
        self.assertEqual(two_view_copy.carry_handler_names(original, copy), [1])
        # The short name was written, the long one left as it was.
        self.assertEqual(self.names(copy), [b'a', b'ok'])

    # Scenario: names already equal leave the file untouched, byte for byte. Failure means files are rewritten for nothing.
    def test_equal_names_do_not_touch_the_file(self):
        # Same names on both sides.
        original, copy = self.files(['A', 'B'], ['A', 'B'])
        # Bytes before.
        before = copy.read_bytes()
        # Nothing to put back.
        self.assertEqual(two_view_copy.carry_handler_names(original, copy), [])
        # The file is the same.
        self.assertEqual(copy.read_bytes(), before)

    # Scenario: a copy with a different number of tracks cannot be matched. Every track is reported and nothing is written. Failure means names written onto the wrong tracks.
    def test_a_copy_with_other_tracks_is_not_guessed(self):
        # An original of two tracks and a copy of one.
        original, copy = self.files(['A', 'B'], ['C', 'D'])
        # Replace the copy with a one-track file.
        copy.write_bytes(fixtures.build_mp4([{'id': 1, 'handler': b'vide', 'entries': [(b'avc1', b'\x00' * 78)], 'samples': [b'a'] * 2}]))
        # Bytes before.
        before = copy.read_bytes()
        # The one track is reported.
        self.assertEqual(two_view_copy.carry_handler_names(original, copy), [1])
        # Nothing was written.
        self.assertEqual(copy.read_bytes(), before)

    # Scenario: apple_copy_losses names a track whose name differs, and only that. Failure means the person is not asked, or asked about the wrong track.
    def test_the_comparison_names_the_track(self):
        # FFprobe-shaped results for two files with one differing name.
        before = {'format': {'format_name': 'mov,mp4'}, 'streams': [{'index': 0, 'codec_type': 'video', 'tags': {'handler_name': 'V'}}, {'index': 1, 'codec_type': 'audio', 'tags': {'handler_name': 'English (SDH)'}}]}
        # The copy lost the second name.
        after = {'format': {'format_name': 'mov,mp4'}, 'streams': [{'index': 0, 'codec_type': 'video', 'tags': {'handler_name': 'V'}}, {'index': 1, 'codec_type': 'audio', 'tags': {'handler_name': 'Core Media Audio'}}]}
        # The loss is named in words.
        self.assertEqual(worker.apple_copy_losses('a.mp4', before, 'b.mp4', after), ["the name of track 2 ('English (SDH)')"])


if __name__ == '__main__':
    # Run the tests when the file is run directly.
    unittest.main()
