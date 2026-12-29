# Fix Streaming Layout, the app's rules (D-596): the words, the folder walk, the queue job, the menu and the sheet.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_layout_fix_app

Compiles src/apple/LayoutFix.swift with DroppedFiles.swift, EngineLines.swift and tests/layout_fix_check.swift (no window; the app is never
launched) and runs it on real temporary folders (the disk lookup is replaced by an injected one, so no second disk is needed). The source
checks below hold the wiring a program cannot run: the menu items, the labels, the default button and the queue job. The worker's REAL lines
go through the same decoders in tests/test_worker_app_contract.py. Skipped without swiftc."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APPLE = ROOT / 'src' / 'apple'
SWIFTC = shutil.which('swiftc')
APP = app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
SHEET = (APPLE / 'LayoutFixSheet.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app source, from its signature to the next function at the same indent."""
    start = APP.index(signature)
    rest = APP[start + len(signature):]
    end = re.search(r'\n    (?:@discardableResult )?(?:fileprivate |private |static )*func ', rest)
    return APP[start:start + len(signature) + (end.start() if end else len(rest))]


def build_check(folder, extra=()):
    """Compiles the layout check program into `folder`; returns its path."""
    program = folder / 'layout-fix-check'
    built = subprocess.run(
        ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
         '-module-cache-path', str(folder / 'cache'), str(APPLE / 'LayoutFix.swift'), str(APPLE / 'DroppedFiles.swift'),
         str(APPLE / 'EngineLines.swift'), *extra, str(ROOT / 'tests' / 'layout_fix_check.swift'), '-o', str(program)],
        capture_output=True, text=True, timeout=900)
    assert built.returncode == 0, built.stderr[-3000:]
    return program


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RulesAndWalk(unittest.TestCase):
    """The words, the figures and the folder walk, run by a compiled program."""

    def test_the_words_the_walk_and_the_disk_rule(self):
        # Scenario: a sheet's sentences and figures, the result sentence, the request text, and a walk that keeps a cloud stub, names a
        # folder on another disk without entering it, and still skips hidden files, links and packages.
        with tempfile.TemporaryDirectory() as made:
            base = Path(made).resolve()
            films = base / 'films'
            (films / 'elsewhere').mkdir(parents=True)
            (films / 'sub').mkdir()
            (films / 'Photos Library.photoslibrary' / 'originals').mkdir(parents=True)
            for name in ('a.mp4', 'b.mov', 'z.m4a', '.hidden.mp4', '.Film.mov.icloud', 'note.txt'):
                (films / name).write_bytes(b'x')
            (films / 'sub' / 'deep.mp4').write_bytes(b'x')
            (films / 'elsewhere' / 'far.m4v').write_bytes(b'x')
            (films / 'Photos Library.photoslibrary' / 'originals' / 'p.mov').write_bytes(b'x')
            os.symlink(films / 'a.mp4', films / 'Link.mp4')
            ran = subprocess.run([str(build_check(base)), str(films.parent)], capture_output=True, text=True, timeout=120)
            self.assertEqual((ran.returncode, ran.stdout.strip().splitlines()[-1]), (0, 'OK'), ran.stdout)


class WiredIntoTheApp(unittest.TestCase):
    """The menu items, the sheet, the queue job and the build list."""

    def test_the_files_are_built_into_the_app(self):
        # Scenario: a file missing from the compile list would break the build.
        for name in ('LayoutFix.swift', 'LayoutFixSheet.swift'):
            self.assertIn(f'"$apple_src/{name}"', BUILD)

    def test_the_jobs_menu_and_the_row_menu_offer_it(self):
        # Scenario: Fix Streaming Layout… is in the Jobs menu and in a file's row menu (only for the types it repairs).
        self.assertIn('Button("Fix Streaming Layout…")', APP)
        self.assertEqual(APP.count('Button("Fix Streaming Layout…"'), 2)
        menu = APP[APP.index('func fileMenu('):]
        self.assertIn('LayoutFix.accepts(source)', menu[:6000])
        self.assertIn('workflow.fixLayout(of: [source])', menu[:6000])

    def test_the_choice_takes_files_and_folders_and_walks_off_the_main_thread(self):
        # Scenario: the picker accepts several files and folders; the walk uses the shared scan with the layout option, off the main thread.
        choose = function('func chooseLayoutFix()')
        self.assertIn('pickMedia(multiple: true', choose)
        start = function('func fixLayout(of')
        self.assertIn('DroppedFiles.scan(', start)
        self.assertIn('layout: DroppedFiles.LayoutWalk()', start)
        self.assertIn('DispatchQueue.global(qos: .userInitiated)', start)
        self.assertIn('--layout-scan', start)
        self.assertIn('payload: LayoutFix.request(chunk)', start)
        self.assertIn('LayoutFix.decodeScan(reply.lines, token: token)', start)
        self.assertIn('LayoutFix.batch', start)

    def test_the_sheet_has_labels_and_a_default_button(self):
        # Scenario: both figures and every button are labelled, the question has Cancel, Add to Queue and Fix Now, and Return does not cancel.
        for needed in ('"Add to Queue"', '"Fix Now"', 'Button(cancelTitle', '.keyboardShortcut(.defaultAction)', '.cancelAction',
                       '.accessibilityLabel(sheet.spoken)', 'accessibilityLabel("Add the fix to the queue")',
                       'accessibilityLabel("Fix the files now")', 'systemImage: "exclamationmark.triangle"'):
            self.assertIn(needed, SHEET)
        self.assertIn('.sheet(item: $workflow.layoutSession)', APP)

    def test_cancel_changes_nothing_and_the_buttons_do_what_they_say(self):
        # Scenario: Cancel ends the check and closes; Add to Queue does not start the queue; Fix Now does.
        self.assertIn('stop.request()', function('func cancelLayout('))
        finish = function('func finishLayout(')
        self.assertIn('addLayoutJob(', finish)
        self.assertIn('if start { runQueue() }', finish)
        self.assertIn('finishLayout(start: false)', APP)
        self.assertIn('finishLayout(start: true)', APP)


class QueueJobWiring(unittest.TestCase):
    """The queue job: its kind, its files, its claims, its ending words."""

    def test_the_job_is_a_queue_kind_with_its_own_rules(self):
        # Scenario: the kind is saved as version 2, never claims every file at once, and is not editable.
        self.assertIn('case layoutFix', (APPLE / 'QueueJobs.swift').read_text(encoding='utf-8'))
        self.assertIn('QueueJobKind.layoutFix.rawValue', (APPLE / 'QueueStore.swift').read_text(encoding='utf-8'))
        self.assertIn('case .layoutFix: return []', function('private func claimWants('))
        self.assertIn('.layoutFix', function('func editPendingJob('))
        self.assertIn('job.jobKind != .layoutFix', (APPLE / 'QueuePane.swift').read_text(encoding='utf-8'))

    def test_its_files_are_both_read_and_replaced(self):
        # Scenario: the clash and order rules protect every file of the job.
        self.assertIn('QueueFiles(inputs: layoutFiles, removes: layoutFiles)', APP)
        self.assertIn('jobKind == .layoutFix ? layoutFiles', APP)

    def test_the_run_reads_the_result_line_with_the_runs_token(self):
        # Scenario: only a result line carrying this run's token is believed, and a stop never says "Nothing was saved".
        self.assertIn('LayoutFix.decodeResult(line: line, token: runToken)', APP)
        self.assertIn('LayoutFix.stoppedNote(layoutResultByWorker)', APP)
        self.assertIn('LayoutFix.failureNote(layoutResultByWorker)', APP)

    def test_adding_refuses_files_open_in_an_editor_and_clashes(self):
        # Scenario: a file open in the chapter or metadata editor is refused with the shared sentence, and the clash rule is applied.
        add = function('fileprivate func addLayoutJob(')
        self.assertIn('QueueJobRules.clash(', add)
        self.assertIn('FileUseRules.goneWords(', add)
        self.assertIn('chapterTarget?.source', add)
        self.assertIn('metadataSource', add)

    def test_the_stop_question_says_what_stays(self):
        # Scenario: stopping a layout fix says files already fixed stay fixed.
        self.assertIn('Files already fixed stay fixed.', function('func stopJob('))


if __name__ == '__main__':
    unittest.main()
