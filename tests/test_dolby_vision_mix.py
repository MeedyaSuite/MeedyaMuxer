# Check that joins refuse clips that differ in Dolby Vision (#172 point 2), and the Dolby Vision record reader.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The clips here are descriptions of clips (what FFprobe would say), not media files: the rule looks only at each
clip's Dolby Vision configuration record. The record reader is checked on the byte layout it writes."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import hdr_metadata
import remux_helper as worker


def movie(dolby=None):
    side = [{'side_data_type': worker.DOVI_SIDE_DATA, 'dv_profile': dolby[0], 'dv_level': dolby[1],
             'dv_bl_signal_compatibility_id': dolby[2]}] if dolby else []
    return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'side_data_list': side,
                         'avg_frame_rate': '25/1', 'disposition': {}}], 'format': {}}


def read(movies):
    sources = [Path(f'clip{n}.mp4') for n in range(len(movies))]
    with patch.object(worker, 'join_probe', side_effect=movies), patch.object(worker, 'picture_edits',
                                                                              return_value=None), \
            patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
            patch.object(worker, 'progress'):
        return worker.read_join_inputs(sources)


class MixedDolbyVisionTests(unittest.TestCase):
    def test_matching_clips_are_accepted(self):
        read([movie(), movie()])
        read([movie((8, 6, 1)), movie((8, 6, 1))])

    def test_dolby_vision_beside_a_plain_clip_is_refused_either_way_round(self):
        for movies in ([movie((8, 6, 1)), movie()], [movie(), movie((8, 6, 1))]):
            with self.assertRaisesRegex(ValueError, r'Clip 1 \(clip0.mp4\).*clip 2 \(clip1.mp4\).*nothing was joined'):
                read(movies)

    def test_a_different_profile_level_or_compatibility_id_is_refused(self):
        for other in ((5, 6, 0), (8, 9, 1), (8, 6, 4)):
            with self.assertRaisesRegex(ValueError, 'Dolby Vision profile'):
                read([movie((8, 6, 1)), movie(other)])

    def test_the_reason_names_both_settings(self):
        with self.assertRaises(ValueError) as caught:
            read([movie((8, 6, 1)), movie()])
        self.assertIn('is Dolby Vision profile 8, level 6, compatibility ID 1', str(caught.exception))
        self.assertIn('has no Dolby Vision', str(caught.exception))


class RecordCompressionTests(unittest.TestCase):
    def test_a_word_or_a_number_gives_the_same_record(self):
        base = {'dv_profile': 8, 'dv_level': 6, 'dv_bl_signal_compatibility_id': 1, 'rpu_present_flag': 1}
        for word, number in (('none', 0), ('limited', 1), ('extended', 2)):
            self.assertEqual(hdr_metadata.record_from_side_data(dict(base, dv_md_compression=word)),
                             hdr_metadata.record_from_side_data(dict(base, dv_md_compression=number)))
        self.assertEqual(hdr_metadata.record_from_side_data(base)[4] & 0x0c, 0)
        self.assertEqual(hdr_metadata.record_from_side_data(dict(base, dv_md_compression='extended'))[4] & 0x0c, 8)


if __name__ == '__main__':
    unittest.main()
