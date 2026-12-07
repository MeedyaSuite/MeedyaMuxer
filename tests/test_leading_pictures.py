# Joins of files cut at the keyframe of an open group of pictures (#166, #167).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A cut made with stream copy at such a keyframe leaves pictures that need the pictures before the cut. After another
clip they would be decoded against that clip and shown mixed with it. Tests use generated clips; skipped without
FFmpeg with x264 and x265 and MKVToolNix.
"""
# io.StringIO captures printed output so it does not fill the test log.
import io
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# struct reads and packs the binary sizes of MP4 atoms.
import struct
# sys: edits the import search path.
import sys
# tempfile: scratch folders for generated clips.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put tests/ on the path for the shared helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The library module, used here for its MP4 atom (box) reading and writing helpers.
import library_metadata as library
# Helper that finds FFmpeg and generates small test clips.
import media_fixtures as media
# MP4 edit-list (edts) helpers: building and detecting uneven sound.
import mp4_edits
# The main worker module under test.
import remux_helper as worker
# Shared helpers from another test file: make a clip, list decoded pictures, run a command, join sections.
from test_exact_sections import make, pictures, run, sections_joined

# True only when every tool these tests need is present: x265, x264 and mkvmerge.
READY = media.has_encoder('libx265') and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))


# Make a six-second test clip whose groups of pictures are "open" (pictures after a keyframe may refer back to
# pictures before it, the situation these tests are about), with a keyframe each second.
# path: where to write; codec: 'h264' or anything else for HEVC; seed: picture content variant. Returns the path.
def open_gop_clip(path, codec, seed):
    """Six seconds at 30 a second with an open group of pictures and a keyframe each second."""
    # H.264 clip.
    if codec == 'h264':
        return media.make_clip(path, media.H264, seed, seconds=6, open_gop=True, picture_rate=30)
    # Otherwise an HEVC clip with the same settings.
    return media.make_clip(path, media.HEVC, seed, seconds=6, open_gop=True, picture_rate=30)


# Protects joins that use clips cut at an open-GOP keyframe. Such a cut begins with "leading" pictures that need
# earlier pictures that were cut away; joined after another clip they would show a mix of the two clips. A failure
# means the app silently joins damaged pictures or refuses a join that is safe (#166).
@unittest.skipUnless(READY, 'needs FFmpeg with x264 and x265, and MKVToolNix')
class LeadingPictureTests(unittest.TestCase):
    # Build every clip once: per codec a whole clip, a second plain clip, an MP4 cut, an MKV cut and an MKV split.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Clips by codec, then by role.
        cls.clips = {}
        # Make both codecs.
        for codec in ('h264', 'hevc'):
            # The full six-second clip.
            whole = open_gop_clip(cls.folder / f'{codec}.mp4', codec, 0)
            # A different clip (other seed) to put before the cut one.
            plain = open_gop_clip(cls.folder / f'{codec}-other.mp4', codec, 1)
            # Where the MP4 cut goes.
            cut = cls.folder / f'{codec}-cut.mp4'
            # Cut from 2 seconds with stream copy (no re-encoding), which leaves the leading pictures behind.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 2, '-i', whole, '-c', 'copy', cut)
            # Where the MKV cut goes.
            as_mkv = cls.folder / f'{codec}-cut.mkv'
            # The same cut, written as MKV by FFmpeg.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 2, '-i', whole, '-c', 'copy', as_mkv)
            # A whole-clip MKV made with mkvmerge, to split from.
            full = cls.folder / f'{codec}-full.mkv'
            # Remux to MKV quietly.
            run('mkvmerge', '-q', '-o', full, whole)
            # Where the mkvmerge split goes.
            split = cls.folder / f'{codec}-split.mkv'
            # Keep seconds 2 to 6 as a new file (mkvmerge splits at the keyframe).
            run('mkvmerge', '-q', '-o', split, '--split', 'parts:00:00:02-00:00:06', full)
            # Remember every role for the tests; 'other' is a second name for the plain clip.
            cls.clips[codec] = {'plain': plain, 'cut-mp4': cut, 'cut-mkv': as_mkv, 'split': split, 'whole': whole,
                                'other': plain}

    # Try a join that must be refused. clips: the section list; name: output file name. Checks that nothing is left
    # behind (no output, no temporary join folders) and returns the error text for the caller to inspect.
    def refused(self, clips, name):
        # Where the output would have been written.
        output = self.folder / name
        # The helper reports a refusal as AssertionError.
        with self.assertRaises(AssertionError) as caught:
            sections_joined(clips, output)
        # A refused join must not leave a half-written file.
        self.assertFalse(output.exists())
        # Nor leftover working folders.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        # Hand the message back.
        return str(caught.exception)

    # Scenario: put a cut clip second, after a plain clip. A failure means the join is accepted (damaged pictures) or
    # the message does not say which clip, why, and what to do, or it leaks an FFmpeg status code.
    def test_a_cut_clip_used_after_another_is_refused_with_the_reason(self):
        # Both codecs.
        for codec in ('h264', 'hevc'):
            # Both kinds of cut.
            for kind in ('cut-mp4', 'split'):
                # Both output containers.
                for extension in ('mkv', 'mp4'):
                    # One sub-result per combination.
                    with self.subTest(codec=codec, kind=kind, output=extension):
                        # The clips for this codec.
                        clips = self.clips[codec]
                        # Join plain clip then cut clip, expecting a refusal.
                        text = self.refused([(clips['plain'], None, None), (clips[kind], None, None)],
                                            f'out-{codec}-{kind}.{extension}')
                        # The message names the second clip.
                        self.assertIn(f'Clip 2 ({clips[kind].name}) begins with', text)
                        # It gives the way out.
                        self.assertIn('Put this clip first, start it at a later keyframe', text)
                        # No raw FFmpeg exit status in the message.
                        self.assertNotIn('status 234', text)

    # Scenario: use the FFmpeg-made MKV cut, whose early pictures have no usable time. A failure means the join runs
    # and FFmpeg fails with a cryptic status, instead of a plain refusal.
    def test_a_cut_with_pictures_that_have_no_time_is_refused_after_another_clip(self):
        # FFmpeg writes a picture before a cut keyframe to MKV with a time that cannot be used.
        for codec in ('h264', 'hevc'):
            # One sub-result per codec.
            with self.subTest(codec=codec):
                # The clips for this codec.
                clips = self.clips[codec]
                # Join plain then the MKV cut, expecting a refusal.
                text = self.refused([(clips['plain'], None, None), (clips['cut-mkv'], None, None)],
                                    f'out-{codec}-untimed.mkv')
                # The message names clip 2.
                self.assertIn(f'Clip 2 ({clips["cut-mkv"].name}) ', text)
                # Either explanation is acceptable.
                self.assertRegex(text, 'begins with|without a time')
                # No raw FFmpeg exit status.
                self.assertNotIn('status 234', text)

    # Scenario: put the cut clip first. A failure means the join gives wrong pictures; it must either join exactly
    # or refuse with the instruction to use the original file, leaving nothing saved.
    def test_a_first_clip_joins_exactly_or_says_why_not(self):
        # Both codecs.
        for codec in ('h264', 'hevc'):
            # Both cut kinds.
            for kind in ('cut-mp4', 'split'):
                # One sub-result per combination.
                with self.subTest(codec=codec, kind=kind):
                    # The clips for this codec.
                    clips = self.clips[codec]
                    # Output path.
                    output = self.folder / f'out-{codec}-{kind}-first.mkv'
                    # Try the join.
                    try:
                        sections_joined([(clips[kind], None, None), (clips['plain'], None, None)], output)
                    # A refusal is an allowed outcome.
                    except AssertionError as error:
                        # But it must carry the standard advice.
                        self.assertIn('Join the file it was cut from instead. Nothing was saved.', str(error))
                        # And save nothing.
                        self.assertFalse(output.exists())
                        # Skip the exactness check.
                        continue
                    # What the output should contain: both clips' pictures in order.
                    wanted = pictures(clips[kind], 'yuv420p') + pictures(clips['plain'], 'yuv420p')
                    # Compare picture hashes (the second item of each pair).
                    self.assertEqual([h for _, h in pictures(output, 'yuv420p')], [h for _, h in wanted])

    # Scenario: start the cut clip's section at a keyframe of its own (2.05 s) after another clip. A failure means the
    # join drops, repeats or reorders pictures, or wrongly includes the leading pictures.
    def test_a_cut_clip_started_at_a_keyframe_of_its_own_joins_exactly(self):
        # Both codecs.
        for codec in ('h264', 'hevc'):
            # Both cut kinds.
            for kind in ('cut-mp4', 'split'):
                # One sub-result per combination.
                with self.subTest(codec=codec, kind=kind):
                    # The clips for this codec.
                    clips = self.clips[codec]
                    # Output path.
                    later = self.folder / f'out-{codec}-{kind}-later.mkv'
                    # Join plain clip, then the cut clip starting at 2.05 s (times=True asks for timed checks).
                    sections_joined([(clips['plain'], None, None), (clips[kind], '2.05', None)], later, times=True)
                    # Picture hashes of the output.
                    shown = [h for _, h in pictures(later, 'yuv420p')]
                    # Picture hashes of the whole cut clip.
                    own = [h for _, h in pictures(clips[kind], 'yuv420p')]
                    # 180 pictures are the plain clip (6 s at 30 a second); the rest came from the cut clip.
                    used = len(shown) - 180
                    # The section is the end of the clip from a keyframe: nothing before it, no leading picture.
                    self.assertTrue(0 < used < len(own), used)
                    # Picture hashes of the plain clip.
                    plain = [h for _, h in pictures(clips['plain'], 'yuv420p')]
                    # HEVC from the middle of a clip can show the pictures at the join in another order (#72), so
                    # all pictures are compared as a set there, and exactly for H.264.
                    self.assertEqual(sorted(shown), sorted(plain + own[len(own) - used:]))
                    # H.264 must also be in the exact order.
                    if codec == 'h264':
                        self.assertEqual(shown, plain + own[len(own) - used:])

    # Scenario: run the pre-join check on a job that would be refused. A failure means the check passes a join that
    # the real join refuses, or it fails without the same explanation.
    def test_the_join_check_says_so_too(self):
        # H.264 clips.
        clips = self.clips['h264']
        # A job description as the app sends it: sources, destination and one empty trim per source.
        job = {'sources': [str(clips['plain']), str(clips['cut-mp4'])], 'destination': str(self.folder / 'x.mkv'),
               'trims': [{}, {}]}
        # Stand-ins: a fake run log, no log closing, a recorder for the failure report, silenced output, and the
        # check ends with SystemExit, which the test expects.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed, \
                patch('sys.stdout', new_callable=io.StringIO), self.assertRaises(SystemExit):
            # Run the check.
            worker.run_join_check(job)
        # The reported reason must be the open-GOP explanation.
        self.assertIn('begins with', str(failed.call_args[0][1]))

    # Scenario: remux (not join) a cut clip to MP4. A failure means the leading pictures were removed or added, so
    # the picture count changed from the source.
    def test_a_remux_of_such_a_clip_is_as_before(self):
        # Both cut kinds.
        for kind in ('cut-mp4', 'split'):
            # H.264 clips.
            clips = self.clips['h264']
            # Output path.
            output = self.folder / f'remux-{kind}.mp4'
            # Silence output; the lambda ignores progress.
            with patch('sys.stdout', new_callable=io.StringIO):
                worker.remux(clips[kind], output, lambda _: None)
            # Same number of pictures in and out.
            self.assertEqual(len(pictures(output, 'yuv420p')), len(pictures(clips[kind], 'yuv420p')))

    # Scenario: start a section at keyframe 61 (second 2) of the whole clip, joined after another clip. A failure
    # means leading pictures slipped in or pictures changed order (HEVC only as a set, see #72).
    def test_a_section_from_the_middle_of_a_clip_leaves_no_leading_pictures_or_wrong_order(self):
        # Keyframe starts, whole or after another clip, in MKV and MP4. H.264 must match the source exactly;
        # HEVC after another clip shows the pictures around the join in another order in FFmpeg (#72), so its
        # pictures are compared as a set.
        for codec in ('h264', 'hevc'):
            # Clips for this codec.
            clips = self.clips[codec]
            # Both output containers.
            for extension in ('mkv', 'mp4'):
                # One sub-result per combination.
                with self.subTest(codec=codec, output=extension):
                    # Output path.
                    output = self.folder / f'{codec}-middle.{extension}'
                    # Join the plain clip, then the whole clip from picture 61.
                    sections_joined([(clips['plain'], None, None), (clips['whole'], 61, None)], output)
                    # Hashes of what came out.
                    got = [h for _, h in pictures(output, 'yuv420p')]
                    # Hashes expected: all of plain, then the whole clip minus its first 60 pictures.
                    wanted = [h for _, h in pictures(clips['plain'], 'yuv420p')
                              + pictures(clips['whole'], 'yuv420p')[60:]]
                    # Same count.
                    self.assertEqual(len(got), len(wanted))
                    # Same pictures regardless of order.
                    self.assertEqual(sorted(got), sorted(wanted))
                    # H.264 must also match in order.
                    if codec == 'h264':
                        self.assertEqual(got, wanted)


# Protects the handling of PCM (uncompressed) sound that plays in several stretches with gaps (#167): neither MKV
# nor MP4/MOV can take it, and each refusal must not send people to the other container. Skipped without x264.
@unittest.skipUnless(media.has_encoder('libx264'), 'needs FFmpeg with x264')
class PcmStretchTests(unittest.TestCase):
    """#167: PCM sound that plays several stretches with gaps. Neither MKV nor MP4 and MOV take it, and the messages
    must not send the user from one to the other.
    """

    # Scenario: hand-edit a MOV so its sound track has three stretches, then try to remux to MOV and MKV. A failure
    # means a message suggests the other container (which would also fail) or no error is raised.
    def test_no_message_points_to_the_other_container(self):
        # Scratch folder that is deleted at the end.
        with tempfile.TemporaryDirectory() as held:
            # The source MOV.
            source = Path(held) / 'stretched.mov'
            # Make a clip with PCM sound and no B-frames.
            media.make_clip(source, media.H264, 0, codec='pcm', b_frames=0)
            # All bytes, so the movie box can be rewritten.
            data = source.read_bytes()
            # The moov atom starts 4 bytes before its name (the size field comes first).
            at = data.rfind(b'moov') - 4
            # The atom must be the last thing in the file (">I" is a big-endian 32-bit size).
            self.assertEqual(at + struct.unpack_from('>I', data, at)[0], len(data))

            # Rebuild the contents of the movie box with an edit list on the sound track.
            def rebuilt(payload):
                # Bytes collected so far.
                result = b''
                # Walk each atom inside moov as (type, body).
                for kind, body in library.atoms(payload):
                    # Only the sound track ('soun' handler) is changed.
                    if kind == b'trak' and b'soun' in body:
                        # An edit list with three segments (duration, start): gaps between them make three stretches.
                        edits = mp4_edits._edit_box([(1000, 0), (1000, 96000), (1000, 144000)])
                        # Rebuild the track: drop any old edts and add the new one right after tkhd.
                        body = b''.join(library.box(name, part) + (edits if name == b'tkhd' else b'')
                                        for name, part in library.atoms(body) if name != b'edts')
                    # Wrap the (possibly changed) body back into an atom.
                    result += library.box(kind, body)
                # Return the new contents.
                return result

            # Write the file with the original data before moov, then the rebuilt moov.
            source.write_bytes(data[:at] + library.box(b'moov', rebuilt(data[at + 8:])))
            # Confirm the edit took: exactly one track reports three stretches.
            self.assertEqual([track['stretches'] for track in mp4_edits.uneven_tracks(source)], [3])
            # For each output type, the wording its message must contain.
            for extension, words in (('.mov', 'cannot yet copy into MP4, MOV or MKV'),
                                     ('.mkv', 'into MP4 or MOV either')):
                # Expect either error type (the with-statement takes two context managers).
                with self.subTest(extension), self.assertRaises((RuntimeError, ValueError)) as caught:
                    # Silence printed output.
                    with patch('sys.stdout', new_callable=io.StringIO):
                        # The remux must raise.
                        worker.remux(source, Path(held) / f'out{extension}', lambda _: None)
                # The message has the expected wording.
                self.assertIn(words, str(caught.exception))
                # It must not tell people to choose MKV.
                self.assertNotIn('Choose MKV output', str(caught.exception))
                # Nor to choose MP4 or MOV.
                self.assertNotIn('Choose MP4 or MOV', str(caught.exception))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()


# NOTE: this class sits after the main-guard above, so running this file directly (python test_leading_pictures.py)
# never runs it; discovery (unittest discover) does run it because the whole module is imported.
# Protects the wording rule for join failures: a failure is blamed on clip 1's left-over pictures only when the
# exact-start methods are not in use. A failure means errors are misleadingly reworded or not reworded at all (#169).
class ExplanationTests(unittest.TestCase):
    """Which failures are put down to clip 1's left-over pictures (#169 point 1). No media is needed."""

    # Raise `error` inside the explained_by_leading context so the context can decide whether to reword it.
    # leaving: clips with left-over pictures; methods: how each clip is being joined.
    def failing(self, error, leaving, methods):
        # The context manager may convert the exception into CannotJoin.
        with worker.explained_by_leading(leaving, methods):
            # Raise inside the block so the manager sees it.
            raise error

    # Scenario: clip 1 has left-over pictures and every method is the plain keyframe method. A failure means the
    # generic error is not turned into the helpful message.
    def test_a_failure_is_explained_when_exact_starts_are_not_in_use(self):
        # CannotJoin is the expected reworded error.
        with self.assertRaises(worker.CannotJoin) as caught:
            self.failing(RuntimeError('boom'), [Path('one.mkv')], ['keyframe', 'keyframe'])
        # The message names clip 1 and its cause.
        self.assertIn('Clip 1 (one.mkv) begins with pictures that a cut left behind', str(caught.exception))

    # Scenario: a second clip uses an exact-start method. A failure means the error is reworded, which would hide the
    # real cause from the retry logic that expects the original error.
    def test_a_failure_with_exact_starts_in_use_reaches_the_retry_unchanged(self):
        # Every exact method the worker knows.
        for method in worker.EXACT_METHODS:
            # One sub-result per method.
            with self.subTest(method=method):
                # The original error object.
                error = RuntimeError('boom')
                # It must come out as a RuntimeError.
                with self.assertRaises(RuntimeError) as caught:
                    self.failing(error, [Path('one.mkv')], ['keyframe', method])
                # And be the very same object, not a copy.
                self.assertIs(caught.exception, error)

    # Scenario: an ExactJoinFailed error passes through. A failure means a failed exactness check is hidden behind
    # the left-over-pictures explanation.
    def test_a_failed_exact_join_is_never_reworded(self):
        # An error from the exactness check.
        error = worker.ExactJoinFailed('check failed')
        # It must stay an ExactJoinFailed.
        with self.assertRaises(worker.ExactJoinFailed):
            self.failing(error, [Path('one.mkv')], ['keyframe'])

    # Scenario: no clip leaves pictures behind. A failure means the left-over-pictures explanation is given when
    # it cannot apply.
    def test_nothing_is_blamed_when_no_picture_was_left_behind(self):
        # The original error must pass through.
        with self.assertRaises(RuntimeError) as caught:
            self.failing(RuntimeError('boom'), [], ['keyframe'])
        # It must not have become CannotJoin.
        self.assertNotIsInstance(caught.exception, worker.CannotJoin)
