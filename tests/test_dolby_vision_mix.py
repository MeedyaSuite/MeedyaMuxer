# Check that joins refuse clips that differ in Dolby Vision (#172 point 2), and the Dolby Vision record reader.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The clips here are descriptions of clips (what FFprobe would say), not media files: the rule looks only at each
clip's Dolby Vision configuration record. The record reader is checked on the byte layout it writes."""
# Path is used to build clip file names.
from pathlib import Path
# sys lets us extend the import path.
import sys
# unittest is the standard test framework.
import unittest
# patch replaces the probe and other worker functions so no real media is needed.
from unittest.mock import patch

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Dolby Vision record builder (record_from_side_data) under test.
import hdr_metadata
# The worker module whose join checks are under test.
import remux_helper as worker


# Builds the dictionary FFprobe would return for one video clip. dolby is None or (profile, level, compatibility ID).
# No real media is read, which keeps the tests fast.
def movie(dolby=None):
    # With Dolby Vision, a side-data entry describing it; without, an empty list.
    side = [{'side_data_type': worker.DOVI_SIDE_DATA, 'dv_profile': dolby[0], 'dv_level': dolby[1],
             'dv_bl_signal_compatibility_id': dolby[2]}] if dolby else []
    # One HEVC video stream carrying that side data at 25 fps, and an empty format section.
    return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'side_data_list': side,
                         'avg_frame_rate': '25/1', 'disposition': {}}], 'format': {}}


# Runs the worker's join input reader on fake clips. movies is a list of probe results, one per clip.
# Returns what read_join_inputs returns; raises ValueError when the clips are refused.
def read(movies):
    # Fake file names clip0.mp4, clip1.mp4 and so on (they are never opened).
    sources = [Path(f'clip{n}.mp4') for n in range(len(movies))]
    # Make the probe return the fake descriptions in order, and switch off the other checks (edits, APAC refusal, progress)
    # so only the Dolby Vision rule is tested.
    with patch.object(worker, 'join_probe', side_effect=movies), patch.object(worker, 'picture_edits',
                                                                              return_value=None), \
            patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
            patch.object(worker, 'progress'):
        # Read the join inputs under those replacements.
        return worker.read_join_inputs(sources)


# Protects the join rule that clips differing in Dolby Vision are refused before anything is written (#172 point 2).
# Failure means a joined file could mix Dolby Vision and plain video, or a refusal would not say why.
class MixedDolbyVisionTests(unittest.TestCase):
    # Scenario: two plain clips, then two identical Dolby Vision clips. Failure means valid joins are refused.
    def test_matching_clips_are_accepted(self):
        # Two plain clips must be accepted (no exception).
        read([movie(), movie()])
        # Two clips with the same profile 8, level 6, compatibility 1 must be accepted.
        read([movie((8, 6, 1)), movie((8, 6, 1))])

    # Scenario: Dolby Vision on one clip only, in either order. Failure means the mix is accepted, or the message does not name both clips and say nothing was joined.
    def test_dolby_vision_beside_a_plain_clip_is_refused_either_way_round(self):
        # Try Dolby Vision first, then second.
        for movies in ([movie((8, 6, 1)), movie()], [movie(), movie((8, 6, 1))]):
            # The message must name clip 1 and clip 2 with their files and say nothing was joined; reading must raise ValueError.
            with self.assertRaisesRegex(ValueError, r'Clip 1 \(clip0.mp4\).*clip 2 \(clip1.mp4\).*nothing was joined'):
                # Run the reader on that pair.
                read(movies)

    # Scenario: profile, level or compatibility ID differs. Failure means unlike clips are joined.
    def test_a_different_profile_level_or_compatibility_id_is_refused(self):
        # Three variants, each differing from (8, 6, 1) in one or more settings.
        for other in ((5, 6, 0), (8, 9, 1), (8, 6, 4)):
            # Reading must raise ValueError mentioning the Dolby Vision profile.
            with self.assertRaisesRegex(ValueError, 'Dolby Vision profile'):
                # Run the reader on the unlike pair.
                read([movie((8, 6, 1)), movie(other)])

    # Scenario: the message states both clips' settings. Failure means the person cannot tell what differs.
    def test_the_reason_names_both_settings(self):
        # Capture the raised error.
        with self.assertRaises(ValueError) as caught:
            # Run with one Dolby Vision clip and one plain clip.
            read([movie((8, 6, 1)), movie()])
        # The Dolby Vision clip's settings are spelled out.
        self.assertIn('is Dolby Vision profile 8, level 6, compatibility ID 1', str(caught.exception))
        # The other clip is said to have none.
        self.assertIn('has no Dolby Vision', str(caught.exception))


# Protects the metadata compression field of the Dolby Vision record: FFprobe may give a word or a number and both must make the same record.
class RecordCompressionTests(unittest.TestCase):
    # Scenario: none, limited and extended as words and as numbers. Failure means the written record differs depending on how FFprobe reported it.
    def test_a_word_or_a_number_gives_the_same_record(self):
        # Common settings for the test record.
        base = {'dv_profile': 8, 'dv_level': 6, 'dv_bl_signal_compatibility_id': 1, 'rpu_present_flag': 1}
        # Each word with its number (0, 1, 2).
        for word, number in (('none', 0), ('limited', 1), ('extended', 2)):
            # The record built from the word must equal the record built from the number.
            self.assertEqual(hdr_metadata.record_from_side_data(dict(base, dv_md_compression=word)),
                             hdr_metadata.record_from_side_data(dict(base, dv_md_compression=number)))
        # With no compression key, the bits 0x0c in byte 4 are zero.
        self.assertEqual(hdr_metadata.record_from_side_data(base)[4] & 0x0c, 0)
        # With 'extended' (2) the bits 0x0c in byte 4 equal 8, which is 2 shifted left by two bits.
        self.assertEqual(hdr_metadata.record_from_side_data(dict(base, dv_md_compression='extended'))[4] & 0x0c, 8)


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
