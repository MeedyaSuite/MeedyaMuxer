# Joins and metadata jobs in the Queue tab (D-313, D-315, issue #503).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for the queued join and metadata jobs, and a compiled check of the pure rules in src/QueueJobs.swift.
The app is not launched here and no window is opened."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


class SharedJoinCheck(unittest.TestCase):
    # Scenario: every join question and the dry run are reached only through checkJoin. A failure means a second way of
    # starting a join could skip a protection.
    def test_every_join_question_and_the_dry_run_are_reached_only_through_the_shared_check(self):
        shared = function('private func checkJoin(')
        for call in ('choosePairing(', 'chooseSpeakers(', 'approveJoinLosses(', 'approveLeftOut(',
                     'approveKeyframeStarts(', 'chooseAudioConversion(', 'compareClips(', 'stopJoinForSpace('):
            # Every use of the name apart from its own declaration is inside the shared check.
            uses = [m for m in re.finditer(r'(?<![A-Za-z])' + re.escape(call), APP)
                    if not APP[:m.start()].endswith('func ')]
            self.assertGreater(len(uses), 0, call)
            self.assertEqual(len(uses), len(re.findall(r'(?<![A-Za-z])' + re.escape(call), shared)), call)
        # The dry run is started in one place only.
        self.assertEqual(APP.count('arguments: ["--join-check", json]'), 1)
        self.assertIn('arguments: ["--join-check", json]', function('private func compareClips('))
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
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'QueueJobs.swift'),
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
        self.assertIn('"$sources/QueueJobs.swift"', build)
        self.assertIn('QueueJobRules.clash(', function('private func prepareJobs('))


class JoinInTheQueue(unittest.TestCase):
    # Scenario: Join Clips runs through the queue's runner, which checks the join again before it starts.
    def test_join_clips_runs_through_the_shared_runner(self):
        self.assertIn('startRun(script, alone: [job], keepingLog: true)', function('func joinClips()'))
        self.assertEqual(APP.count('arguments: ["--join", json]'), 1)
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
        notice = (ROOT / 'src' / 'LossNotice.swift').read_text(encoding='utf-8')
        self.assertIn('"acceptedLosses"', notice)
        self.assertIn('"acceptedLossItems"', notice)


class AddJoinToQueue(unittest.TestCase):
    # Scenario: "Add to Queue" asks the same questions, refuses a clash both before and after them, reserves the name
    # and clears the tab. Cancel never reaches the code that queues.
    def test_add_to_queue_uses_the_shared_check_and_reserves_the_name(self):
        add = function('func addJoinToQueue()')
        self.assertIn('guard !running else { return }', add)
        self.assertIn('checkJoin { _, job in self.keepJoinForQueue(job) }', add)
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


class QueueRows(unittest.TestCase):
    # Scenario: both tabs show the same rows with a state badge; Edit, Move and Remove are locked while the queue runs.
    def test_rows_have_a_state_edit_move_and_remove(self):
        rows = function('private func pendingQueue(')
        for needed in ('JobStateBadge(state: .waiting)', 'job.rowTitle', 'workflow.editPendingJob(job.id)',
                       'workflow.movePendingJob(job.id, by: -1)', 'workflow.movePendingJob(job.id, by: 1)',
                       'workflow.removePendingJob(job.id)'):
            self.assertIn(needed, rows)
        self.assertIn('!running', function('func canMovePendingJob('))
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
    # Scenario: quitting with waiting jobs asks first, the safe button first; a power-off is not held up.
    def test_quit_asks_when_jobs_wait(self):
        quit = function('func applicationShouldTerminate(')
        self.assertIn('if waiting > 0 && !Workflow.shared.running && !Workflow.shared.powerOffRequested {', quit)
        self.assertLess(quit.index('"Keep Jobs"'), quit.index('"Quit").hasDestructiveAction'))
        self.assertEqual(quit.count('QueueJobRules.waitingWords(waiting)'), 2)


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
        self.assertIn('metadataEdits: job.metadataSetup?.edits', function('private func startRun('))
        self.assertIn('guard !running', function('fileprivate func queueMetadataSave('))

    # Scenario: a queued package export shows no completion dialog, which would hold the queue up; one run by hand does.
    def test_a_queued_package_shows_no_dialog(self):
        worker = (ROOT / 'src' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('run_metadata_job(sys.argv[2], sys.argv[1], edits, batch=batch)', worker)
        self.assertIn('    if batch:\n        return\n    # Show the completion dialog', worker)


class StaleRevision(unittest.TestCase):
    # Scenario: the file changed after the save was queued. Expects a refusal and nothing written or changed.
    def test_a_changed_file_fails_safely_and_changes_nothing(self):
        sys.path.insert(0, str(ROOT / 'src'))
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
                done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), *extra, '--join', job],
                                      capture_output=True, text=True, timeout=600)
                self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
                hashes = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(folder / name), '-map', '0', '-c', 'copy',
                                         '-f', 'streamhash', '-'], capture_output=True, text=True, check=True, timeout=120)
                found.append(hashes.stdout)
            self.assertEqual(found[0], found[1])


if __name__ == '__main__':
    unittest.main()
