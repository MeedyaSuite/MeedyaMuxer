# A Dolby Vision 7 file whose second layer is a separate video track is not changed to 8.1 (D-437, refines D-429).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure rule tests need no media. The file tests use the real tools and the two-track files made in the scratch folder named by the
environment variable MEEDYA_P7_SCRATCH (skipped when it is not set or the files are missing)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import remux_helper as worker
from test_hdr_metadata import analyze, dovi, video


def track(width, height, record=None, codec='hevc'):
    return {'codec': codec, 'width': width, 'height': height, 'dolby_vision': record, 'eligible': {'dv-to-81'} if record else set(), 'reasons': {}}


def p7(bl=True, el=True):
    return {'profile': 7, 'compatibility': 6, 'rpu': True, 'el': el, 'bl': bl}


class Rules(unittest.TestCase):
    def test_one_track_is_never_half_of_a_pair(self):
        self.assertEqual(hdr.split_layer_tracks([track(3840, 2160, p7())]), set())

    def test_a_smaller_second_track_marks_the_main_one(self):
        # Orphan case: base + RPU in track 1, plain smaller second layer picture in track 2.
        self.assertEqual(hdr.split_layer_tracks([track(3840, 2160, p7()), track(1920, 1080)]), {0})

    def test_a_second_layer_only_track_is_refused_even_at_the_same_size(self):
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080), track(1920, 1080, p7(bl=False))]), {1})

    def test_data_beside_a_plain_first_track_is_refused(self):
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080), track(1920, 1080, p7())]), {1})

    def test_unrelated_tracks_of_the_same_size_each_with_full_profile_7_stay_allowed(self):
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080, p7()), track(1920, 1080, p7())]), set())

    def test_a_smaller_hevc_partner_refuses_the_main_track(self):
        self.assertEqual(hdr.split_layer_tracks([track(3840, 2160, p7()), track(1920, 1080)]), {0})

    def test_an_other_codec_track_of_a_different_size_is_ignored(self):
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080, p7()), track(1280, 720, codec='h264')]), set())
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080, p7()), track(320, 180, codec='mjpeg')]), set())

    def test_a_larger_partner_is_ignored(self):
        self.assertEqual(hdr.split_layer_tracks([track(1920, 1080, p7()), track(3840, 2160)]), set())

    def test_the_choice_and_the_plain_reason_are_set(self):
        both = {0: analyze(video([dovi(7, 6, el=1)])), 1: analyze(video(index=1, width=1920, height=1080))}
        for item in both.values():
            item['eligible'], item['reasons'] = hdr.eligibility(item, None)
        self.assertIn('dv-to-81', both[0]['eligible'])
        hdr.refuse_split_layer_81(both)
        self.assertNotIn('dv-to-81', both[0]['eligible'])
        self.assertEqual(both[0]['reasons']['dv-to-81'], hdr.TO81_REASONS['split-layer'])
        self.assertIn('may be the Dolby Vision second layer', hdr.TO81_REASONS['split-layer'])
        self.assertNotIn('nothing was saved', hdr.TO81_REASONS['split-layer'])
        # The same refusal is what validate_ops (the job's own check) now says.
        with self.assertRaises(ValueError) as caught:
            hdr.validate_ops(both[0], hdr.normalize_ops({'convert_dolby_vision_81': True}), None)
        self.assertIn('may be the Dolby Vision second layer', str(caught.exception))


SCRATCH = Path(os.environ.get('MEEDYA_P7_SCRATCH', '/nonexistent'))
READY = all((SCRATCH / name).exists() for name in ('p7_two_true.mkv', 'p7_two_tracks.mkv')) and bool(worker.find_hdr_tools(('dovi_tool',)))


@unittest.skipUnless(READY, 'the two-track Dolby Vision 7 files and dovi_tool are needed')
class TwoTrackFiles(unittest.TestCase):
    def test_both_layouts_are_refused_and_nothing_is_saved(self):
        for name in ('p7_two_true.mkv', 'p7_two_tracks.mkv'):
            path = SCRATCH / name
            analysis = worker.analyze_movie_hdr(path, worker.probe(path))
            for result in analysis.values():
                self.assertNotIn('dv-to-81', result['eligible'], name)
            scratch = tempfile.TemporaryDirectory()
            self.addCleanup(scratch.cleanup)
            output = Path(scratch.name) / f'refused-{name}'
            for index in analysis:
                if analysis[index]['dolby_vision']:
                    with self.assertRaises((RuntimeError, ValueError)):
                        worker.remux(path, output, lambda _: None,
                                     hdr_conversions={index: hdr.normalize_ops({'convert_dolby_vision_81': True, 'accept_fel_loss': True})})
                    self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
