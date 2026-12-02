# Fixes for the review of P28 to P31 (#178), each with a test that reproduces the fault on generated files.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class EmptyProgrammeTests(unittest.TestCase):
    """S1: a programme list that names a programme with no tracks is not several programmes."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording(cls.folder / 'one.ts', seconds=2)
        fixtures.add_empty_programme(cls.folder / 'one.ts', cls.folder / 'ghost.ts')
        fixtures.make_programmes(cls.folder / 'multi.ts')
        fixtures.add_empty_programme(cls.folder / 'multi.ts', cls.folder / 'multi-ghost.ts', number=7)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension='.mkv', **options):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
        lines = []
        worker.copy_plain(self.folder / name, out, lines.append, **options)
        return out, lines

    def test_the_file_really_lists_two_programmes(self):
        self.assertEqual(int(worker.probe(self.folder / 'ghost.ts')['format']['nb_programs']), 2)

    def test_one_real_programme_is_a_plain_single_copy_in_every_container(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, lines = self.copy('ghost.ts', extension)
                self.assertEqual([path.name for path in out.parent.iterdir()], [f'result{extension}'])
                self.assertFalse([line for line in lines if 'programmes' in line])

    def test_a_real_pair_with_an_empty_third_gives_two_files(self):
        out, lines = self.copy('multi-ghost.ts')
        self.assertEqual(sorted(path.name for path in out.parent.iterdir()), ['result - Two.mkv', 'result.mkv'])

    def test_the_inspection_counts_only_programmes_with_tracks(self):
        self.assertEqual(worker.inspection_programmes(worker.probe(self.folder / 'ghost.ts'), self.folder / 'ghost.ts'),
                         [])
        listed = worker.inspection_programmes(worker.probe(self.folder / 'multi-ghost.ts'),
                                              self.folder / 'multi-ghost.ts')
        self.assertEqual([item['name'] for item in listed], ['One', 'Two'])

    def test_a_failure_part_way_leaves_no_finished_file(self):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        original = worker.copy_plain
        calls = []

        def fail_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError('second programme failed')
            return original(*args, **kwargs)

        worker_copy = worker.copy_plain
        worker.copy_plain = fail_second
        try:
            with self.assertRaises(RuntimeError):
                worker_copy(self.folder / 'multi.ts', out, lambda line: None)
        finally:
            worker.copy_plain = worker_copy
        self.assertEqual(list(out.parent.iterdir()), [])

    def test_names_that_differ_only_by_capitals_or_are_too_long_are_refused_first(self):
        listing = [{'number': 1, 'name': 'News', 'streams': []}, {'number': 2, 'name': 'NEWS', 'streams': []}]
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'a.mkv'
        for chosen in (listing, [listing[0], {'number': 3, 'name': 'x' * 300, 'streams': []}]):
            with self.assertRaises(RuntimeError):
                worker.copy_programmes(self.folder / 'multi.ts', out, lambda line: None, chosen, chosen)
        self.assertEqual(list(out.parent.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
