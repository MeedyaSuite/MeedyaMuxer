# Review R19-A, M1: a decoder note about picture order is not a failure to decode.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects verify_every_picture_decodes in the worker. After an HEVC join the worker decodes the whole file
# with FFmpeg to be sure every picture can be read. FFmpeg may print harmless notes about picture order; these tests
# fix which messages are ignored, which stop the join, and how the wording of the stop explains the real reason.
"""FFmpeg printed 'Duplicate POC in a sequence' for an HEVC shape join that began on a hidden lead-in, while decoding
all 159 pictures; the check called it a failure and gave a false reason. The decoder's output is stood in for here, since
the message cannot be made on demand; the real-file case is in test_shape_joins_b6."""
# Path gives object-style file paths.
from pathlib import Path
# subprocess.CompletedProcess is the result type the fake decoder returns.
import subprocess
# sys is used to extend the import path.
import sys
# unittest is the standard test framework.
import unittest
# mock replaces the real ffmpeg run with a fake one.
from unittest import mock

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker module under test.
import remux_helper as worker

# A fake FFmpeg "framemd5" listing: a header line, then one line for each of 159 pictures (stream, time, time, duration, size, checksum).
LISTING = '#format: frame checksums\n' + ''.join(f'0, {n}, {n}, 1, 100, abc\n' for n in range(159))


# Builds a stand-in for subprocess.run that ignores the command it is given and returns a fixed result: exit code
# `code`, the given standard output (a picture listing by default) and the given standard error (the decoder's notes).
def decoder(stderr, code=0, stdout=LISTING):
    # A lambda accepting any arguments, as the real subprocess.run does, and returning a completed-process object.
    return lambda command, *args, **kwargs: subprocess.CompletedProcess(command, code, stdout=stdout, stderr=stderr)


# Class: protects the decision table of verify_every_picture_decodes: which decoder messages are allowed, which stop the
# join, and what the stop says. A failure would either reject good joins (false alarm) or accept joins with missing pictures.
class DecoderMessages(unittest.TestCase):
    # Scenario: FFmpeg decodes 159 pictures and notes a repeated picture-order number (POC); the file has 160 packets.
    # Expects a pass only when Apple's decoder also shows 159; a count of 160 (FFmpeg missed one) or no count at all
    # (no helper) must stop the join with a message. A failure means a missing picture could go unnoticed or a good
    # join be refused.
    def test_a_repeated_picture_number_passes_only_when_apples_decoder_shows_as_many_pictures(self):
        # The decoder's note text for a repeated picture-order number.
        note = '[hevc @ 0x1] Duplicate POC in a sequence: 4.\n'
        # Fake the FFmpeg run and say the file holds 160 packets. The backslash line continues the with-statement.
        with mock.patch.object(worker.subprocess, 'run', decoder(note)), \
                mock.patch.object(worker, 'packet_counts', return_value=[160]):
            # Apple's decoder shows 159, the same as FFmpeg decoded: the note is only about order, so it passes.
            with mock.patch.object(worker, 'apple_picture_count', return_value=159):
                # No exception means pass.
                worker.verify_every_picture_decodes(Path('joined.mp4'))
            # R20: FFmpeg did not decode a picture that Apple's decoder shows, so the pictures after it are wrong.
            with mock.patch.object(worker, 'apple_picture_count', return_value=160):
                # The message says 159 decoded, Apple shows 160 and nothing was joined (regex with .* between parts).
                with self.assertRaisesRegex(ValueError, 'decoded 159 pictures.*shows 160.*Nothing was joined'):
                    # Run the check.
                    worker.verify_every_picture_decodes(Path('joined.mp4'))
            # Without the helper nothing can show that every picture is there.
            with mock.patch.object(worker, 'apple_picture_count', return_value=None):
                # Without a count the worker can only say it did not decode every picture.
                with self.assertRaisesRegex(ValueError, 'did not decode every picture.*Nothing was joined'):
                    # Run the check.
                    worker.verify_every_picture_decodes(Path('joined.mp4'))

    # Scenario: the only message is "non monotonically increasing dts" (a time-order note). Expects a pass. A failure
    # means a harmless timing note blocks good joins.
    def test_an_order_note_alone_still_passes(self):
        # Fake FFmpeg printing only the order note.
        with mock.patch.object(worker.subprocess, 'run', decoder('[mov @ 0x1] non monotonically increasing dts\n')):
            # No exception means pass.
            worker.verify_every_picture_decodes(Path('joined.mp4'))

    # Scenario: a real decoding error message from the H.264 decoder. Expects the join to stop and the text to say the
    # file may be damaged, quote the decoder's words and say nothing was joined. A failure means damage is ignored
    # or described with a false reason.
    def test_any_other_message_stops_the_join_and_is_worded_as_what_it_is(self):
        # Fake FFmpeg printing a macroblock decoding error.
        with mock.patch.object(worker.subprocess, 'run', decoder('[h264 @ 0x1] error while decoding MB 3 4\n')):
            # The three parts of the message must appear in order.
            with self.assertRaisesRegex(ValueError, 'may be damaged.*error while decoding MB.*Nothing was joined'):
                # Run the check.
                worker.verify_every_picture_decodes(Path('joined.mp4'))

    # Scenario: FFmpeg exits with status 1 and prints no pictures. Expects a "cannot be decoded" stop mentioning the
    # status. A failure means a crashed or empty decode counts as success.
    def test_a_failed_run_or_no_pictures_stops_the_join(self):
        # Fake FFmpeg: exit code 1, empty output.
        with mock.patch.object(worker.subprocess, 'run', decoder('', code=1, stdout='')):
            # The message names the status code.
            with self.assertRaisesRegex(ValueError, 'cannot be decoded.*status 1.*Nothing was joined'):
                # Run the check.
                worker.verify_every_picture_decodes(Path('joined.mp4'))


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
