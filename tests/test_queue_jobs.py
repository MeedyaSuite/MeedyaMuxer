# Joins and metadata jobs in the Queue tab (D-313, D-315, issue #503).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for the queued join and metadata jobs, and a compiled check of the pure rules in src/apple/QueueJobs.swift.
The app is not launched here and no window is opened."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = app_source()


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


class SharedJoinCheck(unittest.TestCase):
    # Scenario: every join question and the dry run are reached only through checkJoin. A failure means a second way of
    # starting a join could skip a protection.
    def test_every_join_question_and_the_dry_run_are_reached_only_through_the_shared_check(self):
        shared = function('private func checkJoin(')
        # The worker is asked in one place, `runJoinCheck` (JoinChecking.swift), which the shared check and the review driver call and nothing else does.
        # The one review window and its driver (D-522) replace the separate pop-ups; both are made only inside the shared check.
        for call in ('JoinReviewDriver(', 'JoinReviewModel(', 'runJoinCheck('):
            # Every use of the name apart from its own declaration is inside the shared check.
            uses = [m for m in re.finditer(r'(?<![A-Za-z])' + re.escape(call), APP)
                    if not APP[:m.start()].endswith('func ')]
            self.assertGreater(len(uses), 0, call)
            # The review driver (JoinReviewBuilder.swift) also runs the check: it is the only other place that does.
            elsewhere = len(re.findall(r'(?<![A-Za-z])' + re.escape(call), (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text(encoding='utf-8'))) \
                if call == 'runJoinCheck(' else 0
            self.assertEqual(len(uses) - elsewhere, len(re.findall(r'(?<![A-Za-z])' + re.escape(call), shared)), call)
        # The dry run is started in one place only.
        self.assertEqual(APP.count('["--join-check", json]'), 1)
        pure = (ROOT / 'src' / 'apple' / 'JoinChecking.swift').read_text(encoding='utf-8')
        self.assertIn('["--join-check", json]', pure[pure.index('func runJoinCheck('):])
        # The tool check and the Auro-3D check come first.
        self.assertIn('checkTools(script)', shared)
        self.assertIn('auroChoiceProblem(', shared)

    def test_join_clips_goes_through_the_shared_check(self):
        self.assertIn('checkJoin', function('func joinClips()'))


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class QueueJobsProgram(unittest.TestCase):
    # Scenario: build the pure rules with their fixed cases and run them: clashes both ways, order, moving.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'queue-jobs-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'QueueJobs.swift'),
                 str(ROOT / 'tests' / 'queue_jobs_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class OneQueue(unittest.TestCase):
    # Scenario: the rules file is built into the app, and remux jobs are checked with the shared clash rule.
    def test_the_rules_are_built_in_and_used(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('"$apple_src/QueueJobs.swift"', build)
        self.assertIn('QueueJobRules.clash(', function('private func prepareJobs('))


class JoinInTheQueue(unittest.TestCase):
    # Scenario: Join Clips runs through the queue's runner, which checks the join again before it starts.
    def test_join_clips_runs_through_the_shared_runner(self):
        self.assertIn('startRun(script, alone: [job], keepingLog: true)', function('func joinClips()'))
        self.assertEqual(APP.count('arguments: ["--join", ready.json]'), 1)
        run = function('private func startRun(')
        for needed in ('auroChoiceProblem(setup.clips, chosen: setup.auro', 'checkTools(script)', 'if stopRequested {'):
            self.assertIn(needed, run)
        self.assertLess(run.index('auroChoiceProblem('), run.index('success = await run('))
        # A single join never reaches the after-queue action, and holds the Mac awake like any job.
        self.assertIn('if includesWaiting { await finishQueue(finished) }', run)
        self.assertIn('running = true', run)

    # Scenario: a join queued after it was prepared is stopped back to the front, or to review with its own loss keys.
    def test_stop_and_review(self):
        run = function('private func startRun(')
        self.assertIn('pendingJobs.insert(job, at: 0)', run)
        self.assertIn('stoppedReviews.append(StoppedReview(job: job, items: unagreedItems))', run)
        review = function('func review(_ stopped: UUID)')
        self.assertIn('LossNotice.jobAdding(', review)
        self.assertIn('QueueJobRules.orderProblem(', review)
        notice = (ROOT / 'src' / 'apple' / 'LossNotice.swift').read_text(encoding='utf-8')
        self.assertIn('"acceptedLosses"', notice)
        self.assertIn('"acceptedLossItems"', notice)


class AddJoinToQueue(unittest.TestCase):
    # Scenario: "Add to Queue" asks the same questions, refuses a clash both before and after them, reserves the name
    # and clears the tab. Cancel never reaches the code that queues.
    def test_add_to_queue_uses_the_shared_check_and_reserves_the_name(self):
        add = function('func addJoinToQueue()')
        self.assertIn('guard canChangeWaitingJobs, !joinChecking else { return }', add)
        self.assertIn('checkJoin(besideQueue: true) { _, job in self.keepJoinForQueue(job) }', add)
        self.assertIn('QueueJobRules.clash(', add)
        keep = function('private func keepJoinForQueue(')
        self.assertLess(keep.index('QueueJobRules.clash('), keep.index('pendingJobs.append(job)'))
        self.assertIn('reservedDestinations.insert(job.destinationKey)', keep)
        self.assertIn('clearJoinClips()', keep)
        # The planned name keeps clear of queued names, so a second join is offered the next free one.
        self.assertIn('reserved: reservedDestinations', function('fileprivate func plannedJoin('))
        # A cancelled question ends in stopJoin, never in proceed.
        shared = function('private func checkJoin(')
        self.assertEqual(shared.count('proceed(script,'), 1)
        self.assertIn('Button("Add to Queue", action: workflow.addJoinToQueue)', APP)


class QueueTabList(unittest.TestCase):
    # Scenario (D-527): the Queue tab is one scrolling list; drag moves a waiting job by the same legal steps as Up and Down, which stay.
    def test_one_scrolling_list_with_drag_to_reorder(self):
        rows = function('func pendingQueue(')
        self.assertIn('inList: Bool = false', rows)
        self.assertIn('.draggable(job.id.uuidString)', rows)
        self.assertIn('workflow.movePendingJob(moving, onto: job.id)', rows)
        # The buttons stay for the keyboard and VoiceOver.
        self.assertIn('workflow.movePendingJob(job.id, by: -1)', rows)
        self.assertIn('workflow.movePendingJob(job.id, by: 1)', rows)
        self.assertIn('pendingQueue(expanded: true, inList: true)', APP)
        drop = function('func movePendingJob(_ id: UUID, onto targetID: UUID)')
        self.assertIn('QueueJobRules.reachable(', drop)
        self.assertIn('guard canChangeWaitingJobs', drop)
        # The pure rule is built from single canMove steps.
        rules = (ROOT / 'src' / 'apple' / 'QueueJobs.swift').read_text(encoding='utf-8')
        self.assertIn('static func reachable(', rules)
        self.assertIn('canMove(list, from: at, by: step, running: running)', rules)


class RemuxAllNowButton(unittest.TestCase):
    # Scenario (D-529): the start button reads Remux All Now (N), queues the ready files one by one and starts the queue; a file whose
    # question is cancelled stays listed with the reason and the others still queue; the tooltip says why it is grey.
    def test_the_start_button(self):
        self.assertIn('Button(workflow.remuxAllNowLabel, action: workflow.remuxAllNow)', APP)
        self.assertIn('.help(workflow.remuxAllNowHelp)', APP)
        self.assertNotIn('canRemuxNow', APP)
        self.assertNotIn('workflow.remuxNow', APP)
        all_now = function('func remuxAllNow()')
        # One file with nothing waiting keeps the run-straight-away path.
        self.assertIn('RemuxAllNow.runsAlone(listed: sources.count, waiting: pendingJobs.count)', all_now)
        # Each ready file is queued on its own, so one cancelled question leaves the others queued.
        self.assertIn('appendToQueue([file])', all_now)
        self.assertIn('notQueuedReasons[file] = reason', all_now)
        # Then the queue starts, so jobs already waiting run too, and the reasons stay in the Run Log.
        self.assertIn('runQueue(keepingLog: true)', all_now)
        self.assertIn('keepingLog: keepingLog', function('func runQueue(keepingLog'))
        self.assertIn('Not queued: ', (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8'))
        rules = (ROOT / 'src' / 'apple' / 'QueueJobs.swift').read_text(encoding='utf-8')
        self.assertIn('enum RemuxAllNow', rules)


class QueueRows(unittest.TestCase):
    # Scenario: both tabs show the same rows with a state badge; Edit, Move and Remove are locked while the queue runs.
    def test_rows_have_a_state_edit_move_and_remove(self):
        rows = function('func pendingQueue(')
        for needed in ('JobStateBadge(state: .waiting)', 'job.rowTitle', 'workflow.editPendingJob(job.id)',
                       'workflow.movePendingJob(job.id, by: -1)', 'workflow.movePendingJob(job.id, by: 1)',
                       'workflow.removePendingJob(job.id, undoable: true)'):
            self.assertIn(needed, rows)
        self.assertIn('canChangeWaitingJobs', function('func canMovePendingJob('))
        self.assertIn('guard !running', function('func editPendingJob('))
        # D-231, D-247: the Queue tab and the Remuxing tab still use this list.
        self.assertIn('pendingQueue(expanded: true)', APP)

    # Scenario: Edit releases the name, never loses the tab's clips without asking, and never drops a typed section.
    def test_edit_is_careful(self):
        join = function('private func editJoinJob(')
        self.assertLess(join.index('unit == .leaveOut'), join.index('removePendingJob(job.id)'))
        self.assertLess(join.index('alert.runModal()'), join.index('removePendingJob(job.id)'))
        remux = function('private func editRemuxJob(')
        self.assertLess(remux.index('sources.contains(job.source)'), remux.index('removePendingJob(paired.id)'))
        self.assertIn('.leaveOut', remux)


class QuitWithWaitingJobs(unittest.TestCase):
    # Scenario: quitting with waiting jobs asks first (the jobs are kept, D-315), the safe button first; a power-off is not held up.
    def test_quit_asks_when_jobs_wait(self):
        quit = function('func applicationShouldTerminate(')
        self.assertIn('if waiting > 0 && !Workflow.shared.running && !Workflow.shared.powerOffRequested && !Workflow.shared.queueHandedOver {', quit)
        self.assertLess(quit.index('"Stay"'), quit.index('"Quit")'))
        self.assertEqual(quit.count('QueueJobRules.waitingWords(waiting, kept: Workflow.shared.queueIsKept)'), 2)


class QueuedMetadataSave(unittest.TestCase):
    # Scenario: Save and Add to Queue ask through one function; the queued save carries its edits to the worker.
    def test_one_function_asks_and_the_edits_travel_with_the_job(self):
        for name in ('fileprivate func saveMetadata(', 'fileprivate func queueMetadataSave('):
            text = function(name)
            self.assertIn('askMetadataSave(document', text)
            self.assertIn('QueueJobRules.clash(', text)
            self.assertNotIn('NSOpenPanel', text)
            self.assertNotIn('NSAlert', text)
        ask = function('private func askMetadataSave(')
        self.assertIn('"Replace the original file?"', ask)
        self.assertIn('metadataEdits: job.workerEdits', function('private func startRun('))
        self.assertIn('guard canChangeWaitingJobs', function('fileprivate func queueMetadataSave('))

    # Scenario: a queued package export shows no completion dialog, which would hold the queue up; one run by hand does.
    def test_a_queued_package_shows_no_dialog(self):
        worker = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('run_metadata_job(sys.argv[2], sys.argv[1], edits, batch=batch)', worker)
        self.assertIn('    if batch:\n        return\n    # Show the completion dialog', worker)


class StaleRevision(unittest.TestCase):
    # Scenario: the file changed after the save was queued. Expects a refusal and nothing written or changed.
    def test_a_changed_file_fails_safely_and_changes_nothing(self):
        sys.path.insert(0, str(ROOT / 'src' / 'engine'))
        import remux_helper as worker
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            source = folder / 'film.mp4'
            source.write_bytes(b'changed since it was read')
            before = source.read_bytes()
            document = {'revision': list(worker.file_revision(source)), 'fields': [{'id': 'title', 'value': 'Old'}],
                        'tracks': []}
            stale = dict(revision=[0, 0, 0, 0, 0], fields={'title': 'New'}, tracks={}, replaceOriginal=False,
                         destination=str(folder))
            with self.assertRaisesRegex(ValueError, 'changed while editing'):
                worker.save_metadata_editor(source, {'type': 'movie'}, document, stale, None, None, batch=True)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual([p.name for p in folder.iterdir()], ['film.mp4'])


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg is needed')
class BatchJoin(unittest.TestCase):
    # Scenario: a queued join is `--batch --join`. It must make the same file contents as `--join`.
    def test_batch_join_gives_the_same_streams_as_join(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            clips = []
            for number, colour in enumerate(('red', 'blue')):
                clip = folder / f'clip{number}.mkv'
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color={colour}:s=160x120:r=25:d=1',
                                '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:v', 'libx264', '-pix_fmt',
                                'yuv420p', '-c:a', 'flac', '-shortest', str(clip)], check=True, timeout=120)
                clips.append(str(clip))
            found = []
            for name, extra in (('alone.mkv', []), ('queued.mkv', ['--batch'])):
                job = json.dumps({'sources': clips, 'destination': str(folder / name)})
                done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), *extra, '--join', job],
                                      capture_output=True, text=True, timeout=600)
                self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
                hashes = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(folder / name), '-map', '0', '-c', 'copy',
                                         '-f', 'streamhash', '-'], capture_output=True, text=True, check=True, timeout=120)
                found.append(hashes.stdout)
            self.assertEqual(found[0], found[1])


if __name__ == '__main__':
    unittest.main()


class ChangesDuringARun(unittest.TestCase):
    # Scenario (D-315 point 7, #503, #506): while a queue runs, waiting jobs can be added, moved and removed. The running
    # job stays first. The app is not launched here; these are source rules, and the pure ordering rule is run above.
    def test_the_guards_are_lifted_for_a_queue_but_not_for_other_tasks(self):
        self.assertIn('fileprivate var queueRunning: Bool { running && queueProgress != nil }', APP)
        self.assertIn('var canChangeWaitingJobs: Bool { !running || queueRunning }', APP)
        self.assertIn('guard canChangeWaitingJobs', function('func removePendingJob('))
        self.assertIn('guard canChangeWaitingJobs', function('func canMovePendingJob('))
        # Edit stays locked during a run, in the rule and on the button.
        self.assertIn('guard !running, !inspecting', function('func editPendingJob('))
        self.assertRegex(APP, r'Image\(systemName: "pencil"\) \}[^}]*?\.disabled\(workflow\.running \|\| workflow\.inspecting\)')

    def test_the_running_job_is_fixed_first_and_the_totals_follow(self):
        can = function('func canMovePendingJob(')
        self.assertIn('running: !first.isEmpty', can)
        self.assertIn('activeJob.map', can)
        self.assertIn('static func canMove(_ jobs: [QueueFiles], from index: Int, by offset: Int, running: Bool = false)',
                      (ROOT / 'src' / 'apple' / 'QueueJobs.swift').read_text(encoding='utf-8'))
        self.assertIn('updateQueueProgress()', function('func removePendingJob('))
        # Removing frees the name.
        self.assertIn('reservedDestinations.remove(', function('func removePendingJob('))
        self.assertIn('updateQueueProgress()', function('private func keepJoinForQueue('))
        self.assertIn('updateQueueProgress()', function('fileprivate func queueMetadataSave('))

    # Scenario: a join check made beside a running queue shares nothing with the running job.
    def test_a_join_check_beside_a_queue_runs_in_its_own_process_and_keeps_its_lines_for_the_job(self):
        shared = function('private func checkJoin(')
        self.assertIn('let beside = besideQueue && queueRunning && !joining', shared)
        # The busy flags, the stop request and the Run Log are set only for a check that is not beside a queue.
        after = shared[shared.index('if beside {'):]
        beside_part, other_part = after.split('} else {', 1)
        for name in ('running = true', 'joining = true', 'clearStop()', 'transcript = ""', 'progressValue = 0'):
            self.assertNotIn(name, beside_part)
            self.assertIn(name, other_part)
        self.assertIn('notes: beside ? joinCheckLines : joinInformation', shared)
        self.assertIn('guard beside || !stopRequested', shared)
        self.assertIn('beside ? await checkToolsSeparately(script) : await checkTools(script)', shared)
        # Every check, beside a queue or not, is run in its own process through one runner (J2); beside a queue it has no Stop handle.
        runner = function('private func joinWorkerRunner(')
        self.assertIn('runSeparately(script, arguments: arguments, name: name, stop: stop)', runner)
        self.assertIn('let stopper = beside ? SeparateStop() : joinCheckStop', shared)
        self.assertIn('stop: SeparateStop?', runner)
        # The separate process does not touch the running job's state.
        separate = function('private func runSeparately(')
        for shared_state in ('stoppableWorker', 'estimator', 'savedByWorker', 'transcript', 'progressValue', 'status ='):
            self.assertNotIn(shared_state, separate)
        # A failure beside a queue is a window, not the running job's status line.
        stop = function('private func stopJoin(_ message: String)')
        self.assertLess(stop.index('if joinChecking {'), stop.index('running = false'))
        self.assertIn('tellAboutQueueAdd(', stop)
        # The notes are replayed when the queued join runs.
        self.assertIn('for line in setup.notes { appendToTranscript(line + "\\n") }', function('private func startRun('))

    # Scenario: the Metadata tab opens only a file no queued job uses while a queue runs, and reads it in its own process.
    def test_the_metadata_tab_beside_a_queue(self):
        self.assertIn('queueFilesUse(source)', function('private func setMetadataSource('))
        view = function('func viewMetadata(')
        self.assertIn('if queueRunning {', view)
        self.assertIn('runSeparately(script, arguments: ["--metadata-inspect", source.path]', view)
        queue = function('fileprivate func queueMetadataSave(')
        self.assertIn('guard canChangeWaitingJobs', queue)
        # Saving, looking up and the chapter editor still need an idle app.
        self.assertIn('guard !running, !inspecting, !joining, let script = engine', function('fileprivate func saveMetadata('))
        self.assertIn('guard !running, !inspecting, !joining, !loadingDrop, let script = engine', function('func searchAndTag('))
