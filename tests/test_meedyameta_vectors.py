# Every shared .meedyameta test vector gives its expected outcome and reason, plus matching, fingerprints and display escapes (#408, D-252).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Reads tests/vectors/meedyameta/index.json (written by make_vectors.py) and checks src/engine/meedyameta.py against it.

The vectors are the common ground for every MeedyaSuite reader (D-252), so this test must pass for exactly the outcomes
and reason codes the index states. No network, no tool and no write: the reader only opens files for reading."""
# json reads the index.
import json
# Path builds file names.
from pathlib import Path
# sys.path lets the test import the worker modules.
import sys
# shutil.rmtree removes the scratch folders.
import shutil
# tempfile makes the scratch folder for the byte patterns of the fingerprint vectors and the scratch manifests.
import tempfile
# unittest is the test framework used by the whole project.
import unittest

# The worker modules live in src/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The reader under test.
import meedyameta as reader

# The repository root and the vector folder.
ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / 'tests' / 'vectors' / 'meedyameta'
# The index of cases, loaded once.
INDEX = json.loads((VECTORS / 'index.json').read_text(encoding='utf-8'))


# Maps a file to the (outcome, reason) pair the shared vector index uses. Used by every case test.
def outcome_of(path):
    """(outcome, reason) a reader reaches for one file, in the vocabulary of index.json."""
    # Try to open it.
    try:
        # The context manager closes the file.
        with reader.open_manifest(path) as manifest:
            # Whole-file reasons that only make the file read-only.
            if manifest.read_only:
                # read-only with its reason.
                return 'read-only', manifest.read_only
            # Look at every item, one at a time.
            problems = manifest.item_report()
            # Nothing wrong.
            if not problems:
                # Fully valid.
                return 'valid', None
            # The distinct reasons found.
            reasons = sorted({reason for _, _, reason in problems})
            # External items are the one reason a valid file may still carry.
            if reasons == ['external-not-supported']:
                # The file is valid; the reason is the item's.
                return 'valid', 'external-not-supported'
            # An SVG is either cleaned or unavailable.
            if reasons == ['svg-not-supported']:
                # The vector accepts both words.
                return 'clean-item', 'svg-not-supported'
            # One bad item.
            return 'refuse-item', reasons[0] if len(reasons) == 1 else ','.join(reasons)
    # The whole file is refused.
    except reader.MetaRefused as refused:
        # With its reason.
        return 'refuse-file', refused.reason


# Protects agreement between this reader and the shared test vectors (D-252): every stored file
# must give the outcome and reason code the index states, so all MeedyaSuite readers behave alike.
# Failure means this reader differs from the agreed behaviour.
class StoredVectors(unittest.TestCase):
    """Every stored case of the index."""

    # Scenario: each vector file read in turn. Failure names the file whose outcome or reason differs.
    def test_every_case_gives_its_expected_outcome_and_reason(self):
        # Walk the cases.
        for case in INDEX['cases']:
            # One sub-test per file so a failure names the file.
            with self.subTest(case['file']):
                # What the reader says.
                outcome, reason = outcome_of(VECTORS / case['file'])
                # The case's expectation; a clean-item may also be shown as unavailable.
                expected = case['outcome']
                # SVG: the vector allows a reader without a cleaner to say svg-not-supported.
                if expected == 'clean-item':
                    # Either word is allowed.
                    self.assertEqual(outcome, 'clean-item')
                    # Reason is svg-cleaned or svg-not-supported.
                    self.assertIn(reason, ('svg-cleaned', 'svg-not-supported'))
                # Everything else is exact.
                else:
                    # Same outcome.
                    self.assertEqual(outcome, expected)
                    # Same reason.
                    self.assertEqual(reason, case['reason'])

    # Scenario: compare the index to the files on disk. Failure means a vector file exists that no
    # case tests (or a case names a missing file).
    def test_index_lists_every_vector_file(self):
        # The files named by the index.
        named = {case['file'] for case in INDEX['cases']}
        # The files on disk.
        found = {str(path.relative_to(VECTORS)) for folder in ('valid', 'hostile') for path in (VECTORS / folder).glob('*.meedyameta')}
        # They are the same set.
        self.assertEqual(named, found)

    # Scenario: the JSON schema is kept in two places. Failure means the bundled copy and the
    # specification copy have drifted apart.
    def test_schema_copy_next_to_the_reader_equals_the_specification_copy(self):
        # The copy the app bundle carries.
        shipped = (ROOT / 'src' / 'engine' / 'meedyameta.schema.json').read_bytes()
        # The copy in the specification folder.
        spec = (ROOT / 'docs' / 'specs' / 'meedyameta.schema.json').read_bytes()
        # Byte for byte equal.
        self.assertEqual(shipped, spec)

    # Scenario: refuse a file 400 times at two different stages. Failure means each refusal leaks a
    # file handle, which would eventually stop the app opening files.
    def test_a_reader_refused_file_leaves_no_open_file_behind(self):
        # A refused file must close its descriptor: open and refuse many times; a leak would exhaust descriptors.
        for _ in range(400):
            # Refused at the parser.
            with self.assertRaises(reader.MetaRefused):
                # Open the BOM file.
                reader.open_manifest(VECTORS / 'hostile' / 'h02-bom.meedyameta')
            # Refused at the structure check.
            with self.assertRaises(reader.MetaRefused):
                # Open the bad-version file.
                reader.open_manifest(VECTORS / 'hostile' / 'h21-bad-version.meedyameta')


# Protects how a media file is matched to an entry in a manifest (spec 6.3 and 6.5): use, stale,
# none, conflict, same-content, and the notes about differing entries. Failure means the wrong
# details (tags, pictures) could be applied to a file.
class Matching(unittest.TestCase):
    """The matching cases of the index (spec 6.3 and 6.5)."""

    # Scenario: each matching case of the index, one built on the fly with a duplicated entry for the
    # conflict case. Failure names the case whose result, entry or notes differ.
    def test_every_matching_case(self):
        # Walk the matching cases.
        for case in INDEX['matching']:
            # Cases that need a generated manifest are built here.
            with self.subTest(case['id']):
                # The manifest of the case.
                if case['manifest'].startswith('generated:'):
                    # v03 with the MKV entry repeated under a new entryId.
                    document = json.loads((VECTORS / 'valid' / 'v03-two-entries.meedyameta').read_text(encoding='utf-8'))
                    # The copy of the first entry.
                    copy = json.loads(json.dumps(document['entries'][0]))
                    # A new id.
                    copy['entryId'] = 'ffffffffffffffffffffffffffffffff'
                    # Add it.
                    document['entries'].append(copy)
                    # Write it to a scratch file.
                    scratch = tempfile.mkdtemp(prefix='mm-match-')
                    # Remove the folder when the test ends.
                    self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
                    # The path.
                    path = Path(scratch) / 'conflict.meedyameta'
                    # Write.
                    path.write_text(json.dumps(document), encoding='utf-8')
                # A stored manifest.
                else:
                    # The path.
                    path = VECTORS / case['manifest']
                # Open it.
                with reader.open_manifest(path) as manifest:
                    # Choose the entry.
                    found = manifest.match(case['media'], case['folder'])
                # The expected result word (the index says 'use', 'stale', 'none' or 'conflict').
                self.assertEqual(found.result, case['result'])
                # The expected entry.
                self.assertEqual(found.entry['entryId'] if found.entry else None, case['entryId'])
                # The expected notes, in order.
                self.assertEqual(found.notes, case['notes'])

    # Scenario: the MKV and MP4 entries of a vector differ. Failure means the note does not name the
    # other file and what differs (tag, chapters, cover).
    def test_entries_differ_names_what_differs(self):
        # The MKV entry of v03 against the MP4 entry.
        with reader.open_manifest(VECTORS / 'valid' / 'v03-two-entries.meedyameta') as manifest:
            # Match the MKV.
            found = manifest.match(INDEX['matching'][0]['media'], ['Concert.mkv', 'Concert.mp4'])
        # The note names the other file and what differs: the tag, the chapters (the MKV has a second chapter) and the covers.
        self.assertEqual(found.detail['entries-differ'], [('Concert.mp4', ['TITLE', 'chapters', 'cover'])])

    # Scenario: the other file is not in the folder. Failure means the user is told about differences
    # with a file that is not there.
    def test_an_entry_for_a_missing_file_is_not_compared(self):
        # The MP4 is not in the folder, so there is no note.
        with reader.open_manifest(VECTORS / 'valid' / 'v03-two-entries.meedyameta') as manifest:
            # Match the MKV with only itself in the folder.
            found = manifest.match(INDEX['matching'][0]['media'], ['Concert.mkv'])
        # Used, no notes.
        self.assertEqual((found.result, found.notes), ('use', []))

    # Scenario: a different file with the same content digest. Failure means it is applied silently,
    # or offered when the digest algorithm differs.
    def test_same_content_in_another_wrapper_is_offered_not_applied(self):
        # An entry with a content digest, and a file with the same digest but other bytes.
        with reader.open_manifest(VECTORS / 'valid' / 'v03-two-entries.meedyameta') as manifest:
            # Give the MKV entry a digest.
            manifest.doc['entries'][0]['media']['contentDigest'] = {'algorithm': 'ffmpeg8-framemd5-sha256', 'value': 'ab' * 32}
            # A different file with the same content digest.
            media = dict(INDEX['matching'][3]['media'], contentDigest={'algorithm': 'ffmpeg8-framemd5-sha256', 'value': 'ab' * 32})
            # Match.
            found = manifest.match(media, [])
            # A different algorithm name is never compared.
            other = dict(media, contentDigest={'algorithm': 'other', 'value': 'ab' * 32})
            # Match again.
            second = manifest.match(other, [])
        # Offered.
        self.assertEqual((found.result, found.entry['entryId']), ('same-content', '0f1e2d3c4b5a69788796a5b4c3d2e1f0'))
        # Not offered for another algorithm.
        self.assertEqual(second.result, 'none')

    # Scenario: 'e with accent' as one character and as two. Failure means file names that look the
    # same fail to match (macOS and other systems write accents differently).
    def test_names_are_compared_after_normalisation(self):
        # "é" written as one character and as e plus a combining accent.
        one, two = 'Café.mkv', 'Café.mkv'
        # They are different strings but the same name once normalised.
        self.assertNotEqual(one, two)
        # The module's own rule.
        self.assertEqual(reader._nfc(one), reader._nfc(two))


# Protects the file fingerprint and manifest-name rules (spec 14.2, 4.1). Failure means entries
# cannot be matched to files, or sidecars get the wrong name.
class Fingerprints(unittest.TestCase):
    """The `fingerprints` list of the index: values for byte patterns (spec 14.2)."""

    # Scenario: files of listed sizes with a known byte pattern. Failure means the fingerprint differs
    # from the value shared with other readers.
    def test_every_listed_value(self):
        # A scratch folder for the pattern files.
        with tempfile.TemporaryDirectory(prefix='mm-fp-') as scratch:
            # Walk the listed sizes.
            for case in INDEX['fingerprints']:
                # One sub-test each.
                with self.subTest(size=case['size']):
                    # Byte i is i mod 251.
                    block = bytes(i % 251 for i in range(251))
                    # The pattern of the right length.
                    data = (block * (case['size'] // 251 + 1))[:case['size']]
                    # Write it.
                    path = Path(scratch) / 'pattern.bin'
                    # Save.
                    path.write_bytes(data)
                    # The reader's fingerprint equals the vector.
                    self.assertEqual(reader.fingerprint_file(path), case['value'])

    # Scenario: media names with and without extensions. Failure means the sidecar is named differently
    # from the spec, so other tools cannot find it.
    def test_manifest_names_follow_the_media_file_name(self):
        # Spec 4.1.
        for media, expected in (('Concert.mkv', 'Concert.meedyameta'), ('Concert.mp4', 'Concert.meedyameta'),
                                ('Concert.flac', 'Concert.meedyameta'), ('Concert.2024.mkv', 'Concert.2024.meedyameta'),
                                ('Concert', 'Concert.meedyameta'), ('.hidden', '.hidden.meedyameta')):
            # One sub-test each.
            with self.subTest(media):
                # The rule.
                self.assertEqual(reader.manifest_name(media), expected)


# Protects the safe-to-show rules for text from a manifest (spec 19.6, D-216): control characters
# and direction overrides must not reach screens or logs. Failure means a crafted title could forge
# lines or reorder text.
class Display(unittest.TestCase):
    """Text from a manifest is made safe to show (spec 19.6, D-216)."""

    # Scenario: a title with newlines and a right-to-left override. Failure means a dangerous
    # character survives escaping or the escapes are invisible.
    def test_the_forging_title_of_v08_becomes_one_visible_line(self):
        # Read the title that tries to forge a worker line.
        with reader.open_manifest(VECTORS / 'valid' / 'v08-control-characters.meedyameta') as manifest:
            # The first tag's first value.
            text = manifest.entries[0]['tags'][0]['values'][0]['text']
        # The raw text really holds the dangerous characters.
        self.assertTrue(any(ord(c) < 32 or c == '‮' for c in text))
        # The escaped text has none of them.
        shown = reader.escape_text(text)
        # No control character, no override, no line break.
        self.assertFalse(any(ord(c) < 32 or ord(c) == 127 or c in '‮  ' for c in shown))
        # The escapes are visible.
        self.assertIn('\\n', shown)
        # The override is shown as a code.
        self.assertIn('\\u202e', shown)

    # Scenario: a typed backslash-n versus a real newline. Failure means the two look the same,
    # allowing forged escapes.
    def test_a_backslash_is_doubled_so_an_escape_cannot_be_forged(self):
        # A literal backslash-n typed by an attacker looks different from a real newline once escaped.
        self.assertEqual(reader.escape_text('a\\nb'), 'a\\\\nb')
        # A real newline.
        self.assertEqual(reader.escape_text('a\nb'), 'a\\nb')

    # Scenario: 50 characters with a limit of 10. Failure means over-long text is not cut to length.
    def test_long_text_is_shortened_with_an_ellipsis(self):
        # Limit of ten characters.
        shown = reader.escape_text('x' * 50, 10)
        # Ten characters, the last an ellipsis.
        self.assertEqual((len(shown), shown[-1]), (10, '…'))

    # Scenario: a newer major version file. Failure means more than the generator and file names is
    # shown, or entries are exposed.
    def test_display_names_of_a_newer_file_are_escaped(self):
        # v06 is a newer major version: only generator and file names may be shown.
        with reader.open_manifest(VECTORS / 'valid' / 'v06-newer-major.meedyameta') as manifest:
            # The safe view.
            self.assertEqual(manifest.display_names(), [('MeedyaSuite test vectors', 'Film.mkv')])
            # And nothing else is offered.
            self.assertEqual(manifest.entries, [])


# Run the tests when executed directly.
if __name__ == '__main__':
    unittest.main()
