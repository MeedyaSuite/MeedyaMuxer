# The queued Look Up & Tag for several files (D-401, issue #503).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Worker tests for `--metadata-lookup` with generated files only: the catalog lookup, the network and the packager are
stubbed, so nothing goes online and no real film is read. Plus source rules for the app side (no window is opened)."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))

import remux_helper as worker  # noqa: E402
from swift_source import app_source

APP = app_source()
JOBS = (ROOT / 'src' / 'apple' / 'QueueJobs.swift').read_text(encoding='utf-8')
WORKER = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')

# The pattern of QueueProgress.isFinalFailureLine in src/apple/QueueProgress.swift.
FINAL_FAILURE = re.compile(r' failed: [A-Za-z_][A-Za-z0-9_]*:( |$)')


def block(text, start, end):
    """The text from the first `start` to the next `end` after it."""
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


class LookupJobCase(unittest.TestCase):
    """Runs `run_lookup_tag_job` on generated files with the lookup, the packager and the downloads stubbed."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name).resolve()
        self.source = self.base / 'Film (2020).mkv'
        self.source.write_bytes(b'not a real film')
        self.folder = self.base / 'out'
        self.folder.mkdir()
        self.calls = {'lookup': 0, 'package': 0, 'download': [], 'record': None, 'artwork': None}
        self.outcome = 'applied'
        self.lookup_error = None
        self.record = {'type': 'movie', 'title': 'Film'}
        self.catalog_artwork = {}
        self.hint = None

    def request(self, **changes):
        body = {'source': str(self.source), 'destination': str(self.folder)}
        body.update(changes)
        return json.dumps(body)

    def run_job(self, text=None, token=None):
        """Run the job; returns (exit code or None, standard output, standard error)."""
        def lookup(record, source, hint, destination, *more):
            self.calls['lookup'] += 1
            self.calls['destination'] = destination
            if self.lookup_error:
                raise self.lookup_error
            if self.outcome == 'applied':
                record['catalog_artwork'] = dict(self.catalog_artwork)
            return self.outcome

        def package(source, output, record, probe, artwork, *more, **named):
            self.calls['package'] += 1
            self.calls['record'], self.calls['artwork'] = record, dict(artwork)
            self.calls['note'] = named.get('note')
            Path(output).mkdir()
            return {'quality': 'SD', 'width': 1, 'height': 1}

        def download(url):
            self.calls['download'].append(url)
            return ('.png' if url.endswith('.png') else '.jpg'), b'image:' + url.encode(), ''

        out, err = io.StringIO(), io.StringIO()
        code = None
        with patch.object(worker, 'start_run_log', return_value=(self.base / 'log.txt', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'probe', return_value={'streams': [], 'format': {}}), \
                patch.object(worker, 'matroska_package_tools', return_value=('p', 'e', None)), \
                patch.object(worker, 'lookup_automatic', side_effect=lookup), \
                patch.object(worker, 'layout_step', return_value=None), \
                patch.object(worker, 'RUN_TOKEN', token), \
                patch.object(worker.library, 'from_embedded', side_effect=lambda *a: dict(self.record)), \
                patch.object(worker.library, 'episode_from_filename', side_effect=lambda *a: self.hint), \
                patch.object(worker.library, 'local_artwork', return_value={'poster.jpg': b'local poster'}), \
                patch.object(worker.library, 'movie_layout', return_value={'fast_start': False}), \
                patch.object(worker.library, 'catalog_artwork_full', side_effect=download), \
                patch.object(worker.library, 'package', side_effect=package), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                worker.run_lookup_tag_job(text if text is not None else self.request())
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def assert_nothing_looked_up_or_saved(self):
        self.assertEqual(self.calls['lookup'], 0)
        self.assertEqual(self.calls['package'], 0)
        self.assertEqual(self.calls['download'], [])


class RequestIsChecked(LookupJobCase):
    # Scenario: a request that is not exactly {"source", "destination"} as text is refused before any lookup. A failure
    # means a damaged saved queue could start a look-up on the wrong thing.
    def test_bad_requests_are_refused_before_any_network_call(self):
        bad = ['not json', '[]', '"text"', '{}', json.dumps({'source': str(self.source)}),
               json.dumps({'destination': str(self.folder)}), self.request(extra='x'),
               self.request(source=5), self.request(destination=['a']), self.request(source=''), self.request(destination='')]
        for text in bad:
            with self.subTest(text=text):
                code, _, error = self.run_job(text)
                self.assertEqual(code, 1)
                self.assertTrue(FINAL_FAILURE.search(error), error)
                self.assert_nothing_looked_up_or_saved()

    def test_the_request_function_returns_the_two_paths(self):
        source, folder = worker.lookup_request(self.request())
        self.assertEqual((source, folder), (self.source, self.folder))


class FilesAreChecked(LookupJobCase):
    # Scenario: each of these is refused with a final failure line, and nothing goes online. A failure means the job
    # could reach the network or write for a file it must not touch.
    def refused(self, why, **changes):
        code, _, error = self.run_job(self.request(**changes))
        self.assertEqual(code, 1, why)
        self.assertTrue(FINAL_FAILURE.search(error), error)
        self.assert_nothing_looked_up_or_saved()
        return error

    def test_a_missing_source(self):
        self.refused('missing', source=str(self.base / 'gone.mkv'))

    def test_a_television_recording(self):
        recording = self.base / 'Show.ts'
        recording.write_bytes(b'x')
        self.assertIn('television recording', self.refused('television', source=str(recording)))

    def test_an_unsupported_type(self):
        song = self.base / 'Song.mp3'
        song.write_bytes(b'x')
        self.refused('type', source=str(song))

    def test_a_destination_that_is_not_a_folder(self):
        self.refused('destination', destination=str(self.base / 'nothing-here'))
        self.refused('file as destination', destination=str(self.source))

    def test_a_package_folder_that_is_already_there(self):
        (self.folder / 'Film (2020) - library package').mkdir()
        self.assertIn('already in that folder', self.refused('exists'))


class AppliedLookup(LookupJobCase):
    # Scenario: a sure match saves a package in the right folder and announces it. A failure means a good lookup is lost
    # or the app is not told the package is in place.
    def test_an_applied_lookup_writes_the_package_and_announces_it(self):
        code, out, _ = self.run_job(token='abc')
        self.assertIsNone(code)
        package = self.folder / 'Film (2020) - library package'
        self.assertTrue(package.is_dir())
        self.assertIn(f'MEEDYA_SAVED=abc:{package}', out)
        self.assertEqual(self.calls['package'], 1)
        # The "Needs review" row must point at the source file, so no destination is given to the lookup.
        self.assertIsNone(self.calls['destination'])

    def test_the_marker_comes_after_the_package_is_made(self):
        _, out, _ = self.run_job(token='t')
        self.assertLess(out.index('Writing media tags'), out.index('MEEDYA_SAVED='))

    # Scenario: catalog pictures are fetched only for an applied lookup, replace the local one of the role, and fan art is
    # kept only as a JPEG.
    def test_catalog_artwork_replaces_local_and_fan_art_is_jpeg_only(self):
        self.catalog_artwork = {'poster': 'https://x/poster.png', 'fanart': 'https://x/fan.png', 'clearlogo': 'https://x/logo.png'}
        self.run_job()
        art = self.calls['artwork']
        self.assertEqual(sorted(art), ['clearlogo.png', 'poster.png'])
        self.assertNotIn('poster.jpg', art)
        self.assertEqual(len(self.calls['download']), 3)
        self.assertIn('poster_artwork', self.calls['record']['sources'])
        self.assertNotIn('fanart_artwork', self.calls['record']['sources'])

    def test_local_artwork_stays_when_the_catalog_has_none(self):
        self.run_job()
        self.assertEqual(self.calls['artwork'], {'poster.jpg': b'local poster'})


class NoSureMatch(LookupJobCase):
    # Scenario: anything but an applied lookup saves nothing, fetches no pictures, and ends with a final failure line the
    # queue can read. A failure means a file could be tagged with a guess.
    def check(self, outcome):
        self.outcome = outcome
        self.catalog_artwork = {'poster': 'https://x/poster.jpg'}
        code, _, error = self.run_job()
        self.assertEqual(code, 1)
        self.assertTrue(FINAL_FAILURE.search(error), error)
        self.assertIn('nothing was saved', error)
        self.assertEqual(self.calls['package'], 0)
        self.assertEqual(self.calls['download'], [])
        self.assertEqual(list(self.folder.iterdir()), [])
        return error

    def test_held(self):
        self.assertIn('Needs review', self.check('held'))

    def test_skipped(self):
        self.assertNotIn('Needs review', self.check('skipped'))

    def test_none(self):
        self.check('none')

    def test_a_raising_lookup(self):
        self.lookup_error = RuntimeError('the catalog fell over')
        code, _, error = self.run_job()
        self.assertEqual(code, 1)
        self.assertTrue(FINAL_FAILURE.search(error), error)
        self.assertEqual(self.calls['package'], 0)


class NameAndTagsDisagree(LookupJobCase):
    # Scenario: the file name says S01E02 and the tags say S01E05: nothing is looked up or saved.
    def test_a_conflicting_episode_looks_up_nothing(self):
        self.record = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 5}
        self.hint = {'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'S01E02'}
        code, _, error = self.run_job()
        self.assertEqual(code, 1)
        self.assertIn('different episodes', error)
        self.assertTrue(FINAL_FAILURE.search(error), error)
        self.assert_nothing_looked_up_or_saved()

    def test_a_matching_episode_goes_on(self):
        self.record = {'type': 'episode', 'show': 'Some Show', 'season': 1, 'episode': 2}
        self.hint = {'show': 'Some Show', 'season': 1, 'episode': 2, 'title': 'S01E02'}
        code, _, _ = self.run_job()
        self.assertIsNone(code)
        self.assertEqual(self.calls['package'], 1)


class PackageNotesReachTheLog(LookupJobCase):
    # Scenario (#579 point 5): the package is told to report its notes (for example about pictures) to the Run Log. A failure
    # means those notes are lost in a queued look-up.
    def test_the_package_is_given_the_progress_reporter(self):
        self.run_job()
        self.assertEqual(self.calls['package'], 1)
        self.assertIs(self.calls['note'], worker.progress)


class WhichCatalogsQuestion(unittest.TestCase):
    # Scenario: with the setting "ask which catalogs each time" a queued look-up still uses the automatic lookup and never
    # the provider question. A failure means a queued file could stop and wait at a question nobody sees.
    def test_the_job_calls_the_automatic_lookup_and_not_the_question(self):
        job = block(WORKER, 'def run_lookup_tag_job(', '# The chapter editor')
        self.assertIn('lookup_automatic(', job)
        self.assertNotIn('lookup_library_metadata', job)
        self.assertNotIn('lookup_for_job', job)

    def test_ask_mode_still_never_asks(self):
        asked = []
        with patch.dict(worker.catalog_settings, {'mode': 'ask'}), \
                patch.object(worker, 'lookup_library_metadata', side_effect=lambda *a, **k: asked.append(a)):
            case = LookupJobCase('run_job')
            case.setUp()
            case.run_job()
            case.doCleanups()
        self.assertEqual(asked, [])


class DispatchClaimsTheSource(unittest.TestCase):
    # Scenario: the command claims the source and the package folder, and is one a Stop can end.
    def test_the_dispatch_branch(self):
        branch = block(WORKER, "elif len(sys.argv) == 3 and sys.argv[1] == '--metadata-lookup':", '# Chapter commands')
        self.assertIn("(str(wanted_source), 'source')", branch)
        self.assertIn("'output')", branch)
        self.assertIn('claimed_for_job(wanted', branch)
        self.assertIn('run_lookup_tag_job(', branch)

    def test_it_is_stoppable(self):
        self.assertIn(['--metadata-lookup'], worker.STOPPABLE_COMMANDS)


class AppSide(unittest.TestCase):
    # Scenario: source rules for the app. A failure means the button, the job words or the Stop branch was changed.
    def test_the_metadata_tab_has_the_button_in_both_states(self):
        self.assertIn('Button("Look Up & Tag Several Files…", action: workflow.queueLookups)', APP)
        self.assertEqual(APP.count('LookUpSeveralButton(workflow: workflow)'), 2)

    def test_the_job_uses_the_new_worker_mode_and_the_new_kind(self):
        queue = block(APP, 'func queueLookups() {', 'Confirm same-path replacement')
        self.assertIn('"--metadata-lookup"', queue)
        self.assertIn('jobKind: .lookupTag', queue)
        self.assertIn('LookupQueueRules.refusal(', queue)
        self.assertIn('claimRefusal(', queue)
        self.assertIn('askTimeMachineSoon(for: added)', queue)
        self.assertIn('Tick at least one catalog in Settings, Catalogs, under Automatic Lookup.', queue)
        self.assertIn('case lookupTag', JOBS)

    def test_the_stopped_after_saved_branch_names_the_new_kind(self):
        branch = block(APP, 'lastRunStopped, job.jobKind == .metadataSave || job.jobKind == .lookupTag, let savedPath',
                       '} else if lastRunStopped {')
        self.assertIn('Stop came after it finished', branch)
        self.assertNotIn('pendingJobs.insert', branch)

    def test_the_stop_question_uses_the_metadata_wording(self):
        self.assertIn('let isTags = activeJob?.jobKind == .metadataSave || activeJob?.jobKind == .lookupTag', APP)

    def test_a_lookup_row_has_no_edit(self):
        self.assertIn('if job.jobKind != .iamfCopy && job.jobKind != .lookupTag && job.jobKind != .discSave && job.jobKind != .layoutFix {', APP)  # a disc save and a layout fix row have no edit either
        self.assertIn('case .lookupTag:', block(APP, 'func editPendingJob(', 'private func editRemuxJob'))

    def test_the_catalog_lookup_may_ask_in_the_app_panel(self):
        self.assertIn('request.first == "--metadata-lookup"', APP)
        self.assertIn('case "--metadata", "--metadata-lookup":', APP)

    def test_an_unknown_saved_kind_is_never_made_a_remux(self):
        store = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertIn('unknownKindSentence', store)
        self.assertIn('QueueJobKind.lookupTag.rawValue', store)

    def test_a_look_up_held_for_review_is_listed_under_needs_review(self):
        # The worker ends a held look-up with status 1 on purpose (nothing is saved); the file must still be listed.
        self.assertIn('if arguments.first == "--metadata-lookup" { heldLookups.append(contentsOf: heldByThisJob) }', APP)


if __name__ == '__main__':
    unittest.main()
