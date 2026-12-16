# Checks the quick fixes of the metadata work: audio title wording, the TheTVDB credit, the pre-selected first result
# and the language check accepting a stored three-letter code (D-210, D-211, D-212).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network: provider replies are hand-written samples in each catalog's documented shape."""
# json: parses the saved sample reply from TheTVDB.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# patch replaces a function with a stand-in for the length of a with-block, so no network or dialog is used.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The library-lookup module (catalog searches).
import library_metadata as library
# The main worker module (titles, language checks, dialogs).
import remux_helper as worker

# Folder of saved, hand-written catalog replies used instead of live network calls.
RESPONSES = Path(__file__).resolve().parent / 'catalog_responses'


# Protects the wording of automatically generated audio track titles. A failure means titles such as "5.1 Surround"
# changed, so tracks get names people did not expect (D-210).
class AudioTitleTests(unittest.TestCase):
    # Scenario: feed a table of channel layouts to the layout-word function. A failure means one layout gets the wrong
    # word (stereo must give nothing because it is the default; unknown layouts fall back to a channel count).
    def test_layout_words(self):
        # Each row is (ffprobe layout name, channel count, wording expected).
        for layout, channels, expected in (
                ('mono', 1, 'Mono'), ('stereo', 2, ''), ('5.0', 5, '5.0 Surround'), ('5.0(side)', 5, '5.0 Surround'),
                ('5.1', 6, '5.1 Surround'), ('5.1(side)', 6, '5.1 Surround'), ('7.1', 8, '7.1 Surround'),
                ('7.1(wide)', 8, '7.1 Surround (wide)'), ('7.1(top)', 8, '7.1 Surround (top)'),
                ('quad', 4, 'quad'), (None, 3, '3 channels')):
            # subTest reports each failing layout separately.
            with self.subTest(layout=layout):
                # The wording must match the table.
                self.assertEqual(worker.audio_title_layout({'channel_layout': layout, 'channels': channels}), expected)

    # Scenario: build a full automatic title for a 5.1(side) E-AC-3 track. A failure means "(side)" leaks into the
    # title, or the language or codec name changed.
    def test_generated_title_has_no_side(self):
        # A minimal ffprobe-style stream description for the track.
        source = {'codec_type': 'audio', 'codec_name': 'eac3', 'channels': 6, 'channel_layout': '5.1(side)',
                  'tags': {'language': 'eng'}, 'disposition': {}}
        # Generate the title (the source is passed twice because input and output streams are the same here).
        title = worker.auto_track_title(source, source, None)
        # Language, codec marketing name and layout, joined by a middle dot.
        self.assertEqual(title, 'English · Dolby Digital Plus 5.1 Surround')


# Protects the language check: it must accept the three-letter codes that older files store, and agree with the
# saving code (D-211). A failure means a file's stored language is shown as invalid or saving refuses it.
class LanguageCheckTests(unittest.TestCase):
    # Scenario: check some three-letter codes. A failure means a stored code is wrongly rejected, the wrong name is
    # shown, or capitals break it.
    def test_stored_three_letter_codes_are_valid(self):
        # Each row is (code, expected language name); ENG checks upper case is accepted.
        for code, name in (('eng', 'English'), ('spa', 'Spanish'), ('fre', 'French'), ('ENG', 'English')):
            # One sub-result per code.
            with self.subTest(code=code):
                # Ask the worker for its verdict.
                answer = worker.check_language_tag(code)
                # Must be valid; the answer is printed on failure.
                self.assertTrue(answer['valid'], answer)
                # The reported name must match.
                self.assertEqual(answer['name'], name)
        # "und" (undetermined) is a special code that must stay valid.
        self.assertTrue(worker.check_language_tag('und')['valid'])

    # Scenario: for many inputs, compare the checker's verdict with whether the saving function raises. A failure
    # means the box says "valid" but save then fails, or the reverse.
    def test_checker_and_saver_agree(self):
        # Mix of valid codes, valid tags, bad tags, a full word and empty text.
        for text in ('eng', 'fre', 'en-GB', 'zh-Hant-TW', 'xx-bad-tag', 'english', ''):
            # Try the saver; a ValueError means it refuses the text.
            try:
                # Only whether it raises matters, not the return value.
                worker.editor_language(text)
                # No error: it would be saved.
                saves = True
            # Refusal is signalled by ValueError.
            except ValueError:
                # Remember that saving is refused.
                saves = False
            # One sub-result per input text.
            with self.subTest(text=text):
                # The checker's verdict must equal the saver's behaviour.
                self.assertEqual(worker.check_language_tag(text)['valid'], saves)


# Protects the TheTVDB credit: results are filtered, one credit caption is shown, and the credit reaches the record
# and the Metadata tab (D-212). A failure means the licence-required credit is missing or doubled.
class TvdbCreditTests(unittest.TestCase):
    # Load the saved sample search reply from disk.
    def sample(self):
        # Parse the JSON file (a TheTVDB search for Law and Order: SVU).
        return json.loads((RESPONSES / 'tvdb_search_law_and_order_svu.json').read_text())

    # Scenario: run the show search on the sample, then open the chooser with a stand-in. A failure means non-series
    # results leak in, the credit caption appears zero or two times, or the chooser would run a real dialog.
    def test_only_real_results_and_one_caption(self):
        # Replace the network call with the saved sample.
        with patch.object(library, 'catalog_json', return_value=self.sample()):
            # Search as the worker does, with a dummy token.
            series = library.tvdb_series('token', 'Law & Order: Special Victims Unit')
        # Only the two real series ids must remain.
        self.assertEqual([row['tvdb_id'] for row in series], ['75692', '76111'])
        # The display names the chooser will list.
        rows = [row['name'] for row in series]
        # Stand in for the chooser and for run (which would launch a dialog); one with-statement holds both patches.
        with (patch.object(worker, 'choose_catalog_result', return_value=0) as choose,
              patch.object(worker, 'run') as run):
            # The function must return the chosen index 0.
            self.assertEqual(worker.choose_tvdb_result('Choose the show.', rows), 0)
        # No real process may have been launched.
        run.assert_not_called()
        # The chooser must receive exactly the listed rows.
        self.assertEqual(choose.call_args.args[1], rows)
        # The prompt text must contain the credit exactly once.
        self.assertEqual(choose.call_args.args[0].count('Metadata provided by TheTVDB'), 1)
        # The prompt must also carry the web address.
        self.assertIn('https://thetvdb.com', choose.call_args.args[0])

    # Scenario: apply a TheTVDB match to an empty record. A failure means the attribution link or the per-episode
    # source link is missing from the saved record.
    def test_record_credit_and_attribution_link(self):
        # An empty record that only has the ids section.
        record = {'ids': {}}
        # Silence progress output.
        with patch.object(worker, 'progress'):
            # Apply a made-up series and episode match.
            worker.apply_tvdb_match(record, {'name': 'Example', 'tvdb_id': '1'}, {'name': 'Episode', 'id': 2})
        # The attribution must point at the TheTVDB home page.
        self.assertEqual(record['attributions']['tvdb']['url'], 'https://thetvdb.com/')
        # The source must be the dereferrer link for episode 2.
        self.assertEqual(record['sources']['tvdb'], 'https://thetvdb.com/dereferrer/episode/2')

    # Scenario: read the app's Swift source. A failure means the Metadata tab no longer shows the credit link, or
    # shows it without checking the flag.
    def test_metadata_tab_credit_flag(self):
        # Full text of the main app source file.
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        # The link with the exact credit wording must exist.
        self.assertIn('Link("Metadata provided by TheTVDB"', swift)
        # It must be shown only when the document's tvdbCredit flag is true.
        self.assertIn('document.tvdbCredit == true', swift)


# Protects the chooser's default: the first result is pre-selected, so pressing Return accepts it (D-212).
class PreselectTests(unittest.TestCase):
    # Scenario: open the chooser with one row and a stand-in dialog. A failure means the AppleScript no longer
    # preselects the first item, or the dialog is given the wrong default.
    def test_script_selects_first_row(self):
        # Replace the dialog call so nothing is shown and it "answers" row 1.
        with patch.object(worker, 'dialog', return_value='1. Only') as dialog:
            # The returned index must be 0, the first row.
            self.assertEqual(worker.choose_catalog_result('Pick', ['Only']), 0)
        # The script text must set the default item from its arguments.
        self.assertIn('default items {item 3 of argv}', dialog.call_args.args[0])
        # The default passed in must be the numbered first row.
        self.assertEqual(dialog.call_args.args[3], '1. Only')


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
