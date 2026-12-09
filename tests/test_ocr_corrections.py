# Tests for D-300 step 3: the versioned OCR correction table (src/ocr_corrections.py + .json), its use in the draft and the setting.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fast tests: no Vision, no Swift. The draft test replaces the compile and reader steps with stand-ins."""
# json reads the review file the draft writes.
import json
# os holds the environment the setting travels in.
import os
# re finds the rule ids in the table.
import re
# sys.path is edited so src/ modules import.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the standard test framework.
import unittest
# Path locates files.
from pathlib import Path
# mock swaps real steps for stand-ins.
from unittest import mock

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Put src first on the import path.
sys.path.insert(0, str(ROOT / 'src'))
# Module under test: the table and its handlers.
import ocr_corrections as oc
# Module under test: the draft maker.
import remux_helper as worker

# The music note the rules produce.
NOTE = '♪'


# Protects each rule: it fires on its example and stays quiet on the negatives.
class RuleTests(unittest.TestCase):
    # Each (input, expected output, expected rule id) the table must produce.
    FIRES = [
        ('• Somewhere over the rainbow', NOTE + ' Somewhere over the rainbow', 'q-001'),
        ('¿ We will rock you', NOTE + ' We will rock you', 'q-001'),
        ('Take me home country •', 'Take me home country ' + NOTE, 'q-002'),
        ('&', NOTE, 'q-003'),
        ('•', NOTE, 'q-003'),
        ('IDOOR SLAMS]', '[DOOR SLAMS]', 'q-004'),
        ('IMAN] Come on, we have to go.', '[MAN] Come on, we have to go.', 'q-004'),
        ('lphone ringing]', '[phone ringing]', 'q-004'),
        ('[DOOR SLAMSI', '[DOOR SLAMS]', 'q-005'),
        ('[GUNSHOT|', '[GUNSHOT]', 'q-005'),
        ('lsighs)', '(sighs)', 'q-006'),
        ('(LAUGHINGl', '(LAUGHING)', 'q-007'),
        ('| am sure', 'I am sure', 'q-008'),
        ('and | only have three', 'and I only have three', 'q-008'),
    ]
    # Lines that must come back untouched: names, initials, ampersands in names, real words.
    UNCHANGED = ['J. Smith', 'Mr J Smith is here', 'J Smith', 'S&P 500 fell', 'Q&A starts at nine', 'She works for AT&T now',
                 'Jack went home', 'I love you', 'Add 8 fl oz of water', 'Thanks, J', 'Hello J', 'Tom & Jerry are on', 'J Smith went home', 'Thank you, Agent J', 'It is spelled with an s', 'Procter &', '& Jerry are here',
                 'Say the letter r', 'Ich bin s', 'Take me home country &', '& Happy birthday to you',
                 'In case of fire, run', 'In case]', 'Vitamin D and vitamin K', 'Terminal S is closed', 'I think so]',
                 '[DOOR SLAMS]', '(sighs)', 'I am here', 'Smith & Wesson', 'A | B']

    # Every example fires exactly the named rule and gives the named text.
    def test_each_rule_fires_on_its_example(self):
        for text, want, rule in self.FIRES:
            with self.subTest(text=text):
                got, ids = oc.apply_table(text)
                self.assertEqual(got, want)
                self.assertIn(rule, ids)

    # Negatives are never changed and no rule id is reported.
    def test_negatives_do_not_change(self):
        for text in self.UNCHANGED:
            with self.subTest(text=text):
                self.assertEqual(oc.apply_table(text), (text, []))

    # The table version is a whole number and ids are well formed, unique and each handler exists.
    def test_table_shape(self):
        table = oc.load_table()
        self.assertIsInstance(table['table_version'], int)
        self.assertGreaterEqual(table['table_version'], 1)
        ids = [rule['id'] for rule in table['rules']]
        self.assertEqual(len(ids), len(set(ids)))
        for rule in table['rules']:
            self.assertRegex(rule['id'], r'^q-\d{3}$')
            self.assertLessEqual(rule['added_in'], table['table_version'])
            self.assertIn(rule['handler'], oc.HANDLERS)
            self.assertTrue(rule['description'] and rule['context'])
            self.assertIn('retired_in', rule)

    # A retired rule stays in the file but never fires.
    def test_retired_rule_is_skipped(self):
        table = oc.load_table()
        for rule in table['rules']:
            rule['retired_in'] = 2
        self.assertEqual(oc.apply_table('• Happy birthday to you', table), ('• Happy birthday to you', []))

    # Rule ids are never reused: the shipped table's ids must all appear in the table above in the documented range.
    def test_ids_are_sequential_and_present(self):
        ids = [rule['id'] for rule in oc.load_table()['rules']]
        self.assertEqual(ids, ['q-%03d' % number for number in range(1, len(ids) + 1)])

    # The environment switch: missing means on, only '0' turns it off.
    def test_switch(self):
        self.assertTrue(oc.cleanup_enabled({}))
        self.assertTrue(oc.cleanup_enabled({'MEEDYA_OCR_CLEANUP': '1'}))
        self.assertFalse(oc.cleanup_enabled({'MEEDYA_OCR_CLEANUP': '0'}))


# Runs the table on whole cues (lists of lines) with a track language; returns just the texts.
def cue(lines, language='en'):
    return [text for text, _ in oc.apply_cue(lines, language)]


# The three serious faults found in review of the first table (wrapped brackets, other languages, ordinary letters).
class CueSafetyTests(unittest.TestCase):
    # Wrapped sound descriptions: no real letter is eaten and no bracket is invented.
    def test_wrapped_descriptions_unchanged(self):
        for lines in (['(both looking away /', 'laughing loudly)'], ['[SPEAKING', 'INAUDIBLE]'], ['(she', 'looks away)'],
                      ['[SPEAKING HINDI', 'WELL]'], ['[SPEAKING HINDI', 'AND ENGLISH]'], ['(he looks', 'lovingly at her)']):
            with self.subTest(lines=lines):
                self.assertEqual(cue(lines), lines)
                self.assertEqual(cue(lines, None), lines)

    # The repairs still work in a cue where the brackets are genuinely unpaired, also with other lines in the cue.
    def test_brackets_still_repaired(self):
        self.assertEqual(cue(['IDOOR SLAMS]']), ['[DOOR SLAMS]'])
        self.assertEqual(cue(['[DOOR SLAMSI']), ['[DOOR SLAMS]'])
        self.assertEqual(cue(['IMAN] Come on,', 'we have to go.']), ['[MAN] Come on,', 'we have to go.'])
        self.assertEqual(cue(['Wait here.', 'IDOOR SLAMS]']), ['Wait here.', '[DOOR SLAMS]'])
        self.assertEqual(cue(['lsighs)']), ['(sighs)'])
        # A lower-case description is only repaired on a one-line cue.
        self.assertEqual(cue(['Wait here.', 'lsighs)']), ['Wait here.', 'lsighs)'])
        # Two stray closing brackets are not one clear fault: left alone.
        self.assertEqual(cue(['IDOOR SLAMS]', 'IGUN FIRES]']), ['IDOOR SLAMS]', 'IGUN FIRES]'])

    # Song evidence turns letter lookalikes into notes on English tracks.
    def test_letters_with_evidence_english(self):
        self.assertEqual(cue(['J Happy birthday to you']), ['J Happy birthday to you'])
        self.assertEqual(cue(['J Hello there J']), [NOTE + ' Hello there ' + NOTE])
        self.assertEqual(cue(['♪ la la la', 'J Happy birthday to you']), ['♪ la la la', NOTE + ' Happy birthday to you'])
        self.assertEqual(cue(['• Happy birthday', 'to you s']), [NOTE + ' Happy birthday', 'to you ' + NOTE])
        self.assertEqual(cue(['&', 'Happy birthday to you s']), [NOTE, 'Happy birthday to you ' + NOTE])
        self.assertEqual(cue(['J', '♪ Happy birthday']), [NOTE, '♪ Happy birthday'])
        self.assertEqual(cue(['J']), ['J'])
        self.assertEqual(cue(['& Happy birthday to you &']), [NOTE + ' Happy birthday to you ' + NOTE])

    # Letters are never touched on non-English or unknown tracks, even with evidence; bullet and inverted question mark still are.
    def test_letters_need_english(self):
        czech = ['S tebou jsem šťastný.']
        for language in ('cs', 'hr', 'sk', 'und', None, 'ces'):
            with self.subTest(language=language):
                self.assertEqual(cue(czech, language), czech)
                self.assertEqual(cue(['S tebou jsem šťastný ♪'], language), ['S tebou jsem šťastný ♪'])
                self.assertEqual(cue(['• Happy birthday', 'to you s'], language), [NOTE + ' Happy birthday', 'to you s'])
        # The Czech line with song evidence is still safe on a Czech track.
        self.assertEqual(cue(['S tebou jsem šťastný.', '♪ la la'], 'cs'), ['S tebou jsem šťastný.', '♪ la la'])

    # Ordinary English text with a capital or lower-case letter at the edge is not a song.
    def test_english_names_and_letters_unchanged(self):
        for line in ('J Smith went home', 'Thank you, Agent J', 'Say it with an s', 'the letter r', 'J Smith', 'Mr J Smith is here',
                     'We met Agent J', 'Add the vitamin d', 'Procter &', '& Jerry are here'):
            with self.subTest(line=line):
                self.assertEqual(cue([line]), [line])
        self.assertEqual(cue(['Procter &', 'Gamble make soap']), ['Procter &', 'Gamble make soap'])
        self.assertEqual(cue(['J Smith went home', 'Agent J']), ['J Smith went home', 'Agent J'])

    # A malformed PGS_OCR_PREP value and the Chinese language mapping are pinned by reading the sources.
    def test_swift_prep_guard_and_chinese(self):
        swift = (ROOT / 'src' / 'pgs_ocr.swift').read_text(encoding='utf-8')
        self.assertIn('if pair.count > 1 { marginFraction', swift)
        self.assertIn('if pair.count < 2 { break }', swift)
        for value in ('chi', 'zho', 'zh', 'zh-Hant', 'zh-TW', 'zh_TW'):
            with self.subTest(value=value):
                self.assertEqual(worker.vision_language(value), 'zh-Hans,zh-Hant')
        # The language reaches the table in the draft: English test is by code.
        self.assertTrue(oc.is_english('eng') and oc.is_english('en-GB'))
        self.assertFalse(oc.is_english('und') or oc.is_english(None) or oc.is_english('ces'))


# Runs draft_pgs_subtitles with the compile and reader steps replaced, to check the three outputs.
class DraftTests(unittest.TestCase):
    # Make one fake track and run the draft; return (srt text, review list, ttml text).
    def draft(self, switch):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'a.sup').write_bytes(b'')
            entry = {'file': 'a.sup', 'language': 'eng', 'disposition': {}}
            # One event with one rectangle, then a clearing event.
            events = '0 1 1 720 480 0 100 400 300 40\n90000 2 0 720 480 0 0 0 0 0\n'
            reading = json.dumps({'file': '00000001.png', 'lines': [
                {'text': '• Happy birthday to you', 'x': 0.1, 'y': 0.8, 'w': 0.5, 'h': 0.05},
                {'text': '| am sure', 'x': 0.1, 'y': 0.9, 'w': 0.5, 'h': 0.05}]})

            # A stand-in for run(): the first three calls compile, the decoder prints events, the reader prints the lines.
            def fake_run(*args):
                if args[0].endswith('pgs-images') and len(args) == 3:
                    return events
                if args[0].endswith('pgs-ocr'):
                    return reading
                return ''
            environment = dict(os.environ, MEEDYA_OCR_CLEANUP=switch)
            with mock.patch.object(worker, 'run', fake_run), mock.patch.object(worker, 'tool', lambda name: name), \
                    mock.patch.dict(os.environ, environment, clear=True):
                worker.draft_pgs_subtitles(folder, [entry], folder)
            return ((folder / 'a.ocr-draft.srt').read_text(encoding='utf-8'),
                    json.loads((folder / 'a.ocr-review.json').read_text(encoding='utf-8')),
                    (folder / 'a.ocr-draft.ttml').read_text(encoding='utf-8'))

    # With cleanup on, the SRT and TTML use the corrected text; the review keeps Vision's raw text, the rule ids and the version.
    def test_corrected_draft_and_raw_review(self):
        srt, review, ttml = self.draft('1')
        self.assertIn(NOTE + ' Happy birthday to you', srt)
        self.assertIn('I am sure', srt)
        self.assertNotIn('• Happy', srt)
        self.assertIn(NOTE + ' Happy birthday to you', ttml)
        lines = review[0]['lines']
        self.assertEqual(lines[0]['text'], '• Happy birthday to you')
        self.assertEqual(lines[0]['corrected_text'], NOTE + ' Happy birthday to you')
        self.assertEqual(lines[0]['corrections'], ['q-001'])
        self.assertEqual(lines[1]['text'], '| am sure')
        self.assertEqual(lines[1]['corrections'], ['q-008'])
        self.assertEqual(review[0]['table_version'], oc.cached_table()['table_version'])

    # With the setting off, nothing changes and the review carries no corrections.
    def test_switch_off_leaves_text_alone(self):
        srt, review, ttml = self.draft('0')
        self.assertIn('• Happy birthday to you', srt)
        self.assertIn('| am sure', srt)
        self.assertNotIn(NOTE, srt + ttml)
        for line in review[0]['lines']:
            self.assertNotIn('corrections', line)
            self.assertNotIn('corrected_text', line)
        self.assertIsNone(review[0]['table_version'])


# Pins the Settings switch between the Swift app and the Python worker (same approach as test_b78d_remote_switch).
class SettingWiring(unittest.TestCase):
    # Read a source file as text.
    @staticmethod
    def read(name):
        return (ROOT / 'src' / name).read_text(encoding='utf-8')

    # The key name agrees, and the setting defaults to on.
    def test_key_and_default(self):
        text = self.read('ChapterPictures.swift')
        self.assertIn('"MEEDYA_OCR_CLEANUP"', text)
        block = text.split('enum OcrCleanupSetting')[1].split('\n}')[0]
        self.assertIn('as? Bool ?? true', block)
        self.assertIn('isOn ? "1" : "0"', block)

    # Settings shows the toggle and the main job passes the key.
    def test_toggle_and_launch(self):
        app = self.read('MacRemuxHelperApp.swift')
        self.assertIn('Toggle("Clean up music notes and punctuation read from picture subtitles"', app)
        self.assertIn('@AppStorage(OcrCleanupSetting.key)', app)
        self.assertIn('environment[OcrCleanupSetting.environmentKey] = OcrCleanupSetting.isOn', app)
        self.assertIn('your original "\n                        + "subtitle file is never touched', app)

    # The files are copied into the app by BuildApp.command.
    def test_files_are_bundled(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('ocr_corrections.py', build)
        self.assertIn('ocr_corrections.json', build)


if __name__ == '__main__':
    unittest.main()
