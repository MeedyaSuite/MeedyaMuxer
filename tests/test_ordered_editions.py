# Tests for the ordered-edition engine (issue #392, D-238, D-240): exact integer playback maths, no media needed.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure data only: no file, no program. Times are whole nanoseconds."""
# Path locates the src folder.
from pathlib import Path
# sys.path is extended below so the worker modules import.
import sys
# unittest is the test framework.
import unittest

# The worker's own source folder, as the other chapter tests do.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# chapters is the chapter model (NS nanoseconds per second, new_chapter, new_edition, blocking).
import chapters
# ordered_editions is the engine under test: playback ranges, the virtual timeline, and the checks for ordered editions.
import ordered_editions as oe

# Nanoseconds in one second; the engine counts whole nanoseconds only.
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


# Range tests: which pieces of the file an ordered edition plays and in what order (#392, D-238, D-240). They protect the
# rule that stored order, not time order, is play order, and that nested chapters follow the Matroska specification.
class RangeTests(unittest.TestCase):
    # Scenario: a 40-50 s chapter stored before a 5-8 s one. A failure means the engine sorted by time or lost a piece.
    def test_flat_edition_plays_each_chapter_in_stored_order(self):
        # Stored order is not time order: the 40 s piece comes first.
        # Two chapters whose stored order differs from time order.
        edition = ordered(chap(1, 40 * NS, 50 * NS), chap(2, 5 * NS, 8 * NS))
        # Ask the engine for the pieces it would play.
        pieces = oe.playback_ranges(edition)
        # Each piece reports start, end and its position path; the 40 s piece must come first.
        self.assertEqual([(p.start, p.end, p.path) for p in pieces], [(40 * NS, 50 * NS, (0,)), (5 * NS, 8 * NS, (1,))])
        # Total length is 10 s + 3 s = 13 s in nanoseconds.
        self.assertEqual(oe.total_length(oe.timeline(pieces)), 13 * NS)

    # Scenario: a chapter with no end, and one that ends before it starts, play nothing; a good one still plays. A failure
    # means an unplayable chapter would be played or would hide the valid one.
    def test_missing_end_and_end_before_start_play_nothing(self):
        # Chapter 1 has no end, chapter 2 ends before it starts, chapter 3 is fine.
        edition = ordered(chap(1, 0, None), chap(2, 10, 5), chap(3, 20, 30))
        # Only chapter 3 (position path (2,)) is playable.
        self.assertEqual([p.path for p in oe.playback_ranges(edition)], [(2,)])

    # Scenario: a chapter whose start equals its end is kept but takes no time. A failure means zero-length chapters vanish
    # (breaking the chapter list) or add time.
    def test_zero_length_is_kept_and_lasts_no_time(self):
        # One zero-length chapter (7 to 7) and a 10 unit one.
        edition = ordered(chap(1, 7, 7), chap(2, 10, 20))
        # Build the timeline of consecutive pieces.
        line = oe.timeline(oe.playback_ranges(edition))
        # Both pieces are kept.
        self.assertEqual(len(line), 2)
        # The zero-length piece sits at virtual time 0 to 0.
        self.assertEqual((line[0].virtual_start, line[0].virtual_end), (0, 0))
        # Only the 10 unit piece adds length.
        self.assertEqual(oe.total_length(line), 10)

    # Scenario: a chapter marked disabled is skipped by default and played when honour_disabled is False. A failure means
    # the enabled flag is ignored or cannot be overridden.
    def test_disabled_chapter_is_skipped_unless_asked_to_play_it(self):
        # Chapter 1 is disabled.
        edition = ordered(chap(1, 0, 10, enabled=False), chap(2, 20, 30))
        # By default only chapter 2 plays.
        self.assertEqual(len(oe.playback_ranges(edition)), 1)
        # Ignoring the disabled flag plays both.
        self.assertEqual(len(oe.playback_ranges(edition, honour_disabled=False)), 2)

    # Scenario: with a parent chapter containing a child, the Matroska rules play only the child (leaf); the parent-reading mode plays the parent. A failure means a time span is counted twice or the two readings are mixed up.
    def test_nested_chapters_follow_the_rfc_leaves_and_are_not_counted_twice(self):
        # A parent 10-30 s with a child 20-25 s: the RFC plays only the child; VLC plays the parent.
        # Parent 10-30 s containing one child 20-25 s.
        parent = chap(1, 10 * NS, 30 * NS, [chap(2, 20 * NS, 25 * NS)])
        # Put it in an ordered edition.
        edition = ordered(parent)
        # The leaf reading is the engine's default.
        leaves = oe.playback_ranges(edition)
        # Only the child's 20-25 s range plays.
        self.assertEqual([(p.start, p.end) for p in leaves], [(20 * NS, 25 * NS)])
        # That is 5 s of playback.
        self.assertEqual(oe.total_length(oe.timeline(leaves)), 5 * NS)
        # The parent reading plays the whole 20 s of the parent.
        self.assertEqual(oe.total_length(oe.timeline(oe.parent_reading_ranges(edition))), 20 * NS)
        # The two readings give different results, and the engine says so.
        self.assertTrue(oe.readings_differ(edition))

    # Scenario: a child that exactly covers its parent gives the same result both ways, as does a plain chapter. A failure means readings_differ warns when there is no difference.
    def test_nested_children_that_cover_the_parent_do_not_differ(self):
        # Parent 10-30 containing a child 10-30.
        parent = chap(1, 10, 30, [chap(2, 10, 30)])
        # No difference between the readings.
        self.assertFalse(oe.readings_differ(ordered(parent)))
        # A chapter with no children never differs.
        self.assertFalse(oe.readings_differ(ordered(chap(3, 1, 2))))

    # Scenario: fractional or boolean times are rejected with ValueError. A failure means inexact (floating point) times could enter the engine and break the exact-integer rule.
    def test_whole_numbers_only(self):
        # A chapter end of 10.5 is not a whole number.
        with self.assertRaises(ValueError):
            # Building the ranges must raise.
            oe.playback_ranges(ordered(chap(1, 0, 10.5)))
        # A float source time is refused.
        with self.assertRaises(ValueError):
            # source_to_virtual raises ValueError for 1.0.
            oe.source_to_virtual([], 1.0)
        # A boolean (which is a Python integer subclass) is also refused.
        with self.assertRaises(ValueError):
            # virtual_to_source raises ValueError for True.
            oe.virtual_to_source([], True)


# Timeline tests: converting between source time and virtual (play) time for a built timeline. They protect exact boundary rules: a piece end is excluded, and a boundary belongs to the later piece.
class TimelineTests(unittest.TestCase):
    # Build the same two-piece timeline before every test.
    def setUp(self):
        # Song One 10-30, Medley 40-60: virtual 0-20 and 20-40.
        # Two chapters 10-30 and 40-60 become virtual 0-20 and 20-40.
        self.line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 30), chap(2, 40, 60))))

    # Scenario: virtual starts are the running totals of earlier lengths. A failure means the timeline offsets drift.
    def test_virtual_starts_are_running_sums(self):
        # Each piece's virtual start and end.
        self.assertEqual([(p.virtual_start, p.virtual_end) for p in self.line], [(0, 20), (20, 40)])
        # Total length is 40.
        self.assertEqual(oe.total_length(self.line), 40)
        # An empty timeline has length 0.
        self.assertEqual(oe.total_length([]), 0)

    # Scenario: converting source time to play time includes a piece start, excludes its end, and gives nothing for gaps. A failure means seek positions or chapter marks would land on the wrong moment.
    def test_source_to_virtual_end_is_excluded_and_gaps_map_nowhere(self):
        # Source 10 is the start of the first piece: virtual 0.
        self.assertEqual(oe.source_to_virtual(self.line, 10), [0])
        # Source 29 is its last moment: virtual 19.
        self.assertEqual(oe.source_to_virtual(self.line, 29), [19])
        # Source 30 is the exclusive end: no match.
        self.assertEqual(oe.source_to_virtual(self.line, 30), [])
        # Source 35 is in the gap between chapters: no match.
        self.assertEqual(oe.source_to_virtual(self.line, 35), [])
        # Source 40 starts the second piece: virtual 20.
        self.assertEqual(oe.source_to_virtual(self.line, 40), [20])
        # Source 60 is its exclusive end: no match.
        self.assertEqual(oe.source_to_virtual(self.line, 60), [])

    # Scenario: converting play time to source time, where a boundary moment belongs to the later piece. A failure means a boundary lands on the wrong chapter.
    def test_virtual_to_source_boundary_belongs_to_the_later_piece(self):
        # Virtual 0 maps to source 10.
        self.assertEqual(oe.virtual_to_source(self.line, 0), 10)
        # Virtual 19 maps to source 29.
        self.assertEqual(oe.virtual_to_source(self.line, 19), 29)
        # Virtual 20 is the boundary: it belongs to the second piece, source 40.
        self.assertEqual(oe.virtual_to_source(self.line, 20), 40)
        # Virtual 39 maps to source 59.
        self.assertEqual(oe.virtual_to_source(self.line, 39), 59)
        # Virtual 40 is past the end: no source time.
        self.assertIsNone(oe.virtual_to_source(self.line, 40))
        # A negative virtual time also has none.
        self.assertIsNone(oe.virtual_to_source(self.line, -1))

    # Scenario: a zero-length piece in the middle cannot be reached by play time and has no mapping from its source time. A failure means a zero-length chapter takes over a moment from its neighbour.
    def test_zero_length_piece_owns_no_moment(self):
        # Chapters 0-10, 50-50 (zero length) and 20-30.
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 0, 10), chap(2, 50, 50), chap(3, 20, 30))))
        # Virtual 10 is the start of the third piece, source 20, not the zero-length one.
        self.assertEqual(oe.virtual_to_source(line, 10), 20)
        # Source 50 matches no moment.
        self.assertEqual(oe.source_to_virtual(line, 50), [])

    # Scenario: the same source range played twice maps to both places. A failure means repeats are lost from the mapping.
    def test_a_repeated_range_maps_to_every_place_it_plays(self):
        # Chapters 10-20, 40-50 and 10-20 again.
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 20), chap(2, 40, 50), chap(3, 10, 20))))
        # Source 12 plays at virtual 2 and at virtual 22 (after the 10 and 10 before it).
        self.assertEqual(oe.source_to_virtual(line, 12), [2, 22])
        # Virtual 22 goes back to source 12.
        self.assertEqual(oe.virtual_to_source(line, 22), 12)

    # Scenario: two overlapping ranges both play, so the lengths add up. A failure means overlap is wrongly merged.
    def test_overlapping_ranges_are_counted_as_played(self):
        # 10-30 and 20-25 both play, so the length is 25, not 20 (the engine counts what the edition says).
        # Chapters 10-30 (20 long) and 20-25 (5 long).
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 10, 30), chap(2, 20, 25))))
        # Total is 25.
        self.assertEqual(oe.total_length(line), 25)

    # Scenario: times near 2 to the power 62 stay exact. A failure means floating point or a narrow integer crept in and sums are rounded.
    def test_large_times_stay_exact_up_to_two_to_the_sixty_two(self):
        # A very large number, 2 to the 62.
        big = 2 ** 62
        # Two pieces, each almost that long.
        line = oe.timeline(oe.playback_ranges(ordered(chap(1, 1, big), chap(2, 0, big - 1))))
        # The total is the exact sum of both lengths.
        self.assertEqual(oe.total_length(line), (big - 1) + (big - 1))
        # The last virtual moment of the first piece maps back to source 0.
        self.assertEqual(oe.virtual_to_source(line, big - 1), 0)
        # A late source time maps to two exact virtual places, one in each piece.
        self.assertEqual(oe.source_to_virtual(line, big - 2), [big - 3, 2 * (big - 1) - 1])

    # Scenario: a piece whose end is before its start. A failure means a backwards piece is silently accepted.
    def test_an_end_before_a_start_in_a_piece_is_refused(self):
        # ValueError is expected.
        with self.assertRaises(ValueError):
            # A piece built by hand with start 10, end 5 and path (0,).
            oe.timeline([oe.Piece(10, 5, (0,))])

    # Scenario: the engine does not modify the edition passed in. A failure means a function changes the user's chapters as a side effect.
    def test_the_input_is_not_changed(self):
        # An edition with a nested chapter.
        edition = ordered(chap(1, 10, 30, [chap(2, 12, 20)]))
        # Copy its text form before any call.
        before = repr(edition)
        # Build ranges and a timeline from it.
        oe.timeline(oe.playback_ranges(edition))
        # Run the problem checks too.
        oe.ordered_problems(edition, 100)
        # The text form must be unchanged.
        self.assertEqual(repr(edition), before)


# Helper: the list of problem codes, which keeps the test assertions short.
def codes(problems):
    # The problem codes only, in order.
    # Pull out each problem's code, in the order given.
    return [p['code'] for p in problems]


# Problem tests: the checks that report faults in an ordered edition, as errors that block saving or warnings that do not. They protect the rule that ordered editions use their own rules, not the simple-chapter rules.
class ProblemTests(unittest.TestCase):
    # Scenario: two normal chapters with a gap give no problems. A failure means false alarms on good data.
    def test_a_clean_flat_edition_has_no_problems(self):
        # Chapters 0-10 and 20-30, file duration 100.
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10), chap(2, 20, 30)), duration=100), [])

    # Scenario: missing end, end before start and an end past the file length are all errors and block. A failure means a bad ordered edition could be saved.
    def test_missing_end_end_before_start_and_past_the_end_are_errors(self):
        # Three bad chapters, file duration 100.
        problems = oe.ordered_problems(ordered(chap(1, 0, None), chap(2, 10, 5), chap(3, 20, 200)), duration=100)
        # The codes come back in chapter order.
        self.assertEqual(codes(problems), ['ordered-missing-end', 'ordered-end-before-start', 'ordered-past-end'])
        # All three are errors.
        self.assertTrue(all(p['level'] == 'error' for p in problems))
        # The chapters module treats them as blocking.
        self.assertTrue(chapters.blocking(problems))

    # Scenario: with no duration given, the past-the-end check is skipped. A failure means a missing duration raises a false error.
    def test_past_the_end_is_not_checked_without_a_duration(self):
        # A huge end time and no duration.
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10 ** 15))), [])

    # Scenario: a zero chapter id, and the same id used twice, are errors. A failure means ids that Matroska forbids could be written.
    def test_zero_and_repeated_uids_are_errors(self):
        # Zero id, two chapters sharing id 5, and an edition with id 5.
        problems = oe.ordered_problems(ordered(chap(0, 0, 10), chap(5, 20, 30), chap(5, 40, 50), uid=5))
        # One zero-id error and an error for each of the two duplicates.
        self.assertEqual(codes(problems), ['ordered-zero-uid', 'ordered-duplicate-uid', 'ordered-duplicate-uid'])
        # An edition id of 0 is also an error.
        self.assertEqual(codes(oe.ordered_problems(ordered(chap(1, 0, 10), uid=0))), ['ordered-zero-uid'])

    # Scenario: a chapter pointing to the file's own segment is an error (it would play itself). A failure means a self-reference loop can be saved.
    def test_a_segment_equal_to_the_files_own_is_an_error(self):
        # A chapter whose segment id is written with a space and capitals.
        edition = ordered(chap(1, 0, 10, segmentUid='AA bb'))
        # The file's own id (compared ignoring spaces and case) triggers the error.
        self.assertEqual(codes(oe.ordered_problems(edition, file_segment_uid='aabb')), ['ordered-own-segment'])
        # A different file id gives no problem.
        self.assertEqual(oe.ordered_problems(edition, file_segment_uid='ccdd'), [])

    # Scenario: overlap, zero length, disabled, nested and parent end are warnings only. A failure means they block saving or are missed.
    def test_overlap_zero_length_disabled_nested_and_parent_end_are_warnings(self):
        # A parent 100-200 containing a child 110-120.
        parent = chap(10, 100, 200, [chap(11, 110, 120)])
        # Five chapters that between them trigger each warning.
        edition = ordered(chap(1, 0, 10), chap(2, 5, 15), chap(3, 30, 30), chap(4, 40, 50, enabled=False), parent)
        # Pass the edition number 3, which the problems carry.
        problems = oe.ordered_problems(edition, number=3)
        # The five warning codes, compared without regard to order.
        self.assertEqual(sorted(codes(problems)), sorted(['ordered-overlap', 'ordered-zero-length', 'ordered-disabled',
                                                          'ordered-nested', 'ordered-parent-end']))
        # Every problem is a warning and carries the edition number.
        self.assertTrue(all(p['level'] == 'warning' and p['edition'] == 3 for p in problems))
        # Warnings do not block.
        self.assertFalse(chapters.blocking(problems))

    # Scenario: ranges that only touch (0-10 and 10-20) are not an overlap. A failure means adjacent chapters are flagged wrongly.
    def test_touching_ranges_do_not_overlap(self):
        # No problems expected.
        self.assertEqual(oe.ordered_problems(ordered(chap(1, 0, 10), chap(2, 10, 20))), [])

    # Scenario: simple-chapter rules such as same start or time order do not apply to ordered editions. A failure means valid ordered data is rejected by the wrong rules.
    def test_the_simple_rules_do_not_apply(self):
        # Same start, out of time order and overlapping the next would all be simple-chapter errors or warnings.
        # Chapters out of time order, two of them with the same start and range.
        edition = ordered(chap(1, 50, 60), chap(2, 0, 5), chap(3, 0, 5))
        # Only the overlap is reported.
        self.assertEqual(codes(oe.ordered_problems(edition)), ['ordered-overlap'])

    # Scenario: problems list errors before warnings. A failure means the user would see minor notes first.
    def test_errors_come_before_warnings(self):
        # A warning (overlap) and an error (missing end).
        edition = ordered(chap(1, 0, 10), chap(2, 5, 15), chap(3, 20, None))
        # Levels come back as error then warning.
        self.assertEqual([p['level'] for p in oe.ordered_problems(edition)], ['error', 'warning'])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
