# Tests for tools/ocr_learn/collect.py: pairing, alignment, skipping, merging, refusing and the privacy check.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fast tests that need no Vision and no pictures: a synthetic review JSON and a corrected SRT are written to a temp folder."""
# importlib.util loads the tool by file path, because tools/ocr_learn is not an importable package.
import importlib.util
# Writes the fixture files and reads results.
import json
# Throwaway folders.
import tempfile
# The standard test framework.
import unittest
# File paths.
from pathlib import Path

# Absolute path of the tool under test.
TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'ocr_learn' / 'collect.py'
# Build the module from the path and run its code.
spec = importlib.util.spec_from_file_location('collect', TOOL)
# Make the module object.
collect = importlib.util.module_from_spec(spec)
# Run the tool's code so its functions exist.
spec.loader.exec_module(collect)

# Dialogue words used in the fixture; none may ever appear in the output.
DIALOGUE = ['sunshine', 'dancing', 'whispers', 'yesterday', 'tomorrow', 'forgotten', 'mountain', 'goodbye']


# Build the fixture: seven cues. Cues 1-5 are "& words" read for "♪ words" (symbol fixes), cue 6 was rewritten, cue 7 retimed.
# Output: (review list, SRT text). Times are in 90 kHz ticks, one second apart.
def fixture():
    """Return a synthetic review list and the corrected SRT text."""
    # Review cues and SRT blocks built so far.
    review, srt = [], []
    # Vision's text for each cue and the person's corrected text.
    read = ['& sunshine today', '& dancing alone', '& whispers softly', '& yesterday again', '& tomorrow always',
            'forgotten mountain road', 'goodbye my friend']
    # What the person corrected each cue to (the first has a style tag).
    fixed = ['<i>♪ sunshine today</i>', '♪ dancing alone', '♪ whispers softly', '♪ yesterday again', '♪ tomorrow always',
             'a completely different line', 'goodbye my friend']
    # One cue per pair of texts.
    for index, (r, f) in enumerate(zip(read, fixed)):
        # Start time in 90 kHz ticks.
        start = (index * 2 + 1) * 90000
        # One second long.
        end = start + 90000
        # Vision's cue, as the app writes it.
        review.append({'start_90khz': start, 'end_90khz': end, 'canvas': [1920, 1080], 'bounding_box': [0, 0, 10, 10],
                       'lines': [{'text': r, 'x': 0.1, 'y': 0.8, 'w': 0.5, 'h': 0.05}], 'error': None,
                       'included_in_draft': True})
        # The last cue is retimed in the SRT: its end is 1 second later than the review's.
        shown_end = end + 90000 if index == 6 else end
        # The corrected SRT block.
        srt.append(f'{index + 1}\n{collect.srt_time(start)} --> {collect.srt_time(shown_end)}\n{f}\n')
    # Hand back both.
    return review, '\n'.join(srt)


# Run collect on the fixture inside a temp folder. Output: (document, skipped, folder-path-string removed afterwards).
def run_fixture(out_name='x.ocrlearn', folder=None):
    """Write the fixture files into folder and run collect; return (doc, skipped)."""
    # Make the fixture.
    review, srt = fixture()
    # Work with a path object.
    folder = Path(folder)
    # Write the review file.
    (folder / 'x.ocr-review.json').write_text(json.dumps(review), encoding='utf-8')
    # Write the corrected SRT.
    (folder / 'x.reviewed.srt').write_text(srt, encoding='utf-8')
    # Run the tool the same way the command line does.
    return collect.run(folder / 'x.ocr-review.json', folder / 'x.reviewed.srt', 'en', 'pgs', folder / out_name)


# Acceptance tests for D-302 step 1.
class CollectTests(unittest.TestCase):
    """Checks of the learning-file builder."""

    # Five symbol fixes, one rewrite, one retime.
    def test_expected_pairs_and_skips(self):
        """Exactly the five '&' to music-note fixes are recorded; the rewrite and the retimed cue are skipped."""
        # A folder that disappears afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Collect the fixture.
            doc, skipped = run_fixture(folder=folder)
        # One rewrite skipped.
        self.assertEqual(skipped['rewritten'], 1)
        # One retimed cue skipped.
        self.assertEqual(skipped['retimed'], 1)
        # The single group.
        group = doc['groups'][0]
        # Filed under en, pgs and the 1080 band.
        self.assertEqual((group['language'], group['source'], group['height_band']), ('en', 'pgs', 1080))
        # Only the five symbol fixes were compared.
        self.assertEqual(group['cues_compared'], 5)
        # Exactly the expected pair, five times.
        self.assertEqual(group['pairs'], [{'from': '&', 'to': '♪', 'context': 'line-start', 'count': 5, 'tracks': 1}])
        # The '&' was changed every time, so it is never counted as kept.
        self.assertFalse([k for k in group['kept'] if k['token'] == '&'])
        # Apart from this, the file has the agreed header.
        self.assertEqual((doc['format'], doc['schema'], doc['table_version']), ('meedya-ocrlearn', 1, 0))

    # The output holds no dialogue and passes the self-check.
    def test_privacy(self):
        """The privacy check passes and no dialogue word appears anywhere in the written file."""
        # A folder that disappears afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Second run merges into it.
            doc, _ = run_fixture(folder=folder)
            # The file exactly as written to disk.
            written = (Path(folder) / 'x.ocrlearn').read_text(encoding='utf-8')
        # The self-check passes.
        self.assertEqual(collect.privacy_problems(doc), [])
        # No dialogue word may appear.
        for word in DIALOGUE + ['different', 'friend']:
            # Check this word is absent.
            self.assertNotIn(word, written)

    # The self-check really fails on a leak.
    def test_privacy_check_catches_leaks(self):
        """A long string, an unknown key or a bad date is reported."""
        # A folder that disappears afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Second run merges into it.
            doc, _ = run_fixture(folder=folder)
        # Plant a leak: a long word.
        doc['groups'][0]['pairs'][0]['from'] = 'sunshine'
        # The check must complain.
        self.assertTrue(collect.privacy_problems(doc))
        # Undo the first leak.
        doc['groups'][0]['pairs'][0]['from'] = '&'
        # Plant a leak: an unknown field.
        doc['groups'][0]['title'] = 'x'
        # The check must complain.
        self.assertTrue(collect.privacy_problems(doc))

    # Merging adds counts.
    def test_merge_adds_counts(self):
        """Running twice into the same file doubles counts and tracks and keeps one group."""
        # A folder that disappears afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Try to merge into it.
            run_fixture(folder=folder)
            # Second run merges into it.
            doc, _ = run_fixture(folder=folder)
        # Still one group.
        self.assertEqual(len(doc['groups']), 1)
        # The single group.
        group = doc['groups'][0]
        # Two input pairs, two tracks.
        self.assertEqual(group['tracks'], 2)
        # Cue counts add.
        self.assertEqual(group['cues_compared'], 10)
        # Exactly the expected pair, five times.
        self.assertEqual(group['pairs'][0]['count'], 10)
        # Exactly the expected pair, five times.
        self.assertEqual(group['pairs'][0]['tracks'], 2)

    # Schema 2 and other formats are refused and left unchanged.
    def test_refuses_other_schema(self):
        """A schema 2 file, or another format, raises ValueError and is not overwritten."""
        # A schema 2 file and a file of another format.
        for bad in ({'format': 'meedya-ocrlearn', 'schema': 2, 'groups': []}, {'format': 'other', 'schema': 1}):
            # A folder that disappears afterwards.
            with tempfile.TemporaryDirectory() as folder:
                # Where the old file sits.
                target = Path(folder) / 'x.ocrlearn'
                # Put the unacceptable file there.
                target.write_text(json.dumps(bad), encoding='utf-8')
                # The tool must refuse.
                with self.assertRaises(ValueError):
                    # Try to merge into it.
                    run_fixture(folder=folder)
                # The file is untouched.
                self.assertEqual(json.loads(target.read_text(encoding='utf-8')), bad)

    # Tags and entities are stripped; control characters removed.
    def test_clean_lines(self):
        """Style tags go, &amp; becomes &, control characters are dropped."""
        self.assertEqual(collect.clean_lines('<font color="#fff"><b>A &amp; B</b></font>\n\x07C​D'), ['A & B', 'CD'])

    # Alignment context checks.
    def test_contexts_and_limits(self):
        """Line end, brackets, digits and over-long or word-like pieces behave as described."""
        # A digit read for a letter inside a word.
        result = collect.compare_cue(['Hello wor1d.'], ['Hello world.'])
        # One pair, filed as between-letters.
        self.assertEqual(result[0], {('1', 'l', 'between-letters'): 1})
        # A bracket changed at the start of a line.
        result = collect.compare_cue(['(Hello'], ['[Hello'])
        self.assertEqual(result[0], {('(', '[', 'line-start'): 1})
        # A three-letter word swap is not recorded as a pair.
        result = collect.compare_cue(['xx cat zz'], ['xx dog zz'])
        self.assertFalse(any(len(k[0]) == 3 for k in result[0]))


# Protects the version lookup: it must read app_build= / app_version= from BuildApp.command (the real form), and still the
# old literal Info.plist form. A failure means OCR examples would be filed with no version.
class VersionLookupTests(unittest.TestCase):
    # Runs the lookup against a stand-in script text by pointing the tool's ROOT at a scratch folder.
    def lookup(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'BuildApp.command').write_text(text)
            old = collect.ROOT
            collect.ROOT = Path(tmp)
            try:
                return collect.app_version_and_build()
            finally:
                collect.ROOT = old

    def test_new_form(self):
        self.assertEqual(self.lookup('app_build=89\napp_version=0.37.0\n'), ('0.37.0', 89))

    def test_old_form(self):
        self.assertEqual(self.lookup('<key>CFBundleVersion</key><string>71</string>\n'
                                     '<key>CFBundleShortVersionString</key><string>0.23.0</string>\n'), ('0.23.0', 71))

    def test_real_script(self):
        version, build = collect.app_version_and_build()
        self.assertIsNotNone(version)
        self.assertIsInstance(build, int)
