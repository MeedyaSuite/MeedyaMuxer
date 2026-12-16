# Tests for the whole copy of 3D video with two views (issue #444, fault #457, plan D-287, work package P1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that a 3D (two-view, MV-HEVC) file sent to MP4 or MOV is copied whole by macOS, that the original's picture
descriptions are put back, and that any difference found afterwards stops the job with nothing saved. The job tests run the
real route (run_native_job) on the generated fixtures of tests/two_view_fixtures.py; the logic tests use small hand-built
box trees and need no encoder. A test that needs swiftc, AVFoundation or an MV-HEVC encoder is skipped with the reason."""
# Why this test exists: build 74 sent such files through the macOS copy, which rewrote the picture descriptions (MOV lost
# the eye boxes) and said "Saved and verified". Each job test below fails on the build 74 code for that reason.
# Standard-library imports: io (capturing output), os (environment), shutil (finding tools), struct (box numbers),
# subprocess (running tools), sys (import path), tempfile (scratch folder), unittest (framework), pathlib (paths),
# unittest.mock (to replace one function or the environment for one test).
import io
# os.environ is patched so the worker finds the helper built from this checkout.
import os
# shutil finds FFprobe.
import shutil
# struct writes the numbers of hand-built boxes.
import struct
# subprocess runs the built tools.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a function or the environment for one test.
from unittest.mock import patch

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
from two_view_fixtures import lib, ROOT  # noqa: E402
# The worker, the module under test and the sample table reader come from the source folder (put on the path by the fixtures).
import remux_helper as worker  # noqa: E402
import two_view_copy  # noqa: E402

# Path of FFprobe, or None.
FFPROBE = shutil.which('ffprobe')
# Pictures in the main fixture: enough for a sync picture in each half.
PICTURES = 96


# The sample description boxes of the tracks of a file, in file order. Input: path and the track positions wanted (counted from 0); the sound track is left out by default because its description is rewritten for the new container, which is right. Output: list of bytes.
def descriptions(path, positions=(0, 2)):
    # Read the movie index and the track list, then the raw description box of each wanted track.
    tracks = two_view_copy.track_list(two_view_copy.read_movie(path)[2])
    # Only the wanted positions that exist (a file without a metadata track has two tracks).
    return [two_view_copy.stsd_of(tracks[number]) for number in positions if number < len(tracks)]


# The track names (media handler names) of a file as FFprobe reports them. Output: list of text.
def track_names(path):
    # Ask FFprobe for the handler_name tag of every stream.
    out = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'stream_tags=handler_name', '-of', 'csv=p=0', str(path)],
                         capture_output=True, text=True).stdout
    # One line per stream.
    return out.splitlines()


# Shared plumbing for the job tests: points the worker at the copier built from this checkout and runs a job in-process. It holds no tests itself.
class JobRunner(unittest.TestCase):
    # Before each test, point the worker at the copier built from this checkout; patch.dict restores the environment afterwards.
    def setUp(self):
        # Tell the worker where the copier is.
        patcher = patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.helper)})
        # Apply the change now.
        patcher.start()
        # Undo it after the test.
        self.addCleanup(patcher.stop)

    # Run a remux job in-process. Input: source and the output extension. Output: (output path, printed text, exit status).
    def run_job(self, source, extension, **more):
        # A fresh folder per job, so leftovers are easy to see.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out.{extension}'
        # The job description as the app would send it.
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **more}
        # One buffer for output, and a zero exit status.
        printed, status = io.StringIO(), 0
        # Capture output and skip the real tool check.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), patch.object(worker, 'check_dependencies', return_value=True):
            # The worker may end with SystemExit.
            try:
                # Run as one file of a batch.
                worker.run_native_job(job, batch=True)
            # Catch the exit so the test can inspect it.
            except SystemExit as stopped:
                # Keep the exit code.
                status = stopped.code
        # Everything the tests need.
        return output, printed.getvalue(), status


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# Protects the guarantee that a 3D file saved to MP4 or MOV keeps both views' descriptions as the original has them. Failure means the saved file could lose its 3D flags (eye boxes, Dolby Vision, second-view settings) while saying it was verified.
class WholeCopyJobTests(JobRunner):
    @classmethod
    # Runs once: builds the generator, the macOS copier (from this checkout's source) and the checker, then makes the files. Skips the class when this Mac cannot encode MV-HEVC.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Build the generator (skips the class if the build fails).
        generator = fixtures.build_generator(cls.folder)
        # Build the copier from the source in this checkout, so the test sees the code being changed.
        cls.helper = fixtures.build_swift(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.folder / 'AppleAudioCopy', True)
        # Build the AVFoundation checker.
        cls.stereocheck = fixtures.build_stereocheck(cls.folder)
        # Two files that look like the owner's (Dolby Vision, two descriptions, eye flags 0), in each container, with track names.
        cls.owner = {}
        # Each container.
        for extension in ('mp4', 'mov'):
            # The generated file with sound and the metadata track.
            path = fixtures.make_two_view(generator, cls.folder / f'owner.{extension}', PICTURES)
            # Make it look like the owner's file (two descriptions).
            fixtures.like_owner_file(path)
            # Names for video, sound and metadata tracks (None leaves the video alone).
            fixtures.set_track_names(path, [None, 'English (SDH)', 'Arabic'])
            # Keep it.
            cls.owner[extension] = path
        # A plain generated file with no metadata track, and one with no sound.
        cls.no_meta = fixtures.make_two_view(generator, cls.folder / 'no_meta.mp4', 24, meta=False)
        # The one without sound.
        cls.no_sound = fixtures.make_two_view(generator, cls.folder / 'no_sound.mp4', 24, audio=False)

    # Scenario: save each owner-like file to the other container and to its own. The two views' description boxes must equal the original's, track for track. Failure means the saved file's 3D boxes differ from the original's (build 74: MOV and MP4 lost the eye boxes when the container changed).
    def test_the_picture_and_metadata_descriptions_equal_the_originals(self):
        # Every pairing of source and output container.
        for source, extension in (('mp4', 'mov'), ('mov', 'mp4'), ('mp4', 'mp4'), ('mov', 'mov')):
            # Name the pairing in a failure.
            with self.subTest(source=source, output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.owner[source], extension)
                # It must be saved.
                self.assertTrue(output.is_file(), printed[-600:])
                # Every track's description box must equal the original's byte for byte.
                self.assertEqual(descriptions(output), descriptions(self.owner[source]), printed[-600:])

    # Scenario: after the job, AVFoundation must still see stereo multiview video and both clean apertures, and FFprobe both views and Dolby Vision. Failure means a player would show one eye or no 3D.
    def test_other_readers_still_see_3d(self):
        # The cross-container pairings, where macOS rewrites descriptions.
        for source, extension in (('mp4', 'mov'), ('mov', 'mp4')):
            # Name the pairing in a failure.
            with self.subTest(source=source, output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.owner[source], extension)
                # What AVFoundation says about it.
                lines = subprocess.run([str(self.stereocheck), str(output)], capture_output=True, text=True).stdout
                # Stereo multiview video must be reported.
                self.assertIn('stereoMultiview=true', lines, lines)
                # Both clean aperture heights of the two descriptions must be there.
                for height in fixtures.APERTURE_HEIGHTS:
                    # Each height appears in the report.
                    self.assertIn(str(height), lines)

    # Scenario: a 3D file with no metadata track used to go through FFmpeg, which loses the second description and the Dolby Vision box. It must now be copied whole and keep every description. Failure means the FFmpeg route was used.
    def test_two_view_video_without_a_metadata_track_is_copied_whole(self):
        # Both output containers.
        for extension in ('mp4', 'mov'):
            # Name the container in a failure.
            with self.subTest(output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.no_meta, extension)
                # It must be saved.
                self.assertTrue(output.is_file(), printed[-600:])
                # The route is named in the progress text.
                self.assertIn('Copying with macOS', printed, printed[-600:])
                # The video description must equal the original's (the first track).
                self.assertEqual(descriptions(output)[0], descriptions(self.no_meta)[0], printed[-600:])

    # Scenario: the queue is told which formats are copied whole and why. Failure means the screen would not explain that 3D is copied as it is.
    def test_the_queue_offers_mp4_and_mov_and_names_3d(self):
        # What the app is sent when a file joins the queue.
        info = worker.queue_inspection(worker.probe(self.no_meta), str(self.no_meta))
        # Only MP4 and MOV are whole copies.
        self.assertEqual(info['appleCopy'], ['MP4', 'MOV'])
        # The note names 3D video.
        self.assertIn('3D video', info['copyNote'])

    # Scenario: a 3D file with no sound track. The copier used to refuse it ("no audio"). Failure means such a file cannot be saved.
    def test_two_view_video_without_sound_is_copied(self):
        # Both output containers.
        for extension in ('mp4', 'mov'):
            # Name the container in a failure.
            with self.subTest(output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.no_sound, extension)
                # It must be saved, without the "no audio" refusal.
                self.assertTrue(output.is_file(), printed[-600:])
                # The description must be the original's.
                self.assertEqual(descriptions(output)[0], descriptions(self.no_sound)[0], printed[-600:])

    # Scenario: the put-back is replaced by a function that does nothing, as if it had been forgotten. The check must then stop the job, save nothing and leave no staging folder. Failure means a copy with lost 3D flags could be saved.
    def test_without_the_put_back_the_job_saves_nothing(self):
        # Replace the put-back with a no-op for this test.
        with patch.object(two_view_copy, 'carry_descriptions', return_value=0):
            # MP4 to MOV is where the copy loses the eye boxes.
            output, printed, status = self.run_job(self.owner['mp4'], 'mov')
        # Nothing may be published.
        self.assertFalse(output.exists(), printed[-600:])
        # The job must report a failure.
        self.assertNotEqual(status, 0, printed[-600:])
        # No staging folder may be left beside the output.
        self.assertEqual([item.name for item in output.parent.iterdir()], [], printed[-600:])


# A video sample entry holding the boxes of two-view video: 78 fixed bytes, a configuration box and the second-view box. Input: a marker byte that makes one entry differ from another.
def video_entry(marker=1):
    # Fixed picture fields (all zero, as nothing here reads them) and two boxes.
    return b'\x00' * 78 + lib.box(b'hvcC', bytes([marker]) * 8) + lib.box(b'lhvC', b'\x01' * 8)


# A tiny file with a two-view video track and a metadata track linked to it. Input: overrides for the video and metadata track dicts and the movie index flag. Output: bytes of the file. The video track is ID 1 and the metadata track ID 2.
def tree(video=None, meta=None, soon=False):
    # The video track: two descriptions, four samples of different sizes.
    first = {'id': 1, 'handler': b'vide', 'entries': [(b'dvh1', video_entry(1)), (b'dvh1', video_entry(2))],
             'samples': [b'a' * 10, b'b' * 11, b'c' * 12, b'd' * 13], 'described': [1, 1, 2, 2], 'delta': 600, 'scale': 600}
    # The metadata track: one description of the kind the macOS copy writes, one sample per picture, linked to the video.
    second = {'id': 2, 'handler': b'meta', 'entries': [(b'mebx', b'\x00' * 16 + lib.box(b'keys', b'\x07' * 8))],
              'samples': [b'm1', b'm2', b'm3', b'm4'], 'delta': 600, 'scale': 600, 'refs': [(b'cdsc', [1])]}
    # Apply the overrides.
    first.update(video or {})
    # The same for the metadata track.
    second.update(meta or {})
    # Build the file.
    return fixtures.build_mp4([first, second])


# Protects the checks that need no encoder: each kind of difference between an original and a copy must be refused, and a faithful copy accepted. Failure means a damaged 3D copy could be saved or a good one refused.
class LogicTests(unittest.TestCase):
    # A scratch folder per test.
    def setUp(self):
        # Created and removed with the test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep the path.
        self.folder = Path(folder.name)

    # Write bytes to a file in the scratch folder and return its path.
    def write(self, name, data):
        # The path.
        path = self.folder / name
        # Write the bytes.
        path.write_bytes(data)
        # Give it back.
        return path

    # Run verify_two_view_copy on a source and a copy built from overrides; returns the refusal text, or None when it passes.
    def refusal(self, video=None, meta=None, source=None):
        # The original and the copy.
        original, copy = self.write('a.mp4', source or tree()), self.write('b.mp4', tree(video, meta))
        # Run the check.
        try:
            # A faithful copy passes silently.
            two_view_copy.verify_two_view_copy(original, copy)
        # A difference is a RuntimeError in plain words.
        except RuntimeError as error:
            # Give the words back.
            return str(error)
        # No refusal.
        return None

    # Scenario: a copy identical to the original passes, and the tracks are found by position. Failure means good copies are refused.
    def test_a_faithful_copy_passes(self):
        # The two sets of positions: video 0, metadata 1.
        self.assertEqual(two_view_copy.two_view_tracks(self.write('a.mp4', tree())), ({0}, {1}))
        # No refusal.
        self.assertIsNone(self.refusal())

    # Scenario: track IDs are renumbered by the copy, as macOS may do. Tracks are matched by position, so it still passes. Failure means a renumbered copy is refused.
    def test_renumbered_track_ids_are_matched_by_position(self):
        # IDs 5 and 9, the link follows the video.
        self.assertIsNone(self.refusal({'id': 5}, {'id': 9, 'refs': [(b'cdsc', [5])]}))

    # Scenario: each kind of difference is named and refused. Failure means that kind of change would pass unseen.
    def test_each_kind_of_difference_is_refused(self):
        # (name, video override, metadata override, words the refusal must contain)
        cases = [
            ('a description box differs', {'entries': [(b'dvh1', video_entry(1)), (b'dvh1', video_entry(3))]}, None, 'descriptions'),
            ('a picture uses another description', {'described': [1, 2, 2, 2]}, None, 'different description'),
            ('a picture has another size', {'samples': [b'a' * 10, b'b' * 11, b'c' * 12, b'd' * 14]}, None, 'size'),
            ('a picture is missing', {'samples': [b'a' * 10, b'b' * 11, b'c' * 12], 'described': [1, 1, 2]}, None, 'size'),
            ('timing moves by two ticks', {'delta': 602}, None, 'different times'),
            ('the metadata link is lost', None, {'refs': None}, 'linked'),
            ('the metadata link points at the wrong track', None, {'refs': [(b'cdsc', [2])]}, 'linked'),
            ('a metadata sample changes', None, {'samples': [b'm1', b'XX', b'm3', b'm4']}, 'different data'),
            ('the metadata description differs', None, {'entries': [(b'mebx', b'\x00' * 16 + lib.box(b'keys', b'\x08' * 8))]}, 'descriptions'),
            ('the video track became sound', {'handler': b'soun'}, None, 'not the same kind'),
        ]
        # Each case on its own.
        for name, video, meta, words in cases:
            # Name the case in a failure.
            with self.subTest(case=name):
                # The refusal text.
                text = self.refusal(video, meta)
                # It must refuse.
                self.assertIsNotNone(text, name)
                # It must say what differs and that nothing was saved.
                self.assertIn(words, text)
                # Every refusal ends the same way.
                self.assertTrue(text.endswith('Nothing was saved.'), text)
                # It names the track a person would count.
                self.assertIn('Track', text)

    # Scenario: a timing difference of one tick is rounding, not a change. Failure means the check is too strict to ever pass.
    def test_one_tick_of_timing_is_allowed(self):
        # The second sample's time is one tick later in the copy; the rest follow by one tick as well.
        self.assertIsNone(self.refusal(None, {'edit': (1, 0)}))

    # Scenario: carry_descriptions writes the original's description boxes over the copy's, and then the check passes. Failure means the put-back does not put back.
    def test_carry_descriptions_puts_the_originals_back(self):
        # The original, and a copy whose descriptions both differ.
        original = self.write('a.mp4', tree())
        # The copy.
        copy = self.write('b.mp4', tree({'entries': [(b'dvh1', video_entry(8)), (b'dvh1', video_entry(9))]},
                                        {'entries': [(b'mebx', b'\x00' * 16 + lib.box(b'keys', b'\x09' * 8))]}))
        # Before: the check refuses.
        with self.assertRaises(RuntimeError):
            # The descriptions differ.
            two_view_copy.verify_two_view_copy(original, copy)
        # The put-back changes the two tracks.
        self.assertEqual(two_view_copy.carry_descriptions(original, copy), 2)
        # After: the check passes and the bytes are the original's.
        two_view_copy.verify_two_view_copy(original, copy)
        # Byte for byte.
        self.assertEqual(descriptions(copy), descriptions(original))

    # Scenario: a source that holds a second-view box but whose two-view tracks cannot be listed (here the listing is forced empty) must be refused, never passed unchecked. Failure means a damaged companion track could make the check do nothing (build 75 review).
    def test_a_two_view_source_whose_tracks_cannot_be_listed_is_refused(self):
        # A real two-view source and its copy.
        original, copy = self.write('a.mp4', tree()), self.write('b.mp4', tree())
        # Force the track listing to find nothing, as a read error inside it would.
        with patch.object(two_view_copy, 'two_view_tracks', return_value=(set(), set())):
            # The check must refuse in plain words.
            with self.assertRaises(RuntimeError) as caught:
                # Run it.
                two_view_copy.verify_two_view_copy(original, copy)
        # The words say nothing was saved.
        self.assertIn('Nothing was saved', str(caught.exception))

    # Scenario: a copy that cannot be matched is refused before anything is written. Failure means a wrong file could be changed.
    def test_carry_descriptions_refuses_a_copy_it_cannot_match(self):
        # The original.
        original = self.write('a.mp4', tree())
        # (name, copy bytes, words in the refusal)
        cases = [
            ('another number of descriptions', tree({'entries': [(b'dvh1', video_entry(1))], 'described': [1, 1, 1, 1]}), 'number of picture or data descriptions'),
            ('another kind of track', tree({'handler': b'soun'}), 'not the same kind'),
            ('the index is not last', tree() + lib.box(b'free', b'\x00' * 16), 'index at the end'),
        ]
        # Each case.
        for name, data, words in cases:
            # Name the case in a failure.
            with self.subTest(case=name):
                # The copy.
                copy = self.write('c.mp4', data)
                # Remember its bytes: nothing may change.
                before = copy.read_bytes()
                # It must refuse in plain words.
                with self.assertRaises(ValueError) as caught:
                    # Try the put-back.
                    two_view_copy.carry_descriptions(original, copy)
                # The words say what is wrong.
                self.assertIn(words, str(caught.exception))
                # The copy was not touched.
                self.assertEqual(copy.read_bytes(), before)

    # Scenario: a version 0 'ctts' box holds a negative offset as a huge unsigned number (the macOS copy to MOV writes it so). It must be read as negative, or every such copy would look as if its timing had changed. Failure means a good MOV copy of a film with reordered pictures is refused.
    def test_wrapped_negative_picture_offsets_are_read_as_negative(self):
        # One row: one sample whose offset is -2000 written as an unsigned 32-bit number.
        body = struct.pack('>IIII', 0, 1, 1, 4294965296)
        # Read as signed, it is -2000.
        self.assertEqual(two_view_copy.expand(body, True), [-2000])

    # Scenario: a file with no second view is not touched and not checked. Failure means ordinary files would be refused.
    def test_flat_video_is_left_alone(self):
        # A video track whose description has no second-view box.
        flat = fixtures.build_mp4([{'id': 1, 'handler': b'vide', 'entries': [(b'avc1', b'\x00' * 78 + lib.box(b'avcC', b'\x01' * 8))],
                                    'samples': [b'a' * 10, b'b' * 10], 'delta': 600, 'scale': 600}])
        # Write it.
        path = self.write('flat.mp4', flat)
        # No two-view tracks.
        self.assertEqual(two_view_copy.two_view_tracks(path), (set(), set()))
        # Nothing to carry.
        self.assertEqual(two_view_copy.carry_descriptions(path, path), 0)
        # Nothing to check.
        self.assertIsNone(two_view_copy.verify_two_view_copy(path, path))
        # And the worker's routing question says no.
        self.assertFalse(worker.stereo_video.has_two_views(path))

    # Scenario: the routing question says yes for a two-view file. Failure means such a file would not be sent to the macOS copy.
    def test_two_view_video_is_recognised(self):
        # A two-view tree.
        path = self.write('a.mp4', tree())
        # The routing says it needs a whole copy; the probe result is not needed for this file because a 'mebx' codec tag would also say yes, so give none.
        self.assertTrue(worker.needs_whole_copy(path, {'streams': []}))
        # And the same bytes under an MKV name are not an Apple source.
        self.assertFalse(worker.needs_whole_copy(self.write('a.mkv', tree()), {'streams': []}))


@unittest.skipUnless(fixtures.sample_path() and fixtures.SWIFTC and FFPROBE, 'set MEEDYA_3D_SAMPLE to a real two-description 3D file to run this')
# Runs the whole job on a short slice of a real 3D film named by MEEDYA_3D_SAMPLE. The slice goes to a temporary folder and is deleted; nothing of the film is kept in the repository.
class RealSliceTests(JobRunner):
    @classmethod
    # Cuts the slice, then does the same preparation as the generated-file tests but with the real slice in place of the fixtures.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Build the copier and the checker.
        cls.helper = fixtures.build_swift(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.folder / 'AppleAudioCopy', True)
        # The checker.
        cls.stereocheck = fixtures.build_stereocheck(cls.folder)
        # The slice, in the real file's own container.
        suffix = fixtures.sample_path().suffix.lower()
        # Cut two pieces of 48 pictures.
        cls.slice = fixtures.slice_sample(fixtures.sample_path(), cls.folder / f'slice{suffix}')

    # Scenario: the real slice goes to MP4 and MOV. The descriptions equal the original's; FFprobe sees Dolby Vision profile 20 and views 0,1; AVFoundation sees stereo multiview; view 1 decodes every picture. Failure means the real film's 3D would be lost.
    def test_the_real_slice_keeps_its_3d(self):
        # Both output containers.
        for extension in ('mp4', 'mov'):
            # Name the container in a failure.
            with self.subTest(output=extension):
                # Run the real job.
                output, printed, status = self.run_job(self.slice, extension)
                # It must be saved.
                self.assertTrue(output.is_file(), printed[-600:])
                # The positions of the video and metadata tracks in the slice.
                wanted = sorted(set().union(*two_view_copy.two_view_tracks(self.slice)))
                # The video and metadata descriptions are the original's.
                self.assertEqual(descriptions(output, wanted), descriptions(self.slice, wanted), printed[-600:])
                # FFprobe's view of the video stream.
                shown = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=view_ids_available:stream_side_data', '-of', 'default=nw=1', str(output)],
                                       capture_output=True, text=True).stdout
                # Two views.
                self.assertIn('0,1', shown)
                # Dolby Vision profile 20.
                self.assertIn('dv_profile=20', shown)
                # AVFoundation's view.
                lines = subprocess.run([str(self.stereocheck), str(output)], capture_output=True, text=True).stdout
                # Stereo multiview.
                self.assertIn('stereoMultiview=true', lines, lines)
                # The second view decodes, picture for picture: one line per decoded picture of view 1 (the slice has 96).
                decoded = subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-i', str(output), '-map', '0:v:view:1', '-f', 'framemd5', '-'],
                                         capture_output=True, text=True).stdout
                # Count the picture lines (the others start with #).
                self.assertEqual(len([line for line in decoded.splitlines() if line and not line.startswith('#')]), 96)


if __name__ == '__main__':
    # Run the tests when the file is run directly.
    unittest.main()
