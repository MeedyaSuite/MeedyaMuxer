# Check recordings that change picture shape (P32, D-049, D-087).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. Apple's reader is asked when swiftc is there. No real broadcast is used."""
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import library_metadata as library
import picture_shapes
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
SWIFTC = shutil.which('swiftc')
CHECKER = Path(__file__).resolve().parents[1] / 'tools' / 'shapecheck.swift'
HEVC = bool(FFMPEG) and 'libx265' in subprocess.run(['ffmpeg', '-hide_banner', '-encoders'], capture_output=True,
                                                     text=True).stdout


class PureTests(unittest.TestCase):
    def test_a_ratio_is_read_and_unknown_ones_are_none(self):
        self.assertEqual(picture_shapes.ratio('16:15'), Fraction(16, 15))
        for text in ('0:1', 'N/A', '', '3:0', None):
            self.assertIsNone(picture_shapes.ratio(text))

    def runs(self, spans):
        shapes = {'a': (720, 576, Fraction(16, 15)), 'b': (720, 576, Fraction(64, 45))}
        return [{'shape': shapes[name], 'start': Fraction(start), 'end': Fraction(end), 'time': str(start)}
                for name, start, end in spans]

    def test_the_longest_shape_is_the_default_and_a_tie_goes_to_the_first(self):
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8), ('a', 8, 10)]))
        self.assertEqual(len(shapes), 2)
        self.assertEqual(shapes[0]['seconds'], 5)
        self.assertEqual(picture_shapes.pick(shapes, None), 0)
        self.assertEqual(picture_shapes.pick(picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 6)])), 'longest'), 0)
        self.assertEqual(picture_shapes.pick(picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)])), 'longest'), 1)

    def test_first_and_a_numbered_choice(self):
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)]))
        self.assertEqual(picture_shapes.pick(shapes, 'first'), 0)
        self.assertEqual(picture_shapes.pick(shapes, 'choose:2'), 1)
        for bad in ('choose:3', 'choose:0', 'choose:x', 'middle'):
            with self.assertRaises(RuntimeError):
                picture_shapes.pick(shapes, bad)

    def test_the_notice_names_the_shapes_and_where_they_are_shown(self):
        shapes = picture_shapes.distinct(self.runs([('a', 0, 3), ('b', 3, 8)]))
        text = picture_shapes.notice(shapes, 1)
        self.assertIn('16:9', text)
        self.assertIn('4:3', text)
        self.assertIn('0.0 s to 3.0 s', text)
        self.assertIn('3.0 s to 8.0 s', text)


def video_table(path):
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
    position, track = picture_shapes._track_of(movie, 0)
    return picture_shapes.sample_table(picture_shapes._tables(track)[1])


def packet_count(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-count_packets', '-select_streams', 'v:0', '-show_entries',
                          'stream=nb_read_packets', '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout
    return int(out.split()[0].strip(','))


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ContinuousTests(unittest.TestCase):
    """One stream that goes 4:3, 16:9, 4:3 inside itself, with no splice."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_continuous(cls.folder / 'mpeg2video.ts')
        fixtures.make_continuous(cls.folder / 'h264.ts', codec='h264')
        if HEVC:
            fixtures.make_continuous(cls.folder / 'hevc.ts', codec='hevc')
        fixtures.make_recording(cls.folder / 'plain.ts')
        cls.tool = None
        if SWIFTC:
            cls.tool = cls.folder / 'shapecheck'
            built = subprocess.run([SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'), str(CHECKER), '-o',
                                    str(cls.tool)], capture_output=True, text=True)
            if built.returncode:
                cls.tool = None

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension, choice=None):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        lines = []
        worker.copy_plain(self.folder / name, out, lines.append, picture_shape=choice)
        return out, lines

    def codecs(self):
        return ['mpeg2video', 'h264'] + (['hevc'] if HEVC else [])

    def test_mp4_and_mov_get_one_description_for_each_shape_and_the_pictures_are_untouched(self):
        for codec in self.codecs():
            for extension in ('.mp4', '.mov'):
                with self.subTest(codec=codec, extension=extension):
                    out, lines = self.copy(f'{codec}.ts', extension)
                    offsets, sizes, described, entries = video_table(out)
                    self.assertEqual(len(entries), 2)
                    # 4:3 for 50 pictures, 16:9 for 50, then 4:3 again: the first description is used twice.
                    changes = [described[0]] + [b for a, b in zip(described, described[1:]) if a != b]
                    self.assertEqual(changes, [1, 2, 1])
                    self.assertTrue(any('2 sample descriptions' in line for line in lines))
                    self.assertEqual(len(sizes), packet_count(self.folder / f'{codec}.ts'))
                    pasp = [dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:])).get(b'pasp')
                            for _, payload in entries]
                    self.assertEqual([struct_pair(box) for box in pasp], [(16, 15), (64, 45)])

    def test_apple_follows_the_change(self):
        if self.tool is None:
            self.skipTest('swiftc is not installed')
        for codec in self.codecs():
            for extension in ('.mp4', '.mov'):
                with self.subTest(codec=codec, extension=extension):
                    out, _ = self.copy(f'{codec}.ts', extension)
                    text = subprocess.run([str(self.tool), str(out)], capture_output=True, text=True,
                                          timeout=120).stdout
                    descriptions, decoded = text.split('passthrough:')[1].split('decoded:')
                    self.assertIn('error=nil', decoded.splitlines()[0])
                    for part in (descriptions, decoded):
                        shapes = [(int(h), int(v)) for h, v in re.findall(
                            r'HorizontalSpacing = (\d+);\s+VerticalSpacing = (\d+)', part)]
                        self.assertEqual(shapes, [(16, 15), (64, 45), (16, 15)])

    def test_mkv_declares_the_longest_shape_by_default_and_names_the_other(self):
        for codec in self.codecs():
            with self.subTest(codec=codec):
                out, lines = self.copy(f'{codec}.ts', '.mkv')
                # The 4:3 parts show for 4 s and the 16:9 part for 2 s.
                self.assertEqual(display(out), (768, 576))
                notice = next(line for line in lines if 'can declare only one' in line)
                self.assertIn('16:9', notice)
                self.assertEqual(packet_count(out), packet_count(self.folder / f'{codec}.ts'))

    def test_mkv_choices(self):
        for choice, wanted in (('first', (768, 576)), ('choose:2', (1024, 576)), ('longest', (768, 576))):
            with self.subTest(choice=choice):
                out, _ = self.copy('h264.ts', '.mkv', choice)
                self.assertEqual(display(out), wanted)
        with self.assertRaises(RuntimeError):
            self.copy('h264.ts', '.mkv', 'choose:7')

    def test_a_recording_with_one_shape_is_copied_as_before(self):
        for extension in ('.mp4', '.mkv'):
            out, lines = self.copy('plain.ts', extension)
            self.assertFalse([line for line in lines if 'picture shape' in line])
            if extension == '.mp4':
                self.assertEqual(len(video_table(out)[3]), 1)


@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
class SettingTests(unittest.TestCase):
    """The app's picture shape setting: Longest-running when nothing valid is stored, and what the worker is told."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.program = Path(folder.name, 'picture-shape-check')
        root = Path(__file__).resolve().parents[1]
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(root / 'src/TrimPlayer.swift'), str(root / 'src/ResizableSheet.swift'), str(root / 'src/SettingsStore.swift'),
                        str(root / 'tests/picture_shape_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)

    def lines(self, mode):
        out = subprocess.run([str(self.program), mode], capture_output=True, text=True, timeout=60, check=True).stdout
        return [line.split('\t') for line in out.splitlines()]

    def test_no_stored_value_and_unknown_values_mean_longest(self):
        self.assertEqual(self.lines('setting'), [['none', 'longest'], ['longest', 'longest'], ['first', 'first'],
                                                 ['ask', 'ask'], ['newest', 'longest'], ['', 'longest']])

    def test_the_worker_is_told_a_shape_it_understands(self):
        self.assertEqual([row[2] for row in self.lines('worker')],
                         ['longest', 'first', 'longest', 'choose:2', 'longest', 'longest', 'longest'])

    def test_the_setting_is_offered_and_sent_by_the_app(self):
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('When a recording changes picture shape (MKV)', swift)
        self.assertIn('let pictureShape: String', swift)
        self.assertIn('let dataSidecar: Bool', swift)
        self.assertIn('Keep data a copy cannot hold in a file beside it', swift)
        self.assertIn("job.get('dataSidecar', True)", (Path(worker.__file__)).read_text())
        self.assertIn('job.get(\'pictureShape\')', (Path(worker.__file__)).read_text())


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class InspectionTests(unittest.TestCase):
    def test_the_inspection_lists_the_shapes_with_their_times(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'cont.ts')
            fixtures.make_continuous(path, codec='h264')
            fixtures.make_recording(Path(folder, 'one.ts'), seconds=2)
            listed = worker.queue_inspection(worker.probe(path), path)['pictureShapes']
            self.assertEqual([item['number'] for item in listed], [1, 2])
            self.assertIn('4:3', listed[0]['name'])
            self.assertIn('16:9', listed[1]['name'])
            # Said from the first picture, not from the file's own clock, which starts at 1.4 s (#181).
            self.assertIn('0.0 s to 2.0 s', listed[0]['times'])
            self.assertEqual(worker.queue_inspection(worker.probe(Path(folder, 'one.ts')),
                                                     Path(folder, 'one.ts'))['pictureShapes'], [])

    def test_a_large_file_is_not_scanned_when_it_is_added(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'cont.ts')
            fixtures.make_continuous(path, codec='h264')
            worker.SHAPE_SCAN_LIMIT, kept = 10, worker.SHAPE_SCAN_LIMIT
            try:
                self.assertEqual(worker.inspection_shapes(worker.probe(path), path), [])
            finally:
                worker.SHAPE_SCAN_LIMIT = kept


def struct_pair(box):
    import struct
    return struct.unpack('>II', box)


def display(path):
    info = json.loads(subprocess.run(['mkvmerge', '-J', str(path)], capture_output=True, text=True).stdout)
    width, _, height = info['tracks'][0]['properties']['display_dimensions'].partition('x')
    return int(width), int(height)


if __name__ == '__main__':
    unittest.main()
