# Check recordings that change picture shape (P32, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. Apple's reader is asked when swiftc is there. No real broadcast is used."""
# Fraction gives exact picture-shape ratios such as 16/15 with no rounding.
from fractions import Fraction
# json decodes the output of mkvmerge -J.
import json
# Path builds file paths.
from pathlib import Path
# re pulls the pixel-shape numbers out of Apple's reader output.
import re
# shutil.which finds the tools on PATH.
import shutil
# subprocess runs ffprobe, mkvmerge, swiftc and the built check programs.
import subprocess
# sys.path is extended below so src/ and tests/ modules can be imported.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# Make src/ importable (the worker modules).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make tests/ importable (the fixture makers).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# broadcast_fixtures makes broadcast-style test streams with FFmpeg.
import broadcast_fixtures as fixtures
# library_metadata provides the MP4 atom readers used to look inside the output.
import library_metadata as library
# picture_shapes is the module under test: it finds, picks and describes picture-shape changes.
import picture_shapes
# remux_helper is the worker whose copy_plain and queue_inspection are exercised.
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Swift compiler path, or None (Apple-reader tests are then skipped).
SWIFTC = shutil.which('swiftc')
# The Swift program that asks Apple's media reader what it sees in a file.
CHECKER = Path(__file__).resolve().parents[1] / 'tools' / 'shapecheck.swift'
# True when FFmpeg can encode HEVC (libx265); that codec's cases run only then. bool(FFMPEG) first avoids running ffmpeg if it is absent.
HEVC = bool(FFMPEG) and 'libx265' in subprocess.run(['ffmpeg', '-hide_banner', '-encoders'], capture_output=True,
                                                     text=True).stdout


# Protects the pure logic of picture_shapes (no media files): parsing a ratio, choosing the default shape, and the
# user-facing notice. A failure here means a wrong shape could be declared in an MKV, or the user is told the wrong thing.
class PureTests(unittest.TestCase):
    # Scenario: valid and invalid ratio text. A failure means unknown aspect ratios are not treated as unknown
    # (a "0:1" ratio from ffprobe means "not stated").
    def test_a_ratio_is_read_and_unknown_ones_are_none(self):
        # '16:15' is the PAL 4:3 pixel shape, an exact fraction.
        self.assertEqual(picture_shapes.ratio('16:15'), Fraction(16, 15))
        # Zero, text, empty, a zero denominator and None must all give None.
        for text in ('0:1', 'N/A', '', '3:0', None):
            # None means "the file does not say".
            self.assertIsNone(picture_shapes.ratio(text))

    # Helper: turns (shape name, start, end) triples into run records of the kind runs_of returns. 'a' is the 16:15
    # pixel shape (4:3 picture) and 'b' is 64:45 (16:9), both 720x576.
    def runs(self, spans):
        # The two shapes used by these tests.
        shapes = {'a': (720, 576, Fraction(16, 15)), 'b': (720, 576, Fraction(64, 45))}
        # One dict per span with exact start and end times and a text time label.
        return [{'shape': shapes[name], 'start': Fraction(start), 'end': Fraction(end), 'time': str(start)}
                for name, start, end in spans]

    # Scenario: shape a runs 0-3 s and 8-10 s (5 s total), b runs 3-8 s (5 s). A failure means ties or the "longest"
    # default are decided differently from D-049 (longest-running wins; a tie goes to the first).
    def test_the_longest_shape_is_the_default_and_a_tie_goes_to_the_first(self):
        # Group the runs into distinct shapes.
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8), ('a', 8, 10)]))
        # Two distinct shapes.
        self.assertEqual(len(shapes), 2)
        # The first shape (a) has 3 + 2 = 5 seconds in total.
        self.assertEqual(shapes[0]['seconds'], 5)
        # With no choice given, index 0 wins the 5-5 tie.
        self.assertEqual(picture_shapes.pick(shapes, None), 0)
        # 3 s against 3 s: 'longest' again picks the first.
        self.assertEqual(picture_shapes.pick(picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 6)])), 'longest'), 0)
        # 3 s against 5 s: the second shape is longest.
        self.assertEqual(picture_shapes.pick(picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)])), 'longest'), 1)

    # Scenario: explicit choices 'first' and 'choose:N', and invalid ones. A failure means an invalid setting could
    # silently pick a shape instead of stopping with an error.
    def test_first_and_a_numbered_choice(self):
        # Two shapes, the second longer.
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)]))
        # 'first' picks index 0 even though it is shorter.
        self.assertEqual(picture_shapes.pick(shapes, 'first'), 0)
        # 'choose:2' counts from 1, so it is index 1.
        self.assertEqual(picture_shapes.pick(shapes, 'choose:2'), 1)
        # Out of range, zero, not a number and an unknown word all raise.
        for bad in ('choose:3', 'choose:0', 'choose:x', 'middle'):
            # Each must raise RuntimeError with a plain message.
            with self.assertRaises(RuntimeError):
                picture_shapes.pick(shapes, bad)

    # Scenario: the notice for an MKV that keeps shape index 1. A failure means the user is not told which shapes exist
    # and where each is shown.
    def test_the_notice_names_the_shapes_and_where_they_are_shown(self):
        # Two shapes: 4:3 for 0-3 s and 16:9 for 3-8 s.
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)]))
        # The text for keeping the second shape.
        text = picture_shapes.notice(shapes, 1)
        # Both shapes are named by aspect ratio.
        self.assertIn('16:9', text)
        # The other shape is named too.
        self.assertIn('4:3', text)
        # The time ranges where each is shown, to one decimal place.
        self.assertIn('0.0 s to 3.0 s', text)
        # The second range.
        self.assertIn('3.0 s to 8.0 s', text)


# Reads the video track's sample table of an MP4 or MOV: returns (offsets, sizes, description number per sample, sample
# description entries). Used to prove each picture shape got its own description.
def video_table(path):
    # Open as binary; mp4_movie_index reads the moov atom (the movie index).
    with open(path, 'rb') as file:
        # The third item is the list of boxes inside moov.
        _, _, movie = library.mp4_movie_index(file)
    # Track 0 is the first trak box, the video.
    position, track = picture_shapes._track_of(movie, 0)
    # Index 1 of _tables is the stbl (sample table) child list; sample_table decodes it.
    return picture_shapes.sample_table(picture_shapes._tables(track)[1])


# Counts the video packets (pictures) in a file with ffprobe, so a copy can be proved to keep every picture.
def packet_count(path):
    # csv=p=0 prints just the number, perhaps with a trailing comma.
    out = subprocess.run(['ffprobe', '-v', 'error', '-count_packets', '-select_streams', 'v:0', '-show_entries',
                          'stream=nb_read_packets', '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout
    # First word, with any trailing comma removed, as an integer.
    return int(out.split()[0].strip(','))


# Protects D-049/D-087 for streams whose picture shape changes inside one stream: MP4 and MOV get one sample description
# per shape with all pictures untouched, MKV declares one shape and says so, and Apple's reader follows the changes.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ContinuousTests(unittest.TestCase):
    """One stream that goes 4:3, 16:9, 4:3 inside itself, with no splice."""

    # Makes the test streams once (one per codec plus a plain one) and builds Apple's reader program if swiftc exists.
    @classmethod
    def setUpClass(cls):
        # Folder object kept so tearDownClass can remove it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path form of the folder.
        cls.folder = Path(cls.holder.name)
        # MPEG-2 stream with shapes 4:3, 16:9, 4:3.
        fixtures.make_continuous(cls.folder / 'mpeg2video.ts')
        # Same with H.264.
        fixtures.make_continuous(cls.folder / 'h264.ts', codec='h264')
        # Same with HEVC, only where the encoder exists.
        if HEVC:
            # HEVC stream.
            fixtures.make_continuous(cls.folder / 'hevc.ts', codec='hevc')
        # A recording with one constant picture shape, for the "copied as before" test.
        fixtures.make_recording(cls.folder / 'plain.ts')
        # Assume no Apple-reader tool until it is built.
        cls.tool = None
        # Only try if swiftc is installed.
        if SWIFTC:
            # Where the built program goes.
            cls.tool = cls.folder / 'shapecheck'
            # Compile the checker with optimisation and a scratch module cache.
            built = subprocess.run([SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'), str(CHECKER), '-o',
                                    str(cls.tool)], capture_output=True, text=True)
            # If the compile failed, the Apple-reader test is skipped rather than failed.
            if built.returncode:
                # No usable tool.
                cls.tool = None

    # Removes the generated folder after the last test.
    @classmethod
    def tearDownClass(cls):
        # Deletes everything in the temporary folder.
        cls.holder.cleanup()

    # Copies a fixture into a new file of the given extension through the worker's plain copy, optionally with a shape
    # choice. Returns (output path, list of log lines).
    def copy(self, name, extension, choice=None):
        # A fresh sub-folder per copy so repeated copies never collide; the file keeps the input's name stem.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        # Collects the worker's progress and notice lines.
        lines = []
        # lines.append is the callback that receives each log line.
        worker.copy_plain(self.folder / name, out, lines.append, picture_shape=choice)
        # The new file and the log.
        return out, lines

    # The codecs available on this machine, in a fixed order.
    def codecs(self):
        # HEVC is added only when the encoder was found.
        return ['mpeg2video', 'h264'] + (['hevc'] if HEVC else [])

    # Scenario: copy each codec to MP4 and MOV. A failure means a shape change is lost, pictures are altered or lost,
    # or the pixel-shape boxes are wrong, so players would stretch part of the video.
    def test_mp4_and_mov_get_one_description_for_each_shape_and_the_pictures_are_untouched(self):
        # Every available codec.
        for codec in self.codecs():
            # Both Apple container types.
            for extension in ('.mp4', '.mov'):
                # subTest names the failing combination.
                with self.subTest(codec=codec, extension=extension):
                    # Copy the stream.
                    out, lines = self.copy(f'{codec}.ts', extension)
                    # Read its sample table.
                    offsets, sizes, described, entries = video_table(out)
                    # Two descriptions: one per distinct shape (4:3 and 16:9).
                    self.assertEqual(len(entries), 2)
                    # 4:3 for 50 pictures, 16:9 for 50, then 4:3 again: the first description is used twice.
                    changes = [described[0]] + [b for a, b in zip(described, described[1:]) if a != b]
                    # The description numbers used in order are 1, 2, 1.
                    self.assertEqual(changes, [1, 2, 1])
                    # The worker logged that it wrote two descriptions.
                    self.assertTrue(any('2 sample descriptions' in line for line in lines))
                    # Same number of samples as the source had packets: no picture lost or added.
                    self.assertEqual(len(sizes), packet_count(self.folder / f'{codec}.ts'))
                    # The pasp (pixel aspect ratio) box inside each description, found by skipping its fixed fields.
                    pasp = [dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:])).get(b'pasp')
                            for _, payload in entries]
                    # 16:15 for the 4:3 picture and 64:45 for the 16:9 one.
                    self.assertEqual([struct_pair(box) for box in pasp], [(16, 15), (64, 45)])

    # Scenario: ask Apple's own media reader what shapes it sees in each copy. A failure means real Apple players
    # would not follow the shape change. Skipped when the reader program could not be built.
    def test_apple_follows_the_change(self):
        # No tool means no way to ask Apple's reader.
        if self.tool is None:
            # Report as skipped, not failed.
            self.skipTest('swiftc is not installed')
        # Every available codec.
        for codec in self.codecs():
            # Both Apple container types.
            for extension in ('.mp4', '.mov'):
                # Name the failing combination.
                with self.subTest(codec=codec, extension=extension):
                    # Copy the stream.
                    out, _ = self.copy(f'{codec}.ts', extension)
                    # Run the Swift checker on the copy and take its text.
                    text = subprocess.run([str(self.tool), str(out)], capture_output=True, text=True,
                                          timeout=120).stdout
                    # The output has a 'passthrough:' part (the descriptions as stored) then a 'decoded:' part (as Apple decodes).
                    descriptions, decoded = text.split('passthrough:')[1].split('decoded:')
                    # The decoded part must report no error.
                    self.assertIn('error=nil', decoded.splitlines()[0])
                    # Check the pixel shapes in both parts.
                    for part in (descriptions, decoded):
                        # Pull the horizontal and vertical spacing pairs from the property-list style text.
                        shapes = [(int(h), int(v)) for h, v in re.findall(
                            r'HorizontalSpacing = (\d+);\s+VerticalSpacing = (\d+)', part)]
                        # 4:3, then 16:9, then 4:3 again.
                        self.assertEqual(shapes, [(16, 15), (64, 45), (16, 15)])

    # Scenario: copy to MKV with no choice. A failure means MKV declares the wrong shape (D-049: longest-running
    # wins) or the user is not told that another shape exists, or pictures are lost.
    def test_mkv_declares_the_longest_shape_by_default_and_names_the_other(self):
        # Every available codec.
        for codec in self.codecs():
            # Name the failing codec.
            with self.subTest(codec=codec):
                # Copy to MKV.
                out, lines = self.copy(f'{codec}.ts', '.mkv')
                # The 4:3 parts show for 4 s and the 16:9 part for 2 s.
                self.assertEqual(display(out), (768, 576))
                # The notice that MKV can declare only one shape.
                notice = next(line for line in lines if 'can declare only one' in line)
                # It names the shape that is not kept.
                self.assertIn('16:9', notice)
                # Every picture is still there.
                self.assertEqual(packet_count(out), packet_count(self.folder / f'{codec}.ts'))

    # Scenario: the explicit choices for MKV and a choice that does not exist. A failure means the setting is ignored
    # or an invalid choice does not stop the copy.
    def test_mkv_choices(self):
        # first = 4:3 (768x576), choose:2 = 16:9 (1024x576), longest = 4:3.
        for choice, wanted in (('first', (768, 576)), ('choose:2', (1024, 576)), ('longest', (768, 576))):
            # Name the failing choice.
            with self.subTest(choice=choice):
                # Copy the H.264 stream with this choice.
                out, _ = self.copy('h264.ts', '.mkv', choice)
                # The declared display size must match.
                self.assertEqual(display(out), wanted)
        # There are only two shapes, so choose:7 must fail.
        with self.assertRaises(RuntimeError):
            # Attempt the impossible choice.
            self.copy('h264.ts', '.mkv', 'choose:7')

    # Scenario: a recording that never changes shape. A failure means normal files get shape notices or extra
    # sample descriptions.
    def test_a_recording_with_one_shape_is_copied_as_before(self):
        # An Apple container and MKV.
        for extension in ('.mp4', '.mkv'):
            # Copy it.
            out, lines = self.copy('plain.ts', extension)
            # No log line should mention picture shape.
            self.assertFalse([line for line in lines if 'picture shape' in line])
            # For MP4 the entries list (index 3 of the table) must hold just one description.
            if extension == '.mp4':
                # One shape, one entry.
                self.assertEqual(len(video_table(out)[3]), 1)


# Protects the app's "picture shape" setting: Longest-running when nothing valid is stored, and the exact text the app
# sends to the worker. It compiles a small Swift program, so it is skipped without swiftc.
@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
class SettingTests(unittest.TestCase):
    """The app's picture shape setting: Longest-running when nothing valid is stored, and what the worker is told."""

    # Builds the Swift check once for the class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder for the build.
        folder = tempfile.TemporaryDirectory()
        # Remove it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Where the program is built.
        cls.program = Path(folder.name, 'picture-shape-check')
        # The repository root.
        root = Path(__file__).resolve().parents[1]
        # Compile the app's setting code with the check; check=True makes a failed build raise at once.
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(root / 'src/apple/TrimPlayer.swift'), str(root / 'src/apple/FFmpegSide.swift'), str(root / 'src/apple/ResizableSheet.swift'), str(root / 'src/apple/SettingsStore.swift'), str(root / 'src/apple/TrimText.swift'), str(root / 'src/apple/KeptPart.swift'), str(root / 'src/apple/ClipLengths.swift'), str(root / 'src/apple/JoinClipRows.swift'),
                        str(root / 'tests/picture_shape_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)

    # Runs the program in a mode and returns its output as a list of tab-separated rows (each row a list of text).
    def lines(self, mode):
        # check=True makes a failing program fail the test.
        out = subprocess.run([str(self.program), mode], capture_output=True, text=True, timeout=60, check=True).stdout
        # Split each line at tabs.
        return [line.split('\t') for line in out.splitlines()]

    # Scenario: stored values of none, valid and invalid. A failure means a missing or unknown stored value would not
    # fall back to "longest" (D-049's default).
    def test_no_stored_value_and_unknown_values_mean_longest(self):
        # Each row is [stored value, resulting setting]: never saved, the three valid choices, then an old name ('newest') and an empty text that must migrate to the default.
        self.assertEqual(self.lines('setting'), [['none', 'longest'], ['longest', 'longest'], ['first', 'first'],
                                                 ['ask', 'ask'], ['newest', 'longest'], ['', 'longest']])

    # Scenario: inputs longest, first, ask, choose:2 (valid for 2 shapes), choose:3 (too high), choose:0 and choose:x
    # (invalid). A failure means the worker could be sent a choice it rejects; "ask" and out-of-range or non-numeric
    # picks must fall back to "longest".
    def test_the_worker_is_told_a_shape_it_understands(self):
        # Third column of each row is the value sent to the worker (rows in the order listed in the check program).
        self.assertEqual([row[2] for row in self.lines('worker')],
                         ['longest', 'first', 'longest', 'choose:2', 'longest', 'longest', 'longest'])

    # Scenario: pin the app's setting text and the worker's job keys as source text. A failure means the Swift app and
    # the Python worker no longer agree on the setting's name, or the user-facing label changed.
    def test_the_setting_is_offered_and_sent_by_the_app(self):
        # The app's main Swift source as text.
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        # The label the user sees in Settings.
        self.assertIn('When a recording changes picture shape (MKV)', swift)
        # The job field that carries the choice to the worker.
        self.assertIn('let pictureShape: String', swift)
        # The job field for the data sidecar option.
        self.assertIn('let dataSidecar: Bool', swift)
        # The label for the sidecar option.
        self.assertIn('Keep data a copy cannot hold in a file beside it', swift)
        # The worker reads dataSidecar from the job and defaults it to True.
        self.assertIn("job.get('dataSidecar', True)", (Path(worker.__file__)).read_text())
        # The worker reads pictureShape from the job.
        self.assertIn('job.get(\'pictureShape\')', (Path(worker.__file__)).read_text())


# Protects the queue inspection: when a recording is added to the list the app is told its picture shapes and where each
# is shown (D-049), but a very large file is not read in full at that point (P33).
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class InspectionTests(unittest.TestCase):
    # Scenario: a stream with two shapes and a plain one-shape recording. A failure means the list shows no shapes, wrong
    # numbers or times, or reports shapes for a file that has none.
    def test_the_inspection_lists_the_shapes_with_their_times(self):
        # A throw-away folder that is removed when the with-block ends.
        with tempfile.TemporaryDirectory() as folder:
            # The stream whose shape changes.
            path = Path(folder, 'cont.ts')
            # Make it with H.264.
            fixtures.make_continuous(path, codec='h264')
            # And a two-second recording with one shape.
            fixtures.make_recording(Path(folder, 'one.ts'), seconds=2)
            # The inspection the app asks for when a file is added; take its picture-shape list.
            listed = worker.queue_inspection(worker.probe(path), path)['pictureShapes']
            # Two entries numbered 1 and 2.
            self.assertEqual([item['number'] for item in listed], [1, 2])
            # The first shape is 4:3.
            self.assertIn('4:3', listed[0]['name'])
            # The second is 16:9.
            self.assertIn('16:9', listed[1]['name'])
            # Said from the first picture, not from the file's own clock, which starts at 1.4 s (#181).
            self.assertIn('0.0 s to 2.0 s', listed[0]['times'])
            # The one-shape file has an empty list.
            self.assertEqual(worker.queue_inspection(worker.probe(Path(folder, 'one.ts')),
                                                     Path(folder, 'one.ts'))['pictureShapes'], [])

    # Scenario: the size limit is lowered to 10 bytes so the small stream counts as "large". A failure means a large
    # recording would be read in full while being added to the list.
    def test_a_large_file_is_not_scanned_when_it_is_added(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # The shape-changing stream.
            path = Path(folder, 'cont.ts')
            # Make it.
            fixtures.make_continuous(path, codec='h264')
            # Tuple assignment: set the limit to 10 bytes and remember the real value in `kept` in one step.
            worker.SHAPE_SCAN_LIMIT, kept = 10, worker.SHAPE_SCAN_LIMIT
            # try/finally puts the real limit back whatever happens.
            try:
                # Over the limit, so no scan and an empty list.
                self.assertEqual(worker.inspection_shapes(worker.probe(path), path), [])
            # Always restore the module constant so other tests are not affected.
            finally:
                # Put the real limit back.
                worker.SHAPE_SCAN_LIMIT = kept


# Unpacks a 8-byte pasp box payload into (horizontal spacing, vertical spacing).
def struct_pair(box):
    # Imported here, inside the function, as in the original test.
    import struct
    # '>II' is two big-endian unsigned 32-bit integers, the pasp box layout.
    return struct.unpack('>II', box)


# Reads the display size an MKV declares for its first track by running mkvmerge in JSON mode; returns (width, height).
def display(path):
    # mkvmerge -J prints the file's tracks and properties as JSON.
    info = json.loads(subprocess.run(['mkvmerge', '-J', str(path)], capture_output=True, text=True).stdout)
    # display_dimensions is text like '768x576'; partition splits at the 'x'.
    width, _, height = info['tracks'][0]['properties']['display_dimensions'].partition('x')
    # Convert both parts to integers.
    return int(width), int(height)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
