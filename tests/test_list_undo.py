# Undo for Clear Input Files, a removed row and a removed waiting job (D-534, issue #697).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -m unittest test_list_undo

tests/list_undo_check.swift is built with src/apple/ListUndo.swift and src/apple/TrimUnitSwitch.swift and run with no window: the snapshot
round trips, the bound, the refusals, the file and name clash rules and the trim unit rule. The app's own wiring is checked on the source
text, because Workflow is private to its file. The keys were not pressed on a real window. Skipped without swiftc."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from swift_source import app_source

APP = app_source()
CHAPTERS = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


def function(name: str, size: int = 4500) -> str:
    """The text from a function's name onward, for checking what it does."""
    return APP[APP.index(name):][:size]


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class UndoRules(unittest.TestCase):
    # Scenario: build the pure rules with their fixed cases and run them.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'list-undo-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'ListUndo.swift'),
                 str(ROOT / 'src' / 'apple' / 'TrimUnitSwitch.swift'), str(ROOT / 'tests' / 'list_undo_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertIn('PASSED', done.stdout)


class UndoWiring(unittest.TestCase):
    # Scenario: Clear, a removed row and a removed waiting job each keep a step before they let anything go.
    def test_each_removal_keeps_a_step_first(self):
        clear = function('func clear() {', 700)
        self.assertLess(clear.index('keepListForUndo()'), clear.index('sources.removeAll()'))
        remove = function('func removeSource(_ source: URL) {', 1500)
        self.assertLess(remove.index('keepForUndo('), remove.index('removeSources([source], discarding: true)'))
        job = function('func removePendingJob(', 3000)
        self.assertLess(job.index('keepForUndo('), job.index('pendingJobs.remove(at: index)'))
        self.assertIn('workflow.removePendingJob(job.id, undoable: true)', (ROOT / 'src' / 'apple' / 'QueuePane.swift').read_text(encoding='utf-8'))

    # Scenario: the snapshot holds every kind of per-file state, with the trim's unit.
    def test_the_snapshot_holds_everything(self):
        snap = function('func undoMemory(of source: URL)', 2200)
        for needed in ('inspections[source]', 'overrides[source]', 'automaticFormats[source]', 'alacOverrides[source]', 'customNames[source]',
                       'TrimMemory(start: range.start, end: range.end, method: range.method, unit: joinUnit)', 'editedChapters[source]',
                       'chapterPictureChoice[source]', 'blankMemories[source]', 'auroDetection[source]', 'auroUnchecked.contains(source)',
                       'failureReasons[source]', 'inspectionFailures.contains(source)'):
            self.assertIn(needed, snap)

    # Scenario: the picture folders stay while a step or a failed job could need them, and go when the step drops or at quit.
    def test_picture_folders_are_kept_for_undo_and_failed_jobs(self):
        use = function('private func chapterFolderInUse(', 1800)
        self.assertIn('listUndo.entries.contains', use)
        self.assertIn('failedJobShelf.jobs.contains', use)
        self.assertIn('for dropped in listUndo.push(step) { releaseUndoStep(dropped) }', APP)
        self.assertIn('Workflow.shared.releaseUndoSteps()', APP)
        # Removing a waiting job still never lets go of a folder by itself.
        self.assertNotIn('releaseChapterFolder', function('func removePendingJob(', 3000))

    # Scenario: Undo waits behind an open window or a locked queue, and the chapter editor and typing go first.
    def test_undo_order_and_refusals(self):
        undo = function('func undoList() {', 900)
        self.assertIn('ListUndoRules.refusal(', undo)
        self.assertIn('anySheetOpen', undo)
        self.assertIn('queueLocked: !canChangeWaitingJobs', undo)
        item = CHAPTERS[CHAPTERS.index('// The replacement Undo item.'):][:1100]
        self.assertLess(item.index('if let actions, !textFieldCanUndo(redo: false) { actions.undo() }'), item.index('workflow.undoList()'))
        self.assertIn('else if actions == nil, !textFieldCanUndo(redo: false), workflow.listCanUndo', item)
        self.assertIn('ChapterCommands(workflow: workflow)', APP)

    # Scenario: a job comes back with the checks of Put Back, and the saved facts of its inputs are compared.
    def test_a_job_comes_back_with_put_back_checks(self):
        job = function('private func restoreJob(', 4200)
        for needed in ('PutBack.decide(', 'claimRefusal(claimWants(each.job))', 'FileFacts.live.saved', 'reservedDestinations.insert(each.destinationKey)',
                       'addedFacts[each.job.id] = each.added', 'min(each.index, pendingJobs.count)',
                       'let together = [memory] + memory.companions'):
            self.assertIn(needed, job)

    # Scenario: rows come back without overwriting newer entries, and the typed name and the trim follow their rules.
    def test_rows_come_back_by_the_rules(self):
        rows = function('private func restoreFiles(', 4200)
        for needed in ('ListUndoRules.judge(', 'alreadyListed: sources.contains(memory.source)', 'ListUndoRules.nameMayReturn(',
                       'ListUndoRules.trim(memory.trim, currentUnit: joinUnit', 'case .putBackInJobUnit', 'case .leaveOut'):
            self.assertIn(needed, rows)

    # Scenario: the file is in the build, and the guide names the key.
    def test_build_and_guide(self):
        self.assertIn('"$apple_src/ListUndo.swift"', BUILD)
        self.assertIn('Command-Z', GUIDE)
        self.assertIn('Clear Input Files', GUIDE[GUIDE.index('Command-Z'):][:900])


if __name__ == '__main__':
    unittest.main()
