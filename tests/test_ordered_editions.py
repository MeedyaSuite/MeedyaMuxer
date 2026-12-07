# Tests for the ordered-edition engine (issue #392, D-238, D-240): exact integer playback maths, no media needed.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure data only: no file, no program. Times are whole nanoseconds."""
from pathlib import Path
import sys
import unittest

# The worker's own source folder, as the other chapter tests do.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import chapters
import ordered_editions as oe

NS = chapters.NS


# One chapter dictionary with the fields the engine reads.
def chap(uid, start, end, children=None, **more):
    # A real chapter from the model, so the test data has the same shape as production data.
    item = chapters.new_chapter(start, [{'name': f'C{uid}', 'language': 'en'}], uid=uid, end=end)
    # Nested chapters, when given.
    item['children'] = children or []
    # Any other field (enabled, segmentUid).
    item.update(more)
    # The finished chapter.
    return item


# An ordered edition holding the given chapters.
def ordered(*items, uid=9999):
    # new_edition gives the full dictionary; it is marked ordered here.
    edition = chapters.new_edition(list(items), uid=uid)
    # The flag that makes the stored order the play order.
    edition['ordered'] = True
    # The finished edition.
    return edition


class RangeTests(unittest.TestCase):
    def test_flat_edition_plays_each_chapter_in_stored_order(self):
        # Stored order is not time order: the 40 s piece comes first.
        edition = ordered(chap(1, 40 * NS, 50 * NS), chap(2, 5 * NS, 8 * NS))
        pieces = oe.playback_ranges(edition)
        self.assertEqual([(p.start, p.end, p.path) for p in pieces], [(40 * NS, 50 * NS, (0,)), (5 * NS, 8 * NS, (1,))])
        self.assertEqual(oe.total_length(oe.timeline(pieces)), 13 * NS)

    def test_missing_end_and_end_before_start_play_nothing(self):
        edition = ordered(chap(1, 0, None), chap(2, 10, 5), chap(3, 20, 30))
        self.assertEqual([p.path for p in oe.playback_ranges(edition)], [(2,)])

    def test_zero_length_is_kept_and_lasts_no_time(self):
        edition = ordered(chap(1, 7, 7), chap(2, 10, 20))
        line = oe.timeline(oe.playback_ranges(edition))
        self.assertEqual(len(line), 2)
        self.assertEqual((line[0].virtual_start, line[0].virtual_end), (0, 0))
        self.assertEqual(oe.total_length(line), 10)

    def test_disabled_chapter_is_skipped_unless_asked_to_play_it(self):
        edition = ordered(chap(1, 0, 10, enabled=False), chap(2, 20, 30))
        self.assertEqual(len(oe.playback_ranges(edition)), 1)
        self.assertEqual(len(oe.playback_ranges(edition, honour_disabled=False)), 2)

    def test_nested_chapters_follow_the_rfc_leaves_and_are_not_counted_twice(self):
        # A parent 10-30 s with a child 20-25 s: the RFC plays only the child; VLC plays the parent.
        parent = chap(1, 10 * NS, 30 * NS, [chap(2, 20 * NS, 25 * NS)])
        edition = ordered(parent)
        leaves = oe.playback_ranges(edition)
        self.assertEqual([(p.start, p.end) for p in leaves], [(20 * NS, 25 * NS)])
        self.assertEqual(oe.total_length(oe.timeline(leaves)), 5 * NS)
        self.assertEqual(oe.total_length(oe.timeline(oe.parent_reading_ranges(edition))), 20 * NS)
        self.assertTrue(oe.readings_differ(edition))

    def test_nested_children_that_cover_the_parent_do_not_differ(self):
        parent = chap(1, 10, 30, [chap(2, 10, 30)])
        self.assertFalse(oe.readings_differ(ordered(parent)))
        self.assertFalse(oe.readings_differ(ordered(chap(3, 1, 2))))

    def test_whole_numbers_only(self):
        with self.assertRaises(ValueError):
            oe.playback_ranges(ordered(chap(1, 0, 10.5)))
        with self.assertRaises(ValueError):
            oe.source_to_virtual([], 1.0)
        with self.assertRaises(ValueError):
            oe.virtual_to_source([], True)


class TimelineTests(unittest.TestCase):
    def setUp(self):
        # Song One 10-30, Medley 40-60: virtual 0-20 and 20-40.
        self.line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 30), chap(2, 40, 60))))

    def test_virtual_starts_are_running_sums(self):
        self.assertEqual([(p.virtual_start, p.virtual_end) for p in self.line], [(0, 20), (20, 40)])
        self.assertEqual(oe.total_length(self.line), 40)
        self.assertEqual(oe.total_length([]), 0)

    def test_source_to_virtual_end_is_excluded_and_gaps_map_nowhere(self):
        self.assertEqual(oe.source_to_virtual(self.line, 10), [0])
        self.assertEqual(oe.source_to_virtual(self.line, 29), [19])
        self.assertEqual(oe.source_to_virtual(self.line, 30), [])
        self.assertEqual(oe.source_to_virtual(self.line, 35), [])
        self.assertEqual(oe.source_to_virtual(self.line, 40), [20])
        self.assertEqual(oe.source_to_virtual(self.line, 60), [])

    def test_virtual_to_source_boundary_belongs_to_the_later_piece(self):
        self.assertEqual(oe.virtual_to_source(self.line, 0), 10)
        self.assertEqual(oe.virtual_to_source(self.line, 19), 29)
        self.assertEqual(oe.virtual_to_source(self.line, 20), 40)
        self.assertEqual(oe.virtual_to_source(self.line, 39), 59)
        self.assertIsNone(oe.virtual_to_source(self.line, 40))
        self.assertIsNone(oe.virtual_to_source(self.line, -1))

    def test_zero_length_piece_owns_no_moment(self):
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 0, 10), chap(2, 50, 50), chap(3, 20, 30))))
        self.assertEqual(oe.virtual_to_source(line, 10), 20)
        self.assertEqual(oe.source_to_virtual(line, 50), [])

    def test_a_repeated_range_maps_to_every_place_it_plays(self):
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 20), chap(2, 40, 50), chap(3, 10, 20))))
        self.assertEqual(oe.source_to_virtual(line, 12), [2, 22])
        self.assertEqual(oe.virtual_to_source(line, 22), 12)

    def test_overlapping_ranges_are_counted_as_played(self):
        # 10-30 and 20-25 both play, so the length is 25, not 20 (the engine counts what the edition says).
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 30), chap(2, 20, 25))))
        self.assertEqual(oe.total_length(line), 25)

    def test_large_times_stay_exact_up_to_two_to_the_sixty_two(self):
        big = 2 ** 62
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 1, big), chap(2, 0, big - 1))))
        self.assertEqual(oe.total_length(line), (big - 1) + (big - 1))
        self.assertEqual(oe.virtual_to_source(line, big - 1), 0)
        self.assertEqual(oe.source_to_virtual(line, big - 2), [big - 3, 2 * (big - 1) - 1])

    def test_an_end_before_a_start_in_a_piece_is_refused(self):
        with self.assertRaises(ValueError):
            oe.timeline([oe.Piece(10, 5, (0,))])

    def test_the_input_is_not_changed(self):
        edition = ordered(chap(1, 10, 30, [chap(2, 12, 20)]))
        before = repr(edition)
        oe.timeline(oe.playback_ranges(edition))
        oe.ordered_problems(edition, 100)
        self.assertEqual(repr(edition), before)


def codes(problems):
    # The problem codes only, in order.
    return [p['code'] for p in problems]


class ProblemTests(unittest.TestCase):
    def test_a_clean_flat_edition_has_no_problems(self):
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10), chap(2, 20, 30)), duration=100), [])

    def test_missing_end_end_before_start_and_past_the_end_are_errors(self):
        problems = oe.ordered_problems(ordered(chap(1, 0, None), chap(2, 10, 5), chap(3, 20, 200)), duration=100)
        self.assertEqual(codes(problems), ['ordered-missing-end', 'ordered-end-before-start', 'ordered-past-end'])
        self.assertTrue(all(p['level'] == 'error' for p in problems))
        self.assertTrue(chapters.blocking(problems))

    def test_past_the_end_is_not_checked_without_a_duration(self):
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10 ** 15))), [])

    def test_zero_and_repeated_uids_are_errors(self):
        problems = oe.ordered_problems(ordered(chap(0, 0, 10), chap(5, 20, 30), chap(5, 40, 50), uid=5))
        self.assertEqual(codes(problems), ['ordered-zero-uid', 'ordered-duplicate-uid', 'ordered-duplicate-uid'])
        self.assertEqual(codes(oe.ordered_problems(ordered(chap(1, 0, 10), uid=0))), ['ordered-zero-uid'])

    def test_a_segment_equal_to_the_files_own_is_an_error(self):
        edition = ordered(chap(1, 0, 10, segmentUid='AA bb'))
        self.assertEqual(codes(oe.ordered_problems(edition, file_segment_uid='aabb')), ['ordered-own-segment'])
        self.assertEqual(oe.ordered_problems(edition, file_segment_uid='ccdd'), [])

    def test_overlap_zero_length_disabled_nested_and_parent_end_are_warnings(self):
        parent = chap(10, 100, 200, [chap(11, 110, 120)])
        edition = ordered(chap(1, 0, 10), chap(2, 5, 15), chap(3, 30, 30), chap(4, 40, 50, enabled=False), parent)
        problems = oe.ordered_problems(edition, number=3)
        self.assertEqual(sorted(codes(problems)), sorted(['ordered-overlap', 'ordered-zero-length', 'ordered-disabled',
                                                          'ordered-nested', 'ordered-parent-end']))
        self.assertTrue(all(p['level'] == 'warning' and p['edition'] == 3 for p in problems))
        self.assertFalse(chapters.blocking(problems))

    def test_touching_ranges_do_not_overlap(self):
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10), chap(2, 10, 20))), [])

    def test_the_simple_rules_do_not_apply(self):
        # Same start, out of time order and overlapping the next would all be simple-chapter errors or warnings.
        edition = ordered(chap(1, 50, 60), chap(2, 0, 5), chap(3, 0, 5))
        self.assertEqual(codes(oe.ordered_problems(edition)), ['ordered-overlap'])

    def test_errors_come_before_warnings(self):
        edition = ordered(chap(1, 0, 10), chap(2, 5, 15), chap(3, 20, None))
        self.assertEqual([p['level'] for p in oe.ordered_problems(edition)], ['error', 'warning'])


if __name__ == '__main__':
    unittest.main()
