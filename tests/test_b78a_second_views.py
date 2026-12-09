# Tests for the second-view sampler and the "header says two views, one eye found" state (issues #478 and #479, build 78 package A).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that the app can tell, by reading a few short stretches, whether an MKV whose header lists two views really holds a
second view; that it never reads a file off a local disk or a clip shorter than the stretches; that the Queue and Properties then
say so in plain words and allow Off (which clears the false 3D label); and that the corrected two-view wording is used.
Data: made-up Annex B bytes for the counting logic; real generated clips for the rest (a genuine MV-HEVC clip from
tests/mv_hevc_fixture.swift, skipped when this Mac cannot encode MV-HEVC; and the same clip with its second-view pictures cut out,
muxed with mkvmerge --stereo-mode 0:13, which copies what the owner's Spider-Man 3D MKV looks like). No real film is read."""
# Why this test exists: an MKV with StereoMode 13 and a two-view header but only one eye's pictures was shown as spatial video and
# offered no way to clear the false label (#478). Each test names the file and the result that proves the behaviour.
# Standard library: io (swallow output), shutil (find tools), subprocess (run tools), sys (import path), tempfile (scratch folder),
# unittest (framework), pathlib (paths), unittest.mock (stand-ins).
import io
# shutil finds the tools.
import shutil
# subprocess runs FFmpeg and mkvmerge.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test; MagicMock stands in for a process.
from unittest.mock import MagicMock, patch

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
# The worker and the sampler come from the source folder (put on the path by the fixtures).
import remux_helper as worker  # noqa: E402
import properties_ours as ours  # noqa: E402
import video_preservation as preservation  # noqa: E402

# Paths of the tools, or None.
FFMPEG, FFPROBE, MKVMERGE = shutil.which('ffmpeg'), shutil.which('ffprobe'), shutil.which('mkvmerge')


# One Annex B NAL unit: the start code, the two header bytes for the given type and layer, and a payload byte.
def nal(kind, layer):
    # First byte: type in bits 1 to 6, top layer bit in bit 0; second byte: layer low five bits then temporal id plus one (1).
    return b'\x00\x00\x01' + bytes([(kind << 1) | (layer >> 5), ((layer & 31) << 3) | 1]) + b'\x55'


# Tests of the counting logic on made-up bytes.
class CountingTests(unittest.TestCase):
    # The stream used below: 3 first-layer pictures, 2 second-view pictures, and parameter sets and SEI that must not count.
    DATA = nal(32, 0) + nal(33, 1) + nal(1, 0) + nal(1, 1) + nal(20, 0) + nal(21, 1) + nal(39, 1) + nal(19, 0)

    # Scenario: whole stream in one piece. Failure means second views are not counted, or non-picture units are.
    def test_counts_pictures_by_layer(self):
        # Three first-layer pictures (types 1, 20, 19), two later-layer pictures (types 1 and 21); the rest are not pictures.
        self.assertEqual(preservation.count_layer_units([self.DATA]), (3, 2))

    # Scenario: the same stream cut at every possible place. Failure means a start code or header split across two reads is missed or counted twice.
    def test_chunk_edges_do_not_matter(self):
        # Every single split point, and one-byte pieces.
        for cut in range(len(self.DATA)):
            # Name the cut in a failure.
            with self.subTest(cut=cut):
                # Two pieces.
                self.assertEqual(preservation.count_layer_units([self.DATA[:cut], self.DATA[cut:]]), (3, 2))
        # One byte at a time.
        self.assertEqual(preservation.count_layer_units(bytes([b]) for b in self.DATA), (3, 2))

    # Scenario: a single-layer stream. Failure means a file with no second view is reported as having one.
    def test_single_layer_has_none(self):
        # Only layer 0.
        self.assertEqual(preservation.count_layer_units([nal(1, 0) + nal(19, 0)]), (2, 0))


# Tests of when the sampler declines to read, and how it reads, with a stand-in for FFmpeg.
class SamplerLogicTests(unittest.TestCase):
    # A stand-in process whose output is the given bytes.
    @staticmethod
    def fake_process(data):
        # A process object with a readable pipe.
        process = MagicMock()
        # The pipe returns the data once, then nothing.
        pieces = [data, b'']
        # read() hands out the pieces.
        process.stdout.read.side_effect = lambda size: pieces.pop(0) if pieces else b''
        # Done.
        return process

    # A real small file to point at.
    def setUp(self):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # A file path.
        self.path = Path(folder.name) / 'clip.mkv'
        # Some bytes.
        self.path.write_bytes(b'x' * 10)
        # Forget saved answers between tests.
        preservation._SAMPLE_ANSWERS.clear()

    # Scenario: a clip shorter than the stretches. Failure means a short clip is read (it could be read whole) or called "none".
    def test_a_short_clip_is_not_read(self):
        # Reading anything would be a fault.
        with patch.object(preservation.subprocess, 'Popen', side_effect=AssertionError('must not read')):
            # 30 seconds is less than four stretches of eight.
            state, words = preservation.sample_second_views(self.path, 30, '/x/ffmpeg')
        # Unknown, with the reason.
        self.assertEqual((state, 'shorter' in words), ('unknown', True))

    # Scenario: a file on a network disk is checked, with the longer limit and the note (D-298). Failure means it is skipped, or not said.
    def test_remote_files_are_read_and_say_so(self):
        # The limits the timer is given.
        limits = []
        # Real Timer, recorded.
        real_timer = preservation.threading.Timer
        # Stand-in that records the limit.
        def timer(seconds, function):
            # Keep it.
            limits.append(seconds)
            # The real one.
            return real_timer(seconds, function)
        # A network file system, fake FFmpeg with a second view in the output.
        with patch('output_names.filesystem_type', return_value='smbfs'), patch.object(
                preservation.threading, 'Timer', timer), patch.object(
                preservation.subprocess, 'Popen', lambda command, **options: self.fake_process(nal(1, 0) + nal(1, 1))):
            # The answer.
            state, words = preservation.sample_second_views(self.path, 5000, '/x/ffmpeg')
        # Found, and the note is there.
        self.assertEqual((state, preservation.REMOTE_NOTE in words), ('found', True))
        # The long limit was used.
        self.assertTrue(limits and max(limits) > 100)

    # Scenario: the Settings switch is off. Failure means the switch is ignored or a local file is affected.
    def test_switch_off_skips_only_remote_files(self):
        # Off.
        with patch.dict(preservation.os.environ, {preservation.REMOTE_CHECK_KEY: '0'}), patch.object(
                preservation.subprocess, 'Popen', side_effect=AssertionError('must not read')):
            # A remote file.
            with patch('output_names.filesystem_type', return_value='smbfs'):
                # The answer.
                state, words = preservation.sample_second_views(self.path, 5000, '/x/ffmpeg')
            # Unknown, with the reason.
            self.assertEqual((state, words), ('unknown', 'switched off in Settings'))
        # Off but local: still read.
        with patch.dict(preservation.os.environ, {preservation.REMOTE_CHECK_KEY: '0'}), patch(
                'output_names.filesystem_type', return_value='apfs'), patch.object(
                preservation.subprocess, 'Popen', lambda command, **options: self.fake_process(nal(1, 0) + nal(1, 1))):
            # The answer (the saved answers are cleared so the earlier one is not used).
            preservation._SAMPLE_ANSWERS.clear()
            # Read.
            state, words = preservation.sample_second_views(self.path, 5000, '/x/ffmpeg')
        # Found.
        self.assertEqual(state, 'found')

    # Scenario: the time limit on a remote file is used up. Failure means it says the wrong thing.
    def test_remote_time_limit(self):
        # No time at all, and a remote file system.
        with patch.object(preservation, 'REMOTE_SAMPLE_BUDGET', 0), patch('output_names.filesystem_type', return_value='smbfs'):
            # The answer.
            state, words = preservation.sample_second_views(self.path, 5000, '/x/ffmpeg')
        # Unknown, in the agreed words.
        self.assertEqual((state, words), ('unknown', 'the file took too long to read from the network or cloud drive'))

    # Scenario: four stretches are read, spread through the clip and inside it. Failure means the stretches bunch up or run past the end.
    def test_stretches_are_spread_and_found_is_reported(self):
        # The commands used.
        commands = []

        # A stand-in for Popen that records the command and returns a stream with one second-view picture.
        def popen(command, **options):
            # Keep the command.
            commands.append(command)
            # Output with first-layer and second-layer pictures.
            return self.fake_process(nal(1, 0) + nal(1, 1))

        # Local disk, fake FFmpeg.
        with patch('output_names.filesystem_type', return_value='apfs'), patch.object(preservation.subprocess, 'Popen', popen):
            # Read a 6000 second clip.
            state, words = preservation.sample_second_views(self.path, 6000, '/x/ffmpeg')
        # Found.
        self.assertEqual(state, 'found')
        # Four stretches.
        self.assertEqual(len(commands), 4)
        # Their start times.
        starts = [float(command[command.index('-ss') + 1]) for command in commands]
        # Rising, apart, and each stretch ends inside the clip.
        self.assertEqual(starts, sorted(starts))
        # Far apart (more than half an hour from each other here).
        self.assertTrue(all(b - a > 1000 for a, b in zip(starts, starts[1:])))
        # Inside the clip with the eight seconds to spare.
        self.assertTrue(starts[0] > 0 and starts[-1] + 8 < 6000)
        # Output only goes to a pipe and nothing is written anywhere.
        self.assertTrue(all(command[-1] == '-' for command in commands))

    # Scenario: only first-layer pictures in the parts read. Failure means "none found" is not said, or is said on too little reading.
    def test_none_found_needs_pictures_in_two_parts(self):
        # Local disk; every stretch has first-layer pictures only.
        with patch('output_names.filesystem_type', return_value='apfs'), patch.object(
                preservation.subprocess, 'Popen', lambda command, **options: self.fake_process(nal(1, 0) + nal(19, 0))):
            # The answer.
            state, words = preservation.sample_second_views(self.path, 6000, '/x/ffmpeg')
        # None found, in the parts read.
        self.assertEqual((state, 'no second-view pictures were found' in words), ('none', True))
        # Forget the answer and make every stretch empty (FFmpeg said nothing).
        preservation._SAMPLE_ANSWERS.clear()
        # Empty output.
        with patch('output_names.filesystem_type', return_value='apfs'), patch.object(
                preservation.subprocess, 'Popen', lambda command, **options: self.fake_process(b'')):
            # The answer.
            state, words = preservation.sample_second_views(self.path, 6000, '/x/ffmpeg')
        # Not reliable, so unknown rather than none.
        self.assertEqual(state, 'unknown')


# Describe the facts for a header that lists two views, from made-up probe data (no file).
class PropertiesTextTests(unittest.TestCase):
    # A stream whose header lists two views, with Apple's side data.
    STREAM = {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'view_ids_available': '0,1',
              'side_data_list': [{'side_data_type': 'Stereo 3D', 'type': 'unspecified', 'view': 'packed', 'primary_eye': 'left',
                                  'horizontal_disparity_adjustment': '0/10000', 'horizontal_field_of_view': '90000/1000'},
                                 {'side_data_type': 'Spherical Mapping', 'projection': 'rectilinear'}]}

    # Scenario: none found. Failure means Properties does not tell the person the file shows one eye.
    def test_none_found_text(self):
        # The facts.
        facts = ours.stereo_describe(self.STREAM, None, 13, ('none', 'no second-view pictures were found in 4 parts read'))
        # The headline in the agreed words.
        self.assertEqual(facts['video.spatial'], 'The header says two views, but no second-view pictures were found in the parts read; this file shows one eye')
        # The sampler's own words.
        self.assertEqual(facts['video.second_views'], 'No second-view pictures were found in 4 parts read')
        # The StereoMode 13 text says both eyes are in one block.
        self.assertEqual(facts['video.stereo'], 'Both eyes stored in one block, left eye first')

    # Scenario: not checked. Failure means the person is not told why there was no check.
    def test_not_checked_text(self):
        # The facts.
        facts = ours.stereo_describe(self.STREAM, None, 13, ('unknown', 'the file is on a cloud drive'))
        # The reason is shown and the headline is the ordinary one.
        self.assertEqual(facts['video.second_views'], 'Not checked: the file is on a cloud drive')
        # Not claimed to be one eye.
        self.assertNotIn('one eye', facts['video.spatial'])

    # Scenario: Apple's details and no meaningless "Unspecified" layout row. Failure means a row is missing or the empty one remains.
    def test_apple_details_and_no_unspecified_row(self):
        # The facts.
        facts = ours.stereo_describe(self.STREAM)
        # The details from the side data.
        self.assertEqual((facts['video.main_eye'], facts['video.field_of_view'], facts['video.disparity_adjustment']),
                         ('Left eye', '90 degrees', 'None (0)'))
        # The projection.
        self.assertEqual(facts['video.projection'], 'Rectilinear (an ordinary flat picture)')
        # The layout row would read "Unspecified"; it must be gone.
        self.assertNotIn('video.stereo', facts)

    # Scenario: Dolby Vision compatibility ID 0 and two descriptions with different crops (as in the Avatar file). Failure means those rows are missing.
    def test_compatibility_id_and_crops(self):
        # A Dolby Vision box: profile 20, level 8, compatibility ID 0.
        dolby = bytes.fromhex('030028450000') + b'\x00' * 18
        # Two clean apertures: 3840 by 2076 and 3840 by 1600 (width n/d, height n/d, offsets).
        def clap(height):
            # Eight signed 32-bit numbers.
            import struct
            return struct.pack('>8i', 3840, 1, height, 1, 0, 1, 0, 1)
        # Two entries as mp4_entry_signals would give them.
        entry = b'\x00' * 78 + b'\x00\x00\x00\x28clap' + clap(2076) + b'\x00\x00\x00\x20dvvC' + dolby[:24]
        # The second differs in the crop.
        other = b'\x00' * 78 + b'\x00\x00\x00\x28clap' + clap(1600) + b'\x00\x00\x00\x20dvvC' + dolby[:24]
        # Read the entries.
        entries = [ours.mp4_entry_signals(entry), ours.mp4_entry_signals(other)]
        # The facts.
        facts = ours.stereo_describe({'index': 0}, {'entries': entries})
        # Compatibility ID 0 with its meaning.
        self.assertTrue(facts['video.dolby_vision_compat'].startswith('ID 0 (none:'))
        # Both crops named.
        self.assertEqual(facts['video.picture_crops'], '2 picture descriptions with different crops: 3840 by 2076, 3840 by 1600')


# Tests on real generated clips.
@unittest.skipUnless(FFMPEG and FFPROBE and MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
class RealClipTests(unittest.TestCase):
    # Build the genuine two-view clip once, and from it the one-eye-only copy that carries the same header.
    @classmethod
    def setUpClass(cls):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Its path.
        cls.folder = Path(folder.name)
        # The generator program (skips the class when swiftc is missing).
        helper = fixtures.build_generator(cls.folder)
        # A genuine MV-HEVC file (skips the class when this Mac cannot encode it).
        movie = fixtures.make_two_view(helper, cls.folder / 'two.mov', 48, audio=False, meta=False)
        # The stream as Annex B data.
        annexb = cls.folder / 'two.hevc'
        # FFmpeg copies it out.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(movie), '-map', '0:v:0', '-c', 'copy', '-bsf:v', 'hevc_mp4toannexb',
                        '-f', 'hevc', str(annexb)], check=True)
        # The genuine two-view MKV.
        cls.genuine = cls.folder / 'genuine.mkv'
        # FFmpeg copies the movie's video into MKV.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(movie), '-map', '0:v:0', '-c', 'copy', str(cls.genuine)], check=True)
        # Cut the second-view pictures out, keeping the parameter sets (which carry the header's two-view list).
        data = annexb.read_bytes()
        # Start codes.
        marks = []
        # Find each.
        at = data.find(b'\x00\x00\x01')
        # Walk.
        while at >= 0:
            # Remember it.
            marks.append(at)
            # Next.
            at = data.find(b'\x00\x00\x01', at + 3)
        # The pieces to keep.
        kept = bytearray()
        # Each unit runs to the next start code.
        for start, end in zip(marks, marks[1:] + [len(data)]):
            # Type and layer from the header bytes.
            kind, layer = (data[start + 3] >> 1) & 63, ((data[start + 3] & 1) << 5) | (data[start + 4] >> 3)
            # Drop second-view pictures only.
            if not (kind < 32 and layer > 0):
                # Keep this unit.
                kept += data[start:end]
        # The stripped stream.
        stripped = cls.folder / 'one.hevc'
        # Write it.
        stripped.write_bytes(b'\x00' + bytes(kept))
        # One-eye MKV with the two-view header.
        plain = cls.folder / 'plain.mkv'
        # FFmpeg wraps it.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'hevc', '-framerate', '24', '-i', str(stripped), '-c', 'copy', str(plain)], check=True)
        # The file that looks like the owner's: StereoMode 13 over a two-view header and one eye's pictures.
        cls.one_eye = cls.folder / 'one-eye.mkv'
        # mkvmerge writes StereoMode 13 (both eyes in one block, left eye first).
        subprocess.run([MKVMERGE, '-q', '-o', str(cls.one_eye), '--stereo-mode', '0:13', str(plain)], check=True)

    # Make every sample fit the 2 second clips: two stretches of half a second.
    def sampled(self):
        # The real function.
        real = preservation.sample_second_views
        # A version with the small shape.
        return patch.object(preservation, 'sample_second_views', lambda path, duration, ffmpeg, index=None: real(path, duration, ffmpeg, index, 2, 0.5))

    # Scenario: the genuine two-view clip. Failure means a real second view is not found, or the sampler's FFmpeg route drops it.
    def test_genuine_two_view_clip_is_found(self):
        # Clear saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # Sample with the small shape.
        state, words = preservation.sample_second_views(self.genuine, 2.0, FFMPEG, None, 2, 0.5)
        # Second views found.
        self.assertEqual(state, 'found', words)

    # Scenario: the owner-like file, StereoMode 13 and a two-view header over one eye. Failure means it is not recognised, or the Queue and Properties do not say so.
    def test_header_only_file_is_recognised_and_allows_off(self):
        # Clear saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # The header does list two views (the test is about exactly that).
        movie = worker.probe(self.one_eye)
        # Header lists views 0 and 1.
        self.assertEqual(movie['streams'][0].get('view_ids_available'), '0,1')
        # Read it with the small shape.
        with self.sampled():
            # The state.
            state = worker.stereo_state(movie, str(self.one_eye))
            # The new state.
            self.assertEqual(state['kind'], 'header-only')
            # Off is allowed into MKV only.
            self.assertIsNone(worker.stereo_choice_reason(movie, str(self.one_eye), '.mkv', 'off'))
            # A layout is refused with the plain reason.
            self.assertIn('no second-view pictures were found', worker.stereo_choice_reason(movie, str(self.one_eye), '.mkv', 'left_right'))
            # Off into MP4 is refused.
            self.assertIn('Nothing was saved.', worker.stereo_choice_reason(movie, str(self.one_eye), '.mp4', 'off'))
            # Auto is never refused.
            self.assertIsNone(worker.stereo_choice_reason(movie, str(self.one_eye), '.mkv', 'auto'))
            # The Queue's answer says it too.
            inspection = worker.stereo_inspection(movie, str(self.one_eye))
            # Kind and the Off cell for MKV.
            self.assertEqual((inspection['kind'], inspection['choiceErrors']['off']['MKV']), ('header-only', ''))
            # FFmpeg's copy of the genuine clip keeps both eyes' pictures but not the second eye's settings (#480, D-297), so it
            # is the 'second-view-no-setup' state (it was 'two-view' before that was measured).
            genuine = worker.probe(self.genuine)
            # Its state.
            self.assertEqual(worker.stereo_state(genuine, str(self.genuine))['kind'], 'second-view-no-setup')

    # Scenario: Properties for the owner-like file. Failure means the sentence the owner asked for is not shown.
    def test_properties_says_one_eye(self):
        # Clear saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # The probe.
        movie = worker.probe(self.one_eye)
        # Small shape for the sampler.
        real = preservation.sample_second_views
        # Run the properties check with the small shape.
        with patch.object(preservation, 'sample_second_views', lambda path, duration, ffmpeg, index=None: real(path, duration, ffmpeg, index, 2, 0.5)):
            # The facts.
            found = ours.stereo_facts(str(self.one_eye), movie, worker)
        # The first video stream's facts.
        facts = found['streams']['0']
        # The sentence.
        self.assertIn('no second-view pictures were found in the parts read; this file shows one eye', facts['video.spatial'])

    # Scenario: a job with the choice Off saves an MKV with no 3D label. Failure means Off cannot be used on such a file.
    def test_off_clears_the_label_in_the_saved_mkv(self):
        # Clear saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # The output.
        destination = Path(tempfile.mkdtemp(dir=self.folder)) / 'out.mkv'
        # The job as the app builds it.
        job = {'source': str(self.one_eye), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': {},
               'titles': False, 'stereoscopic': 'off'}
        # Failure words, if any.
        said = []
        # Small sampling shape.
        real = preservation.sample_second_views
        # Run the job as the app does.
        with self.sampled_shape(real), patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            # The job may end by SystemExit after reporting a failure.
            try:
                # Run it.
                worker.run_native_job(job)
            # The failure is in `said`.
            except SystemExit:
                # Nothing to do.
                pass
        # No failure.
        self.assertEqual(said, [])
        # The file exists and has no StereoMode.
        self.assertIsNone(preservation.mkv_video_signals(destination)[0][0].get(0x53b8))
        # Without the choice the label is kept as it was (Auto = copy as is): the source still has it.
        self.assertEqual(preservation.mkv_video_signals(self.one_eye)[0][0].get(0x53b8), 13)

    # A patch that makes the sampler use the small shape.
    def sampled_shape(self, real):
        # The stand-in.
        return patch.object(preservation, 'sample_second_views', lambda path, duration, ffmpeg, index=None: real(path, duration, ffmpeg, index, 2, 0.5))

    # Scenario: a single-layer clip marked StereoMode 13 with no two-view header. Failure means it is wrongly called header-only (it is an ordinary frame-by-frame 3D file).
    def test_single_layer_marked_13_is_not_header_only(self):
        # A flat HEVC clip.
        flat = self.folder / 'flat.mkv'
        # Make it with libx265 if it exists.
        made = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=24:duration=1', '-c:v', 'libx265',
                               '-pix_fmt', 'yuv420p', str(flat)], capture_output=True)
        # Skip when this FFmpeg has no HEVC encoder.
        if made.returncode:
            # Say why.
            self.skipTest('this FFmpeg cannot encode HEVC')
        # Mark it.
        marked = self.folder / 'flat13.mkv'
        # mkvmerge writes StereoMode 13.
        subprocess.run([MKVMERGE, '-q', '-o', str(marked), '--stereo-mode', '0:13', str(flat)], check=True)
        # Its description.
        movie = worker.probe(marked)
        # The sampler is not used (the header lists one view), and the sampler itself says none.
        state, _ = preservation.sample_second_views(marked, 2.0, FFMPEG, None, 2, 0.5)
        # No second views in a single-layer clip.
        self.assertEqual(state, 'none')
        # It is an ordinary frame-packed file for the Queue.
        self.assertEqual(worker.stereo_state(movie, str(marked))['kind'], 'frame-packed')


# Tests of the corrected wording (#479 a, b, c).
class WordingTests(unittest.TestCase):
    # Scenario: MKV is not said to be unable to hold two views (D-296). Failure means the untrue reason is back.
    def test_mkv_reason_is_true(self):
        # A two-view file as the boxes would show it.
        with patch.object(worker.stereo_video, 'has_two_views', return_value=True):
            # The reason for MKV.
            mkv = worker.two_view_reason('/x/a.mov', '.mkv')
            # The reason for WebM.
            webm = worker.two_view_reason('/x/a.mov', '.webm')
        # MKV can hold two views; what is lost is named.
        self.assertIn('can hold two views', mkv)
        # The Apple details and the Dolby Vision record.
        self.assertIn('Dolby Vision profile 20', mkv)
        # Not the old claim.
        self.assertNotIn('cannot hold the second view', mkv)
        # WebM still cannot.
        self.assertIn('WebM cannot hold the second view', webm)

    # Scenario: a two-view MKV going to MP4 gets the two-view wording, not "laced in blocks". Failure means the wording is the packed-layout one.
    def test_two_view_mkv_to_mp4_wording(self):
        # An MKV description with StereoMode 13 and a two-view header.
        movie = {'format': {'format_name': 'matroska,webm'}, 'streams': [
            {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'view_ids_available': '0,1', 'tags': {'stereo_mode': 'block_lr'}, 'disposition': {}}]}
        # The reason.
        reason = worker.stereo_layout_reason(movie, '.mp4')
        # Two views, one for each eye, and nothing about laced blocks.
        self.assertIn('two views, one for each eye', reason)
        # Not the packed wording.
        self.assertNotIn('laced', reason)

    # Scenario: the join refusal suggests MP4 or MOV only for MP4 or MOV clips and says trim for a trim. Failure means wrong advice or wrong verb.
    def test_join_refusal_advice_and_verb(self):
        # A probed clip with a second view.
        def run(names, trimming):
            # Clips with the first one two-view.
            movies = [{'streams': [{'index': 0, 'codec_type': 'video', 'view_ids_available': '0,1'}], 'format': {}}] + [
                {'streams': [{'index': 0, 'codec_type': 'video'}], 'format': {}} for _ in names[1:]]
            # Stand-ins for the checks that do not matter here.
            with patch.object(worker, 'join_probe', side_effect=movies), patch.object(worker, 'picture_edits', return_value=None), \
                    patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
                    patch.object(worker, 'progress'):
                # Expect the refusal.
                with self.assertRaises(ValueError) as caught:
                    # Run the real function.
                    worker.read_join_inputs([Path(name) for name in names], trimming=trimming)
            # The message.
            return str(caught.exception)
        # An MKV clip in a join: no MP4 advice.
        message = run(['a.mkv', 'b.mkv'], False)
        # Joining and the original.
        self.assertIn('Joining cannot carry', message)
        # Advice for an MKV.
        self.assertIn('keep the original file', message)
        # Not the MP4 advice.
        self.assertNotIn('remux it to MP4 or MOV', message)
        # An MOV clip: the MP4 or MOV advice.
        self.assertIn('remux it to MP4 or MOV', run(['a.mov', 'b.mov'], False))
        # A trim says trim.
        trim = run(['a.mov'], True)
        # The verb.
        self.assertIn('Trimming cannot carry', trim)
        # Not the join verb.
        self.assertNotIn('joined', trim)


# Run the tests when this file is run directly.
if __name__ == '__main__':
    # Hand over to the framework.
    unittest.main()
