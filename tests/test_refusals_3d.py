# Tests for the plain-words refusals of 3D video (issue #445, plan D-287 items 5 to 8, D-280, work package P3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that 3D video the chosen container cannot keep is refused BEFORE anything is written, with the real reason in plain
words: two-view video (Apple spatial video, MV-HEVC) into MKV or WebM, and layouts MP4 and MOV cannot state (right eye first, checkerboard and so on). It also proves
that the layouts that work (side by side and top and bottom, left eye first, into MP4 and, since decision 290, MOV; MP4 into MKV) still do.
The Matroska clips are made with FFmpeg and mkvmerge --stereo-mode; the two-view clips come from tests/two_view_fixtures.py.
A test whose tool is missing is skipped with the reason."""
# Why this test exists: build 74 refused a 3D file for the owner with the wrong advice ("Save it as MKV", which would drop
# the second eye), and sent side-by-side MKV files to MOV only to fail after the copy. Each test below checks the words of
# the refusal and that no file was left behind.
# Standard-library imports: shutil (finding tools), subprocess (running tools), sys (import path), tempfile (scratch
# folder), unittest (framework), pathlib (paths), unittest.mock (to skip the tool check).
import shutil
# subprocess runs FFmpeg and mkvmerge to make the Matroska clips.
import subprocess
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

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
from two_view_fixtures import lib  # noqa: E402
# The worker comes from the source folder (put on the path by the fixtures).
import remux_helper as worker  # noqa: E402

# Paths of the tools that make and read the clips, or None.
FFMPEG, FFPROBE, MKVMERGE = shutil.which('ffmpeg'), shutil.which('ffprobe'), shutil.which('mkvmerge')
# The words every refusal must end with, so the person knows nothing was written.
NOTHING_SAVED = 'Nothing was saved.'


# A small hand-built two-view file (no encoder needed): one video track with a second-view box in its description.
# Input: an optional edit (lead, skip) that hides the first picture. Output: the file's bytes.
def two_view_tree(edit=None):
    # One description with the configuration box and the second-view box; four samples.
    entry = b'\x00' * 78 + lib.box(b'hvcC', b'\x01' * 8) + lib.box(b'lhvC', b'\x01' * 8)
    # The track as build_mp4 wants it.
    track = {'id': 1, 'handler': b'vide', 'entries': [(b'hvc1', entry)], 'samples': [b'a' * 10, b'b' * 11, b'c' * 12, b'd' * 13],
             'delta': 600, 'scale': 600}
    # An edit list that skips the first picture, when asked.
    if edit:
        # Lead and skip, as build_mp4 reads them.
        track['edit'] = edit
    # Build the bytes.
    return fixtures.build_mp4([track])


# Shared plumbing: runs a remux and reports what it said and whether anything was left behind. It holds no tests itself.
class Refusals(unittest.TestCase):
    # A scratch folder per test class, removed afterwards.
    @classmethod
    def setUpClass(cls):
        # Make the folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)

    # Run a remux of a file into a fresh folder. Output: (message of the refusal or None, output path, items left in the folder).
    def attempt(self, source, extension):
        # A fresh folder, so leftovers are easy to see.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out.{extension}'
        # Skip the real tool check; the tools are present or the class is skipped.
        with patch.object(worker, 'check_dependencies', return_value=True):
            # The worker raises with the reason.
            try:
                # Run the real remux.
                worker.remux(source, output, lambda *args: None)
            # A refusal: keep its words.
            except (RuntimeError, ValueError) as refused:
                # The words and what was left behind.
                return str(refused), output, [item.name for item in output.parent.iterdir()]
        # No refusal: the file was saved.
        return None, output, [item.name for item in output.parent.iterdir()]

    # Check that a refusal happened with the wanted words, and that nothing was written. Input: the three values from attempt, the words that must appear, and the words that must not.
    def assert_refused(self, result, words, absent=()):
        # Split the result.
        message, output, left = result
        # It must have been refused.
        self.assertIsNotNone(message, 'the job was not refused')
        # Every wanted phrase must be there.
        for phrase in words:
            # Name the phrase in a failure.
            self.assertIn(phrase, message)
        # No unwanted phrase may be there.
        for phrase in absent:
            # Name the phrase in a failure.
            self.assertNotIn(phrase, message)
        # The refusal says nothing was saved, and nothing was.
        self.assertTrue(message.endswith(NOTHING_SAVED), message)
        # No output file and no staging folder.
        self.assertFalse(output.exists(), message)
        # Nothing left in the folder at all.
        self.assertEqual(left, [], message)


@unittest.skipUnless(FFMPEG and FFPROBE and MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
# Protects the guarantee that a both-eyes-in-one-picture MKV is either saved with its layout stated correctly or refused with the reason before any copying. Failure means a 3D layout could be saved wrongly or refused with advice that does not help.
class FramePackedTests(Refusals):
    @classmethod
    # Makes one MKV per layout with mkvmerge --stereo-mode, once.
    def setUpClass(cls):
        # The scratch folder.
        super().setUpClass()
        # A short clip with picture and sound.
        base = cls.folder / 'base.mkv'
        # FFmpeg makes it from test sources.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=24:duration=1',
                        '-f', 'lavfi', '-i', 'sine=d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(base)], check=True)
        # Matroska StereoMode numbers by the name FFprobe gives them.
        cls.modes = {'left_right': 1, 'bottom_top': 2, 'top_bottom': 3, 'checkerboard_rl': 4, 'right_left': 11}
        # The clips by layout name.
        cls.clips = {}
        # Each layout.
        for name, number in cls.modes.items():
            # The file for this layout.
            clip = cls.folder / f'{name}.mkv'
            # mkvmerge writes the StereoMode element.
            subprocess.run([MKVMERGE, '-q', '-o', str(clip), '--stereo-mode', f'0:{number}', str(base)], check=True)
            # Keep it.
            cls.clips[name] = clip

    # Scenario: regression (passes before and after). Left-first side by side and top and bottom MKV files go into MP4 with the layout box. Failure means a working conversion broke.
    def test_left_first_layouts_still_go_into_mp4(self):
        # The two layouts MP4 can state.
        for name in ('left_right', 'top_bottom'):
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Save it.
                message, output, _ = self.attempt(self.clips[name], 'mp4')
                # It must be saved.
                self.assertIsNone(message)
                # The file exists.
                self.assertTrue(output.is_file())

    # Scenario: regression. An MP4 with a layout box goes into MKV and the Matroska StereoMode is 1 (side by side, left first; half and full side by side both mean this). Failure means the layout was lost or mislabelled on the way back.
    def test_side_by_side_mp4_goes_back_to_stereo_mode_1(self):
        # First make the MP4 from the MKV.
        message, mp4, _ = self.attempt(self.clips['left_right'], 'mp4')
        # It must have been saved.
        self.assertIsNone(message)
        # Now save that MP4 as MKV.
        message, output, _ = self.attempt(mp4, 'mkv')
        # It must be saved.
        self.assertIsNone(message)
        # The StereoMode tag as FFprobe names it; 'left_right' is StereoMode 1.
        tag = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_tags=stereo_mode', '-of', 'csv=p=0', str(output)],
                             capture_output=True, text=True).stdout.strip()
        # It must say side by side, left eye first.
        self.assertEqual(tag, 'left_right')

    # Scenario: side by side or top and bottom with the left eye first into MOV. Since decision 290 the job saves, with the layout box written (tests/test_frame_packed_mov.py checks the boxes). Failure means MOV is refused again.
    def test_left_first_layouts_into_mov_are_saved(self):
        # The two left-first layouts.
        for name in ('left_right', 'top_bottom'):
            # Name the layout in a failure.
            with self.subTest(layout=name):
                # Try it.
                message, output, _ = self.attempt(self.clips[name], 'mov')
                # It must be saved.
                self.assertIsNone(message)
                # The file exists.
                self.assertTrue(output.is_file())

    # Scenario: right eye first (side by side and top and bottom) into MP4 or MOV. The MP4 layout box cannot say which eye comes first, so writing it would swap the eyes; the job is refused with that reason. Failure means the eyes would be swapped or the advice is "Use MKV." with no reason.
    def test_right_eye_first_is_refused_into_mp4_and_mov(self):
        # Both right-first layouts, both containers.
        for name, words in (('right_left', 'side by side with the right eye first'), ('bottom_top', 'top and bottom with the right eye first')):
            # Each container.
            for extension in ('mp4', 'mov'):
                # Name the case in a failure.
                with self.subTest(layout=name, output=extension):
                    # Try it.
                    result = self.attempt(self.clips[name], extension)
                    # The reason names the layout, says what MP4 can state, and says to keep MKV.
                    self.assert_refused(result, (words, 'left eye first', 'Keep it as MKV'))

    # Scenario: a layout MP4 has no word for (checkerboard). It is named in words and refused. Failure means the person is told only "cannot preserve the verified stereoscopic layout".
    def test_other_layouts_are_named_in_words(self):
        # Try it.
        result = self.attempt(self.clips['checkerboard_rl'], 'mp4')
        # The layout is named, the limit stated and MKV suggested.
        self.assert_refused(result, ('checkerboard', 'MP4 and MOV can only say side by side or top and bottom with the left eye first', 'Keep it as MKV'),
                            absent=('verified stereoscopic layout',))

    # Scenario: the queue leaves MOV and MP4 open for a left-first side by side MKV (MOV since decision 290). Failure means the screen hides a format that works.
    def test_the_queue_offers_mov_and_mp4_for_side_by_side(self):
        # What the app is sent when the file joins the queue.
        info = worker.queue_inspection(worker.probe(self.clips['left_right']), str(self.clips['left_right']))
        # Neither format has a reason.
        self.assertEqual((info['formatErrors']['MOV'], info['formatErrors']['MP4']), ({}, {}))


# Protects the guarantee that 3D video with two views is never offered, or written, as MKV or WebM, and that the reason is the first thing the person is told. Failure means the person gets advice that would lose the second eye, or a reason that is not the real one.
class TwoViewTests(Refusals):
    # The reason's key words, shared by the checks below.
    # MKV can hold two views (D-296); the refusal names what a copy would lose instead.
    WORDS = ('3D video with two views', 'one for each eye', 'Matroska (MKV) can hold two views', 'Dolby Vision profile 20',
             'Apple devices cannot play MKV', 'Save it as MP4 or MOV')

    # Scenario: a hand-built two-view file into MKV. Failure means MKV is not refused for two-view video.
    def test_two_view_video_into_mkv_is_refused(self):
        # Write the file.
        path = self.folder / 'tree.mp4'
        # The bytes.
        path.write_bytes(two_view_tree())
        # Try it.
        result = self.attempt(path, 'mkv')
        # The two-views reason, and not the old advice that would lose an eye.
        self.assert_refused(result, self.WORDS, absent=('Save it as MKV',))

    # Scenario: the same file with an edit list that hides a picture. The two-views reason must still come first, before the hidden-picture refusal. Failure means another reason hides the real one.
    def test_the_two_views_reason_comes_before_every_other(self):
        # Write the file.
        path = self.folder / 'hidden.mp4'
        # An edit list that skips the first picture (lead 0, skip 600 ticks).
        path.write_bytes(two_view_tree(edit=(0, 600)))
        # Try it.
        result = self.attempt(path, 'mkv')
        # Still the two-views reason.
        self.assert_refused(result, self.WORDS)

    # Scenario: MP4 and MOV output from a route that bypasses the whole copy (a direct remux call). The reason says the 3D video is copied whole and this route would lose the views. Failure means the FFmpeg route silently writes a one-eye file.
    def test_the_ffmpeg_route_into_mp4_and_mov_is_refused(self):
        # Write the file.
        path = self.folder / 'bypass.mp4'
        # The bytes.
        path.write_bytes(two_view_tree())
        # Both containers.
        for extension in ('mp4', 'mov'):
            # Name the container in a failure.
            with self.subTest(output=extension):
                # Try it.
                result = self.attempt(path, extension)
                # The reason.
                self.assert_refused(result, ('3D video is copied whole so that both views and their details are kept', 'this route would lose them'))

    # Scenario: the check that greys out formats in the queue says the same thing for MKV and WebM. Failure means the screen offers a format that cannot hold the second view.
    def test_the_formats_check_names_the_two_views(self):
        # Write the file.
        path = self.folder / 'native.mp4'
        # The bytes.
        path.write_bytes(two_view_tree())
        # MKV: the compatibility check raises with the reason.
        with self.assertRaises(RuntimeError) as caught:
            # The movie description is not needed for the two-view check, so give a minimal one.
            worker.check_native_video_compatibility(path, {'streams': [], 'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}}, '.mkv')
        # The words.
        for phrase in self.WORDS:
            # Each phrase is there.
            self.assertIn(phrase, str(caught.exception))
        # WebM is named by its own name.
        with self.assertRaises(RuntimeError) as caught:
            # Same call for WebM.
            worker.refuse_two_views(path, '.webm')
        # It says WebM, not Matroska.
        self.assertIn('WebM cannot hold the second view', str(caught.exception))

    # Scenario: a file with one view is never touched by the two-view refusal. Failure means ordinary files would be refused.
    def test_one_view_video_is_not_refused(self):
        # A one-view file.
        flat = fixtures.build_mp4([{'id': 1, 'handler': b'vide', 'entries': [(b'avc1', b'\x00' * 78 + lib.box(b'avcC', b'\x01' * 8))],
                                    'samples': [b'a' * 10, b'b' * 10], 'delta': 600, 'scale': 600}])
        # Write it.
        path = self.folder / 'flat.mp4'
        # The bytes.
        path.write_bytes(flat)
        # No refusal for any container.
        for extension in ('.mkv', '.webm', '.mp4', '.mov'):
            # Name the container in a failure.
            with self.subTest(output=extension):
                # Nothing is raised.
                self.assertIsNone(worker.refuse_two_views(path, extension))


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# The same refusals on files made by the Mac's own MV-HEVC encoder, including one shaped like the owner's file (Dolby Vision, two picture descriptions) that build 74 refused with "Save it as MKV".
class GeneratedTwoViewTests(Refusals):
    @classmethod
    # Builds the generator and makes the files once; skips the class when this Mac cannot encode MV-HEVC.
    def setUpClass(cls):
        # The scratch folder.
        super().setUpClass()
        # The generator program.
        generator = fixtures.build_generator(cls.folder)
        # A plain two-view file.
        cls.plain = fixtures.make_two_view(generator, cls.folder / 'plain.mp4', 24)
        # One that looks like the owner's: two picture descriptions.
        cls.owner = fixtures.make_two_view(generator, cls.folder / 'owner.mp4', 96)
        # Make it so.
        fixtures.like_owner_file(cls.owner)

    # Scenario: both files into MKV. The owner-shaped one used to be refused for its two descriptions with "Save it as MKV". Failure means the wrong advice is given.
    def test_generated_two_view_files_into_mkv(self):
        # Each file.
        for name, path in (('plain', self.plain), ('owner-like', self.owner)):
            # Name it in a failure.
            with self.subTest(file=name):
                # Try it.
                result = self.attempt(path, 'mkv')
                # The two-views reason, never the old advice.
                self.assert_refused(result, TwoViewTests.WORDS, absent=('Save it as MKV', 'picture shapes'))

    # Scenario: the queue's format check for the owner-shaped file says the two-views reason for MKV and WebM, and still offers MP4 and MOV as whole copies. Failure means the screen greys out the wrong formats or gives the wrong reason.
    def test_the_queue_says_the_two_views_reason(self):
        # What the app is sent when the file joins the queue.
        info = worker.queue_inspection(worker.probe(self.owner), str(self.owner))
        # MKV and WebM carry the reason in both cases.
        for container in ('MKV', 'WEBM'):
            # Both the keep and the leave-out cases.
            for case in ('keep', 'omit'):
                # Name them in a failure.
                with self.subTest(container=container, case=case):
                    # The words.
                    # WebM cannot hold a second view at all; MKV can, and says what it would lose (D-296).
                    self.assertIn('WebM cannot hold the second view' if container == 'WEBM' else 'can hold two views', info['formatErrors'][container][case])
        # MP4 and MOV stay open as whole copies.
        self.assertEqual(info['appleCopy'], ['MP4', 'MOV'])


# Run the tests when this file is run directly.
if __name__ == '__main__':
    # Hand over to the framework.
    unittest.main()
