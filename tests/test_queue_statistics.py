# Check FFmpeg event parsing for the queue’s progress and live transcoding statistics.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for FFmpeg progress reports shown in the Queue tab."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

from remux_helper import read_mux_progress


# Check progress reports independently of FFmpeg scheduling.
class QueueStatisticsTests(unittest.TestCase):
    def test_metrics_are_sent_as_complete_reports_and_reset(self):
        fractions, reports = [], []
        read_mux_progress(
            ['speed= 4.5x', 'total_size=1200', 'out_time_us=5000000', 'progress=continue',
             'out_time_us=10000000', 'progress=end'],
            10, 0.3, fractions.append,
            lambda phase, fields: reports.append((phase, fields)),
        )
        self.assertEqual(fractions, [0.525, 0.75])
        self.assertEqual(reports, [
            ('Copying and encoding tracks', {'speed': '4.5x', 'total_size': '1200', 'out_time_us': '5000000'}),
            ('Copying and encoding tracks', {'out_time_us': '10000000'}),
        ])

    def test_unknown_duration_does_not_prevent_metrics(self):
        fractions, reports = [], []
        read_mux_progress(
            ['out_time_us=N/A', 'speed=N/A', 'progress=end'],
            0, 0, fractions.append, lambda _phase, fields: reports.append(fields),
        )
        self.assertEqual(fractions, [])
        self.assertEqual(reports, [{'out_time_us': 'N/A', 'speed': 'N/A'}])
