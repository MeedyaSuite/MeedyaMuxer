# Typed Start and End times in the Joining tab: checked at once, converted on a Time/Frame switch (J5, D-540, #452).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source pins for the wiring of tests/trim_text_check.swift's rules into the Joining tab. The rules themselves (reading, the notes,
converting, all-or-nothing switching) are run by test_trim_text.py and test_join_clip_rows.py; this file protects the places they are used."""
# unittest: the standard test framework.
import unittest
# The app's Swift source, joined.
from swift_source import app_source

# The whole app source as one string.
SRC = app_source()


# Protects the wiring: a failure means a typed time could be lost on a switch, or a note might not show.
class JoinTypedTimesWiring(unittest.TestCase):
    # Scenario: the unit switch converts Joining text through the shared rules and never clears it silently.
    def test_the_switch_converts_instead_of_clearing(self):
        # The conversion rule is used, with the picture tables read for the clips that need them.
        self.assertIn('TrimText.switchAll(typed, to: target, timelines: tables)', SRC)
        self.assertIn('ClipTimeline.read(url, in: helpers)', SRC)
        # A refusal keeps the notes and changes nothing.
        self.assertIn('joinSwitchNotes = result.notes', SRC)
        # Joining ranges are no longer emptied by the switch after the ask (only the Remuxing ones are).
        body = SRC.split('fileprivate func changeTrimUnit(to unit: String) {', 1)[1].split('/// Put a stopped single remux back', 1)[0]
        self.assertEqual(body.count('joinRanges = [:]'), 1, 'only the nothing-typed switch may empty the join boxes')
        # The Remuxing sections are still asked about first.
        self.assertIn('TrimUnitSwitch.title', body)

    # Scenario: every edit of a box is recorded with its unit, and the notes wait until the box is left.
    def test_edits_keep_their_unit_and_notes_wait_for_the_box_to_be_left(self):
        self.assertIn('typed.edit(field == \\ClipRange.start ? .start : .end, text: text)', SRC)
        self.assertIn('JoinClipRows.notes(state:', SRC)
        self.assertIn('joinBoxNotes(entry, editing: joinFocus?.clip == entry.id)', SRC)
        self.assertIn('.focused($joinFocus, equals: JoinBoxFocus(clip: entry.id, end: false))', SRC)
        self.assertIn('.focused($joinFocus, equals: JoinBoxFocus(clip: entry.id, end: true))', SRC)

    # Scenario: the job still sends the boxes' text and the unit (the worker reads the same text).
    def test_the_job_still_sends_the_boxes_text(self):
        self.assertIn('JoinRequest.trims(clips: clips, ranges: joinRanges, unit: joinUnit)', SRC)

    # Scenario: Undo keeps the unit of each removed trim (it refuses rows typed in the other unit).
    def test_undo_still_reads_each_trim_in_its_own_unit(self):
        self.assertIn('ListUndoRules.trim(memory.trim, currentUnit: joinUnit, typedSections: typedTrimSections)', SRC)


if __name__ == '__main__':
    unittest.main()
