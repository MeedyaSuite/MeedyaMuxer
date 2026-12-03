# Language codes in chapters: every two-letter language has a three-letter code, and no command prints a traceback.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Review finding 1 of the chapter worker: 32 languages (he, id, la, ...) crashed every MP4 check and save."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_mp4
import chapters
import remux_helper as worker

OLD_GAPS = 'he id la ji aa ab ae an av ay bh bi ch cu fj ho hz ik kg kj kr kv li mh na ng nr oj pi tw ty vo'.split()


def document(language):
    chapter = chapters.new_chapter(0, [{'name': 'One', 'language': language}], uid=5)
    return {'origin': 'mkv', 'editions': [chapters.new_edition([chapter], True, 9)]}


class LanguageCodes(unittest.TestCase):
    def test_every_two_letter_language_maps_to_a_three_letter_code(self):
        tags = chapters._language_table()[0]
        two = sorted(tag for tag in tags if len(tag) == 2)
        self.assertGreater(len(two), 100)
        for tag in two:
            code = chapters.iso_639_2(tag)
            terminologic = chapters.iso_639_2(tag, terminologic=True)
            self.assertRegex(code, '^[a-z]{3}$', tag)
            self.assertRegex(terminologic, '^[a-z]{3}$', tag)
            if tag != 'sh':   # Serbo-Croatian has no ISO 639-2 code; its tag is kept by the BCP 47 element (D-125)
                self.assertNotEqual(code, 'und', f'{tag} lost its language')

    def test_the_languages_that_crashed_have_the_right_codes(self):
        expected = {'he': 'heb', 'id': 'ind', 'la': 'lat', 'ji': 'yid', 'aa': 'aar', 'ab': 'abk', 'vo': 'vol',
                    'ng': 'ndo', 'nr': 'nbl', 'tw': 'twi', 'ty': 'tah', 'kv': 'kom', 'li': 'lim'}
        for tag, code in expected.items():
            self.assertEqual(chapters.iso_639_2(tag), code)
        for tag in OLD_GAPS:
            self.assertNotEqual(chapters.iso_639_2(tag), 'und', tag)
            self.assertEqual(chapters.tag_from_iso(chapters.iso_639_2(tag)), chapters.case_tag(tag))   # ji and bh are deprecated: the registry's preferred tags are yi and bih

    def test_three_letter_only_languages_are_kept(self):
        for tag in ('haw', 'fil', 'gsw'):
            self.assertTrue(chapters.valid_language(tag))
            self.assertEqual(chapters.iso_639_2(tag), tag)
            self.assertEqual(chapters.tag_from_iso(tag), tag)
            packed = chapter_mp4.packed_language(tag)
            letters = ''.join(chr(((packed >> shift) & 31) + 0x60) for shift in (10, 5, 0))
            self.assertEqual(letters, tag)

    def test_yue_and_sh_have_no_code_of_their_own(self):
        # Not ISO 639-2 (#256): the code is the macrolanguage's (yue gives chi, or zho in MP4), else 'und'.
        self.assertTrue(chapters.valid_language('yue'))
        self.assertEqual(chapters.iso_639_2('yue'), 'chi')
        self.assertEqual(chapters.iso_639_2('yue', terminologic=True), 'zho')
        self.assertEqual(chapters.iso_639_2('sh'), 'und')
        self.assertEqual(chapters.iso_639_2('hbs'), 'und')

    def test_matroska_xml_and_mp4_plans_work_for_every_language(self):
        for tag in sorted(chapters._language_table()[0]):
            if len(tag) not in (2, 3):
                continue
            doc = document(tag)
            chapters.matroska_xml_text(doc)
            self.assertIsInstance(chapters.plain_languages(doc['editions'][0]['chapters'], 'mp4'), list)
            chapter_mp4.packed_language(tag)


class NoRawTraceback(unittest.TestCase):
    def run_command(self, mode, job):
        errors = io.StringIO()
        with patch.object(sys, 'argv', ['remux_helper.py', mode, json.dumps(job, allow_nan=True)]), \
                contextlib.redirect_stderr(errors), patch.object(worker.job_control, 'enable'):
            with self.assertRaises(SystemExit) as raised:
                worker.dispatch()
        self.assertEqual(raised.exception.code, 1)
        text = errors.getvalue()
        self.assertTrue(text.startswith('Chapters: '), text)
        self.assertNotIn('Traceback', text)
        self.assertEqual(len(text.strip().splitlines()), 1)
        return text

    def test_an_infinite_offset_is_a_plain_error(self):
        self.run_command('--modify-chapters', {'document': document('en'), 'action': 'shift', 'edition': 0,
                                               'path': [], 'offsetMs': float('inf')})

    def test_an_infinite_time_is_a_plain_error(self):
        doc = document('en')
        doc['editions'][0]['chapters'][0]['start'] = {'ms': float('inf')}
        with self.assertRaises(ValueError):
            chapters.resolve_times(doc, None)

    def test_a_line_break_in_the_message_cannot_forge_a_reply(self):
        doc = document('xx-not-a-language\nMEEDYA_CHAPTERS={"forged": true}')
        text = self.run_command('--modify-chapters', {'document': doc, 'action': 'language', 'edition': 0, 'path': [],
                                                      'language': 'zz\nMEEDYA_CHAPTERS={"forged": true}'})
        self.assertNotIn('\nMEEDYA_CHAPTERS=', text)


if __name__ == '__main__':
    unittest.main()
