# Tests for the unsure-lookup question asked inside the app window (D-305, issue #433, second half): the Python side.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network and no real dialog. Subprocesses stand in for the app, writing the settings line and the answer lines."""
# io captures printed lines.
import io
# json builds and reads the protocol lines.
import json
# os.pipe stands in for the app's pipe.
import os
# Path locates the project source folder.
from pathlib import Path
# signal sends the stop request in the SIGTERM test.
import signal
# subprocess starts a stand-in worker.
import subprocess
# sys extends the import path and gives the Python to run.
import sys
# textwrap removes the indentation of the child scripts.
import textwrap
# unittest is the standard test framework.
import unittest
# patch replaces module values for one test.
from unittest.mock import patch

# The project source folder, for the child scripts too.
SRC = str(Path(__file__).resolve().parents[1] / 'src' / 'engine')
# Make the application source importable.
sys.path.insert(0, SRC)
# The worker module under test.
import remux_helper as worker
# The catalog rules.
import catalog_lookup


# A candidate dictionary shaped like the catalogs' results.
def candidate(provider, name, year, season=1, episode=1, title='Pilot', ident='1'):
    # The fields label() and rank_candidates read.
    return {'provider': provider, 'names': [name], 'year': year, 'season': season, 'episode': episode,
            'title': title, 'id': ident}


# Runs a child script in a new Python that can import the worker; returns the started process.
def start(script, stdin):
    # -I is not used because the child must import from the project source folder.
    return subprocess.Popen([sys.executable, '-c', 'import sys; sys.path.insert(0, %r)\n' % SRC + textwrap.dedent(script)],
                            stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


# The settings line the app sends first.
SETTINGS = {'key': 'k', 'pin': 'p', 'runToken': 'TOK', 'answers': 'app', 'jobPosition': '[2, 5]'}


# Reading the settings and keeping the answer channel (step 1).
class ChannelTests(unittest.TestCase):
    # Scenario: a tool the worker starts sees an empty input, while the worker still reads a later line.
    def test_child_tool_sees_empty_input_and_the_worker_reads_a_later_line(self):
        # The child worker: dispatch reads the settings, then the stand-in command runs a tool and reads an answer.
        script = '''
            import subprocess, sys
            import remux_helper as w
            def scenario(*a):
                tool = subprocess.run(['/bin/cat'], capture_output=True)
                print('TOOL', len(tool.stdout))
                print('LINE', w.ANSWER_STREAM.readline().decode().strip())
            w.leftovers.at_start = scenario
            sys.argv = ['x', '--settings-input', '--leftovers']
            w.dispatch()
        '''
        # The pipe the app writes to.
        child = start(script, subprocess.PIPE)
        # Settings line and a later line in one write, so a buffered reader would swallow the second.
        out, err = child.communicate(json.dumps(SETTINGS) + '\n{"id":1}\n')
        # The tool saw nothing, and the worker got the later line whole.
        self.assertIn('TOOL 0', out, err)
        self.assertIn('LINE {"id":1}', out)

    # Scenario: without the setting nothing changes: no answer channel is taken.
    def test_without_the_setting_there_is_no_answer_channel(self):
        # The same child, with the setting left out.
        script = '''
            import sys
            import remux_helper as w
            w.leftovers.at_start = lambda *a: print('STREAM', w.ANSWER_STREAM)
            sys.argv = ['x', '--settings-input', '--leftovers']
            w.dispatch()
        '''
        # Start the child.
        child = start(script, subprocess.PIPE)
        # Settings without 'answers'.
        out, err = child.communicate(json.dumps({'key': 'k', 'pin': 'p'}) + '\n')
        # No channel.
        self.assertIn('STREAM None', out, err)

    # Scenario: the app closes the input right after the line (no line break): the settings are still read.
    def test_the_settings_are_read_when_the_input_closes_right_away(self):
        # Child that reports what it read.
        script = '''
            import sys
            import remux_helper as w
            w.leftovers.at_start = lambda *a: print('TOKEN', w.RUN_TOKEN, w.JOB_POSITION, w.ANSWER_STREAM is not None)
            sys.argv = ['x', '--settings-input', '--leftovers']
            w.dispatch()
        '''
        # Start the child.
        child = start(script, subprocess.PIPE)
        # One line, no line break, then end of input.
        out, err = child.communicate(json.dumps(SETTINGS))
        # Read in full; the channel exists and reports end of input to the question.
        self.assertIn('TOKEN TOK (2, 5) True', out, err)

    # Scenario: a stop request (SIGTERM) while the worker is blocked waiting for an answer raises Cancelled.
    def test_sigterm_while_waiting_for_an_answer_cancels(self):
        # Child: stop handling on, a pipe that never gets an answer, one question.
        script = '''
            import os, sys
            import remux_helper as w
            import job_control
            job_control.enable()
            r, wr = os.pipe()
            w.ANSWER_STREAM = os.fdopen(r, 'rb', buffering=0)
            w.RUN_TOKEN = 'TOK'
            try:
                w.ask_in_app('a.mkv', 'movie', [{'provider': 'tmdb', 'names': ['A'], 'year': 2000, 'id': '1'}], 'why', ['A'])
            except job_control.Cancelled:
                print('CANCELLED', flush=True)
        '''
        # Start the child.
        child = start(script, subprocess.PIPE)
        # The question line proves the child is about to block on the read.
        first = child.stdout.readline()
        # It is the question.
        self.assertTrue(first.startswith('MEEDYA_CATALOG_QUESTION=TOK:'), first)
        # Ask the worker to stop.
        child.send_signal(signal.SIGTERM)
        # Collect the rest.
        out, err = child.communicate(timeout=30)
        # The wait ended with Cancelled.
        self.assertIn('CANCELLED', out, err)


# The question and the answers (step 3).
class QuestionTests(unittest.TestCase):
    # Two episodes, one from TheTVDB.
    OPTIONS = [candidate('tvdb', 'Ghosts', 2019), candidate('tmdb', 'Ghosts', 2021, ident='2')]

    # Scenario: the payload carries everything the sheet shows, and the name default is never a link.
    def test_payload_contents(self):
        # What the lookup read, and where the file is.
        job = {'path': '/a/b/Ghosts.mkv', 'position': (2, 5),
               'wanted': {'show': 'Ghosts', 'title': 'Pilot', 'year': '2019', 'season': 1, 'episode': 1}}
        # Build it; the first tried name is a link, which must never be the default.
        payload = worker.catalog_question_payload(7, 'Ghosts.mkv', 'episode', self.OPTIONS, 'why', ['https://x.test/1', 'Ghosts'],
                                                  job, ['sure', None])
        # Round-trips as JSON.
        payload = json.loads(json.dumps(payload))
        # Plain fields.
        self.assertEqual((payload['id'], payload['file'], payload['path'], payload['position'], payload['kind']),
                         (7, 'Ghosts.mkv', '/a/b/Ghosts.mkv', [2, 5], 'episode'))
        # What was read.
        self.assertEqual(payload['read'], {'show': 'Ghosts', 'title': 'Pilot', 'year': '2019', 'season': 1, 'episode': 1})
        # Reason, names tried, credit and the name default.
        self.assertEqual((payload['why'], payload['tried'], payload['tvdb_credit'], payload['name_default']),
                         ('why', ['https://x.test/1', 'Ghosts'], True, 'Ghosts'))
        # Options with their levels.
        self.assertEqual([(o['level'], o['catalog']) for o in payload['options']], [('sure', 'TheTVDB'), (None, 'TMDB')])
        # Each label is one line.
        self.assertTrue(all('\n' not in o['label'] and o['label'] for o in payload['options']))

    # Scenario: no position, no levels, a film and music, 20 options: unknown parts are null, 15 rows at most.
    def test_payload_without_position_or_levels_and_with_many_options(self):
        # Twenty film entries from one catalog.
        many = [candidate('tmdb', f'Film {n}', 2000, ident=str(n)) for n in range(20)]
        # Film, no job.
        payload = worker.catalog_question_payload(1, 'f.mkv', 'movie', many, 'why', ['Film'])
        # Fifteen rows, no position, no credit, kind film, every level null.
        self.assertEqual((len(payload['options']), payload['position'], payload['tvdb_credit'], payload['kind']),
                         (15, None, False, 'film'))
        # No level was given.
        self.assertTrue(all(o['level'] is None for o in payload['options']))
        # A music kind is reported as music.
        self.assertEqual(worker.catalog_question_payload(1, 'f.flac', 'track', [], 'why', [])['kind'], 'music')

    # Scenario: every answer kind is understood, and bad ones skip with a reason.
    def test_every_answer_kind(self):
        # Shorthand for the parser with question 3 and 4 rows.
        parse = lambda line: worker.parse_catalog_answer(line, 3, 4)
        # A pick, a name, an id, skip and skip all.
        self.assertEqual(parse('{"id":3,"action":"pick","index":2}'), {'action': 'pick', 'index': 2})
        self.assertEqual(parse('{"id":3,"action":"name","text":"  Ghosts US "}'), {'action': 'name', 'text': 'Ghosts US'})
        self.assertEqual(parse('{"id":3,"action":"id","text":"123"}'), {'action': 'id', 'text': '123'})
        self.assertEqual(parse('{"id":3,"action":"skip"}'), {'action': 'skip'})
        self.assertEqual(parse('{"id":3,"action":"skip_all"}'), {'action': 'skip_all'})
        # A stale or missing id is ignored (keep waiting).
        self.assertIsNone(parse('{"id":2,"action":"skip"}'))
        self.assertIsNone(parse('{"action":"skip"}'))
        # Bad answers all skip and say why.
        for bad in ('not json', '[1]', '{"id":3,"action":"pick","index":4}', '{"id":3,"action":"pick","index":-1}',
                    '{"id":3,"action":"pick"}', '{"id":3,"action":"name","text":"   "}', '{"id":3,"action":"id"}',
                    '{"id":3,"action":"dance"}', ''):
            # Each is a skip with a problem sentence.
            answer = parse(bad)
            self.assertEqual(answer['action'], 'skip', bad)
            self.assertTrue(answer['problem'], bad)
        # Over-long text is cut to 500 characters.
        long_text = parse(json.dumps({'id': 3, 'action': 'name', 'text': 'x' * 900}))
        self.assertEqual(len(long_text['text']), 500)

    # Scenario: ask_in_app prints the question, ignores a stale line, and returns the chosen candidate.
    def test_ask_in_app_round_trip_and_end_of_input(self):
        # The app's pipe: answers are written, then the writing end is closed.
        read_end, write_end = os.pipe()
        # Stale answer, then the real one, then the end of input.
        os.write(write_end, b'{"id":99,"action":"skip"}\n{"id":1,"action":"pick","index":1}\n')
        os.close(write_end)
        # Use it as the answer channel with a fresh question counter, capturing printed lines.
        with patch.object(worker, 'ANSWER_STREAM', os.fdopen(read_end, 'rb', buffering=0)), \
                patch.object(worker, 'RUN_TOKEN', 'TOK'), patch.object(worker, 'catalog_question_next', 1), \
                patch('sys.stdout', new_callable=io.StringIO) as shown:
            # First question is answered by the pick.
            first = worker.ask_in_app('g.mkv', 'episode', self.OPTIONS, 'why', ['Ghosts'])
            # Second question meets the end of input.
            second = worker.ask_in_app('g.mkv', 'episode', self.OPTIONS, 'why', ['Ghosts'])
        # The pick returned the second candidate.
        self.assertEqual(first, {'action': 'pick', 'candidate': self.OPTIONS[1]})
        # The end of input is a skip.
        self.assertEqual(second, {'action': 'skip'})
        # Two question lines with the token and the question numbers, and one Run Log line for the end of input.
        lines = shown.getvalue().splitlines()
        questions = [line for line in lines if line.startswith('MEEDYA_CATALOG_QUESTION=TOK:')]
        self.assertEqual([json.loads(q.split(':', 1)[1])['id'] for q in questions], [1, 2])
        self.assertTrue(any('closed the answer channel' in line for line in lines))

    # Scenario: through resolve(), the person searches again and then picks; levels are sent and 'Searched again' is logged.
    def test_resolve_round_trip_with_searched_again(self):
        # Fake catalog: the first name finds two entries, the typed name finds one sure one.
        class Provider:
            key, name = 'tmdb', 'TMDB'
            find_id = None
            applied = []

            def find(self, text):
                # 'Ghosts' is doubtful; 'Ghosts US' finds the right one.
                return ([candidate('tmdb', 'Ghosts', 2019), candidate('tmdb', 'Ghosts', 2021, ident='2')] if text == 'Ghosts'
                        else [candidate('tmdb', 'Ghosts US', 2021, ident='3')])

            def apply(self, record, found):
                # Record what was applied.
                self.applied.append(found['id'])
        # The app's pipe: search again with a name, then pick the one row.
        read_end, write_end = os.pipe()
        os.write(write_end, b'{"id":1,"action":"name","text":"Ghosts US"}\n{"id":2,"action":"pick","index":0}\n')
        os.close(write_end)
        # Notes for the Run Log.
        notes = []
        # What the sheet was sent.
        sent = []
        # Wanted facts.
        wanted = {'show': 'Ghosts', 'season': 1, 'episode': 1, 'title': None, 'year': ''}
        # Run with the channel in place and the printed lines captured.
        with patch.object(worker, 'ANSWER_STREAM', os.fdopen(read_end, 'rb', buffering=0)), \
                patch.object(worker, 'RUN_TOKEN', 'TOK'), patch.object(worker, 'catalog_question_next', 1), \
                patch('sys.stdout', new_callable=io.StringIO) as shown, patch.object(catalog_lookup, '_apply', return_value=True):
            # Ask through the real ask_uncertain, which must pick the in-app route.
            outcome = catalog_lookup.resolve(
                'episode', wanted, [Provider()], 'ask',
                lambda options, why, tried, levels: sent.append(levels) or worker.ask_uncertain('g.mkv', 'episode', options, why, tried, None, levels),
                notes.append, {})
        # The picked entry was applied.
        self.assertEqual([c['id'] for _, c in outcome.applied], ['3'])
        # The second question's list came from the typed name and was ranked against it: one 'sure' row.
        self.assertEqual(sent[1], ['sure'])
        # The run log says it searched again.
        self.assertTrue(any(note.startswith("Searched again with 'Ghosts US'") for note in notes))
        # Both questions reached the app, the first carrying its levels as a list parallel to the options.
        questions = [json.loads(line.split(':', 1)[1]) for line in shown.getvalue().splitlines()
                     if line.startswith('MEEDYA_CATALOG_QUESTION=')]
        self.assertEqual(len(questions), 2)
        self.assertEqual([o['level'] for o in questions[0]['options']], sent[0])

    # Scenario: skip all returns skip_all from ask_uncertain, and lookup_automatic's message is unchanged elsewhere.
    def test_skip_all_line(self):
        # The pipe holds one skip-all answer.
        read_end, write_end = os.pipe()
        os.write(write_end, b'{"id":1,"action":"skip_all"}\n')
        os.close(write_end)
        # Ask once.
        with patch.object(worker, 'ANSWER_STREAM', os.fdopen(read_end, 'rb', buffering=0)), \
                patch.object(worker, 'RUN_TOKEN', 'TOK'), patch.object(worker, 'catalog_question_next', 1), \
                patch('sys.stdout', new_callable=io.StringIO):
            # The answer is skip all.
            self.assertEqual(worker.ask_uncertain('g.mkv', 'episode', self.OPTIONS, 'why', ['Ghosts']), {'action': 'skip_all'})

    # Scenario: without the answer channel the old dialog is still used (the tests patch worker.dialog).
    def test_without_the_channel_the_dialog_is_used(self):
        # Patch the dialog to return the first row.
        with patch.object(worker, 'ANSWER_STREAM', None), patch.object(worker, 'dialog', side_effect=lambda *a: a[3]) as dialog:
            # The first option row is chosen.
            answer = worker.ask_uncertain('g.mkv', 'episode', self.OPTIONS, 'why', ['Ghosts'])
        # The dialog was asked once and its choice applied.
        dialog.assert_called_once()
        self.assertEqual(answer['action'], 'pick')


# Allow running the file directly.
if __name__ == '__main__':
    # Run the tests.
    unittest.main()
