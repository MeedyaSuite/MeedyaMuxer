# Exercise keeping a recording's device, place and date details.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for recording details. No media tools needed."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library_metadata as library
import recording_details as details

box = library.box


def movie(created, chunk, extra=b'', track_extra=b'', index_first=False):
    """A minimal file with one video track whose single chunk holds b'DATA'."""
    times = struct.pack('>II', created, created)
    header = box(b'mvhd', bytes(4) + times + bytes(88))

    def trak(offset):
        table = box(b'stbl', box(b'stco', bytes(4) + struct.pack('>II', 1, offset)))
        media = box(b'mdhd', bytes(4) + times + bytes(12)) + box(b'hdlr', bytes(8) + b'vide' + bytes(13))
        return box(b'trak', box(b'tkhd', bytes(4) + times + bytes(72)) + box(b'mdia', media + box(b'minf', table))
                   + track_extra)

    start = box(b'ftyp', b'qt  ' + bytes(4))
    if index_first:
        length = len(box(b'moov', header + trak(0) + extra))
        index = box(b'moov', header + trak(len(start) + length + 8) + extra)
        return start + index + box(b'mdat', b'DATA')
    data = box(b'mdat', b'DATA')
    return start + data + box(b'moov', header + trak(len(start) + 8) + extra)


def keyed(name, value):
    keys = box(b'keys', bytes(4) + struct.pack('>I', 1) + box(b'mdta', name))
    entry = box(struct.pack('>I', 1), box(b'data', struct.pack('>II', 1, 0) + value))
    return box(b'meta', box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', entry))


class DetailTests(unittest.TestCase):
    def check(self, index_first):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone'),
                                     keyed(b'com.apple.quicktime.camera.lens_model', b'Lens')))
            output.write_bytes(movie(5000, 0, index_first=index_first))
            self.assertEqual(details.lost(source, output),
                             ['camera lens', 'device model', 'file creation date'])
            details.restore(source, output)
            self.assertEqual(details.lost(source, output), [])
            data = output.read_bytes()
            with output.open('rb') as file:
                _, _, index = library.mp4_movie_index(file)
            track = dict(library.atoms(dict(index)[b'trak']))
            table = dict(library.atoms(dict(library.atoms(dict(library.atoms(track[b'mdia']))[b'minf']))[b'stbl']))
            offset = struct.unpack_from('>I', table[b'stco'], 8)[0]
            self.assertEqual(data[offset:offset + 4], b'DATA')

    def test_restores_details_with_the_index_after_the_media(self):
        self.check(False)

    def test_restores_details_with_the_index_before_the_media(self):
        self.check(True)

    def test_tracks_are_matched_by_content_not_order(self):
        def track(language, count):
            table = box(b'stsd', bytes(12) + b'mp4a') + box(b'stsz', bytes(8) + struct.pack('>I', count))
            media = box(b'mdhd', bytes(20) + struct.pack('>H', language) + bytes(2)) + box(b'hdlr', bytes(8) + b'soun')
            return (b'soun', {b'mdia': media + box(b'minf', box(b'stbl', table))})

        english, french = track(0, 100), track(1, 100)
        packed = lambda text: sum((ord(c) - 0x60) << shift for c, shift in zip(text, (10, 5, 0)))
        copies = [track(packed('fra'), 100), track(packed('eng'), 100)]
        self.assertEqual(details.match_tracks([english, french], copies), [1, 0])
        self.assertEqual(details.match_tracks([english, french], [track(packed('deu'), 100)]), [None])

    def test_camera_makers_own_entries_are_kept(self):
        vendor = box(b'udta', box(b'FIRM', b'1.0') + box(b'LENS', b'42') + box(b'free', b'pad'))
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(movie(1000, 0, vendor))
            output.write_bytes(movie(1000, 0))
            self.assertEqual(details.lost(source, output), ['FIRM', 'LENS'])
            details.restore(source, output)
            self.assertEqual(details.lost(source, output), [])

    def test_keys_rewritten_in_capitals_are_replaced_by_the_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone')))
            output.write_bytes(movie(1000, 0, keyed(b'COM.APPLE.QUICKTIME.MODEL', b'Phone')))
            self.assertEqual(details.lost(source, output), ['device model'])
            details.restore(source, output)
            self.assertEqual(details.lost(source, output), [])
            data = output.read_bytes()
            self.assertEqual(data.count(b'keys'), 1)
            self.assertNotIn(b'COM.APPLE', data)

    def test_user_data_read_as_tags_does_not_stop_the_original_keys_returning(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone')))
            output.write_bytes(movie(1000, 0, keyed(b'FIRMWARE', b'1.0')))
            with patch.object(details, 'text_tags', return_value={'firmware': {'1.0'}}):
                details.restore(source, output)
            self.assertIn(b'com.apple.quicktime.model', output.read_bytes())
            self.assertNotIn(b'FIRMWARE', output.read_bytes())

    def test_channel_names_are_written_to_the_new_file(self):
        with patch.object(details, 'program_tags', return_value={'service_name': 'One'}):
            command = details.with_program_tags(['ffmpeg', '-f', 'mp4', 'out.mp4'], 'in.ts', '.mp4')
            self.assertEqual(command, ['ffmpeg', '-f', 'mp4', '-metadata', 'service_name=One',
                                       '-movflags', '+use_metadata_tags', 'out.mp4'])
            self.assertNotIn('-movflags', details.with_program_tags(['ffmpeg', 'out.mkv'], 'in.ts', '.mkv'))
        with patch.object(details, 'program_tags', return_value={}):
            self.assertEqual(details.with_program_tags(['ffmpeg', 'out.mp4'], 'in.mkv', '.mp4'), ['ffmpeg', 'out.mp4'])

    def test_a_file_without_a_creation_date_has_none_to_lose(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, 'a.mov')
            source.write_bytes(movie(0, 0))
            self.assertEqual(details.all_names(source), [])

    def test_timed_data_is_named(self):
        self.assertEqual(details._timed_name('com.apple.quicktime.cinematic-audio'), 'Audio Mix data')
        self.assertEqual(details._timed_name('com.apple.quicktime.new-thing'),
                         'timed data (com.apple.quicktime.new-thing)')


if __name__ == '__main__':
    unittest.main()
