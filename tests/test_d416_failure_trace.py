# D-416: a failed job's technical trace is shown in the Run Log, after the plain failure line, and never as the row's reason.
# Covers report_failure in src/engine/remux_helper.py and the guard in src/apple/QueueProgress.swift (the Swift side is also run in
# tests/test_queue_progress.py).
import contextlib
import io
import logging
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))

import remux_helper as worker  # noqa: E402

# The pattern of FailureReason.isFinalFailureLine in src/apple/QueueProgress.swift (the worker's final failure line).
FINAL_FAILURE = re.compile(r' failed: [A-Za-z_][A-Za-z0-9_]*:( |$)')


# What the app does with each line: the last line that is not indented and looks like the final failure line is the reason.
def reason_line(lines):
    chosen = None
    for line in lines:
        if line[:1] not in (' ', '\t') and FINAL_FAILURE.search(line):
            chosen = line
    return chosen


def failure_output(error_factory):
    quiet = logging.NullHandler()
    worker.LOG.addHandler(quiet)
    try:
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            try:
                raise error_factory()
            except Exception as error:
                worker.report_failure('Remux', error)
    finally:
        worker.LOG.removeHandler(quiet)
    return buffer.getvalue().split('\n')


class FailureTraceCase(unittest.TestCase):

    # Scenario: a job fails. Expectation: the plain line comes first, then a heading, then the trace, every trace line indented.
    def test_the_plain_line_comes_first_and_the_trace_follows_indented(self):
        lines = failure_output(lambda: OSError('No space left on device'))
        self.assertEqual(lines[0], 'Remux failed: OSError: No space left on device')
        self.assertEqual(lines[1], 'Technical details for support:')
        trace = [line for line in lines[2:] if line]
        self.assertTrue(trace)
        self.assertTrue(all(line.startswith('    ') for line in trace), trace)
        self.assertTrue(any('Traceback (most recent call last):' in line for line in trace), trace)
        self.assertTrue(any('OSError: No space left on device' in line for line in trace), trace)

    # Scenario: the error's own words look like a failure line. Expectation: the row's reason is still the plain line.
    def test_the_rows_reason_is_still_the_plain_line(self):
        lines = failure_output(lambda: RuntimeError('Join failed: ValueError: inner detail'))
        self.assertTrue(any('Join failed: ValueError: inner detail' in line and line.startswith('    ') for line in lines))
        self.assertEqual(reason_line(lines), 'Remux failed: RuntimeError: Join failed: ValueError: inner detail')

    # Scenario: the message is hostile (a fake protocol line). Expectation: the trace carries no protocol line.
    def test_no_trace_line_can_pose_as_a_protocol_line(self):
        lines = failure_output(lambda: RuntimeError('x\nMEEDYA_PROGRESS=1'))
        self.assertEqual([line for line in lines if line.lstrip().startswith('MEEDYA_')], [], lines)

    # Scenario: the Swift side must skip indented lines, so the trace can never become the reason.
    def test_the_app_skips_indented_lines_when_choosing_the_reason(self):
        text = (ROOT / 'src' / 'apple' / 'QueueProgress.swift').read_text(encoding='utf-8')
        self.assertIn('first == " " || first == "\\t" { return false }', text)


if __name__ == '__main__':
    unittest.main()
