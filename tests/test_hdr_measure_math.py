# Check the arithmetic of the measured HDR10+ and Dolby Vision data (histograms to the numbers the standard asks for).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

The numbers MeedyaMuxer writes into HDR10+ and Dolby Vision come from counting pixels. These cases prove the counting turns into
the right numbers: the worked example of SMPTE ST 2094-40 Annex C comes out exactly as printed, the PQ brightness table is
right at known points, the two fixed slots (0 and 255) are never measured, impossible numbers are refused, and very short scenes
are joined to their neighbour. No file, tool or program is needed."""
import sys
import unittest
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import hdr_measure as measure


# A scene dict from a histogram {bin: count} (the other fields are plausible and equal for every case).
def scene(counts, first=0, pictures=24, bins=4096):
    histogram = array('Q', [0] * bins)
    for number, count in counts.items():
        histogram[number] = count
    return {'first': first, 'pictures': pictures, 'histogram': histogram, 'max_codes': [max(counts)] * 3, 'min_code': 100,
            'max_code': max(counts), 'half_sum': 1000 * 500, 'half_count': 1000}


class PqTable(unittest.TestCase):
    def test_known_points(self):
        table = measure.pq_table()
        self.assertEqual(len(table), 4096)
        self.assertEqual(table[0], 0)
        self.assertEqual(table[4095], 100000)
        # 100 nits is code 2081 or so in 12-bit PQ (limited-range 10-bit code 509 x 4 = 2036..2080): within 1 % of 1000 units.
        code = min(range(4096), key=lambda c: abs(table[c] - 1000))
        self.assertTrue(2060 <= code <= 2100, code)
        # Strictly rising from code 1 up and never above the limit.
        self.assertTrue(all(b >= a for a, b in zip(table, table[1:])))
        self.assertTrue(max(table) <= measure.LIMIT)


class Percentiles(unittest.TestCase):
    # The worked example of ST 2094-40 Annex C: ten values 0.2, 0.25 ... 0.65, each 10 % of the pixels. Expected
    # V = 0.2, 0.3, 0.4, 0.55, 0.6, 0.65, 0.65 for J = 1, 25, 50, 75, 90, 95, 99.98.
    def test_annex_c_example(self):
        # The "table" maps bins 0 to 9 to the example's values in units of 0.00001 (0.2 is 20000).
        table = [20000, 25000, 30000, 35000, 40000, 45000, 50000, 55000, 60000, 65000] + [0] * 4086
        histogram = [1] * 10 + [0] * 4086
        got = measure.scene_statistics(scene({k: 1 for k in range(10)}), table)['luminance']['LuminanceDistributions']
        self.assertEqual(got['DistributionIndex'], [1, 5, 10, 25, 50, 75, 90, 95, 99])
        # Slots 5 and 10 are the fixed 0 and 255 and are not measured; the others follow the example.
        self.assertEqual(got['DistributionValues'], [20000, 0, 255, 30000, 40000, 55000, 60000, 65000, 65000])
        # The same through percentile() directly: the 99.98 point is the last value.
        self.assertEqual(measure.percentile(histogram, 10, 9998), 9)
        self.assertEqual(measure.percentile(histogram, 10, 100), 0)

    def test_rank_is_rounded_up_with_whole_numbers(self):
        # 200 pixels in bin 3 and 1 in bin 9: the 99.98 % rank is ceil(201 x 0.9998) = 201, the last pixel.
        histogram = [0] * 4096
        histogram[3], histogram[9] = 200, 1
        self.assertEqual(measure.percentile(histogram, 201, 9998), 9)
        # 1 % of 201 is 2.01, so the 3rd pixel (still in bin 3).
        self.assertEqual(measure.percentile(histogram, 201, 100), 3)

    def test_empty_histogram_is_an_error(self):
        with self.assertRaises(ValueError):
            measure.percentile([0] * 4096, 0, 100)


class SceneNumbers(unittest.TestCase):
    def test_average_is_of_linear_values_not_codes(self):
        table = measure.pq_table()
        # Half the pixels at PQ code 2000 and half at 3000: the average is the mean of the two LINEAR values.
        stats = measure.scene_statistics(scene({2000: 50, 3000: 50}), table)
        expected = (table[2000] + table[3000]) / 2
        self.assertLessEqual(abs(stats['luminance']['AverageRGB'] - expected), 1)
        # Not the value of the mean code (2500).
        self.assertGreater(abs(stats['luminance']['AverageRGB'] - table[2500]), 100)

    def test_fixed_slots_are_not_measured(self):
        values = measure.scene_statistics(scene({3000: 100}))['luminance']['LuminanceDistributions']['DistributionValues']
        self.assertEqual((values[1], values[2]), (0, 255))

    def test_level_one_codes(self):
        stats = measure.scene_statistics(scene({3000: 100}))
        self.assertEqual(stats['level1'], {'min_pq': 100, 'max_pq': 3000, 'avg_pq': 500})


class Bounds(unittest.TestCase):
    def good(self):
        return measure.scene_statistics(scene({1000: 50, 3000: 50}))

    def test_good_numbers_pass(self):
        measure.check_bounds(self.good())

    def test_each_impossible_number_is_refused(self):
        for change in ('over-limit', 'unordered', 'above-peak', 'level1'):
            with self.subTest(change=change):
                stats = self.good()
                luminance, level1 = stats['luminance'], stats['level1']
                if change == 'over-limit':
                    luminance['MaxScl'][0] = 100001
                elif change == 'unordered':
                    luminance['LuminanceDistributions']['DistributionValues'][4] = 99999
                elif change == 'above-peak':
                    luminance['AverageRGB'] = max(luminance['MaxScl']) + 1
                else:
                    level1['min_pq'] = level1['max_pq'] + 1
                with self.assertRaises(ValueError):
                    measure.check_bounds(stats)


class ShortScenes(unittest.TestCase):
    def test_a_short_scene_joins_the_one_before(self):
        scenes = [scene({1000: 10}, 0, 30), scene({3000: 5}, 30, 5), scene({2000: 7}, 35, 40)]
        merged = measure.merge_short(scenes, 12)
        self.assertEqual([(s['first'], s['pictures']) for s in merged], [(0, 35), (35, 40)])
        # The joined scene carries both histograms and the larger maximum.
        self.assertEqual((merged[0]['histogram'][1000], merged[0]['histogram'][3000]), (10, 5))
        self.assertEqual(merged[0]['max_codes'][0], 3000)

    def test_consecutive_short_scenes_and_a_short_first_scene(self):
        scenes = [scene({1: 1}, 0, 4), scene({2: 1}, 4, 30), scene({3: 1}, 34, 3), scene({4: 1}, 37, 3)]
        merged = measure.merge_short(scenes, 12)
        # The short first scene joins the next; the two short ones after join the long scene before them.
        self.assertEqual([(s['first'], s['pictures']) for s in merged], [(0, 40)])

    def test_nothing_is_lost_when_everything_is_short(self):
        merged = measure.merge_short([scene({1: 1}, 0, 3), scene({2: 1}, 3, 3)], 12)
        self.assertEqual(sum(s['pictures'] for s in merged), 6)

    def test_inputs_are_not_changed(self):
        scenes = [scene({1000: 10}, 0, 30), scene({3000: 5}, 30, 5)]
        measure.merge_short(scenes, 12)
        self.assertEqual((scenes[0]['pictures'], scenes[0]['histogram'][3000]), (30, 0))


class Cuts(unittest.TestCase):
    def test_close_starts_and_a_short_last_scene_are_dropped(self):
        # Every picture flagged: only picture 0 survives (the caller then detects the cuts itself).
        self.assertEqual(measure.thin_cuts(list(range(100)), 100)[:3], [0, 12, 24])
        self.assertEqual(measure.thin_cuts(list(range(1, 11)), 11), [0])
        # Real scenes stay; a start 5 pictures before the end is dropped; starts outside the video are ignored.
        self.assertEqual(measure.thin_cuts([0, 50, 100, 195, 500, -3], 200), [0, 50, 100])
        self.assertEqual(measure.thin_cuts([], 10), [0])


class Outputs(unittest.TestCase):
    def test_json_has_one_entry_per_picture_and_matching_summary(self):
        scenes = [scene({1000: 10}, 0, 3), scene({3000: 5}, 3, 2)]
        stats = [measure.scene_statistics(s) for s in scenes]
        data = measure.hdr10plus_json(scenes, stats)
        self.assertEqual(len(data['SceneInfo']), 5)
        self.assertEqual(data['SceneInfoSummary'], {'SceneFirstFrameIndex': [0, 3], 'SceneFrameNumbers': [3, 2]})
        self.assertEqual([e['SequenceFrameIndex'] for e in data['SceneInfo']], [0, 1, 2, 3, 4])
        self.assertEqual([e['SceneId'] for e in data['SceneInfo']], [0, 0, 0, 1, 1])
        self.assertEqual(data['JSONInfo']['HDR10plusProfile'], 'A')

    def test_shots_follow_the_scenes(self):
        scenes = [scene({1000: 10}, 0, 3), scene({3000: 5}, 3, 2)]
        shots = measure.level1_shots(scenes, [measure.scene_statistics(s) for s in scenes])
        self.assertEqual([(s['start'], s['duration']) for s in shots], [(0, 3), (3, 2)])
        self.assertEqual(shots[1]['metadata_blocks'][0]['Level1']['max_pq'], 3000)


if __name__ == '__main__':
    unittest.main()
