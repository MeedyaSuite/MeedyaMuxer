# Fixes for the review of P28 to P31 (#178), each with a test that reproduces the fault on generated files.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
from pathlib import Path
import io
import shutil
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import ts_segments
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


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class PictureSubtitleProgrammeTests(unittest.TestCase):
    """S2: picture subtitles and several programmes would lose all but the first programme."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_programmes_with_pgs(cls.folder / 'multipgs.m2ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def test_the_job_is_refused_before_anything_is_written_and_the_original_stays(self):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'multipgs.mkv'
        before = (self.folder / 'multipgs.m2ts').read_bytes()
        job = {'source': str(self.folder / 'multipgs.m2ts'), 'destination': str(out), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'trash_source_after_export': True}
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch('sys.stderr', new_callable=io.StringIO) as errors, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True), \
                self.assertRaises(SystemExit):
            worker.run_native_job(job, batch=True)
        self.assertIn('several programmes', printed.getvalue() + errors.getvalue())
        self.assertEqual(list(out.parent.iterdir()), [])
        self.assertEqual((self.folder / 'multipgs.m2ts').read_bytes(), before)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SubtitleDamageTests(unittest.TestCase):
    """S3: damage in a recording with sparse picture subtitles is damage, not two recordings."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording_with_subtitles(cls.folder / 'subs.ts')
        fixtures.make_damaged(cls.folder / 'subs.ts', cls.folder / 'subs-damaged.ts', later=1500)
        fixtures.make_recording_with_subtitles(cls.folder / 'subs2.ts')
        fixtures.join_files(cls.folder / 'subs.ts', cls.folder / 'subs2.ts', cls.folder / 'subs-spliced.ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def test_damage_is_not_a_cut(self):
        self.assertEqual(ts_segments.find_cuts(self.folder / 'subs-damaged.ts')[2], [])

    def test_two_recordings_with_subtitles_are_still_cut(self):
        self.assertEqual(len(ts_segments.find_cuts(self.folder / 'subs-spliced.ts')[2]), 1)

    def test_the_damaged_recording_is_copied_and_the_damage_named(self):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        lines = []
        worker.copy_plain(self.folder / 'subs-damaged.ts', out, lines.append)
        self.assertTrue(out.exists())
        self.assertTrue([line for line in lines if 'damaged' in line.lower() or 'corrupt' in line.lower()], lines)

    def test_types_are_read_from_the_programme_table(self):
        self.assertEqual(ts_segments.kind_of(0x81, b''), 'audio')
        self.assertEqual(ts_segments.kind_of(0x06, bytes([0x6A, 1, 0])), 'audio')
        self.assertEqual(ts_segments.kind_of(0x06, bytes([0x59, 8]) + bytes(8)), 'other')
        self.assertEqual(ts_segments.kind_of(0x06, b''), 'other')
        self.assertEqual(ts_segments.kind_of(0x90, b''), 'other')
        self.assertEqual(ts_segments.kind_of(0x1B, b''), 'video')


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class DecoderMessageTests(unittest.TestCase):
    """S4: a decoder's complaint about damage at the start of an H.264 recording does not stop the copy."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording(cls.folder / 'h.ts', codec='h264', seconds=4)
        fixtures.corrupt_video_packets(cls.folder / 'h.ts', cls.folder / 'early.ts', (2, 3, 4))

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def test_decoder_lines_are_ignored_and_other_errors_still_stop(self):
        import plain_copy
        lines = ('[h264 @ 0x7ce5050380] [error] error while decoding MB 0 0, bytestream 6597\n'
                 '[ac3 @ 0x1] [error] frame sync error\n')
        self.assertEqual(plain_copy.read_messages(lines), ([], []))
        for other in ('[mpegts @ 0x1] [error] Packet corrupt in a way nobody listed\n',
                      '[out#0/mp4 @ 0x2] [error] Error muxing a packet\n',
                      '[matroska @ 0x3] [fatal] could not write\n', '[vist#0:0/h264 @ 0x4] [error] other\n'):
            self.assertEqual(len(plain_copy.read_messages(other)[1]), 1, other)

    def test_damage_with_no_time_is_still_reported(self):
        import plain_copy
        damaged, stopping = plain_copy.read_messages(
            '[mpegts @ 0x1] [warning] Packet corrupt (stream = 1, dts = NOPTS).\n'
            '[mpegts @ 0x1] [warning] Packet corrupt (stream = 0, dts = 126000).\n')
        self.assertEqual(stopping, [])
        text = plain_copy.say_damage(damaged)
        self.assertIn('1.40 s', text)
        self.assertIn('1 place(s) whose time is not known', text)

    def test_damage_at_the_start_is_copied_in_every_container(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
                worker.copy_plain(self.folder / 'early.ts', out, lambda line: None)
                self.assertTrue(out.exists())


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class PcmLayoutTests(unittest.TestCase):
    """M1: Matroska records no speaker layout for PCM, so a named surround layout is refused there, not lost."""

    LAYOUTS = ('mono', 'stereo', '4.0', 'quad', '5.1', '5.1(side)', '7.1')

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        for layout in cls.LAYOUTS:
            try:
                fixtures.make_disc_layout(cls.folder / f'{layout}.m2ts', layout)
            except Exception:
                pass

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def layout_of(self, path):
        stream = next(item for item in worker.probe(path)['streams'] if item['codec_type'] == 'audio')
        return stream.get('channel_layout')

    def test_ambiguous_surround_is_refused_for_mkv_and_all_is_kept_in_mp4_and_mov(self):
        found = [layout for layout in self.LAYOUTS if (self.folder / f'{layout}.m2ts').exists()]
        self.assertGreaterEqual(len(found), 4, found)
        for layout in found:
            named = self.layout_of(self.folder / f'{layout}.m2ts')
            # Only layouts that are not the usual one for their channel count are refused for MKV (#181).
            plain = named in ('mono', 'stereo', '5.1', '5.1(side)', '7.1')
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(layout=layout, extension=extension):
                    out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
                    if extension == '.mkv' and not plain:
                        with self.assertRaises(RuntimeError) as caught:
                            worker.copy_plain(self.folder / f'{layout}.m2ts', out, lambda line: None)
                        self.assertIn(f'laid out as {named}', str(caught.exception))
                        self.assertFalse(out.exists())
                    else:
                        worker.copy_plain(self.folder / f'{layout}.m2ts', out, lambda line: None)
                        if extension != '.mkv':
                            self.assertIn(self.layout_of(out), (named, None) if named in ('mono', 'stereo') else (named,))


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class NestedJoinTests(unittest.TestCase):
    """The join inside a spliced copy shares the outer job's log and leaves its approvals alone."""

    def test_the_outer_job_keeps_its_approvals_log_and_crash_logging(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder)
            fixtures.make_recording(folder / 'a.ts', seconds=2)
            fixtures.make_recording(folder / 'b.ts', seconds=2, frequency=330)
            fixtures.join_files(folder / 'a.ts', folder / 'b.ts', folder / 'splice.ts')
            home = folder / 'home'
            home.mkdir()
            before = dict(worker.detail_approval)
            worker.detail_approval.update(accepted={'a detail'}, confirm=None, inventory=False)
            handlers = list(worker.LOG.handlers)
            with unittest.mock.patch.dict('os.environ', {'HOME': str(home)}), \
                    unittest.mock.patch('sys.stdout', new_callable=io.StringIO), \
                    unittest.mock.patch('sys.stderr', new_callable=io.StringIO):
                worker.copy_plain(folder / 'splice.ts', folder / 'out.mkv', lambda line: None)
            self.assertEqual(worker.detail_approval['accepted'], {'a detail'})
            self.assertEqual(worker.LOG.handlers, handlers)
            self.assertEqual(list(home.rglob('*.log')), [])
            worker.detail_approval.clear()
            worker.detail_approval.update(before)


if __name__ == '__main__':
    unittest.main()
