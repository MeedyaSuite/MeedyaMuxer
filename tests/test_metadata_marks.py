# Compiles and runs the pure rules of the Metadata editor's marks (src/apple/MetadataMarks.swift), and checks that the app
# sends the MeedyaMeta edits both when saving now and when queueing (D-317, D-315).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules and a compiled check; nothing is written outside a scratch folder."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Marks(unittest.TestCase):
    @unittest.skipUnless(shutil.which('xcrun'), 'Xcode tools are needed')
    def test_the_rules(self):
        with tempfile.TemporaryDirectory(prefix='meedya-marks-') as folder:
            program = Path(folder) / 'check'
            built = subprocess.run(['xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-module-cache-path',
                                    str(Path(folder) / 'cache'), str(ROOT / 'src' / 'apple' / 'MetadataMarks.swift'),
                                    str(ROOT / 'tests' / 'metadata_marks_check.swift'), '-o', str(program)],
                                   capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            run = subprocess.run([str(program)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout)

    def test_the_app_sends_the_edits_now_and_when_queued(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertGreaterEqual(app.count('custom: draft.custom, marks: draft.marks'), 4)
        self.assertIn('meedyaMeta:', app)
        self.assertIn('"$apple_src/MetadataMarks.swift"', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


    # Scenario: a metadata save waiting in the queue keeps the cover choice, brings it back on Edit and lists it in its row (review S-3).
    # A failure means editing a queued save silently throws the cover choice away.
    def test_a_queued_save_keeps_the_cover_choice(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        setup = app.split('struct MetadataSetup {')[1].split('}')[0]
        self.assertIn('let cover: CoverChoice', setup)
        queue = app.split('fileprivate func queueMetadataSave(')[1].split('/// Adds a look-up')[0]
        self.assertIn('cover: coverChoice', queue)
        self.assertIn('coverNote: CoverRules.queueNote(coverChoice)', queue)
        self.assertIn('draft.cover = setup.cover', app.split('private func editMetadataJob(')[1].split('/// Back to the Joining tab')[0])


if __name__ == '__main__':
    unittest.main()
