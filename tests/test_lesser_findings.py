# Check the lesser findings of run plan P19 (#72 items 2, 4, 5, 6; #74 items 1 and 2), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Dolby Vision in the pairing signature, a blank-named iTunes-style entry, names for camera details, one function for
the HEVC completeness mark, joins that refuse different placement offsets, and wrapper keys left out when source keys
are put back. Real FFmpeg is used for the blank-name file; the rest is built from described clips and small files."""
from fractions import Fraction
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_metadata as library
import media_fixtures as media
import recording_details as details
import remux_helper as worker
import test_recording_details as fixtures
import video_preservation

box = library.box


def video(dolby=None, matrix=None):
    side = []
    if dolby:
        side.append({'side_data_type': worker.DOVI_SIDE_DATA, 'dv_profile': dolby[0], 'dv_level': dolby[1],
                     'dv_bl_signal_compatibility_id': dolby[2]})
    if matrix:
        rows = [matrix[0:3], matrix[3:6], matrix[6:9]]
        text = ''.join(f'\n0000000{n}: ' + ' '.join(str(round(v * 65536)) for v in row) for n, row in enumerate(rows))
        side.append({'side_data_type': 'Display Matrix', 'displaymatrix': text})
    return {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'side_data_list': side, 'avg_frame_rate': '25/1',
            'disposition': {}}


class SignatureTests(unittest.TestCase):
    def test_dolby_vision_is_part_of_what_must_match(self):
        plain, dolby = worker.join_track_signature(video()), worker.join_track_signature(video((8, 6, 1)))
        self.assertNotEqual(plain, dolby)
        self.assertEqual(dolby, worker.join_track_signature(video((8, 6, 1))))
        self.assertNotEqual(dolby, worker.join_track_signature(video((8, 6, 4))))


class PlacementTests(unittest.TestCase):
    def read(self, *matrices):
        movies = [{'streams': [video(matrix=matrix)], 'format': {}} for matrix in matrices]
        sources = [Path(f'clip{n}.mp4') for n in range(len(movies))]
        worker.refuse_mixed_placement(sources, movies)

    upright = (1, 0, 0, 0, 1, 0, 0, 0, 1)

    def test_clips_placed_alike_are_accepted(self):
        self.read(self.upright, self.upright)
        self.read(self.upright, None)
        self.read((1, 0, 0, 0, 1, 0, 30, 20, 1), (1, 0, 0, 0, 1, 0, 30, 20, 1))

    def test_clips_turned_alike_but_placed_differently_are_refused(self):
        with self.assertRaisesRegex(ValueError, r'Clip 1 \(clip0.mp4\).*clip 2 \(clip1.mp4\).*nothing was joined'):
            self.read((1, 0, 0, 0, 1, 0, 30, 20, 1), (1, 0, 0, 0, 1, 0, 0, 0, 1))
        with self.assertRaises(ValueError):
            self.read(self.upright, (1, 0, 0, 0, 1, 0, 30, 0, 1))

    def test_the_placement_is_read_from_the_seventh_and_eighth_numbers(self):
        self.assertEqual(worker.video_placement(video(matrix=(1, 0, 0, 0, 1, 0, 30, 20, 1))), (30.0, 20.0))
        self.assertEqual(worker.video_placement({'codec_type': 'video'}), (0, 0))


class CompletenessTests(unittest.TestCase):
    def data(self, mark, parameter=b'abc'):
        return bytes([1]) + bytes(21) + bytes([1]) + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big') + parameter

    def test_one_function_clears_the_mark_for_joining_and_for_copying(self):
        self.assertIs(worker.hevc_setup_without_completeness, video_preservation.hevc_configuration_without_completeness)
        marked, plain = self.data(0x80), self.data(0)
        self.assertEqual(video_preservation.normalized_hevc_configuration(marked), plain)
        self.assertEqual(worker.hevc_setup_without_completeness(marked), plain)
        self.assertIsNone(worker.hevc_setup_without_completeness(plain[:-1]))
        # Data that cannot be read is handed back unchanged by the copying form.
        self.assertEqual(video_preservation.normalized_hevc_configuration(plain[:-1]), plain[:-1])


class DetailNameTests(unittest.TestCase):
    def test_known_codes_show_names_and_unknown_ones_keep_their_code(self):
        self.assertEqual(details.detail_name('©mak'), 'device maker')
        self.assertEqual(details.detail_name('cprt'), 'copyright')
        self.assertEqual(details.detail_name('FIRM'), 'FIRM')

    def test_a_join_notice_names_the_details_not_their_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            text = lambda value: struct.pack('>HH', len(value), 0x15c7) + value
            first.write_bytes(fixtures.movie(1000, 0, box(b'udta', box('©mak'.encode('latin1'), text(b'One')))))
            second.write_bytes(fixtures.movie(1000, 0, box(b'udta', box('©mak'.encode('latin1'), text(b'Two')))))
            notices, names = worker.join_detail_losses({'destination': str(Path(folder, 'out.mov'))}, [first, second])
        self.assertTrue(any('device maker' in notice and '©mak' not in notice for notice in notices), notices)
        self.assertEqual(names, {'device maker'})

    def test_a_trimmed_first_clip_is_told_what_its_kept_date_and_place_mean(self):
        located = box(b'udta', box('©xyz'.encode('latin1'), struct.pack('>HH', 8, 0x15c7) + b'+51.5-0.1'))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, 'a.mov')
            source.write_bytes(fixtures.movie(1000, 0, located))
            self.assertIsNone(worker.trimmed_detail_note(source, None))
            self.assertIn('not the chosen start', worker.trimmed_detail_note(source, Fraction(2)))
            plain = Path(folder, 'b.mov')
            plain.write_bytes(fixtures.movie(0, 0))
            self.assertIsNone(worker.trimmed_detail_note(plain, Fraction(2)))


class BrandKeyTests(unittest.TestCase):
    def test_wrapping_keys_are_not_put_back_but_camera_keys_are(self):
        def keyed_pairs(pairs):
            keys = box(b'keys', bytes(4) + struct.pack('>I', len(pairs)) + b''.join(box(b'mdta', k) for k, _ in pairs))
            items = b''.join(box(struct.pack('>I', n), box(b'data', struct.pack('>II', 1, 0) + v))
                             for n, (_, v) in enumerate(pairs, 1))
            return box(b'meta', box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', items))

        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(fixtures.movie(1000, 0, keyed_pairs([
                (b'major_brand', b'isom'), (b'minor_version', b'512'), (b'compatible_brands', b'isomiso2'),
                (b'com.apple.quicktime.model', b'Phone')])))
            output.write_bytes(fixtures.movie(1000, 0))
            details.restore(source, output)
            data = output.read_bytes()
        self.assertIn(b'com.apple.quicktime.model', data)
        for name in (b'major_brand', b'minor_version', b'compatible_brands'):
            self.assertNotIn(name, data)


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class BlankNameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        plain = cls.folder / 'plain.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', plain)
        data, position, parts = plain.read_bytes(), 0, []
        while position < len(data):
            size, kind = struct.unpack('>I4s', data[position:position + 8])
            parts.append((kind, data[position + 8:position + size]))
            position += size
        cls.sources = {}
        item = lambda value: box(b'data', struct.pack('>II', 1, 0) + value)
        mean = box(b'mean', bytes(4) + b'com.apple.iTunes')
        entries = {'blank': box(b'----', mean + box(b'name', bytes(4)) + item(b'hello')),
                   'nameless': box(b'----', item(b'hello')),
                   'zeros': box(bytes(4), item(b'hello'))}
        for label, entry in entries.items():
            meta = box(b'meta', bytes(4) + box(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)) + box(b'ilst', entry))
            path = cls.folder / f'{label}.mov'
            path.write_bytes(b''.join(box(kind, value + box(b'udta', meta) if kind == b'moov' else value)
                                      for kind, value in parts))
            cls.sources[label] = path

    def test_an_entry_with_no_name_remuxes_to_mp4_and_mov_with_nothing_lost(self):
        for label, source in self.sources.items():
            for extension in ('mp4', 'mov'):
                with self.subTest(label=label, extension=extension):
                    output = self.folder / f'{label}-out.{extension}'
                    worker.remux(source, output, lambda _: None)
                    self.assertEqual(details.lost(source, output), [])

    def test_an_mkv_copy_says_plainly_what_it_would_not_keep_and_does_not_crash(self):
        # An entry with a blank name that MKV can hold is simply kept; the others are named plainly (measured).
        for label, source in self.sources.items():
            with self.subTest(label=label):
                try:
                    worker.remux(source, self.folder / f'{label}-out.mkv', lambda _: None)
                except RuntimeError as error:
                    self.assertRegex(str(error), r'would not keep: (the custom tag “\(no name\)”|\\x00)')


class SecondViewTests(unittest.TestCase):
    """Spatial video with two views cannot be joined yet (P21): the join says so before writing anything."""

    def read(self, **fields):
        track = dict(video(), **fields)
        sources = [Path('a.mov'), Path('b.mov')]
        movies = [{'streams': [dict(track)], 'format': {}}, {'streams': [video()], 'format': {}}]
        with patch.object(worker, 'join_probe', side_effect=movies), patch.object(worker, 'picture_edits', return_value=None), \
                patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
                patch.object(worker, 'progress'):
            return worker.read_join_inputs(sources)

    def test_clips_with_two_views_are_refused_with_the_reason(self):
        for fields in ({'view_ids_available': '0,1'}, {'codec_tag_string': 'mvc1'}, {'profile': 'Multiview Main'},
                       {'disposition': {'multilayer': 1}}):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, r'Clip 1 \(a.mov\).*two views.*nothing was joined'):
                self.read(**fields)

    def test_dolby_vision_sample_names_are_not_a_second_view(self):
        self.read(codec_tag_string='dvh1')
        self.read(codec_tag_string='hvc1')


if __name__ == '__main__':
    unittest.main()
