# Tests for tools/ocr_learn/import.py: merging, refusing, the proposal thresholds, conflicts, style pairs, coverage and the gate.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fast tests that need no Vision: learning files and a saved reading are written to a temp folder."""
# importlib.util loads the tool by file path, because tools/ocr_learn is not an importable package.
import importlib.util
# Writes fixtures.
import json
# Throwaway folders.
import tempfile
# The standard test framework.
import unittest
# File paths.
from pathlib import Path

# Absolute path of the tool under test.
TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'ocr_learn' / 'import.py'
# Build the module from the path and run its code (the file is called import.py, so a normal import cannot name it).
spec = importlib.util.spec_from_file_location('ocr_import', TOOL)
# Make the module object.
imp = importlib.util.module_from_spec(spec)
# Run the tool code so its functions exist.
spec.loader.exec_module(imp)


# Build one learning-file document with a single group. pairs: list of (from, to, context, count, tracks);
# kept: list of (token, context, count). Output: the dict, valid under collect.py's own privacy check.
def make_doc(pairs, kept=(), schema=1, language='en'):
    """Return a schema-1 learning document for the given rows."""
    # The file shape collect.py writes.
    return {'format': 'meedya-ocrlearn', 'schema': schema, 'app_version': '1.0', 'app_build': 1, 'macos_major': 15,
            'table_version': 1, 'date': '2026-12-09',
            'groups': [{'language': language, 'source': 'pgs', 'height_band': 1080, 'tracks': 5, 'cues_compared': 10,
                        'chars_compared': 100, 'rule_outcomes': [],
                        'pairs': [{'from': f, 'to': t, 'context': c, 'count': n, 'tracks': k} for f, t, c, n, k in pairs],
                        'kept': [{'token': tok, 'context': c, 'count': n} for tok, c, n in kept]}]}


# Write a document into a folder and return its path.
def write(folder, name, doc):
    """Write doc as JSON and return the path."""
    # Where to write.
    path = Path(folder) / name
    # Write the JSON.
    path.write_text(json.dumps(doc), encoding='utf-8')
    # Hand back the path.
    return path


class ImportTests(unittest.TestCase):
    # Run the importer on documents, in a temp folder. Output: (result, refused, used).
    def run_docs(self, *docs):
        """Write each document to a file and run the importer on them."""
        # A folder that disappears afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Run the importer on every file.
            return imp.run([write(folder, f'{i}.ocrlearn', d) for i, d in enumerate(docs)])

    # A pair that is not covered by any shipped rule: '¦' read where 'y' belongs between letters.
    PAIR = ('¦', 'y', 'between-letters')

    # Merging two files adds counts and tracks.
    def test_merge_adds_counts(self):
        # First file: 60 seen, 3 tracks.
        one = make_doc([('¦', 'y', 'between-letters', 60, 3)], [('¦', 'between-letters', 1)])
        # Second file: 40 seen, 2 tracks.
        two = make_doc([('¦', 'y', 'between-letters', 40, 2)], [('¦', 'between-letters', 0)])
        # Fixture folder.
        with tempfile.TemporaryDirectory() as folder:
            # Read both files back.
            docs = [imp.read_file(write(folder, f'{i}.ocrlearn', d))[0] for i, d in enumerate((one, two))]
        # Merge them.
        pairs, kept = imp.merge_documents(docs)
        # 60 + 40 seen, 3 + 2 tracks.
        self.assertEqual(pairs[('en', 'pgs', '¦', 'y', 'between-letters')], [100, 5])
        # 1 left alone in total.
        self.assertEqual(kept[('en', 'pgs', '¦', 'between-letters')], 1)
        # And the merged totals pass every threshold, so it is proposed.
        self.assertEqual(len(imp.analyse(pairs, kept)['proposals']), 1)

    # A schema-2 file is refused with a reason, and the good file is still used.
    def test_schema_2_refused(self):
        # A schema-2 file and a good file.
        result, refused, used = self.run_docs(make_doc([('¦', 'y', 'between-letters', 30, 6)], schema=2),
                                              make_doc([('¦', 'y', 'between-letters', 30, 6)]))
        # Only the good file is used.
        self.assertEqual(used, 1)
        # One file refused.
        self.assertEqual(len(refused), 1)
        # The reason names schema 1.
        self.assertIn('schema 1', refused[0][1])

    # Exactly 20 seen in exactly 5 tracks is proposed; 19 seen or 4 tracks is not.
    # A token whose "left alone" count is never recorded (letters, several characters) must not become a proposal.
    def test_unmeasured_token_is_not_proposed(self):
        result = self.run_docs(make_doc([('rn', 'm', 'between-letters', 40, 8)]))[0]
        self.assertEqual(result['proposals'], [])
        self.assertEqual(len(result['unmeasured']), 1)


    def test_threshold_boundaries(self):
        # Exactly 20 seen, 5 tracks: proposed.
        self.assertEqual(len(self.run_docs(make_doc([('¦', 'y', 'between-letters', 20, 5)]))[0]['proposals']), 1)
        # 19 seen: not proposed.
        self.assertEqual(self.run_docs(make_doc([('¦', 'y', 'between-letters', 19, 5)]))[0]['proposals'], [])
        # 4 tracks: not proposed.
        self.assertEqual(self.run_docs(make_doc([('¦', 'y', 'between-letters', 20, 4)]))[0]['proposals'], [])

    # Left unchanged more than 2% of occurrences blocks the proposal; exactly 2% does not.
    def test_kept_share_blocks(self):
        # 98 replaced + 2 kept = 2.0%: allowed.
        ok = self.run_docs(make_doc([('¦', 'y', 'between-letters', 98, 5)], [('¦', 'between-letters', 2)]))[0]
        # Allowed.
        self.assertEqual(len(ok['proposals']), 1)
        # 97 replaced + 3 kept = 3%: blocked.
        bad = self.run_docs(make_doc([('¦', 'y', 'between-letters', 97, 5)], [('¦', 'between-letters', 3)]))[0]
        # Not proposed.
        self.assertEqual(bad['proposals'], [])
        # Listed as blocked.
        self.assertEqual(len(bad['blocked']), 1)

    # A competing replacement above 10% turns the pair into a conflict (both are listed).
    def test_competitor_makes_conflict(self):
        # One rival above 10%.
        result = self.run_docs(make_doc([('¦', 'y', 'between-letters', 80, 6), ('¦', 'z', 'between-letters', 12, 3)]))[0]
        # Not a proposal.
        self.assertEqual(result['proposals'], [])
        # Listed as a conflict.
        self.assertEqual(len(result['conflicts']), 1)
        # It is the main pair.
        self.assertEqual(result['conflicts'][0]['to'], 'y')
        # A competitor at exactly 10% is allowed.
        fine = self.run_docs(make_doc([('¦', 'y', 'between-letters', 90, 6), ('¦', 'z', 'between-letters', 10, 3)]))[0]
        # Proposed.
        self.assertEqual(len(fine['proposals']), 1)

    # Quote and ellipsis style pairs are listed as style and never proposed, however often seen.
    def test_style_pairs_never_proposed(self):
        # Three style pairs, each seen very often.
        result = self.run_docs(make_doc([('’', "'", 'between-letters', 500, 50), ('…', '...', 'line-end', 500, 50),
                                         ('"', '“', 'line-start', 500, 50)]))[0]
        # None proposed.
        self.assertEqual(result['proposals'], [])
        # All listed as style.
        self.assertEqual(len(result['style']), 3)

    # A file holding a long string (a would-be word or line) is refused by the privacy check.
    def test_long_string_refused(self):
        # A replacement as long as a word.
        doc = make_doc([('¦', 'sunshine', 'between-letters', 30, 6)])
        # Run it.
        result, refused, used = self.run_docs(doc)
        # Nothing used.
        self.assertEqual(used, 0)
        # The reason names the privacy check.
        self.assertIn('privacy', refused[0][1])

    # A note symbol read as '&' at the line start is already covered by the shipped rule q-001 (with a song sign in the cue).
    def test_existing_rule_reported_as_covered(self):
        # Run it.
        result = self.run_docs(make_doc([('&', '♪', 'line-start', 50, 8)]))[0]
        # Not a new proposal.
        self.assertEqual(result['proposals'], [])
        # The existing rule is named.
        self.assertEqual(result['covered'][0]['rule'], 'q-001')

    # The report contains the plain-English reminder and the refused-file list.
    def test_report_text(self):
        # One good and one refused file.
        result, refused, used = self.run_docs(make_doc([('¦', 'y', 'between-letters', 30, 6)]), make_doc([], schema=2))
        # Render.
        text = imp.render_report(result, refused, used)
        # The reminder is there.
        self.assertIn('A proposal is NOT a rule', text)
        # The refused section is there.
        self.assertIn('Refused files', text)
        # The plain wording is there.
        self.assertIn("'¦' read where 'y' belongs", text)

    # The command line writes both reports and fails when no file is usable.
    def test_main_writes_reports(self):
        # Temp folder.
        with tempfile.TemporaryDirectory() as folder:
            # A good file.
            good = write(folder, 'a.ocrlearn', make_doc([('¦', 'y', 'between-letters', 30, 6)]))
            # Report paths.
            out, js = Path(folder) / 'r.md', Path(folder) / 'r.json'
            # Exit 0.
            self.assertEqual(imp.main([str(good), '--out', str(out), '--json', str(js)]), 0)
            # The JSON report has the proposal.
            self.assertEqual(len(json.loads(js.read_text())['proposals']), 1)
            self.assertTrue(out.read_text().startswith('# OCR learning import report'))
            # A file that is not ours.
            bad = write(folder, 'b.ocrlearn', {'format': 'other'})
            # Nothing usable: exit 2.
            self.assertEqual(imp.main([str(bad), '--out', str(out)]), 2)

    # The gate refuses a candidate table that makes a category worse, and passes the shipped table, using saved readings.
    def test_gate_with_saved_readings(self):
        # Temp folder.
        with tempfile.TemporaryDirectory() as folder:
            # One music picture: a real note on one line (a song sign) and '&' read for the second note, which the
            # shipped rule fixes; one clean picture.
            write(folder, 'expected.json', {'a.png': {'text': '\u266a sing along \u266a la la la', 'tags': ['music']},
                                            'b.png': {'text': 'Hello there my friend', 'tags': ['plain']}})
            # Saved Vision output.
            readings = write(folder, 'readings.json', {'a.png': {'lines': [{'text': '\u266a sing along', 'y': 0, 'h': 1},
                                                                    {'text': '& la la la', 'y': 5, 'h': 1}]},
                                                       'b.png': {'lines': [{'text': 'Hello there my friend', 'y': 0, 'h': 1}]}})
            # The shipped table as data.
            shipped = json.loads((TOOL.parents[2] / 'src' / 'engine' / 'ocr_corrections.json').read_text(encoding='utf-8'))
            # A candidate identical to it.
            same = write(folder, 'same.json', shipped)
            # A candidate with no rules.
            empty = write(folder, 'empty.json', dict(shipped, rules=[]))
            # The same table passes.
            self.assertTrue(imp.gate(same, folder, readings)[0])
            # The empty table is worse.
            ok, messages = imp.gate(empty, folder, readings)
            # Refused.
            self.assertFalse(ok)
            # The music category is named.
            self.assertTrue(any("'music'" in m for m in messages))


# Run the tests directly.
if __name__ == '__main__':
    # Go.
    unittest.main()
