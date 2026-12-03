# Check that Apple software still reads a recording's named camera tags after a copy.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Files tagged by AVFoundation, as iPhone recordings are, copied by the worker and read back (#104).

Skipped without FFmpeg or swiftc. Nothing here uses real recordings or plays anything.
"""
from datetime import datetime
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import media_fixtures as media
import remux_helper as worker

library = worker.library
details = worker.recording_details
SOURCE = Path(__file__).resolve().parents[1] / 'src'
NAMED = {f'mdta/com.apple.quicktime.{name}': [value] for name, value in (
    ('make', 'Apple'), ('model', 'iPhone 99'), ('software', '17.0'),
    ('creationdate', '2024-05-06T07:08:09+0100'), ('location.ISO6709', '+51.5074-000.1278+010.000/'),
    ('title', 'Holiday'))}
RECORDED = str(int(datetime.fromisoformat('2024-05-06T07:08:09+01:00').timestamp()))


def movie(path):
    with Path(path).open('rb') as file:
        return library.mp4_movie_index(file)[2]


@unittest.skipUnless(media.FFMPEG and apple_check.SWIFTC, 'FFmpeg or swiftc is not installed')
class NamedCameraTagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.shared = Path(folder.name)
        clip = media.make_clip(cls.shared / 'plain.mp4', media.H264, seconds=2)
        # AVFoundation writes the named box into MOV, which is what iPhones record.
        cls.source = apple_check.tag(clip, cls.shared / 'camera.mov')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def check(self, source, output):
        held = apple_check.tags(output)
        self.assertEqual({key: held.get(key) for key in NAMED}, NAMED, output.name)
        self.assertEqual(held.get('creationDate'), [RECORDED], output.name)
        # The box is the source's own, in the movie, with no second keyed box in the user data.
        self.assertEqual(dict(movie(output))[b'meta'], dict(movie(source))[b'meta'], output.name)
        self.assertEqual(details._user_keyed(movie(output)), [])
        self.assertEqual(details.lost(source, output), [])

    def test_the_fixture_holds_the_box_where_apple_writes_it(self):
        self.assertIn(b'meta', dict(movie(self.source)))
        self.assertEqual(apple_check.tags(self.source).get('creationDate'), [RECORDED])

    def test_remux_and_audio_export_keep_the_tags_readable(self):
        for extension in ('.mov', '.mp4', '.m4a'):
            with self.subTest(extension=extension):
                output = self.folder / f'copy{extension}'
                (worker.export_audio if extension == '.m4a' else worker.remux)(self.source, output, lambda _: None)
                self.check(self.source, output)
                # The copy made from a copy keeps them too, from either container.
                for second in ('.mov', '.mp4'):
                    if extension != '.m4a':
                        again = self.folder / f'again-{extension[1:]}{second}'
                        worker.remux(output, again, lambda _: None)
                        self.check(self.source, again)

    def test_a_plain_copy_keeps_the_tags_readable(self):
        # A file of another type is copied as it is. Its box is read the same way.
        source = self.folder / 'camera.qta'
        shutil.copyfile(self.source, source)
        for extension in ('.mov', '.mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'plain{extension}'
                worker.copy_plain(source, output, lambda _: None)
                self.check(source, output)

    def test_a_whole_copy_by_macos_keeps_the_tags_readable(self):
        helper = self.folder / 'AppleAudioCopy'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-O', '-module-cache-path',
                        str(self.folder / 'cache'), str(SOURCE / 'AppleAudioCopy.swift'), '-o', str(helper)),
                       check=True, capture_output=True)
        previous = os.environ.get('MEEDYA_APPLE_COPY')
        os.environ['MEEDYA_APPLE_COPY'] = str(helper)
        self.addCleanup(lambda: os.environ.pop('MEEDYA_APPLE_COPY') if previous is None
                        else os.environ.update(MEEDYA_APPLE_COPY=previous))
        for extension in ('.mov', '.mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'whole{extension}'
                worker.copy_spatial_movie(self.source, output, lambda _: None)
                self.check(self.source, output)

    @unittest.skipUnless(all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))),
                         'MKVToolNix is not installed')
    def test_a_join_keeps_the_tags_readable(self):
        other = apple_check.tag(media.make_clip(self.folder / 'other.mov', media.H264, 1, seconds=2),
                                self.folder / 'second.mov')
        first = self.source
        for extension in ('.mov', '.mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'joined{extension}'
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                    try:
                        worker.run_join_job({'sources': [str(first), str(other)], 'destination': str(output)})
                    except SystemExit:
                        self.fail(printed.getvalue()[-3000:])
                self.check(first, output)

    def test_an_ordinary_list_stays_readable_beside_the_named_box(self):
        library_list = [(b'\xa9nam', library.data('Listed')), (b'\xa9ART', library.data('An artist'))]
        source = self.folder / 'both.mov'
        shutil.copyfile(self.source, source)
        with source.open('r+b') as file:
            offset, at_end, boxes = library.mp4_movie_index(file)
            self.assertTrue(at_end)
            meta = [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', library.encode_boxes(library_list))]
            boxes = [entry for entry in boxes if entry[0] != b'udta']
            boxes.append((b'udta', library.box(b'meta', bytes(4) + library.encode_boxes(meta))))
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(boxes)))
            file.truncate()
        for extension in ('.mov', '.mp4', '.m4a'):
            with self.subTest(extension=extension):
                output = self.folder / f'both-copy{extension}'
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                self.check(source, output)
                held = apple_check.tags(output)
                self.assertEqual((held.get('itsk/%A9nam'), held.get('itsk/%A9ART')), (['Listed'], ['An artist']))

    def test_ordinary_tags_alone_are_still_read_by_apple(self):
        source = self.folder / 'ordinary.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', self.shared / 'plain.mp4', '-c', 'copy',
                  '-metadata', 'title=Ordinary', '-metadata', 'artist=An artist', source)
        for extension in ('.mov', '.mp4', '.m4a'):
            with self.subTest(extension=extension):
                output = self.folder / f'ordinary-copy{extension}'
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                held = apple_check.tags(output)
                self.assertEqual((held.get('itsk/%A9nam'), held.get('itsk/%A9ART')), (['Ordinary'], ['An artist']))


def list_box(items):
    """An iTunes-style list of tags, as a metadata box."""
    return bytes(4) + library.encode_boxes([(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)),
                                            (b'ilst', library.encode_boxes(items))])


def with_lists(clip, output, movie=None, user=None):
    """A copy of a generated clip with lists of tags in the movie, in its user data, or in both."""
    shutil.copyfile(clip, output)
    with output.open('r+b') as file:
        offset, at_end, boxes = library.mp4_movie_index(file)
        assert at_end
        boxes = [entry for entry in boxes if entry[0] not in (b'udta', b'meta')]
        if user:
            boxes.append((b'udta', library.box(b'meta', list_box(user))))
        if movie:
            boxes.append((b'meta', list_box(movie)))
        file.seek(offset)
        file.write(library.box(b'moov', library.encode_boxes(boxes)))
        file.truncate()
    return output


@unittest.skipUnless(media.FFMPEG and apple_check.SWIFTC, 'FFmpeg or swiftc is not installed')
class MovieLevelListTests(unittest.TestCase):
    """An ordinary list of tags kept in the movie's own metadata box is never written twice (#119)."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.shared = Path(folder.name)
        cls.clip = media.make_clip(cls.shared / 'plain.mp4', media.H264, seconds=2)
        cls.other = media.make_clip(cls.shared / 'other.mp4', media.H264, 1, seconds=2)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def tags(self, path):
        found = worker.probe(path)['format'].get('tags', {})
        return {key: value for key, value in found.items() if key not in details.PACKAGING_TAGS}

    def join(self, source, output):
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job({'sources': [str(source), str(self.other)], 'destination': str(output)})
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])

    def outputs(self, source):
        for extension in ('.mov', '.mp4', '.m4a'):
            output = self.folder / f'{source.stem}-copy{extension}'
            (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
            yield output
        # A video file with a variant ending is copied by the plain copy.
        variant = self.folder / f'{source.stem}.qta'
        shutil.copyfile(source, variant)
        output = self.folder / f'{source.stem}-plain.mp4'
        worker.copy_plain(variant, output, lambda _: None)
        yield output
        for extension in ('.mov', '.mp4'):
            output = self.folder / f'{source.stem}-joined{extension}'
            self.join(source, output)
            yield output

    def test_no_output_states_a_tag_twice(self):
        title, artist = (b'\xa9nam', library.data('MovieLevel')), (b'\xa9ART', library.data('Artist'))
        cases = {'movie': ({'title': 'MovieLevel', 'artist': 'Artist'}, [title, artist], None),
                 'both': ({'title': 'Listed;MovieLevel', 'artist': 'Artist', 'album': 'Album'}, [title, artist],
                          [(b'\xa9nam', library.data('Listed')), (b'\xa9alb', library.data('Album'))])}
        for name, (expected, movie_list, user_list) in cases.items():
            source = with_lists(self.clip, self.folder / f'{name}.mp4', movie_list, user_list)
            # A source stating a name in both places states two values. Each copy states the same.
            self.assertEqual(self.tags(source), expected)
            read = apple_check.tags(source)
            for output in self.outputs(source):
                with self.subTest(name=name, output=output.name):
                    self.assertEqual(self.tags(output), expected)
                    held = apple_check.tags(output)
                    self.assertEqual({key: held.get(key) for key in read}, read)
                    self.assertEqual({key: value for key, value in held.items() if len(value) > 1}, {})
                    self.assertEqual(dict(movie(output))[b'meta'], dict(movie(source))[b'meta'])
                    self.assertEqual(details.lost(source, output), [])

    def test_a_tag_written_twice_is_caught_and_cannot_be_agreed_to(self):
        items = [(b'\xa9nam', library.data('MovieLevel'))]
        source = with_lists(self.clip, self.folder / 'source.mp4', items)
        output = with_lists(self.clip, self.folder / 'twice.mp4', items, items)
        expected = [details.REPEATED + 'title']
        self.assertEqual(details.lost(source, output), expected)
        with patch.object(details, 'restore'), \
                patch.dict(worker.detail_approval, {'accepted': set(expected), 'confirm': lambda _: True}), \
                self.assertRaisesRegex(RuntimeError, 'would hold a second copy of title'):
            worker.keep_recording_details(source, output, lambda _: None)


class NamedBoxPlaceTests(unittest.TestCase):
    def test_the_same_box_inside_the_user_data_is_reported_as_lost(self):
        box = library.box
        keys = box(b'keys', bytes(4) + struct.pack('>I', 1) + box(b'mdta', b'com.apple.quicktime.model'))
        entry = box(struct.pack('>I', 1), box(b'data', struct.pack('>II', 1, 0) + b'Phone'))
        meta = box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', entry)
        header = box(b'mvhd', bytes(100))
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(box(b'ftyp', b'qt  ' + bytes(4)) + box(b'moov', header + box(b'meta', meta)))
            output.write_bytes(box(b'ftyp', b'qt  ' + bytes(4))
                               + box(b'moov', header + box(b'udta', box(b'meta', bytes(4) + meta))))
            self.assertEqual(details.lost(source, output), ['device model'])
            # A box the source itself held inside the user data may move to where Apple reads it.
            self.assertEqual(details.lost(output, source), [])


if __name__ == '__main__':
    unittest.main()
