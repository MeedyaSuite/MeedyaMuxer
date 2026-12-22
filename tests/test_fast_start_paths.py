# Tests that every MP4, M4A and MOV output path of the worker puts the index in front (fast start) by default.
# Covers remux, plain copy, audio export, joins, library packages, metadata saves, title edits and the Apple copy, plus
# the setting that turns it off and the refusals that keep the file as it is. Also checks MKV seek heads (Cues).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Every MP4, M4A and MOV output path puts the index in front, by default, and leaves it alone when the setting is off
(D-116, #225, package F2). Generated clips only; nothing is played and no app is launched."""
# io.StringIO captures printed output.
import io
# os is used to change the environment setting.
import os
# shutil copies files and removes folders.
import shutil
# sys gives access to the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces functions or environment values for one block.
from unittest.mock import patch

# Project root is one folder above tests/; src/ and tests/ go on the import path (noqa marks late imports as intended).
ROOT = Path(__file__).resolve().parent.parent
# Put src/ on the import path so the worker modules can be imported.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the import path for the fixture helpers.
sys.path.insert(0, str(ROOT / 'tests'))
# Fixtures, the MP4 editing module, the worker, the web-optimising step, and the join helper from another test file.
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402
from test_exact_sections import sections_joined  # noqa: E402

# The worker's MP4 box-reading module, reached through the worker so tests use the same one.
library = worker.library
# True only if FFmpeg with x264 and mkvmerge are all present; otherwise the media tests are skipped.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))


# Lists the top-level MP4 box names of a file in file order (ftyp, moov, mdat, ...). seek(0, 2) gives the file size.
def top(path):
    # Open in binary mode so box sizes are read exactly.
    with open(path, 'rb') as file:
        # One name per top-level box; seek(0, 2) returns the file size, which is the end of the search range.
        return [item[0] for item in library.find_boxes(file, 0, file.seek(0, 2))]


# True when the file has its index in front of the media data, as the library reports it.
def fast(path):
    # The library's layout report says whether the index is in front of the media data.
    return library.movie_layout(path)['fast_start']


# Protects D-116 (#225, package F2) across every code path that writes MP4-family files: each must finish with the index
# first plus the reserve, and each must leave the file's layout alone when the setting MEEDYA_WEB_OPTIMISED is 0. A
# failure means one path forgot the step, so those files start slowly on the web, or the off switch is ignored.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class FastStartPathTests(unittest.TestCase):
    # Builds shared sources once: two 3 s H.264 clips, an MKV copy, an MKV with the regional language en-GB, and an MP4
    # whose index is at the end.
    @classmethod
    def setUpClass(cls):
        # Temporary folder, removed after the class.
        folder = tempfile.TemporaryDirectory()
        # Register the folder cleanup so it runs after the whole class.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path on the class for the tests.
        cls.folder = Path(folder.name)
        # Two different clips (seeds 0 and 1).
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        # Second clip with a different seed, so joins have two distinct inputs.
        cls.second = media.make_clip(cls.folder / 'second.mp4', media.H264, 1, seconds=3)
        # The first clip copied into Matroska.
        cls.mkv = cls.folder / 'clip.mkv'
        # Copy the first clip's streams into Matroska without re-encoding.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy', cls.mkv)
        # A Matroska file with its sound language set; MP4 can only say "eng", so en-GB needs an extended language box (elng).
        cls.regional = cls.folder / 'gb.mkv'
        # Same copy, with the sound language tag set to eng first.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', cls.regional)
        # Imported here because only this fixture needs it.
        import subprocess
        # mkvpropedit sets the track language to the BCP 47 tag en-GB in place.
        subprocess.run(['mkvpropedit', str(cls.regional), '--edit', 'track:a1', '--set', 'language=en-GB'],
                       check=True, capture_output=True)
        # An MP4 whose index is at the end, as FFmpeg writes it without +faststart.
        cls.tail = cls.folder / 'tail.mp4'
        # Copy without +faststart, so the index stays at the end.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-c', 'copy', cls.tail)

    # Per-test setup: keeps a class-level counter (the value itself is not used by the tests below).
    def setUp(self):
        # Count up from the class counter (the value is not used by any test).
        self.number = getattr(FastStartPathTests, 'counter', 0) + 1
        # Store the counter back on the class.
        FastStartPathTests.counter = self.number

    # Test helper: returns a new unique path in the shared folder, numbered so no two tests share an output file.
    def out(self, name):
        # Count up a class-wide number so every output file name is unique.
        FastStartPathTests.names = getattr(FastStartPathTests, 'names', 0) + 1
        # Return the numbered path inside the shared folder.
        return self.folder / f'{FastStartPathTests.names}-{name}'

    # Test helper: a context manager that sets the web-optimised setting ('1' on, '0' off) for the block, then restores it.
    def setting(self, value):
        # patch.dict sets the environment variable for the block and restores it afterwards.
        return patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': value})

    # Test helper: asserts index before media data, a free box straight after the index, and at least the reserve size.
    def assert_front_with_reserve(self, path, reserve=mp4_edits.RESERVE_VIDEO):
        # List the top-level boxes of the output.
        kinds = top(path)
        # The index (moov) must come before the media data (mdat).
        self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'), kinds)
        # A free box must follow the index: that is the reserve for later edits.
        self.assertEqual(kinds[kinds.index(b'moov') + 1], b'free', kinds)
        # The reserve must be at least the size asked for.
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), reserve)

    # Test helper: asserts both files hold the same packets (compared as sorted hashes, so order differences do not matter).
    def assert_same_samples(self, source, output):
        # Packet hashes of the source and output files.
        before, after = worker.packet_hashes(source), worker.packet_hashes(output)
        # Sorted so only the set of packets is compared, not their order.
        self.assertEqual(sorted(before.values()), sorted(after.values()))

    # Remux -------------------------------------------------------------------------------------------------------
    # Scenario: remux MKV to MP4 and MOV with the default setting. Failure means a remux leaves the index at the end.
    def test_remux_to_mp4_and_mov_is_web_optimised_with_a_reserve_by_default(self):
        # Try both MP4-family containers.
        for extension in ('.mp4', '.mov'):
            # subTest names the container in a failure.
            with self.subTest(extension=extension):
                # Unique output path for this container.
                output = self.out(f'remux{extension}')
                # The callback is a do-nothing stand-in for the Run Log.
                worker.remux(self.mkv, output, lambda _: None)
                # Index in front, with its reserve.
                self.assert_front_with_reserve(output)

    # Scenario: the setting is 0 and make_fast_start is replaced by a mock. Failure means the off switch is ignored.
    def test_remux_with_the_setting_off_runs_no_fast_start_step(self):
        # Setting off, and the fast-start step replaced by a mock so a call can be detected.
        with self.setting('0'), patch.object(mp4_edits, 'make_fast_start') as step:
            # Output path for the remux.
            output = self.out('remux-off.mp4')
            # Remux with a do-nothing Run Log callback.
            worker.remux(self.mkv, output, lambda _: None)
        # The step was never called, and the file's layout confirms it.
        step.assert_not_called()
        # With the setting off the file keeps its index at the end.
        self.assertFalse(fast(output))

    # Scenario: a source with en-GB language, which forces an extra edit of the index after the remux. Failure means the
    # later edit undoes the fast start, or loses the language.
    def test_remux_that_edits_the_index_afterwards_still_ends_web_optimised(self):
        # Try MP4 and MOV.
        for extension in ('.mp4', '.mov'):
            # Name the container in a failure.
            with self.subTest(extension=extension):
                # Output path for this container.
                output = self.out(f'regional{extension}')
                # Remux the regional-language source.
                worker.remux(self.regional, output, lambda _: None)
                # Collect each elng (extended language) box value from every track.
                held = [value for track in library.mp4_track_properties(output).values()
                        for key, value in track['language_boxes'] if key == b'elng']
                # The value has 4 bytes of version/flags then a zero-terminated text: strip both to get "en-GB".
                self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])
                # And the file is still fast start with its reserve.
                self.assert_front_with_reserve(output)

    # Scenario: same source with the setting off. Failure means the language edit depends on the fast start step.
    def test_the_index_edits_still_work_with_the_setting_off(self):
        # Setting off for the whole block.
        with self.setting('0'):
            # Output path.
            output = self.out('regional-off.mov')
            # Remux the regional-language source with the fast-start step off.
            worker.remux(self.regional, output, lambda _: None)
        # Collect the extended-language boxes of all tracks, as in the test above.
        held = [value for track in library.mp4_track_properties(output).values()
                for key, value in track['language_boxes'] if key == b'elng']
        # The language edit must still have been written.
        self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])

    # Plain copy, audio export ------------------------------------------------------------------------------------
    # Scenario: copy_plain to MP4 and MOV, then with the setting off. Failure means a plain copy is slow to start on the
    # web, changes samples, or touches the layout when asked not to.
    def test_a_plain_copy_is_web_optimised_and_off_means_untouched(self):
        # Try MP4 and MOV.
        for extension in ('.mp4', '.mov'):
            # Name the container in a failure.
            with self.subTest(extension=extension):
                # Output path.
                output = self.out(f'plain{extension}')
                # Plain copy of the streams, with no re-encoding.
                worker.copy_plain(self.mkv, output, lambda _: None)
                # Index in front with its reserve.
                self.assert_front_with_reserve(output)
                # The media itself is unchanged.
                self.assert_same_samples(self.mkv, output)
        # Now with the setting off.
        with self.setting('0'):
            # Output path.
            output = self.out('plain-off.mp4')
            # Plain copy with the step off.
            worker.copy_plain(self.mkv, output, lambda _: None)
        # Layout untouched, so the index is still at the end.
        self.assertFalse(fast(output))

    # Scenario: export only the sound to M4A. Failure means sound files get the large video reserve or no fast start.
    def test_an_m4a_export_gets_the_smaller_reserve(self):
        # Output path for a sound-only file.
        output = self.out('audio.m4a')
        # Export just the sound track as M4A.
        worker.export_audio(self.base, output, lambda _: None)
        # Index in front, with the smaller sound reserve.
        self.assert_front_with_reserve(output, mp4_edits.RESERVE_SOUND)
        # The reserve is smaller than the video one (at most RESERVE_VIDEO).
        self.assertLess(mp4_edits.reserve_after_index(output), mp4_edits.RESERVE_VIDEO + 1)
        # Setting off.
        with self.setting('0'):
            # Output path.
            off = self.out('audio-off.m4a')
            # Export again with the step off.
            worker.export_audio(self.base, off, lambda _: None)
        # Layout untouched.
        self.assertFalse(fast(off))

    # Joins -------------------------------------------------------------------------------------------------------
    # Scenario: join two clips into MP4 and into MOV. Failure means the join path skips the fast start step.
    def test_mp4_and_mov_joins_are_web_optimised(self):
        # The tuple holds the extension and an unused second value (copy_of is not used).
        for extension, copy_of in (('.mp4', self.base), ('.mov', None)):
            # Name the container in a failure.
            with self.subTest(extension=extension):
                # Default join inputs: the two MP4 clips.
                clips = [self.base, self.second]
                # For MOV, first make MOV copies of both clips so the join reads MOV sources.
                if extension == '.mov':
                    # Start a fresh list for the MOV copies.
                    clips = []
                    # Number the two clips so the file names differ.
                    for number, clip in enumerate((self.base, self.second)):
                        # Path of the MOV copy.
                        target = self.out(f'join-in-{number}.mov')
                        # Copy the streams into QuickTime form.
                        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', target)
                        # Remember the copy as a join input.
                        clips.append(target)
                # Output path for the join.
                output = self.out(f'joined{extension}')
                # Whole clips, no trims.
                sections_joined([(clip, None, None) for clip in clips], output)
                # Index in front, with its reserve.
                self.assert_front_with_reserve(output)

    # Library package and edits of an existing file ---------------------------------------------------------------
    # Test helper: builds a library "package" (the file copied to a new folder with a changed title) and returns the
    # path of the packaged file. faststart is the step the caller passes to the library.
    def package(self, source, faststart):
        # Read the file's embedded metadata, then change the title.
        record = library.from_embedded(source, worker.probe)
        # Change the title so the package really differs from the source.
        record['title'] = 'New title'
        # Output folder for the package.
        folder = self.out('package')
        # Package copies the file with its new metadata, applying the fast-start step it was given.
        library.package(source, folder, record, worker.probe, faststart=faststart)
        # The packaged file keeps the source's name inside the new folder.
        return folder / source.name

    # Scenario: the library package honours the setting (on: front with reserve, off: not touched). Failure means the
    # library path ignores it.
    def test_a_library_package_follows_the_setting(self):
        # Package with the current setting: expect index in front.
        packaged = self.package(self.tail, worker.layout_step())
        # Index in front with its reserve.
        self.assert_front_with_reserve(packaged)
        # Setting off.
        with self.setting('0'):
            # Package again.
            packaged = self.package(self.tail, worker.layout_step())
        # Layout untouched.
        self.assertFalse(fast(packaged))

    # Test helper: saves a title change through the metadata editor's real save function, with the confirm step and
    # printing silenced, and returns the output path after checking the title was written.
    def metadata_save(self, source):
        # Probe the file once.
        movie = worker.probe(source)
        # The metadata record the editor would show.
        record = library.from_embedded(source, lambda _: movie)
        # The editor document (fields, tracks and a revision stamp of the file).
        document = worker.metadata_editor_document(source, movie, record)
        # The state of the track editor for the same file.
        state = worker.track_editor_state(source, movie, document['tracks'])
        # Output folder.
        folder = self.out('saved')
        # Create it (the save expects it to exist).
        folder.mkdir()
        # The edit request as the app sends it: file revision, destination folder, one changed field and no track edits.
        edits = {'revision': document['revision'], 'destination': str(folder),
                 'fields': {'title': 'Edited title'}, 'tracks': {}}
        # Silence the completion prompt and the printing while the real save runs.
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            # The save under test, with no destination file name, no cover and the prepared state.
            worker.save_metadata_editor(source, record, document, edits, None, None, state)
        # The output goes into a subfolder named after the file; the comma unpacks the single match.
        output, = folder.glob(f'*/{source.name}')
        # The title on the saved file must be the edited one.
        self.assertEqual(worker.probe(output)['format']['tags']['title'], 'Edited title')
        # Return the saved file.
        return output

    # Scenario: a file that is already fast start is edited, with the setting on and off. Failure means an edit throws
    # away a layout the person already had.
    def test_metadata_save_keeps_a_fast_start_file_fast_start_even_with_the_setting_off(self):
        # A fast-start source with a reserve.
        source = self.out('edit-fast.mp4')
        # Build it from the tail-index clip.
        mp4_edits.make_fast_start(self.tail, source, mp4_edits.RESERVE_VIDEO)
        # Test with the setting on and off.
        for value in ('1', '0'):
            # Name the setting in a failure, and apply it.
            with self.subTest(setting=value), self.setting(value):
                # Saved file must still be fast start with a reserve.
                self.assert_front_with_reserve(self.metadata_save(source))

    # Scenario: a tail-index file edited with the setting off. Failure means the off switch is ignored by an edit.
    def test_metadata_save_leaves_a_tail_index_file_as_it_is_with_the_setting_off(self):
        # D-122 narrowed D-116: with the setting ON an edit makes the file fast start (tests/test_web_optimised_edits.py).
        source = self.out('edit-tail.mp4')
        # Copy the tail-index clip.
        shutil.copyfile(self.tail, source)
        # Sanity check: it really has its index at the end.
        self.assertFalse(fast(source))
        # Setting off.
        with self.setting('0'):
            # After the save the layout must still be the original.
            self.assertFalse(fast(self.metadata_save(source)))

    # Scenario: an in-place title edit of a tail-index file (setting off) and of a fast-start file. Failure means the edit
    # moves the index, or damages the file when there is no room for the new title.
    def test_a_title_edit_with_the_setting_off_never_changes_the_layout(self):
        # Tail-index file for the first check.
        tail = self.out('title-tail.mp4')
        # Copy it in.
        shutil.copyfile(self.tail, tail)
        # Setting off.
        with self.setting('0'):
            # Edit the titles in place (the revision stamp lets the worker detect outside changes).
            worker.edit_mp4_titles(tail, worker.probe(tail), worker.file_revision(tail))
        # Layout must not change.
        self.assertFalse(fast(tail))
        # Now a fast-start file with a reserve.
        front = self.out('title-front.mp4')
        # Build it.
        mp4_edits.make_fast_start(self.tail, front, mp4_edits.RESERVE_VIDEO)
        # Keep the bytes so a refused edit can be shown to leave the file untouched.
        before = front.read_bytes()
        try:
            # Try the same edit on it.
            worker.edit_mp4_titles(front, worker.probe(front), worker.file_revision(front))
        # ValueError is the worker's way of saying there is no room to edit in place.
        except ValueError:
            # No room in the index: the file is untouched and the app does a full remux instead.
            self.assertEqual(front.read_bytes(), before)
        # Whatever happened, the file is still fast start.
        self.assertTrue(fast(front))

    # The step itself ---------------------------------------------------------------------------------------------
    # Scenario: only 1000 bytes of free space are reported. Failure means a file is rewritten without room, or the
    # person is not told why it was left alone.
    def test_not_enough_room_keeps_the_file_and_says_why(self):
        # Tail-index file.
        target = self.out('room.mp4')
        # Copy it in.
        shutil.copyfile(self.tail, target)
        # Collects the messages.
        said = []
        # Run the step with only 1000 bytes of free space reported.
        result = web_optimised.optimise(target, said.append, free_bytes=1000, setting=True)
        # Result says there was no room.
        self.assertEqual(result, 'no room')
        # The layout is unchanged.
        self.assertFalse(fast(target))
        # The message begins "Not web-optimised: needs" and mentions the free space.
        self.assertTrue(said and said[0].startswith('Not web-optimised: needs ') and 'free' in said[0], said)
        # The file is byte-for-byte the original.
        self.assertEqual(target.read_bytes(), self.tail.read_bytes())

    # Scenario: a fragmented MP4, which make_fast_start refuses. Failure means the job fails, or the refusal is silent.
    def test_a_file_that_cannot_be_rewritten_is_kept_and_the_job_does_not_fail(self):
        # Path of the fragmented file.
        fragmented = self.out('fragmented.mp4')
        # Make a fragmented MP4 (media split into many pieces, which make_fast_start refuses).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c', 'copy',
                  '-movflags', 'frag_keyframe+empty_moov', fragmented)
        # Collects the messages.
        said = []
        # 'kept' means the file stays as it was, with a message.
        self.assertEqual(web_optimised.optimise(fragmented, said.append, setting=True), 'kept')
        # A message was given, starting with the standard words.
        self.assertTrue(said[-1].startswith('Not web-optimised:'), said)

    # Scenario: a file that is already fast start with the reserve. Failure means it is rewritten (modified time changes).
    def test_an_already_web_optimised_file_is_not_rewritten(self):
        # Output path.
        target = self.out('already.mp4')
        # Make it fast start with a reserve first.
        mp4_edits.make_fast_start(self.tail, target, mp4_edits.RESERVE_VIDEO)
        # Modified time in nanoseconds: any rewrite would change it.
        stamp = target.stat().st_mtime_ns
        # The step recognises the file as already done.
        self.assertEqual(web_optimised.optimise(target, setting=True), 'already')
        # The modified time is unchanged: nothing was rewritten.
        self.assertEqual(target.stat().st_mtime_ns, stamp)

    # Scenario: a normal remux. Failure means a temporary hidden work file is left beside the output.
    def test_no_hidden_file_is_left_beside_the_output(self):
        # Output path.
        output = self.out('clean.mp4')
        # Remux with the default setting.
        worker.remux(self.mkv, output, lambda _: None)
        # No hidden temporary file whose name contains web-optimised may remain.
        self.assertEqual([p.name for p in self.folder.glob('.*web-optimised*')], [])

    # MKV ---------------------------------------------------------------------------------------------------------
    # Test helper: runs mkvinfo and checks the file has a seek head (the table of contents of an MKV) naming the Cues
    # (the seek index) and Cues for video track 1. Skips when mkvinfo is missing. Returns the mkvinfo text.
    def cues_named_by_the_seek_head(self, path):
        """A seek head lists the Cues (the first may point on to a second one, as after an in-place tag edit), and the
        Cues hold positions for the video track (track 1)."""
        # Without mkvinfo the check cannot run, so the test is skipped.
        if not shutil.which('mkvinfo'):
            # Skip with a reason.
            self.skipTest('mkvinfo is not installed')
        # -a prints every element, including the Cues, in a readable tree.
        text = media.run(shutil.which('mkvinfo'), '-a', path).decode()
        # The seek head comes before "Segment information" in the file.
        self.assertIn('Seek head', text.split('Segment information')[0])
        # The Cues element must be named in the output.
        self.assertIn('(KaxCues)', text)
        # At least one Cue point is for track 1 (\b stops it matching track 10 and up).
        self.assertRegex(text, r'Cue track: 1\b')
        # Hand the text back for further checks.
        return text

    # Scenario: an MKV written by FFmpeg's remux. Failure means players cannot seek quickly in the MKV.
    def test_ffmpeg_written_mkv_has_a_seek_head_naming_the_cues_and_cues_for_the_video(self):
        # Output path.
        output = self.out('remux.mkv')
        # Remux Matroska to Matroska through FFmpeg.
        worker.remux(self.mkv, output, lambda _: None)
        # Check the seek head and Cues.
        self.cues_named_by_the_seek_head(output)

    # Scenario: an MKV written by mkvmerge's join. Failure means the join output lacks the seek head entry for the Cues.
    def test_a_join_written_by_mkvmerge_has_a_seek_head_naming_the_cues(self):
        # Output path.
        output = self.out('joined.mkv')
        # A second source.
        other = self.out('other.mkv')
        # Copy the second clip into Matroska.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.second, '-map', '0', '-c', 'copy', other)
        # Join the two whole clips with mkvmerge.
        sections_joined([(self.mkv, None, None), (other, None, None)], output)
        # Check the seek head and Cues.
        self.cues_named_by_the_seek_head(output)

    # Apple copy --------------------------------------------------------------------------------------------------
    # Scenario: the Swift helper AppleAudioCopy (copies spatial sound) is run if built. Failure means that path skips
    # the fast start step. Skipped when the helper is not built.
    def test_the_apple_copy_is_web_optimised(self):
        # Where the Swift helper program is: MEEDYA_TEST_APPLE_HELPER (tools/run-all-tests.zsh compiles one in its scratch folder, so no app is touched), else where the build puts it.
        helper = Path(os.environ.get('MEEDYA_TEST_APPLE_HELPER') or ROOT / 'build' / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'AppleAudioCopy')
        # Without the helper the test cannot run.
        if not helper.exists():
            # Skip with a reason.
            self.skipTest('the Swift helper is not built')
        # Output path.
        output = self.out('apple.mov')
        # Point the worker at the built helper.
        with patch.object(worker, 'apple_audio_copy', return_value=str(helper)):
            # Run the Apple copy through the worker.
            worker.copy_spatial_movie(self.base, output, lambda _: None)
        # Index in front, with its reserve.
        self.assert_front_with_reserve(output)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
