# The kept-part band and Play the Join, as wired into Joining and the trim player (J6, D-541, #702).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source pins for the wiring. The rules (the band, its words and VoiceOver value, the preview ranges) are run by test_kept_part.py and
test_join_clip_rows.py; this file protects the places they are used."""
# unittest: the standard test framework.
import unittest
# The app's Swift source, joined.
from pathlib import Path
from swift_source import APPLE, app_source

# The whole app source as one string.
SRC = app_source() + '\n' + (APPLE / 'TrimPlayer.swift').read_text(encoding='utf-8')


# Protects the wiring: a failure means a band or a preview could be missing, or shown as the finished file.
class KeptBandWiring(unittest.TestCase):
    # Scenario: the Joining rows and the trim player both draw the band, which carries words and a VoiceOver value.
    def test_band_is_drawn_with_words_and_a_spoken_value(self):
        self.assertIn('KeptBandView(band: band)', SRC)
        self.assertIn('JoinClipRows.band(state: state', SRC)
        self.assertIn('KeptPart.band(length: timeline.length, start: start, end: end)', SRC)
        self.assertIn('.accessibilityValue(band.voiceOverValue)', SRC)
        self.assertIn('Text(band.words)', SRC)

    # Scenario: Play Kept Part and Play the Join exist, stop at their ends, and the preview is labelled as approximate.
    def test_play_kept_part_and_play_the_join(self):
        self.assertIn('Button("Play Kept Part", action: playKeptPart)', SRC)
        self.assertIn('func playRange(from first: Int, to last: Int)', SRC)
        self.assertIn('KeptPart.joinPreviews(clips: previewClips)', SRC)
        self.assertIn('KeptPart.previewTitle(point:', SRC)
        self.assertIn('Text(KeptPart.previewNote)', SRC)
        # The Joining sheet passes what the engine said about each clip's length.
        self.assertIn('clipFacts: { id in workflow.joinList.first', SRC)

    # Scenario: a pause or another action ends a join preview instead of leaving it waiting.
    def test_a_pause_ends_the_preview(self):
        self.assertIn('if !nowPlaying && !model.stoppedAtRangeEnd { joinSteps = [] }', SRC)


if __name__ == '__main__':
    unittest.main()
