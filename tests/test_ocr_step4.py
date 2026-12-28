# Tests for D-300 step 4: the music-note matcher in src/apple/pgs_ocr.swift and its font licences.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How it fits: the reader is compiled with swiftc and run on pictures this file draws itself from the note templates stored in
# the reader (no system font, no film frame). The numbers measured on the evaluation set are in tools/ocr_eval/STEP4.md.
# json reads the reader's output; re finds the templates in the Swift source; zlib and struct write PNG files without any library.
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

# The repository folder.
ROOT = Path(__file__).resolve().parents[1]
# The reader's source.
SOURCE = ROOT / 'src' / 'apple' / 'pgs_ocr.swift'
# swiftc, or None when this machine lacks it (the picture tests are then skipped).
SWIFTC = shutil.which('swiftc')


# Read the note templates out of the Swift source: a list of (symbol, font comment, 256 level digits).
def templates():
    # The whole source text.
    text = SOURCE.read_text(encoding='utf-8')
    # Each template is a comment naming the font, then the NoteTemplate line.
    return re.findall(r'// (\S) from ([\w-]+)\.\n\s+NoteTemplate\(symbol: "\S", aspect: [\d.]+, levels: "([0-9a-f]{256})"\)', text)


# Write a PNG (8-bit RGBA) from a list of rows of (r, g, b, a) tuples, with no imaging library.
def write_png(path, rows):
    # Picture size.
    height, width = len(rows), len(rows[0])
    # Each row starts with filter byte 0, then the pixels.
    raw = b''.join(b'\x00' + bytes(channel for pixel in row for channel in pixel) for row in rows)
    # A chunk is length, type, data and a CRC of type plus data.
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    # Signature, header (colour type 6 = RGBA), the pixels, the end marker.
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


# Draw white shapes with a black outline on a transparent canvas, like a subtitle. Input: canvas size and a list of masks, each
# (left, top, rows of 0/1). Output: the rows of pixels, outline 3 pixels wide drawn first, fill on top.
def draw(width, height, shapes):
    # Fill mask and outline mask, one flag per pixel.
    fill = [[0] * width for _ in range(height)]
    for left, top, mask in shapes:
        for y, row in enumerate(mask):
            for x, value in enumerate(row):
                if value:
                    fill[top + y][left + x] = 1
    # Outline: any pixel within 3 pixels of the fill.
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            if fill[y][x]:
                row.append((255, 255, 255, 255))
            elif any(fill[j][i] for j in range(max(0, y - 3), min(height, y + 4)) for i in range(max(0, x - 3), min(width, x + 4))):
                row.append((0, 0, 0, 255))
            else:
                row.append((0, 0, 0, 0))
        rows.append(row)
    return rows


# A template's 16 x 16 levels as a 0/1 mask enlarged by `scale`, with cells at least half inked counting as ink.
def note_mask(levels, scale):
    # One row of cells at a time, each cell repeated `scale` times across and down.
    mask = []
    for y in range(16):
        row = [1 if int(levels[y * 16 + x], 16) >= 8 else 0 for x in range(16) for _ in range(scale)]
        mask.extend([row] * scale)
    return mask


# The licence notice must name every font the templates came from, and the fonts must be on the open-licence list.
class LicenceTests(unittest.TestCase):
    # Scenario: a template from a font nobody recorded. Failure: an unlicensed glyph could ship unnoticed (D-117-style caution).
    def test_every_template_font_is_in_the_notice(self):
        # The notice shipped with the app.
        notice = (ROOT / 'third_party' / 'ocr-note-glyphs' / 'NOTICE.txt').read_text(encoding='utf-8')
        # The templates found in the source.
        found = templates()
        # There must be templates for both notes.
        self.assertTrue({'♪', '♫'} <= {symbol for symbol, _, _ in found})
        # Each font family must be named in the notice.
        for _, font, _ in found:
            self.assertIn(font.split('-')[0], notice.replace(' ', ''), font)

    # Scenario: the build forgets to ship the notice. Failure: the licences would not travel with the app.
    def test_build_copies_the_notice(self):
        # The build script text.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # It must copy the notice folder's files into the bundle.
        self.assertIn('third_party/ocr-note-glyphs', build)


# Compile the reader once and run it on drawn pictures.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class MatcherTests(unittest.TestCase):
    # Compile the reader into a scratch folder that is removed afterwards.
    @classmethod
    def setUpClass(cls):
        # The scratch folder.
        cls.work = Path(tempfile.mkdtemp(prefix='ocr-step4-'))
        # Removed when the class is done.
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        # Compile with the module cache kept in scratch.
        built = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-suppress-warnings', '-module-cache-path', str(cls.work / 'cache'),
                                str(SOURCE), '-o', str(cls.work / 'pgs_ocr')], capture_output=True, text=True, timeout=300)
        # A failed compile fails the class with the compiler's message.
        assert built.returncode == 0, built.stderr[-3000:]

    # Run the reader on one picture; cleanup=False sets the switch that turns the clean-up off. Returns the parsed output line.
    def read(self, rows, cleanup=True):
        # A folder holding the one picture.
        folder = Path(tempfile.mkdtemp(dir=self.work))
        write_png(folder / '0001.png', rows)
        # The environment, with the clean-up switch set or removed.
        env = {key: value for key, value in os.environ.items() if key != 'MEEDYA_OCR_CLEANUP'}
        if not cleanup:
            env['MEEDYA_OCR_CLEANUP'] = '0'
        ran = subprocess.run([str(self.work / 'pgs_ocr'), str(folder)], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout.splitlines()[0])

    # Scenario: a note shape stands alone and Vision reads nothing. Failure: the note is lost (the gap step 4 closes).
    def test_a_lone_note_shape_becomes_a_note_line(self):
        # A single-note template enlarged 2 times, on a canvas with room for the outline.
        symbol, _, levels = next(item for item in templates() if item[0] == '♪')
        result = self.read(draw(60, 60, [(10, 10, note_mask(levels, 2))]))
        # One line, the note, marked as made by the matcher.
        texts = [line['text'] for line in result['lines']]
        self.assertIn('♪', texts, result)
        self.assertEqual([line['matcher'] for line in result['lines'] if line['text'] == '♪'][0], ['note_alone'])

    # Scenario: the user switched the clean-up off. Failure: the matcher would still change the output.
    def test_switch_off_leaves_the_picture_unread_by_the_matcher(self):
        # The same picture as above.
        symbol, _, levels = next(item for item in templates() if item[0] == '♪')
        result = self.read(draw(60, 60, [(10, 10, note_mask(levels, 2))]), cleanup=False)
        # No line carries a matcher step.
        self.assertFalse([line for line in result['lines'] if 'matcher' in line], result)

    # Scenario: shapes that are not notes (a wide block, a thin bar). Failure: a note would be invented from nothing.
    def test_other_shapes_are_not_notes(self):
        # A wide block and a thin tall bar, each with an outline, well apart.
        block = [[1] * 40 for _ in range(14)]
        bar = [[1] * 3 for _ in range(20)]
        result = self.read(draw(120, 50, [(8, 14, block), (70, 10, bar)]))
        # No note anywhere in the output.
        self.assertFalse([line for line in result['lines'] if '♪' in line['text'] or '♫' in line['text']], result)


if __name__ == '__main__':
    unittest.main()
