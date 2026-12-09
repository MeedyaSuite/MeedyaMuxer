#!/usr/bin/env python3
# Generate a synthetic ground-truth set of subtitle pictures plus the text each one should read as (D-300 step 1).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: it is the first of two measuring tools. It writes PNG files and expected.json into a folder you name;
# score.py then reads that folder. The pictures are drawn on this Mac with its own fonts through render_png.swift, so they
# are made at test time and must never be committed or shipped. It changes nothing in the app. It uses only the Python
# standard library plus swiftc (Xcode command line tools).
"""Build the synthetic OCR test set.

Path: tools/ocr_eval/make_set.py

Usage: make_set.py OUTPUT_FOLDER
"""
# argparse reads the command line.
import argparse
# json writes expected.json and the spec for the renderer.
import json
# subprocess runs swiftc and the compiled renderer.
import subprocess
# sys prints errors; tempfile makes the throwaway build folder.
import sys
import tempfile
# Path handles file locations.
from pathlib import Path

# Folder holding this script and render_png.swift.
HERE = Path(__file__).resolve().parent

# Fonts used, as (label, regular PostScript name, italic PostScript name). All ship with macOS in /System/Library/Fonts.
# They are only used to draw test pictures on the machine that runs the test; nothing is copied anywhere.
FONTS = [
    ('Arial', 'ArialMT', 'Arial-ItalicMT'),
    ('Verdana', 'Verdana', 'Verdana-Italic'),
    ('Helvetica Neue', 'HelveticaNeue', 'HelveticaNeue-Italic'),
    ('Trebuchet MS', 'TrebuchetMS', 'TrebuchetMS-Italic'),
]

# Canvas sizes: (label, text size in points). Real subtitle text is roughly 28 px tall on a 720x480 DVD and 50 px on a
# 1920x1080 Blu-ray, so the two sizes below cover both ends.
CANVASES = [('720x480', 28), ('1920x1080', 50)]

# The text lines: (expected text, tags). A "\n" means a two-line subtitle. Tags name the categories the line counts in.
# Lines with no tag beyond "plain" hold no music note, so they also measure false notes.
LINES = [
    # Ordinary English.
    ('I think we should leave before it gets dark.', ['plain']),
    ('Where did you put the keys?', ['plain']),
    ('She said she would call tomorrow morning.', ['plain']),
    ('The meeting has been moved to Thursday.', ['plain']),
    ('Nobody knew what was waiting for them there.', ['plain']),
    ('We have 12 minutes until the train leaves.', ['plain']),
    ('It costs $4.50, and I only have $3.', ['plain']),
    ('Please, sit down. We need to talk.', ['plain']),
    ('That was the best night of my whole life.', ['plain']),
    ('I told you, it is not going to work.', ['plain']),
    ('Are you sure about this? It looks dangerous.', ['plain']),
    ('Look at the lights over the harbour.', ['plain']),
    ('If you go now, you will still catch him.', ['plain']),
    ('You are late again, and he is furious.', ['plain']),
    ('I will see you at 7:30 on Friday.', ['plain']),
    ('Two words\nacross two lines of text', ['plain']),
    ('I never wanted any of this to happen,\nbut here we are.', ['plain']),
    # Music notes: at the start, at the end, on both sides, and on their own.
    ('♪ Happy birthday to you ♪', ['music']),
    ('♪ Happy birthday to you', ['music']),
    ('Happy birthday to you ♪', ['music']),
    ('♫ Somewhere over the rainbow ♫', ['music']),
    ('♫ Somewhere over the rainbow', ['music']),
    ('Way up high ♫', ['music']),
    ('♪', ['music']),
    ('♫', ['music']),
    ('♪ La la la, la la la ♪', ['music']),
    ('♪ Take me home, country roads ♪', ['music']),
    ('♪ We will, we will rock you! ♪', ['music']),
    ('♫ Dum, dum, dum-dum-dum ♫', ['music']),
    ('♪ And I will always love you ♪\n♪ Ooh, ooh ♪', ['music']),
    # Bracketed sound descriptions.
    ('[DOOR SLAMS]', ['bracket']),
    ('[phone ringing]', ['bracket']),
    ('(sighs)', ['bracket']),
    ('(laughing)', ['bracket']),
    ('[GUNSHOT]', ['bracket']),
    ('[MAN] Come on, we have to go.', ['bracket']),
    ('(WOMAN) Where are you going?', ['bracket']),
    ('[thunder rumbling in the distance]', ['bracket']),
    ('[ENGINE STARTS]', ['bracket']),
    ('[footsteps approaching]', ['bracket']),
    # Dialogue dashes, with two speakers on two lines.
    ('- Where are you going?\n- Out.', ['dash']),
    ('- I do not know.\n- Then find out.', ['dash']),
    ('-Did you hear that?\n-Hear what?', ['dash']),
    ('– Not now.\n– When, then?', ['dash']),
    ('- Yes.\n- No.', ['dash']),
    # Ellipses.
    ('Well… I suppose so…', ['ellipsis']),
    ('I was just going to say...', ['ellipsis']),
    ('But... but that is impossible.', ['ellipsis']),
    ('…and then he left.', ['ellipsis']),
    # Curly quotes.
    ('“I am not going,” she said.', ['quote']),
    ('He called it “the last chance.”', ['quote']),
    ('That’s what you said, isn’t it?', ['quote']),
    ('‘Never again,’ I promised myself.', ['quote']),
    ('Don’t tell me you’ve forgotten.', ['quote']),
    # Accented Latin: Spanish, French, German.
    ('¿Dónde está el niño?', ['accent']),
    ('¡No me digas que se te olvidó!', ['accent']),
    ('Mañana tendré que trabajar.', ['accent']),
    ('Il était une fois, dans un pays lointain.', ['accent']),
    ('Ça ne fait rien, j’ai déjà fini.', ['accent']),
    ('Où es-tu allé cet été ?', ['accent']),
    ('Das Mädchen saß unter dem großen Baum.', ['accent']),
    ('Wir müssen über die Brücke gehen.', ['accent']),
    ('Es tut mir leid, ich weiß es nicht.', ['accent']),
    # Negatives (D-300 step 3): real text that the correction table must NEVER change. Names and initials, ampersands inside
    # names, a lone capital letter that is a real answer, a word that starts with the letters the table watches. They are
    # added last so the fonts of the lines above keep their rotation. They count in the false-note rate.
    ('J. Smith', ['negative']),
    ('Mr J Smith is here', ['negative']),
    ('J Smith', ['negative']),
    ('S&P 500 fell by two points.', ['negative']),
    ('Q&A starts at nine.', ['negative']),
    ('She works for AT&T now.', ['negative']),
    ('Jack went home.', ['negative']),
    ('I love you', ['negative']),
    ('Add 8 fl oz of water.', ['negative']),
    ('Thanks, J', ['negative']),
    ('Tom & Jerry are on at six.', ['negative']),
    ('In case of fire, run.', ['negative']),
    ('Vitamin D and vitamin K', ['negative']),
    ('Terminal S is closed today.', ['negative']),
]

# Lines that are also drawn in italic (a second copy tagged "italic"): a mix of ordinary, music, bracket and accent text.
ITALIC_FROM = {
    'Where did you put the keys?', '♪ Happy birthday to you ♪', '♫ Somewhere over the rainbow ♫',
    '[DOOR SLAMS]', '(sighs)', 'Il était une fois, dans un pays lointain.', 'Please, sit down. We need to talk.',
    '♪', 'Well… I suppose so…', '“I am not going,” she said.',
}


# Work out every picture to draw: one per line and canvas (smooth edges), a four-colour copy of each on 720x480, and an
# italic copy of the chosen lines. Input: nothing. Output: a list of dicts holding file name, lines, font, size, palette and tags.
def build_items():
    """Return the list of pictures to draw, each with its expected text and category tags."""
    # Result list.
    items = []
    # A running number, so every file name is unique and sorts in a stable order.
    number = 0
    # Each text line, with an index used to rotate through the fonts.
    for index, (text, tags) in enumerate(LINES):
        # Both the plain and the italic version where it applies.
        for italic in (False, True):
            # Italic copies exist only for the chosen lines.
            if italic and text not in ITALIC_FROM:
                continue
            # Font rotation: the same line uses the same font at every canvas, so canvases compare like with like.
            label, regular, slanted = FONTS[index % len(FONTS)]
            # Each canvas.
            for canvas, size in CANVASES:
                # Smooth (Blu-ray style) always; four-colour (DVD style) only on the 720x480 canvas.
                for palette in (False, True):
                    # DVD palettes do not exist on 1920x1080 sets.
                    if palette and canvas != '720x480':
                        continue
                    # Next file number.
                    number += 1
                    # Tags: the line's own, italic when slanted, plus canvas and palette categories.
                    all_tags = list(tags) + (['italic'] if italic else []) + ['canvas ' + canvas,
                                                                              'palette ' + ('4-colour' if palette else 'smooth')]
                    # One picture to draw.
                    items.append({
                        'file': f'{number:04d}.png', 'lines': text.split('\n'), 'font': slanted if italic else regular,
                        'size': float(size), 'palette': palette, 'text': ' '.join(text.split('\n')), 'tags': all_tags,
                        'font_label': label + (' Italic' if italic else ''),
                    })
    # All pictures.
    return items


# Draw the whole set into a folder. Input: the output folder path. Output: writes PNGs and expected.json there;
# expected.json maps each file name to {"text", "tags", "font", "size", "canvas"} plus a "_meta" entry with the font names.
def main():
    """Command-line entry point."""
    # Parse the one argument.
    parser = argparse.ArgumentParser(description='Generate the synthetic OCR test set.')
    # Where the pictures go.
    parser.add_argument('output', help='folder to create or fill with PNGs and expected.json')
    # Read it.
    args = parser.parse_args()
    # Make the folder.
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    # Pictures to draw.
    items = build_items()
    # A throwaway folder for the compiled renderer and the spec; removed when done.
    with tempfile.TemporaryDirectory() as work:
        # Where the renderer program goes.
        binary = Path(work) / 'render_png'
        # Compile it with the system Swift compiler.
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-module-cache-path', str(Path(work) / 'cache'),
                        str(HERE / 'render_png.swift'), '-o', str(binary)], check=True)
        # Write the spec the renderer reads (only the fields it needs).
        spec = Path(work) / 'spec.json'
        spec.write_text(json.dumps([{k: i[k] for k in ('file', 'lines', 'font', 'size', 'palette')} for i in items]))
        # Draw; its output names the font families actually used.
        drawn = subprocess.run([str(binary), str(spec), str(out)], check=True, capture_output=True, text=True)
    # Which families the PostScript names resolved to.
    resolved = json.loads(drawn.stdout)['fonts']
    # Warn loudly if a requested font silently fell back to another family.
    for name, family in resolved.items():
        # A request that did not resolve to a family with a similar name means a substitute was drawn.
        if name.replace('MT', '').replace('-Italic', '')[:4].lower() not in family.lower():
            print(f'warning: font {name} drew as {family}', file=sys.stderr)
    # The ground truth, keyed by file name.
    expected = {i['file']: {'text': i['text'], 'tags': i['tags'], 'font': i['font_label'], 'size': i['size']} for i in items}
    # Add the fonts line so the report can record it.
    expected['_meta'] = {'fonts_resolved': resolved, 'generator': 'tools/ocr_eval/make_set.py'}
    # Save.
    (out / 'expected.json').write_text(json.dumps(expected, ensure_ascii=False, indent=1))
    # Say what was made.
    print(f'wrote {len(items)} pictures and expected.json to {out}')


# Run only when started from the command line, not when imported.
if __name__ == '__main__':
    main()
