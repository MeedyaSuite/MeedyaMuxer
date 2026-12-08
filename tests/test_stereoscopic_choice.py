# Tests for the per-file Stereoscopic choice, worker side (issue #447, decision D-280, plan package P6a).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves what a job's `stereoscopic` value does: Auto (or a missing value) keeps what the file says; Off marks a packed-3D
video as flat; side by side and top and bottom, with the left or the right eye first, state a layout. The value reaches
the file as the Matroska StereoMode number (MKV) or the 'st3d' and 'vexu' boxes of every picture description (MP4, MOV),
and the check afterwards fails the job when the written file does not say what was chosen. Choices a file or format cannot
take are refused in plain words before anything is written. Clips come from FFmpeg and mkvmerge --stereo-mode, two-view
files from tests/two_view_fixtures.py. A test whose tool is missing is skipped with the reason."""
# Why this test exists: until now the app could only keep a file's 3D marking or lose it; a person could not mark an
# unmarked side-by-side video as 3D, or turn the marking off. Each test below names the file, the choice and the result.
# Standard-library imports: io (swallow the job's output), json (not used by the job here), shutil (finding tools),
# subprocess (running tools), sys (import path), tempfile (scratch folder), unittest (framework), pathlib (paths),
# unittest.mock (to skip the tool check and the run log).
import io
# shutil finds the tools.
import shutil
# subprocess runs FFmpeg, FFprobe and mkvmerge.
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
import video_preservation as preservation  # noqa: E402

# Paths of the tools that make and read the clips, or None.
FFMPEG, FFPROBE, MKVMERGE = shutil.which('ffmpeg'), shutil.which('ffprobe'), shutil.which('mkvmerge')
# The words every refusal ends with.
NOTHING_SAVED = 'Nothing was saved.'
# The StereoMode number mkvmerge writes for each layout name.
NUMBERS = {'left_right': 1, 'bottom_top': 2, 'top_bottom': 3, 'right_left': 11}


# A small hand-built two-view file: one video track with a second-view box in its description.
def two_view_file(folder):
    # One description with the configuration box and the second-view box; four samples.
    entry = b'\x00' * 78 + lib.box(b'hvcC', b'\x01' * 8) + lib.box(b'lhvC', b'\x01' * 8)
    # The track as build_mp4 wants it.
    track = {'id': 1, 'handler': b'vide', 'entries': [(b'hvc1', entry)], 'samples': [b'a' * 10, b'b' * 11, b'c' * 12, b'd' * 13],
             'delta': 600, 'scale': 600}
    # Write it.
    path = folder / 'two-view.mp4'
    # The bytes.
    path.write_bytes(fixtures.build_mp4([track]))
    # The file.
    return path


@unittest.skipUnless(FFMPEG and FFPROBE and MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
# Makes the clips once and gives the helpers every test class below uses. It holds no tests itself.
class Clips(unittest.TestCase):
    @classmethod
    # A short picture-and-sound clip, and one MKV per layout with mkvmerge, plus MP4 versions made by FFmpeg.
    def setUpClass(cls):
        # The scratch folder, removed when the class is done.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The flat clip.
        base = cls.folder / 'flat.mkv'
        # FFmpeg makes it from test sources.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=24:duration=1',
                        '-f', 'lavfi', '-i', 'sine=d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(base)], check=True)
        # The clips by layout name; 'flat' has no marking.
        cls.mkv = {'flat': base}
        # One marked clip per layout.
        for name, number in NUMBERS.items():
            # The file for this layout.
            clip = cls.folder / f'{name}.mkv'
            # mkvmerge writes the StereoMode element.
            subprocess.run([MKVMERGE, '-q', '-o', str(clip), '--stereo-mode', f'0:{number}', str(base)], check=True)
            # Keep it.
            cls.mkv[name] = clip
        # MP4 versions: a flat one, and a side-by-side one with the layout box (made by the worker, as the app would).
        cls.flat_mp4 = cls.folder / 'flat.mp4'
        # FFmpeg copies the flat clip.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(base), '-c', 'copy', str(cls.flat_mp4)], check=True)
        # The marked MP4, saved through the worker with no choice.
        cls.sbs_mp4 = cls.folder / 'sbs.mp4'
        # Save it.
        message, _ = cls.attempt(cls.mkv['left_right'], cls.sbs_mp4)
        # It must have worked.
        assert message is None, message

    # Run the real remux and report what happened. Input: source, destination and the choice (None leaves the key out).
    # Output: (the refusal's words or None, the folder's item names).
    @classmethod
    def attempt(cls, source, destination, choice=None):
        # Only name the choice when one is given, so the missing case is the real default.
        named = {} if choice is None else {'stereoscopic': choice}
        # Skip the real tool check; the tools are present or the class is skipped.
        with patch.object(worker, 'check_dependencies', return_value=True):
            # The worker raises with the reason.
            try:
                # Run the real remux.
                worker.remux(source, destination, lambda *args: None, **named)
            # A refusal: keep its words.
            except (RuntimeError, ValueError) as refused:
                # The words and what was left behind.
                return str(refused), sorted(item.name for item in Path(destination).parent.iterdir())
        # No refusal: the file was saved.
        return None, sorted(item.name for item in Path(destination).parent.iterdir())

    # Run a job the way the app does and return what was reported as the failure (or None) and the output path.
    def run_job(self, source, extension, **extra):
        # The output path.
        destination = self.output(extension)
        # Failure messages collected for this one run.
        said = []
        # The job as the app builds it, with every key the route reads.
        job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': {},
               'titles': False, **extra}
        # Patch the run log, the output, the tool check and the failure report.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), patch.object(worker, 'close_run_log'), \
                patch('sys.stdout', new_callable=io.StringIO), patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            # run_native_job may end by SystemExit after reporting a failure.
            try:
                # Run it.
                worker.run_native_job(job)
            # The failure is already in `said`.
            except SystemExit:
                # Nothing more to do.
                pass
        # The failure words (or None) and the output.
        return (said[0] if said else None), destination

    # A fresh output path in its own folder, so leftovers are easy to see.
    def output(self, extension):
        # A new folder under the scratch folder.
        return Path(tempfile.mkdtemp(dir=self.folder)) / f'out.{extension}'

    # The StereoMode number of the first video track of an MKV (None for flat).
    def number(self, path):
        # mkv_video_signals drops a StereoMode of 0 so flat reads as None.
        return preservation.mkv_video_signals(path)[0][0].get(0x53b8)

    # The layout and eye marker boxes of each description of the first video track of an MP4 or MOV.
    def layout(self, path):
        # mp4_video_signals reads the stereo boxes per description by track id; take the first video track.
        entries = next(iter(preservation.mp4_video_signals(path).values()))[0]
        # Keep only the two boxes the choice writes.
        return [tuple((key, data) for key, data in entry if key in (b'st3d', b'vexu')) for entry in entries]

    # The layout boxes a choice must leave in each description. Input: the choice and the output extension. Output: a list with one tuple.
    def boxes(self, choice, extension):
        # Off leaves none; a layout leaves the layout box and 'vexu' (with the pack box in a MOV).
        return [preservation.choice_boxes(choice)]

    # Check that a refusal happened with the wanted words, and that nothing was written.
    def assert_refused(self, result, words):
        # Split the result.
        message, left = result
        # It must have been refused.
        self.assertIsNotNone(message, 'the job was not refused')
        # Every wanted phrase must be there.
        for phrase in words:
            # Name the phrase in a failure.
            self.assertIn(phrase, message)
        # The refusal says nothing was saved, and nothing was.
        self.assertTrue(message.endswith(NOTHING_SAVED), message)
        # Nothing left in the folder at all.
        self.assertEqual(left, [], message)


# Protects the value itself: a missing value is Auto and a value that is not understood is refused in plain words. Failure means a job with no value could be refused, or a typo could be taken as a choice.
class ValueTests(unittest.TestCase):
    # Scenario: no value, an empty value, and any capitals. Failure means the default is not Auto.
    def test_missing_means_auto(self):
        # None and empty are Auto.
        self.assertEqual(preservation.normalise_choice(None), 'auto')
        # Empty is Auto too.
        self.assertEqual(preservation.normalise_choice(''), 'auto')
        # Capitals do not matter.
        self.assertEqual(preservation.normalise_choice('Left_Right'), 'left_right')
        # Every named value is accepted as it is.
        for name in ('auto', 'off', 'left_right', 'right_left', 'top_bottom', 'bottom_top'):
            # Name it in a failure.
            with self.subTest(value=name):
                # Accepted.
                self.assertEqual(preservation.normalise_choice(name), name)

    # Scenario: values that are not choices. Failure means a typo is silently taken as Auto.
    def test_unknown_values_are_refused(self):
        # Words, a number and a list.
        for value in ('sideways', 3, ['off']):
            # Name it in a failure.
            with self.subTest(value=value):
                # A plain ValueError that ends with the nothing-saved line.
                with self.assertRaises(ValueError) as caught:
                    # Normalise it.
                    preservation.normalise_choice(value)
                # The words.
                self.assertIn('Stereoscopic choice must be', str(caught.exception))
                # Nothing was saved.
                self.assertTrue(str(caught.exception).endswith(NOTHING_SAVED))


# Protects the Matroska side: each choice writes the StereoMode number it means, Off writes flat, and Auto changes nothing. Failure means a file is saved with the wrong 3D marking.
class MatroskaTests(Clips):
    # Scenario: every layout choice on an unmarked MKV, and on one marked differently. Failure means the number written is not the one chosen.
    def test_each_layout_gives_its_number(self):
        # Each source: no marking, and the opposite marking.
        for source in ('flat', 'left_right'):
            # Each choice.
            for choice, number in NUMBERS.items():
                # Name the case in a failure.
                with self.subTest(source=source, choice=choice):
                    # Save it.
                    output = self.output('mkv')
                    # Run.
                    message, _ = self.attempt(self.mkv[source], output, choice)
                    # It must be saved.
                    self.assertIsNone(message)
                    # The number is the chosen one.
                    self.assertEqual(self.number(output), number)

    # Scenario: Off on a side-by-side MKV. Failure means the file still says 3D.
    def test_off_marks_a_packed_video_flat(self):
        # Save it.
        output = self.output('mkv')
        # Run.
        message, _ = self.attempt(self.mkv['left_right'], output, 'off')
        # It must be saved.
        self.assertIsNone(message)
        # No number means flat.
        self.assertIsNone(self.number(output))
        # FFprobe agrees: no layout tag.
        tag = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_tags=stereo_mode', '-of', 'csv=p=0', str(output)],
                             capture_output=True, text=True).stdout.strip()
        # Nothing, or mono.
        self.assertIn(tag, ('', 'mono'))

    # Scenario: regression (passes before and after). Auto, and no value at all, keep the marking as it was. Failure means the default changed a file.
    def test_auto_keeps_what_the_file_says(self):
        # No value, then Auto.
        for choice in (None, 'auto'):
            # Name the case in a failure.
            with self.subTest(choice=choice):
                # Save it.
                output = self.output('mkv')
                # Run.
                message, _ = self.attempt(self.mkv['right_left'], output, choice)
                # It must be saved.
                self.assertIsNone(message)
                # Still right eye first.
                self.assertEqual(self.number(output), 11)


# Protects the MP4 and MOV side: each left-first choice writes the layout box and the eye marker into every description, Off removes them, and the rest of the description is kept. Failure means the box is wrong or other boxes are lost.
class QuickTimeTests(Clips):
    # Scenario: layouts into MP4 from a flat MKV, a flat MP4, and a marked MKV. Failure means the st3d mode byte is wrong.
    def test_layouts_write_the_st3d_box(self):
        # The mode byte for each left-first layout.
        for choice, mode in (('left_right', 2), ('top_bottom', 1)):
            # Each source.
            for source in (self.mkv['flat'], self.flat_mp4, self.mkv['top_bottom'] if mode == 2 else self.mkv['left_right']):
                # Name the case in a failure.
                with self.subTest(source=source.name, choice=choice):
                    # Save it.
                    output = self.output('mp4')
                    # Run.
                    message, _ = self.attempt(source, output, choice)
                    # It must be saved.
                    self.assertIsNone(message)
                    # Every description holds the layout box, the eye marker and the pack box, and nothing else about layout.
                    self.assertEqual(self.layout(output), [((b'st3d', bytes([0, 0, 0, 0, mode])), (b'vexu', preservation.BARE_VEXU + preservation.frame_packing_box(choice)))])
                    # The box matches the helper's own account of the choice.
                    self.assertEqual(self.layout(output), self.boxes(choice, 'mp4'))

    # Scenario: Off on a side-by-side MP4 into MP4 and MOV. Failure means a layout box is left behind, or the codec setup is lost.
    def test_off_removes_the_layout_boxes(self):
        # Both containers.
        for extension in ('mp4', 'mov'):
            # Name the case in a failure.
            with self.subTest(output=extension):
                # Save it.
                output = self.output(extension)
                # Run.
                message, _ = self.attempt(self.sbs_mp4, output, 'off')
                # It must be saved.
                self.assertIsNone(message)
                # No layout box in any description.
                self.assertEqual(self.layout(output), [()])
                # The picture is still there: FFprobe reads the video and its codec setup.
                codec = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream=codec_name,width', '-of', 'csv=p=0', str(output)],
                                       capture_output=True, text=True).stdout.strip()
                # H.264 at the clip's width.
                self.assertEqual(codec, 'h264,320')

    # Scenario: Off on an MKV with a side-by-side marking, into MP4. Failure means the MP4 still says 3D.
    def test_off_from_an_mkv_into_mp4(self):
        # Save it.
        output = self.output('mp4')
        # Run.
        message, _ = self.attempt(self.mkv['left_right'], output, 'off')
        # It must be saved.
        self.assertIsNone(message)
        # No layout box.
        self.assertEqual(self.layout(output), [()])

    # Scenario: a layout chosen for a flat MP4 or MKV and saved as MOV, and a marked MP4 saved as MOV with a different layout. In a MOV the 'vexu' box also holds the pack box macOS reads (decision 290). Failure means the layout is lost or refused where it can be written.
    def test_a_layout_into_mov_gets_the_pack_box(self):
        # Each source and choice.
        for source, choice, mode in ((self.flat_mp4, 'left_right', 2), (self.sbs_mp4, 'top_bottom', 1), (self.mkv['flat'], 'top_bottom', 1),
                                     (self.mkv['left_right'], 'top_bottom', 1)):
            # Name the case in a failure.
            with self.subTest(source=source.name, choice=choice):
                # Save it.
                output = self.output('mov')
                # Run.
                message, _ = self.attempt(source, output, choice)
                # It must be saved.
                self.assertIsNone(message)
                # The layout box and the eye marker followed by the pack box.
                self.assertEqual(self.layout(output), self.boxes(choice, 'mov'))
                # The layout box says the mode asked for.
                self.assertEqual(self.layout(output)[0][0], (b'st3d', bytes([0, 0, 0, 0, mode])))
                # The pack box is inside 'vexu'.
                self.assertIn(preservation.frame_packing_box(choice), self.layout(output)[0][1][1])

    # Scenario: an MP4 made from the chosen layout goes back to MKV and states the same layout. Failure means the choice does not survive the way back.
    def test_the_choice_survives_the_way_back_to_mkv(self):
        # Mark a flat MP4 as top and bottom.
        marked = self.output('mp4')
        # Run.
        self.assertIsNone(self.attempt(self.flat_mp4, marked, 'top_bottom')[0])
        # Save that as MKV with no choice.
        output = self.output('mkv')
        # Run.
        self.assertIsNone(self.attempt(marked, output)[0])
        # StereoMode 3, top and bottom with the left eye first.
        self.assertEqual(self.number(output), 3)

    # Scenario: regression (passes before and after). Auto keeps the layout box of a marked MKV in MP4. Failure means the default changed a file.
    def test_auto_keeps_the_layout_box(self):
        # Save it with no value.
        output = self.output('mp4')
        # Run.
        message, _ = self.attempt(self.mkv['left_right'], output)
        # It must be saved.
        self.assertIsNone(message)
        # Side by side, left first.
        self.assertEqual(self.layout(output)[0][0], (b'st3d', bytes([0, 0, 0, 0, 2])))


# Protects the refusals: a choice a file or a format cannot take stops the job before anything is written, with the reason in plain words and the way out. Failure means a wrong marking is written or the reason is not the real one.
class RefusalTests(Clips):
    # Scenario: right eye first into MP4 and MOV (D-287). The layout box cannot say which eye is first. Failure means the eyes would be swapped.
    def test_right_eye_first_is_refused_into_mp4_and_mov(self):
        # Both right-first layouts.
        for choice, words in (('right_left', 'side by side with the right eye first'), ('bottom_top', 'top and bottom with the right eye first')):
            # Both containers.
            for extension in ('mp4', 'mov'):
                # Name the case in a failure.
                with self.subTest(choice=choice, output=extension):
                    # Run.
                    result = self.attempt(self.mkv['flat'], self.output(extension), choice)
                    # The layout is named, the limit stated and the way out given.
                    self.assert_refused(result, (words, 'left eye first', 'Keep it as MKV'))

    # Scenario: Off on a video that is not marked as 3D. Failure means a choice that does nothing is accepted.
    def test_off_needs_a_packed_video(self):
        # A flat MKV and a flat MP4.
        for source in (self.mkv['flat'], self.flat_mp4):
            # Name the case in a failure.
            with self.subTest(source=source.name):
                # Run.
                result = self.attempt(source, self.output('mkv'), 'off')
                # The reason.
                self.assert_refused(result, ('Off turns off the 3D marking', 'not marked as 3D', 'Set it to Auto'))

    # Scenario: a value that is not a choice reaches the worker. Failure means it is taken as Auto.
    def test_an_unknown_value_is_refused(self):
        # Run.
        result = self.attempt(self.mkv['flat'], self.output('mkv'), 'sideways')
        # The reason.
        self.assert_refused(result, ('Stereoscopic choice must be',))

    # Scenario: video with a separate picture for each eye. Any choice but Auto is refused, in every format; Auto is not. Failure means a two-view file could be marked as flat or packed.
    def test_two_view_video_takes_no_choice(self):
        # The hand-built two-view file.
        path = two_view_file(self.folder)
        # The probe is not needed for the two-view check, so a minimal one is given.
        movie = {'streams': [], 'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}}
        # Every choice but Auto, every format.
        for choice in preservation.STEREO_CHOICES[1:]:
            # Every output.
            for extension in ('.mkv', '.mp4', '.mov', '.webm'):
                # Name the case in a failure.
                with self.subTest(choice=choice, output=extension):
                    # The reason names the two pictures and the way out.
                    reason = worker.stereo_choice_reason(movie, path, extension, choice)
                    # The words.
                    self.assertIn('separate picture for each eye', reason)
                    # The way out and the nothing-saved line.
                    self.assertTrue(reason.endswith('Set it to Auto. ' + NOTHING_SAVED), reason)
        # Auto is never refused.
        self.assertIsNone(worker.stereo_choice_reason(movie, path, '.mp4', 'auto'))
        # What the Queue is told.
        self.assertEqual(worker.stereo_state(movie, path), {'kind': 'two-view', 'layout': None, 'leftFirst': None})

    # Scenario: a file copied whole by macOS (spatial sound or timed data). Failure means a choice is ignored silently on a route that cannot take it.
    def test_a_whole_copy_takes_no_choice(self):
        # The probe of an ordinary MKV is enough for the rule.
        movie = worker.probe(self.mkv['flat'])
        # Each choice but Auto.
        for choice in preservation.STEREO_CHOICES[1:]:
            # Name the case in a failure.
            with self.subTest(choice=choice):
                # The reason.
                reason = worker.stereo_choice_reason(movie, None, '.mp4', choice, whole_copy=True)
                # The words.
                self.assertIn('copied whole by macOS', reason)
                # The nothing-saved line.
                self.assertTrue(reason.endswith(NOTHING_SAVED))
        # Auto is not refused.
        self.assertIsNone(worker.stereo_choice_reason(movie, None, '.mp4', 'auto', whole_copy=True))

    # Scenario: WebM is a plain copy of the tracks. Failure means a choice is dropped silently.
    def test_webm_takes_no_choice(self):
        # The probe.
        movie = worker.probe(self.mkv['left_right'])
        # The reason.
        reason = worker.stereo_choice_reason(movie, None, '.webm', 'top_bottom')
        # The words.
        self.assertIn('WebM copy keeps the 3D marking as it is', reason)


# Protects the Queue's side of the choice: what the file says about its 3D, and the reason each choice cannot be used for each format. Failure means the menu shows the wrong state or offers a choice that then fails.
class InspectionTests(Clips):
    # Scenario: the state of an MKV per layout, of an MP4 with a layout box, and of flat files. Failure means the menu is set up for the wrong file.
    def test_the_state_of_each_file(self):
        # Each marked MKV.
        for name, first in (('left_right', True), ('top_bottom', True), ('right_left', False), ('bottom_top', False)):
            # Name the case in a failure.
            with self.subTest(file=name):
                # What the app is sent.
                state = worker.queue_inspection(worker.probe(self.mkv[name]), str(self.mkv[name]))['stereo']
                # Packed, with the layout and the eye order.
                self.assertEqual((state['kind'], state['layout'], state['leftFirst']), ('frame-packed', name, first))
        # The MP4 made from the side-by-side MKV states the same layout through its box.
        state = worker.queue_inspection(worker.probe(self.sbs_mp4), str(self.sbs_mp4))['stereo']
        # Side by side, left eye first.
        self.assertEqual((state['kind'], state['layout'], state['leftFirst']), ('frame-packed', 'left_right', True))
        # Flat files.
        for path in (self.mkv['flat'], self.flat_mp4):
            # Name the case in a failure.
            with self.subTest(file=path.name):
                # What the app is sent.
                state = worker.queue_inspection(worker.probe(path), str(path))['stereo']
                # Nothing is packed.
                self.assertEqual((state['kind'], state['layout'], state['leftFirst']), ('none', None, None))

    # Scenario: the reasons the menu greys choices out with. Failure means the screen and the run disagree.
    def test_the_reasons_by_choice_and_format(self):
        # A flat MKV.
        flat = worker.queue_inspection(worker.probe(self.mkv['flat']), str(self.mkv['flat']))['stereo']['choiceErrors']
        # Off has nothing to turn off, in every format.
        for name in ('MKV', 'MP4', 'MOV', 'WEBM'):
            # Name the format in a failure.
            with self.subTest(format=name):
                # A reason is given (WebM gives its own).
                self.assertNotEqual(flat['off'][name], '')
        # A layout is open for MKV, MP4 and MOV, and refused for WebM.
        self.assertEqual((flat['left_right']['MKV'], flat['left_right']['MP4']), ('', ''))
        # MOV from an MKV takes it too (decision 290).
        self.assertEqual(flat['left_right']['MOV'], '')
        # WebM keeps the marking as it is.
        self.assertIn('WebM copy', flat['left_right']['WEBM'])
        # Right eye first is open for MKV only.
        self.assertEqual(flat['right_left']['MKV'], '')
        # And refused for MP4 and MOV with the layout named.
        self.assertIn('right eye first', flat['right_left']['MP4'])
        # A packed MKV can be turned off in MKV, MP4 and MOV.
        packed = worker.queue_inspection(worker.probe(self.mkv['left_right']), str(self.mkv['left_right']))['stereo']['choiceErrors']
        # Off is open for the three video formats.
        self.assertEqual((packed['off']['MKV'], packed['off']['MP4'], packed['off']['MOV']), ('', '', ''))

    # Scenario: a two-view file. Failure means the menu offers a choice the worker refuses.
    def test_two_view_files_grey_every_choice_out(self):
        # The hand-built file and its probe.
        path = two_view_file(self.folder)
        # The probe needs a real ffprobe run only for the streams, which the two-view test does not use.
        movie = {'streams': [], 'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}}
        # What the app is told.
        stereo = worker.stereo_inspection(movie, path)
        # Two-view.
        self.assertEqual(stereo['kind'], 'two-view')
        # Every choice has a reason in every format.
        for choice, reasons in stereo['choiceErrors'].items():
            # Every format.
            for name, reason in reasons.items():
                # Name the case in a failure.
                with self.subTest(choice=choice, format=name):
                    # The same reason everywhere.
                    self.assertIn('separate picture for each eye', reason)


# Protects #469: a file that is not an MKV, MP4, M4V or MOV is copied track for track, so a Stereoscopic choice is refused for it and the Queue is told why. Failure means the choice is ignored and a flat file is saved as if it had worked.
class PlainCopySourceTests(Clips):
    # A copy of the flat MKV under another extension; FFprobe reads the content, not the name.
    def renamed(self, extension):
        # The new path.
        path = self.folder / f'copy{extension}'
        # Same bytes.
        path.write_bytes(self.mkv['flat'].read_bytes())
        # The file.
        return path

    # Scenario: .mk3d, .ts and .avi sources with a choice on the job route. Failure means a flat file is saved with success.
    def test_the_job_refuses_a_choice_for_a_plain_copy_source(self):
        # Each extension that takes the plain-copy route.
        for extension in ('.mk3d', '.ts', '.avi'):
            # Each output format.
            for output in ('mkv', 'mp4'):
                # Name the case in a failure.
                with self.subTest(source=extension, output=output):
                    # Run with a layout choice.
                    failure, written = self.run_job(self.renamed(extension), output, stereoscopic='left_right')
                    # Refused in plain words.
                    self.assertIsNotNone(failure)
                    # The reason names the copy and the way out.
                    self.assertIn('copied track for track', failure)
                    # Nothing was written.
                    self.assertEqual([item.name for item in written.parent.iterdir()], [])

    # Scenario: the same files and Auto. Failure means Auto is refused too.
    def test_auto_is_still_allowed_for_a_plain_copy_source(self):
        # A .mk3d file with no choice.
        failure, written = self.run_job(self.renamed('.mk3d'), 'mkv')
        # It is saved.
        self.assertIsNone(failure)
        # The file exists.
        self.assertTrue(written.exists())

    # Scenario: the Queue's answer for such a file. Failure means the menu would offer a choice the job refuses.
    def test_the_inspection_gives_a_reason_for_every_choice(self):
        # The worker's answer for a .ts file.
        path = self.renamed('.ts')
        # The 3D answer.
        stereo = worker.stereo_inspection(worker.probe(path), path)
        # Every choice and format has a reason.
        for choice, reasons in stereo['choiceErrors'].items():
            # Every format.
            for name, reason in reasons.items():
                # Name the case in a failure.
                with self.subTest(choice=choice, format=name):
                    # A reason is given.
                    self.assertIn('copied track for track', reason)


# Protects the job route the app uses: the value comes from the job's `stereoscopic` key, a missing key is Auto, and a refused choice reports a failure with nothing written. Failure means the app's setting never reaches the worker.
class JobTests(Clips):
    # Scenario: the key reaches the worker. Failure means the choice is ignored on the app's route.
    def test_the_job_key_is_used(self):
        # Run a job that marks a flat MKV as top and bottom.
        failure, output = self.run_job(self.mkv['flat'], 'mkv', stereoscopic='top_bottom')
        # It worked.
        self.assertIsNone(failure)
        # StereoMode 3.
        self.assertEqual(self.number(output), 3)
        # Run a job that turns a side-by-side marking off.
        failure, output = self.run_job(self.mkv['left_right'], 'mp4', stereoscopic='off')
        # It worked.
        self.assertIsNone(failure)
        # No layout box.
        self.assertEqual(self.layout(output), [()])

    # Scenario: regression (passes before and after). A job without the key keeps the marking. Failure means the default is not Auto.
    def test_a_missing_key_is_auto(self):
        # Run a job with no key.
        failure, output = self.run_job(self.mkv['left_right'], 'mkv')
        # It worked.
        self.assertIsNone(failure)
        # Still side by side.
        self.assertEqual(self.number(output), 1)

    # Scenario: refusals on the job route, including the WebM route that does not reach the remux. Failure means a refused choice writes something.
    def test_refusals_on_the_job_route(self):
        # Each case: source, format, choice and a phrase of the reason.
        for source, extension, choice, phrase in ((self.mkv['flat'], 'mp4', 'right_left', 'right eye first'),
                                                  (self.mkv['flat'], 'mkv', 'off', 'not marked as 3D'),
                                                  (self.mkv['left_right'], 'webm', 'top_bottom', 'WebM copy'),
                                                  (self.mkv['flat'], 'mkv', 'sideways', 'Stereoscopic choice must be')):
            # Name the case in a failure.
            with self.subTest(choice=choice, output=extension):
                # Run.
                failure, output = self.run_job(source, extension, stereoscopic=choice)
                # The reason.
                self.assertIsNotNone(failure)
                # The phrase.
                self.assertIn(phrase, failure)
                # Nothing was written.
                self.assertEqual([item.name for item in output.parent.iterdir()], [])


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# The same refusal on a file made by this Mac's own MV-HEVC encoder. Failure means a real two-view file takes a choice.
class GeneratedTwoViewTests(Clips):
    # Scenario: a generated two-view file; the Queue says it is two-view and every choice is refused. Skipped when this Mac cannot encode MV-HEVC.
    def test_a_generated_file_takes_no_choice(self):
        # The scratch folder.
        with tempfile.TemporaryDirectory() as name:
            # The folder.
            folder = Path(name)
            # The generator program; skips when the Mac cannot build or encode.
            generator = fixtures.build_generator(folder)
            # The file.
            path = fixtures.make_two_view(generator, folder / 'two.mp4', 24)
            # What the Queue is told.
            stereo = worker.queue_inspection(worker.probe(path), str(path))['stereo']
            # Two-view.
            self.assertEqual(stereo['kind'], 'two-view')
            # Every choice, every format: refused with the same reason.
            for choice, reasons in stereo['choiceErrors'].items():
                # Name the case in a failure.
                with self.subTest(choice=choice):
                    # Every format has the reason.
                    self.assertTrue(all('separate picture for each eye' in reason for reason in reasons.values()))
            # On the app's job route to MP4 (a whole copy) a choice is refused with that reason and nothing is written.
            failure, output = self.run_job(path, 'mp4', stereoscopic='off')
            # The reason.
            self.assertIsNotNone(failure)
            # The words.
            self.assertIn('separate picture for each eye', failure)
            # Nothing was written.
            self.assertEqual([item.name for item in output.parent.iterdir()], [])


# Run the tests when this file is run directly.
if __name__ == '__main__':
    # Hand over to the framework.
    unittest.main()
