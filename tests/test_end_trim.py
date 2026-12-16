# A remux into MP4 or MOV keeps the end trim of a sound track, or says that it could not (#365, D-201).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg's MP4 writer drops the end trim (end padding) of AC-3 sound in a stream copy, on FFmpeg 9.0.2 and 9.1 alike.
FFmpeg 9.1's own AC-3 encoder now marks one at the end of every track, so this became common. The remux writes the
source's edit list for such a track back into the copy and checks it, or says in the Run Log that it could not."""
# contextlib.redirect_stdout captures what the worker prints; io.StringIO is the in-memory sink for it.
import contextlib
# io.StringIO is the in-memory buffer that holds what the worker prints.
import io
# Path builds the file names passed to the worker.
from pathlib import Path
# sys.path is extended below.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the standard test framework.
import unittest
# patch replaces worker functions for the length of a with-block.
from unittest.mock import patch

# Put the tests folder and src/ first on the import path so the two modules below can be found without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Also put src/ on the import path, so remux_helper is found.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# media_fixtures makes small test clips with FFmpeg; remux_helper is the worker whose behaviour is tested.
import media_fixtures as media
# The worker whose end-trim behaviour is tested.
import remux_helper as worker


# Counts the audio samples a player would actually decode from one sound track, so two files can be compared by what
# plays rather than by how the container is laid out. Input: file path and audio stream number. Output: integer sample
# count. It runs ffprobe, so it needs the FFmpeg tools; a trailing trim shows up as fewer frames/samples counted.
def played_samples(path, number=0):
    # Derive the ffprobe path from the ffmpeg path, decode-count every frame of audio stream a:N and print nb_samples as CSV.
    text = media.run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-count_frames', '-select_streams',
                     f'a:{number}', '-show_entries', 'frame=nb_samples', '-of', 'csv', path).decode()
    # Each CSV line is "frame,<samples>"; add up the second field of every frame line.
    return sum(int(line.split(',')[1]) for line in text.splitlines() if line.startswith('frame,'))


# A made-up ffprobe description of one AC-3 sound track (stream 1), as the worker would see it.
AC3 = {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3', 'sample_rate': '48000'}
# The plan the remux made: a video stream and the AC-3 stream, with no extra mapping or option (the two None fields).
PLANNED = [({'index': 0, 'codec_type': 'video'}, None, None), (AC3, None, None)]


# Protects the decision logic of restore_end_trims with invented padding numbers and no media tools. It guards the rule
# in #365/D-201: when the copy lost an AC-3 end trim write it back and verify it, say so when that is impossible, and
# never stop the remux merely because a file could not be examined. A failure means end trims are silently lost, or a
# harmless remux is refused.
class DecisionTests(unittest.TestCase):
    """restore_end_trim with made-up paddings: no media tools."""

    # Test helper (not a test): runs restore_end_trims with fake last_end_padding values for the source and the copy.
    # Inputs: source name, padding before (source) and after (copy), and an optional side effect for the carry step.
    # Returns the messages said, plus the mocks for carrying and verifying so tests can ask whether they were called.
    def run_it(self, source, before, after, carried=None):
        # Collects the Run Log lines the function would print.
        said = []
        # Fake padding per file name stem: "source" gives the source value, "copy" the copy value.
        paddings = {'source': before, 'copy': after}
        # Replace the four real helpers with fakes (a lambda for lookups, mocks for the two that would touch files).
        with patch.object(worker, 'last_end_padding', lambda path, index: ('ac3', paddings[Path(path).stem])), \
                patch.object(worker, 'carry_hidden_pictures', side_effect=carried) as carry, \
                patch.object(worker, 'verify_hidden_pictures') as verify, \
                patch.object(worker, 'track_ids_of', lambda path, mapping: {1: 1}):
            # Call the real function with the fake files; said.append is the "say" callback.
            worker.restore_end_trims(Path(f'{source}'), Path('copy.mp4'), PLANNED, said.append)
        # Hand back what happened for the caller's assertions.
        return said, carry, verify

    # Scenario: source and copy both have padding 1280. Failure means a copy that lost nothing is still touched or announced.
    def test_nothing_lost_is_nothing_said_or_changed(self):
        # Equal paddings before and after.
        said, carry, verify = self.run_it('source.mp4', 1280, 1280)
        # No Run Log line.
        self.assertEqual(said, [])
        # And no edit list was rewritten, so nothing was checked afterwards either.
        carry.assert_not_called()
        verify.assert_not_called()

    # Scenario: source track is AC-3 but the copy's track is AAC. Failure means the fix is applied to a track it does not suit.
    def test_a_track_of_another_codec_in_the_copy_is_left_alone(self):
        # Collects Run Log lines.
        said = []
        # The fake returns ac3/1280 for the source and aac/0 for the copy (a different codec).
        with patch.object(worker, 'last_end_padding',
                          lambda path, index: (('ac3', 1280) if Path(path).stem == 'source' else ('aac', 0))), \
                patch.object(worker, 'carry_hidden_pictures') as carry:
            # Run the real function.
            worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, said.append)
        # Nothing is said and nothing is carried: codecs differ so the paddings are not comparable.
        self.assertEqual(said, [])
        # The carry-over step must never have been called.
        carry.assert_not_called()

    # Scenario: the padding lookup itself raises (ffprobe failing). Failure means a probe problem would abort a whole remux.
    def test_a_file_that_cannot_be_looked_at_does_not_stop_the_remux(self):
        # Collects Run Log lines.
        said = []
        # Every lookup raises RuntimeError like a failed ffprobe run.
        with patch.object(worker, 'last_end_padding', side_effect=RuntimeError('ffprobe exited')):
            # The call must return normally (the exception is swallowed inside).
            worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, said.append)
        # And it stays quiet.
        self.assertEqual(said, [])

    # Scenario: MP4 source with padding 1280, copy with 0. Failure means the lost trim is not restored, not verified, or not reported.
    def test_a_lost_end_trim_of_an_mp4_source_is_written_back_and_checked(self):
        # Source 1280 samples of end padding, copy 0.
        said, carry, verify = self.run_it('source.mp4', 1280, 0)
        # The edit list was carried across exactly once.
        carry.assert_called_once()
        # The third argument is the track-id mapping the fake produced.
        self.assertEqual(carry.call_args.args[2], {1: 1})
        # The result was then verified once.
        verify.assert_called_once()
        # 1280 samples at 48 kHz is 26.7 ms, said as "about 27 ms".
        self.assertIn('1280 samples, about 27 ms', said[0])
        # The message states that the repair was checked.
        self.assertIn('written back and checked', said[0])

    # Scenario: the source is .mkv, which has no MP4 edit list to copy. Failure means non-MP4 sources are probed or changed.
    def test_a_source_that_is_not_mp4_is_not_examined_at_all(self):
        # Same padding difference as before, but a Matroska source name.
        said, carry, verify = self.run_it('source.mkv', 1280, 0)
        # Nothing said.
        self.assertEqual(said, [])
        # Nothing carried, and nothing checked afterwards.
        carry.assert_not_called()
        verify.assert_not_called()

    # Scenario: the carry step raises NotCarried. Failure means a hard refusal, or silence, instead of an honest warning.
    def test_an_edit_list_that_cannot_be_carried_is_reported_not_refused(self):
        # A stand-in for the carry step that always refuses.
        def refuse(*arguments):
            # NotCarried is the worker's own "could not write it back" error.
            raise worker.NotCarried('nope')
        # Run with that side effect.
        said, _, verify = self.run_it('source.mp4', 1280, 0, refuse)
        # The Run Log says it could not be written back.
        self.assertIn('could not be written back', said[0])
        # And no verification is attempted for something that was not written.
        verify.assert_not_called()

    # Scenario: carrying works but the verification raises. Failure means a wrong edit list could ship without stopping the job.
    def test_a_failed_check_of_the_written_edit_list_stops_the_job(self):
        # Fakes: padding 1280 for the source and 0 for the copy, a quiet carry, a track map, and a verify that fails.
        with patch.object(worker, 'last_end_padding', lambda path, index: ('ac3', 1280 if Path(path).stem == 'source' else 0)), \
                patch.object(worker, 'carry_hidden_pictures'), patch.object(worker, 'track_ids_of', lambda *a: {1: 1}), \
                patch.object(worker, 'verify_hidden_pictures', side_effect=RuntimeError('does not match')):
            # The RuntimeError must propagate out (the job stops) with its message intact.
            with self.assertRaisesRegex(RuntimeError, 'does not match'):
                # Run the restore; the verification stub raises, and the error must come out unchanged.
                worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, lambda text: None)


# Protects the real end-to-end result with FFmpeg: the remuxed AC-3 track must play exactly as many samples as the source
# and carry identical decoded audio. Skipped when FFmpeg with x264 is missing. A failure means the end trim is really lost.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
class RemuxTests(unittest.TestCase):
    # Scenario: three clips whose sound is as long as, just short of, or much shorter than the video, remuxed to MP4 and MOV.
    # A failure means sample counts differ, the fix was not announced on FFmpeg 9.1, or the decoded audio differs.
    def test_a_remuxed_ac3_track_plays_exactly_what_the_source_plays(self):
        # Temporary folder, deleted when the block ends.
        with tempfile.TemporaryDirectory() as folder:
            # Resolve symlinks so path comparisons are reliable (macOS /var is a link to /private/var).
            folder = Path(folder).resolve()
            # Sound length in seconds: equal to the video, 10 ms short, and 1.5 s short.
            for seconds in (4, 3.99, 2.5):
                # subTest reports each length separately instead of stopping at the first failure.
                with self.subTest(seconds=seconds):
                    # Build a 4 s H.264 clip with AC-3 sound of the chosen length.
                    source = media.make_clip(folder / f'ac3-{seconds}.mp4', media.H264, 3, seconds=4, codec='ac3',
                                             sound_seconds=seconds)
                    # Both target containers use the same MP4-family writer.
                    for extension in ('.mp4', '.mov'):
                        # Output path for this length and container.
                        output = folder / f'out-{seconds}{extension}'
                        # Capture the worker's Run Log lines.
                        said = io.StringIO()
                        # Redirect print output into the buffer while remuxing.
                        with contextlib.redirect_stdout(said):
                            # Remux while print output goes into the buffer.
                            worker.remux(source, output, lambda text: print(text))
                        # Same number of played samples; the log text is shown if it differs.
                        self.assertEqual(played_samples(output), played_samples(source), said.getvalue())
                        # Only FFmpeg 9.1 or newer marks the end trim, so only then is the repair message required.
                        if media.ffmpeg_version() and media.ffmpeg_version() >= (9, 1):
                            # 9.1's AC-3 encoder marks an end trim, which FFmpeg's copy drops: it must have been said.
                            self.assertIn('written back and checked', said.getvalue())
                        # Decode both files' audio to an MD5 hash: equal hashes mean sample-for-sample identical sound.
                        self.assertEqual(
                            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', output, '-map', '0:a', '-f', 'md5', '-'),
                            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', source, '-map', '0:a', '-f', 'md5', '-'))


# Allow running this file directly with python3.
if __name__ == '__main__':
    # unittest.main runs the classes above.
    unittest.main()
