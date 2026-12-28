# The join check in three parts: the frozen request, the check, finishing the job (build 102, step J2, D-522).
# A failure means the join check changed what it asks, in what order, or what it keeps, or a Stop could no longer end a check.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Source rules for how the app uses src/apple/JoinChecking.swift, and a compiled check of its pure rules."""
import re
import shutil
import sys
import unittest
from pathlib import Path

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_completion_action as harness
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
PURE = (ROOT / 'src' / 'apple' / 'JoinChecking.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


def function(text, signature):
    """The text of one function, from its header to the closing brace at the same indent (4 spaces inside the app class)."""
    start = text.index(signature)
    return text[start:text.index('\n    }\n', start)]


class JoinCheckingSource(unittest.TestCase):
    # Scenario: the file is compiled into the app and found by the source-reading tests. A failure means the app would not build.
    def test_the_file_is_in_the_build_and_the_source_reader(self):
        self.assertIn('"$apple_src/JoinChecking.swift"', BUILD)
        self.assertIn('struct JoinRequest', app_source())

    # Scenario: there is one call site of the dry run, and it is the check, not a window. A failure means a second way of asking
    # could skip a protection, or the check could show a window.
    def test_one_dry_run_call_site_and_no_windows_in_the_check(self):
        self.assertEqual(app_source().count('["--join-check"'), 1)
        self.assertEqual(PURE.count('["--join-check"'), 1)
        for window in ('NSAlert', 'NSApplication', 'runModal', 'import AppKit', 'import SwiftUI'):
            self.assertNotIn(window, PURE)
        # The three parts are there, by their names.
        for name in ('struct JoinRequest', 'func runJoinCheck(', 'func finishJoin(', 'enum JoinCheckOutcome', 'final class SeparateStop'):
            self.assertIn(name, PURE)

    # Scenario: the order is kept: space before any question, the Auro-3D findings remembered before the speaker question and
    # after the last comparison, and the pairing before the speakers. A failure means the order changed.
    def test_the_order_of_the_check(self):
        check = PURE[PURE.index('func runJoinCheck('):]
        self.assertLess(check.index('check.space'), check.index('check.pairing'))
        self.assertLess(check.index('check.pairing'), check.index('check.askSpeakers'))
        self.assertLess(check.index('answers.rememberAuro(check)'), check.index('.speakers('))
        self.assertGreater(check.rindex('answers.rememberAuro(check)'), check.index('.speakers('))
        self.assertLess(check.rindex('answers.rememberAuro(check)'), check.rindex('check.space'))
        self.assertLess(check.rindex('check.space'), check.index('cannotBeJoined'))

    # Scenario: the driver asks everything in ONE review window (D-522): the checkOnly branch first, then the driver's first check, the
    # window only when something needs an answer, and the frozen answers from the window's state. Every way out is a return of stopJoin.
    # A failure means a question came back as a pop-up, a way out could leave the busy flags set, or the job could be made without the window.
    def test_the_driver_asks_in_one_window_and_stops_through_stopjoin(self):
        driver = function(APP, 'private func checkJoin(')
        order = ['runJoinCheck(', 'JoinReviewDriver(request: request', 'driver.begin()', 'JoinReviewState(first: first)', 'state.needsWindow',
                 'joinReview = model', 'model.decision()', 'driver.finish(state: state)', 'finishJoin(']
        positions = [driver.index(name) for name in order]
        self.assertEqual(positions, sorted(positions))
        # None of the old pop-ups is left anywhere in the app.
        for old in ('choosePairing(', 'chooseSpeakers(', 'chooseTrackConversions(', 'chooseAudioConversion(', 'approveJoinLosses(',
                    'approveLeftOut(', 'approveKeyframeStarts(', 'ConversionPrompt'):
            self.assertNotIn(old, app_source())
        # A way out is a return of stopJoin: no bare return inside the task.
        task = '\n'.join(line for line in driver[driver.index('Task {'):].splitlines() if not line.strip().startswith('//'))
        self.assertEqual(re.findall(r'\breturn(?! stopJoin)(?! proceed)', task), [])
        self.assertEqual(task.count('proceed('), 1)
        # Each decision of the window ends the check in its own way, and Join alone goes on.
        for decision in ('case .cancel: return stopJoin(cancelled)', 'case .useMKV: return stopJoin(Self.joinSwitchingWords, thenUseMKV: true)',
                         'case .refused(let refusal): return stopJoin(refusal, clips: request.clips)', 'case .join: state = model.state'):
            self.assertIn(decision, task)

    # Scenario: every check goes through the one separate-process runner, with a Stop handle when it is not beside a queue,
    # and copies its lines to the Run Log. A failure means Stop would not end a check or its lines would be lost.
    def test_every_check_goes_through_run_separately_with_a_stop_handle(self):
        everything = app_source()
        self.assertIn('joinCheckStop?.request()', function(APP, 'private func stopRunningJob('))
        runner = function(APP, 'private func joinWorkerRunner(')
        self.assertIn('runSeparately(script, arguments: arguments, name: name, stop: stop)', runner)
        # Beside a queue the review's Cancel has a Stop handle of its own; otherwise the Stop button's.
        self.assertIn('let stopper = beside ? SeparateStop() : joinCheckStop', function(APP, 'private func checkJoin('))
        self.assertIn('stop: SeparateStop?', runner)
        self.assertIn('copyToRunLog(result', runner)
        separate = function(APP, 'private func runSeparately(')
        self.assertIn('stop?.attach(worker)', separate)
        self.assertIn('stop?.detach()', separate)
        # The old streaming run is no longer used for the join check.
        self.assertNotIn('joinCheck: {', everything)
        self.assertIn('joinCheckStop = nil', function(APP, 'private func stopJoin(_ message: String)'))

    # Scenario: the frozen request is captured when Join is pressed, from the tab, and everything in it is a constant.
    # A failure means a later edit to the list could change a running check.
    def test_the_request_is_captured_once_and_holds_constants(self):
        request = PURE[PURE.index('struct JoinRequest'):PURE.index('struct JoinAnswers')]
        # Every stored property is a constant; the only vars are computed (they end in a brace) or inside functions.
        self.assertEqual(re.findall(r'^    var [^\n{]*$', request, re.M), [])
        self.assertEqual(function(APP, 'private func checkJoin(').count('joinRequest(planned: planned, beside: beside)'), 1)


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class JoinCheckingProgram(unittest.TestCase):
    # Scenario: compile the pure parts with canned worker lines and run them.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['JoinChecking.swift', 'JoinRefusal.swift', 'JoinAudioChoice.swift', 'JoinSoundDrift.swift', 'LossNotice.swift', 'SettingsStore.swift'],
                              'join_checking_check.swift')
