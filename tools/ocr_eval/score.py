#!/usr/bin/env python3
# Run the app's own picture-subtitle reader (src/apple/pgs_ocr.swift) over a folder of PNGs and score it against known text.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: it is the second measuring tool (D-300 step 1). make_set.py writes a synthetic folder; the owner may
# also point it at real disc pictures with their own expected.json. It compiles pgs_ocr.swift with the same swiftc command as
# draft_pgs_subtitles in src/engine/remux_helper.py, runs it, and prints and saves scores. It does not change the app. Pictures
# are only read; they are never copied. For a real-disc folder the report holds scores only, never any text.
"""Score OCR output against expected text, per category.

Path: tools/ocr_eval/score.py

Usage: score.py FOLDER [--report report.json] [--keep-raw]    (FOLDER holds PNGs and expected.json)
       score.py --folder FOLDER ...                           (same thing; wording for real-disc folders)

expected.json maps each picture file name to {"text": ..., "tags": [...]} or just to the text string.
"""
# argparse reads the command line; json parses files; subprocess compiles and runs the reader.
import argparse
import json
import platform
import subprocess
import sys
import tempfile
# datetime stamps the report.
from datetime import date
# Path handles file locations.
from pathlib import Path

# Make the sibling library importable whatever folder the script is started from.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The pure scoring functions.
import ocr_eval_lib as lib  # noqa: E402
# The correction table (D-300 step 3), measured with --cleanup. It lives in src/ and is pure Python.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src' / 'engine'))
import ocr_corrections  # noqa: E402

# The repository root: this file is in tools/ocr_eval, two levels down.
ROOT = Path(__file__).resolve().parents[2]
# Categories always shown, in this order, when they have images. Others found in the tags follow, sorted.
CATEGORY_ORDER = ['plain', 'music', 'bracket', 'dash', 'ellipsis', 'quote', 'italic', 'accent', 'negative',
                  'canvas 720x480', 'canvas 1920x1080', 'palette smooth', 'palette 4-colour']


# Compile pgs_ocr.swift exactly as draft_pgs_subtitles does and run it on a folder.
# Input: the picture folder and a scratch folder. Output: dict mapping file name to the list of recognised lines.
# Raises subprocess.CalledProcessError if compiling or running fails.
def run_reader(folder, scratch, source=None, languages=None):
    """Compile and run src/apple/pgs_ocr.swift on folder; return {file name: lines}."""
    # Where the compiled program goes.
    recognizer = Path(scratch) / 'pgs-ocr'
    # Same command as src/engine/remux_helper.py draft_pgs_subtitles (module cache kept in scratch).
    subprocess.run(['/usr/bin/xcrun', 'swiftc', '-module-cache-path', str(Path(scratch) / 'swift-cache'),
                    str(source or ROOT / 'src' / 'apple' / 'pgs_ocr.swift'), '-o', str(recognizer)], check=True)
    # Run it; each output line is one JSON object for one picture.
    output = subprocess.run([str(recognizer), str(folder)] + ([languages] if languages else []), check=True, capture_output=True, text=True).stdout
    # Parse and index by file name.
    return {item['file']: item for item in (json.loads(line) for line in output.splitlines() if line.strip())}


# Read expected.json into {file: {"text", "tags"}}, accepting a bare string as the value, and skipping "_meta".
# Input: the JSON file path. Output: the cleaned dict.
def load_expected(path):
    """Load expected.json in either the full or the bare-string form."""
    # Parse the file.
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    # Cleaned result.
    result = {}
    # One entry per picture.
    for name, value in raw.items():
        # Entries starting with an underscore are notes, not pictures.
        if name.startswith('_'):
            continue
        # A bare string is just the text, with no tags.
        if isinstance(value, str):
            value = {'text': value, 'tags': []}
        # Keep text and tags only.
        result[name] = {'text': value['text'], 'tags': list(value.get('tags', []))}
    # Done.
    return result


# Score every picture and group the results by tag. Input: expected dict and the reader output dict.
# Output: (per_image list, per_category dict of summaries). A picture the reader skipped counts as reading nothing.
# With cleanup=True the correction table is applied to each recognised line first, as the app does.
def score_all(expected, readings, cleanup=False):
    """Return per-image details and per-category summaries."""
    # Per-image details, in file order.
    per_image = []
    # Scores collected under each tag, plus 'ALL'.
    groups = {'ALL': []}
    # Each expected picture.
    for name in sorted(expected):
        # What the reader returned for it, or nothing if it was missing.
        reading = readings.get(name, {})
        # Join the recognised boxes into one string.
        lines = reading.get('lines', [])
        # With --cleanup, each line goes through the table exactly as draft_pgs_subtitles does (the raw text is not kept here).
        if cleanup:
            # The whole picture is one cue; the generated set is English, so the language is 'en'.
            fixed = ocr_corrections.apply_cue([line['text'] for line in lines], 'en')
            lines = [dict(line, text=new) for line, (new, _) in zip(lines, fixed)]
        read = lib.join_lines(lines)
        # Numbers for this pair.
        score = lib.score_pair(expected[name]['text'], read)
        # Remember the detail.
        per_image.append({'file': name, 'expected': expected[name]['text'], 'read': read, 'tags': expected[name]['tags'],
                          'cer': lib.cer(expected[name]['text'], read), 'exact': score['exact']})
        # Add to the overall group and to each tag's group.
        for tag in ['ALL'] + expected[name]['tags']:
            groups.setdefault(tag, []).append(score)
    # Summarise each group.
    return per_image, {tag: lib.summarise(scores) for tag, scores in groups.items()}


# Format a fraction as a percentage string, or a dash when undefined. Input: float or None. Output: text.
def pct(value):
    """Percentage text such as '4.2%', or '-' for None."""
    # Undefined shows as a dash.
    return '-' if value is None else f'{value * 100:.1f}%'


# Print the per-category table. Input: the summaries dict. Output: prints to standard output.
def print_table(summaries):
    """Print the table of scores, one row per category."""
    # Order: the usual categories first, then any extra tags, with ALL at the end.
    extras = sorted(t for t in summaries if t not in CATEGORY_ORDER and t != 'ALL')
    # Rows to show.
    order = [t for t in CATEGORY_ORDER if t in summaries] + extras + ['ALL']
    # Header line.
    print(f"{'category':<18}{'images':>7}{'CER':>8}{'exact':>8}{'note recall':>13}{'false notes':>13}")
    # One row per category.
    for tag in order:
        # This category's numbers.
        s = summaries[tag]
        # Print aligned.
        print(f"{tag:<18}{s['images']:>7}{pct(s['cer']):>8}{pct(s['exact_rate']):>8}"
              f"{pct(s['note_recall']):>13}{pct(s['false_note_rate']):>13}")


# Command-line entry point. Returns 0 on success. Writes the JSON report and prints the table.
def main():
    """Parse arguments, run the reader, score and report."""
    # Arguments.
    parser = argparse.ArgumentParser(description='Score picture-subtitle reading against expected text.')
    # The folder, either way round.
    parser.add_argument('folder', nargs='?', help='folder of PNGs with expected.json')
    parser.add_argument('--folder', dest='folder_flag', help='same as the positional folder (real disc pictures)')
    # Where to write the report.
    parser.add_argument('--report', help='report JSON path (default: ocr_eval_report.json in the current folder)')
    # Whether per-picture text goes in the report; always off for --folder.
    parser.add_argument('--detail', action='store_true',
                        help='include expected and read text per picture (synthetic sets only; ignored with --folder)')
    # Which reader source to measure (default: the app's own), and which languages to pass it (default: none).
    parser.add_argument('--source', help='reader .swift file to measure instead of src/apple/pgs_ocr.swift')
    parser.add_argument('--cleanup', action='store_true', help='apply src/engine/ocr_corrections.json to each line before scoring (D-300 step 3)')
    parser.add_argument('--languages', help='Vision language codes to pass as the reader\'s second argument, such as en-US')
    # Read.
    args = parser.parse_args()
    # Pick whichever folder form was used.
    folder = Path(args.folder or args.folder_flag or '')
    # Must name a folder with expected.json.
    if not args.folder and not args.folder_flag or not (folder / 'expected.json').is_file():
        parser.error('give a folder that holds expected.json')
    # Real-disc mode is the --folder form: scores only, no text in the report.
    real = bool(args.folder_flag)
    # Ground truth.
    expected = load_expected(folder / 'expected.json')
    # Compile and run the reader in a throwaway folder.
    with tempfile.TemporaryDirectory() as scratch:
        # Readings by file.
        readings = run_reader(folder, scratch, args.source, args.languages)
    # Score.
    per_image, summaries = score_all(expected, readings, args.cleanup)
    # Show.
    print_table(summaries)
    # Build the report: scores always; text only for synthetic sets when asked.
    report = {'date': date.today().isoformat(), 'macos': platform.mac_ver()[0], 'categories': summaries,
              'images': len(expected), 'source': 'real disc folder' if real else 'synthetic set',
              'cleanup': args.cleanup, 'table_version': ocr_corrections.cached_table()['table_version'] if args.cleanup else None}
    # Fonts used by the synthetic set, when recorded.
    meta = json.loads((folder / 'expected.json').read_text(encoding='utf-8')).get('_meta')
    # Only the synthetic generator writes _meta.
    if meta and not real:
        report['fonts_resolved'] = meta.get('fonts_resolved')
    # Per-picture detail on request, never for real disc pictures.
    if args.detail and not real:
        report['detail'] = per_image
    # Write the report.
    path = Path(args.report or 'ocr_eval_report.json')
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    # Say where.
    print(f'report written to {path}')
    # Success.
    return 0


# Run only when started from the command line.
if __name__ == '__main__':
    sys.exit(main())
