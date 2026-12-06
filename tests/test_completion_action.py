# Keeping the Mac awake while work runs, and what the Mac does when the queue is finished (#317, #318, D-148, D-149).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Window-less Swift programs: the assertion's lifecycle with a stand-in system and the real one read back with pmset, and
the rules and countdown of the finish action on a fake clock. Nothing is ever put to sleep, restarted or shut down, and
System Events is never asked. HOME and TMPDIR must be scratch folders when this runs."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
APP = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


def build_and_run(case, sources, check):
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder, 'check')
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
             *[str(SRC / name) for name in sources], str(ROOT / 'tests' / 'memory_settings.swift'),
             str(ROOT / 'tests' / check), '-o', str(program)], capture_output=True, text=True, timeout=900)
        case.assertEqual(built.returncode, 0, built.stderr[-3000:])
        ran = preference_guard.run(case, [program], timeout=120)
        case.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        case.assertIn('DONE', ran.stdout)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Harnesses(unittest.TestCase):
    def test_the_assertion_is_taken_once_and_let_go_on_success_failure_stop_and_quit(self):
        build_and_run(self, ['SettingsStore.swift'], 'awake_check.swift')

    def test_the_finish_action_rules_and_countdown(self):
        build_and_run(self, ['CompletionAction.swift', 'SettingsStore.swift'], 'completion_check.swift')


class Source(unittest.TestCase):
    def test_every_kind_of_work_holds_the_mac_awake_and_the_app_lets_go_at_the_end(self):
        refresh = APP[APP.index('private func refreshAwake()'):APP.index('/// Listen for the person asking')]
        for needed in ('running || joining || inspecting || readingProperties || analysisProcess != nil',
                       'AwakeKeeper.shared.hold(', 'awakeHold = nil'):
            self.assertIn(needed, refresh)
        for needed in ('didSet {\n            refreshAwake()', 'private var analysisProcess: Process? { didSet { refreshAwake() } }'):
            self.assertIn(needed, APP)
        self.assertIn('AwakeKeeper.shared.releaseAll()', APP[APP.index('func applicationWillTerminate'):])
        self.assertIn('AwakeKeeper.shared.hold("editing chapters")', (SRC / 'ChapterEditor.swift').read_text(encoding='utf-8'))
        keeper = (SRC / 'SettingsStore.swift').read_text(encoding='utf-8')
        self.assertNotIn('idleDisplaySleepDisabled', keeper)
        self.assertIn('Keeping the Mac awake', keeper)
        self.assertIn('No longer keeping the Mac awake', keeper)
        self.assertIn('store.object(forKey: Self.key) as? Bool ?? true', keeper)

    def test_the_settings_are_in_general_with_safe_defaults(self):
        general = APP[APP.index('private struct GeneralSettings'):APP.index('/// Stores opt-in defaults')]
        for needed in ('Toggle("Keep the Mac awake while processing"', 'Picker("When all queued jobs finish"',
                       'Toggle("Also if some jobs failed"', 'private var keepAwake = true',
                       'CompletionChoice.nothing.rawValue', 'private var alsoIfFailed = false', 'Automation',
                       'forced shut down', 'power cut', 'on battery'):
            self.assertIn(needed, general)

    def test_the_action_follows_only_a_finished_queue_and_asks_macos_the_supported_way(self):
        run = APP[APP.index('let finished = QueueOutcome('):APP.index('/// Start the Python worker')]
        self.assertIn('if includesWaiting { await finishQueue(finished) }', run)
        self.assertIn('stopped: stopped || stopRequested', run)
        self.assertNotIn('finishQueue', APP[APP.index('func joinClips()'):APP.index('private func stopJoin(')])
        alerts = APP[APP.index('enum CompletionAlerts'):APP.index('/// A working folder an interrupted job left')]
        self.assertIn('NSAppleScript(source: "tell application \\"System Events\\" to \\(word)")', alerts)
        self.assertIn('-1743', alerts)
        self.assertIn('.notAllowed', alerts)
        for forbidden in ('sudo', 'shutdown(8)', '/sbin/shutdown', 'Process()', 'killall', 'kill(', 'forceTerminate', 'AuthorizationExecute'):
            self.assertNotIn(forbidden, alerts)
        self.assertIn('alert.addButton(withTitle: "Cancel").keyEquivalent = "\\r"', alerts)
        self.assertIn('announcementRequested', alerts)
        self.assertIn('timer.invalidate()', alerts)
        # It is looked at again after the countdown, and the queue screen can choose for one run.
        self.assertLess(APP.index('let ending = await CompletionAlerts.countdown'), APP.index('CompletionAlerts.perform(chosen)'))
        self.assertIn('Picker("When finished", selection: $workflow.finishOverride)', APP)

    def test_a_shutdown_restart_or_logout_stops_the_job_and_cleans_up(self):
        for needed in ('NSWorkspace.willPowerOffNotification', 'powerOffAsked = Date()', 'removeObserver(powerObserver)',
                       'Workflow.shared.canStop && Workflow.shared.powerOffRequested'):
            self.assertIn(needed, APP)
        terminate = APP[APP.index('Workflow.shared.canStop && Workflow.shared.powerOffRequested'):]
        self.assertLess(terminate.index('stopThenQuit()'), terminate.index('"Stop and Quit"'))

    def test_a_denied_permission_greys_out_the_choices_and_says_why_without_prompting(self):
        model = APP[APP.index('final class AutomationModel'):APP.index('/// The countdown window and the call to macOS')]
        self.assertIn('AEDeterminePermissionToAutomateTarget(&address, typeWildCard, typeWildCard, false)', model)
        self.assertIn('com.apple.systemevents', model)
        self.assertIn('static var checker: () -> AutomationStatus', model)
        self.assertIn('NSApplication.didBecomeActiveNotification', model)
        self.assertIn('NotificationCenter.default.removeObserver(observer)', model)
        self.assertIn('[weak self]', model)
        self.assertIn('AutomationModel.shared.stop()', APP[APP.index('func applicationWillTerminate'):])
        self.assertIn('AutomationModel.shared.start()', APP)
        # Settings, the queue screen and the run itself all follow it.
        general = APP[APP.index('private struct GeneralSettings'):APP.index('/// Stores opt-in defaults')]
        for needed in ('CompletionAvailability.label(choice, automation.status)', 'CompletionAvailability.isAvailable(choice, automation.status)',
                       'Button("Open Automation Settings…")', 'AutomationStatus.settingsAddress', 'accessibilityHint', 'automation.refresh()'):
            self.assertIn(needed, general)
        self.assertEqual(APP.count('Picker("When finished"'), 2)
        self.assertEqual(APP.count('Button("Allow in System Settings…")'), 2)
        self.assertIn('permission: AutomationModel.checker()', APP)
        # A denied choice is never swapped for another.
        self.assertNotIn('choice = .nothing', APP[APP.index('fileprivate func finishQueue'):APP.index('/// What macOS allows')])

    def test_the_countdown_cannot_answer_another_question_and_no_unattended_path_trashes(self):
        for path in sorted(SRC.glob('*.swift')):
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('performClick', text, path.name)
            self.assertNotIn('stopModal', text, path.name)
        alerts = APP[APP.index('enum CompletionAlerts'):APP.index('/// A working folder an interrupted job left')]
        for needed in ('guard gate.begin("countdown") else { return .busy }', 'beginSheetModal(for: window)',
                       'window.endSheet(alert.window, returnCode:', 'CountdownEnding.ending(response: response, goResponses: [doNow, due])',
                       'CountdownWindow.find(', 'appIsHidden: NSApp.isHidden', 'return .noWindow'):
            self.assertIn(needed, alerts)
        self.assertNotIn('runModal', alerts)
        offer = APP[APP.index('private func offerLeftoversSoon'):APP.index('func findLeftovers')]
        for needed in ('guard !presentingLeftovers else { return }', 'CompletionAlerts.gate.begin("leftover")',
                       'let moves = alert.runModal() == .alertSecondButtonReturn', 'guard moves, let script = engine'):
            self.assertIn(needed, offer)
        self.assertEqual(APP.count('"--leftover-trash"'), 1)

    def test_the_queue_counts_are_kept_apart(self):
        self.assertIn('QueueOutcome(processed: count, failures: failures, reviews: reviews', APP)
        self.assertNotIn('completed:', (SRC / 'CompletionAction.swift').read_text(encoding='utf-8'))

    def test_a_request_to_power_off_that_someone_cancels_does_not_last(self):
        self.assertIn('Date().timeIntervalSince($0) < 30', APP)
        self.assertNotIn('powerOffRequested = true', APP)

    def test_the_launch_question_checks_dont_ask_again_before_the_signature_and_off_the_main_thread(self):
        launch = APP[APP.index('static func atLaunch()'):APP.index('/// Eject the disk image')]
        self.assertLess(launch.index('InstallPlace.declinedKey'), launch.index('InstallPlace.place('))
        self.assertIn('Task.detached', launch)

    def test_the_permission_the_action_needs_is_declared_and_signed_in(self):
        self.assertIn('<key>NSAppleEventsUsageDescription</key>', BUILD)
        self.assertIn('--entitlements "$sources/MeedyaMuxer.entitlements" "$bundle"', BUILD)
        self.assertIn('com.apple.security.automation.apple-events', (SRC / 'MeedyaMuxer.entitlements').read_text(encoding='utf-8'))
        for name in ('CompletionAction.swift',):
            self.assertIn(name, BUILD)


if __name__ == '__main__':
    unittest.main()
