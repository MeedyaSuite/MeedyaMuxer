# Language tags: the grammar, the IANA registry, MKVToolNix's canonical form and the three-letter codes (LT1, D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The grammar and the registry run everywhere. The comparison with MKVToolNix runs live against `mkvpropedit` when it
is installed and FFmpeg can make a one-second sound file (generated, never owner media)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapters
import language_tags as tags

MKVPROPEDIT = shutil.which('mkvpropedit') or ('/opt/homebrew/bin/mkvpropedit'
                                                if Path('/opt/homebrew/bin/mkvpropedit').exists() else None)
MKVMERGE = shutil.which('mkvmerge') or ('/opt/homebrew/bin/mkvmerge' if Path('/opt/homebrew/bin/mkvmerge').exists() else None)
FFMPEG = shutil.which('ffmpeg') or ('/opt/homebrew/bin/ffmpeg' if Path('/opt/homebrew/bin/ffmpeg').exists() else None)

# What MKVToolNix 103.0 returned for each tag (measured 3 December 2026, plan section 1.5): canonical tag, legacy code.
MEASURED = {
    'en-ZA': ('en-ZA', 'eng'), 'zh-Hant-TW': ('zh-Hant-TW', 'chi'), 'sr-Latn-RS': ('sr-Latn-RS', 'srp'),
    'es-419': ('es-419', 'spa'), 'yue': ('yue', 'chi'), 'sh': ('sh', 'und'), 'hbs': ('sh', 'und'),
    'x-private': ('x-private', 'und'), 'zh-yue': ('yue', 'chi'), 'zh-cmn-Hans': ('cmn-Hans', 'chi'),
    'i-klingon': ('tlh', 'tlh'), 'en-za': ('en-ZA', 'eng'), 'EN-za': ('en-ZA', 'eng'),
}


class Grammar(unittest.TestCase):
    def test_plain_and_composed_tags_are_valid_and_get_the_case_convention(self):
        wanted = {'en': 'en', 'EN-za': 'en-ZA', 'zh-hant-tw': 'zh-Hant-TW', 'sr-latn-rs': 'sr-Latn-RS',
                  'es-419': 'es-419', 'de-ch-1996': 'de-CH-1996', 'en-Latn-ZA': 'en-Latn-ZA', 'und': 'und',
                  'en-u-ca-gregory': 'en-u-ca-gregory', 'ja-jpan-jp-x-foo': 'ja-Jpan-JP-x-foo'}
        for tag, expected in wanted.items():
            with self.subTest(tag=tag):
                self.assertIsNone(tags.problem(tag))
                self.assertEqual(tags.canonical(tag), expected)

    def test_private_use_grandfathered_and_preferred_values(self):
        self.assertEqual(tags.canonical('X-Private'), 'x-private')
        self.assertEqual(tags.canonical('i-klingon'), 'tlh')
        self.assertEqual(tags.canonical('iw'), 'he')
        self.assertEqual(tags.canonical('zh-yue'), 'yue')
        self.assertEqual(tags.canonical('zh-cmn-Hans'), 'cmn-Hans')
        self.assertEqual(tags.canonical('fr-FX'), 'fr-FR')
        self.assertEqual(tags.canonical('hbs'), 'sh')   # hbs is not in the registry; sh is
        self.assertEqual(tags.canonical('en-GB-oed'), 'en-GB-oxendict')

    def test_refusals_give_a_plain_reason(self):
        cases = {'english': 'too long', 'e': 'not a language', 'en-ZZZZZ': 'not a registered variant',
                 'en-WW': 'not a registered region', 'en-Abcd': 'not a registered script', '': 'not empty',
                 'en--ZA': 'plain letters', 'en_ZA': 'plain letters', 'x': 'at least one part', 'qqqqq': 'too long',
                 'zz': 'not a language in the IANA registry', 'en-a-bbb': 'not a registered extension',
                 'en-u': 'at least one part', 'en-1996-1996': 'twice', 'i-nonsense': 'not a registered tag',
                 'été': 'plain letters', 'en-ZA-ZA': 'does not fit', 'abcd': 'reserved'}
        for tag, reason in cases.items():
            with self.subTest(tag=tag):
                message = tags.problem(tag)
                self.assertIsNotNone(message, tag)
                self.assertIn(reason, message)
                with self.assertRaises(ValueError):
                    tags.canonical(tag)
        for bad in (None, 5, b'en', ['en'], 'en' * 80):
            self.assertIsNotNone(tags.problem(bad))

    def test_the_old_listed_exactly_rule_is_gone_and_every_listed_tag_checks(self):
        for tag in ('en-Latn-ZA', 'sr-Latn-RS', 'de-CH-1996', 'es-ES-valencia', 'yue', 'sh'):
            self.assertTrue(chapters.valid_language(tag), tag)
        self.assertFalse(chapters.valid_language('xx-nonsense'))
        listed = chapters._language_table()[0]
        invalid = [tag for tag in listed if not tags.check(tag)
                   and not (len(tag.split('-')[0]) == 3 and tags._lookup('language', tag.split('-')[0]) is None)]
        self.assertEqual(invalid, ['en-us-posix'], 'only the one made-up POSIX locale of the display list is refused')

    def test_variants_are_not_held_to_their_registry_prefix_but_extlangs_are(self):
        self.assertTrue(tags.check('es-ES-valencia'))   # MKVToolNix accepts it (measured)
        self.assertTrue(tags.check('lt-1996'))
        self.assertIsNotNone(tags.problem('en-yue'))     # yue is an extlang of zh only


class Codes(unittest.TestCase):
    def test_legacy_code_rule_own_then_parent_then_und(self):
        expect = {'en-ZA': ('eng', 'eng'), 'zh-Hant-TW': ('chi', 'zho'), 'yue': ('chi', 'zho'),
                  'cmn-Hans': ('chi', 'zho'), 'sh': ('und', 'und'), 'hbs': ('und', 'und'), 'x-private': ('und', 'und'),
                  'fr': ('fre', 'fra'), 'de-CH': ('ger', 'deu'), 'fil': ('fil', 'fil'), 'sgn-ase': ('sgn', 'sgn'),
                  'aat': ('alb', 'sqi'), 'und': ('und', 'und'), 'he': ('heb', 'heb'), 'qaa': ('qaa', 'qaa')}
        for tag, (bibliographic, terminologic) in expect.items():
            with self.subTest(tag=tag):
                self.assertEqual(tags.legacy_code(tag), bibliographic)
                self.assertEqual(tags.legacy_code(tag, 'terminologic'), terminologic)
        self.assertEqual(tags.legacy_code('not a tag'), 'und')

    def test_codes_read_from_files_become_tags(self):
        self.assertEqual(tags.tag_from_code('eng'), 'en')
        self.assertEqual(tags.tag_from_code('fra'), 'fr')
        self.assertEqual(tags.tag_from_code('fre'), 'fr')
        self.assertEqual(tags.tag_from_code('zho'), 'zh')
        self.assertEqual(tags.tag_from_code('yue'), 'yue')
        self.assertEqual(tags.tag_from_code('gsw'), 'gsw')
        self.assertEqual(tags.tag_from_code('xxx'), 'und')
        self.assertEqual(tags.tag_from_code(None), 'und')

    def test_parts_and_lists(self):
        parts = tags.parts('en-za')
        self.assertEqual(parts['tag'], 'en-ZA')
        self.assertEqual(parts['name'], 'English (South Africa)')
        self.assertEqual(parts['region']['subtag'], 'ZA')
        script = tags.parts('zh-hant-tw')
        self.assertEqual(script['script']['subtag'], 'Hant')
        lists = tags.lists()
        self.assertEqual(lists['fileDate'], tags.registry_date())
        for key, minimum in (('languages', 7000), ('scripts', 150), ('regions', 250), ('variants', 100)):
            self.assertGreater(len(lists[key]), minimum, key)
        zh = next(item for item in lists['languages'] if item['subtag'] == 'zh')
        self.assertIn('Hant', zh['scripts'])
        self.assertIn('TW', zh['regions'])
        json.dumps(lists)   # the worker sends this to the app

    def test_the_registry_file_parses_and_its_date_is_recorded(self):
        self.assertRegex(tags.registry_date(), r'^\d{4}-\d{2}-\d{2}$')
        text = (Path(tags.__file__).with_name('language-subtag-registry.txt')).read_text(encoding='utf-8')
        self.assertTrue(text.startswith('File-Date: ' + tags.registry_date()))
        for kind in ('language', 'extlang', 'script', 'region', 'variant', 'grandfathered'):
            self.assertTrue(tags._registry()[kind], kind)
        self.assertIn('yue', tags._registry()['language'])
        self.assertNotIn('hbs', tags._registry()['language'])


class UpdateTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
        import update_language_registry
        cls.tool = update_language_registry
        cls.old = Path(tags.__file__).with_name('language-subtag-registry.txt').read_text(encoding='utf-8')

    def test_a_newer_file_with_more_subtags_is_accepted_and_the_difference_listed(self):
        new = self.old.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2099-01-01', 1) + (
            '%%\nType: language\nSubtag: qzz1\nDescription: Test\nAdded: 2099-01-01\n')
        lines = self.tool.compare(self.old, new)
        self.assertIn('2099-01-01', lines[0])
        self.assertTrue(any('qzz1' in line for line in lines))

    def test_files_that_are_not_sane_are_refused(self):
        with self.assertRaises(ValueError):
            self.tool.compare(self.old, 'not a registry')
        with self.assertRaises(ValueError):   # older than the bundled one
            self.tool.compare(self.old, self.old.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2001-01-01', 1))
        fewer = self.old.replace('%%\nType: variant\nSubtag: 1996', '%%\nType: extlang\nSubtag: zzz1996', 1)
        with self.assertRaises(ValueError):   # a variant subtag fewer
            self.tool.compare(self.old, fewer.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2099-01-01', 1))

    def test_age_in_days(self):
        import datetime
        self.assertEqual(self.tool.age_days(self.old, datetime.date.fromisoformat(tags.registry_date())), 0)


@unittest.skipUnless(MKVPROPEDIT and MKVMERGE and FFMPEG, 'MKVToolNix and FFmpeg are needed')
class AgainstMkvToolNix(unittest.TestCase):
    """Every difference from MKVToolNix is listed and explained; the rest agree."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'flac',
                        str(cls.root / 'a.mka')], check=True)

    def measure(self, tag):
        target = self.root / 'b.mka'
        shutil.copy(self.root / 'a.mka', target)
        result = subprocess.run([MKVPROPEDIT, str(target), '--edit', 'track:a1', '--set', 'language=' + tag],
                                capture_output=True, text=True)
        if result.returncode:
            return None
        info = json.loads(subprocess.run([MKVMERGE, '-J', str(target)], capture_output=True, text=True).stdout)
        properties = info['tracks'][0]['properties']
        return properties.get('language_ietf'), properties.get('language')

    def sample(self):
        import random
        rng = random.Random(7)
        picks = ['en', 'en-ZA', 'en-za', 'EN-za', 'zh-Hant-TW', 'zh-hant-tw', 'sr-Latn-RS', 'sr-latn', 'es-419', 'yue',
                 'sh', 'hbs', 'x-private', 'zh-yue', 'zh-cmn-Hans', 'i-klingon', 'iw', 'fr-FX', 'de-CH-1996',
                 'de-1996', 'en-GB-oed', 'sgn-ase', 'zh-min-nan', 'und', 'mul', 'zxx', 'mis', 'en-u-ca-gregory',
                 'ja-Jpan-JP', 'pt-BR', 'fr-CA', 'nb', 'no', 'nn', 'he', 'yi', 'tl', 'fil', 'ceb', 'haw', 'gsw', 'cmn',
                 'nan', 'wuu', 'hak', 'sl-rozaj', 'sl-rozaj-biske', 'ca-valencia', 'ar-001', 'en-150', 'en-Latn-ZA',
                 'sr-Cyrl', 'uz-Arab-AF', 'el-polyton', 'en-x-twain', 'qaa', 'qtz', 'en-QM', 'en-XA', 'art-lojban',
                 'zh-guoyu', 'zh-hakka', 'zh-xiang', 'no-bok', 'no-nyn', 'sgn-BE-FR', 'en-US-x-foo', 'tlh', 'jbo',
                 'ro-MD', 'sr-RS', 'es-ES-valencia', 'lt-1996', 'en-a-bbb', 'en-b-ccc-a-bbb', 'english', 'e',
                 'en-ZZZZZ', 'en-WW', 'zz']
        languages = tags.lists()['languages']
        picks += [item['subtag'] for item in rng.sample(languages, 80)]
        picks += [rng.choice(languages)['subtag'] + '-' + rng.choice(['US', 'GB', 'DE', '419', '150', 'CN', 'ZA'])
                  for _ in range(40)]
        return list(dict.fromkeys(picks))

    def test_canonical_form_and_legacy_code_agree_or_the_difference_is_explained(self):
        picks = self.sample()
        self.assertGreaterEqual(len(picks), 190)
        differences = []
        for tag in picks:
            seen = self.measure(tag)
            reason = tags.problem(tag)
            if seen is None:
                if reason is None:
                    differences.append(('mkv refuses', tag))
                continue
            if reason is not None:
                differences.append(('we refuse', tag, reason))
                continue
            canonical, legacy = tags.canonical(tag), tags.legacy_code(tag)
            if seen[0] != canonical:
                differences.append(('canonical', tag, canonical, seen[0]))
            elif seen[1] != legacy:
                # The one explained difference: a language with a macrolanguage but no extended-language entry.
                # MKVToolNix writes und; this app writes the macrolanguage's code, the most compatible one for the
                # MP4 language field. In Matroska the legacy code is ignored when the BCP 47 tag is present.
                macro = tags._registry()['language'].get(tag.split('-')[0].lower(), {}).get('macro')
                if seen[1] == 'und' and macro:
                    continue
                differences.append(('legacy', tag, legacy, seen[1]))
        # 'ji' and 'in' are the only tags MKVToolNix refuses that are in the registry as deprecated; this app writes
        # their preferred value (yi, id), which it accepts, so they are not listed here. 'cel-gaulish' is a
        # registered tag whose legacy code MKVToolNix leaves as und.
        self.assertEqual(differences, [], differences)

    def test_the_measured_table_of_the_plan(self):
        for tag, (canonical, legacy) in MEASURED.items():
            with self.subTest(tag=tag):
                self.assertEqual((tags.canonical(tag), tags.legacy_code(tag)), (canonical, legacy))


if __name__ == '__main__':
    unittest.main()
