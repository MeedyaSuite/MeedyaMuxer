# Keeping the Mac awake while work runs, and what the Mac does when the queue is finished (#317, #318, D-148, D-149).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Window-less Swift programs: the assertion's lifecycle with a stand-in system and the real one read back with pmset, and
the rules and countdown of the finish action on a fake clock. Nothing is ever put to sleep, restarted or shut down, and
System Events is never asked. HOME and TMPDIR must be scratch folders when this runs."""
# Path handles file locations portably.
from pathlib import Path
# shutil.which finds the swiftc compiler on the PATH.
import shutil
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# subprocess runs the Swift compiler and the compiled check programs.
import subprocess
# sys lets us extend the import path.
import sys
# tempfile gives each build a scratch folder.
import tempfile
# unittest is the standard test framework.
import unittest

# Make the tests folder importable so preference_guard can be found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard runs a program while guarding the user's real preferences (HOME and TMPDIR must be scratch folders).
import preference_guard

# Project root: this file is in tests/, so parents[1] is the folder above it.
ROOT = Path(__file__).resolve().parents[1]
# Folder holding the Swift source files under test.
SRC = ROOT / 'src'
# Path of swiftc, or None when it is not installed (the Harnesses class is then skipped).
SWIFTC = shutil.which('swiftc')
# CPU architecture name (arm64 or x86_64) so the compile target matches this Mac.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# Text of the app's main source file, which the Source tests search for pinned snippets.
APP = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Text of the build script, which must declare the permission text and entitlements.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# Compiles the given app source files plus a small check program with swiftc, runs it, and asserts it printed DONE.
# case is the running TestCase (so assertions report against it), sources the app Swift files to include,
# check the name of the check program in tests/. Side effects: a scratch build folder, then a child process run.
def build_and_run(case, sources, check):
    # The compiled program and module cache live in a folder deleted afterwards.
    with tempfile.TemporaryDirectory() as folder:
        # Path of the compiled executable.
        program = Path(folder, 'check')
        # Compile with a generous 900 second cap, capturing output so a failure can be shown.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
             *[str(SRC / src_folder(name) / name) for name in sources], str(ROOT / 'tests' / 'memory_settings.swift'),
             str(ROOT / 'tests' / check), '-o', str(program)], capture_output=True, text=True, timeout=900)
        # The compile must succeed; the last 3000 characters of compiler output explain a failure.
        case.assertEqual(built.returncode, 0, built.stderr[-3000:])
        # Run the program through the preference guard with a 120 second cap, so the real system settings are not touched.
        ran = preference_guard.run(case, [program], timeout=120)
        # The program must exit with status 0; its output is shown on failure.
        case.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        # The check program prints DONE only after every assertion passed, so a missing DONE means it stopped early.
        case.assertIn('DONE', ran.stdout)


# Skip if swiftc is missing, because these tests compile Swift.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
# Protects the behaviour of two window-less Swift programs: the keep-awake assertion lifecycle and the finish action's rules
# and countdown (#317, #318, D-148, D-149). A failure means the Mac might stay awake or act (sleep, restart) at the wrong time.
class Harnesses(unittest.TestCase):
    # Scenario: the keep-awake assertion is taken once and released on success, failure, stop and quit. Failure means the Mac could be kept awake forever or let sleep mid-job.
    def test_the_assertion_is_taken_once_and_let_go_on_success_failure_stop_and_quit(self):
        # Build awake_check.swift against SettingsStore.swift and run it.
        build_and_run(self, ['SettingsStore.swift'], 'awake_check.swift')

    # Scenario: the finish action rules and its countdown on a fake clock. Failure means the wrong action or timing could happen when the queue ends.
    def test_the_finish_action_rules_and_countdown(self):
        # Build completion_check.swift against CompletionAction.swift and run it.
        build_and_run(self, ['CompletionAction.swift', 'SettingsStore.swift'], 'completion_check.swift')


# Protects the app wiring that cannot be run without the full app, by reading its Swift source as text and pinning key snippets.
# A failure means somebody changed the wiring (awake hold, settings, countdown safety); read the named snippet to see what moved.
class Source(unittest.TestCase):
    # Scenario: every kind of work holds the Mac awake and the app lets go at the end. Failure means a job type could run with the Mac free to sleep, or a hold could leak.
    def test_every_kind_of_work_holds_the_mac_awake_and_the_app_lets_go_at_the_end(self):
        # Cut out the body of refreshAwake() so the checks below look only there.
        refresh = APP[APP.index('private func refreshAwake()'):APP.index('/// Listen for the person asking')]
        # The conditions that decide 'something is running' and the hold and release calls.
        for needed in ('running || joining || inspecting || readingProperties || analysisProcess != nil',
                       'AwakeKeeper.shared.hold(', 'awakeHold = nil'):
            # Each snippet must be inside that function.
            self.assertIn(needed, refresh)
        # Property observers must call refreshAwake() whenever the state changes.
        for needed in ('didSet {\n            refreshAwake()', 'private var analysisProcess: Process? { didSet { refreshAwake() } }'):
            # Each must appear somewhere in the app source.
            self.assertIn(needed, APP)
        # Quitting must release every hold.
        self.assertIn('AwakeKeeper.shared.releaseAll()', APP[APP.index('func applicationWillTerminate'):])
        # The chapter editor must also hold the Mac awake while editing.
        self.assertIn('AwakeKeeper.shared.hold("editing chapters")', (SRC / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8'))
        # Read the keeper's source in SettingsStore.swift.
        keeper = (SRC / 'apple' / 'SettingsStore.swift').read_text(encoding='utf-8')
        # An older setting name must be gone.
        self.assertNotIn('idleDisplaySleepDisabled', keeper)
        # The log wording for holding is pinned.
        self.assertIn('Keeping the Mac awake', keeper)
        # The log wording for releasing is pinned.
        self.assertIn('No longer keeping the Mac awake', keeper)
        # The setting defaults to on when never set (the `?? true`).
        self.assertIn('store.object(forKey: Self.key) as? Bool ?? true', keeper)

    # Scenario: the General settings screen offers the awake and finish choices with safe defaults. Failure means a setting was removed or its default became unsafe.
    def test_the_settings_are_in_general_with_safe_defaults(self):
        # Cut out the GeneralSettings view source.
        general = APP[APP.index('private struct GeneralSettings'):APP.index('/// Stores opt-in defaults')]
        # Labels, defaults (keep awake on, also-if-failed off) and the warnings about forced shutdown, power cut and battery.
        for needed in ('Toggle("Keep the Mac awake while processing"', 'Picker("When all queued jobs finish"',
                       'Toggle("Also if some jobs failed"', 'private var keepAwake = true',
                       'CompletionChoice.nothing.rawValue', 'private var alsoIfFailed = false', 'Automation',
                       'forced shut down', 'power cut', 'on battery'):
            # Each must be present in the settings view.
            self.assertIn(needed, general)

    # Scenario: the finish action follows only a finished queue and uses the supported macOS way (System Events scripting). Failure means the Mac could be shut down at the wrong moment or by an unsupported method.
    def test_the_action_follows_only_a_finished_queue_and_asks_macos_the_supported_way(self):
        # Cut out the queue-running code that builds the outcome.
        run = APP[APP.index('let finished = QueueOutcome('):APP.index('/// Start the Python worker')]
        # The action fires only for a whole queue, not a single waiting job.
        self.assertIn('if includesWaiting { await finishQueue(finished) }', run)
        # A stop request counts as stopped.
        self.assertIn('stopped: stopped || stopRequested', run)
        # A join must never trigger the finish action.
        self.assertNotIn('finishQueue', APP[APP.index('func joinClips()'):APP.index('private func stopJoin(')])
        # Cut out the CompletionAlerts source.
        alerts = APP[APP.index('enum CompletionAlerts'):APP.index('/// A working folder an interrupted job left')]
        # The action is sent to System Events through NSAppleScript.
        self.assertIn('NSAppleScript(source: "tell application \\"System Events\\" to \\(word)")', alerts)
        # -1743 is the macOS error for 'not allowed to automate'; it must be handled.
        self.assertIn('-1743', alerts)
        # A refused permission has its own result case.
        self.assertIn('.notAllowed', alerts)
        # Forbidden unattended or forceful ways of shutting down must never appear.
        for forbidden in ('sudo', 'shutdown(8)', '/sbin/shutdown', 'Process()', 'killall', 'kill(', 'forceTerminate', 'AuthorizationExecute'):
            # None of them may be in the alerts source.
            self.assertNotIn(forbidden, alerts)
        # The Cancel button answers Return, so a stray Return cancels rather than acts.
        self.assertIn('alert.addButton(withTitle: "Cancel").keyEquivalent = "\\r"', alerts)
        # Pin the announcement hook for accessibility.
        self.assertIn('announcementRequested', alerts)
        # The countdown timer is stopped when done.
        self.assertIn('timer.invalidate()', alerts)
        # It is looked at again after the countdown, and the queue screen can choose for one run.
        # Order check: the countdown happens before the chosen action is performed.
        self.assertLess(APP.index('let ending = await CompletionAlerts.countdown'), APP.index('CompletionAlerts.perform(chosen)'))
        # The queue screen can choose an action for one run.
        self.assertIn('Picker("When finished", selection: $workflow.finishOverride)', APP)

    # Scenario: a shutdown, restart or logout requested by macOS stops the job and cleans up. Failure means a job could be killed half-written or block the shutdown.
    def test_a_shutdown_restart_or_logout_stops_the_job_and_cleans_up(self):
        # Listen for macOS's power-off notice, record when, and remove the observer later.
        for needed in ('NSWorkspace.willPowerOffNotification', 'powerOffAsked = Date()', 'removeObserver(powerObserver)',
                       'Workflow.shared.canStop && Workflow.shared.powerOffRequested'):
            # Each snippet must be in the app source.
            self.assertIn(needed, APP)
        # Look only at the termination code.
        terminate = APP[APP.index('Workflow.shared.canStop && Workflow.shared.powerOffRequested'):]
        # Stop-and-quit must be tried before the 'Stop and Quit' prompt is shown.
        self.assertLess(terminate.index('stopThenQuit()'), terminate.index('"Stop and Quit"'))

    # Scenario: a denied Automation permission greys out choices and explains, without prompting. Failure means the app could nag or silently pick another action.
    def test_a_denied_permission_greys_out_the_choices_and_says_why_without_prompting(self):
        # Cut out the AutomationModel source.
        model = APP[APP.index('final class AutomationModel'):APP.index('/// The countdown window and the call to macOS')]
        # The check asks permission with prompting off (the final false).
        self.assertIn('AEDeterminePermissionToAutomateTarget(&address, typeWildCard, typeWildCard, false)', model)
        # The target is System Events.
        self.assertIn('com.apple.systemevents', model)
        # The checker is replaceable so tests can fake it.
        self.assertIn('static var checker: () -> AutomationStatus', model)
        # It refreshes when the app becomes active again.
        self.assertIn('NSApplication.didBecomeActiveNotification', model)
        # The observer is removed to avoid leaks.
        self.assertIn('NotificationCenter.default.removeObserver(observer)', model)
        # A weak self avoids a retain cycle.
        self.assertIn('[weak self]', model)
        # The model is stopped when the app terminates.
        self.assertIn('AutomationModel.shared.stop()', APP[APP.index('func applicationWillTerminate'):])
        # And started at launch.
        self.assertIn('AutomationModel.shared.start()', APP)
        # Settings, the queue screen and the run itself all follow it.
        # Cut out the General settings view again.
        general = APP[APP.index('private struct GeneralSettings'):APP.index('/// Stores opt-in defaults')]
        # Labels, buttons and the refresh call that follow the permission status.
        for needed in ('CompletionAvailability.label(choice, automation.status)', 'CompletionAvailability.isAvailable(choice, automation.status)',
                       'Button("Open Automation Settings…")', 'AutomationStatus.settingsAddress', 'accessibilityHint', 'automation.refresh()'):
            # Each must appear in the settings view.
            self.assertIn(needed, general)
        # The queue and settings both have the Picker.
        self.assertEqual(APP.count('Picker("When finished"'), 2)
        # Both screens offer the Allow button.
        self.assertEqual(APP.count('Button("Allow in System Settings…")'), 2)
        # The run itself consults the checker.
        self.assertIn('permission: AutomationModel.checker()', APP)
        # A denied choice is never swapped for another.
        # Look only at finishQueue.
        self.assertNotIn('choice = .nothing', APP[APP.index('fileprivate func finishQueue'):APP.index('/// What macOS allows')])

    # Scenario: the countdown cannot answer another dialog, and no unattended path moves files to the trash. Failure means a stray click could be answered by the app, or files could be trashed without the person present.
    def test_the_countdown_cannot_answer_another_question_and_no_unattended_path_trashes(self):
        # Every Swift source file is checked, in sorted order for stable output.
        for path in sorted((SRC / 'apple').glob('*.swift')):
            # Read this file.
            text = path.read_text(encoding='utf-8')
            # Simulated clicking is banned everywhere, so the app cannot press other windows' buttons.
            self.assertNotIn('performClick', text, path.name)
            # Forcing a modal loop to stop is banned too.
            self.assertNotIn('stopModal', text, path.name)
        # Cut out the CompletionAlerts source.
        alerts = APP[APP.index('enum CompletionAlerts'):APP.index('/// A working folder an interrupted job left')]
        # The countdown uses a sheet on its own window, closes only that sheet and reports when there is no window.
        for needed in ('guard gate.begin("countdown") else { return .busy }', 'beginSheetModal(for: window)',
                       'window.endSheet(alert.window, returnCode:', 'CountdownEnding.ending(response: response, goResponses: [doNow, due])',
                       'CountdownWindow.find(', 'appIsHidden: NSApp.isHidden', 'return .noWindow'):
            # Each snippet must be there.
            self.assertIn(needed, alerts)
        # A blocking modal loop must not be used for the countdown.
        self.assertNotIn('runModal', alerts)
        # Cut out the leftover-files offer.
        offer = APP[APP.index('private func offerLeftoversSoon'):APP.index('func findLeftovers')]
        # Only one prompt at a time, and moving to the trash needs the person's second-button choice.
        for needed in ('guard !presentingLeftovers else { return }', 'CompletionAlerts.gate.begin("leftover")',
                       'let moves = alert.runModal() == .alertSecondButtonReturn', 'guard moves, let script = engine'):
            # Each snippet must be in the offer.
            self.assertIn(needed, offer)
        # There is exactly one place that runs the trash command.
        self.assertEqual(APP.count('"--leftover-trash"'), 1)

    # Scenario: the counts of processed, failed and review items are separate. Failure means a failed job could be counted as completed.
    def test_the_queue_counts_are_kept_apart(self):
        # The outcome is built from separate counts.
        self.assertIn('QueueOutcome(processed: count, failures: failures, reviews: reviews', APP)
        # The action source must not have a combined 'completed' count.
        self.assertNotIn('completed:', (SRC / 'apple' / 'CompletionAction.swift').read_text(encoding='utf-8'))

    # Scenario: a power-off request that was cancelled is forgotten after 30 seconds. Failure means the app could quit later because of an old request.
    def test_a_request_to_power_off_that_someone_cancels_does_not_last(self):
        # Requests older than 30 seconds are ignored.
        self.assertIn('Date().timeIntervalSince($0) < 30', APP)
        # The flag is never set permanently.
        self.assertNotIn('powerOffRequested = true', APP)

    # Scenario: at launch the don't-ask-again setting is read before the install place is shown, and the check runs off the main thread. Failure means someone who declined is asked again, or the app freezes at start.
    def test_the_launch_question_checks_dont_ask_again_before_the_signature_and_off_the_main_thread(self):
        # Cut out the launch routine.
        launch = APP[APP.index('static func atLaunch()'):APP.index('/// Eject the disk image')]
        # Order check: declined key first, then the placement.
        self.assertLess(launch.index('InstallPlace.declinedKey'), launch.index('InstallPlace.place('))
        # The check runs in a detached background task.
        self.assertIn('Task.detached', launch)

    # Scenario: the permission the action needs is declared in the build and signed in. Failure means macOS would silently refuse the action in a built app.
    def test_the_permission_the_action_needs_is_declared_and_signed_in(self):
        # The explanation text key must be in the Info.plist the build writes.
        self.assertIn('<key>NSAppleEventsUsageDescription</key>', BUILD)
        # The code-signing step must apply the entitlements file.
        self.assertIn('--entitlements "$apple_src/MeedyaMuxer.entitlements" "$bundle"', BUILD)
        # The entitlements file must allow Apple events.
        self.assertIn('com.apple.security.automation.apple-events', (SRC / 'apple' / 'MeedyaMuxer.entitlements').read_text(encoding='utf-8'))
        # The action source must be in the build's compile list.
        for name in ('CompletionAction.swift',):
            # It is named in the build script.
            self.assertIn(name, BUILD)


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
