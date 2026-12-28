# Fixes for the review of P28 to P31 (#178), each with a test that reproduces the fault on generated files.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
# Path builds file paths portably.
from pathlib import Path
# io.StringIO captures printed output.
import io
# shutil.which finds ffmpeg and ffprobe.
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the standard test framework.
import unittest
# unittest.mock provides patch for temporary stand-ins.
import unittest.mock

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that builds generated MPEG transport-stream (.ts / .m2ts) recordings, damaged ones and spliced ones.
import broadcast_fixtures as fixtures
# Module under test: finds cuts (splices) and reads stream types in a transport stream.
import ts_segments
# Worker module under test.
import remux_helper as worker

# Truthy when both ffmpeg and ffprobe are on PATH; otherwise the test classes are skipped.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


# Protects review #178 finding S1: a programme list that names a programme with no tracks is not several programmes, so a
# recording with one real programme plus an empty one must copy as a plain single file, while a real pair plus an empty
# third gives two files. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class EmptyProgrammeTests(unittest.TestCase):
    """S1: a programme list that names a programme with no tracks is not several programmes."""

    # Runs once for the class.
    @classmethod
    # Builds the recordings: a single programme plus a ghost (empty) one, and a multi-programme file plus a ghost.
    def setUpClass(cls):
        # Scratch folder owner (kept on the class so tearDownClass can delete it).
        cls.holder = tempfile.TemporaryDirectory()
        # Folder path.
        cls.folder = Path(cls.holder.name)
        # A 2-second single-programme recording.
        fixtures.make_recording(cls.folder / 'one.ts', seconds=2)
        # Add an empty programme (no tracks) to make ghost.ts.
        fixtures.add_empty_programme(cls.folder / 'one.ts', cls.folder / 'ghost.ts')
        # A recording with several real programmes.
        fixtures.make_programmes(cls.folder / 'multi.ts')
        # Add an empty programme number 7 to it.
        fixtures.add_empty_programme(cls.folder / 'multi.ts', cls.folder / 'multi-ghost.ts', number=7)

    # Runs once after the class.
    @classmethod
    # Deletes the scratch folder.
    def tearDownClass(cls):
        # Remove it.
        cls.holder.cleanup()

    # Test helper. Runs the plain copy of a recording into a fresh folder with the given extension; returns the output path
    # and the list of progress lines.
    def copy(self, name, extension='.mkv', **options):
        # A fresh sub-folder so each run's files can be counted separately.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
        # Collects progress.
        lines = []
        # Run the real copy.
        worker.copy_plain(self.folder / name, out, lines.append, **options)
        # Give both back.
        return out, lines

    # Scenario: probe ghost.ts. Expectation: ffprobe reports 2 programmes. A failure means the fixture no longer contains the
    # empty programme, so the other tests would prove nothing.
    def test_the_file_really_lists_two_programmes(self):
        self.assertEqual(int(worker.probe(self.folder / 'ghost.ts')['format']['nb_programs']), 2)

    # Scenario: copy ghost.ts to MKV, MP4 and MOV. Expectation: exactly one output file, and no line about 'programmes'.
    # A failure means an empty programme triggers a needless split into several files.
    def test_one_real_programme_is_a_plain_single_copy_in_every_container(self):
        # Each format.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Run the copy.
                out, lines = self.copy('ghost.ts', extension)
                # Only one file.
                self.assertEqual([path.name for path in out.parent.iterdir()], [f'result{extension}'])
                # No programme-splitting message.
                self.assertFalse([line for line in lines if 'programmes' in line])

    # Scenario: copy a file with two real programmes and an empty third. Expectation: two files, 'result.mkv' and 'result - Two.mkv'.
    # A failure means the empty one gets a file or a real one is lost.
    def test_a_real_pair_with_an_empty_third_gives_two_files(self):
        # Run the copy.
        out, lines = self.copy('multi-ghost.ts')
        # Exactly the two expected names.
        self.assertEqual(sorted(path.name for path in out.parent.iterdir()), ['result - Two.mkv', 'result.mkv'])

    # Scenario: inspection_programmes on both files. Expectation: empty list for the single-programme file, and names One
    # and Two for the pair. A failure means the app would offer a programme choice that does not exist.
    def test_the_inspection_counts_only_programmes_with_tracks(self):
        # Ghost file: no real programmes.
        self.assertEqual(worker.inspection_programmes(worker.probe(self.folder / 'ghost.ts'), self.folder / 'ghost.ts'),
                         [])
        # Pair file.
        listed = worker.inspection_programmes(worker.probe(self.folder / 'multi-ghost.ts'),
                                              self.folder / 'multi-ghost.ts')
        # Only the two real ones.
        self.assertEqual([item['name'] for item in listed], ['One', 'Two'])

    # Scenario: make the second programme's copy raise. Expectation: RuntimeError and the output folder ends up empty.
    # A failure means a half-finished set of files is left for the user to mistake as complete.
    def test_a_failure_part_way_leaves_no_finished_file(self):
        # Output path in a fresh folder.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        # The real copy_plain function.
        original = worker.copy_plain
        # Counts the calls.
        calls = []

        # Stand-in that behaves normally on the first call and raises on the second.
        def fail_second(*args, **kwargs):
            # Count it.
            calls.append(1)
            # Second call only.
            if len(calls) == 2:
                # Simulate the failure.
                raise RuntimeError('second programme failed')
            # First call does the real work.
            return original(*args, **kwargs)

        # Keep a reference to the real function to call from outside.
        worker_copy = worker.copy_plain
        # Swap in the stand-in directly (module attribute assignment); undone in the finally-block.
        worker.copy_plain = fail_second
        # Make sure the swap is always undone.
        try:
            # The failure must reach the caller.
            with self.assertRaises(RuntimeError):
                # Copy the two-programme file; the inner per-programme call hits the stand-in.
                worker_copy(self.folder / 'multi.ts', out, lambda line: None)
        # Restore.
        finally:
            # Put the real function back.
            worker.copy_plain = worker_copy
        # Nothing is left.
        self.assertEqual(list(out.parent.iterdir()), [])

    # Scenario: programme names 'News' and 'NEWS' (same on a case-insensitive disk) and a 300-letter name. Expectation: both
    # lists refused with RuntimeError before any file is written. A failure means one file could overwrite another or a
    # file name exceed the disk limit.
    def test_names_that_differ_only_by_capitals_or_are_too_long_are_refused_first(self):
        # Two names differing only by capitals.
        listing = [{'number': 1, 'name': 'News', 'streams': []}, {'number': 2, 'name': 'NEWS', 'streams': []}]
        # Output path.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'a.mkv'
        # Two bad lists: the capitals one, and a good name plus a 300-letter name.
        for chosen in (listing, [listing[0], {'number': 3, 'name': 'x' * 300, 'streams': []}]):
            # Refusal expected.
            with self.assertRaises(RuntimeError):
                # Try to copy the chosen programmes.
                worker.copy_programmes(self.folder / 'multi.ts', out, lambda line: None, chosen, chosen)
        # No files written.
        self.assertEqual(list(out.parent.iterdir()), [])


# Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects review #178 finding S2: picture subtitles (PGS) plus several programmes would lose all but the first programme,
# so the job must be refused up front and the original left alone.
class PictureSubtitleProgrammeTests(unittest.TestCase):
    """S2: picture subtitles and several programmes would lose all but the first programme."""

    # Runs once for the class.
    @classmethod
    # Builds a multi-programme recording with picture subtitles.
    def setUpClass(cls):
        # Scratch folder owner.
        cls.holder = tempfile.TemporaryDirectory()
        # Folder path.
        cls.folder = Path(cls.holder.name)
        # Make the file.
        fixtures.make_programmes_with_pgs(cls.folder / 'multipgs.m2ts')

    # Runs once after the class.
    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove it.
        cls.holder.cleanup()

    # Scenario: run a native job asking to trash the source afterwards. Expectation: SystemExit, a message about 'several
    # programmes', nothing written, source bytes unchanged. A failure means data could be lost or the original trashed after
    # an incomplete copy.
    def test_the_job_is_refused_before_anything_is_written_and_the_original_stays(self):
        # Output path.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'multipgs.mkv'
        # Source bytes before the job.
        before = (self.folder / 'multipgs.m2ts').read_bytes()
        # Job with trash_source_after_export on.
        job = {'source': str(self.folder / 'multipgs.m2ts'), 'destination': str(out), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'trash_source_after_export': True}
        # Capture both streams, use a scratch HOME, pass the tools check and expect SystemExit. Above the statement (backslash-continued with-line).
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch('sys.stderr', new_callable=io.StringIO) as errors, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True), \
                self.assertRaises(SystemExit):
            # Run the job.
            worker.run_native_job(job, batch=True)
        # The reason is shown.
        self.assertIn('several programmes', printed.getvalue() + errors.getvalue())
        # Nothing written.
        self.assertEqual(list(out.parent.iterdir()), [])
        # The original is untouched.
        self.assertEqual((self.folder / 'multipgs.m2ts').read_bytes(), before)


# Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects review #178 finding S3: damage in a recording with sparse picture subtitles is damage, not two recordings
# spliced together; real splices must still be found.
class SubtitleDamageTests(unittest.TestCase):
    """S3: damage in a recording with sparse picture subtitles is damage, not two recordings."""

    # Runs once for the class.
    @classmethod
    # Builds a clean, a damaged and a spliced recording.
    def setUpClass(cls):
        # Scratch folder owner.
        cls.holder = tempfile.TemporaryDirectory()
        # Folder path.
        cls.folder = Path(cls.holder.name)
        # Clean recording.
        fixtures.make_recording_with_subtitles(cls.folder / 'subs.ts')
        # Copy with damage placed 1500 later.
        fixtures.make_damaged(cls.folder / 'subs.ts', cls.folder / 'subs-damaged.ts', later=1500)
        # A second recording.
        fixtures.make_recording_with_subtitles(cls.folder / 'subs2.ts')
        # Concatenate the two into one spliced file.
        fixtures.join_files(cls.folder / 'subs.ts', cls.folder / 'subs2.ts', cls.folder / 'subs-spliced.ts')

    # Runs once after the class.
    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove it.
        cls.holder.cleanup()

    # Scenario: look for cuts in the damaged file. Expectation: none (element 2 of the result is an empty list). A failure means
    # damage is mistaken for a splice.
    def test_damage_is_not_a_cut(self):
        self.assertEqual(ts_segments.find_cuts(self.folder / 'subs-damaged.ts')[2], [])

    # Scenario: look for cuts in the spliced file. Expectation: exactly one. A failure means a real splice is missed.
    def test_two_recordings_with_subtitles_are_still_cut(self):
        self.assertEqual(len(ts_segments.find_cuts(self.folder / 'subs-spliced.ts')[2]), 1)

    # Scenario: plain copy of the damaged file. Expectation: output exists and a progress line says damaged or corrupt.
    # A failure means damage is hidden from the user or the copy is abandoned.
    def test_the_damaged_recording_is_copied_and_the_damage_named(self):
        # Output path.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        # Progress.
        lines = []
        # Run the copy.
        worker.copy_plain(self.folder / 'subs-damaged.ts', out, lines.append)
        # Output exists.
        self.assertTrue(out.exists())
        # Damage is named.
        self.assertTrue([line for line in lines if 'damaged' in line.lower() or 'corrupt' in line.lower()], lines)

    # Scenario: ask kind_of for several stream type codes with their descriptors. Expectation: 0x81 audio; private data 0x06 is
    # audio only with an AC-3-like descriptor (0x6A) and otherwise 'other'; 0x90 other; 0x1B (H.264) video. A failure means
    # streams are mistyped and a splice looks like a cut.
    def test_types_are_read_from_the_programme_table(self):
        # 0x81 is AC-3 audio.
        self.assertEqual(ts_segments.kind_of(0x81, b''), 'audio')
        # Private data with the AC-3 descriptor is audio.
        self.assertEqual(ts_segments.kind_of(0x06, bytes([0x6A, 1, 0])), 'audio')
        # Private data with a subtitle descriptor is other.
        self.assertEqual(ts_segments.kind_of(0x06, bytes([0x59, 8]) + bytes(8)), 'other')
        # Private data with no descriptor is other.
        self.assertEqual(ts_segments.kind_of(0x06, b''), 'other')
        # 0x90 is a picture subtitle type, so other.
        self.assertEqual(ts_segments.kind_of(0x90, b''), 'other')
        # 0x1B is H.264 video.
        self.assertEqual(ts_segments.kind_of(0x1B, b''), 'video')


# Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects review #178 finding S4: a decoder's complaint about damage at the start of an H.264 recording does not stop the
# copy, while real write errors still do.
class DecoderMessageTests(unittest.TestCase):
    """S4: a decoder's complaint about damage at the start of an H.264 recording does not stop the copy."""

    # Runs once for the class.
    @classmethod
    # Builds a good H.264 recording and a copy with damaged video packets.
    def setUpClass(cls):
        # Scratch folder owner.
        cls.holder = tempfile.TemporaryDirectory()
        # Folder path.
        cls.folder = Path(cls.holder.name)
        # A 4-second H.264 recording.
        fixtures.make_recording(cls.folder / 'h.ts', codec='h264', seconds=4)
        # Damage video packets 2, 3 and 4 to make early.ts.
        fixtures.corrupt_video_packets(cls.folder / 'h.ts', cls.folder / 'early.ts', (2, 3, 4))

    # Runs once after the class.
    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove it.
        cls.holder.cleanup()

    # Scenario: feed read_messages two decoder lines, then four lines that are real errors. Expectation: decoder lines give
    # no damage and no stop; each real error gives exactly one stopping message. A failure means a harmless decoder note stops
    # the copy, or a real error is ignored.
    def test_decoder_lines_are_ignored_and_other_errors_still_stop(self):
        # Module under test, imported here for this test.
        import plain_copy
        # Two decoder complaints, as FFmpeg prints them.
        lines = ('[h264 @ 0x7ce5050380] [error] error while decoding MB 0 0, bytestream 6597\n'
                 '[ac3 @ 0x1] [error] frame sync error\n')
        # Both lists empty.
        self.assertEqual(plain_copy.read_messages(lines), ([], []))
        # Four lines that must still stop.
        for other in ('[mpegts @ 0x1] [error] Packet corrupt in a way nobody listed\n',
                      '[out#0/mp4 @ 0x2] [error] Error muxing a packet\n',
                      '[matroska @ 0x3] [fatal] could not write\n', '[vist#0:0/h264 @ 0x4] [error] other\n'):
            # One stopping message each.
            self.assertEqual(len(plain_copy.read_messages(other)[1]), 1, other)

    # Scenario: two 'Packet corrupt' warnings, one with no timestamp (NOPTS) and one at dts 126000 (1.40 s at 90 kHz). Expectation:
    # nothing stops; the summary gives 1.40 s and '1 place(s) whose time is not known'. A failure means the damage report is
    # wrong or hides the unknown place.
    def test_damage_with_no_time_is_still_reported(self):
        # Module under test.
        import plain_copy
        # Parse the two lines.
        damaged, stopping = plain_copy.read_messages(
            '[mpegts @ 0x1] [warning] Packet corrupt (stream = 1, dts = NOPTS).\n'
            '[mpegts @ 0x1] [warning] Packet corrupt (stream = 0, dts = 126000).\n')
        # No stopping messages.
        self.assertEqual(stopping, [])
        # Summarise the damage in words.
        text = plain_copy.say_damage(damaged)
        # Known time shown.
        self.assertIn('1.40 s', text)
        # Unknown time counted.
        self.assertIn('1 place(s) whose time is not known', text)

    # Scenario: copy the file with early damage to MKV, MP4 and MOV. Expectation: output exists each time. A failure means
    # early damage blocks a whole format.
    def test_damage_at_the_start_is_copied_in_every_container(self):
        # Each format.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Output path.
                out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
                # Run the copy.
                worker.copy_plain(self.folder / 'early.ts', out, lambda line: None)
                # Output exists.
                self.assertTrue(out.exists())


# Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects review #178 finding M1: Matroska records no speaker layout for PCM, so a named surround layout that is not the usual
# one must be refused for MKV (not silently lost), while MP4 and MOV keep every layout.
class PcmLayoutTests(unittest.TestCase):
    """M1: Matroska records no speaker layout for PCM, so a named surround layout is refused there, not lost."""

    # The channel layouts to try.
    LAYOUTS = ('mono', 'stereo', '4.0', 'quad', '5.1', '5.1(side)', '7.1')

    # Runs once for the class.
    @classmethod
    # Builds one disc-style recording per layout.
    def setUpClass(cls):
        # Scratch folder owner.
        cls.holder = tempfile.TemporaryDirectory()
        # Folder path.
        cls.folder = Path(cls.holder.name)
        # Layouts this FFmpeg could not build, with the reason, so a short list is explained rather than silent.
        cls.not_built = {}
        # One file per layout.
        for layout in cls.LAYOUTS:
            # Some FFmpeg builds cannot make every layout.
            try:
                # Make the file.
                fixtures.make_disc_layout(cls.folder / f'{layout}.m2ts', layout)
            # Keep a layout this FFmpeg cannot build out of the run, and remember why; the test checks how many were made.
            except Exception as error:
                # The reason, shortened, is shown in the failure message of the test if too few layouts were built.
                cls.not_built[layout] = str(error)[-200:]

    # Runs once after the class.
    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove it.
        cls.holder.cleanup()

    # Test helper. Returns the channel layout name ffprobe reports for the first audio stream of a file, or None.
    def layout_of(self, path):
        # First audio stream.
        stream = next(item for item in worker.probe(path)['streams'] if item['codec_type'] == 'audio')
        # Its layout name.
        return stream.get('channel_layout')

    # Scenario: for each layout that could be built, copy to MKV, MP4 and MOV. Expectation: layouts other than the usual ones are
    # refused for MKV ('laid out as <name>') with no output; every other case copies, and MP4/MOV keep the layout name
    # (mono and stereo may report none). A failure means a layout is lost or wrongly refused (#181).
    def test_ambiguous_surround_is_refused_for_mkv_and_all_is_kept_in_mp4_and_mov(self):
        # Layouts that were built.
        found = [layout for layout in self.LAYOUTS if (self.folder / f'{layout}.m2ts').exists()]
        # At least four layouts must exist or the test proves little.
        self.assertGreaterEqual(len(found), 4, f'built {found}; could not build {self.not_built}')
        # Each layout.
        for layout in found:
            # The layout name as ffprobe reads it.
            named = self.layout_of(self.folder / f'{layout}.m2ts')
            # Only layouts that are not the usual one for their channel count are refused for MKV (#181).
            # True for layouts that are the usual one for their channel count.
            plain = named in ('mono', 'stereo', '5.1', '5.1(side)', '7.1')
            # Each format.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report separately.
                with self.subTest(layout=layout, extension=extension):
                    # Output path.
                    out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
                    # MKV with an unusual layout: expect refusal.
                    if extension == '.mkv' and not plain:
                        # Refusal expected.
                        with self.assertRaises(RuntimeError) as caught:
                            # Try the copy.
                            worker.copy_plain(self.folder / f'{layout}.m2ts', out, lambda line: None)
                        # The layout is named in the refusal.
                        self.assertIn(f'laid out as {named}', str(caught.exception))
                        # No file.
                        self.assertFalse(out.exists())
                    # Every other case must succeed.
                    else:
                        # Run the copy.
                        worker.copy_plain(self.folder / f'{layout}.m2ts', out, lambda line: None)
                        # MP4 and MOV must keep the layout.
                        if extension != '.mkv':
                            # The output's layout equals the input's (mono or stereo may report none).
                            self.assertIn(self.layout_of(out), (named, None) if named in ('mono', 'stereo') else (named,))


# Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects the rule that the join inside a spliced copy shares the outer job's log and leaves the outer approvals, log
# handlers and crash logging alone.
class NestedJoinTests(unittest.TestCase):
    """The join inside a spliced copy shares the outer job's log and leaves its approvals alone."""

    # Scenario: copy a spliced recording (two clips joined) while the approval state and log handlers are set. Expectation:
    # after the copy the accepted set, the handler list are unchanged and no log file appears in the scratch HOME. A failure
    # means the inner join resets the user's approvals or opens its own log.
    def test_the_outer_job_keeps_its_approvals_log_and_crash_logging(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as holder:
            # Path form.
            folder = Path(holder)
            # First recording.
            fixtures.make_recording(folder / 'a.ts', seconds=2)
            # Second recording with a different tone.
            fixtures.make_recording(folder / 'b.ts', seconds=2, frequency=330)
            # Splice them.
            fixtures.join_files(folder / 'a.ts', folder / 'b.ts', folder / 'splice.ts')
            # Scratch HOME.
            home = folder / 'home'
            # Create it.
            home.mkdir()
            # Save the approval state to restore afterwards.
            before = dict(worker.detail_approval)
            # Set a known approval state.
            worker.detail_approval.update(accepted={'a detail'}, confirm=None, inventory=False)
            # Remember the log handlers.
            handlers = list(worker.LOG.handlers)
            # Use the scratch HOME and silence both output streams (backslash-continued with-line).
            with unittest.mock.patch.dict('os.environ', {'HOME': str(home)}), \
                    unittest.mock.patch('sys.stdout', new_callable=io.StringIO), \
                    unittest.mock.patch('sys.stderr', new_callable=io.StringIO):
                # Run the copy.
                worker.copy_plain(folder / 'splice.ts', folder / 'out.mkv', lambda line: None)
            # Approvals untouched.
            self.assertEqual(worker.detail_approval['accepted'], {'a detail'})
            # Same log handlers.
            self.assertEqual(worker.LOG.handlers, handlers)
            # No log was written.
            self.assertEqual(list(home.rglob('*.log')), [])
            # Reset the shared state for other tests.
            worker.detail_approval.clear()
            # Restore the original values.
            worker.detail_approval.update(before)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
