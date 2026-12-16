# The job step that turns an animated sing-along picture subtitle track into text files and a timed-text track (D-445, D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""How it fits: remux_helper.py calls `analyse()` once for each exported PGS (.sup) track, before the output is written. When the
track is a sing-along track the function writes the sidecar text files beside the .sup file and, for MP4 and MOV, a
subtitle-only file holding the 3GPP timed-text track that the main ffmpeg run then copies in (`-c copy`). When the track is
not a sing-along track it returns None and the ordinary picture-subtitle steps carry on untouched. The pixel work is in
pgs_states.c, the text reading in pgs_ocr.swift (Apple Vision, one call per lyric line) and the model and writers in
singalong.py; this file only joins them to a job: it compiles the helpers into the job's scratch folder, runs them and
writes the files."""
import json
import os
import subprocess
from pathlib import Path

import singalong

# The setting 'Brighten sing-along colours' reaches the worker as this environment value ('1' = on); off when missing.
BRIGHTEN_ENV = 'MEEDYA_SINGALONG_BRIGHTEN'
# Make sing-along text for MKV outputs too (the MP4 and MOV path always does it, as part of the bitmap subtitle step).
MKV_ENV = 'MEEDYA_SINGALONG_TEXT'
# Write a per-state SRT as well (SRT cannot change colour inside a line); not offered in the app yet, see #598.
SRT_ENV = 'MEEDYA_SINGALONG_SRT'
# Where a built app keeps the timed-text writer, and the variable that can point to another (used by tests).
WRITER_ENV = 'MEEDYA_TX3G_WRITER'


# Whether an environment value means on. Input: the environment mapping and a name. Output: True only for '1'.
def enabled(environment, name):
    """Return True when the environment value is '1'."""
    return environment.get(name) == '1'


# Find or compile a helper program. Input: scratch (job folder), name (the compiled file's name), build (a function that takes
# the output path and compiles). Output: the program's Path. A program already built in scratch is reused.
def ensure_program(scratch, name, build):
    """Return the compiled helper, building it once per job."""
    program = Path(scratch) / name
    if not program.exists():
        build(program)
    return program


# Compile pgs_states.c. Input: sources (the folder holding the worker files). Output: a function for ensure_program.
def build_reader(sources):
    """Return the compile function for the pixel reader."""
    return lambda program: singalong.compile_reader(Path(sources) / 'pgs_states.c', program)


# Compile pgs_ocr.swift (it sits beside the worker in a built app and in src/apple when run from the repository, D-440).
def build_recognizer(sources, scratch):
    """Return the compile function for the text reader."""
    # Compile into the given path.
    def build(program):
        source = Path(sources) / 'pgs_ocr.swift'
        if not source.exists():
            source = Path(sources).parent / 'apple' / 'pgs_ocr.swift'
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-module-cache-path', str(Path(scratch) / 'swift-cache'), str(source), '-o', str(program)],
                       check=True, capture_output=True)
    return build


# The program that writes the timed-text track: the one built into the app, the one named by MEEDYA_TX3G_WRITER, or one compiled
# from src/apple/Tx3gWriter.swift into scratch. Output: the program's Path, or None when none can be had (not a Mac).
def find_writer(sources, scratch, environment):
    """Return the Tx3gWriter program or None."""
    named = environment.get(WRITER_ENV)
    candidates = [Path(named)] if named else [Path(__file__).resolve().parent.parent / 'MacOS' / 'Tx3gWriter']
    for path in candidates:
        if path.exists():
            return path
    source = Path(sources).parent / 'apple' / 'Tx3gWriter.swift'
    if not source.exists() or not Path('/usr/bin/xcrun').exists():
        return None
    program = Path(scratch) / 'Tx3gWriter'
    if not program.exists():
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-module-cache-path', str(Path(scratch) / 'swift-cache'),
                        str(source), '-o', str(program)], check=True, capture_output=True)
    return program


# Read one text line per lyric line with Apple Vision. Input: recognizer program, folder of pictures, language code or None.
# Output: dict picture file name -> the reader's JSON for it. Side effects: runs the reader with PGS_OCR_WORDS=1.
def read_lines(recognizer, folder, language, environment):
    """Run the text reader on the pictures and return its results by file name."""
    done = subprocess.run([str(recognizer), str(folder), *([language] if language else [])], check=True, capture_output=True, text=True,
                          env=dict(environment, PGS_OCR_WORDS='1'))
    results = {}
    for line in done.stdout.splitlines():
        item = json.loads(line)
        results[item['file']] = item
    return results


# Analyse one exported .sup track. Input: sup (path), scratch (job folder), language (the track's language as Vision wants it, or
# None), track_language (its plain language code for the files), extension ('.mp4', '.mov' or '.mkv'), report (progress function),
# sources (the worker's folder), environment (os.environ or a copy). Output: None when the track is not a sing-along track, else a dict:
# detected numbers, cue counts, files (names written beside the .sup), tx3g (Path of the subtitle-only file, MP4 and MOV only)
# and ass (Path, MKV only). Raises subprocess.CalledProcessError when a helper fails; the caller then treats the track as ordinary.
def analyse(sup, scratch, language, track_language, extension, report, sources, environment=None):
    """Detect a sing-along track and, if it is one, write its text files."""
    environment = os.environ if environment is None else environment
    sup, scratch = Path(sup), Path(scratch)
    reader = ensure_program(scratch, 'pgs-states', build_reader(sources))
    states = singalong.read_states(reader, sup)
    found, numbers = singalong.detect(states)
    if not found:
        return None
    report(f'{sup.name} is an animated sing-along subtitle track ({numbers["words_with_a_sweep"]} words go from unsung to sung). '
           'Reading each lyric line once and keeping the disc colours…')
    cues = singalong.clean_cues(states)
    pictures = scratch / f'{sup.stem}-singalong-pictures'
    pictures.mkdir()
    recognizer = ensure_program(scratch, 'pgs-ocr', build_recognizer(sources, scratch))
    files = singalong.render_pictures(reader, sup, cues, pictures)
    results = read_lines(recognizer, pictures, language, environment)
    lines = [singalong.line_for_cue(cue, picture, results.get(picture['file']) if picture else None) for cue, picture in zip(cues, files)]
    model = singalong.build_model(states, lines, brighten=enabled(environment, BRIGHTEN_ENV), source=sup.name, language=track_language)
    stem = sup.with_suffix('')
    written = {}

    # Write one output file beside the .sup and remember its name.
    def put(suffix, text):
        path = Path(str(stem) + suffix)
        path.write_text(text, encoding='utf-8')
        written[suffix] = path.name
    put('.singalong.json', json.dumps(model, ensure_ascii=False, indent=1) + '\n')
    put('.singalong.ass', singalong.write_ass(model))
    put('.singalong.vtt', singalong.write_vtt(model))
    put('.singalong.ttml', singalong.write_ttml(model))
    if enabled(environment, SRT_ENV):
        put('.singalong.srt', singalong.write_srt(model))
    result = {'numbers': numbers, 'cues': len(model['cues']), 'review': len(model['review']), 'brightened': model['brightened'],
              'colours': model['colours'], 'files': list(written.values()), 'ass': Path(str(stem) + '.singalong.ass')}
    if extension in ('.mp4', '.mov'):
        writer = find_writer(sources, scratch, environment)
        samples = singalong.tx3g_samples(model)
        if writer is None or not samples:
            report('The sing-along timed-text track could not be made on this computer; the text files and the picture original are kept.')
        else:
            samples_file = scratch / f'{sup.stem}-singalong-samples.json'
            samples_file.write_text(json.dumps(samples), encoding='utf-8')
            width, height = model['canvas']
            output = scratch / f'{sup.stem}-singalong-tx3g{extension}'
            subprocess.run([str(writer), str(samples_file), str(output), str(width), str(height), str(round(height / 24)), track_language or 'und'],
                           check=True, capture_output=True)
            result['tx3g'] = output
    formats = list(written.values()) + ([result['tx3g'].name] if 'tx3g' in result else [])
    put('.singalong-notes.txt', singalong.notes_text(model, formats + [sup.name]))
    result['files'] = list(written.values())
    if model['review']:
        report(f'{len(model["review"])} of {len(model["cues"])} sing-along lines could not have their colours recovered with confidence; '
               'they are listed in the notes file and the picture original is the exact copy.')
    return result
