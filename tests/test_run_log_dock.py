# The docked Run Log: pure rules run with no window, and source pins for where the dock, the window and the setting are wired (D-560, plan b110 step A3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/run_log_dock_check.swift is built with RunLogDock.swift and PaneSplit.swift and run with no window. The app source is then read to pin
that Joining, Queue, Metadata and Properties each carry the dock, Remuxing keeps its column (D-185), the Run Log window exists and the old
fixed log panes are gone. What only a person can check is how it looks. Skipped without swiftc."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swift_source
import test_completion_action as harness

ROOT = Path(__file__).resolve().parents[1]
APP = swift_source.app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class RunLogDockProgram(unittest.TestCase):
    # Every fixed case of the sizes and the remembered folding passes.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['RunLogDock.swift', 'PaneSplit.swift', 'SettingsStore.swift'], 'run_log_dock_check.swift')


class RunLogDockWiring(unittest.TestCase):
    def test_the_file_is_in_the_build_and_the_source_list(self):
        self.assertIn('"$apple_src/RunLogDock.swift"', BUILD)
        self.assertIn('RunLogDock.swift', swift_source.APP_FILES)

    # Each of the four tabs is wrapped in the dock; Remuxing keeps its column and uses the same pane.
    def test_every_tab_has_the_dock(self):
        for tab in ('joining', 'metadata', 'queue', 'properties'):
            self.assertIn('docked("%s")' % tab, APP, tab)
        self.assertIn('log: { RunLogPane(transcript: workflow.transcript', APP)
        self.assertIn('ThreePartColumn(', APP)

    # The old fixed or conditional log panes are gone, so no tab shows two logs.
    def test_the_old_log_panes_are_gone(self):
        self.assertNotIn('RemuxLogPane', APP)
        self.assertNotIn('DisclosureGroup("Run Log")', APP)

    # The Run Log window exists, shows the same log and has no "Open in Window" of its own.
    def test_the_run_log_window(self):
        self.assertIn('Window("Run Log", id: RunLogDockRules.windowID)', APP)
        self.assertIn('inWindow: true', APP)
        self.assertIn('openWindow(id: RunLogDockRules.windowID)', APP)

    # The bar's buttons are all there, each with words for VoiceOver or a tooltip.
    def test_the_bar_has_its_buttons(self):
        dock = (ROOT / 'src' / 'apple' / 'RunLogDock.swift').read_text(encoding='utf-8')
        for words in ('"Copy"', '"Copy for Support"', '"Follow Output"', '"Open in Window"', '"Open Logs"', 'Fold the Run Log away', 'Run log output'):
            self.assertIn(words, dock)
        self.assertIn('.accessibilityLabel(fold.wrappedValue ? "Show the Run Log" : "Fold the Run Log away")', dock)

    # A failure in a tab's own work opens that tab's log.
    def test_a_failure_opens_the_log(self):
        self.assertIn('openRunLog(forTab: "metadata")', APP)
        self.assertIn('openRunLog(forTab: "joining")', APP)
        self.assertIn('.onChange(of: attention)', (ROOT / 'src' / 'apple' / 'RunLogDock.swift').read_text(encoding='utf-8'))

    # The setting for the time on every line is in Settings and read where lines are added.
    def test_the_time_setting(self):
        self.assertIn('@AppStorage(RunLogDockRules.timesKey) private var runLogTimes = false', APP)
        self.assertIn('RunLogDockRules.timed(text, at: Date())', APP)

    # Joining no longer holds its own log, so its content scrolls when the window is short.
    def test_joining_scrolls_when_short(self):
        self.assertIn('ScrollsWhenCramped(minimumHeight: 660) { joiningContent }', APP)


if __name__ == '__main__':
    unittest.main()
