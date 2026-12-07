# Language tags: the grammar, the IANA registry, MKVToolNix's canonical form and the three-letter codes (LT1, D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The grammar and the registry run everywhere. The comparison with MKVToolNix runs live against `mkvpropedit` when it
is installed and FFmpeg can make a one-second sound file (generated, never owner media)."""
# json: serialises lists (proves they can be sent to the app) and reads mkvmerge's -J output.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re: imported for text matching (not used directly below).
import re
# shutil: finds programs on PATH and copies files.
import shutil
# subprocess: runs ffmpeg, mkvpropedit and mkvmerge.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folder for the generated sound file.
import tempfile
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put tests/ on the path too.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The chapters module, which checks language values on chapter names.
import chapters
# The language-tag module under test (BCP 47 grammar, IANA registry, legacy codes).
import language_tags as tags

# Path of mkvpropedit (sets track properties in MKV): from PATH, else the Homebrew location, else None.
MKVPROPEDIT = shutil.which('mkvpropedit') or ('/opt/homebrew/bin/mkvpropedit'
                                                if Path('/opt/homebrew/bin/mkvpropedit').exists() else None)
# Path of mkvmerge (reads track properties as JSON): same lookup order.
MKVMERGE = shutil.which('mkvmerge') or ('/opt/homebrew/bin/mkvmerge' if Path('/opt/homebrew/bin/mkvmerge').exists() else None)
# Path of ffmpeg (makes the small sound file): same lookup order.
FFMPEG = shutil.which('ffmpeg') or ('/opt/homebrew/bin/ffmpeg' if Path('/opt/homebrew/bin/ffmpeg').exists() else None)

# What MKVToolNix 103.0 returned for each tag (measured 3 December 2026, plan section 1.5): canonical tag, legacy code.
MEASURED = {
    'en-ZA': ('en-ZA', 'eng'), 'zh-Hant-TW': ('zh-Hant-TW', 'chi'), 'sr-Latn-RS': ('sr-Latn-RS', 'srp'),
    'es-419': ('es-419', 'spa'), 'yue': ('yue', 'chi'), 'sh': ('sh', 'und'), 'hbs': ('sh', 'und'),
    'x-private': ('x-private', 'und'), 'zh-yue': ('yue', 'chi'), 'zh-cmn-Hans': ('cmn-Hans', 'chi'),
    'i-klingon': ('tlh', 'tlh'), 'en-za': ('en-ZA', 'eng'), 'EN-za': ('en-ZA', 'eng'),
}


# Protects the BCP 47 grammar rules: which tags are valid, how they are capitalised, and the plain-English reason a
# bad tag is refused. A failure means the Language box accepts a bad tag or writes it in a form players reject.
class Grammar(unittest.TestCase):
    # Scenario: feed valid tags in odd capitalisation. A failure means a valid tag is refused or the capital-letter
    # convention (language lower, script Title, region UPPER) is not applied.
    def test_plain_and_composed_tags_are_valid_and_get_the_case_convention(self):
        # Maps input text to the canonical form it must become.
        wanted = {'en': 'en', 'EN-za': 'en-ZA', 'zh-hant-tw': 'zh-Hant-TW', 'sr-latn-rs': 'sr-Latn-RS',
                  'es-419': 'es-419', 'de-ch-1996': 'de-CH-1996', 'en-Latn-ZA': 'en-Latn-ZA', 'und': 'und',
                  'en-u-ca-gregory': 'en-u-ca-gregory', 'ja-jpan-jp-x-foo': 'ja-Jpan-JP-x-foo'}
        # Check each pair.
        for tag, expected in wanted.items():
            # One sub-result per tag.
            with self.subTest(tag=tag):
                # problem() returns None when the tag is acceptable.
                self.assertIsNone(tags.problem(tag))
                # canonical() returns the standard capitalisation.
                self.assertEqual(tags.canonical(tag), expected)

    # Scenario: feed private-use, old "grandfathered" tags and deprecated codes. A failure means an old spelling is
    # no longer replaced by its modern preferred value.
    def test_private_use_grandfathered_and_preferred_values(self):
        # Private-use tags (starting x-) are lower-cased and kept.
        self.assertEqual(tags.canonical('X-Private'), 'x-private')
        # A grandfathered tag maps to its registered replacement.
        self.assertEqual(tags.canonical('i-klingon'), 'tlh')
        # Deprecated 'iw' is replaced by 'he' (Hebrew).
        self.assertEqual(tags.canonical('iw'), 'he')
        # An extlang form collapses to the plain subtag.
        self.assertEqual(tags.canonical('zh-yue'), 'yue')
        # The same collapse keeps the script that follows.
        self.assertEqual(tags.canonical('zh-cmn-Hans'), 'cmn-Hans')
        # A deprecated region (FX) is replaced by its successor (FR).
        self.assertEqual(tags.canonical('fr-FX'), 'fr-FR')
        self.assertEqual(tags.canonical('hbs'), 'sh')   # hbs is not in the registry; sh is
        # A deprecated variant is replaced by its preferred variant.
        self.assertEqual(tags.canonical('en-GB-oed'), 'en-GB-oxendict')

    # Scenario: feed many bad tags with the phrase each message must contain. A failure means a bad tag is accepted,
    # or its reason is vague, or canonical() fails to raise.
    def test_refusals_give_a_plain_reason(self):
        # Maps a bad tag to the wording its refusal message must include.
        cases = {'english': 'too long', 'e': 'not a language', 'en-ZZZZZ': 'not a registered variant',
                 'en-WW': 'not a registered region', 'en-Abcd': 'not a registered script', '': 'not empty',
                 'en--ZA': 'plain letters', 'en_ZA': 'plain letters', 'x': 'at least one part', 'qqqqq': 'too long',
                 'zz': 'not a language in the IANA registry', 'en-a-bbb': 'not a registered extension',
                 'en-u': 'at least one part', 'en-1996-1996': 'twice', 'i-nonsense': 'not a registered tag',
                 'été': 'plain letters', 'en-ZA-ZA': 'does not fit', 'abcd': 'reserved'}
        # Check each case.
        for tag, reason in cases.items():
            # One sub-result per tag.
            with self.subTest(tag=tag):
                # Ask for the problem text.
                message = tags.problem(tag)
                # There must be a problem.
                self.assertIsNotNone(message, tag)
                # It must say the expected thing.
                self.assertIn(reason, message)
                # canonical() must refuse with ValueError.
                with self.assertRaises(ValueError):
                    tags.canonical(tag)
        # Values that are not even text (or are absurdly long) must be refused rather than crash.
        for bad in (None, 5, b'en', ['en'], 'en' * 80):
            # A problem message must be returned for each.
            self.assertIsNotNone(tags.problem(bad))

    # Scenario: check tags that the old "must be listed exactly" rule refused, then run every tag of the chapter
    # display list through the new check. A failure means the old rule is back, or the list holds an invalid tag.
    def test_the_old_listed_exactly_rule_is_gone_and_every_listed_tag_checks(self):
        # Valid composed tags that were not on the old fixed list.
        for tag in ('en-Latn-ZA', 'sr-Latn-RS', 'de-CH-1996', 'es-ES-valencia', 'yue', 'sh'):
            # The chapters module must accept each.
            self.assertTrue(chapters.valid_language(tag), tag)
        # Nonsense is still refused.
        self.assertFalse(chapters.valid_language('xx-nonsense'))
        # The display list of tags the chapter editor offers.
        listed = chapters._language_table()[0]
        # Keep tags that fail the check, except three-letter codes that the registry simply does not know.
        invalid = [tag for tag in listed if not tags.check(tag)
                   and not (len(tag.split('-')[0]) == 3 and tags._lookup('language', tag.split('-')[0]) is None)]
        # Exactly one made-up tag is expected to be refused.
        self.assertEqual(invalid, ['en-us-posix'], 'only the one made-up POSIX locale of the display list is refused')

    # Scenario: check variants and extended-language subtags. A failure means variants are wrongly held to their
    # registry "prefix" rule (MKVToolNix does not) or extlangs are wrongly allowed under the wrong language.
    def test_variants_are_not_held_to_their_registry_prefix_but_extlangs_are(self):
        self.assertTrue(tags.check('es-ES-valencia'))   # MKVToolNix accepts it (measured)
        # Another variant used outside its registered prefix is accepted.
        self.assertTrue(tags.check('lt-1996'))
        self.assertIsNotNone(tags.problem('en-yue'))     # yue is an extlang of zh only


# Protects the conversion between BCP 47 tags and the three-letter codes older formats store. A failure means
# MP4 and MKV language fields get the wrong code.
class Codes(unittest.TestCase):
    # Scenario: ask for the legacy code of many tags. A failure means the rule "own code, then the parent language's
    # code, then und" is broken, or the bibliographic and terminologic variants are mixed up.
    def test_legacy_code_rule_own_then_parent_then_und(self):
        # Maps tag to (bibliographic code, terminologic code).
        expect = {'en-ZA': ('eng', 'eng'), 'zh-Hant-TW': ('chi', 'zho'), 'yue': ('chi', 'zho'),
                  'cmn-Hans': ('chi', 'zho'), 'sh': ('und', 'und'), 'hbs': ('und', 'und'), 'x-private': ('und', 'und'),
                  'fr': ('fre', 'fra'), 'de-CH': ('ger', 'deu'), 'fil': ('fil', 'fil'), 'sgn-ase': ('sgn', 'sgn'),
                  'aat': ('alb', 'sqi'), 'und': ('und', 'und'), 'he': ('heb', 'heb'), 'qaa': ('qaa', 'qaa')}
        # Check each tag with both code styles.
        for tag, (bibliographic, terminologic) in expect.items():
            # One sub-result per tag.
            with self.subTest(tag=tag):
                # Default style is the bibliographic one.
                self.assertEqual(tags.legacy_code(tag), bibliographic)
                # The second argument selects the terminologic style.
                self.assertEqual(tags.legacy_code(tag, 'terminologic'), terminologic)
        # Text that is not a tag gives und rather than an error.
        self.assertEqual(tags.legacy_code('not a tag'), 'und')

    # Scenario: convert three-letter codes found in files into tags. A failure means files carrying such codes show
    # the wrong language.
    def test_codes_read_from_files_become_tags(self):
        # ISO 639-2 'eng' becomes 'en'.
        self.assertEqual(tags.tag_from_code('eng'), 'en')
        # Terminologic French.
        self.assertEqual(tags.tag_from_code('fra'), 'fr')
        # Bibliographic French gives the same tag.
        self.assertEqual(tags.tag_from_code('fre'), 'fr')
        # Terminologic Chinese.
        self.assertEqual(tags.tag_from_code('zho'), 'zh')
        # A language with no two-letter form keeps its three-letter code.
        self.assertEqual(tags.tag_from_code('yue'), 'yue')
        # Swiss German likewise.
        self.assertEqual(tags.tag_from_code('gsw'), 'gsw')
        # An unknown code falls back to und (undetermined).
        self.assertEqual(tags.tag_from_code('xxx'), 'und')
        # Missing input also falls back to und.
        self.assertEqual(tags.tag_from_code(None), 'und')

    # Scenario: split a tag into described parts and build the full lists. A failure means names are wrong, the lists
    # are suspiciously small (registry not loaded), or the reply cannot be sent as JSON.
    def test_parts_and_lists(self):
        # Break the tag into language, script, region and so on.
        parts = tags.parts('en-za')
        # The canonical tag.
        self.assertEqual(parts['tag'], 'en-ZA')
        # A readable name built from the parts.
        self.assertEqual(parts['name'], 'English (South Africa)')
        # The region part carries its subtag.
        self.assertEqual(parts['region']['subtag'], 'ZA')
        # A second tag, this time with a script.
        script = tags.parts('zh-hant-tw')
        # The script part is Hant (Traditional Han).
        self.assertEqual(script['script']['subtag'], 'Hant')
        # The complete lists as sent to the app.
        lists = tags.lists()
        # The list reports which registry file it came from.
        self.assertEqual(lists['fileDate'], tags.registry_date())
        # Lower bounds that prove the full registry was loaded, not a stub.
        for key, minimum in (('languages', 7000), ('scripts', 150), ('regions', 250), ('variants', 100)):
            # Each list must be longer than its bound; the key names the failure.
            self.assertGreater(len(lists[key]), minimum, key)
        # Find the Chinese entry.
        zh = next(item for item in lists['languages'] if item['subtag'] == 'zh')
        # Chinese must list the Traditional script.
        self.assertIn('Hant', zh['scripts'])
        # And Taiwan as a region.
        self.assertIn('TW', zh['regions'])
        json.dumps(lists)   # the worker sends this to the app

    # Scenario: read the bundled registry text file. A failure means the file is missing, malformed, out of step with
    # its recorded date, or lacks a record type.
    def test_the_registry_file_parses_and_its_date_is_recorded(self):
        # The date must look like YYYY-MM-DD.
        self.assertRegex(tags.registry_date(), r'^\d{4}-\d{2}-\d{2}$')
        # The raw registry file sits next to the module.
        text = (Path(tags.__file__).with_name('language-subtag-registry.txt')).read_text(encoding='utf-8')
        # Its first line must carry the same date.
        self.assertTrue(text.startswith('File-Date: ' + tags.registry_date()))
        # All six record types must be non-empty.
        for kind in ('language', 'extlang', 'script', 'region', 'variant', 'grandfathered'):
            # The kind is the failure message.
            self.assertTrue(tags._registry()[kind], kind)
        # yue is a registered language.
        self.assertIn('yue', tags._registry()['language'])
        # hbs is not a registered language.
        self.assertNotIn('hbs', tags._registry()['language'])


# Protects the maintainer tool that checks a downloaded registry before it replaces the bundled one. A failure means
# a damaged or older registry could be installed, or a new subtag would not be reported.
class UpdateTool(unittest.TestCase):
    # Load the tool and the current registry text once for all tests in the class.
    @classmethod
    def setUpClass(cls):
        # The tool lives in tools/, which is not on the path by default.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
        # Imported here because the path was only just added.
        import update_language_registry
        # Keep the module for the tests.
        cls.tool = update_language_registry
        # Keep the bundled registry text as the "old" file.
        cls.old = Path(tags.__file__).with_name('language-subtag-registry.txt').read_text(encoding='utf-8')

    # Scenario: build a newer file with one extra subtag and compare. A failure means a valid update is refused or
    # the added subtag is not reported.
    def test_a_newer_file_with_more_subtags_is_accepted_and_the_difference_listed(self):
        # Change the date to 2099 and append one made-up language record.
        new = self.old.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2099-01-01', 1) + (
            '%%\nType: language\nSubtag: qzz1\nDescription: Test\nAdded: 2099-01-01\n')
        # compare() returns report lines and raises ValueError on a bad file.
        lines = self.tool.compare(self.old, new)
        # The first line mentions the new date.
        self.assertIn('2099-01-01', lines[0])
        # Some line mentions the new subtag.
        self.assertTrue(any('qzz1' in line for line in lines))

    # Scenario: offer garbage, an older file and a file missing a subtag. A failure means one of them is accepted.
    def test_files_that_are_not_sane_are_refused(self):
        # Text that is not a registry at all.
        with self.assertRaises(ValueError):
            self.tool.compare(self.old, 'not a registry')
        with self.assertRaises(ValueError):   # older than the bundled one
            self.tool.compare(self.old, self.old.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2001-01-01', 1))
        # Turn the 1996 variant record into an extlang so one variant subtag disappears.
        fewer = self.old.replace('%%\nType: variant\nSubtag: 1996', '%%\nType: extlang\nSubtag: zzz1996', 1)
        with self.assertRaises(ValueError):   # a variant subtag fewer
            self.tool.compare(self.old, fewer.replace('File-Date: ' + tags.registry_date(), 'File-Date: 2099-01-01', 1))

    # Scenario: ask how old the registry is on its own date. A failure means the age calculation is off.
    def test_age_in_days(self):
        # Imported here because only this test needs it.
        import datetime
        # On the file's own date the age is zero days.
        self.assertEqual(self.tool.age_days(self.old, datetime.date.fromisoformat(tags.registry_date())), 0)


# Protects agreement with the real MKVToolNix: sets each tag on a generated sound file and compares what
# MKVToolNix stores with this app's answer. Skipped without MKVToolNix and FFmpeg. A failure means files written by
# this app would differ from files written by MKVToolNix.
@unittest.skipUnless(MKVPROPEDIT and MKVMERGE and FFMPEG, 'MKVToolNix and FFmpeg are needed')
class AgainstMkvToolNix(unittest.TestCase):
    """Every difference from MKVToolNix is listed and explained; the rest agree."""

    # Generate a one-second FLAC sound file once, in a scratch folder removed at the end.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.root = Path(folder.name)
        # Make a 1-second sine wave in a Matroska audio file with ffmpeg (check=True raises if it fails).
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'flac',
                        str(cls.root / 'a.mka')], check=True)

    # Set one language tag with mkvpropedit and return (stored BCP 47 tag, stored legacy code), or None when
    # MKVToolNix refuses the tag. Works on a fresh copy each time.
    def measure(self, tag):
        # The working copy.
        target = self.root / 'b.mka'
        # Start from the untouched file.
        shutil.copy(self.root / 'a.mka', target)
        # Ask mkvpropedit to set the language of audio track 1.
        result = subprocess.run([MKVPROPEDIT, str(target), '--edit', 'track:a1', '--set', 'language=' + tag],
                                capture_output=True, text=True)
        # A non-zero exit means MKVToolNix refused.
        if result.returncode:
            # Signal refusal.
            return None
        # Read the stored properties back as JSON.
        info = json.loads(subprocess.run([MKVMERGE, '-J', str(target)], capture_output=True, text=True).stdout)
        # Properties of the only track.
        properties = info['tracks'][0]['properties']
        # language_ietf is the BCP 47 tag; language is the legacy three-letter code.
        return properties.get('language_ietf'), properties.get('language')

    # Build the list of tags to compare: a hand-picked list plus a fixed-seed random sample of registry languages.
    def sample(self):
        # Imported here because only this method needs it.
        import random
        # A fixed seed makes the sample the same on every run.
        rng = random.Random(7)
        # Hand-picked tags: common ones, odd capitalisation, deprecated, grandfathered, private use and invalid.
        picks = ['en', 'en-ZA', 'en-za', 'EN-za', 'zh-Hant-TW', 'zh-hant-tw', 'sr-Latn-RS', 'sr-latn', 'es-419', 'yue',
                 'sh', 'hbs', 'x-private', 'zh-yue', 'zh-cmn-Hans', 'i-klingon', 'iw', 'fr-FX', 'de-CH-1996',
                 'de-1996', 'en-GB-oed', 'sgn-ase', 'zh-min-nan', 'und', 'mul', 'zxx', 'mis', 'en-u-ca-gregory',
                 'ja-Jpan-JP', 'pt-BR', 'fr-CA', 'nb', 'no', 'nn', 'he', 'yi', 'tl', 'fil', 'ceb', 'haw', 'gsw', 'cmn',
                 'nan', 'wuu', 'hak', 'sl-rozaj', 'sl-rozaj-biske', 'ca-valencia', 'ar-001', 'en-150', 'en-Latn-ZA',
                 'sr-Cyrl', 'uz-Arab-AF', 'el-polyton', 'en-x-twain', 'qaa', 'qtz', 'en-QM', 'en-XA', 'art-lojban',
                 'zh-guoyu', 'zh-hakka', 'zh-xiang', 'no-bok', 'no-nyn', 'sgn-BE-FR', 'en-US-x-foo', 'tlh', 'jbo',
                 'ro-MD', 'sr-RS', 'es-ES-valencia', 'lt-1996', 'en-a-bbb', 'en-b-ccc-a-bbb', 'english', 'e',
                 'en-ZZZZZ', 'en-WW', 'zz']
        # All registry languages.
        languages = tags.lists()['languages']
        # Add 80 random languages on their own.
        picks += [item['subtag'] for item in rng.sample(languages, 80)]
        # Add 40 random language-plus-region pairs (list comprehension; the underscore ignores the loop number).
        picks += [rng.choice(languages)['subtag'] + '-' + rng.choice(['US', 'GB', 'DE', '419', '150', 'CN', 'ZA'])
                  for _ in range(40)]
        # dict.fromkeys removes duplicates while keeping order.
        return list(dict.fromkeys(picks))

    # Scenario: compare this app with MKVToolNix over about 190 tags. A failure means a tag is refused by one side
    # only, or the canonical form or legacy code differs without being the one explained difference.
    def test_canonical_form_and_legacy_code_agree_or_the_difference_is_explained(self):
        # The tags to test.
        picks = self.sample()
        # Guard against the sample shrinking by accident.
        self.assertGreaterEqual(len(picks), 190)
        # Collects every unexplained difference.
        differences = []
        # Check each tag.
        for tag in picks:
            # What MKVToolNix stored, or None if it refused.
            seen = self.measure(tag)
            # Why this app would refuse the tag, or None if it accepts it.
            reason = tags.problem(tag)
            # MKVToolNix refused.
            if seen is None:
                # We accepted what MKVToolNix refused: record it.
                if reason is None:
                    differences.append(('mkv refuses', tag))
                # Both refuse: nothing more to compare.
                continue
            # We refuse something MKVToolNix accepted: record it.
            if reason is not None:
                differences.append(('we refuse', tag, reason))
                # Nothing to compare further.
                continue
            # Our answers for the two values.
            canonical, legacy = tags.canonical(tag), tags.legacy_code(tag)
            # Different canonical tag.
            if seen[0] != canonical:
                differences.append(('canonical', tag, canonical, seen[0]))
            # Different legacy code.
            elif seen[1] != legacy:
                # The one explained difference: a language with a macrolanguage but no extended-language entry.
                # MKVToolNix writes und; this app writes the macrolanguage's code, the most compatible one for the
                # MP4 language field. In Matroska the legacy code is ignored when the BCP 47 tag is present.
                macro = tags._registry()['language'].get(tag.split('-')[0].lower(), {}).get('macro')
                # That explained case is allowed.
                if seen[1] == 'und' and macro:
                    continue
                differences.append(('legacy', tag, legacy, seen[1]))
        # 'ji' and 'in' are the only tags MKVToolNix refuses that are in the registry as deprecated; this app writes
        # their preferred value (yi, id), which it accepts, so they are not listed here. 'cel-gaulish' is a
        # registered tag whose legacy code MKVToolNix leaves as und.
        self.assertEqual(differences, [], differences)

    # Scenario: replay the table of values measured on 3 December 2026. A failure means this app drifted from the
    # recorded MKVToolNix behaviour (this test needs no MKVToolNix output at run time).
    def test_the_measured_table_of_the_plan(self):
        # Each row is a tag with the expected canonical form and legacy code.
        for tag, (canonical, legacy) in MEASURED.items():
            # One sub-result per tag.
            with self.subTest(tag=tag):
                # Both values must match together.
                self.assertEqual((tags.canonical(tag), tags.legacy_code(tag)), (canonical, legacy))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
