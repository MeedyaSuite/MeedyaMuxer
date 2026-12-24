# The Time Machine drive feature (D-341, D-342, issue #537).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for where the app asks and stops a Time Machine backup, and a compiled check of the pure rules in
src/apple/TimeMachineDrive.swift against fixtures. The real tmutil and diskutil are never called and the app is not launched."""
import re
import shutil
import sys
import unittest
from pathlib import Path

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_completion_action as harness

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
PURE = (ROOT / 'src' / 'apple' / 'TimeMachineDrive.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


class TimeMachineSourceRules(unittest.TestCase):
    # Scenario: the app must never turn Time Machine off or ask for an administrator. A failure means a path that could.
    def test_nothing_turns_time_machine_off_or_asks_for_a_password(self):
        # The pure file, and the app's own Time Machine code between its marker and the next function.
        start = APP.index('// MARK: Time Machine drive')
        app_part = APP[start:APP.index('/// Runs every waiting remux job one after another.')]
        for text in (PURE, app_part):
            code = '\n'.join(line for line in text.splitlines() if not line.strip().startswith('//'))
            for banned in ('disable', 'sudo', 'osascript', 'administrator privileges', 'NSAppleScript', 'AuthorizationCreate'):
                self.assertNotIn(banned, code, banned)
        # The only tmutil commands the app uses.
        self.assertEqual(sorted(set(re.findall(r'tmutil, \["([a-z]+)"', PURE))), ['destinationinfo', 'status', 'stopbackup'])

    # Scenario: no network code in the feature. A failure means something could reach out from a job.
    def test_there_is_no_network_code(self):
        for banned in ('URLSession', 'URLRequest', 'NWConnection', 'CFNetwork'):
            self.assertNotIn(banned, PURE)

    def test_the_file_is_in_the_app_build(self):
        self.assertIn('"$apple_src/TimeMachineDrive.swift"', BUILD)
        self.assertTrue((ROOT / 'src' / 'apple' / 'TimeMachineDrive.swift').is_file())

    # Scenario: the setting and the dialog use the owner's words (D-342) and Leave It Running is the default button.
    def test_the_words_and_the_default_button(self):
        self.assertIn('"Stop a running Time Machine backup when a job saves to the Time Machine drive"', PURE)
        self.assertIn('"Off: you are asked each time. On: the backup running at the time is stopped without asking. "', PURE)
        self.assertIn('"Time Machine stays on, and macOS may start another backup later. No administrator password is needed."', PURE)
        self.assertIn('"Time Machine backs up to the drive this job saves to"', PURE)
        self.assertIn('"Leave It Running"', PURE)
        self.assertIn('"Stop the Backup"', PURE)
        self.assertIn('"Always do this (Settings, General)"', PURE)
        ask = function('private func askAboutTimeMachine(')
        # The first button added is the default one.
        self.assertLess(ask.index('leaveButton'), ask.index('stopButton'))
        self.assertIn('showsSuppressionButton = true', ask)

    # Scenario: the setting sits in Settings > General, under Keep awake, and is off by default.
    def test_the_setting_is_in_general_under_keep_awake_and_off_by_default(self):
        general = APP[APP.index('private struct GeneralSettings'):]
        self.assertIn('@AppStorage(TimeMachineRules.settingKey) private var stopTimeMachine = false', general)
        self.assertLess(general.index('Keep the Mac awake while processing'), general.index('TimeMachineText.settingTitle'))
        self.assertLess(general.index('TimeMachineText.settingTitle'), general.index('When all queued jobs finish'))

    # Scenario: the checks run at add, at queue start, at job start and at job end. A failure means a way in skips one.
    def test_the_checks_are_wired_in_at_each_moment(self):
        # The look-up runs away from the window (#542): each way in queues the job and then starts the question.
        self.assertIn('askTimeMachineSoon(for: jobs)', function('private func appendToQueue('))
        self.assertIn('askTimeMachineSoon(for: [job])', function('private func keepJoinForQueue('))
        self.assertIn('askTimeMachineSoon(for: [metadataJob])', APP[APP.index('func queueMetadataSave('):])
        self.assertIn('await askTimeMachineForWaitingJobs()', function('func runQueue(keepingLog'))
        loop = function('private func startRun(')
        self.assertLess(loop.index('prepareTimeMachine('), loop.index('success = await run(script'))
        self.assertIn('runNow: !includesWaiting', loop)
        self.assertIn('noteTimeMachineAtJobEnd()', loop)
        self.assertLess(loop.index('noteTimeMachineAtJobEnd()'), loop.index('JobBanner.finish('))
        # A job that was stopped and put back keeps its answer: the answer is a field of the job itself.
        self.assertIn('var timeMachineAnswer: TimeMachineAnswer? = nil', APP)

    # Scenario: a stop is only ever made with permission: the setting, the job's own yes, or the person's answer just now.
    def test_a_stop_needs_permission(self):
        self.assertIn('TimeMachineCheck.stopRunningBackup', function('private func prepareTimeMachine('))
        prepare = function('private func prepareTimeMachine(')
        self.assertIn('TimeMachineRules.atJobStart(', prepare)
        self.assertIn('case .stop:', prepare)
        self.assertEqual(APP.count('TimeMachineCheck.stopRunningBackup'), 1)


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class TimeMachineProgram(unittest.TestCase):
    # Scenario: compile the pure rules with their fixed cases and run them (fake runner, fixtures, MemorySettings).
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['TimeMachineDrive.swift', 'SettingsStore.swift'], 'time_machine_check.swift')


class TimeMachineFixtures(unittest.TestCase):
    # Scenario: the fixtures hold no real names or IDs, and the running status is marked as not captured.
    def test_fixtures_are_clean_and_the_running_one_is_marked(self):
        folder = ROOT / 'tests' / 'fixtures' / 'time_machine'
        self.assertTrue((folder / 'status_running_NOT_CAPTURED.plist').is_file())
        text = '\n'.join(path.read_text(encoding='utf-8') for path in folder.iterdir())
        for personal in ('Lance', 'MacStudio', '5181A7C6', '7C743ADF', '9551409E', 'B19946E0'):
            self.assertNotIn(personal, text)


if __name__ == '__main__':
    unittest.main()
