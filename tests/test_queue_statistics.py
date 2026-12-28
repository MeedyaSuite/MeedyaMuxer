# Check FFmpeg event parsing for the queue’s progress and live transcoding statistics.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# This file tests read_mux_progress in src/engine/remux_helper.py, which turns the key=value lines FFmpeg prints with
# -progress into a progress fraction for the bar and a report of live figures (speed, size, time) for the Queue tab.

"""Tests for FFmpeg progress reports shown in the Queue tab."""

# sys is used to add the src folder to the import path.
import sys
# unittest is the standard test framework.
import unittest
# Path builds the src folder location.
from pathlib import Path

# Put src/ first on the import path so the worker module can be imported without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))

# The function under test: parses FFmpeg progress lines.
from remux_helper import read_mux_progress


# Class: protects the progress parser independently of FFmpeg scheduling. Real FFmpeg timing varies, so the tests
# feed fixed lists of lines instead. A failure here would show users a wrong or frozen progress bar and stale stats.
class QueueStatisticsTests(unittest.TestCase):
    # Scenario: two blocks of FFmpeg output, each ended by progress=continue/end. Expects one fraction and one
    # report per block, and the second report holding only that block's fields (values reset between blocks).
    # A failure means figures leak from one report into the next or a block is lost.
    def test_metrics_are_sent_as_complete_reports_and_reset(self):
        # Two lists collect what the parser sends to its callbacks.
        fractions, reports = [], []
        # Feed the parser: lines, total duration 10 s, and 0.3 as the share of the overall bar the HDR step already used.
        read_mux_progress(
            # First block has speed, size and time; second block only time; each block closes on a progress= line.
            ['speed= 4.5x', 'total_size=1200', 'out_time_us=5000000', 'progress=continue',
             'out_time_us=10000000', 'progress=end'],
            # Duration 10 s and a 0.3 starting share; each fraction the parser reports is appended to the list.
            10, 0.3, fractions.append,
            # The second callback receives the phase name and the field dictionary; record both.
            lambda phase, fields: reports.append((phase, fields)),
        )
        # Half done maps to 0.3 + 0.5 * (0.75 - 0.3) = 0.525; fully done reaches the 0.75 ceiling the worker applies.
        self.assertEqual(fractions, [0.525, 0.75])
        # Each report carries the phase label and only the fields seen in its own block.
        self.assertEqual(reports, [
            # First block: all three fields, as text exactly as FFmpeg printed them (leading space trimmed).
            ('Copying and encoding tracks', {'speed': '4.5x', 'total_size': '1200', 'out_time_us': '5000000'}),
            # Second block: only out_time_us, proving the first block's speed and size were cleared.
            ('Copying and encoding tracks', {'out_time_us': '10000000'}),
        ])

    # Scenario: duration 0 (unknown) and FFmpeg printing N/A values. Expects no fractions (cannot divide by an
    # unknown length) but the raw figures still reported. A failure means unknown-length inputs lose their live
    # statistics or crash the parser.
    def test_unknown_duration_does_not_prevent_metrics(self):
        # Collect callback output again.
        fractions, reports = [], []
        # Zero duration means "length unknown"; the second 0 is the HDR share (nothing used).
        read_mux_progress(
            # FFmpeg prints N/A for values it cannot know yet.
            ['out_time_us=N/A', 'speed=N/A', 'progress=end'],
            # Only the fields are kept in the report here, so the lambda ignores the phase name.
            0, 0, fractions.append, lambda _phase, fields: reports.append(fields),
        )
        # No fraction can be computed without a duration.
        self.assertEqual(fractions, [])
        # The N/A strings still reach the report unchanged.
        self.assertEqual(reports, [{'out_time_us': 'N/A', 'speed': 'N/A'}])
