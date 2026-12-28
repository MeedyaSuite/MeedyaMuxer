#!/usr/bin/env python3
# Merge OCR learning files and PROPOSE correction rules for a person to review (D-302, the importer step).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: collect.py makes *.ocrlearn files (counts of short mix-ups, no dialogue). This tool reads one or many of
# them, adds the counts together, and says which mix-ups have been seen often enough, across enough tracks, and consistently
# enough to be worth a rule. It only writes a report. It never edits src/engine/ocr_corrections.json or any app code: a proposal is not
# a rule. Optionally, --gate measures a candidate table with the tools/ocr_eval scorer and refuses it if any category got worse.
"""Merge `.ocrlearn` files and propose OCR correction rules.

Path: tools/ocr_learn/import.py

Usage: import.py FILE.ocrlearn [FILE...] [--out report.md] [--json report.json]
       import.py --gate CANDIDATE_TABLE.json --eval-folder DIR [--readings saved_readings.json]
"""
# argparse reads the command line; importlib.util loads sibling tools by file path (tools/ is not a package).
import argparse
# Used to load sibling tools by file path.
import importlib.util
# Reads files and writes the JSON report.
import json
# Exit codes, error output and the module path for the correction table.
import sys
# Throwaway folder for the Vision run in --gate.
import tempfile
# File paths.
from pathlib import Path

# The repository root: this file is tools/ocr_learn/import.py, so parents[2].
ROOT = Path(__file__).resolve().parents[2]

# The thresholds from D-302. A proposal needs ALL of them.
MIN_SEEN = 20          # the pair was seen at least this many times in total
MIN_TRACKS = 5         # ... in at least this many different tracks
MAX_KEPT = 0.02        # the token was left unchanged at most this share of its occurrences (in that situation)
MAX_COMPETITOR = 0.10  # no other replacement for the same token may take more than this share
# The gate refuses a candidate whose false-note rate (on pictures with no note) is above this.
MAX_FALSE_NOTE = 0.005

# The one line that must appear in every report (the plan's wording).
NOT_A_RULE = ('A proposal is NOT a rule: it enters src/engine/ocr_corrections.json only after test pictures for it exist, '
              'tools/ocr_eval/score.py --cleanup shows no category\'s CER rising and false-note rate <= 0.5%, '
              'and an Opus review finds no serious problem.')


# Load a sibling Python file by its path and give it a name. Input: name and path. Output: the module.
def load_module(name, path):
    """Load a module from a file path."""
    # Build and run the module.
    spec = importlib.util.spec_from_file_location(name, path)
    # Build the module object.
    module = importlib.util.module_from_spec(spec)
    # Run the file so its functions exist.
    spec.loader.exec_module(module)
    # Hand the module back.
    return module


# collect.py holds the file format name, schema number and the privacy self-check; reuse them so the two never disagree.
collect = load_module('ocr_learn_collect', Path(__file__).resolve().parent / 'collect.py')
# The shipped correction table's matching code (pure Python, no Vision).
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import ocr_corrections  # noqa: E402
# The look-alike letters the collector counts as left alone (the same set as collect.py's KEPT_LETTERS).
KEPT_TOKENS = set('lI1|0Oi!')


# Is this pair only a style difference? Curly versus straight quotes, or the ellipsis character versus three full stops.
# Input: the two short strings. Output: bool. Style is a future setting, never a correction rule.
def is_style_pair(old, new):
    """True when old and new differ only in quote style or ellipsis style."""
    # Fold the curly quotes to straight ones and the ellipsis to three dots.
    def fold(text):
        # One character at a time through a small table.
        table = {'‘': "'", '’': "'", '‚': "'", '‛': "'", '“': '"', '”': '"',
                 '„': '"', '‟': '"', '…': '...'}
        # Fold every character, then join.
        return ''.join(table.get(c, c) for c in text)
    # Same after folding, but not identical before: only the style differed.
    return old != new and fold(old) == fold(new)


# Read one file, refusing it for a wrong format or schema or a failed privacy check. Input: path.
# Output: (document, None) when fine, or (None, reason in plain words) when refused.
def read_file(path):
    """Return (doc, None) for a good file or (None, reason) for a refused one."""
    # Unreadable or not JSON.
    try:
        # Read and parse the file.
        doc = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        # Unreadable or not JSON: refuse with a reason.
        return None, f'could not be read as JSON ({error.__class__.__name__})'
    # Must be our format and schema 1.
    if not isinstance(doc, dict) or doc.get('format') != collect.FORMAT or doc.get('schema') != collect.SCHEMA:
        # Wrong format or schema: refuse.
        return None, f'not a {collect.FORMAT} schema {collect.SCHEMA} file'
    # The same privacy check collect.py runs before writing; a failing file is never merged.
    try:
        # Run the same privacy check collect.py runs before writing.
        problems = collect.privacy_problems(doc)
    except (AttributeError, TypeError):
        # The check itself could not run: refuse.
        return None, 'its structure is damaged (privacy check could not run)'
    # Something could leak more than short mix-ups.
    if problems:
        # Something could leak: refuse.
        return None, f'failed the privacy check ({problems[0]})'
    # A good file.
    return doc, None


# Add up several good documents. Input: list of documents. Output: (pairs, kept) where
# pairs maps (language, source, from, to, context) to [count, tracks] and kept maps (language, source, token, context) to count.
# Height bands are merged away: a rule does not depend on the picture size.
def merge_documents(docs):
    """Sum counts and tracks per key across all documents."""
    # Totals per key; both start empty.
    pairs, kept = {}, {}
    # Every group of every file.
    for doc in docs:
        # Every group of this file.
        for group in doc.get('groups', []):
            # The two labels that stay in the key.
            lang, source = group['language'], group['source']
            # Replacement pairs: counts add; tracks add (one input file is one set of tracks).
            for pair in group.get('pairs', []):
                # The merge key (height band is dropped).
                key = (lang, source, pair['from'], pair['to'], pair['context'])
                # Start at zero counts and zero tracks.
                total = pairs.setdefault(key, [0, 0])
                # Counts add.
                total[0] += pair['count']
                # Tracks add.
                total[1] += pair['tracks']
            # Left-alone tokens add up too.
            for item in group.get('kept', []):
                # The merge key for a left-alone token.
                key = (lang, source, item['token'], item['context'])
                # Left-alone counts add.
                kept[key] = kept.get(key, 0) + item['count']
    # Both tables.
    return pairs, kept


# A short cue built from a pair and its situation, used to ask the shipped table whether it already fixes this.
# Each situation maps to the text before and after the token.
_SAMPLE_FRAME = {'line-start': ('', ' we sing along now'), 'line-end': ('we sing along now ', ''),
                 'between-letters': ('ab', 'cd'), 'next-to-space': ('ab ', ' cd'), 'next-to-bracket': ('(', ' sound)'),
                 'next-to-digit': ('1', '2'), 'other': ('x, ', '.')}


# Does the shipped table already make this exact change? Input: language, from, to, context, optional table.
# Output: the rule id that does it, or None. The pair is placed in a synthetic line (and again beside a real music note, because
# some rules need "other signs of a song in the cue"), and covered means the table turns the "from" line into the "to" line.
def covering_rule(language, old, new, context, table=None):
    """Return the id of the existing rule that already makes this change, or None."""
    # The text around the token for this situation.
    before, after = _SAMPLE_FRAME[context]
    # The line as Vision read it, and as it should end up.
    read, wanted = before + old + after, before + new + after
    # Try on its own, then in a cue that also has a real note on another line.
    for extra in ([], ['♪ la la la']):
        # The whole cue, with the sample as its last line.
        result = ocr_corrections.apply_cue(extra + [read], language, table)[-1]
        # The table did exactly what the pair says.
        if result[0] == wanted and result[1]:
            # The shipped table made exactly this change: report its rule id.
            return result[1][0]
    # No rule covers it.
    return None


# Turn the merged counts into the report data. Input: pairs, kept, optional table. Output: a dict with the lists.
def analyse(pairs, kept, table=None):
    """Sort every merged pair into proposals, conflicts, blocked, covered or style."""
    # One list per outcome.
    out = {'proposals': [], 'conflicts': [], 'blocked': [], 'covered': [], 'style': [], 'unmeasured': []}
    # Total replacements seen per (language, source, token, context): the "occurrences" the percentages are out of.
    replaced = {}
    # Add up every replacement of the same token in the same situation.
    for (lang, src, old, new, ctx), (count, _t) in pairs.items():
        # Store the running total.
        replaced[(lang, src, old, ctx)] = replaced.get((lang, src, old, ctx), 0) + count
    # Each pair, in a stable order.
    for key in sorted(pairs):
        # Unpack the key.
        lang, src, old, new, ctx = key
        # Counts and tracks for this pair.
        count, tracks = pairs[key]
        # Style-only pairs never become proposals; they go to a future setting.
        if is_style_pair(old, new):
            # File it under style.
            out['style'].append({'language': lang, 'source': src, 'from': old, 'to': new, 'context': ctx,
                                 'count': count, 'tracks': tracks})
            # Style pairs never go further.
            continue
        # Not enough evidence yet: nothing to say.
        if count < MIN_SEEN or tracks < MIN_TRACKS:
            # Not enough evidence yet.
            continue
        # The collector only counts "left alone" for single characters that are not letters or digits, and for the look-alike
        # letters it tracks. For any other token the share left alone is unknown, so no rule may be proposed from it.
        if not (len(old) == 1 and (not old.isalnum() or old in KEPT_TOKENS)):
            # List it so the reviewer can see it, with the reason.
            out['unmeasured'].append({'language': lang, 'source': src, 'from': old, 'to': new, 'context': ctx,
                                      'count': count, 'tracks': tracks})
            # Never a proposal.
            continue
        # Occurrences of the token in this situation: left alone + every replacement.
        left = kept.get((lang, src, old, ctx), 0)
        # All occurrences: left alone plus replaced.
        total = left + replaced[(lang, src, old, ctx)]
        # Share left unchanged.
        kept_share = left / total
        # The biggest rival replacement for the same token and situation.
        rivals = [(pairs[k][0] / total, k[3]) for k in pairs if k[:3] == (lang, src, old) and k[4] == ctx and k != key]
        # The strongest rival, or none.
        top_rival = max(rivals, default=(0.0, None))
        # The row shown in the report.
        row = {'language': lang, 'source': src, 'from': old, 'to': new, 'context': ctx, 'count': count,
               'tracks': tracks, 'kept_percent': round(kept_share * 100, 2),
               'competitor_percent': round(top_rival[0] * 100, 2), 'competitor': top_rival[1]}
        # A rival above 10% means the token is not reliably one thing: send it to the symbol-matcher list (step 4).
        if top_rival[0] > MAX_COMPETITOR:
            # A conflict.
            out['conflicts'].append(row)
        # Left alone too often means it is often correct as it is.
        elif kept_share > MAX_KEPT:
            # Blocked: often correct as it is.
            out['blocked'].append(row)
        else:
            # Already handled by the shipped table?
            rule = covering_rule(lang, old, new, ctx, table)
            # Already handled by an existing rule.
            if rule:
                # Remember which rule.
                row['rule'] = rule
                # Report it as covered.
                out['covered'].append(row)
            else:
                # A real proposal.
                out['proposals'].append(row)
    # All five lists.
    return out


# Print one row in plain words. Input: row dict. Output: text.
def describe(row):
    """One plain-English line for a pair."""
    # The base sentence.
    text = (f"{row['language']}/{row['source']}: '{row['from']}' read where '{row['to']}' belongs, {row['context']}: "
            f"seen {row['count']} times in {row['tracks']} tracks")
    # Shares, when they were worked out.
    if 'kept_percent' in row:
        # Add the shares.
        text += f", left unchanged {row['kept_percent']}% of the time, strongest rival {row['competitor_percent']}%"
    # Done.
    return text


# Build the plain-English Markdown report. Input: analysis dict and the refused list [(path, reason)]. Output: text.
def render_report(result, refused, used):
    """Return the report as Markdown text."""
    lines = ['# OCR learning import report', '', f'Files merged: {used}. Files refused: {len(refused)}.', '', NOT_A_RULE, '']
    # Each section: heading, explanation, rows.
    sections = [
        ('proposals', 'Proposals', 'Seen at least 20 times in at least 5 tracks, left alone at most 2%, no rival above 10%.'),
        ('conflicts', 'Conflicts (for the step 4 symbol-matcher list)',
         'Enough evidence, but another replacement for the same token takes more than 10%, so one fixed rule would be wrong.'),
        ('blocked', 'Not proposed: often correct as it is', 'The token was left unchanged more than 2% of the time.'),
        ('unmeasured', 'Not proposed: left-alone share not measured',
         'The collector does not count how often this token was correct as read, so it cannot be shown safe.'),
        ('covered', 'Already covered by an existing rule', 'The shipped table already makes this change.'),
        ('style', 'Style differences (a future setting, never a rule)', 'Curly versus straight quotes, or the ellipsis.')]
    # One section at a time.
    for name, title, why in sections:
        lines += [f'## {title}', '', why, '']
        # Nothing here.
        if not result[name]:
            # An empty section says so.
            lines += ['None.', '']
        # One bullet per row.
        for row in result[name]:
            # Mention the covering rule when there is one.
            extra = f" Already covered by {row['rule']}." if row.get('rule') else ''
            # Add the bullet.
            lines.append(f'- {describe(row)}.{extra}')
        # Blank line after the section.
        lines.append('')
    lines += ['## Refused files', '']
    # List refused files, or None.
    lines += [f'- {path}: {reason}' for path, reason in refused] or ['None.']
    # Markdown text.
    return '\n'.join(lines) + '\n'


# Run the importer on a list of paths. Output: (result dict, refused list, files merged count).
def run(paths, table=None):
    """Read, merge and analyse the given files."""
    # Good documents and refused files.
    docs, refused = [], []
    # Each file is checked on its own; one bad file never stops the rest.
    for path in paths:
        # Check this file.
        doc, reason = read_file(path)
        # Refused.
        if doc is None:
            # Keep the reason.
            refused.append((str(path), reason))
        else:
            # Good: keep it.
            docs.append(doc)
    # Add everything up.
    pairs, kept = merge_documents(docs)
    # Analyse and return.
    return analyse(pairs, kept, table), refused, len(docs)


# The --gate check. Input: candidate table path, the evaluation folder (with expected.json), optional saved readings JSON.
# Output: (ok, messages). It measures the shipped table and the candidate on the same readings and refuses if any
# category's character error rate rises, or the false-note rate is above 0.5%. Without --readings it runs Vision (a Mac needed).
def gate(candidate_path, eval_folder, readings_path=None):
    """Compare a candidate correction table with the shipped one using the tools/ocr_eval scorer."""
    # The scorer and its helpers (score.py imports the same correction module we use).
    score = load_module('ocr_eval_score', ROOT / 'tools' / 'ocr_eval' / 'score.py')
    # Ground truth for the pictures.
    expected = score.load_expected(Path(eval_folder) / 'expected.json')
    # Vision's raw output: saved, or fresh (Mac only).
    if readings_path:
        # Saved Vision output.
        readings = json.loads(Path(readings_path).read_text(encoding='utf-8'))
    else:
        # No saved readings: run Vision (needs a Mac).
        with tempfile.TemporaryDirectory() as scratch:
            # Vision output for the folder.
            readings = score.run_reader(Path(eval_folder), scratch)
    # The table under test.
    candidate = ocr_corrections.load_table(candidate_path)
    # The table the app ships now.
    shipped = ocr_corrections.load_table()
    # Scores per table.
    results = {}
    # score_all uses the cached table, so swap it in for each measurement and always put things back.
    saved = list(ocr_corrections._CACHE)
    try:
        for name, table in (('shipped', shipped), ('candidate', candidate)):
            # Make this table the one the scorer uses.
            ocr_corrections._CACHE[:] = [table]
            # Score every category.
            results[name] = score.score_all(expected, readings, cleanup=True)[1]
    finally:
        # Always put the shipped table back.
        ocr_corrections._CACHE[:] = saved
    # The verdict and its messages.
    messages, ok = [], True
    # Every category the shipped table was measured on.
    for tag, base in results['shipped'].items():
        # The same category under the candidate.
        new = results['candidate'].get(tag)
        # A category with no CER (empty) cannot rise.
        if base['cer'] is None or new is None or new['cer'] is None:
            # Nothing to compare.
            continue
        # A rise (beyond rounding) refuses the candidate.
        if new['cer'] > base['cer'] + 1e-12:
            # Refuse.
            ok = False
            # Say which category.
            messages.append(f"REFUSED: category '{tag}' CER rises from {base['cer'] * 100:.2f}% to {new['cer'] * 100:.2f}%")
    # The false-note rate over all pictures.
    rate = results['candidate']['ALL']['false_note_rate']
    # Too many invented notes.
    if rate is not None and rate > MAX_FALSE_NOTE:
        # Refuse.
        ok = False
        # Say why.
        messages.append(f'REFUSED: false-note rate {rate * 100:.2f}% is above 0.5%')
    # All fine.
    if ok:
        # Passed, but a review is still needed.
        messages.append('Gate passed: no category CER rose and the false-note rate is within 0.5%. '
                        'An Opus review is still needed before the table changes.')
    # The verdict and the messages.
    return ok, messages


# Command-line entry point. Returns 0 on success, 2 when nothing could be read or a gate refuses.
def main(argv=None):
    """Parse the command line and run."""
    # The command line.
    parser = argparse.ArgumentParser(description='Merge .ocrlearn files and propose OCR correction rules.')
    # Input files.
    parser.add_argument('files', nargs='*', help='one or more .ocrlearn files')
    # Plain-English report path.
    parser.add_argument('--out', help='write the plain-English report here (Markdown)')
    # Machine-readable report path.
    parser.add_argument('--json', help='write the machine-readable report here')
    # Gate mode: the candidate table.
    parser.add_argument('--gate', metavar='CANDIDATE', help='measure a candidate table file with the scorer (optional)')
    # Gate mode: the evaluation folder.
    parser.add_argument('--eval-folder', help='with --gate: folder holding expected.json (and the pictures)')
    # Gate mode: saved Vision output.
    parser.add_argument('--readings', help='with --gate: saved Vision output JSON, so no Mac or Vision is needed')
    # Read the arguments.
    args = parser.parse_args(argv)
    # Gate mode: needs a folder; Vision only when no saved readings are given.
    if args.gate:
        # The gate needs a folder.
        if not args.eval_folder:
            # Say so.
            parser.error('--gate needs --eval-folder')
        # Run the gate.
        ok, messages = gate(args.gate, args.eval_folder, args.readings)
        # Show the verdict.
        print('\n'.join(messages))
        # Exit 0 when it passes.
        return 0 if ok else 2
    # Import mode needs files.
    if not args.files:
        # Import mode needs files.
        parser.error('give at least one .ocrlearn file')
    # Merge and analyse.
    result, refused, used = run(args.files)
    # Build the report text.
    report = render_report(result, refused, used)
    # Write or print the report.
    if args.out:
        # Write the report file.
        Path(args.out).write_text(report, encoding='utf-8')
    else:
        # Or print it.
        print(report)
    # The JSON form, with the same facts.
    if args.json:
        # Write the JSON report.
        Path(args.json).write_text(json.dumps(dict(result, refused=[{'file': p, 'reason': r} for p, r in refused],
                                                   files_merged=used, note=NOT_A_RULE), ensure_ascii=False, indent=2) + '\n',
                                   encoding='utf-8')
    # Nothing usable at all is a failure.
    return 0 if used else 2


# Run only when started from the command line.
if __name__ == '__main__':
    # Exit with the code.
    sys.exit(main())
