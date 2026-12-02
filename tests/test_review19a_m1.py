# Review R19-A, M1: a decoder note about picture order is not a failure to decode.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""FFmpeg printed 'Duplicate POC in a sequence' for an HEVC shape join that began on a hidden lead-in, while decoding
all 159 pictures; the check called it a failure and gave a false reason. The decoder's output is stood in for here, since
the message cannot be made on demand; the real-file case is in test_shape_joins_b6."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

LISTING = '#format: frame checksums\n' + ''.join(f'0, {n}, {n}, 1, 100, abc\n' for n in range(159))


def decoder(stderr, code=0, stdout=LISTING):
    return lambda command, *args, **kwargs: subprocess.CompletedProcess(command, code, stdout=stdout, stderr=stderr)


class DecoderMessages(unittest.TestCase):
    def test_a_repeated_picture_number_passes_only_when_apples_decoder_shows_as_many_pictures(self):
        note = '[hevc @ 0x1] Duplicate POC in a sequence: 4.\n'
        with mock.patch.object(worker.subprocess, 'run', decoder(note)), \
                mock.patch.object(worker, 'packet_counts', return_value=[160]):
            with mock.patch.object(worker, 'apple_picture_count', return_value=159):
                worker.verify_every_picture_decodes(Path('joined.mp4'))
            # R20: FFmpeg did not decode a picture that Apple's decoder shows, so the pictures after it are wrong.
            with mock.patch.object(worker, 'apple_picture_count', return_value=160):
                with self.assertRaisesRegex(ValueError, 'decoded 159 pictures.*shows 160.*Nothing was joined'):
                    worker.verify_every_picture_decodes(Path('joined.mp4'))
            # Without the helper nothing can show that every picture is there.
            with mock.patch.object(worker, 'apple_picture_count', return_value=None):
                with self.assertRaisesRegex(ValueError, 'did not decode every picture.*Nothing was joined'):
                    worker.verify_every_picture_decodes(Path('joined.mp4'))

    def test_an_order_note_alone_still_passes(self):
        with mock.patch.object(worker.subprocess, 'run', decoder('[mov @ 0x1] non monotonically increasing dts\n')):
            worker.verify_every_picture_decodes(Path('joined.mp4'))

    def test_any_other_message_stops_the_join_and_is_worded_as_what_it_is(self):
        with mock.patch.object(worker.subprocess, 'run', decoder('[h264 @ 0x1] error while decoding MB 3 4\n')):
            with self.assertRaisesRegex(ValueError, 'may be damaged.*error while decoding MB.*Nothing was joined'):
                worker.verify_every_picture_decodes(Path('joined.mp4'))

    def test_a_failed_run_or_no_pictures_stops_the_join(self):
        with mock.patch.object(worker.subprocess, 'run', decoder('', code=1, stdout='')):
            with self.assertRaisesRegex(ValueError, 'cannot be decoded.*status 1.*Nothing was joined'):
                worker.verify_every_picture_decodes(Path('joined.mp4'))


if __name__ == '__main__':
    unittest.main()
