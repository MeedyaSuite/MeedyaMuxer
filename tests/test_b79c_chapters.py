# Tests for build 79 package C: sub-chapter snapping edge cases (#474), the picture-list cache (#476 a) and three small fixes.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Parent off a picture, step shorter than a picture, a failing ffprobe, the picture limit and cache, the catalog restore, the
flush fallback and the unused import."""
import errno
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

# Make src importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import audio_export  # noqa: E402
import catalog_lookup  # noqa: E402
import chapter_files  # noqa: E402
import chapters  # noqa: E402
import web_optimised  # noqa: E402

# Pictures every 40 ms (25 fps) for ten seconds, in nanoseconds.
GRID = [i * 40_000_000 for i in range(250)]


def parent(start, end):
    return chapters.new_chapter(start, [{'name': 'P', 'language': 'und'}], 1, end)


class Snapping(unittest.TestCase):
    def test_parent_off_picture_keeps_first_start_inside(self):
        p = parent(1_010_000_000, 3_010_000_000)
        chapters.generate_sub_chapters(p, parts=4, frame_times_ns=GRID)
        starts = [c['start'] for c in p['children']]
        self.assertGreaterEqual(starts[0], p['start'])
        self.assertEqual(starts, sorted(set(starts)))
        self.assertLessEqual(p['children'][-1]['end'], p['end'])

    def test_step_shorter_than_a_picture_is_refused(self):
        p = parent(1_000_000_000, 3_000_000_000)
        with self.assertRaises(ValueError) as caught:
            chapters.generate_sub_chapters(p, step=10_000_000, frame_times_ns=GRID)
        self.assertIn('shorter than one picture', str(caught.exception))
        self.assertEqual(p['children'], [])


class Job(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.file = Path(self.folder.name) / 'film.mkv'
        self.file.write_bytes(b'x')
        chapter_files._PICTURE_CACHE.clear()

    def run_generate(self):
        document = {'editions': [{'chapters': [parent(1_000_000_000, 3_000_000_000)]}]}
        with mock.patch.object(chapter_files, '_tools', return_value={'ffprobe': 'x', 'ffmpeg': 'y'}):
            return chapter_files.modify_job({'action': 'generate', 'document': document, 'edition': 0, 'path': [0],
                                             'parts': 4, 'source': str(self.file)})

    def test_failing_ffprobe_falls_back_to_rounded_times(self):
        with mock.patch.object(chapter_files, 'probe_summary', side_effect=ValueError('boom')):
            answer = self.run_generate()
        self.assertIn('rounded', answer['notice'])
        self.assertEqual(len(answer['document']['editions'][0]['chapters'][0]['children']), 4)

    def test_too_many_pictures_falls_back_with_notice(self):
        info = {'hasVideo': True, 'videoIndex': 0}
        with mock.patch.object(chapter_files, 'probe_summary', return_value=info), \
                mock.patch.object(chapter_files, 'frame_times', side_effect=chapter_files.TooManyPictures('many')) as listed:
            answer = self.run_generate()
        self.assertIn('too many pictures', answer['notice'])
        # The limit is passed on.
        self.assertEqual(listed.call_args[0][3], chapter_files.SNAP_MAX_PICTURES)

    def test_picture_list_is_read_once_per_unchanged_file(self):
        info = {'hasVideo': True, 'videoIndex': 0}
        times = [Fraction(i, 25) for i in range(250)]
        with mock.patch.object(chapter_files, 'probe_summary', return_value=info), \
                mock.patch.object(chapter_files, 'frame_times', return_value=times) as listed:
            self.run_generate()
            self.run_generate()
            self.assertEqual(listed.call_count, 1)
            # A changed file (new modification time) is read again.
            os.utime(self.file, ns=(1, 2_000_000_000))
            self.run_generate()
            self.assertEqual(listed.call_count, 2)


class Small(unittest.TestCase):
    def test_catalog_apply_restores_record(self):
        class Provider:
            name = 'P'

            def apply(self, record, candidate):
                record['title'] = 'half'
                raise ValueError('late')
        record = {'title': 'old'}
        notes = []
        self.assertFalse(catalog_lookup._apply(Provider(), record, {}, notes.append))
        self.assertEqual(record, {'title': 'old'})
        self.assertIn('nothing from it was used', notes[0])

    def test_flush_falls_back_only_on_not_supported(self):
        with tempfile.NamedTemporaryFile() as f:
            with mock.patch('fcntl.fcntl', side_effect=OSError(errno.ENOTSUP, 'x')), \
                    mock.patch('os.fsync') as sync:
                web_optimised.flush_to_disk(f.name)
                sync.assert_called_once()
            with mock.patch('fcntl.fcntl', side_effect=OSError(errno.EIO, 'x')), mock.patch('os.fsync') as sync:
                with self.assertRaises(OSError):
                    web_optimised.flush_to_disk(f.name)
                sync.assert_not_called()

    def test_picture_depth_still_works_without_struct_import(self):
        self.assertEqual(audio_export.picture_depth(b'nope'), 24)
        self.assertNotIn('import struct\n    # PNG', Path(audio_export.__file__).read_text())


if __name__ == '__main__':
    unittest.main()
