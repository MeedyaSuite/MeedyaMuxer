# Tests for #440 item A14: a dual-mono AC-3 frame must still give its copyright and original-bitstream flags.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
#
# Purpose: dual-mono (audio coding mode 0) carries a second set of fields before the copyright flag. D-044 says no flag
# is lost on conversion, so both flags must be read, with and without the optional second-channel fields.

"""Hand-built AC-3 frame headers, read with dolby_settings."""
from pathlib import Path  # Builds file paths.
import sys  # Adds the source folder to the import path.
import unittest  # The test framework.

# The worker's source folder is not a package, so it goes on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import remux_helper as worker  # The worker.


# frame: builds an AC-3 header from the bits that follow the audio coding mode (bit 51 on), padded to 16 bytes.
def frame(tail):
    # Sync word, CRC, rate and size code, bit stream id 8, service type 0, then audio coding mode 0.
    bits = '0000101101110111' + '0' * 16 + '00000000' + '01000' + '000' + '000' + tail
    # Pad to 128 bits and convert to bytes.
    return int(bits.ljust(128, '0'), 2).to_bytes(16, 'big')


# Test class: dual-mono AC-3 header reading.
class DualMono(unittest.TestCase):
    # Plain dual mono: no optional fields; copyright 1 and original 0 must be read.
    def test_plain(self):
        # lfe 0, dialnorm 27, no compr, no langcod, no audprodi, dialnorm2 20, three absent flags, copyright 1, original 0.
        found = worker.dolby_settings(frame('0' + '11011' + '000' + '10100' + '000' + '10'), 'ac3')
        # Both flags are read.
        self.assertEqual((found.get('copyright'), found.get('original')), (1, 0))

    # Dual mono with every optional field present in both channels.
    def test_all_optional_fields(self):
        # First channel: compr, langcod, audprodi present.
        first = '0' + '11011' + '1' + '0' * 8 + '1' + '0' * 8 + '1' + '00000' + '00'
        # Second channel: the same, then copyright 0 and original 1.
        second = '10100' + '1' + '0' * 8 + '1' + '0' * 8 + '1' + '00000' + '00'
        # Read it.
        found = worker.dolby_settings(frame(first + second + '01'), 'ac3')
        # Both flags are read.
        self.assertEqual((found.get('copyright'), found.get('original')), (0, 1))


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
