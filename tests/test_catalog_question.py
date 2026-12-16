# The Swift half of the unsure-lookup question sheet (D-305, issue #433).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""A window-less Swift program for the message rules, and source-text pins for how the app wires the answer channel."""
# Path builds file paths that work from any folder the tests are started in.
from pathlib import Path
# re finds the parts of the Swift source the pins read.
import re
# shutil.which finds swiftc so the Swift test can be skipped when it is missing.
import shutil
# sys lets the file put the tests folder on the import path.
import sys
# unittest is the test framework.
import unittest

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The sibling module owns the helper that compiles and runs a small Swift check program.
import test_completion_action as harness

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# The app source, read as text by the pins.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()


# Protects the question's messages: a line is a question only with this run's token, answers are exactly the JSON the
# worker reads, old question numbers are ignored, the end line closes the sheet, and a dropped question gives a skip.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class QuestionRules(unittest.TestCase):
    # Scenario: compile CatalogQuestion.swift with the check program and run it.
    # A failure means a message rule no longer holds, or the build broke.
    def test_messages_answers_and_state(self):
        # build_and_run compiles the listed Swift files plus the check program and fails the test on a non-zero exit.
        harness.build_and_run(self, ['CatalogQuestion.swift', 'CatalogChoices.swift', 'SettingsStore.swift', 'ResizableSheet.swift'],
                              'catalog_question_check.swift')


# The text of run(): the part of the app that starts the worker and writes its input.
def run_function():
    # From the signature to the end of its catch block.
    start = APP.index('private func run(_ script: URL, arguments: [String], name: String')
    # The next top-level type after Workflow ends the function.
    end = APP.index('/// This class is the macOS alert (NSAlert) side of the install-or-move offer', start)
    # The source text between.
    return APP[start:end]


# Protects the wiring the Swift check cannot run: it reads the app source as text, because nothing here starts the real
# app. A failure means the answer channel no longer behaves as D-305 says.
class Wiring(unittest.TestCase):
    # Scenario: the settings line must end in a newline, whether or not answers follow.
    def test_the_settings_line_ends_in_a_newline(self):
        # The write of the settings plus a newline.
        self.assertIn('try input.write(contentsOf: settings + Data("\\n".utf8))', run_function())

    # Scenario: a write to a dead worker must not kill the app.
    def test_writing_to_a_dead_worker_cannot_end_the_app(self):
        # The descriptor has SIGPIPE switched off before any write.
        text = run_function()
        self.assertIn('fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)', text)
        # And that comes before the settings are written.
        self.assertLess(text.index('F_SETNOSIGPIPE'), text.index('try input.write(contentsOf: settings'))

    # Scenario: the input is closed, and the question forgotten, on every way out of run().
    def test_the_input_is_closed_in_a_defer(self):
        # The defer names both jobs.
        text = run_function()
        match = re.search(r'defer \{[^{}]*endCatalogChannel\(token: runToken\)[^{}]*if !inputClosed \{ try\? input\.close\(\) \}[^{}]*\}', text)
        self.assertIsNotNone(match, 'the defer that skips, forgets and closes is missing')
        # It is set up before the first write, so even a failed write closes it.
        self.assertLess(match.start(), text.index('try input.write(contentsOf: settings'))

    # Scenario: the answers flag is sent only when the lookup may ask, and without it the input is closed at once.
    def test_answers_are_asked_for_only_when_a_lookup_may_ask(self):
        text = run_function()
        self.assertIn('let asksInApp = CatalogNeed.asksInApp(arguments: arguments)', text)
        self.assertIn('if asksInApp { workerSettings["answers"] = "app" }', text)
        # The input stays open only in that case.
        self.assertRegex(text, r'if asksInApp \{[^}]*catalogAnswerHandle = input[^}]*\} else \{[^}]*inputClosed = true[^}]*try\? input\.close\(\)')

    # Scenario: the token is checked before a question or an end line is believed.
    def test_the_token_is_checked(self):
        text = run_function()
        self.assertIn('CatalogQuestion.parse(line: line, token: runToken)', text)
        self.assertIn('CatalogQuestion.parseEnd(line: line, token: runToken)', text)
        # The parser itself goes through the shared token check.
        source = (ROOT / 'src' / 'apple' / 'CatalogQuestion.swift').read_text()
        self.assertEqual(source.count('CatalogChoices.body(of:'), 3)
        # A line with a wrong token is logged as ignored.
        self.assertIn('A line that looked like a catalog message was ignored', text)

    # Scenario: every way a question is dropped without an answer sends a skip first.
    def test_a_dropped_question_sends_skip_first(self):
        # The one drop routine sends the skip line, and clears the state only after.
        drop = APP[APP.index('private func dropCatalogQuestion()'):]
        drop = drop[:drop.index('\n    }\n')]
        self.assertIn('if let skip = catalogAsk.dropWithoutAnswer() { sendCatalogLine(skip) }', drop)
        # Stop and quit-and-stop go through stopRunningJob, which drops the question before it terminates the worker.
        stop = APP[APP.index('private func stopRunningJob()'):]
        stop = stop[:stop.index('\n    }\n')]
        self.assertIn('dropCatalogQuestion()', stop)
        self.assertLess(stop.index('dropCatalogQuestion()'), stop.index('worker.terminate()'))
        # The end of a run drops it too.
        end = APP[APP.index('private func endCatalogChannel(token: String)'):]
        end = end[:end.index('\n    }\n')]
        self.assertIn('dropCatalogQuestion()', end)
        # And the state type produces the skip line.
        source = (ROOT / 'src' / 'apple' / 'CatalogQuestion.swift').read_text()
        self.assertIn('CatalogAnswer.skip.line(questionID: open.id)', source)

    # Scenario: the sheet never raises the window by itself, and the Dock bounce is critical.
    def test_the_app_is_never_brought_to_the_front(self):
        # Slice out the attention routine.
        text = APP[APP.index('private func askForAttention(file: String)'):]
        text = text[:text.index('\n    }\n')]
        self.assertIn('requestUserAttention(.criticalRequest)', text)
        self.assertIn('guard !NSApplication.shared.isActive else { return }', text)
        for forbidden in ('activate(', 'bringToFront', 'makeKeyAndOrderFront', 'orderFront'):
            self.assertNotIn(forbidden, text)
        # The notification words.
        self.assertIn('A lookup needs your answer: ', text)

    # Scenario: the sheet is shown from the main window root and waits while another sheet or question holds the window.
    def test_the_sheet_waits_for_other_sheets_and_the_gate(self):
        # The visibility rule names every other sheet and the gate.
        rule = APP[APP.index('var catalogSheetVisible: Bool {'):]
        rule = rule[:rule.index('\n    }\n')]
        for name in ('chapterTarget == nil', 'editor == nil', 'trimmingRemux == nil', 'trimming == nil'):
            self.assertIn(name, rule)
        # The sheet is attached to the window root.
        self.assertIn('CatalogQuestionSheet(question: question', APP)


# Protects the build script: the new Swift file must be on the compile list, or the built app would not build.
class WiredIn(unittest.TestCase):
    # Scenario: read BuildApp.command as text and look for the new file.
    def test_the_new_file_is_in_the_build(self):
        # The build script sits one folder above tests/.
        build = (ROOT / 'BuildApp.command').read_text()
        # The Swift source must be on the compile list.
        self.assertIn('"$apple_src/CatalogQuestion.swift"', build)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
