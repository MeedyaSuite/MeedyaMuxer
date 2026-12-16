# Tests for D-300 step 2: picture preparation, language passing and alternative readings in src/apple/pgs_ocr.swift.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How it fits: the Swift reader is compiled with swiftc and run on a picture drawn with the text at a known place. The
# language-choice function in remux_helper.py needs nothing. The tests that need Apple Vision are skipped without swiftc.
# subprocess runs the compiler and the programs; json reads their output; os builds the environment for one run.
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# The repository folder and its source folder.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
# The worker's source folder is not a package, so put it on the import path first.
sys.path.insert(0, str(SRC / 'engine'))
import remux_helper as worker  # noqa: E402  (the worker, for vision_language)

# swiftc, or None when this machine lacks it (the Vision tests are then skipped).
SWIFTC = shutil.which('swiftc')
# The words the helper draws.
WORDS = 'Hello world'


# Which language code the reader is told about, from what the manifest records for a track. No Vision needed.
class VisionLanguageTests(unittest.TestCase):
    # Scenario: a track tagged with a three-letter code. Failure: English tracks would still be guessed.
    def test_three_letter_codes_map_to_vision_codes(self):
        self.assertEqual(worker.vision_language('eng'), 'en-US')
        self.assertEqual(worker.vision_language('fre'), 'fr-FR')
        self.assertEqual(worker.vision_language('fra'), 'fr-FR')
        self.assertEqual(worker.vision_language('deu'), 'de-DE')

    # Scenario: a regional tag typed by the user. Failure: en-GB would be treated as unknown.
    def test_regional_tags_use_their_language(self):
        self.assertEqual(worker.vision_language('en-GB'), 'en-US')
        self.assertEqual(worker.vision_language('pt_PT'), 'pt-BR')

    # Scenario: the language is unknown or not covered. Failure: a wrong language would be forced on the reader.
    def test_unknown_languages_pass_nothing(self):
        for value in (None, '', 'und', 'zzz', 'xx'):
            self.assertIsNone(worker.vision_language(value), value)


# Builds the picture drawer and the reader once for the whole class (compiling is the slow part).
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class ReaderTests(unittest.TestCase):
    # Compile both programs into one scratch folder that is removed afterwards.
    @classmethod
    def setUpClass(cls):
        # The scratch folder.
        cls.work = Path(tempfile.mkdtemp(prefix='ocr-step2-'))
        # Removed when the class is done.
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        # Compile each Swift file into a program of the same name.
        for source in (SRC / 'apple' / 'pgs_ocr.swift', ROOT / 'tests' / 'ocr_step2_make_picture.swift'):
            # The compile command, with its module cache kept in the scratch folder.
            built = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-suppress-warnings', '-module-cache-path',
                                    str(cls.work / 'cache'), str(source), '-o', str(cls.work / source.stem)],
                                   capture_output=True, text=True, timeout=300)
            # A failed compile fails the whole class with the compiler's message.
            assert built.returncode == 0, built.stderr[-3000:]

    # Draw a picture with the words at a known place; return the known box {x, y, w, h} as fractions (y from the top).
    def draw(self, width, height, left, top, size):
        # A folder for this picture alone, because the reader reads whole folders.
        folder = Path(tempfile.mkdtemp(dir=self.work))
        # Draw it.
        ran = subprocess.run([str(self.work / 'ocr_step2_make_picture'), str(folder / '0001.png'),
                              str(width), str(height), str(left), str(top), str(size)],
                             capture_output=True, text=True, timeout=60)
        # The drawer must succeed.
        self.assertEqual(ran.returncode, 0, ran.stderr)
        # Hand back the folder and the known box.
        return folder, json.loads(ran.stdout)

    # Run the reader on a folder, with an optional preparation switch and language argument; return the parsed result line.
    def read(self, folder, prep=None, language=None):
        # Start from this process's environment, without any switch left over from outside.
        env = {key: value for key, value in os.environ.items() if key != 'PGS_OCR_PREP'}
        # The measuring switch, only when asked for.
        if prep:
            env['PGS_OCR_PREP'] = prep
        # The command line: program, folder, optional language.
        command = [str(self.work / 'pgs_ocr'), str(folder)] + ([language] if language else [])
        # Run.
        ran = subprocess.run(command, capture_output=True, text=True, timeout=120, env=env)
        # Must succeed.
        self.assertEqual(ran.returncode, 0, ran.stderr)
        # One picture, one line.
        return json.loads(ran.stdout.splitlines()[0])

    # Check the reader's box lands on the known place (fractions of the ORIGINAL picture). The box may be a little taller than
    # the capitals (descenders, ascenders), so only generous vertical limits are used; left edge and width are tight.
    def assertBoxMatches(self, line, known, label):
        # Left edge within 2% of the picture width.
        self.assertAlmostEqual(line['x'], known['x'], delta=0.02, msg=f'{label}: left edge')
        # Width within 3%.
        self.assertAlmostEqual(line['w'], known['w'], delta=0.03, msg=f'{label}: width')
        # The top of the box is at or a little above the capitals' top, never far away.
        self.assertLessEqual(line['y'], known['y'] + 0.02, msg=f'{label}: top')
        self.assertGreaterEqual(line['y'], known['y'] - 0.08, msg=f'{label}: top not far above')
        # The bottom reaches the baseline and goes no further than the descenders.
        self.assertGreaterEqual(line['y'] + line['h'], known['y'] + known['h'] - 0.02, msg=f'{label}: bottom')
        self.assertLessEqual(line['y'] + line['h'], known['y'] + known['h'] + 0.1, msg=f'{label}: bottom not far below')

    # Scenario: boxes after a margin, an enlargement and a solid background must still point at the ORIGINAL picture's text.
    # Failure: positioned captions would land in the wrong place.
    def test_boxes_map_back_to_the_original_picture(self):
        # A small picture with the text right of centre and low down, so a wrong offset or scale shows clearly.
        folder, known = self.draw(640, 200, 300, 110, 40)
        # Several preparations, including ones that change size a lot.
        for prep in ('solid', 'margin=0.15,solid', 'scale=2:300,solid', 'scale=2:300,margin=0.2,solid',
                     'scale=3:300,margin=0.1,threshold'):
            # Read with this preparation.
            result = self.read(folder, prep)
            # One line must be found. Its words are checked except for the plain-black-on-white form, which can misread a
            # letter here; this test is about where the box lands, not about reading quality (the scorer measures that).
            self.assertEqual(len(result['lines']), 1, prep)
            if 'threshold' not in prep:
                self.assertEqual(result['lines'][0]['text'], WORDS, prep)
            # And the box must be in the right place.
            self.assertBoxMatches(result['lines'][0], known, prep)

    # Scenario: text near the picture's edge, with a margin. Failure: the box would be pushed outside 0..1 or off by the margin.
    def test_boxes_stay_inside_the_picture_near_the_edge(self):
        # Text starting 4 pixels from the left edge of a short picture.
        folder, known = self.draw(400, 70, 4, 12, 36)
        # Margin and enlargement together.
        result = self.read(folder, 'scale=2:300,margin=0.2,solid')
        # One line was read.
        self.assertEqual(len(result['lines']), 1)
        # Its box.
        line = result['lines'][0]
        # Everything stays inside the original picture.
        for key in ('x', 'y'):
            self.assertGreaterEqual(line[key], 0)
        # Right and bottom edges inside too.
        self.assertLessEqual(line['x'] + line['w'], 1.0001)
        self.assertLessEqual(line['y'] + line['h'], 1.0001)
        # And it still marks the real place.
        self.assertAlmostEqual(line['x'], known['x'], delta=0.03)

    # Scenario: the reader is run exactly as the app runs it (no switch, no language). Failure: existing JSON fields change.
    def test_default_output_keeps_the_existing_fields_and_adds_alternatives(self):
        # Any picture will do.
        folder, _ = self.draw(640, 200, 300, 110, 40)
        # Read it the way the app does today.
        result = self.read(folder)
        # The top-level keys are unchanged.
        self.assertEqual(sorted(result), ['file', 'lines'])
        # Each line carries the old fields plus the new list, and the alternatives are text and confidence pairs.
        for line in result['lines']:
            # The old fields are all still there.
            for key in ('text', 'confidence', 'x', 'y', 'w', 'h'):
                self.assertIn(key, line)
            # The new field is a list.
            self.assertIsInstance(line['alternatives'], list)
            # Each alternative has text and confidence.
            for alternative in line['alternatives']:
                self.assertEqual(sorted(alternative), ['confidence', 'text'])

    # Scenario: a language list is given, and one that this Vision does not know. Failure: the reader would crash or give no text.
    def test_language_argument_is_used_and_unknown_codes_are_ignored(self):
        # A readable picture (solid background, so the words are found).
        folder, _ = self.draw(640, 200, 300, 110, 40)
        # English, and an unknown code mixed in, and only an unknown code: all must still read the words.
        for language in ('en-US', 'xx-XX,en-US', 'xx-XX'):
            # Read with the preparation that makes this picture readable.
            result = self.read(folder, 'solid', language)
            # The words are found, with no error.
            self.assertEqual([line['text'] for line in result['lines']], [WORDS], language)
            # No failure message.
            self.assertNotIn('error', result)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    unittest.main()
