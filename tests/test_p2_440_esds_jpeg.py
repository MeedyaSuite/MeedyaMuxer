# A JPEG chapter-picture track written by FFmpeg is recognised whatever its track number is (#440, A2).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The `esds` box starts with an ES_ID, the track number FFmpeg writes. A track number of 4 holds a byte 0x04, which an old
search for the first 0x04 mistook for the start of the decoder description."""
# struct builds the box bytes.
import struct
# sys and Path put the worker sources on the import path.
import sys
# unittest is the standard test framework.
import unittest
# Path builds the file location of src/.
from pathlib import Path

# Folder of the app's Python sources.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test.
import chapter_mp4


# Builds an 'mp4v' sample description whose esds uses the given ES_ID and object type, in FFmpeg's long length form.
def entry(es_id, object_type):
    # ES descriptor (tag 3) with the ES_ID and flags 0, then the decoder config descriptor (tag 4) with the object type.
    descriptor = (b'\x03\x80\x80\x80\x1b' + struct.pack('>HB', es_id, 0) + b'\x04\x80\x80\x80\x0d' + bytes([object_type, 0x11])
                  + bytes(11) + b'\x06\x80\x80\x80\x01\x02')
    # The esds full box.
    esds = struct.pack('>I4sI', 12 + len(descriptor), b'esds', 0) + descriptor
    # Some visual-entry bytes in front, then the box.
    head = bytes(78)
    # Prefix the sample entry with its size and the 'mp4v' code, then the padding and the esds box.
    return struct.pack('>I4s', 8 + len(head) + len(esds), b'mp4v') + head + esds


# Test class: the JPEG check on an esds box, whatever the track number.
class EsdsJpeg(unittest.TestCase):
    # Scenario: ES_ID 1, 4 and 0x0400 with object type JPEG. Expectation: all True. A failure means track 4 is refused.
    def test_the_track_number_does_not_change_the_answer(self):
        # Each ES_ID in turn.
        for es_id in (1, 4, 0x0400, 0x0004):
            # subTest reports each ES_ID separately if one fails.
            with self.subTest(es_id=es_id):
                # Object type 0x6C is JPEG in the MPEG-4 systems tables; every ES_ID must still be recognised as JPEG.
                self.assertTrue(chapter_mp4._esds_is_jpeg(entry(es_id, 0x6C)))

    # Scenario: a non-JPEG object type with ES_ID 4. Expectation: False.
    def test_another_codec_is_still_refused(self):
        # Object type 0x20 is not JPEG, so a track number of 4 must not make it pass.
        self.assertFalse(chapter_mp4._esds_is_jpeg(entry(4, 0x20)))

    # Scenario: our own writer's entry. Expectation: True.
    def test_our_own_entry_is_read(self):
        # The writer's own image entry (64 by 64, not 'wide') must read back as JPEG.
        self.assertTrue(chapter_mp4._esds_is_jpeg(chapter_mp4.image_sample_entry(64, 64, False)))


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
