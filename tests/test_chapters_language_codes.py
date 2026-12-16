# Language codes in chapters: every two-letter language has a three-letter code, and no command prints a traceback.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: it is a regression test for review finding 1 of the chapter worker. Chapter names carry a
# language, and MP4 stores it as a packed ISO 639-2 three-letter code while Matroska stores ISO 639-2 plus an optional
# BCP 47 tag. It exercises src/engine/chapters.py (the table and the conversions), src/engine/chapter_mp4.py (the packed form) and
# src/engine/remux_helper.py (the command line entry point that must never print a Python traceback).
"""Review finding 1 of the chapter worker: 32 languages (he, id, la, ...) crashed every MP4 check and save."""
# contextlib.redirect_stderr captures what the worker prints to the error stream.
import contextlib
# io.StringIO is an in-memory text file used to hold that captured error text.
import io
# json builds the command-line job argument the worker expects.
import json
# Path locates the src folder relative to this test file.
from pathlib import Path
# sys gives access to the import path and to argv, which the tests replace.
import sys
# unittest is the standard test framework used by the whole tests folder.
import unittest
# patch temporarily replaces attributes so the tests need no real child process or terminal.
from unittest.mock import patch

# Make the project's src folder importable without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make sibling test helpers importable too.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The MP4 chapter writer: owns the packed three-letter language form.
import chapter_mp4
# The chapter model: language table, ISO conversions, XML writer.
import chapters
# The command line worker; imported as "worker" because tests call its dispatch() entry point.
import remux_helper as worker

# The two-letter tags that used to have no three-letter code and so crashed MP4 checks and saves (review finding 1).
OLD_GAPS = 'he id la ji aa ab ae an av ay bh bi ch cu fj ho hz ik kg kj kr kv li mh na ng nr oj pi tw ty vo'.split()


# Build a minimal one-chapter, one-edition document whose only chapter name uses the given language tag.
# Input: a language string (may be invalid on purpose). Output: a document dict as the chapter model uses it.
def document(language):
    # One chapter at time 0 with a single display name in the requested language; fixed uid 5 keeps output stable.
    chapter = chapters.new_chapter(0, [{'name': 'One', 'language': language}], uid=5)
    # Wrap it in a default edition (uid 9) and mark the origin as Matroska.
    return {'origin': 'mkv', 'editions': [chapters.new_edition([chapter], True, 9)]}


# Protects the language table: if any language loses its three-letter code, saving chapters to MP4 would crash
# or silently write 'und' (undetermined) for a language the person chose.
class LanguageCodes(unittest.TestCase):
    # Scenario: walk every two-letter tag in the table. A failure means a language has no valid ISO 639-2 code.
    def test_every_two_letter_language_maps_to_a_three_letter_code(self):
        # Index 0 of the language table is the mapping of known tags.
        tags = chapters._language_table()[0]
        # Keep only two-letter tags, sorted so a failure is reproducible.
        two = sorted(tag for tag in tags if len(tag) == 2)
        # Guard against the table loading empty, which would make the loop below pass for nothing.
        self.assertGreater(len(two), 100)
        # Check each tag in turn.
        for tag in two:
            # Bibliographic code (the default form, used by Matroska).
            code = chapters.iso_639_2(tag)
            # Terminologic code (the form MP4 uses).
            terminologic = chapters.iso_639_2(tag, terminologic=True)
            # Both must be exactly three lowercase letters; the tag is the failure message.
            self.assertRegex(code, '^[a-z]{3}$', tag)
            # Same shape check for the terminologic form.
            self.assertRegex(terminologic, '^[a-z]{3}$', tag)
            if tag != 'sh':   # Serbo-Croatian has no ISO 639-2 code; its tag is kept by the BCP 47 element (D-125)
                # Every other tag must keep its language rather than falling back to 'und'.
                self.assertNotEqual(code, 'und', f'{tag} lost its language')

    # Scenario: the specific tags that crashed before the fix, with their expected codes. A failure means the
    # table regressed for one of those languages.
    def test_the_languages_that_crashed_have_the_right_codes(self):
        # Hand-checked sample of the old gaps and the codes they must produce.
        expected = {'he': 'heb', 'id': 'ind', 'la': 'lat', 'ji': 'yid', 'aa': 'aar', 'ab': 'abk', 'vo': 'vol',
                    'ng': 'ndo', 'nr': 'nbl', 'tw': 'twi', 'ty': 'tah', 'kv': 'kom', 'li': 'lim'}
        # Compare each tag with its expected code.
        for tag, code in expected.items():
            # A wrong code would be written into the file and shown to the person.
            self.assertEqual(chapters.iso_639_2(tag), code)
        # Now the full list of old gaps.
        for tag in OLD_GAPS:
            # None may map to 'und'.
            self.assertNotEqual(chapters.iso_639_2(tag), 'und', tag)
            # Round trip: tag to code to tag must return the tag in the model's canonical case.
            self.assertEqual(chapters.tag_from_iso(chapters.iso_639_2(tag)), chapters.case_tag(tag))   # ji and bh are deprecated: the registry's preferred tags are yi and bih

    # Scenario: languages that only exist as three letters (Hawaiian, Filipino, Swiss German). A failure means they
    # were rejected, rewritten, or mangled in the packed MP4 form.
    def test_three_letter_only_languages_are_kept(self):
        # Three real three-letter-only language tags.
        for tag in ('haw', 'fil', 'gsw'):
            # They must be accepted as valid.
            self.assertTrue(chapters.valid_language(tag))
            # Their ISO 639-2 code is themselves.
            self.assertEqual(chapters.iso_639_2(tag), tag)
            # And converting back gives the same tag.
            self.assertEqual(chapters.tag_from_iso(tag), tag)
            # MP4 packs three letters into 15 bits (5 bits each, offset from 0x60).
            packed = chapter_mp4.packed_language(tag)
            # Unpack the three 5-bit fields (shifts 10, 5, 0) back to letters by adding 0x60 ('`').
            letters = ''.join(chr(((packed >> shift) & 31) + 0x60) for shift in (10, 5, 0))
            # The unpacked letters must equal the original tag.
            self.assertEqual(letters, tag)

    # Scenario: Cantonese (yue) and Serbo-Croatian (sh, hbs) have no ISO 639-2 code. A failure means the fallback
    # rule (macrolanguage code, else 'und') changed.
    def test_yue_and_sh_have_no_code_of_their_own(self):
        # Not ISO 639-2 (#256): the code is the macrolanguage's (yue gives chi, or zho in MP4), else 'und'.
        self.assertTrue(chapters.valid_language('yue'))
        # Bibliographic form of the Chinese macrolanguage.
        self.assertEqual(chapters.iso_639_2('yue'), 'chi')
        # Terminologic form, the one MP4 uses.
        self.assertEqual(chapters.iso_639_2('yue', terminologic=True), 'zho')
        # Serbo-Croatian has no code and no macrolanguage here, so it is undetermined.
        self.assertEqual(chapters.iso_639_2('sh'), 'und')
        # The three-letter spelling behaves the same.
        self.assertEqual(chapters.iso_639_2('hbs'), 'und')

    # Scenario: build a Matroska XML text and an MP4 plan for every two or three letter tag. A failure means some
    # language still raises an exception on the save path.
    def test_matroska_xml_and_mp4_plans_work_for_every_language(self):
        # Every known tag, sorted for reproducibility.
        for tag in sorted(chapters._language_table()[0]):
            # Only two and three letter tags can be packed; skip anything longer (regional forms).
            if len(tag) not in (2, 3):
                continue
            # A one-chapter document in this language.
            doc = document(tag)
            # Must not raise.
            chapters.matroska_xml_text(doc)
            # The MP4 plan of names must come back as a list, not raise.
            self.assertIsInstance(chapters.plain_languages(doc['editions'][0]['chapters'], 'mp4'), list)
            # Packing the language for MP4 is where the old crash happened.
            chapter_mp4.packed_language(tag)


# Protects the command line contract: bad input must end as one plain "Chapters: ..." line on stderr with exit
# status 1, never a Python traceback and never a line a hostile name could use to forge a reply.
class NoRawTraceback(unittest.TestCase):
    # Helper (not a test): run the worker in the given mode with a job dict and return the error text it printed.
    # Side effects: replaces sys.argv and stderr for the call; job_control.enable is mocked so no signals are set.
    def run_command(self, mode, job):
        # In-memory buffer to catch what the worker writes to stderr.
        errors = io.StringIO()
        # Fake the command line; allow_nan lets json write Infinity, which is the point of some tests.
        with patch.object(sys, 'argv', ['remux_helper.py', mode, json.dumps(job, allow_nan=True)]), \
                contextlib.redirect_stderr(errors), patch.object(worker.job_control, 'enable'):
            # dispatch() ends with sys.exit, which unittest sees as SystemExit.
            with self.assertRaises(SystemExit) as raised:
                worker.dispatch()
        # Failure exit status must be 1.
        self.assertEqual(raised.exception.code, 1)
        # Take the captured text.
        text = errors.getvalue()
        # It must be the plain chapter message form.
        self.assertTrue(text.startswith('Chapters: '), text)
        # And must not be a Python traceback.
        self.assertNotIn('Traceback', text)
        # Exactly one line, so nothing can be smuggled onto a second line.
        self.assertEqual(len(text.strip().splitlines()), 1)
        # Hand the text back for extra checks by the caller.
        return text

    # Scenario: a shift by infinity seconds. A failure means a raw OverflowError or ValueError escapes.
    def test_an_infinite_offset_is_a_plain_error(self):
        # run_command does all the assertions.
        self.run_command('--modify-chapters', {'document': document('en'), 'action': 'shift', 'edition': 0,
                                               'path': [], 'offsetMs': float('inf')})

    # Scenario: a chapter whose start time is infinite. A failure means resolve_times lets it through instead of
    # raising ValueError (which the worker turns into the plain error).
    def test_an_infinite_time_is_a_plain_error(self):
        # Start from a valid document.
        doc = document('en')
        # Poison the first chapter's start time.
        doc['editions'][0]['chapters'][0]['start'] = {'ms': float('inf')}
        # The time resolver must reject it with ValueError.
        with self.assertRaises(ValueError):
            chapters.resolve_times(doc, None)

    # Scenario: a language value containing a newline and a fake reply line. A failure means an attacker-chosen
    # name could print a forged MEEDYA_CHAPTERS= line that the app would trust as a real result.
    def test_a_line_break_in_the_message_cannot_forge_a_reply(self):
        # The bad text goes into the document's language...
        doc = document('xx-not-a-language\nMEEDYA_CHAPTERS={"forged": true}')
        # ...and into the requested new language, so it ends up in the error message.
        text = self.run_command('--modify-chapters', {'document': doc, 'action': 'language', 'edition': 0, 'path': [],
                                                      'language': 'zz\nMEEDYA_CHAPTERS={"forged": true}'})
        # The forged marker must not start a line of its own.
        self.assertNotIn('\nMEEDYA_CHAPTERS=', text)


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
