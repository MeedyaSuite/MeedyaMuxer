# Real reading progress, rows usable as they finish, and Stop Reading (D-526).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for the Workflow's `inspect`, and a check that the engine lets `--queue-inspect` be stopped. The app is not launched."""
import sys
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import remux_helper as worker  # noqa: E402

APP = app_source()
INSPECT = APP[APP.index('    private func inspect(_ files: [URL])'):APP.index('/// Clear staged inputs and overrides')]


class EachFileIsPublishedAtOnce(unittest.TestCase):
    # Scenario: every file's result is handed to the main actor inside the loop, not merged after the whole loop (D-526).
    def test_published_inside_the_loop(self):
        loop = INSPECT[INSPECT.index('for (number, url) in files.enumerated()'):]
        self.assertIn('model.publishRead(url, result: foundNow, failure: failureNow)', loop)
        self.assertNotIn('inspections.merge(results)', INSPECT)

    # Scenario: the reading line names the file and its place in the list.
    def test_reading_line(self):
        self.assertIn('SecondEyeNotice.queueStatus(name: url.lastPathComponent, number: number + 1, of: files.count)', INSPECT)
        self.assertIn('model.readingNote = note', INSPECT)
        self.assertIn('workflow.readingNote ?? "Inspecting files…"', APP)

    # Scenario: a finished row can be used while others are read; an unfinished one cannot.
    def test_finished_rows_are_usable(self):
        self.assertIn('func isUnsettled(_ source: URL) -> Bool', APP)
        self.assertIn('rows: { inputRows },', APP)
        self.assertNotIn('rows: { inputRows.disabled(workflow.inspecting) }', APP)
        # The buttons (with the menu beside them) and the folded menu are both locked until this file is read (D-526, D-533).
        row = (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')
        self.assertIn('inputRowButtons(source); inputRowMenu(source, folded: false) }', row)
        self.assertEqual(row.count('.disabled(workflow.isUnsettled(source))'), 2)
        self.assertIn('guard !isUnsettled(source) else { return }', APP)
        self.assertIn('ready.contains(where: isUnsettled)', APP)


class StopReading(unittest.TestCase):
    # Scenario: the button exists while files are read and calls stopReading.
    def test_button(self):
        self.assertIn('Button(workflow.stoppingReading ? "Stopping…" : "Stop Reading", action: workflow.stopReading)', APP)

    # Scenario: Stop ends only the process this app started, by its handle; nothing is found by name.
    def test_stops_only_its_own_worker_by_handle(self):
        body = APP[APP.index('func stopReading()'):APP.index('/// Records one file')]
        self.assertIn('worker.terminate()', body)
        self.assertIn('if let worker = readingWorker, worker.isRunning', body)
        for word in ('killall', 'pkill', 'kill('):
            self.assertNotIn(word, body)
        self.assertIn('model.readingWorker = worker', INSPECT)

    # Scenario: files not yet read when Stop is pressed are left unread with a reason and Try Again.
    def test_unread_files_are_left_with_a_reason(self):
        self.assertIn('Reading was stopped before this file was read.', INSPECT)

    # Scenario: the engine's reader ends its own helper tools on the stop signal.
    def test_engine_lists_queue_inspect_as_stoppable(self):
        self.assertIn(['--queue-inspect'], worker.STOPPABLE_COMMANDS)


if __name__ == '__main__':
    unittest.main()
